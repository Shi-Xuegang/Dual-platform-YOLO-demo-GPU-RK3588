"""NVR 按时间段回放拉流落盘（默认海康 RTSP）。"""
from __future__ import annotations

import os
import re
import subprocess
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

from config import WORK_UPLOAD_DIR
from services.exchange_store import load_exchange_config

# 现场信号时间为东八区本地时；海康 URL 中 z/Z 按 UTC(GMT) 解析
_LOCAL_TZ = timezone(timedelta(hours=8))


def _playback_cfg() -> Dict[str, Any]:
    cfg = load_exchange_config().get("nvrPlayback") or {}
    return cfg if isinstance(cfg, dict) else {}


def parse_signal_time(text: str) -> Optional[datetime]:
    raw = str(text or "").strip()
    if not raw:
        return None
    cleaned = raw.replace("T", " ").replace("Z", "").replace("z", "").strip()
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y/%m/%d %H:%M:%S",
        "%Y%m%d%H%M%S",
        "%Y-%m-%d %H:%M",
    ):
        try:
            sample = cleaned[:19] if "%S" in fmt else cleaned[:16]
            if fmt == "%Y%m%d%H%M%S":
                sample = re.sub(r"\D", "", cleaned)[:14]
            return datetime.strptime(sample, fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(cleaned)
    except ValueError:
        return None


def to_hik_time_utc(dt: datetime) -> str:
    """海康规范：YYYYMMDDtHHmmssz，z=UTC。naive 按东八区本地时转换。"""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_LOCAL_TZ)
    utc = dt.astimezone(timezone.utc)
    return utc.strftime("%Y%m%dt%H%M%Sz").lower()


def to_hik_time_local_z(dt: datetime) -> str:
    """兼容部分固件：把本地时直接塞进 z（不规范但现场常见）。"""
    if dt.tzinfo is not None:
        dt = dt.astimezone(_LOCAL_TZ).replace(tzinfo=None)
    return dt.strftime("%Y%m%dt%H%M%Sz").lower()


def to_hik_time_offset(dt: datetime) -> str:
    """兼容：YYYYMMDDTHHMMSS+08:00"""
    if dt.tzinfo is not None:
        dt = dt.astimezone(_LOCAL_TZ).replace(tzinfo=None)
    return dt.strftime("%Y%m%dT%H%M%S+08:00")


def hik_track_id(channel: int, stream_type: str = "main") -> str:
    ch = max(1, int(channel or 1))
    stream = "01" if str(stream_type or "main").lower() in ("main", "1", "01") else "02"
    return f"{ch}{stream}"


def build_hikvision_playback_url(
    nvr: Dict[str, Any],
    start: datetime,
    end: datetime,
    stream_type: str = "main",
    time_mode: str = "utc",
) -> str:
    ip = str(nvr.get("ip") or "").strip()
    port = int(nvr.get("port") or 554)
    user = quote(str(nvr.get("account") or "admin"), safe="")
    password = quote(str(nvr.get("password") or ""), safe="")
    channel = int(nvr.get("channel") or 1)
    track = hik_track_id(channel, stream_type)
    if time_mode == "local_z":
        st, et = to_hik_time_local_z(start), to_hik_time_local_z(end)
    elif time_mode == "offset":
        st, et = to_hik_time_offset(start), to_hik_time_offset(end)
    else:
        st, et = to_hik_time_utc(start), to_hik_time_utc(end)
    return (
        f"rtsp://{user}:{password}@{ip}:{port}/Streaming/tracks/{track}"
        f"?starttime={st}&endtime={et}"
    )


