"""证据视频录制与截取。"""
import os
import re
import shutil
import subprocess
import threading

import cv2
import numpy as np

from config import (
    OUTPUT_DIR,
    RESULT_SESSION_RETAIN_DAYS,
    OUTPUTS_MAX_SIZE_MB,
    OUTPUTS_CLEANUP_RATIO,
    OUTPUTS_QUOTA_CHECK_INTERVAL_SEC,
)
from utils.ffmpeg_utils import create_ffmpeg_video_writer, get_ffmpeg_binary, get_h264_encoder_params, _run_ffmpeg, reencode_h264
from utils.video_writer import create_video_writer
from services.state import task_states, task_lock, TASK_STOP_TIMEOUT


_SESSION_DIR_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:_(\d{6}))?(?:_(\d+))?$")
# 车牌命名目录：YYYY-MM-DD-车牌 或 YYYY-MM-DD-车牌_HHMMSS
_PLATE_NAMED_DIR_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-.+")
_outputs_quota_lock = threading.Lock()
_last_outputs_quota_check_ts = 0.0


def sanitize_output_folder_name(name, fallback="result"):
    """将上传视频名 / 摄像头名称转为安全的 outputs 子目录名。

    - 去掉路径与扩展名
    - 替换 Windows/Linux 非法字符
    - 空白压成下划线，限制长度
    """
    base = os.path.splitext(os.path.basename(str(name or "").strip()))[0]
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", base)
    cleaned = re.sub(r"\s+", "_", cleaned).strip(" ._")
    if not cleaned:
        cleaned = str(fallback or "result").strip() or "result"
    return cleaned[:120]


def build_output_dir(display_name, fallback_id):
    """按展示名称生成 outputs 下的结果目录路径（不创建）。"""
    folder = sanitize_output_folder_name(display_name, fallback=fallback_id)
    return os.path.join(OUTPUT_DIR, folder)


def camera_result_display_name(stream):
    """摄像头检测结果目录名：摄像头_IP_通道N，本地摄像头用设备号。"""
    stream = stream or {}
    if stream.get("is_local"):
        return f"本地摄像头_{stream.get('device_index', 0)}"
    ip = str(stream.get("ip") or "unknown").strip() or "unknown"
    channel = stream.get("channel") or 1
    return f"摄像头_{ip}_通道{channel}"


def build_named_session_output_dir(display_name, fallback_id=None, now=None):
    """通用单次检测目录：outputs/<业务名>/<YYYY-MM-DD_HHMMSS>/

    摄像头与视频测试共用，每次开始检测新建子目录，不覆盖历史。
    """
    from datetime import datetime

    base_dir = build_output_dir(display_name, fallback_id or "session")
    stamp = (now or datetime.now()).strftime("%Y-%m-%d_%H%M%S")
    session_dir = os.path.join(base_dir, stamp)
    if os.path.exists(session_dir):
        idx = 1
        while os.path.exists(f"{session_dir}_{idx}"):
            idx += 1
        session_dir = f"{session_dir}_{idx}"
    return base_dir, session_dir


def build_camera_session_output_dir(stream, fallback_id=None, now=None):
    """摄像头单次检测目录：outputs/<摄像头名>/<YYYY-MM-DD_HHMMSS>/"""
    display_name = camera_result_display_name(stream)
    return build_named_session_output_dir(
        display_name, fallback_id=fallback_id or "camera", now=now
    )


def _parse_session_dir_date(name):
    """解析日期子目录名中的日期部分，失败返回 None。"""
    from datetime import datetime

    name = str(name or "").strip()
    match = _SESSION_DIR_RE.match(name)
    if not match:
        match = _PLATE_NAMED_DIR_RE.match(name)
    if not match:
        return None
    try:
        return datetime.strptime(match.group(1), "%Y-%m-%d").date()
    except ValueError:
        return None


def _cfg_retention_days() -> int:
    try:
        from services.exchange_store import load_exchange_config
        n = int(load_exchange_config().get("outputsRetentionDays") or RESULT_SESSION_RETAIN_DAYS)
        return max(1, n)
    except Exception:
        return max(1, int(RESULT_SESSION_RETAIN_DAYS or 5))


def _cfg_outputs_max_mb() -> float:
    try:
        from services.exchange_store import load_exchange_config
        return float(load_exchange_config().get("outputsMaxSizeMb") or OUTPUTS_MAX_SIZE_MB or 5120)
    except Exception:
        return float(OUTPUTS_MAX_SIZE_MB or 5120)


