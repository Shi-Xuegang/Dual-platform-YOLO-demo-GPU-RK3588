"""离线视频共用检测队列（usb 批量 + http_watch）。

下载/扫盘可并行；YOLO 检测按 maxInferConcurrent（1～6，默认 3，与摄像头一致）多 worker 并行。
"""
from __future__ import annotations

import os
import threading
import time
import traceback
import uuid
from collections import deque
from typing import Any, Callable, Deque, Dict, List, Optional

from config import find_model
from engines import is_inference_available, inference_unavailable_hint
from services.state import task_lock, task_states, yolo_config

try:
    from business_log import blog
except Exception:  # pragma: no cover
    def blog(module, event, msg="", **fields):  # type: ignore
        print(f"[{module}] {event} {msg}", flush=True)

_lock = threading.RLock()
_workers: List[threading.Thread] = []
_queue: Deque[Dict[str, Any]] = deque()
# task_id -> {source, name, plate, jobId, stop: Event}
_active: Dict[str, Dict[str, Any]] = {}
# 已出队、尚未挂到 task_id 的任务（等待 GPU / 启动中），便于按来源停止
_staging: Dict[str, Dict[str, Any]] = {}

_status: Dict[str, Any] = {
    "state": "idle",  # idle | running | stopping
    "message": "",
    "currentSource": "",
    "currentFile": "",
    "currentTaskId": "",
    "pending": 0,
    "done": 0,
    "failed": 0,
    "errors": [],
    "queue": [],  # [{source, name, plate}]
    "running": [],  # [{source, name, plate, taskId}]
    "maxWorkers": 3,
    "workers": 0,
    "startedAt": "",
    "finishedAt": "",
}


def _broadcast_noop(_task_id: str, _message: dict) -> None:
    return None


def _worker_limit() -> int:
    """与摄像头共用 maxInferConcurrent（1～6）。"""
    try:
        from services.infer_pool import _load_limit

        return int(_load_limit())
    except Exception:
        try:
            from services.exchange_store import load_exchange_config

            n = int(load_exchange_config().get("maxInferConcurrent") or 3)
            return max(1, min(6, n))
        except Exception:
            return 3


def _snapshot_running() -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    for _job_id, info in list(_staging.items()):
        out.append(
            {
                "taskId": "",
                "source": str(info.get("source") or ""),
                "name": str(info.get("name") or ""),
                "plate": str(info.get("plate") or ""),
                "phase": "starting",
            }
        )
    for tid, info in list(_active.items()):
        out.append(
            {
                "taskId": str(tid),
                "source": str(info.get("source") or ""),
                "name": str(info.get("name") or ""),
                "plate": str(info.get("plate") or ""),
                "phase": "running",
            }
        )
    return out


def _refresh_status_locked() -> None:
    """在持有 _lock 时根据 _active/_queue 刷新对外状态。"""
    running = _snapshot_running()
    _status["running"] = running
    _status["pending"] = len(_queue)
    _status["maxWorkers"] = _worker_limit()
    _status["workers"] = sum(1 for w in _workers if w.is_alive())
    if running:
        first = running[0]
        _status["state"] = "running"
        _status["currentSource"] = first.get("source") or ""
        _status["currentFile"] = first.get("name") or ""
        _status["currentTaskId"] = first.get("taskId") or ""
        if len(running) == 1:
            _status["message"] = (
                f"检测中[{first.get('source')}]: {first.get('name')}"
            )
        else:
            names = "、".join(
                f"{r.get('source')}:{r.get('name')}" for r in running[:3]
            )
            _status["message"] = f"并行检测 {len(running)} 路: {names}"
        _status["finishedAt"] = ""
    elif _queue:
        _status["state"] = "running"
        _status["currentSource"] = ""
        _status["currentFile"] = ""
        _status["currentTaskId"] = ""
        _status["message"] = f"排队 {len(_queue)}，等待 worker"
        _status["finishedAt"] = ""
    else:
        _status["state"] = "idle"
        _status["currentSource"] = ""
        _status["currentFile"] = ""
        _status["currentTaskId"] = ""
        if not _status.get("message") or "检测" in str(_status.get("message") or ""):
            _status["message"] = "队列空闲"
        if not _status.get("finishedAt"):
            _status["finishedAt"] = time.strftime("%Y-%m-%d %H:%M:%S")