def _playback_url_candidates(
    nvr: Dict[str, Any],
    start: datetime,
    end: datetime,
) -> List[Tuple[str, str]]:
    """生成候选回放 URL。现场 NVR 优先本地时；默认只试主码流，缩短空等。"""
    cfg = _playback_cfg()
    prefer = str(cfg.get("playbackStreamType") or "main").strip().lower()
    if prefer not in ("main", "sub"):
        prefer = "main"
    streams = [prefer]
    if "main" not in streams:
        streams.append("main")
    try_sub = str(cfg.get("trySubStream") or "").lower() in ("1", "true", "yes")
    if try_sub and "sub" not in streams:
        streams.append("sub")

    # 东八区现场：local_z / offset 优先；utc 作兜底（避免每种格式空等过久）
    modes = ["local_z", "offset", "utc"]
    cfg_mode = str(cfg.get("timeMode") or "").strip().lower()
    if cfg_mode in ("utc", "local_z", "offset"):
        modes = [cfg_mode] + [m for m in modes if m != cfg_mode]

    out: List[Tuple[str, str]] = []
    seen = set()
    for stream in streams:
        for mode in modes:
            url = build_hikvision_playback_url(
                nvr, start, end, stream_type=stream, time_mode=mode
            )
            if url in seen:
                continue
            seen.add(url)
            out.append((f"stream={stream},time={mode}", url))
    return out


def validate_time_range(start: datetime, end: datetime) -> Tuple[datetime, datetime]:
    cfg = _playback_cfg()
    max_sec = int(cfg.get("maxDurationSec") or 900)
    max_sec = max(30, min(max_sec, 3600))
    if end <= start:
        raise ValueError(f"结束时间不晚于开始时间: {start} ~ {end}")
    dur = (end - start).total_seconds()
    if dur > max_sec:
        raise ValueError(f"截取时长 {int(dur)}s 超过上限 {max_sec}s")
    return start, end


def _ffprobe_readable(path: str) -> Tuple[bool, str]:
    """确认落盘文件可被解码（避免超时半截 mp4：有体积但 total_frames=0）。"""
    from utils.ffmpeg_utils import get_ffmpeg_binary

    ffmpeg = get_ffmpeg_binary()
    # 优先 ffprobe；没有则用 ffmpeg -i
    probe = ffmpeg.replace("ffmpeg", "ffprobe") if "ffmpeg" in ffmpeg else "ffprobe"
    if os.path.isfile(probe) or probe.endswith("ffprobe"):
        cmd = [
            probe, "-v", "error",
            "-show_entries", "format=duration:stream=codec_type,nb_frames",
            "-of", "json",
            path,
        ]
    else:
        cmd = [ffmpeg, "-i", path]
    try:
        proc = subprocess.run(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
        )
    except Exception as exc:
        return False, f"probe 失败: {exc}"
    out = (proc.stdout or b"").decode("utf-8", errors="replace")
    err = (proc.stderr or b"").decode("utf-8", errors="replace")
    text = out + err
    if proc.returncode != 0 and "Duration:" not in text and '"duration"' not in text:
        return False, (err or out or "不可读")[-200:]
    # 粗判：有 Duration 或 json duration，且不是 N/A
    if "Duration: N/A" in text:
        return False, "Duration N/A（文件不完整）"
    if "Duration:" in text or '"duration"' in text.lower():
        return True, ""
    if os.path.getsize(path) >= 1024 * 100:
        # 有些拷贝流探针信息不完整，再试 OpenCV
        try:
            import cv2
            cap = cv2.VideoCapture(path)
            ok = bool(cap.isOpened())
            n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0) if ok else 0
            cap.release()
            if ok and n > 0:
                return True, ""
            if ok:
                # 能打开但帧数 0：尝试读一帧
                cap = cv2.VideoCapture(path)
                ret, _ = cap.read()
                cap.release()
                if ret:
                    return True, ""
                return False, "可打开但读不到帧"
            return False, "OpenCV 无法打开"
        except Exception as exc:
            return False, f"OpenCV 探测失败: {exc}"
    return False, "文件过小或无时长信息"