def cleanup_old_session_dirs(base_dir=None, retain_days=None, scan_prefixes=None):
    """滚动删除 outputs 下超过保留时长的会话结果目录。

    规则（与 uploads 的 7×24 小时一致）：
    - 默认保留 outputsRetentionDays 天（按 天×24 小时换算）
    - 以目录 mtime（保存/最后写入时间）为准；超过即删
    - 目录名能解析出日期时，也可用「日期已超过保留天」作为补充判定

    Args:
        base_dir: 指定业务父目录；None 时按 scan_prefixes 扫描 outputs 一级目录
        retain_days: 保留天数，默认 exchange_config.outputsRetentionDays（现为 7）
        scan_prefixes: base_dir 为 None 时匹配的父目录名前缀；含 "" 则覆盖全部
    """
    import time
    from datetime import datetime, timedelta

    days = int(retain_days if retain_days is not None else _cfg_retention_days())
    if days < 1:
        days = 1
    retain_sec = float(days) * 24.0 * 3600.0
    now_ts = time.time()
    cutoff_date = datetime.now().date() - timedelta(days=days)
    removed = []
    # 默认扫 outputs 下全部业务目录（视频名/HTTP/摄像头等），不再只限摄像头前缀
    prefixes = scan_prefixes if scan_prefixes is not None else ("",)

    output_root = os.path.realpath(OUTPUT_DIR)
    if base_dir:
        candidates = [base_dir]
    else:
        if not os.path.isdir(OUTPUT_DIR):
            return removed
        candidates = []
        for name in os.listdir(OUTPUT_DIR):
            path = os.path.join(OUTPUT_DIR, name)
            if os.path.isdir(path) and any(name.startswith(p) for p in prefixes):
                candidates.append(path)

    def _is_expired(child_path: str, child_name: str) -> bool:
        try:
            mtime = os.path.getmtime(child_path)
        except OSError:
            mtime = 0.0
        if mtime > 0 and (now_ts - mtime) >= retain_sec:
            return True
        date_key = child_name
        if re.match(r"^\d{4}-\d{2}-\d{2}_\d{6}_\d+$", child_name):
            date_key = "_".join(child_name.split("_")[:2])
        session_date = _parse_session_dir_date(date_key)
        if session_date is not None and session_date < cutoff_date:
            return True
        return False

    for parent in candidates:
        try:
            parent_real = os.path.realpath(parent)
            if os.path.commonpath([output_root, parent_real]) != output_root:
                continue
        except ValueError:
            continue
        if not os.path.isdir(parent_real):
            continue

        # 父目录自身若是「日期会话」扁平结构也清理；否则清其子会话目录
        parent_name = os.path.basename(parent_real)
        children = []
        try:
            for name in os.listdir(parent_real):
                child = os.path.join(parent_real, name)
                if os.path.isdir(child):
                    children.append((name, child))
        except OSError:
            continue

        session_like = [
            (n, p) for n, p in children
            if _parse_session_dir_date(n) is not None
            or re.match(r"^\d{4}-\d{2}-\d{2}_", n)
        ]
        targets = session_like if session_like else (
            [(parent_name, parent_real)]
            if _parse_session_dir_date(parent_name) is not None
            else []
        )

        for name, child in targets:
            if child == parent_real and session_like:
                continue
            if not _is_expired(child, name):
                continue
            try:
                shutil.rmtree(child)
                removed.append(child)
                print(f"[Cleanup] 已删除过期结果目录(>{days}×24h): {child}")
            except OSError as exc:
                print(f"[Cleanup] 删除失败 {child}: {exc}")

        # 业务父目录删空后去掉空壳，减少 Xftp 目录数
        if session_like and parent_real != output_root:
            try:
                if os.path.isdir(parent_real) and not os.listdir(parent_real):
                    os.rmdir(parent_real)
                    removed.append(parent_real)
                    print(f"[Cleanup] 已删除空业务目录: {parent_real}")
            except OSError:
                pass

    return removed


def cleanup_old_camera_session_dirs(base_dir=None, retain_days=None):
    """兼容旧接口：清理摄像头结果日期子目录。"""
    return cleanup_old_session_dirs(
        base_dir=base_dir,
        retain_days=retain_days,
        scan_prefixes=("摄像头_", "本地摄像头_"),
    )


def get_dir_size_bytes(path):
    """递归统计目录占用字节数（仅文件，忽略无法访问的项）。"""
    total = 0
    if not path or not os.path.isdir(path):
        return 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            fp = os.path.join(root, name)
            try:
                total += os.path.getsize(fp)
            except OSError:
                pass
    return total


def _session_sort_key(dir_path):
    """会话目录排序键：优先用目录名中的日期时间，否则用 mtime。"""
    from datetime import datetime

    name = os.path.basename(dir_path.rstrip("\\/"))
    match = _SESSION_DIR_RE.match(name)
    if match:
        date_s = match.group(1)
        time_s = match.group(2) or "000000"
        try:
            return datetime.strptime(f"{date_s}_{time_s}", "%Y-%m-%d_%H%M%S").timestamp()
        except ValueError:
            pass
    try:
        return os.path.getmtime(dir_path)
    except OSError:
        return 0.0


