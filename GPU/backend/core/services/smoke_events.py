"""黑烟事件切分、媒体打包、会话清理、下载 ZIP 命名。

一事一报：无烟间隔超过 EVENT_GAP_SEC → 新事件；每事件独立短视频/证据/抽检图。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np

EVENT_GAP_SEC = 4.0
EVENT_MIN_FRAMES = 2
EVENT_PAD_SEC = 2.0
EVENT_EVIDENCE_MAX = 3
EVENT_EVIDENCE_MIN_GAP_SEC = 2.0
# 兼容旧名：实际抽检走 gallery_sample（0.5s + 软顶，可配置）
EVENT_GALLERY_MAX = 80
# 证据短片叠框：几何抽帧更新 + 检出续命保持（不改实时预览）
BOX_UPDATE_STRIDE = 3    # 框位置约每 3 帧换一次，减轻抖动
BOX_HOLD_FRAMES = 20     # 有检出后续画约 0.8s，覆盖模型间歇漏检

_SESSION_HHMMSS_RE = re.compile(r"_(\d{6})(?:$|_)")


def _safe_float(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _frame_ts(det: Dict[str, Any], fps: float) -> float:
    if det.get("timestamp") is not None:
        return _safe_float(det.get("timestamp"))
    idx = int(det.get("frame_idx") or 0)
    return idx / max(fps, 1.0)


def _frame_level(det: Dict[str, Any]) -> float:
    lv = _safe_float(det.get("ringelmann_level") or det.get("ringelmannLevel"))
    if lv > 0:
        return lv
    for t in det.get("targets") or []:
        lv = max(lv, _safe_float(t.get("ringelmann_level") or t.get("level")))
    return lv


def _frame_conf(det: Dict[str, Any]) -> float:
    c = _safe_float(det.get("confidence"))
    if c > 0:
        return c
    scores = det.get("scores") or []
    if scores:
        try:
            return float(max(scores))
        except Exception:
            pass
    for t in det.get("targets") or []:
        c = max(c, _safe_float(t.get("confidence")))
    return c


def segment_smoke_events(
    detections: Sequence[Dict[str, Any]],
    fps: float = 25.0,
    gap_sec: float = EVENT_GAP_SEC,
    min_frames: int = EVENT_MIN_FRAMES,
) -> List[Dict[str, Any]]:
    """按时间间隙切分黑烟事件。返回事件列表（含 frames / 起止峰值秒）。"""
    if not detections:
        return []
    fps = max(float(fps or 25.0), 1.0)
    ordered = sorted(
        detections, key=lambda d: (_frame_ts(d, fps), int(d.get("frame_idx") or 0))
    )

    events: List[Dict[str, Any]] = []
    cur: List[Dict[str, Any]] = []
    last_ts: Optional[float] = None

    for det in ordered:
        ts = _frame_ts(det, fps)
        if last_ts is not None and (ts - last_ts) > float(gap_sec) and cur:
            if len(cur) >= min_frames:
                events.append(_build_event(cur, fps, len(events) + 1))
            cur = []
        cur.append(det)
        last_ts = ts

    if cur and len(cur) >= min_frames:
        events.append(_build_event(cur, fps, len(events) + 1))
    elif cur and not events:
        # 整场只有少量帧时也保留 1 个事件，避免完全无上报
        events.append(_build_event(cur, fps, 1))

    for i, ev in enumerate(events):
        ev["eventIndex"] = i + 1
        ev["eventCount"] = len(events)
    return events


def _build_event(frames: List[Dict[str, Any]], fps: float, index: int) -> Dict[str, Any]:
    ts_list = [_frame_ts(f, fps) for f in frames]
    levels = [_frame_level(f) for f in frames]
    peak_i = int(max(range(len(frames)), key=lambda i: (levels[i], ts_list[i])))
    return {
        "eventIndex": index,
        "eventCount": 0,
        "eventStartSec": round(min(ts_list), 3) if ts_list else 0.0,
        "eventEndSec": round(max(ts_list), 3) if ts_list else 0.0,
        "eventPeakSec": round(ts_list[peak_i], 3) if ts_list else 0.0,
        "peakLevel": round(levels[peak_i], 2) if levels else 0.0,
        "maxLevel": round(max(levels) if levels else 0.0, 2),
        "frameCount": len(frames),
        "frames": frames,
    }


def _frame_bbox_for_score(det: Dict[str, Any]) -> Any:
    targets = det.get("targets") or []
    if targets:
        best = max(
            targets,
            key=lambda t: (
                _safe_float(t.get("ringelmann_level") or t.get("level")),
                _safe_float(t.get("confidence")),
            ),
        )
        return best.get("bbox")
    boxes = det.get("boxes") or []
    if boxes:
        b = boxes[0]
        return {"x1": b[0], "y1": b[1], "x2": b[2], "y2": b[3]}
    return det.get("bbox")


def _frame_evidence_score(det: Dict[str, Any]) -> float:
    """与实时证据优选同一套分：置信 + 排气口邻域，降权上半幅暗影框。"""
    try:
        from services.evidence import score_evidence_item
    except Exception:
        return _frame_level(det) * 0.1 + _frame_conf(det)

    detail = {}
    for t in det.get("targets") or []:
        if isinstance(t, dict) and isinstance(t.get("ringelmann_detail"), dict):
            detail = t.get("ringelmann_detail") or {}
            break
    item = {
        "confidence": _frame_conf(det),
        "ringelmann_level": _frame_level(det),
        "bbox": _frame_bbox_for_score(det),
        "frame_w": det.get("frame_w") or 640,
        "frame_h": det.get("frame_h") or 480,
        "shadow_rejected": detail.get("shadow_rejected", det.get("shadow_rejected")),
        "valid_sample_count": detail.get(
            "valid_sample_count", det.get("valid_sample_count")
        ),
        "suspect_chassis_shadow": detail.get(
            "suspect_chassis_shadow", det.get("suspect_chassis_shadow")
        ),
    }
    score = float(score_evidence_item(item))
    # 已有五点证据图的帧优先，便于详情展示采样框
    if det.get("evidence_path"):
        score += 0.05
    return score


def _pick_evidence_frames(
    frames: Sequence[Dict[str, Any]],
    fps: float,
    max_n: int = EVENT_EVIDENCE_MAX,
) -> List[Dict[str, Any]]:
    """事件时间均分 max_n 段；每段取「证据综合分」最高 1 张（非单纯等级最高）。"""
    if not frames:
        return []
    fps = max(float(fps or 25.0), 1.0)
    ordered = sorted(frames, key=lambda d: _frame_ts(d, fps))
    if len(ordered) <= max_n:
        # 仍按综合分排序，避免整段都是暗影高分框
        return sorted(
            ordered,
            key=lambda d: (_frame_evidence_score(d), _frame_level(d), _frame_conf(d)),
            reverse=True,
        )

    t0 = _frame_ts(ordered[0], fps)
    t1 = _frame_ts(ordered[-1], fps)
    span = max(t1 - t0, 1e-3)
    buckets: List[List[Dict[str, Any]]] = [[] for _ in range(max_n)]
    for fr in ordered:
        ts = _frame_ts(fr, fps)
        bi = min(max_n - 1, int((ts - t0) / span * max_n))
        buckets[bi].append(fr)

    picked: List[Dict[str, Any]] = []
    for bucket in buckets:
        if not bucket:
            continue
        best = max(
            bucket,
            key=lambda d: (_frame_evidence_score(d), _frame_level(d), _frame_conf(d)),
        )
        picked.append(best)

    # 时间分散不足时按综合分补帧
    if len(picked) < max_n:
        remain = [f for f in ordered if f not in picked]
        remain.sort(
            key=lambda d: (_frame_evidence_score(d), _frame_level(d), _frame_conf(d)),
            reverse=True,
        )
        for fr in remain:
            if len(picked) >= max_n:
                break
            ts = _frame_ts(fr, fps)
            if any(abs(ts - _frame_ts(p, fps)) < EVENT_EVIDENCE_MIN_GAP_SEC for p in picked):
                continue
            picked.append(fr)
    picked.sort(key=lambda d: _frame_ts(d, fps))
    return picked[:max_n]


def _pick_gallery_frames(
    frames: Sequence[Dict[str, Any]],
    fps: float,
    max_n: int = EVENT_GALLERY_MAX,
) -> List[Dict[str, Any]]:
    """时间窗抽稀 + 软顶（与上报详情同源逻辑）。"""
    from services.gallery_sample import pick_gallery_frames

    return pick_gallery_frames(frames, fps=fps, max_n=max_n)


def _ffmpeg_cut(src: str, dst: str, start: float, duration: float) -> bool:
    """截取短片：优先 stream copy（快），失败再 H264 重编码。

    注意：无检测框；证据短片请优先走 _render_annotated_clip。
    """
    if not src or not os.path.isfile(src) or duration <= 0:
        return False
    try:
        from utils.ffmpeg_utils import get_ffmpeg_binary, get_h264_encoder_params

        ffmpeg = get_ffmpeg_binary()
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        ss = f"{max(0.0, start):.3f}"
        tt = f"{duration:.3f}"

        # 1) 优先 copy：不重编码，收尾快很多
        copy_cmd = [
            ffmpeg, "-y",
            "-ss", ss,
            "-i", src,
            "-t", tt,
            "-c", "copy",
            "-an",
            dst,
        ]
        proc = subprocess.run(
            copy_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=60, creationflags=creationflags,
        )
        if proc.returncode == 0 and os.path.isfile(dst) and os.path.getsize(dst) > 0:
            return True
        try:
            if os.path.isfile(dst):
                os.remove(dst)
        except OSError:
            pass

        # 2) 回退重编码（关键帧不准 / 编码不兼容时）
        encoder, params = get_h264_encoder_params(23)
        enc_cmd = [
            ffmpeg, "-y",
            "-ss", ss,
            "-i", src,
            "-t", tt,
            "-c:v", encoder, *params,
            "-an", "-pix_fmt", "yuv420p",
            dst,
        ]
        proc = subprocess.run(
            enc_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=120, creationflags=creationflags,
        )
        return proc.returncode == 0 and os.path.isfile(dst) and os.path.getsize(dst) > 0
    except Exception as exc:
        print(f"[SmokeEvents] ffmpeg 截片失败: {exc}", flush=True)
        return False


def _det_boxes_scores(det: Dict[str, Any]) -> Tuple[List, List]:
    boxes = list(det.get("boxes") or [])
    scores = list(det.get("scores") or [])
    if boxes:
        return boxes, scores
    boxes, scores = [], []
    for t in det.get("targets") or []:
        bb = t.get("bbox") or {}
        try:
            boxes.append([
                int(bb.get("x1", 0)), int(bb.get("y1", 0)),
                int(bb.get("x2", 0)), int(bb.get("y2", 0)),
            ])
            scores.append(float(t.get("confidence") or 0))
        except (TypeError, ValueError):
            continue
    return boxes, scores


def _render_annotated_clip(
    source_video: str,
    dst: str,
    start_sec: float,
    end_sec: float,
    frames: Sequence[Dict[str, Any]],
    fps: float,
    *,
    abs_frame_base: Optional[int] = None,
) -> bool:
    """从视频截取 [start,end) 并叠 YOLO 红框（标签黑烟+置信度）。

    boxes 坐标基于 640x480；输出统一 640x480。
    叠框：有检出即续命 BOX_HOLD_FRAMES；几何按 BOX_UPDATE_STRIDE 更新。
    abs_frame_base: 若源片从 0 开始对应绝对帧号（摄像头切片裁切后的临时片），
    则用 base+local 查 boxes；否则按原片绝对 frame_idx seek。
    """
    if not source_video or not os.path.isfile(source_video):
        return False
    fps = max(float(fps or 25.0), 1.0)
    start_sec = max(0.0, float(start_sec or 0.0))
    end_sec = max(start_sec + 0.2, float(end_sec or start_sec))
    start_f = int(start_sec * fps) if abs_frame_base is None else 0
    end_f = (
        max(start_f + 1, int(round(end_sec * fps)))
        if abs_frame_base is None
        else max(1, int(round((end_sec - start_sec) * fps)))
    )
    base = int(abs_frame_base) if abs_frame_base is not None else start_f

    by_idx: Dict[int, Dict[str, Any]] = {}
    for fr in frames or []:
        try:
            fi = int(fr.get("frame_idx") or 0)
        except (TypeError, ValueError):
            continue
        by_idx[fi] = fr

    cap = cv2.VideoCapture(source_video)
    if not cap.isOpened():
        return False
    writer = None
    written = 0
    try:
        from utils.ffmpeg_utils import create_ffmpeg_video_writer

        out_fps = max(10, min(int(round(fps)), 25))
        writer = create_ffmpeg_video_writer(dst, out_fps, (640, 480))
        if abs_frame_base is None:
            cap.set(cv2.CAP_PROP_POS_FRAMES, start_f)
            frame_iter = range(start_f, end_f)
        else:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            frame_iter = range(end_f)  # local 0..n-1

        last_boxes = None
        last_scores = None
        hold_left = 0
        for local_i, fi in enumerate(frame_iter):
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            frame = cv2.resize(frame, (640, 480))
            abs_fi = base + local_i if abs_frame_base is not None else fi
            # 每帧查检出：有则续命；几何仅按 stride 更新，避免漏掉非 stride 帧上的烟
            det = by_idx.get(abs_fi)
            boxes, scores = _det_boxes_scores(det) if det else ([], [])
            if boxes:
                if last_boxes is None or (local_i % BOX_UPDATE_STRIDE == 0):
                    last_boxes, last_scores = boxes, scores
                hold_left = BOX_HOLD_FRAMES
            if last_boxes and hold_left > 0:
                frame = _draw_boxes_on_frame(frame, last_boxes, last_scores)
                hold_left -= 1
            else:
                last_boxes, last_scores = None, None
                hold_left = 0
            writer.stdin.write(np.ascontiguousarray(frame).tobytes())
            written += 1
        try:
            writer.stdin.close()
            writer.wait(timeout=60)
        except Exception:
            try:
                writer.kill()
            except Exception:
                pass
        return written > 0 and os.path.isfile(dst) and os.path.getsize(dst) > 0
    except Exception as exc:
        print(f"[SmokeEvents] 叠框短片失败: {exc}", flush=True)
        try:
            if os.path.isfile(dst):
                os.remove(dst)
        except OSError:
            pass
        return False
    finally:
        cap.release()
        if writer is not None:
            try:
                if writer.stdin and not writer.stdin.closed:
                    writer.stdin.close()
            except Exception:
                pass


def _render_annotated_clip_from_segments(
    segments_dir: str,
    dst: str,
    start_sec: float,
    end_sec: float,
    frames: Sequence[Dict[str, Any]],
    fps: float,
) -> bool:
    """摄像头路径：先从 1s 切片裁出原窗，再逐帧叠框。"""
    tmp = dst + ".raw.mp4"
    try:
        if not _cut_from_segments(segments_dir, start_sec, end_sec, tmp):
            return False
        fps = max(float(fps or 25.0), 1.0)
        duration = max(0.2, float(end_sec) - float(start_sec))
        base = int(max(0.0, float(start_sec)) * fps)
        ok = _render_annotated_clip(
            tmp, dst, 0.0, duration, frames, fps, abs_frame_base=base
        )
        return ok
    finally:
        try:
            if os.path.isfile(tmp):
                os.remove(tmp)
        except OSError:
            pass


def _concat_segment_files(seg_paths: List[str], dst: str) -> bool:
    if not seg_paths:
        return False
    if len(seg_paths) == 1:
        try:
            shutil.copy2(seg_paths[0], dst)
            return True
        except Exception:
            return False
    try:
        from utils.ffmpeg_utils import get_ffmpeg_binary

        ffmpeg = get_ffmpeg_binary()
        list_path = dst + ".txt"
        with open(list_path, "w", encoding="utf-8") as f:
            for p in seg_paths:
                f.write(f"file '{p.replace(chr(92), '/')}'\n")
        cmd = [
            ffmpeg, "-y", "-f", "concat", "-safe", "0",
            "-i", list_path, "-c", "copy", dst,
        ]
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        proc = subprocess.run(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=180, creationflags=creationflags,
        )
        try:
            os.remove(list_path)
        except OSError:
            pass
        return proc.returncode == 0 and os.path.isfile(dst) and os.path.getsize(dst) > 0
    except Exception as exc:
        print(f"[SmokeEvents] 拼接切片失败: {exc}", flush=True)
        return False


def _cut_from_segments(
    segments_dir: str,
    start: float,
    end: float,
    dst: str,
) -> bool:
    """摄像头 1s 切片：取窗口内 segment 拼接后再截。"""
    if not segments_dir or not os.path.isdir(segments_dir):
        return False
    i0 = max(0, int(start))
    i1 = max(i0, int(end) + 1)
    paths = []
    for i in range(i0, i1 + 1):
        p = os.path.join(segments_dir, f"segment_{i:04d}.mp4")
        if os.path.isfile(p):
            paths.append(p)
    if not paths:
        return False
    tmp = dst + ".concat.mp4"
    if not _concat_segment_files(paths, tmp):
        return False
    # 拼接后从相对起点再切 pad 窗
    rel_start = max(0.0, start - i0)
    duration = max(0.1, end - start)
    ok = _ffmpeg_cut(tmp, dst, rel_start, duration)
    try:
        os.remove(tmp)
    except OSError:
        pass
    return ok


def _clip_windows_for_event(
    event: Dict[str, Any],
    pad_sec: float = EVENT_PAD_SEC,
) -> List[Tuple[float, float]]:
    """峰值 ±pad 一段；证据时刻若不在已有窗内再各出一段 ±pad。"""
    peak = _safe_float(event.get("eventPeakSec"))
    windows = [(max(0.0, peak - pad_sec), peak + pad_sec)]

    evidence = event.get("_evidence_picked") or []
    fps = _safe_float(event.get("_fps"), 25.0)
    for fr in evidence:
        ts = _frame_ts(fr, fps)
        if any(w0 - 0.2 <= ts <= w1 + 0.2 for w0, w1 in windows):
            continue
        windows.append((max(0.0, ts - pad_sec), ts + pad_sec))
    return windows


def _draw_boxes_on_frame(frame, boxes, scores=None):
    """叠框标签；与视频测试同一套 draw_boxes_640（PIL 中文字体），禁止 cv2.putText 画中文。"""
    from engines.rknn_engine import draw_boxes_640

    clean_boxes = []
    clean_scores = []
    for i, box in enumerate(boxes or []):
        try:
            x1, y1, x2, y2 = [int(v) for v in box[:4]]
        except Exception:
            continue
        if x2 <= x1 or y2 <= y1:
            continue
        clean_boxes.append([x1, y1, x2, y2])
        conf = 0.0
        if scores and i < len(scores):
            try:
                conf = float(scores[i])
            except (TypeError, ValueError):
                conf = 0.0
        clean_scores.append(conf)
    if not clean_boxes:
        return frame.copy()
    return draw_boxes_640(
        frame,
        clean_boxes,
        clean_scores,
        class_name="黑烟",
        box_color=(0, 0, 255),
        text_color=(255, 255, 255),
        bg_color=(0, 0, 255),
        line_width=2,
    )


def _bbox_from_target(target: Dict[str, Any]) -> Optional[List[int]]:
    bbox = target.get("bbox") if isinstance(target, dict) else None
    if isinstance(bbox, dict):
        try:
            return [
                int(bbox.get("x1")),
                int(bbox.get("y1")),
                int(bbox.get("x2")),
                int(bbox.get("y2")),
            ]
        except Exception:
            return None
    if isinstance(bbox, (list, tuple)) and len(bbox) >= 4:
        try:
            return [int(bbox[0]), int(bbox[1]), int(bbox[2]), int(bbox[3])]
        except Exception:
            return None
    return None


def _render_evidence_with_five_samples(frame, det: Dict[str, Any]):
    """绘制含林格曼五点采样框的证据帧；失败则回退普通红框。"""
    try:
        from engines.ringelmann_engine import RingelmannEngine, render_evidence_frame

        targets = list(det.get("targets") or [])
        best = None
        best_lv = -1.0
        for t in targets:
            if not isinstance(t, dict):
                continue
            lv = _safe_float(t.get("ringelmann_level") or t.get("level"))
            if lv > best_lv:
                best_lv = lv
                best = t
        if best is None and det.get("boxes"):
            # 无 targets 时用最高分框兜底
            boxes = det.get("boxes") or []
            scores = det.get("scores") or []
            bi = 0
            if scores:
                try:
                    bi = int(max(range(len(scores)), key=lambda i: float(scores[i])))
                except Exception:
                    bi = 0
            box = boxes[bi] if bi < len(boxes) else boxes[0]
            best = {
                "bbox": {
                    "x1": int(box[0]),
                    "y1": int(box[1]),
                    "x2": int(box[2]),
                    "y2": int(box[3]),
                },
                "confidence": float(scores[bi]) if bi < len(scores) else _frame_conf(det),
                "ringelmann_level": _frame_level(det),
            }
        if best is None:
            return _draw_boxes_on_frame(frame, det.get("boxes"), det.get("scores"))

        bbox = _bbox_from_target(best)
        if not bbox or bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
            return _draw_boxes_on_frame(frame, det.get("boxes"), det.get("scores"))

        info = best.get("ringelmann_detail")
        if not isinstance(info, dict) or not info.get("five_sample_boxes"):
            engine = RingelmannEngine()
            info = engine.calc_level(frame, bbox)
        return render_evidence_frame(
            frame,
            bbox,
            info,
            confidence=float(best.get("confidence") or _frame_conf(det) or 0.0),
        )
    except Exception as exc:
        print(f"[SmokeEvents] 证据帧五点绘制失败: {exc}", flush=True)
        return _draw_boxes_on_frame(frame, det.get("boxes"), det.get("scores"))


def _write_frame_jpg(frame, dest_path: str) -> bool:
    os.makedirs(os.path.dirname(dest_path) or ".", exist_ok=True)
    ok2, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 90])
    if not ok2:
        return False
    with open(dest_path, "wb") as f:
        f.write(buf.tobytes())
    return True


def _copy_if_exists(src: str, dest_path: str) -> bool:
    if not src or not os.path.isfile(src):
        return False
    try:
        shutil.copy2(src, dest_path)
        return True
    except Exception:
        return False


def _ensure_frame_image(
    det: Dict[str, Any],
    dest_path: str,
    source_video: str = "",
    annotated: bool = True,
    cap=None,
    as_evidence: bool = False,
) -> bool:
    """若磁盘无图，从原片抽帧叠框写出。

    cap: 可选已打开的 VideoCapture，批量抽帧时复用，避免每张图重新打开视频。
    as_evidence: True 时优先 evidence_path，并抽帧重绘五点采样框。
    """
    if os.path.isfile(dest_path):
        return True
    if as_evidence:
        if _copy_if_exists(str(det.get("evidence_path") or ""), dest_path):
            return True
    else:
        if _copy_if_exists(str(det.get("image_path") or ""), dest_path):
            return True
        if _copy_if_exists(str(det.get("evidence_path") or ""), dest_path):
            return True

    own_cap = False
    use_cap = cap
    if use_cap is None:
        if not source_video or not os.path.isfile(source_video):
            # 证据帧：没有原片时再退回普通检测图（可能无五点框）
            if as_evidence and _copy_if_exists(str(det.get("image_path") or ""), dest_path):
                return True
            return False
        use_cap = cv2.VideoCapture(source_video)
        own_cap = True
        if not use_cap.isOpened():
            use_cap.release()
            if as_evidence and _copy_if_exists(str(det.get("image_path") or ""), dest_path):
                return True
            return False
    try:
        frame_idx = int(det.get("frame_idx") or 0)
        use_cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
        ok, frame = use_cap.read()
        if not ok or frame is None:
            if as_evidence and _copy_if_exists(str(det.get("image_path") or ""), dest_path):
                return True
            return False
        # 统一到 640x480 再叠框（检测框坐标按此画布）
        frame = cv2.resize(frame, (640, 480))
        if annotated:
            if as_evidence:
                frame = _render_evidence_with_five_samples(frame, det)
            else:
                frame = _draw_boxes_on_frame(frame, det.get("boxes"), det.get("scores"))
        return _write_frame_jpg(frame, dest_path)
    finally:
        if own_cap and use_cap is not None:
            use_cap.release()


def _ensure_frames_batch(
    jobs: List[Tuple[Dict[str, Any], str]],
    source_video: str = "",
    annotated: bool = True,
    as_evidence: bool = False,
) -> List[bool]:
    """批量写出多帧：优先 copy 已有图；缺图时共用一个 VideoCapture 按 frame_idx 顺序抽。

    as_evidence=True：优先复制带五点采样的 evidence_path；缺图时重绘五点框。
    """
    results = [False] * len(jobs)
    need_seek: List[Tuple[int, int, Dict[str, Any], str]] = []  # (order, frame_idx, det, dest)

    for i, (det, dest) in enumerate(jobs):
        if os.path.isfile(dest):
            results[i] = True
            continue
        if as_evidence:
            if _copy_if_exists(str(det.get("evidence_path") or ""), dest):
                results[i] = True
                continue
        else:
            if _copy_if_exists(str(det.get("image_path") or ""), dest):
                results[i] = True
                continue
            if _copy_if_exists(str(det.get("evidence_path") or ""), dest):
                results[i] = True
                continue
        need_seek.append((i, int(det.get("frame_idx") or 0), det, dest))

    if not need_seek:
        return results
    if not source_video or not os.path.isfile(source_video):
        if as_evidence:
            for i, _fi, det, dest in need_seek:
                if results[i]:
                    continue
                if _copy_if_exists(str(det.get("image_path") or ""), dest):
                    results[i] = True
        return results

    need_seek.sort(key=lambda x: x[1])
    cap = cv2.VideoCapture(source_video)
    if not cap.isOpened():
        if as_evidence:
            for i, _fi, det, dest in need_seek:
                if results[i]:
                    continue
                if _copy_if_exists(str(det.get("image_path") or ""), dest):
                    results[i] = True
        return results
    try:
        for i, _fi, det, dest in need_seek:
            results[i] = _ensure_frame_image(
                det,
                dest,
                source_video=source_video,
                annotated=annotated,
                cap=cap,
                as_evidence=as_evidence,
            )
    finally:
        cap.release()
    return results


def package_event_media(
    event: Dict[str, Any],
    session_output_dir: str,
    event_index: int,
    fps: float = 25.0,
    source_video: str = "",
    segments_dir: str = "",
    pad_sec: float = EVENT_PAD_SEC,
    plate: str = "",
    smoke_channel: int = 1,
    gallery_max: Optional[int] = None,
) -> Dict[str, Any]:
    """为单个事件写出 events/event_XX/ 下的短视频、证据帧、抽检图。"""
    from services.media_naming import build_clip_filename, build_img_filename

    fps = max(float(fps or 25.0), 1.0)
    event = dict(event)
    event["_fps"] = fps
    frames = list(event.get("frames") or [])
    plate = str(plate or "").strip() or "未知车牌"
    ch = int(smoke_channel or 1)
    ev_level = _safe_float(event.get("maxLevel"))
    gallery_limit = EVENT_GALLERY_MAX if gallery_max is None else max(0, int(gallery_max))

    event_dir = os.path.join(session_output_dir, "events", f"event_{event_index:02d}")
    ev_dir = os.path.join(event_dir, "evidence_frames")
    det_dir = os.path.join(event_dir, "detected_images")
    os.makedirs(ev_dir, exist_ok=True)
    if gallery_limit > 0:
        os.makedirs(det_dir, exist_ok=True)

    evidence_picked = _pick_evidence_frames(frames, fps, EVENT_EVIDENCE_MAX)
    event["_evidence_picked"] = evidence_picked
    gallery_picked = (
        _pick_gallery_frames(frames, fps, gallery_limit) if gallery_limit > 0 else []
    )

    # 证据帧：优先 copy evidence_path，缺图再批量抽
    evidence_jobs: List[Tuple[Dict[str, Any], str]] = []
    evidence_meta: List[Tuple[Dict[str, Any], str]] = []
    for i, fr in enumerate(evidence_picked):
        lv = _frame_level(fr) or ev_level
        fname = build_img_filename(plate, ch, event_index, i + 1, lv, kind="ev")
        dest = os.path.join(ev_dir, fname)
        evidence_jobs.append((fr, dest))
        evidence_meta.append((fr, dest))
    # 证据帧必须保留五点采样：优先 evidence_path，缺图时重绘，勿用普通检测图顶替
    evidence_ok = _ensure_frames_batch(
        evidence_jobs, source_video=source_video, annotated=True, as_evidence=True
    )
    evidence_frames_out: List[Dict[str, Any]] = []
    for ok, (fr, dest) in zip(evidence_ok, evidence_meta):
        if not ok:
            continue
        evidence_frames_out.append({
            "frame_idx": int(fr.get("frame_idx") or 0),
            "save_path": dest,
            "timestamp": _frame_ts(fr, fps),
            "confidence": _frame_conf(fr),
            "ringelmann_level": _frame_level(fr),
            "bbox": (fr.get("targets") or [{}])[0].get("bbox") if fr.get("targets") else {},
        })

    gallery_rel: List[Dict[str, Any]] = []
    if gallery_picked:
        gallery_jobs: List[Tuple[Dict[str, Any], str]] = []
        gallery_meta: List[Tuple[Dict[str, Any], str]] = []
        for gi, fr in enumerate(gallery_picked):
            lv = _frame_level(fr) or ev_level
            fname = build_img_filename(plate, ch, event_index, gi + 1, lv)
            dest = os.path.join(det_dir, fname)
            gallery_jobs.append((fr, dest))
            gallery_meta.append((fr, dest))
        gallery_ok = _ensure_frames_batch(
            gallery_jobs, source_video=source_video, annotated=True
        )
        for ok, (fr, dest) in zip(gallery_ok, gallery_meta):
            if not ok:
                continue
            gallery_rel.append({
                "frame_idx": int(fr.get("frame_idx") or 0),
                "image_path": dest,
                "timestamp": _frame_ts(fr, fps),
                "confidence": _frame_conf(fr),
                "ringelmann_level": _frame_level(fr),
            })

    # 多段短视频（方案 B）：优先逐帧叠红框「黑烟0.55」
    # 视频测试/批量/HTTP 用 source_video；摄像头用 segments_dir
    windows = _clip_windows_for_event(event, pad_sec=pad_sec)
    clip_paths: List[str] = []
    for wi, (w0, w1) in enumerate(windows):
        duration = max(0.2, w1 - w0)
        name = build_clip_filename(plate, ch, event_index, wi + 1, ev_level)
        dst = os.path.join(event_dir, name)
        ok = False
        if source_video and os.path.isfile(source_video):
            ok = _render_annotated_clip(source_video, dst, w0, w1, frames, fps)
        if not ok and segments_dir:
            ok = _render_annotated_clip_from_segments(
                segments_dir, dst, w0, w1, frames, fps
            )
        if not ok and source_video and os.path.isfile(source_video):
            ok = _ffmpeg_cut(source_video, dst, w0, duration)
        if not ok and segments_dir:
            ok = _cut_from_segments(segments_dir, w0, w1, dst)
        if not ok:
            ok = _compose_clip_from_frames(frames, fps, w0, w1, dst)
        if ok:
            clip_paths.append(dst)

    primary_clip = clip_paths[0] if clip_paths else ""

    meta = {
        "eventIndex": event_index,
        "eventStartSec": event.get("eventStartSec"),
        "eventEndSec": event.get("eventEndSec"),
        "eventPeakSec": event.get("eventPeakSec"),
        "maxLevel": event.get("maxLevel"),
        "frameCount": event.get("frameCount"),
        "clipWindows": [{"start": a, "end": b} for a, b in windows],
        "clipFiles": [os.path.basename(p) for p in clip_paths],
        "evidenceCount": len(evidence_frames_out),
        "galleryCount": len(gallery_rel),
        "note": "A轨=峰值短片；B轨=证据时刻补充短片（各约 ±2s）",
    }
    try:
        with open(os.path.join(event_dir, "event_meta.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

    return {
        "eventDir": event_dir,
        "clipPath": primary_clip,
        "clipPaths": clip_paths,
        "evidenceFrames": evidence_frames_out,
        "galleryFrames": gallery_rel,
        "eventStartSec": event.get("eventStartSec"),
        "eventEndSec": event.get("eventEndSec"),
        "eventPeakSec": event.get("eventPeakSec"),
        "maxLevel": event.get("maxLevel") or 0.0,
        "frameCount": event.get("frameCount") or len(frames),
        "meta": meta,
    }


def _compose_clip_from_frames(
    frames: Sequence[Dict[str, Any]],
    fps: float,
    start: float,
    end: float,
    dst: str,
) -> bool:
    """无原片/切片时，用窗口内已有标注图合成短片。"""
    fps = max(float(fps or 25.0), 1.0)
    selected = [
        f for f in frames
        if start - 0.05 <= _frame_ts(f, fps) <= end + 0.05
        and f.get("image_path") and os.path.isfile(f.get("image_path"))
    ]
    if not selected:
        return False
    selected.sort(key=lambda d: _frame_ts(d, fps))
    try:
        from utils.ffmpeg_utils import create_ffmpeg_video_writer

        writer = create_ffmpeg_video_writer(dst, min(10, int(fps)), (640, 480))
        for fr in selected:
            img = cv2.imread(fr["image_path"])
            if img is None:
                continue
            if img.shape[1] != 640 or img.shape[0] != 480:
                img = cv2.resize(img, (640, 480))
            writer.stdin.write(np.ascontiguousarray(img).tobytes())
        try:
            writer.stdin.close()
            writer.wait(timeout=30)
        except Exception:
            try:
                writer.kill()
            except Exception:
                pass
        return os.path.isfile(dst) and os.path.getsize(dst) > 0
    except Exception as exc:
        print(f"[SmokeEvents] 帧合成短片失败: {exc}", flush=True)
        return False


def cleanup_session_bulk_frames(session_output_dir: str) -> Dict[str, int]:
    """收尾后清理会话根下大批量帧/切片，保留 events/。"""
    removed = {"dirs": 0, "files": 0}
    if not session_output_dir or not os.path.isdir(session_output_dir):
        return removed
    for name in ("detected_images", "clean_frames", "evidence_frames", "segments"):
        path = os.path.join(session_output_dir, name)
        if not os.path.isdir(path):
            continue
        try:
            count = sum(len(files) for _, _, files in os.walk(path))
            shutil.rmtree(path, ignore_errors=True)
            removed["dirs"] += 1
            removed["files"] += count
        except Exception as exc:
            print(f"[SmokeEvents] 清理 {name} 失败: {exc}", flush=True)
    return removed


def build_download_zip_name(
    record: Dict[str, Any],
    session_output_dir: str = "",
) -> str:
    """日期_车牌_时间戳后六位.zip"""
    date_part = ""
    hhmmss = ""
    detect_time = str(record.get("detectTime") or "")
    if detect_time:
        try:
            dt = datetime.strptime(detect_time[:19], "%Y-%m-%d %H:%M:%S")
            date_part = dt.strftime("%Y-%m-%d")
            hhmmss = dt.strftime("%H%M%S")
        except Exception:
            date_part = detect_time[:10] if len(detect_time) >= 10 else ""

    sess = session_output_dir or record.get("sessionOutputDir") or record.get("outputDir") or ""
    base = os.path.basename(str(sess).rstrip("/\\"))
    m = _SESSION_HHMMSS_RE.search(base)
    if m:
        hhmmss = m.group(1)
    if not date_part and base[:10].count("-") == 2:
        date_part = base[:10]
    if not date_part:
        date_part = datetime.now().strftime("%Y-%m-%d")
    if not hhmmss:
        hhmmss = datetime.now().strftime("%H%M%S")

    plate = (record.get("vlpn") or "无车牌").strip() or "无车牌"
    plate = re.sub(r'[\\/:*?"<>|\s]+', "_", plate)
    return f"{date_part}_{plate}_{hhmmss[-6:]}.zip"


def write_session_events_json(session_output_dir: str, events: List[Dict[str, Any]]) -> None:
    if not session_output_dir:
        return
    try:
        slim = []
        for ev in events:
            slim.append({
                "eventIndex": ev.get("eventIndex"),
                "eventStartSec": ev.get("eventStartSec"),
                "eventEndSec": ev.get("eventEndSec"),
                "eventPeakSec": ev.get("eventPeakSec"),
                "maxLevel": ev.get("maxLevel"),
                "frameCount": ev.get("frameCount"),
            })
        path = os.path.join(session_output_dir, "events.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(slim, f, ensure_ascii=False, indent=2)
    except Exception as exc:
        print(f"[SmokeEvents] 写 events.json 失败: {exc}", flush=True)
