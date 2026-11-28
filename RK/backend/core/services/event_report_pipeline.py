"""多事件收尾流水线：切事件 → 打包媒体 → 一事一报入库 → 平台上报。"""
from __future__ import annotations

import json
import os
import time
import traceback
from typing import Any, Dict, List, Optional

from services.smoke_events import (
    cleanup_session_bulk_frames,
    package_event_media,
    segment_smoke_events,
    write_session_events_json,
)
from services.report_store import create_report
from services.platform_upload import upload_reports_after_detect
from services.trial_meta import build_algorithm_snapshot


def _set_finalize_progress(task_id: str, progress: int, message: str = "") -> None:
    """收尾细进度，避免前端长时间停在 95/96。"""
    try:
        from services.state import task_lock, task_states

        with task_lock:
            t = task_states.get(task_id)
            if not t:
                return
            t["status"] = "finalizing"
            t["progress"] = int(max(0, min(99, progress)))
            if message:
                t["message"] = message
    except Exception:
        pass


def run_multi_event_report_pipeline(
    *,
    task_id: str,
    detect_method: str,
    session_output_dir: str,
    all_smoke_frames: List[Dict[str, Any]],
    fps: float,
    total_frames: int,
    video_name: str = "",
    source_video: str = "",
    segments_dir: str = "",
    vlpn: str = "",
    vlpn_color: str = "",
    readability: Optional[Dict[str, Any]] = None,
    model_path: str = "",
    algorithm_snapshot: Optional[Dict[str, Any]] = None,
    fallback_level: float = 0.0,
    fallback_evidence_frames: Optional[List[Dict[str, Any]]] = None,
    skip_platform_upload: bool = False,
) -> Dict[str, Any]:
    """收尾主入口。返回 {report_ids, events, primary_report_id, ...}。

    skip_platform_upload=True 时仍写本地上报记录，但不调用监管平台上报。
    """
    detect_done_ts = time.time()
    fps = float(fps or 25.0) or 25.0
    session_output_dir = session_output_dir or ""
    os.makedirs(session_output_dir, exist_ok=True) if session_output_dir else None

    _set_finalize_progress(task_id, 96, "正在切分事件并准备打包…")
    snap = algorithm_snapshot or build_algorithm_snapshot(model_path or None)
    from services.state import task_lock, task_states
    with task_lock:
        jcxbh = str((task_states.get(task_id) or {}).get("jcxbh") or "")

    # 1) 切事件
    events = segment_smoke_events(all_smoke_frames or [], fps=fps)
    write_session_events_json(session_output_dir, events)

    # 无黑烟事件时：仍写一条 0 级台账（便于追溯），尽量不造假媒体
    if not events:
        print(
            f"[EventPipeline] task={task_id} 无黑烟事件，创建空结果上报 "
            f"frames={len(all_smoke_frames or [])}",
            flush=True,
        )
        _set_finalize_progress(task_id, 98, "正在写入空结果台账…")
        report = create_report(
            task_id=task_id,
            detect_method=detect_method,
            ringelmann_level=float(fallback_level or 0),
            smoke_frame_count=0,
            total_frames=int(total_frames or 0),
            fps=fps,
            output_dir=session_output_dir,
            video_name=video_name,
            clip_video_path="",
            evidence_frames=fallback_evidence_frames or [],
            task_smoke_clips=[],
            vlpn=vlpn,
            vlpn_color=vlpn_color,
            readability=readability,
            algorithm_snapshot=snap,
            event_index=0,
            event_count=0,
            event_start_sec=0.0,
            event_end_sec=0.0,
            event_peak_sec=0.0,
            session_output_dir=session_output_dir,
            jcxbh=jcxbh,
        )
        report_ids = [report["id"]] if report and report.get("id") is not None else []
        if report_ids and not skip_platform_upload:
            upload_reports_after_detect(
                report_ids,
                session_output_dir=session_output_dir,
                detect_done_ts=detect_done_ts,
            )
        elif report_ids and skip_platform_upload:
            print(
                f"[EventPipeline] task={task_id} 跳过监管平台上报（skip_platform_upload）",
                flush=True,
            )
        cleanup_session_bulk_frames(session_output_dir)
        return {
            "report_ids": report_ids,
            "primary_report_id": report_ids[0] if report_ids else None,
            "events": [],
            "event_count": 0,
        }

    # 2) 每事件打包 + 入库
    report_ids: List[int] = []
    packaged_meta: List[Dict[str, Any]] = []
    event_count = len(events)
    _set_finalize_progress(task_id, 97, f"正在打包媒体（共 {event_count} 个事件）…")

    def _fresh_plate() -> tuple:
        """打包耗时期间 OCR / 批量文件名车牌可能刚写上，入库前再读一次任务状态。"""
        cur_v, cur_c = vlpn, vlpn_color
        try:
            from services.state import task_states, task_lock
            from services.plate_recognizer import is_clear_plate as _ok

            with task_lock:
                t = task_states.get(task_id) or {}
                p = (t.get("plate") or "").strip()
                c = (t.get("plate_color") or "").strip()
                force = bool(
                    t.get("skip_platform_upload")
                    or t.get("source_kind") in ("batch_offline", "http_watch")
                    or t.get("plate_source") in ("manual", "batch_offline", "http_watch")
                )
            if p and (_ok(p) or force):
                cur_v = p
                if c:
                    cur_c = c
        except Exception:
            pass
        return cur_v, cur_c

    def _channel_and_plate() -> tuple:
        use_v, use_c = _fresh_plate()
        ch = 1
        try:
            from services.state import task_states, task_lock

            with task_lock:
                t = task_states.get(task_id) or {}
                ch = int(t.get("smoke_channel") or 1)
                if not use_v:
                    use_v = str(t.get("plate") or "").strip()
        except Exception:
            pass
        return use_v or vlpn or "未知车牌", max(1, ch)

    for ev in events:
        idx = int(ev.get("eventIndex") or (len(packaged_meta) + 1))
        try:
            plate_now, ch_now = _channel_and_plate()
            # 所有来源统一抽检上限 25，避免收尾重抽大量帧拖慢保存
            gallery_max = 25
            _set_finalize_progress(
                task_id, 97, f"正在打包事件 {idx}/{event_count}（抽检图/短片）…"
            )
            pkg = package_event_media(
                ev,
                session_output_dir=session_output_dir,
                event_index=idx,
                fps=fps,
                source_video=source_video,
                segments_dir=segments_dir,
                plate=plate_now,
                smoke_channel=ch_now,
                gallery_max=gallery_max,
            )
        except Exception as exc:
            print(f"[EventPipeline] 事件 {idx} 打包失败: {exc}", flush=True)
            traceback.print_exc()
            continue

        level = float(pkg.get("maxLevel") or ev.get("maxLevel") or fallback_level or 0)
        use_vlpn, use_color = _fresh_plate()
        try:
            _set_finalize_progress(
                task_id, 98, f"正在入库事件 {idx}/{event_count}…"
            )
            report = create_report(
                task_id=task_id,
                detect_method=detect_method,
                ringelmann_level=round(level, 2),
                smoke_frame_count=int(pkg.get("frameCount") or ev.get("frameCount") or 0),
                total_frames=int(total_frames or 0),
                fps=fps,
                output_dir=pkg.get("eventDir") or session_output_dir,
                video_name=video_name,
                clip_video_path=pkg.get("clipPath") or "",
                evidence_frames=pkg.get("evidenceFrames") or [],
                task_smoke_clips=pkg.get("galleryFrames") or [],
                vlpn=use_vlpn,
                vlpn_color=use_color,
                readability=readability,
                algorithm_snapshot=snap,
                event_index=idx,
                event_count=event_count,
                event_start_sec=float(pkg.get("eventStartSec") or 0),
                event_end_sec=float(pkg.get("eventEndSec") or 0),
                event_peak_sec=float(pkg.get("eventPeakSec") or 0),
                session_output_dir=session_output_dir,
                event_clips=pkg.get("clipPaths") or [],
                jcxbh=jcxbh,
            )
            if report and report.get("id") is not None:
                report_ids.append(int(report["id"]))
            packaged_meta.append({
                "eventIndex": idx,
                "reportId": report.get("id") if report else None,
                "maxLevel": level,
                "clipPath": pkg.get("clipPath"),
                "eventDir": pkg.get("eventDir"),
            })
            print(
                f"[EventPipeline] 事件 {idx}/{event_count} 已入库 "
                f"level={level} report_id={report.get('id') if report else None}",
                flush=True,
            )
        except Exception as exc:
            print(f"[EventPipeline] 事件 {idx} 入库失败: {exc}", flush=True)
            traceback.print_exc()

    # 3) 会话根 detection_results 摘要（轻量）
    try:
        summary = {
            "task_id": task_id,
            "detect_method": detect_method,
            "fps": fps,
            "total_frames": total_frames,
            "smoke_index_count": len(all_smoke_frames or []),
            "event_count": event_count,
            "events": packaged_meta,
            "video_name": video_name,
            "vlpn": vlpn,
        }
        with open(
            os.path.join(session_output_dir, "detection_results.json"),
            "w",
            encoding="utf-8",
        ) as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
    except Exception as exc:
        print(f"[EventPipeline] 写 detection_results.json 失败: {exc}", flush=True)

    # 4) 平台上报（mock/http）；批量离线等场景可跳过外发
    if report_ids and not skip_platform_upload:
        try:
            upload_reports_after_detect(
                report_ids,
                session_output_dir=session_output_dir,
                detect_done_ts=detect_done_ts,
            )
        except Exception as exc:
            print(f"[EventPipeline] 平台上报异常: {exc}", flush=True)
            traceback.print_exc()
    elif report_ids and skip_platform_upload:
        print(
            f"[EventPipeline] task={task_id} 跳过监管平台上报（skip_platform_upload） "
            f"reports={len(report_ids)}",
            flush=True,
        )

    # 5) 清理会话根大批量帧/切片，保留 events/
    _set_finalize_progress(task_id, 99, "正在清理中间帧…")
    try:
        removed = cleanup_session_bulk_frames(session_output_dir)
        print(f"[EventPipeline] 会话清理: {removed}", flush=True)
    except Exception as exc:
        print(f"[EventPipeline] 会话清理失败: {exc}", flush=True)

    return {
        "report_ids": report_ids,
        "primary_report_id": report_ids[0] if report_ids else None,
        "events": packaged_meta,
        "event_count": event_count,
    }