def list_result_session_dirs():
    """列出 outputs 下可清理的会话目录单元。

    - 标准结构：outputs/<业务名>/<YYYY-MM-DD_HHMMSS>/  → 每个日期子目录算 1 个
    - 旧扁平结构：outputs/<业务名>/ 下无日期子目录 → 整个业务目录算 1 个
    """
    units = []
    if not os.path.isdir(OUTPUT_DIR):
        return units

    output_root = os.path.realpath(OUTPUT_DIR)
    try:
        top_names = os.listdir(OUTPUT_DIR)
    except OSError:
        return units

    for top_name in top_names:
        top_path = os.path.join(OUTPUT_DIR, top_name)
        if not os.path.isdir(top_path):
            continue
        try:
            top_real = os.path.realpath(top_path)
            if os.path.commonpath([output_root, top_real]) != output_root:
                continue
        except ValueError:
            continue

        try:
            children = os.listdir(top_path)
        except OSError:
            continue

        session_children = []
        for child_name in children:
            child_path = os.path.join(top_path, child_name)
            if not os.path.isdir(child_path):
                continue
            if _SESSION_DIR_RE.match(child_name) or _PLATE_NAMED_DIR_RE.match(child_name):
                session_children.append(child_path)

        if session_children:
            units.extend(session_children)
        else:
            # 旧版扁平结果目录（无日期时间子目录）
            units.append(top_path)

    return units


def enforce_outputs_disk_quota(protect_dirs=None, force=False):
    """outputs 超过配额时，按目录个数删除最久远的 OUTPUTS_CLEANUP_RATIO。

    Args:
        protect_dirs: 当前正在写入的目录（及其父路径），不可删除
        force: True 时忽略巡检间隔，立即检查

    Returns:
        dict: {size_mb, limit_mb, removed, skipped}
    """
    global _last_outputs_quota_check_ts
    import time

    limit_mb = float(_cfg_outputs_max_mb())
    ratio = float(OUTPUTS_CLEANUP_RATIO if OUTPUTS_CLEANUP_RATIO is not None else 0.8)
    ratio = min(0.95, max(0.1, ratio))
    interval = float(OUTPUTS_QUOTA_CHECK_INTERVAL_SEC or 60)

    result = {"size_mb": 0.0, "limit_mb": limit_mb, "removed": [], "skipped": False}

    with _outputs_quota_lock:
        now_ts = time.time()
        if (
            not force
            and _last_outputs_quota_check_ts
            and (now_ts - _last_outputs_quota_check_ts) < interval
        ):
            result["skipped"] = True
            return result
        _last_outputs_quota_check_ts = now_ts

        size_bytes = get_dir_size_bytes(OUTPUT_DIR)
        size_mb = size_bytes / (1024.0 * 1024.0)
        result["size_mb"] = round(size_mb, 2)
        if size_mb <= limit_mb:
            return result

        protect_reals = set()
        for p in (protect_dirs or []):
            if not p:
                continue
            try:
                protect_reals.add(os.path.realpath(p))
            except OSError:
                pass

        units = list_result_session_dirs()
        # 最旧在前
        units.sort(key=_session_sort_key)

        deletable = []
        for path in units:
            try:
                real = os.path.realpath(path)
            except OSError:
                continue
            protected = False
            for prot in protect_reals:
                try:
                    if real == prot:
                        protected = True
                        break
                    # 保护路径落在该会话目录内时跳过
                    if os.path.commonpath([real, prot]) == real:
                        protected = True
                        break
                except ValueError:
                    continue
            if protected:
                continue
            deletable.append(path)

        remove_count = int(len(deletable) * ratio)
        if remove_count < 1:
            print(
                f"[OutputsQuota] 已超限 {size_mb:.1f}MB > {limit_mb:.0f}MB，"
                f"但可删目录不足（可删={len(deletable)}），跳过"
            )
            return result

        to_remove = deletable[:remove_count]
        print(
            f"[OutputsQuota] outputs={size_mb:.1f}MB > {limit_mb:.0f}MB，"
            f"按目录个数删除最旧 {remove_count}/{len(deletable)} 个"
        )
        for path in to_remove:
            try:
                real = os.path.realpath(path)
                output_root = os.path.realpath(OUTPUT_DIR)
                if os.path.commonpath([output_root, real]) != output_root or real == output_root:
                    continue
                shutil.rmtree(real)
                result["removed"].append(real)
                print(f"[OutputsQuota] 已删除: {real}")
            except OSError as exc:
                print(f"[OutputsQuota] 删除失败 {path}: {exc}")

        after = get_dir_size_bytes(OUTPUT_DIR) / (1024.0 * 1024.0)
        result["size_mb"] = round(after, 2)
        print(f"[OutputsQuota] 清理后 outputs≈{after:.1f}MB")
        return result