def get_status() -> Dict[str, Any]:
    with _lock:
        _refresh_status_locked()
        out = dict(_status)
        out["pending"] = len(_queue)
        out["queue"] = [
            {
                "source": str(j.get("source") or ""),
                "name": str(j.get("name") or ""),
                "plate": str(j.get("plate") or ""),
            }
            for j in list(_queue)[:80]
        ]
        out["running"] = _snapshot_running()
        out["active"] = (
            out.get("state") in ("running", "stopping")
            or len(_queue) > 0
            or len(_active) > 0
        )
    return out


def is_queue_active() -> bool:
    with _lock:
        if _active or _queue:
            return True
        if _status.get("state") in ("running", "stopping"):
            return True
        if any(w.is_alive() for w in _workers):
            return True
    return False


def _source_matches(job_source: Any, filter_source: Optional[str]) -> bool:
    """匹配队列来源：http_watch 可匹配 http_watch / http_watch:01 等。"""
    if filter_source is None:
        return True
    js = str(job_source or "").strip()
    fs = str(filter_source or "").strip()
    if not fs:
        return True
    if js == fs:
        return True
    if fs == "http_watch" and (js == "http_watch" or js.startswith("http_watch:")):
        return True
    return False


def _is_http_watch_source(source: Any) -> bool:
    s = str(source or "").strip()
    return s == "http_watch" or s.startswith("http_watch:")


def pending_count(source: Optional[str] = None) -> int:
    with _lock:
        if not source:
            return len(_queue)
        return sum(1 for j in _queue if _source_matches(j.get("source"), source))


def any_busy_detection(ignore_task_id: str = "") -> Optional[str]:
    """非本队列、非摄像头的前台视频任务占用时返回提示。

    摄像头与离线队列共用 infer_pool 槽位；本队列并行任务记在 _active 中忽略。
    """
    busy_status = (
        "starting", "detecting", "running", "finalizing", "paused", "stopping"
    )
    with _lock:
        ignore = set(_active.keys())
    if ignore_task_id:
        ignore.add(ignore_task_id)
    with task_lock:
        for tid, t in task_states.items():
            if not isinstance(t, dict):
                continue
            if tid in ignore:
                continue
            # 摄像头多线：与离线共享 maxInferConcurrent，由信号量限流
            if t.get("stream_id"):
                continue
            # 其它离线队列任务（异常残留）若也在跑，仍提示
            st = t.get("status")
            if st not in busy_status:
                continue
            if t.get("source_kind") in ("batch_offline", "http_watch"):
                continue
            worker = t.get("thread")
            if worker is not None and getattr(worker, "is_alive", lambda: False)():
                return f"已有检测任务占用 GPU（task={tid} status={st}）"
            if st in ("starting", "detecting", "running", "finalizing", "paused"):
                return f"已有检测任务进行中（task={tid} status={st}）"
    return None


def wait_task_done(task_id: str, stop_flag: threading.Event, timeout_sec: float = 7200) -> str:
    deadline = time.time() + max(60.0, float(timeout_sec))
    terminal = ("completed", "error", "stopped", "cancelled")
    while time.time() < deadline:
        if stop_flag.is_set():
            with task_lock:
                t = task_states.get(task_id) or {}
                ev = t.get("stop_event")
                if ev is not None:
                    ev.set()
        with task_lock:
            t = task_states.get(task_id) or {}
            st = str(t.get("status") or "")
            worker = t.get("thread")
        if st in terminal:
            if worker is None or not worker.is_alive():
                return st
        time.sleep(0.5)
    return "timeout"


