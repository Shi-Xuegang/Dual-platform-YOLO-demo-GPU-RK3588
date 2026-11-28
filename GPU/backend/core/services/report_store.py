"""
上报记录持久化：以 MySQL detect_result / detect_media 为准。

旧版 backend/data/report_records.json 仅作首次启动迁移源，正常运行不再写入。
"""

import os
import json
import time
import random
import threading
from datetime import datetime
from typing import Any, Dict, List, Optional

# 存储文件路径（backend/data，与 plate_*.json 同目录）
from config import BASE_DIR
from services.gallery_sample import (
    DEFAULT_GALLERY_SOFT_MAX as MAX_REPORT_SMOKE_CLIPS,
    select_typical_smoke_clips,
)
_DATA_DIR = os.path.join(BASE_DIR, "data")
_RECORDS_FILE = os.path.join(_DATA_DIR, "report_records.json")
_lock = threading.Lock()
_REPORT_ID_SEQ = 0
_REPORT_ID_SEQ_LOCK = threading.Lock()


def _next_report_id() -> int:
    """毫秒时间戳 * 1000 + 进程内序号，避免同毫秒多事件撞 UNIQUE report_id。"""
    global _REPORT_ID_SEQ
    with _REPORT_ID_SEQ_LOCK:
        _REPORT_ID_SEQ = (_REPORT_ID_SEQ + 1) % 1000
        return int(time.time() * 1000) * 1000 + _REPORT_ID_SEQ


def _load_all() -> List[Dict[str, Any]]:
    """加载全部上报：MySQL 为主；仅当库不可用时才读遗留 JSON。"""
    try:
        from services.heiyan_db import fetch_all_reports, mysql_enabled, ensure_schema
        if mysql_enabled() and ensure_schema():
            return fetch_all_reports()
    except Exception as exc:
        print(f"[ReportStore] MySQL 读取失败，尝试遗留 JSON: {exc}", flush=True)
    try:
        if os.path.isfile(_RECORDS_FILE):
            with open(_RECORDS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, list) else []
    except (json.JSONDecodeError, IOError, OSError):
        pass
    return []


def _save_all(records: List[Dict[str, Any]]):
    """逐条 upsert 到 MySQL（不再写 report_records.json）。"""
    try:
        from services.heiyan_db import upsert_report
        for record in records or []:
            if isinstance(record, dict) and record.get("id") is not None:
                upsert_report(record, slbh=str(record.get("slbh") or ""))
    except Exception as exc:
        print(f"[ReportStore] MySQL 批量保存失败: {exc}", flush=True)


def _generate_inspection_num() -> str:
    """生成受理编号: INS_YYYYMMDDHHMMSS_随机4位"""
    now = datetime.now()
    rand = random.randint(1000, 9999)
    return f"INS_{now.strftime('%Y%m%d%H%M%S')}_{rand}"


def _generate_vin() -> str:
    """生成随机 VIN（17位）"""
    chars = "ABCDEFGHJKLMNPRSTUVWXYZ0123456789"
    return "".join(random.choice(chars) for _ in range(17))


def _calc_flow_k(ringelmann_level: float) -> float:
    """根据林格曼等级模拟光吸收系数 k（m⁻¹）
    林格曼等级 0-5 对应 k 值大致范围 0.1-3.0
    """
    base = 0.3 + ringelmann_level * 0.5
    noise = random.uniform(-0.2, 0.3)
    return round(max(0.1, base + noise), 2)


def _calc_er(flow_k: float) -> float:
    """根据光吸收系数计算排放结果（简化公式）"""
    return round(flow_k * random.uniform(0.8, 1.2), 2)