class SegmentRecorder:
    """检测过程中每1s保存一个视频切片，检测结束后拼接生成15s证据视频。
    使用 FFmpeg 子进程写入，绕过 OpenCV 自带 FFmpeg 无编码器的问题。
    """

    def __init__(self, segments_dir, fps=25, frame_size=(640, 480)):
        self.segments_dir = segments_dir
        self.fps = int(fps) if fps else 25
        self.frame_size = (int(frame_size[0]), int(frame_size[1]))
        self.segment_duration = 1.0
        self.segment_index = 0
        self.current_writer = None
        self.frame_records = []
        self.segment_max_levels = {}
        # 0 = 检测过程中不删旧切片（长会话早期事件仍可截片）；打包后再 cleanup
        self.max_segments = 0
        self._ffmpeg_bin = self._find_ffmpeg()
        self._use_cv2 = self._test_cv2_writer()
        os.makedirs(self.segments_dir, exist_ok=True)

    def _find_ffmpeg(self):
        try:
            from utils.ffmpeg_utils import get_ffmpeg_binary
            return get_ffmpeg_binary()
        except Exception:
            return 'ffmpeg'

    def _test_cv2_writer(self):
        """测试 cv2.VideoWriter 是否可用，不可用则用 FFmpeg 子进程"""
        try:
            test_path = os.path.join(self.segments_dir, '_codec_test.mp4')
            fourcc = cv2.VideoWriter_fourcc(*'mp4v')
            w = cv2.VideoWriter(test_path, fourcc, 25, (320, 240))
            ok = w.isOpened()
            w.release()
            if os.path.exists(test_path):
                os.remove(test_path)
            return ok
        except Exception:
            return False

    def _get_segment_path(self, index):
        return os.path.join(self.segments_dir, f'segment_{index:04d}.mp4')

    def _start_ffmpeg_writer(self, seg_path):
        """启动 FFmpeg 子进程，使用 libx264 编码"""
        return create_ffmpeg_video_writer(seg_path, self.fps, self.frame_size)

    def _start_writer(self, seg_path):
        """创建新切片的写入器（优先 cv2，回退 FFmpeg）"""
        if self._use_cv2:
            fourcc = cv2.VideoWriter_fourcc(*'mp4v')
            writer = cv2.VideoWriter(seg_path, fourcc, self.fps, self.frame_size)
            if writer.isOpened():
                return writer
            writer.release()
            self._use_cv2 = False
        return self._start_ffmpeg_writer(seg_path)

    def _write_frame_to_writer(self, frame):
        """向当前写入器写入一帧（强制缩放到 frame_size，避免分辨率不一致花屏）。"""
        if self.current_writer is None or frame is None:
            return
        try:
            h, w = frame.shape[:2]
            tw, th = self.frame_size
            if (w, h) != (tw, th):
                frame = cv2.resize(frame, (tw, th), interpolation=cv2.INTER_LINEAR)
            if frame.dtype != np.uint8:
                frame = frame.astype(np.uint8)
            if len(frame.shape) == 2:
                frame = cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
            elif frame.shape[2] == 4:
                frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
        except Exception:
            return

        if self._use_cv2:
            try:
                self.current_writer.write(frame)
            except Exception:
                pass
        else:
            try:
                # FFmpeg rawvideo 要求字节数严格等于 w*h*3，否则花屏
                self.current_writer.stdin.write(np.ascontiguousarray(frame).tobytes())
            except Exception:
                pass

    def _close_writer(self):
        """关闭当前写入器"""
        if self.current_writer is None:
            return
        if self._use_cv2:
            self.current_writer.release()
        else:
            try:
                self.current_writer.stdin.close()
                self.current_writer.wait(timeout=5)
            except Exception:
                try:
                    self.current_writer.kill()
                except Exception:
                    pass
        self.current_writer = None

    def write_frame(self, frame, frame_index, level=0.0):
        """写入一帧到当前切片，同时记录帧的时间和等级。"""
        frame_time = frame_index / self.fps

        # 需要切换到新切片
        if frame_time >= self.segment_index * self.segment_duration:
            self._close_writer()

            # 删除超出保留数量的旧切片（max_segments<=0 表示全程保留）
            if self.max_segments and self.max_segments > 0:
                old_index = self.segment_index - self.max_segments
                if old_index >= 0:
                    old_path = self._get_segment_path(old_index)
                    if os.path.exists(old_path):
                        os.remove(old_path)

            # 创建新切片
            seg_path = self._get_segment_path(self.segment_index)
            self.current_writer = self._start_writer(seg_path)
            self.segment_index += 1

        # 写入帧
        self._write_frame_to_writer(frame)

        # 记录帧信息
        current_seg = self.segment_index - 1
        self.frame_records.append({
            'time': frame_time,
            'level': level,
            'segment_index': current_seg
        })

        # 更新该切片的最大等级
        if level > self.segment_max_levels.get(current_seg, 0.0):
            self.segment_max_levels[current_seg] = level

    def update_segment_level(self, frame_index, level):
        """更新指定帧所在切片的最大等级（在环格曼计算后调用）。"""
        if level <= 0:
            return
        seg_idx = int(frame_index / self.fps)
        if level > self.segment_max_levels.get(seg_idx, 0.0):
            self.segment_max_levels[seg_idx] = level
        # 也更新最近的帧记录
        for rec in reversed(self.frame_records[-self.fps:]):
            if rec['segment_index'] == seg_idx:
                rec['level'] = max(rec['level'], level)

    def generate_evidence_clip(self, output_path):
        """检测结束后，根据最高等级帧生成15s证据视频。"""
        if not self.frame_records:
            return None

        # 关闭当前写入器
        self._close_writer()

        # 找最高等级的切片
        if not self.segment_max_levels:
            return None

        best_seg = max(self.segment_max_levels, key=self.segment_max_levels.get)
        best_level = self.segment_max_levels[best_seg]

        if best_level == 0:
            return None

        total_duration = self.frame_records[-1]['time'] if self.frame_records else 0

        # 最高等级帧位于视频正中间(7.5s)
        best_time = (best_seg + 0.5)  # 切片中心时间
        if best_time < 7.5:
            start_time = 0
        elif best_time > total_duration - 7.5:
            start_time = max(0, total_duration - 15)
        else:
            start_time = best_time - 7.5

        start_seg = int(start_time)
        end_time = min(start_time + 15, total_duration)
        end_seg = int(end_time) + 1

        # 拼接切片
        os.makedirs(self.segments_dir, exist_ok=True)
        concat_file = os.path.join(self.segments_dir, 'concat_list.txt')
        with open(concat_file, 'w') as f:
            for i in range(start_seg, end_seg):
                seg_path = self._get_segment_path(i)
                if os.path.exists(seg_path):
                    f.write(f"file '{os.path.abspath(seg_path)}'\n")

        if not os.path.exists(concat_file) or os.path.getsize(concat_file) == 0:
            return None

        try:
            from utils.ffmpeg_utils import get_ffmpeg_binary, _run_ffmpeg
            ffmpeg_bin = get_ffmpeg_binary()
        except Exception:
            ffmpeg_bin = 'ffmpeg'
            _run_ffmpeg = None

        # 先拼接
        temp_merged = os.path.join(self.segments_dir, 'temp_merged.mp4')
        if _run_ffmpeg:
            _run_ffmpeg([
                ffmpeg_bin, '-y',
                '-f', 'concat', '-safe', '0',
                '-i', concat_file,
                '-c', 'copy',
                temp_merged
            ], timeout=60)
        else:
            subprocess.run([
                ffmpeg_bin, '-y',
                '-f', 'concat', '-safe', '0',
                '-i', concat_file,
                '-c', 'copy',
                temp_merged
            ], capture_output=True, timeout=60)

        if not os.path.exists(temp_merged):
            return None

        # 精确截取
        actual_duration = end_time - start_time
        temp_clipped = os.path.join(self.segments_dir, 'temp_clipped.mp4')
        if _run_ffmpeg:
            _run_ffmpeg([
                ffmpeg_bin, '-y',
                '-ss', str(start_time),
                '-i', temp_merged,
                '-t', str(actual_duration),
                '-c', 'copy',
                temp_clipped
            ], timeout=60)
        else:
            subprocess.run([
                ffmpeg_bin, '-y',
                '-ss', str(start_time),
                '-i', temp_merged,
                '-t', str(actual_duration),
                '-c', 'copy',
                temp_clipped
            ], capture_output=True, timeout=60)

        # 清理拼接临时文件
        if os.path.exists(temp_merged):
            os.remove(temp_merged)
        if os.path.exists(concat_file):
            os.remove(concat_file)

        # H.264 转码（确保浏览器兼容，与黑烟典型片段一致）
        try:
            from utils.ffmpeg_utils import reencode_h264
            reencode_h264(temp_clipped, output_path)
            if os.path.exists(temp_clipped):
                os.remove(temp_clipped)
        except Exception as e:
            print(f"[SegmentRecorder] H.264转码失败，回退使用原始文件: {e}")
            if os.path.exists(temp_clipped) and os.path.exists(output_path):
                os.remove(output_path)
            if os.path.exists(temp_clipped):
                import shutil
                shutil.move(temp_clipped, output_path)

        if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
            return None

        return {
            'path': output_path,
            'best_level': best_level,
            'best_time': best_time,
            'duration': actual_duration
        }

    def cleanup(self):
        """关闭写入器并清理切片文件。"""
        try:
            self._close_writer()
        except Exception:
            pass
        if os.path.isdir(self.segments_dir):
            for f in os.listdir(self.segments_dir):
                fp = os.path.join(self.segments_dir, f)
                if os.path.isfile(fp) and f.endswith('.mp4'):
                    try:
                        os.remove(fp)
                    except Exception:
                        pass