def start_one_video(
    video_path: str,
    display_name: str,
    plate: str,
    line_key: str,
    *,
    source_kind: str = "batch_offline",
) -> str:
    """创建并启动单个静默检测任务，返回 task_id。"""
    from routes.detection import detection_worker
    from services.evidence import build_named_session_output_dir
    from services.line_store import get_line_yolo, normalize_line

    if not os.path.isfile(video_path):
        raise FileNotFoundError(f"视频不存在: {video_path}")
    if not is_inference_available():
        raise RuntimeError(inference_unavailable_hint())

    line_key = normalize_line(line_key) if line_key else ""
    line_yolo = get_line_yolo(line_key) if line_key else {}
    model_file = (line_yolo or yolo_config).get("model_file", "")
    full_model_path = find_model(model_file)
    if not full_model_path:
        raise FileNotFoundError(f"模型未找到: {model_file}")

    import cv2

    cap = cv2.VideoCapture(video_path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    cap.release()
    video_fps = round(float(fps) or 25.0, 2)

    task_id = str(uuid.uuid4())[:8]
    _, output_dir = build_named_session_output_dir(display_name, fallback_id=task_id)

    plate_color = "HTTP监视" if source_kind == "http_watch" else "批量离线"

    with task_lock:
        task_states[task_id] = {
            "status": "starting",
            "progress": 0,
            "current_frame": 0,
            "total_frames": total_frames,
            "smoke_frame_count": 0,
            "fps": video_fps,
            "video_fps": video_fps,
            "detect_fps": 0,
            "infer_fps": 0,
            "video_path": video_path,
            "video_name": display_name,
            "output_dir": output_dir,
            "detection_result": None,
            "evidence_frames": [],
            "ringelmann_samples": [],
            "smoke_clips": [],
            "clip_video_path": None,
            "clip_video_url": "",
            "evidence_clip_path": None,
            "evidence_best_level": 0,
            "statistics": {},
            "report_id": None,
            "stop_event": threading.Event(),
            "pause_event": threading.Event(),
            "reset_requested": False,
            "engine": None,
            "ringelmann_engine": None,
            "thread": None,
            "start_time": time.time(),
            "start_frame": 0,
            "ws_lock": threading.Lock(),
            "ws_clients": [],
            "source_kind": source_kind,
            "skip_platform_upload": True,
            "plate": plate,
            "plate_color": plate_color,
            "plate_source": source_kind,
            "jcxbh": line_key,
            "line_yolo": line_yolo or {},
            "plate_dir_finalized": False,
        }

    thread = threading.Thread(
        target=detection_worker,
        args=(task_id, full_model_path, output_dir, _broadcast_noop),
        daemon=True,
        name=f"offline-q-{source_kind}-{task_id}",
    )
    with task_lock:
        task_states[task_id]["thread"] = thread
        task_states[task_id]["pause_event"].clear()
    thread.start()
    return task_id


def enqueue(
    *,
    source: str,
    path: str,
    name: str,
    plate: str = "",
    line: str = "",
    meta: Optional[Dict[str, Any]] = None,
    on_finished: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> str:
    """入队一个待检视频。source: usb | http_watch | http_watch:01"""
    job_id = str(uuid.uuid4())[:10]
    job = {
        "id": job_id,
        "source": str(source or "usb"),
        "path": path,
        "name": name,
        "plate": (plate or os.path.splitext(name)[0]).strip(),
        "line": str(line or "").strip(),
        "meta": dict(meta or {}),
        "on_finished": on_finished,
        "enqueuedAt": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    with _lock:
        _queue.append(job)
        pending_n = len(_queue)
        _status["message"] = f"已入队: {name} ({job['source']})"
        if not _status.get("startedAt"):
            _status["startedAt"] = time.strftime("%Y-%m-%d %H:%M:%S")
        _status["finishedAt"] = ""
        _refresh_status_locked()
    _ensure_workers()
    blog(
        "offline_queue",
        "job.enqueue",
        "入队",
        source=job["source"],
        video=job["name"],
        task_id=job_id,
        plate=job.get("plate") or "",
        pending=pending_n,
    )
    return job_id


def clear_pending(source: Optional[str] = None) -> int:
    """清除排队中尚未开始的任务。返回清除数量。"""
    removed = 0
    with _lock:
        if source is None:
            removed = len(_queue)
            _queue.clear()
        else:
            keep: Deque[Dict[str, Any]] = deque()
            while _queue:
                j = _queue.popleft()
                if _source_matches(j.get("source"), source):
                    removed += 1
                else:
                    keep.append(j)
            _queue.extend(keep)
        _refresh_status_locked()
    return removed


def request_stop(source: Optional[str] = None) -> Dict[str, Any]:
    """请求停止：清对应来源排队，并中断匹配的并行检测任务。"""
    cleared = clear_pending(source)
    to_stop: List[str] = []
    with _lock:
        for job_id, info in list(_staging.items()):
            if source is None or _source_matches(info.get("source"), source):
                stop_ev = info.get("stop")
                if isinstance(stop_ev, threading.Event):
                    stop_ev.set()
        for tid, info in list(_active.items()):
            if source is None or _source_matches(info.get("source"), source):
                to_stop.append(tid)
                stop_ev = info.get("stop")
                if isinstance(stop_ev, threading.Event):
                    stop_ev.set()
        if to_stop:
            _status["state"] = "stopping"
            _status["message"] = f"正在停止检测（{len(to_stop)} 路）…"
        else:
            _status["message"] = f"已清除排队 {cleared} 个"
        _refresh_status_locked()
    for tid in to_stop:
        with task_lock:
            t = task_states.get(tid) or {}
            ev = t.get("stop_event")
            if ev is not None:
                ev.set()
    return {"ok": True, "cleared": cleared, "status": get_status()}


def _ensure_workers() -> None:
    limit = _worker_limit()
    with _lock:
        _workers[:] = [w for w in _workers if w.is_alive()]
        alive = len(_workers)
        # 有排队或正在跑时补齐到上限
        need_pool = bool(_queue) or bool(_active)
        target = limit if need_pool else 0
        while len(_workers) < target:
            idx = len(_workers)
            t = threading.Thread(
                target=_worker_loop,
                daemon=True,
                name=f"offline-detect-queue-{idx}",
            )
            _workers.append(t)
            t.start()
        if alive != len(_workers):
            blog(
                "offline_queue",
                "workers.ensure",
                "调整 worker",
                count=len(_workers),
                status=str(limit),
            )


def _pop_job() -> Optional[Dict[str, Any]]:
    with _lock:
        if not _queue:
            return None
        return _queue.popleft()


def _worker_loop() -> None:
    blog("offline_queue", "worker.start", "worker 启动", status=threading.current_thread().name)
    try:
        while True:
            job = _pop_job()
            if job is None:
                with _lock:
                    # 无活可干且无并行任务时退出；否则稍等再取
                    if not _active and not _queue:
                        _refresh_status_locked()
                        break
                time.sleep(0.2)
                job = _pop_job()
                if job is None:
                    with _lock:
                        if not _active and not _queue:
                            _refresh_status_locked()
                            break
                    continue

            result: Dict[str, Any] = {
                "ok": False,
                "job": job,
                "taskId": "",
                "status": "",
                "error": "",
            }
            job_stop = threading.Event()
            job_id = str(job.get("id") or "")
            with _lock:
                _staging[job_id] = {
                    "source": str(job.get("source") or ""),
                    "name": str(job.get("name") or ""),
                    "plate": str(job.get("plate") or ""),
                    "stop": job_stop,
                }
                _refresh_status_locked()
            t0 = time.perf_counter()
            blog(
                "offline_queue",
                "job.start",
                "开始检测",
                source=job.get("source"),
                video=job.get("name"),
                plate=job.get("plate") or "",
            )

            conflict = any_busy_detection()
            wait_deadline = time.time() + 300
            while conflict and time.time() < wait_deadline and not job_stop.is_set():
                with _lock:
                    _status["message"] = f"等待 GPU 空闲: {conflict}"
                time.sleep(2.0)
                conflict = any_busy_detection()

            if job_stop.is_set():
                result["error"] = "已停止"
                result["status"] = "stopped"
                blog(
                    "offline_queue",
                    "job.stop",
                    "已停止",
                    level="WARNING",
                    source=job.get("source"),
                    video=job.get("name"),
                    status="stopped",
                )
                with _lock:
                    _staging.pop(job_id, None)
                    _refresh_status_locked()
                _finish_job(job, result)
                continue

            if conflict:
                result["error"] = conflict
                result["status"] = "conflict"
                with _lock:
                    _status["failed"] += 1
                    _status["errors"].append({
                        "source": job.get("source"),
                        "file": job.get("name"),
                        "message": conflict,
                    })
                    _staging.pop(job_id, None)
                    _refresh_status_locked()
                blog(
                    "offline_queue",
                    "job.conflict",
                    "GPU 占用冲突",
                    level="WARNING",
                    source=job.get("source"),
                    video=job.get("name"),
                    error=conflict,
                )
                _finish_job(job, result)
                continue

            source_kind = (
                "http_watch"
                if _is_http_watch_source(job.get("source"))
                else "batch_offline"
            )
            task_id = ""
            try:
                task_id = start_one_video(
                    job["path"],
                    job["name"],
                    job.get("plate") or "",
                    job.get("line") or "",
                    source_kind=source_kind,
                )
                with _lock:
                    _staging.pop(job_id, None)
                    _active[task_id] = {
                        "source": str(job.get("source") or ""),
                        "name": str(job.get("name") or ""),
                        "plate": str(job.get("plate") or ""),
                        "jobId": job_id,
                        "stop": job_stop,
                    }
                    _refresh_status_locked()
                result["taskId"] = task_id
                final = wait_task_done(task_id, job_stop)
                result["status"] = final
                duration_ms = int((time.perf_counter() - t0) * 1000)
                if final == "completed":
                    result["ok"] = True
                    with _lock:
                        _status["done"] += 1
                        _status["message"] = (
                            f"已完成[{job.get('source')}]: {job.get('name')}"
                        )
                    blog(
                        "offline_queue",
                        "job.done",
                        "检测完成",
                        source=job.get("source"),
                        video=job.get("name"),
                        task_id=task_id,
                        status=final,
                        duration_ms=duration_ms,
                    )
                else:
                    err = ""
                    with task_lock:
                        err = str((task_states.get(task_id) or {}).get("error_message") or "")
                    result["error"] = err or f"status={final}"
                    with _lock:
                        _status["failed"] += 1
                        _status["errors"].append({
                            "source": job.get("source"),
                            "file": job.get("name"),
                            "message": result["error"],
                        })
                        if len(_status["errors"]) > 100:
                            _status["errors"] = _status["errors"][-80:]
                    blog(
                        "offline_queue",
                        "job.fail",
                        "检测失败",
                        level="ERROR",
                        source=job.get("source"),
                        video=job.get("name"),
                        task_id=task_id,
                        status=final,
                        error=result["error"],
                        duration_ms=duration_ms,
                    )
            except Exception as exc:
                traceback.print_exc()
                result["error"] = str(exc)
                result["status"] = "error"
                with _lock:
                    _status["failed"] += 1
                    _status["errors"].append({
                        "source": job.get("source"),
                        "file": job.get("name"),
                        "message": str(exc),
                    })
                blog(
                    "offline_queue",
                    "job.fail",
                    "检测异常",
                    level="ERROR",
                    source=job.get("source"),
                    video=job.get("name"),
                    error=str(exc),
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                )
            finally:
                with _lock:
                    _staging.pop(job_id, None)
                    if task_id:
                        _active.pop(task_id, None)
                    _refresh_status_locked()
                _finish_job(job, result)
                if _queue:
                    _ensure_workers()
    finally:
        me = threading.current_thread()
        with _lock:
            _workers[:] = [w for w in _workers if w is not me and w.is_alive()]
            _refresh_status_locked()
        blog(
            "offline_queue",
            "worker.stop",
            "worker 结束",
            status=me.name,
        )


def _finish_job(job: Dict[str, Any], result: Dict[str, Any]) -> None:
    cb = job.get("on_finished")
    if callable(cb):
        try:
            cb(result)
        except Exception as exc:
            blog(
                "offline_queue",
                "callback.fail",
                "on_finished 回调失败",
                level="ERROR",
                video=job.get("name"),
                source=job.get("source"),
                error=str(exc),
            )