def _get_plate_info(mode: str) -> Dict[str, str]:
    """读取当前模式的车牌信息"""
    plate_file = os.path.join(_DATA_DIR, f"plate_{mode}.json")
    if os.path.exists(plate_file):
        try:
            with open(plate_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                return {
                    "plate": data.get("plate", ""),
                    "plateColor": data.get("plateColor", "")
                }
        except Exception:
            pass
    return {"plate": "", "plateColor": ""}


def resolve_report_media_path(report_id: int, relpath: str) -> Optional[str]:
    """根据上报记录 outputDir 解析安全文件路径，越界或不存在返回 None。"""
    record = None
    try:
        from services.heiyan_db import fetch_report, mysql_enabled, ensure_schema
        if mysql_enabled() and ensure_schema():
            record = fetch_report(int(report_id))
    except Exception:
        record = None
    if not record:
        with _lock:
            records = _load_all()
        record = next((r for r in records if r.get("id") == report_id), None)
    if not record:
        return None
    output_dir = record.get("outputDir") or ""
    if not output_dir or not os.path.isdir(output_dir):
        return None

    rel = str(relpath or "").replace("\\", "/").lstrip("/")
    if not rel or ".." in rel.split("/"):
        return None

    full = os.path.realpath(os.path.join(output_dir, rel))
    root = os.path.realpath(output_dir)
    try:
        if os.path.commonpath([root, full]) != root:
            return None
    except ValueError:
        return None
    if not os.path.isfile(full):
        return None
    return full


def _level_from_task_clip(fname: str, task_smoke_clips: Optional[List[Dict]]) -> Optional[float]:
    """从任务 smoke_clips 中按文件名/frame_idx 匹配林格曼等级。"""
    if not task_smoke_clips:
        return None
    base = os.path.splitext(fname)[0]  # frame_000012 或 新命名 basename
    frame_idx = None
    if base.startswith("frame_"):
        try:
            frame_idx = int(base.split("_", 1)[1])
        except ValueError:
            frame_idx = None
    for clip in task_smoke_clips:
        c_name = os.path.basename(
            str(clip.get("image_path") or clip.get("imagePath") or clip.get("relPath") or "")
        )
        if c_name and c_name == fname:
            return float(clip.get("ringelmann_level") or clip.get("ringelmannLevel") or 0)
        if frame_idx is not None and clip.get("frame_idx") == frame_idx:
            return float(clip.get("ringelmann_level") or clip.get("ringelmannLevel") or 0)
        cid = str(clip.get("id") or "")
        if cid and (cid == base or cid.endswith(base) or fname in cid):
            return float(clip.get("ringelmann_level") or clip.get("ringelmannLevel") or 0)
    return None

def _prune_unselected_detected_images(
    output_dir: str,
    kept_clips: List[Dict[str, Any]],
) -> int:
    """删除未入选抽检的 detected_images（及同名 clean_frames），节省磁盘。"""
    if not output_dir or not os.path.isdir(output_dir):
        return 0
    detected_dir = os.path.join(output_dir, "detected_images")
    if not os.path.isdir(detected_dir):
        return 0

    keep_names = set()
    for c in kept_clips or []:
        rel = str(c.get("relPath") or "")
        url = str(c.get("imageUrl") or "")
        name = os.path.basename(rel or url.split("?", 1)[0])
        if name:
            keep_names.add(name)

    removed = 0
    clean_dir = os.path.join(output_dir, "clean_frames")
    for fname in os.listdir(detected_dir):
        if not fname.lower().endswith((".jpg", ".jpeg", ".png")):
            continue
        if fname in keep_names:
            continue
        for folder in (detected_dir, clean_dir):
            path = os.path.join(folder, fname)
            if os.path.isfile(path):
                try:
                    os.remove(path)
                    removed += 1
                except OSError:
                    pass
    return removed


def enrich_report_media_urls(record: Dict[str, Any]) -> Dict[str, Any]:
    """把依赖 task_id 的临时图片 URL 改写为持久的 /api/report/file/<id>/...

    并补扫事件目录下的 detected_images / evidence_frames / 黑烟典型片段*.mp4。
    """
    if not record:
        return record
    rid = record.get("id")
    if not rid:
        return record
    output_dir = record.get("outputDir") or ""

    def _rewrite(url: str, default_subdir: str) -> str:
        u = str(url or "")
        if u.startswith(f"/api/report/file/{rid}/"):
            return u
        # 已是相对路径
        if u and not u.startswith("/") and not u.startswith("http"):
            return f"/api/report/file/{rid}/{u.lstrip('/')}"
        fname = os.path.basename(u.split("?", 1)[0])
        if not fname:
            return u
        # 优先用磁盘上真实存在的子目录
        if output_dir:
            for sub in (default_subdir, "detected_images", "evidence_frames", "clean_frames", ""):
                cand = os.path.join(output_dir, sub, fname) if sub else os.path.join(output_dir, fname)
                if os.path.isfile(cand):
                    rel = f"{sub}/{fname}" if sub else fname
                    return f"/api/report/file/{rid}/{rel}"
        return f"/api/report/file/{rid}/{default_subdir}/{fname}"

    for clip in record.get("smokeClips") or []:
        clip["imageUrl"] = _rewrite(clip.get("imageUrl", ""), "detected_images")
    for clip in record.get("evidenceClips") or []:
        clip["imageUrl"] = _rewrite(clip.get("imageUrl", ""), "evidence_frames")

    # 若 smokeClips 为空但磁盘有图，补扫（目录本身已抽检，不再硬截断过狠）
    if output_dir and os.path.isdir(output_dir) and not (record.get("smokeClips") or []):
        detected = os.path.join(output_dir, "detected_images")
        clips = []
        if os.path.isdir(detected):
            for fname in sorted(os.listdir(detected)):
                if fname.lower().endswith((".jpg", ".jpeg", ".png")):
                    clips.append({
                        "id": f"img_{fname}",
                        "imageUrl": f"/api/report/file/{rid}/detected_images/{fname}",
                        "relPath": f"detected_images/{fname}",
                        "timestamp": 0,
                        "confidence": 0,
                        "ringelmannLevel": record.get("ringelmannLevel") or 0,
                    })
        record["smokeClips"] = select_typical_smoke_clips(clips)

    if output_dir and os.path.isdir(output_dir) and not (record.get("evidenceClips") or []):
        ev_dir = os.path.join(output_dir, "evidence_frames")
        evs = []
        if os.path.isdir(ev_dir):
            for fname in sorted(os.listdir(ev_dir)):
                if fname.lower().endswith((".jpg", ".jpeg", ".png")):
                    evs.append({
                        "id": f"ev_{fname}",
                        "imageUrl": f"/api/report/file/{rid}/evidence_frames/{fname}",
                        "timestamp": 0,
                        "confidence": 0,
                        "ringelmannLevel": record.get("ringelmannLevel") or 0,
                    })
        record["evidenceClips"] = evs

    # 补扫短视频：黑烟典型片段*.mp4 → clipUrl / eventClips（持久 report/file）
    if output_dir and os.path.isdir(output_dir):
        clip_files = []
        try:
            for fname in sorted(os.listdir(output_dir)):
                low = fname.lower()
                if low.endswith(".mp4") and ("黑烟" in fname or "典型" in fname or "clip" in low):
                    clip_files.append(fname)
        except OSError:
            clip_files = []
        if clip_files:
            primary = "黑烟典型片段.mp4" if "黑烟典型片段.mp4" in clip_files else clip_files[0]
            record["clipUrl"] = f"/api/report/file/{rid}/{primary}"
            event_clips = []
            for fname in clip_files:
                event_clips.append({
                    "id": f"clip_{fname}",
                    "url": f"/api/report/file/{rid}/{fname}",
                    "name": fname,
                })
            if not (record.get("eventClips") or []):
                record["eventClips"] = event_clips
        elif record.get("clipUrl") and str(record.get("clipUrl")).startswith("/api/detection/"):
            # 禁止依赖已释放的临时链作为主路径
            record["clipUrl"] = ""

    return record


# === 公开 API ===

def create_report(
    task_id: str,
    detect_method: str,
    ringelmann_level: float,
    smoke_frame_count: int,
    total_frames: int,
    fps: float,
    output_dir: str,
    video_name: str = "",
    clip_video_path: str = "",
    evidence_frames: Optional[List[Dict]] = None,
    task_smoke_clips: Optional[List[Dict]] = None,
    vlpn: str = "",
    vlpn_color: str = "",
    readability: Optional[Dict[str, Any]] = None,
    algorithm_snapshot: Optional[Dict[str, Any]] = None,
    evidence_hashes: Optional[List[Dict]] = None,
    event_index: int = 0,
    event_count: int = 0,
    event_start_sec: float = 0.0,
    event_end_sec: float = 0.0,
    event_peak_sec: float = 0.0,
    session_output_dir: str = "",
    event_clips: Optional[List[str]] = None,
    jcxbh: str = "",
) -> Optional[Dict[str, Any]]:
    """检测完成后自动创建上报记录。

    图片 URL 使用 /api/report/file/<report_id>/...，不依赖内存中的 task_states。
    支持多事件字段：eventIndex / sessionOutputDir / eventClips。
    """
    from services.trial_meta import (
        build_algorithm_snapshot, collect_evidence_hashes, write_trial_meta,
    )
    from services.station_config import load_station_config

    # 车牌必须由调用方显式传入（任务上的 OCR / 手填结果）。
    # 禁止回落 plate_*.json，否则会把历史测试车牌写进新记录。
    vlpn = (vlpn or "").strip()
    vlpn_color = (vlpn_color or "").strip()
    station_cfg = load_station_config()

    now = datetime.now()
    check_time = now.strftime("%Y-%m-%d %H:%M:%S")
    # 车检会话：开始/结束来自信号；检测时间=真正开检时刻（排队后）
    signal_start = ""
    signal_end = ""
    detect_started = ""
    try:
        from services.exchange_store import find_session_by_task
        sess = find_session_by_task(task_id)
        if sess:
            signal_start = str(sess.get("start_time") or "").strip()
            signal_end = str(sess.get("end_time") or "").strip()
            detect_started = str(sess.get("detect_start_time") or "").strip()
    except Exception:
        pass
    # 列表「检测时间」= 刚开始检测；无会话时退回本机完成时刻
    detect_time_value = detect_started or check_time
    detect_start = detect_started or check_time

    # 林格曼：优先取证据帧 / 任务片段中的最高值，避免只用部分帧导致偏低
    level = float(ringelmann_level or 0)
    if evidence_frames:
        for ef in evidence_frames:
            level = max(
                level,
                float(ef.get("ringelmann_level") or ef.get("level") or 0),
            )
    if task_smoke_clips:
        for c in task_smoke_clips:
            level = max(
                level,
                float(c.get("ringelmann_level") or c.get("ringelmannLevel") or 0),
            )
    ringelmann_level = round(level, 2)

    flow_k = _calc_flow_k(ringelmann_level)
    er1 = _calc_er(flow_k)
    er2 = _calc_er(flow_k)
    er3 = _calc_er(flow_k)
    era = round((er1 + er2 + er3) / 3, 2)
    el = 1.0
    ed = 1 if era <= el else 0

    report_id = _next_report_id()

    # 收集检测图片（持久 URL）。事件目录已抽检时直接全收；否则再抽检截断。
    smoke_clips_all = []
    detected_images_dir = os.path.join(output_dir or "", "detected_images")
    if os.path.isdir(detected_images_dir):
        for fname in sorted(os.listdir(detected_images_dir)):
            if not fname.lower().endswith((".jpg", ".png", ".jpeg")):
                continue
            per_level = _level_from_task_clip(fname, task_smoke_clips)
            ts = 0.0
            base = os.path.splitext(fname)[0]
            if base.startswith("frame_") and fps and fps > 0:
                try:
                    ts = int(base.split("_", 1)[1]) / float(fps)
                except ValueError:
                    ts = 0.0
            conf = 0.8
            if task_smoke_clips:
                for c in task_smoke_clips:
                    c_base = os.path.basename(
                        str(c.get("image_path") or c.get("imagePath") or c.get("relPath") or "")
                    )
                    match = False
                    if c_base and c_base == fname:
                        match = True
                    elif c.get("frame_idx") is not None and base == f"frame_{int(c['frame_idx']):06d}":
                        match = True
                    if not match:
                        continue
                    conf = float(c.get("confidence") or conf)
                    if c.get("ringelmann_level") is not None or c.get("ringelmannLevel") is not None:
                        try:
                            per_level = float(
                                c.get("ringelmann_level")
                                if c.get("ringelmann_level") is not None
                                else c.get("ringelmannLevel")
                            )
                        except (TypeError, ValueError):
                            pass
                    if c.get("timestamp") is not None:
                        try:
                            ts = float(c.get("timestamp"))
                        except (TypeError, ValueError):
                            pass
                    break
            smoke_clips_all.append({
                "id": f"img_{fname}",
                "imageUrl": f"/api/report/file/{report_id}/detected_images/{fname}",
                "relPath": f"detected_images/{fname}",
                "timestamp": ts,
                "confidence": conf,
                "ringelmannLevel": round(
                    per_level if per_level is not None else ringelmann_level, 2
                ),
            })

    # 事件目录已在打包时抽检；会话根目录再按 0.5s+软顶抽检并清理多余文件
    is_event_dir = ("events" in os.path.normpath(output_dir or "").replace("\\", "/").split("/"))
    if is_event_dir:
        smoke_clips = select_typical_smoke_clips(smoke_clips_all)
    else:
        smoke_clips = select_typical_smoke_clips(smoke_clips_all)
        pruned = _prune_unselected_detected_images(output_dir or "", smoke_clips)
        if pruned:
            print(
                f"[Report] 检测图抽检保留 {len(smoke_clips)}/{len(smoke_clips_all)} 张，"
                f"清理多余文件 {pruned} 个",
                flush=True,
            )
        elif len(smoke_clips) != len(smoke_clips_all):
            print(
                f"[Report] 检测图抽检保留 {len(smoke_clips)}/{len(smoke_clips_all)} 张",
                flush=True,
            )

    # 证据帧
    evidence_clip_urls = []
    if evidence_frames:
        for ef in evidence_frames:
            save_path = ef.get("save_path", "")
            fname = ""
            if save_path:
                fname = os.path.basename(save_path)
            elif ef.get("url"):
                fname = os.path.basename(str(ef.get("url")).split("?", 1)[0])
            if not fname:
                continue
            # 确保证据文件落在 output_dir/evidence_frames
            if save_path and os.path.isfile(save_path):
                dest_dir = os.path.join(output_dir, "evidence_frames")
                os.makedirs(dest_dir, exist_ok=True)
                dest = os.path.join(dest_dir, fname)
                if os.path.realpath(save_path) != os.path.realpath(dest):
                    try:
                        import shutil
                        shutil.copy2(save_path, dest)
                    except Exception:
                        pass
            evidence_clip_urls.append({
                "id": f"ev_{ef.get('frame_idx', 0)}",
                "imageUrl": f"/api/report/file/{report_id}/evidence_frames/{fname}",
                "relPath": f"evidence_frames/{fname}",
                "timestamp": ef.get("timestamp", 0),
                "confidence": ef.get("confidence", 0),
                "ringelmannLevel": round(
                    float(ef.get("ringelmann_level") or ef.get("level") or 0), 2
                ),
            })

    # 检测视频：优先持久 /api/report/file；不再把临时 detection URL 当地久主路径
    video_url = ""
    clip_url = ""
    event_clip_urls: List[Dict[str, Any]] = []
    if clip_video_path and output_dir and os.path.isfile(clip_video_path):
        clip_name = os.path.basename(clip_video_path)
        try:
            rel = os.path.relpath(clip_video_path, output_dir).replace("\\", "/")
            if rel.startswith(".."):
                rel = clip_name
        except ValueError:
            rel = clip_name
        clip_url = f"/api/report/file/{report_id}/{rel}"
        video_url = clip_url
    for p in (event_clips or []):
        if not p or not os.path.isfile(p):
            continue
        fname = os.path.basename(p)
        try:
            rel = os.path.relpath(p, output_dir).replace("\\", "/") if output_dir else fname
            if rel.startswith(".."):
                rel = fname
        except ValueError:
            rel = fname
        event_clip_urls.append({
            "id": f"clip_{fname}",
            "url": f"/api/report/file/{report_id}/{rel}",
            "name": fname,
        })
    if not event_clip_urls and clip_url:
        event_clip_urls.append({
            "id": "clip_primary",
            "url": clip_url,
            "name": os.path.basename(clip_video_path or "clip.mp4"),
        })

    # 一期：算法快照 / 证据哈希 / 可判读状态
    snap = algorithm_snapshot or build_algorithm_snapshot()
    hashes = evidence_hashes
    if hashes is None:
        hashes = collect_evidence_hashes(
            output_dir or "",
            clip_video_path=clip_video_path or "",
            evidence_frames=evidence_frames,
        )
    readability_info = readability if isinstance(readability, dict) else {}
    readability_status = (
        readability_info.get("readabilityStatus")
        or readability_info.get("status")
        or "readable"
    )
    readability_label = readability_info.get("readabilityLabel") or {
        "readable": "可判读",
        "limited": "受限",
        "unreadable": "不可判读",
    }.get(readability_status, readability_status)

    write_trial_meta(
        output_dir or "",
        task_id=task_id,
        detect_method=detect_method,
        readability=readability_info,
        algorithm_snapshot=snap,
        evidence_hashes=hashes,
        extra={
            "ringelmannLevel": ringelmann_level,
            "smokeFrameCount": smoke_frame_count,
            "totalFrames": total_frames,
            "videoName": video_name,
        },
    )

    record = {
        "id": report_id,
        "task_id": task_id,
        "vlpn": vlpn,
        "vlpn_color": vlpn_color,
        "detectTime": detect_time_value,
        "startTime": signal_start,
        "endTime": signal_end,
        "detectMethod": detect_method,
        "jcxbh": str(jcxbh or "").strip(),
        "ringelmannLevel": ringelmann_level,
        "reportStatus": "success",
        "reviewStatus": "pending",
        "reviewReason": "",
        "smokeFrameCount": smoke_frame_count,
        "totalFrames": total_frames,
        "fps": fps,
        "videoName": video_name,
        "outputDir": output_dir,
        "sessionOutputDir": session_output_dir or output_dir,
        "clipVideoPath": clip_video_path,
        "videoUrl": video_url,
        "clipUrl": clip_url,
        "eventClips": event_clip_urls,
        "smokeClips": smoke_clips,
        "evidenceClips": evidence_clip_urls,
        "eventIndex": int(event_index or 0),
        "eventCount": int(event_count or 0),
        "eventStartSec": float(event_start_sec or 0),
        "eventEndSec": float(event_end_sec or 0),
        "eventPeakSec": float(event_peak_sec or 0),
        "platformStatus": "pending",
        "platformMessage": "",
        "platformUploadedAt": "",
        "platformMode": "",
        "platformRequestId": "",
        "readabilityStatus": readability_status,
        "readabilityLabel": readability_label,
        "readability": readability_info,
        "algorithmSnapshot": snap,
        "evidenceHashes": hashes,
        "reportData": {
            "InspectionNum": _generate_inspection_num(),
            "StationCode": station_cfg.get("stationCode") or "31010501",
            "StationName": station_cfg.get("stationName") or "",
            "LineName": station_cfg.get("lineName") or "",
            "VLPN": vlpn,
            "VLPNColor": vlpn_color if vlpn_color else "01",
            "VIN": _generate_vin(),
            "CheckTime": detect_time_value,
            "DetectStartTime": detect_start,
            "DetectEndTime": check_time,
            "SignalStartTime": signal_start,
            "SignalEndTime": signal_end,
            "LPSItem": 1,
            "ER1": er1,
            "ER2": er2,
            "ER3": er3,
            "ERA": era,
            "EL": el,
            "ED": ed,
            "RingelmannLevel": ringelmann_level,
            "Flow_K": flow_k,
            "ReadabilityStatus": readability_status,
            "ModelFile": (snap.get("model") or {}).get("model_file") or "",
            "UnreadableNotice": (
                "画面质量不足，不得将本次结果当作「未检出疑似黑烟」放过，须人工复核或重检。"
                if readability_status == "unreadable" else ""
            ),
        }
    }

    slbh = ""
    try:
        from services.state import task_lock, task_states
        from services.exchange_store import find_session_by_task

        with task_lock:
            task = task_states.get(task_id) or {}
            slbh = str(task.get("exchange_slbh") or "")
            if not record.get("jcxbh") and task.get("jcxbh"):
                record["jcxbh"] = str(task.get("jcxbh") or "")
            ch = int(task.get("smoke_channel") or 0)
            if ch > 0:
                record["smokeChannel"] = ch
            if task.get("nvr_id") is not None:
                record["nvrId"] = task.get("nvr_id")
            if task.get("channel_label"):
                record["channelLabel"] = str(task.get("channel_label"))
        sess = find_session_by_task(task_id)
        if sess:
            if not slbh:
                slbh = str(sess.get("slbh") or "")
            if not record.get("jcxbh") and sess.get("jcxbh"):
                record["jcxbh"] = str(sess.get("jcxbh") or "")
            # 历史任务无 smoke_channel 时，按会话 task_ids 顺序补通道号
            if not record.get("smokeChannel"):
                tids = [str(t) for t in (sess.get("task_ids") or []) if t]
                if str(task_id) in tids:
                    record["smokeChannel"] = tids.index(str(task_id)) + 1
            if not record.get("nvrId"):
                nids = list(sess.get("nvr_ids") or [])
                ch = int(record.get("smokeChannel") or 0)
                if ch > 0 and ch <= len(nids):
                    record["nvrId"] = nids[ch - 1]
        if slbh:
            record["slbh"] = slbh
        if record.get("smokeChannel") and not record.get("channelLabel"):
            record["channelLabel"] = f"通道{int(record['smokeChannel'])}"
    except Exception:
        pass

    with _lock:
        try:
            from services.heiyan_db import upsert_report
            upsert_report(record, slbh=slbh)
        except Exception as exc:
            print(f"[ReportStore] MySQL 写入失败: {exc}", flush=True)

    return record


def update_report_plate_by_task(
    task_id: str,
    plate: str,
    plate_color: str = "",
) -> bool:
    """检测完成后补写/纠正上报记录中的车牌（OCR 晚于 create_report 时使用）。

    仅改写该 task_id 的记录并 upsert 命中行，禁止全表回写，
    避免一次手填车牌把其它任务的车牌一起覆盖。
    """
    plate = (plate or "").strip()
    tid = str(task_id or "").strip()
    if not tid or not plate:
        return False
    plate_color = (plate_color or "").strip()

    with _lock:
        records = _load_all()
        touched: List[Dict[str, Any]] = []
        for r in records:
            if str(r.get("task_id") or "").strip() != tid:
                continue
            old = (r.get("vlpn") or "").strip()
            # 空车牌、占位、或与本次 OCR/手填不一致时，以本次任务车牌为准
            if (not old) or old in ("未识别", "无车牌", "无更新车牌", "未知车牌") or old != plate:
                r["vlpn"] = plate
                if plate_color:
                    r["vlpn_color"] = plate_color
                rd = r.get("reportData")
                if isinstance(rd, dict):
                    rd["VLPN"] = plate
                    if plate_color:
                        rd["VLPNColor"] = plate_color
                touched.append(r)
        changed = bool(touched)

    if changed:
        try:
            from services.heiyan_db import upsert_report
            for r in touched:
                upsert_report(r, slbh=str(r.get("slbh") or ""))
        except Exception as exc:
            print(f"[ReportStore] MySQL 同步车牌失败: {exc}", flush=True)
    return changed


def update_task_output_paths(task_id: str, old_dir: str, new_dir: str) -> bool:
    """结果目录改名（加车牌后缀）后，同步修正该任务上报记录里的绝对路径。

    报告媒体通过 outputDir 解析磁盘文件，目录改名后必须一并更新，
    否则上报记录复核页的图片/视频会 404。
    """
    if not task_id or not old_dir or not new_dir or old_dir == new_dir:
        return False

    def _reprefix(value: str) -> str:
        if not isinstance(value, str) or not value:
            return value
        if value == old_dir or value.startswith(old_dir + os.sep):
            return new_dir + value[len(old_dir):]
        return value

    with _lock:
        records = _load_all()
        changed = False
        for r in records:
            if r.get("task_id") != task_id:
                continue
            new_out = _reprefix(r.get("outputDir", ""))
            if new_out != r.get("outputDir"):
                r["outputDir"] = new_out
                changed = True
            new_clip = _reprefix(r.get("clipVideoPath", ""))
            if new_clip != r.get("clipVideoPath"):
                r["clipVideoPath"] = new_clip
                changed = True
        if changed:
            _save_all(records)
    return changed


def _group_reports_by_task(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """同一 task_id 多事件合并为一行；保留最高等级事件为展示代表。"""
    import copy

    groups: Dict[str, List[Dict[str, Any]]] = {}
    singles: List[Dict[str, Any]] = []
    order: List[str] = []

    for r in records:
        tid = str(r.get("task_id") or "").strip()
        if not tid:
            singles.append(copy.deepcopy(r))
            continue
        if tid not in groups:
            groups[tid] = []
            order.append(tid)
        groups[tid].append(r)

    merged: List[Dict[str, Any]] = []
    for tid in order:
        items = groups[tid]
        items_sorted = sorted(
            items,
            key=lambda x: (
                int(x.get("eventIndex") or 0),
                str(x.get("detectTime") or ""),
            ),
        )
        # 代表行：林格曼最高；并列取 eventIndex 最小
        primary = max(
            items_sorted,
            key=lambda x: (
                float(x.get("ringelmannLevel") or 0),
                -int(x.get("eventIndex") or 0),
            ),
        )
        row = copy.deepcopy(primary)
        sibling_ids = [int(x["id"]) for x in items_sorted if x.get("id") is not None]
        sibling_events = []
        for x in items_sorted:
            sibling_events.append({
                "id": x.get("id"),
                "eventIndex": int(x.get("eventIndex") or 0),
                "eventCount": int(x.get("eventCount") or len(items_sorted)),
                "ringelmannLevel": x.get("ringelmannLevel") or 0,
                "eventStartSec": x.get("eventStartSec"),
                "eventEndSec": x.get("eventEndSec"),
                "eventPeakSec": x.get("eventPeakSec"),
                "detectTime": x.get("detectTime"),
            })
        row["groupSize"] = len(items_sorted)
        row["eventCount"] = max(
            int(primary.get("eventCount") or 0),
            len(items_sorted),
        )
        row["eventIndex"] = 0  # 列表用「共 N 段」展示
        row["siblingIds"] = sibling_ids
        row["siblingEvents"] = sibling_events
        # 合并行平台状态：全部 success 才算 success
        statuses = [str(x.get("platformStatus") or "") for x in items_sorted]
        if statuses and all(s == "success" for s in statuses):
            row["platformStatus"] = "success"
        elif any(s == "failed" for s in statuses):
            row["platformStatus"] = "failed"
        else:
            row["platformStatus"] = primary.get("platformStatus") or "pending"
        merged.append(row)

    # 无 task_id 的旧记录保持单行，按原 detectTime 插入风格：追加在合并结果后按时间再排
    for s in singles:
        s.setdefault("groupSize", 1)
        s.setdefault("siblingIds", [s["id"]] if s.get("id") is not None else [])
        s.setdefault("siblingEvents", [])
        merged.append(s)

    merged.sort(key=lambda x: str(x.get("detectTime") or ""), reverse=True)
    return merged


def _channel_sort_key(row: Dict[str, Any]) -> tuple:
    ch = int(row.get("smokeChannel") or 0)
    return (ch if ch > 0 else 999, str(row.get("detectTime") or ""), str(row.get("task_id") or ""))


def _build_channel_entry(row: Dict[str, Any], fallback_index: int) -> Dict[str, Any]:
    idx = int(row.get("smokeChannel") or fallback_index)
    label = str(row.get("channelLabel") or "").strip() or f"通道{idx}"
    sibling_ids = row.get("siblingIds")
    if not isinstance(sibling_ids, list):
        sibling_ids = [row["id"]] if row.get("id") is not None else []
    return {
        "channelIndex": idx,
        "channelLabel": label,
        "task_id": row.get("task_id") or "",
        "reportId": row.get("id"),
        "ringelmannLevel": row.get("ringelmannLevel") or 0,
        "eventCount": int(row.get("eventCount") or row.get("groupSize") or 1),
        "groupSize": int(row.get("groupSize") or 1),
        "siblingEvents": list(row.get("siblingEvents") or []),
        "siblingIds": [int(x) for x in sibling_ids if x is not None],
        "detectTime": row.get("detectTime"),
        "nvrId": row.get("nvrId"),
        "readabilityLabel": row.get("readabilityLabel") or "",
        "readabilityStatus": row.get("readabilityStatus") or "",
    }


def _enrich_channel_meta_from_session(rows: List[Dict[str, Any]]) -> None:
    """用会话 task_ids / nvr_ids 补齐历史双路记录的通道号。"""
    try:
        from services.exchange_store import list_sessions
        sessions = {
            str(s.get("slbh") or "").strip(): s
            for s in list_sessions(200)
            if str(s.get("slbh") or "").strip()
        }
    except Exception:
        return
    for row in rows:
        slbh = str(row.get("slbh") or "").strip()
        if not slbh:
            continue
        sess = sessions.get(slbh)
        if not sess:
            continue
        tid = str(row.get("task_id") or "").strip()
        tids = [str(t) for t in (sess.get("task_ids") or []) if t]
        if tid and tid in tids and not row.get("smokeChannel"):
            row["smokeChannel"] = tids.index(tid) + 1
        ch = int(row.get("smokeChannel") or 0)
        nids = list(sess.get("nvr_ids") or [])
        if ch > 0 and not row.get("nvrId") and ch <= len(nids):
            row["nvrId"] = nids[ch - 1]
        if ch > 0 and not row.get("channelLabel"):
            row["channelLabel"] = f"通道{ch}"


def _group_reports_by_slbh(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """同一受理号下多路（多 task）合并为一行；视频单路 / 无 slbh 不受影响。

    列表展示取林格曼最高一路为代表；channels 供详情切换各通道。
    """
    import copy

    _enrich_channel_meta_from_session(records)

    groups: Dict[str, List[Dict[str, Any]]] = {}
    order: List[str] = []
    no_slbh: List[Dict[str, Any]] = []

    for r in records:
        slbh = str(r.get("slbh") or "").strip()
        if not slbh:
            r.setdefault("channelCount", 1)
            r.setdefault("channels", [])
            no_slbh.append(r)
            continue
        if slbh not in groups:
            groups[slbh] = []
            order.append(slbh)
        groups[slbh].append(r)

    merged: List[Dict[str, Any]] = []
    for slbh in order:
        items = groups[slbh]
        if len(items) <= 1:
            row = items[0]
            row.setdefault("channelCount", 1)
            # 单路也带一条 channels，方便详情统一渲染（视频通常只有 1）
            if not row.get("channels"):
                entry = _build_channel_entry(row, 1)
                entry["isPrimary"] = True
                row["channels"] = [entry] if row.get("detectMethod") == "camera" else []
            merged.append(row)
            continue

        items_sorted = sorted(items, key=_channel_sort_key)
        primary = max(
            items_sorted,
            key=lambda x: (
                float(x.get("ringelmannLevel") or 0),
                -int(x.get("smokeChannel") or 99),
            ),
        )
        row = copy.deepcopy(primary)
        channels: List[Dict[str, Any]] = []
        all_ids: List[int] = []
        for i, x in enumerate(items_sorted):
            entry = _build_channel_entry(x, i + 1)
            entry["isPrimary"] = x.get("id") == primary.get("id")
            channels.append(entry)
            all_ids.extend(entry.get("siblingIds") or [])
        row["channels"] = channels
        row["channelCount"] = len(channels)
        row["allChannelSiblingIds"] = list(dict.fromkeys(all_ids))
        # 列表「事件」仍看代表通道的段数；双路用 channelCount 区分
        merged.append(row)

    merged.extend(no_slbh)
    merged.sort(key=lambda x: str(x.get("detectTime") or ""), reverse=True)
    return merged


def _attach_channels_to_detail(
    target: Dict[str, Any], records: List[Dict[str, Any]]
) -> None:
    """详情：同 slbh 下各 task 代表行组成 channels，便于前端切换。"""
    import copy

    slbh = str(target.get("slbh") or "").strip()
    if not slbh:
        target.setdefault("channelCount", 1)
        target.setdefault("channels", [])
        return

    same = [r for r in records if str(r.get("slbh") or "").strip() == slbh]
    _enrich_channel_meta_from_session(same)
    # 每个 task 取林格曼最高事件作为通道代表
    by_task: Dict[str, List[Dict[str, Any]]] = {}
    for r in same:
        tid = str(r.get("task_id") or "").strip() or f"_id_{r.get('id')}"
        by_task.setdefault(tid, []).append(r)

    reps: List[Dict[str, Any]] = []
    for tid, items in by_task.items():
        items_sorted = sorted(
            items,
            key=lambda x: (
                int(x.get("eventIndex") or 0),
                str(x.get("detectTime") or ""),
            ),
        )
        primary = max(
            items_sorted,
            key=lambda x: (
                float(x.get("ringelmannLevel") or 0),
                -int(x.get("eventIndex") or 0),
            ),
        )
        rep = copy.deepcopy(primary)
        sibling_events = []
        sibling_ids = []
        for x in items_sorted:
            sibling_events.append({
                "id": x.get("id"),
                "eventIndex": int(x.get("eventIndex") or 0),
                "eventCount": int(x.get("eventCount") or len(items_sorted)),
                "ringelmannLevel": x.get("ringelmannLevel") or 0,
                "eventStartSec": x.get("eventStartSec"),
                "eventEndSec": x.get("eventEndSec"),
                "eventPeakSec": x.get("eventPeakSec"),
                "detectTime": x.get("detectTime"),
            })
            if x.get("id") is not None:
                sibling_ids.append(int(x["id"]))
        rep["siblingEvents"] = sibling_events
        rep["siblingIds"] = sibling_ids
        rep["groupSize"] = len(items_sorted)
        reps.append(rep)

    if len(reps) <= 1:
        target["channelCount"] = 1
        if reps and target.get("detectMethod") == "camera":
            entry = _build_channel_entry(reps[0], int(target.get("smokeChannel") or 1))
            entry["isPrimary"] = True
            target["channels"] = [entry]
        else:
            target["channels"] = []
        return

    reps_sorted = sorted(reps, key=_channel_sort_key)
    push_primary = max(
        reps_sorted,
        key=lambda x: (
            float(x.get("ringelmannLevel") or 0),
            -int(x.get("smokeChannel") or 99),
        ),
    )
    channels = []
    all_ids: List[int] = []
    for i, x in enumerate(reps_sorted):
        entry = _build_channel_entry(x, i + 1)
        # 「主推」= 推送选用的林格曼更高一路，与当前正在查看的通道无关
        entry["isPrimary"] = x.get("id") == push_primary.get("id")
        channels.append(entry)
        all_ids.extend(entry.get("siblingIds") or [])
    target["channels"] = channels
    target["channelCount"] = len(channels)
    target["allChannelSiblingIds"] = list(dict.fromkeys(all_ids))
    if not target.get("smokeChannel"):
        for c in channels:
            if c.get("reportId") == target.get("id") or str(c.get("task_id")) == str(
                target.get("task_id") or ""
            ):
                target["smokeChannel"] = c.get("channelIndex")
                target["channelLabel"] = c.get("channelLabel")
                break
    # 当前查看记录补全通道标签
    if not target.get("channelLabel") and target.get("smokeChannel"):
        target["channelLabel"] = f"通道{int(target['smokeChannel'])}"


def _merge_report_sources() -> List[Dict[str, Any]]:
    """上报列表以 MySQL 为准。"""
    with _lock:
        rows = list(_load_all())
    rows.sort(key=lambda x: str(x.get("detectTime") or ""), reverse=True)
    return rows


def _pending_session_row_id(slbh: str) -> int:
    """进行中会话在列表里的稳定负 id（避免与真实 report id 冲突）。"""
    import zlib
    n = zlib.crc32(str(slbh or "").encode("utf-8")) & 0x7FFFFFFF
    return -n if n else -1


def _enrich_reports_with_exchange(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """把车检会话并进上报列表：

    - 已有报表：补 endTime；若会话尚未结束则 opsLocked
    - JC010 已到、尚无报表：插入进行中行（操作仅展示不可点）
    """
    try:
        from services.exchange_store import (
            FX_QUEUE,
            FX_RUNNING,
            FX_START,
            FXFS_CAMERA,
            list_sessions,
        )
    except Exception:
        for r in records:
            r.setdefault("startTime", r.get("startTime") or "")
            r.setdefault("endTime", r.get("endTime") or "")
            r.setdefault("opsLocked", False)
            r.setdefault("sessionPending", False)
        return records

    sessions = list_sessions(200)
    by_slbh = {
        str(s.get("slbh") or "").strip(): s
        for s in sessions
        if str(s.get("slbh") or "").strip()
    }
    reported_slbh = {
        str(r.get("slbh") or "").strip()
        for r in records
        if str(r.get("slbh") or "").strip()
    }
    active_fx = {FX_QUEUE, FX_START, FX_RUNNING}

    out: List[Dict[str, Any]] = []
    for r in records:
        row = dict(r)
        slbh = str(row.get("slbh") or "").strip()
        sess = by_slbh.get(slbh) if slbh else None
        end_time = ""
        start_time = str(row.get("startTime") or "").strip()
        fxzt = ""
        if sess:
            end_time = str(sess.get("end_time") or "").strip()
            fxzt = str(sess.get("fxzt") or "").strip()
            if not start_time:
                start_time = str(sess.get("start_time") or "").strip()
            # 会话已开检但报表尚无 detect_start 时，列表用会话开检时刻
            if not str(row.get("detectTime") or "").strip() and sess.get("detect_start_time"):
                row["detectTime"] = str(sess.get("detect_start_time") or "")
        row["startTime"] = start_time
        row["endTime"] = end_time or str(row.get("endTime") or "")
        # 历史数据不回填；无结束时间保持空，前端显示 —
        open_sess = bool(sess) and (fxzt in active_fx) and not end_time
        row["opsLocked"] = open_sess
        row["sessionPending"] = False
        row["fxzt"] = fxzt or str(row.get("fxzt") or "")
        out.append(row)

    pending_rows: List[Dict[str, Any]] = []
    for slbh, sess in by_slbh.items():
        if slbh in reported_slbh:
            continue
        fxzt = str(sess.get("fxzt") or "").strip()
        end_time = str(sess.get("end_time") or "").strip()
        # 仅展示进行中（未出正式报表）的受理
        if fxzt not in active_fx and end_time:
            continue
        if fxzt not in active_fx and not end_time:
            # 异常残留等仍可展示为不可点
            pass
        if fxzt not in active_fx:
            continue
        fxfs = str(sess.get("fxfs") or "").strip()
        method = "camera" if fxfs == FXFS_CAMERA else "video"
        start_time = str(sess.get("start_time") or "").strip()
        detect_started = str(sess.get("detect_start_time") or "").strip()
        pending_rows.append({
            "id": _pending_session_row_id(slbh),
            "vlpn": str(sess.get("hphm") or ""),
            "jcxbh": str(sess.get("jcxbh") or ""),
            "slbh": slbh,
            "startTime": start_time,
            "endTime": end_time,
            "detectTime": detect_started,
            "detectMethod": method,
            "ringelmannLevel": 0,
            "reportStatus": "pending",
            "reviewStatus": "pending",
            "readabilityLabel": "—",
            "readabilityStatus": "",
            "pushStatus": "",
            "pushMessage": "",
            "opsLocked": True,
            "sessionPending": True,
            "fxzt": fxzt,
            "groupSize": 1,
            "eventCount": 0,
            "smokeClips": [],
            "evidenceClips": [],
            "reportData": {},
        })

    merged = pending_rows + out
    merged.sort(
        key=lambda x: str(x.get("detectTime") or x.get("endTime") or ""),
        reverse=True,
    )
    return merged


def _load_reports_for_list(
    date_start: str = "",
    date_end: str = "",
    vlpn: str = "",
    detect_method: str = "",
    review_status: str = "",
    report_status: str = "",
    jcxbh: str = "",
    push_status: str = "",
) -> List[Dict[str, Any]]:
    """列表数据源：优先 MySQL 轻量条件查询；失败再退全量。"""
    ds = str(date_start or "").strip()
    de = str(date_end or "").strip()
    # 无日期时默认近 90 天，避免误拉全库
    if not ds and not de:
        from datetime import datetime, timedelta
        de = datetime.now().strftime("%Y-%m-%d")
        ds = (datetime.now() - timedelta(days=90)).strftime("%Y-%m-%d")
    try:
        from services.heiyan_db import fetch_reports_list_light, mysql_enabled, ensure_schema
        if mysql_enabled() and ensure_schema():
            rows = fetch_reports_list_light(
                date_start=ds,
                date_end=de,
                vlpn=vlpn,
                detect_method=detect_method,
                review_status=review_status if review_status != "pending" else "",
                report_status=report_status,
                jcxbh=jcxbh,
                push_status=push_status,
            )
            return rows
    except Exception as exc:
        print(f"[ReportStore] 轻量列表失败，回退全量: {exc}", flush=True)
    return list(_merge_report_sources())


def get_reports(
    page: int = 1,
    page_size: int = 10,
    date_start: str = "",
    date_end: str = "",
    vlpn: str = "",
    detect_method: str = "",
    review_status: str = "",
    report_status: str = "",
    jcxbh: str = "",
    push_status: str = "",
    group_by_task: bool = True,
) -> Dict[str, Any]:
    """分页查询上报记录。默认按 task 合并多事件为一行。

    列表走轻量查询（按日期等条件缩小集合），再内存合并/分页；
    不再每次把全库 report_json 灌进内存。
    """
    records = _enrich_reports_with_exchange(
        _load_reports_for_list(
            date_start=date_start,
            date_end=date_end,
            vlpn=vlpn,
            detect_method=detect_method,
            review_status=review_status,
            report_status=report_status,
            jcxbh=jcxbh,
            push_status=push_status,
        )
    )

    # 二次过滤：进行中占位行、以及轻量查询未覆盖的边界条件
    filtered = records
    if date_start:
        filtered = [
            r for r in filtered
            if str(r.get("detectTime") or "")[:10] >= date_start
            or (r.get("sessionPending") and not str(r.get("detectTime") or ""))
            or (
                r.get("sessionPending")
                and str(r.get("startTime") or "")[:10] >= date_start
            )
        ]
    if date_end:
        filtered = [
            r for r in filtered
            if str(r.get("detectTime") or "9999")[:10] <= date_end
            or r.get("sessionPending")
        ]
    if vlpn:
        filtered = [r for r in filtered if vlpn.lower() in r.get("vlpn", "").lower()]
    if detect_method:
        filtered = [r for r in filtered if r.get("detectMethod") == detect_method]
    if review_status:
        filtered = [
            r for r in filtered
            if r.get("reviewStatus") == review_status
            or (r.get("sessionPending") and review_status == "pending")
        ]
    if report_status:
        if report_status == "pending":
            filtered = [r for r in filtered if r.get("sessionPending") or r.get("reportStatus") == "pending"]
        else:
            filtered = [
                r for r in filtered
                if r.get("reportStatus") == report_status and not r.get("sessionPending")
            ]
    if push_status:
        want_push = str(push_status).strip().lower()
        filtered = [
            r for r in filtered
            if str(r.get("pushStatus") or "").strip().lower() == want_push
        ]
    if jcxbh:
        want = str(jcxbh).strip()
        if want in ("1", "2", "3"):
            want = want.zfill(2)
        filtered = [r for r in filtered if str(r.get("jcxbh") or "") == want]

    if group_by_task:
        pending = [r for r in filtered if r.get("sessionPending")]
        rest = [r for r in filtered if not r.get("sessionPending")]
        rest = _group_reports_by_slbh(_group_reports_by_task(rest))
        filtered = pending + rest
        filtered.sort(
            key=lambda x: str(x.get("detectTime") or x.get("endTime") or x.get("startTime") or ""),
            reverse=True,
        )

    total = len(filtered)
    start = (page - 1) * page_size
    paged = filtered[start:start + page_size]
    # 列表响应再剃掉可能残留的重字段
    slim: List[Dict[str, Any]] = []
    drop_keys = (
        "smokeClips", "evidenceClips", "eventClips", "evidenceHashes",
        "algorithmSnapshot", "readability", "clipVideoPath", "outputDir",
        "sessionOutputDir",
    )
    for row in paged:
        item = dict(row)
        for k in drop_keys:
            item.pop(k, None)
        rd = item.get("reportData")
        if isinstance(rd, dict) and len(rd) > 12:
            item["reportData"] = {
                "VLPN": rd.get("VLPN"),
                "RingelmannLevel": rd.get("RingelmannLevel"),
                "Flow_K": rd.get("Flow_K"),
                "ED": rd.get("ED"),
            }
        slim.append(item)

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "records": slim,
    }


def get_report_detail(report_id: int) -> Optional[Dict[str, Any]]:
    """获取单条记录详情（并改写媒体 URL；附带同 task 的 siblingEvents）。

    按 id/task/slbh 定点查库，避免每次详情都拉全库（记录多时会明显变慢）。
    """
    import copy

    target = None
    records_for_channels: List[Dict[str, Any]] = []
    try:
        from services.heiyan_db import (
            fetch_report,
            fetch_reports_by_task_id,
            fetch_reports_by_slbh,
            mysql_enabled,
            ensure_schema,
        )
        if mysql_enabled() and ensure_schema():
            target = fetch_report(int(report_id))
            if target:
                target = copy.deepcopy(target)
                tid = str(target.get("task_id") or "").strip()
                slbh = str(target.get("slbh") or "").strip()
                if slbh:
                    records_for_channels = fetch_reports_by_slbh(slbh) or []
                elif tid:
                    records_for_channels = fetch_reports_by_task_id(tid) or []
                else:
                    records_for_channels = [target]
    except Exception as exc:
        print(f"[ReportStore] 定点详情查询失败，回退全量: {exc}", flush=True)
        target = None

    if not target:
        records = _merge_report_sources()
        for r in records:
            if r.get("id") == report_id:
                target = copy.deepcopy(r)
                break
        if not target:
            return None
        records_for_channels = records

    tid = str(target.get("task_id") or "").strip()
    siblings = []
    if tid:
        same = [
            r for r in records_for_channels
            if str(r.get("task_id") or "") == tid
        ]
        if not same:
            try:
                from services.heiyan_db import fetch_reports_by_task_id
                same = fetch_reports_by_task_id(tid) or []
            except Exception:
                same = [target]
        same.sort(key=lambda x: (int(x.get("eventIndex") or 0), str(x.get("detectTime") or "")))
        for x in same:
            siblings.append({
                "id": x.get("id"),
                "eventIndex": int(x.get("eventIndex") or 0),
                "eventCount": int(x.get("eventCount") or len(same)),
                "ringelmannLevel": x.get("ringelmannLevel") or 0,
                "eventStartSec": x.get("eventStartSec"),
                "eventEndSec": x.get("eventEndSec"),
                "eventPeakSec": x.get("eventPeakSec"),
                "detectTime": x.get("detectTime"),
            })
        target["siblingEvents"] = siblings
        target["siblingIds"] = [int(s["id"]) for s in siblings if s.get("id") is not None]
        target["groupSize"] = len(siblings)
        if not target.get("eventCount"):
            target["eventCount"] = len(siblings)
    else:
        target["siblingEvents"] = []
        target["siblingIds"] = [report_id]
        target["groupSize"] = 1

    _attach_channels_to_detail(target, records_for_channels or [target])
    return enrich_report_media_urls(target)


def update_report_platform_status(
    report_id: int,
    platformStatus: str = "",
    platformMessage: str = "",
    platformUploadedAt: str = "",
    platformMode: str = "",
    platformRequestId: str = "",
    **_extra,
) -> Optional[Dict[str, Any]]:
    """回写监管平台上报状态字段。"""
    with _lock:
        records = _load_all()
        for r in records:
            if r.get("id") == report_id:
                r["platformStatus"] = platformStatus
                r["platformMessage"] = platformMessage
                r["platformUploadedAt"] = platformUploadedAt
                r["platformMode"] = platformMode
                r["platformRequestId"] = platformRequestId
                _save_all(records)
                return r
    return None


def update_review(report_id: int, action: str, reason: str = "") -> Optional[Dict[str, Any]]:
    """更新复核状态（只写当前一条，禁止全表 upsert，否则会上百条时卡住「提交复核」）。"""
    try:
        rid = int(report_id)
    except (TypeError, ValueError):
        return None
    reason_val = reason if action == "incorrect" else ""

    updated: Optional[Dict[str, Any]] = None
    # 优先单条读取，避免为改一个字段把全表拉出再整表写回
    try:
        from services.heiyan_db import fetch_report, mysql_enabled, ensure_schema
        if mysql_enabled() and ensure_schema():
            row = fetch_report(rid)
            if isinstance(row, dict) and row.get("id") is not None:
                updated = dict(row)
    except Exception as exc:
        print(f"[ReportStore] 单条读取复核记录失败: {exc}", flush=True)

    if updated is None:
        with _lock:
            records = _load_all()
            for r in records:
                try:
                    if int(r.get("id") or 0) == rid:
                        updated = dict(r)
                        break
                except (TypeError, ValueError):
                    continue

    if updated is None:
        return None

    updated["reviewStatus"] = action
    updated["reviewReason"] = reason_val
    try:
        from services.heiyan_db import update_report_fields
        update_report_fields(rid, {
            "reviewStatus": action,
            "reviewReason": reason_val,
            "report_json": updated,
        })
    except Exception as exc:
        print(f"[ReportStore] MySQL 同步复核失败: {exc}", flush=True)
        return None
    return updated


def get_error_samples(review_status: str = "incorrect") -> List[Dict[str, Any]]:
    """获取复核样本库记录。

    review_status:
      - incorrect：已标记错误（默认，错误样本库）
      - correct：人工复核标记正确
    """
    status = (review_status or "incorrect").strip() or "incorrect"
    with _lock:
        records = _load_all()
    return [r for r in records if r.get("reviewStatus") == status]


def delete_reports(ids: List[int]) -> int:
    """批量删除台账（只删 MySQL，不删 outputs 磁盘文件）。"""
    id_list = [int(i) for i in (ids or []) if i is not None]
    if not id_list:
        return 0
    try:
        from services.heiyan_db import delete_reports as db_delete
        db_delete(id_list)
        return len(id_list)
    except Exception as exc:
        print(f"[ReportStore] MySQL 删除失败: {exc}", flush=True)
        return 0


def delete_report(report_id: int) -> bool:
    """删除单条记录（仅去台账，不删磁盘）"""
    return delete_reports([report_id]) > 0


def get_reports_by_task(task_id: str) -> List[Dict[str, Any]]:
    """按 task_id 取全部上报记录（多事件时多条）。"""
    tid = str(task_id or "").strip()
    if not tid:
        return []
    with _lock:
        records = _load_all()
    return [r for r in records if str(r.get("task_id") or "") == tid]


def get_report_count() -> int:
    """获取总记录数"""
    with _lock:
        records = _load_all()
    return len(records)