def extract_evidence_clip_direct(video_path, output_path, best_frame_idx, fps, total_frames=0, clip_duration=15):
    """直接从原视频截取15s证据片段，无需切片录制。"""
    if not video_path or not os.path.exists(video_path) or fps <= 0:
        return None

    best_time = best_frame_idx / fps
    total_duration = total_frames / fps if total_frames > 0 else 0

    if total_duration > 0 and best_time > total_duration - 7.5:
        start_time = max(0, total_duration - clip_duration)
    elif best_time < 7.5:
        start_time = 0
    else:
        start_time = best_time - 7.5

    try:
        from utils.ffmpeg_utils import get_ffmpeg_binary, get_h264_encoder_params, _run_ffmpeg
        ffmpeg_bin = get_ffmpeg_binary()
        encoder, encoder_params = get_h264_encoder_params(23)
    except Exception:
        ffmpeg_bin = 'ffmpeg'
        encoder, encoder_params = 'libx264', ['-preset', 'fast', '-crf', '23']

    cmd = [
        ffmpeg_bin, '-y',
        '-ss', f'{start_time:.3f}',
        '-i', video_path,
        '-t', str(clip_duration),
        '-c:v', encoder,
        *encoder_params,
        '-pix_fmt', 'yuv420p',
        '-movflags', '+faststart',
        '-an',
        output_path
    ]

    try:
        returncode, stdout_str, stderr_str = _run_ffmpeg(cmd, timeout=120)
    except Exception as e:
        print(f"[Evidence Clip] ffmpeg执行失败: {e}")
        return None

    if returncode != 0:
        print(f"[Evidence Clip] ffmpeg返回码 {returncode}: {stderr_str[-500:]}")
        return None

    if not os.path.exists(output_path) or os.path.getsize(output_path) <= 0:
        return None

    return {
        'path': output_path,
        'best_level': 0,
        'best_time': best_time,
        'duration': float(clip_duration)
    }