def _run_ffmpeg_download(
    url: str,
    out_path: str,
    timeout: int,
    duration_sec: float,
) -> Tuple[bool, str]:
    """用 -t 按时长截断。海康回放常不按 endtime 结束，单靠 endtime 会一直挂到超时并留下坏文件。"""
    from utils.ffmpeg_utils import get_ffmpeg_binary

    ffmpeg = get_ffmpeg_binary()
    dur = max(5, int(round(float(duration_sec))))
    # 先写临时文件，校验通过再替换，避免半截 mp4 被当成成功
    tmp_path = out_path + ".part.mp4"
    try:
        if os.path.isfile(tmp_path):
            os.remove(tmp_path)
    except OSError:
        pass

    cmd = [
        ffmpeg, "-y",
        "-rtsp_transport", "tcp",
        "-i", url,
        "-t", str(dur),
        "-c", "copy",
        "-an",
        "-movflags", "+faststart",
        tmp_path,
    ]
    safe_cmd = list(cmd)
    safe_cmd[safe_cmd.index("-i") + 1] = re.sub(r":[^@/]+@", ":***@", url)
    print(f"[NvrPlayback] ffmpeg {' '.join(safe_cmd)}", flush=True)
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        try:
            if exc.process is not None:
                exc.process.kill()
        except Exception:
            pass
        try:
            if os.path.isfile(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        return False, f"ffmpeg 超时({timeout}s)"

    err = (proc.stderr or b"").decode("utf-8", errors="replace")[-800:]
    if proc.returncode != 0 or not os.path.isfile(tmp_path) or os.path.getsize(tmp_path) < 1024:
        try:
            if os.path.isfile(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        return False, err or "ffmpeg 失败/空文件"

    ok, why = _ffprobe_readable(tmp_path)
    if not ok:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        return False, f"落盘不可读: {why}"

    try:
        if os.path.isfile(out_path):
            os.remove(out_path)
        os.replace(tmp_path, out_path)
    except OSError as exc:
        return False, f"落盘改名失败: {exc}"
    return True, ""


def download_playback_clip(
    nvr: Dict[str, Any],
    start_time: str,
    end_time: str,
    out_path: str = "",
    slbh: str = "",
) -> str:
    """按起止时间从 NVR 拉回放并保存为本地 mp4，返回文件路径。"""
    start = parse_signal_time(start_time)
    end = parse_signal_time(end_time)
    if not start or not end:
        raise ValueError(f"无法解析时间 start={start_time!r} end={end_time!r}")
    start, end = validate_time_range(start, end)
    duration_sec = max(5.0, (end - start).total_seconds())

    vendor = str(_playback_cfg().get("vendor") or "hikvision").strip().lower()
    if vendor not in ("hikvision", "hik", "haikang", ""):
        raise ValueError(f"暂不支持的 NVR 厂商: {vendor}")

    if not out_path:
        os.makedirs(WORK_UPLOAD_DIR, exist_ok=True)
        safe = re.sub(r"[^\w\-]+", "_", slbh or "clip")[:48]
        out_path = os.path.join(
            WORK_UPLOAD_DIR,
            f"nvr_{safe}_{start.strftime('%Y%m%d%H%M%S')}_{end.strftime('%H%M%S')}.mp4",
        )

    parent = os.path.dirname(out_path)
    if parent:
        os.makedirs(parent, exist_ok=True)

    # 超时 = 片段时长 + 缓冲；5 分钟片大约 300+90=390 秒内应结束
    cfg_to = int(_playback_cfg().get("downloadTimeoutSec") or 0)
    timeout = int(duration_sec + max(90, cfg_to if cfg_to > 0 else 90))
    timeout = max(120, min(timeout, 3600))

    print(
        f"[NvrPlayback] 拉取 {nvr.get('ip')} ch={nvr.get('channel')} "
        f"{start} ~ {end} ({int(duration_sec)}s) -> {out_path}",
        flush=True,
    )

    errors: List[str] = []
    for label, url in _playback_url_candidates(nvr, start, end):
        try:
            if os.path.isfile(out_path):
                os.remove(out_path)
        except OSError:
            pass
        print(f"[NvrPlayback] 尝试 {label}", flush=True)
        ok, err = _run_ffmpeg_download(url, out_path, timeout, duration_sec)
        if ok:
            print(
                f"[NvrPlayback] 成功 {label} size={os.path.getsize(out_path)}",
                flush=True,
            )
            return out_path
        errors.append(f"[{label}] {err or '失败'}")
        print(f"[NvrPlayback] 失败 {label}: {(err or '')[-200:]}", flush=True)

    raise RuntimeError(
        "NVR 回放下载失败（已尝试多种时间格式）: "
        + " | ".join(errors[-3:])
    )