def _numeric_value(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _parse_bbox(item):
    bbox = item.get("bbox")
    if isinstance(bbox, dict):
        return [
            _numeric_value(bbox.get("x1")),
            _numeric_value(bbox.get("y1")),
            _numeric_value(bbox.get("x2")),
            _numeric_value(bbox.get("y2")),
        ]
    if isinstance(bbox, (list, tuple)) and len(bbox) >= 4:
        return [_numeric_value(v) for v in bbox[:4]]
    return None


def exhaust_zone_affinity(bbox, frame_w=640, frame_h=480):
    """检测框相对「排气口邻域」的亲和度，0～1。

    检测站低机位常见排气口在画面中下偏左；
    上半幅/右上角多为车底结构或顶棚暗区，重罚以免当证据。
    """
    if not bbox:
        return 0.5
    fw = max(1.0, float(frame_w or 640))
    fh = max(1.0, float(frame_h or 480))
    x1, y1, x2, y2 = bbox
    cx = ((x1 + x2) * 0.5) / fw
    cy = ((y1 + y2) * 0.5) / fh
    dx = (cx - 0.38) / 0.32
    dy = (cy - 0.58) / 0.28
    dist = (dx * dx + dy * dy) ** 0.5
    zone = max(0.0, 1.0 - min(dist, 1.6) / 1.6)
    # 上半幅：车架/顶棚暗影，不是烟羽主证据区
    if cy < 0.40:
        zone *= 0.22
    elif cy < 0.48:
        zone *= 0.55
    # 右上角结构区再压一档
    if cx > 0.62 and cy < 0.48:
        zone *= 0.45
    if cx > 0.68 and cy > 0.55:
        zone *= 0.30
    area = max(0.0, x2 - x1) * max(0.0, y2 - y1) / (fw * fh)
    if area > 0.22:
        zone *= 0.55
    return float(max(0.0, min(1.0, zone)))


def score_evidence_item(item, target_level=None):
    """综合分：高置信 + 排气口邻域为主；林格曼弱约束；暗影/偏位框降权。"""
    w_conf, w_zone, w_level = 0.50, 0.35, 0.15
    try:
        from config import (
            EVIDENCE_SCORE_W_CONF as _WC,
            EVIDENCE_SCORE_W_ZONE as _WZ,
            EVIDENCE_SCORE_W_LEVEL as _WL,
        )
        w_conf, w_zone, w_level = float(_WC), float(_WZ), float(_WL)
    except Exception:
        pass
    conf = max(0.0, min(1.0, _numeric_value(item.get("confidence"), 0.0)))
    fw = item.get("frame_w") or item.get("img_w") or 640
    fh = item.get("frame_h") or item.get("img_h") or 480
    bbox = _parse_bbox(item)
    zone = exhaust_zone_affinity(bbox, fw, fh)
    level = _numeric_value(
        item.get("ringelmann_level") or item.get("level") or 0.0
    )
    if target_level is not None:
        tgt = _numeric_value(target_level, 0.0)
        level_term = max(0.0, 1.0 - abs(level - tgt) / 5.0)
    else:
        level_term = max(0.0, min(1.0, level / 5.0))
    score = w_conf * conf + w_zone * zone + w_level * level_term

    # 疑似车底/结构暗影（calc_level 标记或采样剔除比例高）
    if item.get("suspect_chassis_shadow"):
        score *= 0.35
    shadow_r = int(item.get("shadow_rejected") or 0)
    valid_n = item.get("valid_sample_count")
    if valid_n is not None:
        valid_n = int(valid_n)
        total_pts = max(1, shadow_r + valid_n)
        if shadow_r / total_pts >= 0.4:
            score *= 0.55
        if valid_n <= 2 and level >= 2.5:
            score *= 0.60

    # 高等级但置信一般：YOLO 不稳时不要用暗区抬级帧
    if level >= 2.5 and conf < 0.65:
        score *= 0.72
    if level >= 3.0 and zone < 0.25:
        score *= 0.50

    return float(max(0.0, score))


def select_best_evidence(evidence_list, target_level=None):
    """优选一张：高置信 + 排气口邻域，林格曼作辅助。

    疑似车底/顶棚暗影帧硬过滤；若全部被滤掉则回退原列表再打分（避免空证据）。
    """
    if not evidence_list:
        return []
    filtered = [
        item
        for item in evidence_list
        if not item.get("suspect_chassis_shadow")
    ]
    pool = filtered if filtered else list(evidence_list)
    return sorted(
        pool,
        key=lambda item: (
            -score_evidence_item(item, target_level=target_level),
            int(item.get("frame_idx", 0) or 0),
        ),
    )[:1]


def select_highest_evidence(evidence_list):
    """兼容旧名：改为综合分优选（不再只看林格曼最高）。"""
    return select_best_evidence(evidence_list, target_level=None)


def select_evidence_near_level(evidence_list, target_level):
    """兼容旧名：稳定等级仅作弱约束，主排序仍为置信度+邻域。"""
    return select_best_evidence(evidence_list, target_level=target_level)


def record_ringelmann_sample(task_id, frame_idx, level):
    """记录正样本等级，供任务级分位稳定汇总。"""
    lv = _numeric_value(level, 0.0)
    if lv <= 0 or not task_id:
        return
    with task_lock:
        task = task_states.get(task_id)
        if not task:
            return
        samples = task.setdefault("ringelmann_samples", [])
        samples.append({"frame_idx": int(frame_idx or 0), "level": lv})
        if len(samples) > 500:
            del samples[: len(samples) - 500]


def _evidence_keep_diverse(frames, max_keep):
    """按综合分保留候选，帧号间隔至少 4，避免连续重复帧挤掉更好的框。"""
    if len(frames) <= max_keep:
        return list(frames), []
    ranked = sorted(
        frames,
        key=lambda item: (
            -score_evidence_item(item),
            int(item.get("frame_idx", 0) or 0),
        ),
    )
    keep = []
    for item in ranked:
        if len(keep) >= max_keep:
            break
        fi = int(item.get("frame_idx", 0) or 0)
        if any(abs(fi - int(k.get("frame_idx", 0) or 0)) < 4 for k in keep):
            continue
        keep.append(item)
    if len(keep) < max_keep:
        kept_paths = {id(k) for k in keep}
        for item in ranked:
            if len(keep) >= max_keep:
                break
            if id(item) in kept_paths:
                continue
            keep.append(item)
    keep_paths = {f.get("save_path") for f in keep}
    removed = [
        f.get("save_path", "")
        for f in frames
        if f.get("save_path") and f.get("save_path") not in keep_paths
    ]
    return keep, removed


def add_evidence_candidate(task_id, evidence, max_keep=None):
    """实时保留多张证据候选；超出后按等级均匀抽稀并删文件。"""
    if max_keep is None:
        try:
            from config import RINGELMANN_EVIDENCE_CANDIDATES
            max_keep = int(RINGELMANN_EVIDENCE_CANDIDATES or 8)
        except Exception:
            max_keep = 8
    max_keep = max(1, int(max_keep))

    files_to_remove = []
    selected = False

    with task_lock:
        task = task_states.get(task_id)
        if not task:
            files_to_remove.append(evidence.get("save_path", ""))
        else:
            record_lv = _numeric_value(evidence.get("ringelmann_level"), 0.0)
            if record_lv > 0:
                samples = task.setdefault("ringelmann_samples", [])
                samples.append({
                    "frame_idx": int(evidence.get("frame_idx", 0) or 0),
                    "level": record_lv,
                })
                if len(samples) > 500:
                    del samples[: len(samples) - 500]

            frames = list(task.get("evidence_frames") or [])
            new_idx = int(evidence.get("frame_idx", -1) or -1)
            frames = [
                f for f in frames
                if int(f.get("frame_idx", -2) or -2) != new_idx
            ]
            # 同帧被替换时旧文件待删
            for old in list(task.get("evidence_frames") or []):
                if int(old.get("frame_idx", -2) or -2) == new_idx:
                    old_path = old.get("save_path", "")
                    if old_path and old_path != evidence.get("save_path", ""):
                        files_to_remove.append(old_path)

            frames.append(evidence)
            keep, dropped = _evidence_keep_diverse(frames, max_keep)
            files_to_remove.extend(dropped)
            task["evidence_frames"] = keep
            selected = any(
                f.get("save_path") == evidence.get("save_path") for f in keep
            )
            if not selected:
                files_to_remove.append(evidence.get("save_path", ""))

    for file_path in files_to_remove:
        if file_path and os.path.isfile(file_path):
            try:
                os.remove(file_path)
            except OSError:
                pass

    return selected


def replace_highest_task_evidence(task_id, evidence):
    """兼容旧名：改为多候选保留（见 add_evidence_candidate）。"""
    return add_evidence_candidate(task_id, evidence)


def clear_task_output(output_dir):
    """安全清理单个 task_id 的输出目录。"""
    if not output_dir:
        return

    output_root = os.path.realpath(OUTPUT_DIR)
    target_dir = os.path.realpath(output_dir)
    try:
        is_task_dir = (
            os.path.commonpath([output_root, target_dir]) == output_root
            and target_dir != output_root
        )
    except ValueError:
        is_task_dir = False
    if not is_task_dir:
        raise RuntimeError(f"拒绝清理输出目录之外的路径: {output_dir}")

    if os.path.isdir(target_dir):
        shutil.rmtree(target_dir)
    os.makedirs(target_dir, exist_ok=True)


def reset_evidence_output(output_dir):
    """清理实时候选证据，仅保留随后生成的最终最高帧。"""
    evidence_dir = os.path.join(output_dir, "evidence_frames")
    output_root = os.path.realpath(output_dir)
    target_dir = os.path.realpath(evidence_dir)
    if os.path.commonpath([output_root, target_dir]) != output_root:
        raise RuntimeError(f"证据帧目录越界: {evidence_dir}")

    # 修复：最终判定前删除实时候选文件，避免残留低等级证据帧。
    if os.path.isdir(target_dir):
        shutil.rmtree(target_dir)
    os.makedirs(target_dir, exist_ok=True)
    return target_dir


def release_task_engines(task_id):
    """在工作线程退出后释放任务持有的 RKNN 资源。"""
    with task_lock:
        task = task_states.get(task_id)
        if not task:
            return
        engine = task.get("engine")
        task["engine"] = None
        task["ringelmann_engine"] = None

    if engine is not None:
        try:
            engine.release()
        except Exception as exc:
            print(f"[Task] RKNN 资源释放失败 ({task_id}): {exc}")


def stop_task_and_wait(task_id, reset=False, timeout=TASK_STOP_TIMEOUT):
    """发送停止信号并等待线程结束；重置时同时清理任务结果。"""
    with task_lock:
        task = task_states.get(task_id)
        if not task:
            return False, "任务不存在"

        task["reset_requested"] = bool(reset)
        stop_event = task.get("stop_event")
        if stop_event is not None:
            stop_event.set()
        # 若处于暂停，先解除暂停，否则工作线程会卡在 pause wait 里退不出
        pause_event = task.get("pause_event")
        if pause_event is not None:
            pause_event.clear()
        if task.get("status") in ("starting", "running", "detecting", "paused"):
            task["status"] = "stopping"
        worker = task.get("thread")
        output_dir = task.get("output_dir", "")

    # 修复：必须在锁外等待，确保工作线程能获取 task_lock 完成 finally。
    if worker and worker is not threading.current_thread() and worker.is_alive():
        worker.join(timeout=timeout)
    if worker and worker.is_alive():
        return False, f"检测线程在 {timeout} 秒内未退出，资源尚未释放"

    release_task_engines(task_id)

    if reset:
        clear_task_output(output_dir)
        with task_lock:
            task = task_states.get(task_id)
            if task:
                task.update({
                    "status": "reset",
                    "progress": 0,
                    "current_frame": 0,
                    "smoke_frame_count": 0,
                    "detection_result": None,
                    "evidence_frames": [],
                    "smoke_clips": [],
                    "clip_video_path": None,
                    "clip_video_url": "",
                    "statistics": {},
                    "thread": None,
                    "reset_requested": False
                })
    else:
        with task_lock:
            task = task_states.get(task_id)
            if task:
                task["thread"] = None
                task["reset_requested"] = False
                if task.get("status") == "stopping":
                    task["status"] = "stopped"

    return True, "检测线程已停止，资源已释放"


