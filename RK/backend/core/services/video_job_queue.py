"""视频模式全局分析队列：NVR 按时间段落盘 → 现有视频检测 → 推送。

同时仅处理 1 条受理（与 maxInferConcurrent 对齐）。
"""
from __future__ import annotations

import threading
import time
from typing import Any, Dict, Optional

from services.exchange_store import (
    FX_ERROR,
    FX_OK,
    FX_RUNNING,
    FX_START,
    get_session,
    load_exchange_config,
    save_session,
)

_lock = threading.Lock()
_cv = threading.Condition(_lock)
_queue: list = []  # [slbh, ...]
_waiters: Dict[str, list] = {}  # slbh -> [Event, ...]
_results: Dict[str, Dict[str, Any]] = {}
_worker_started = False
_current_slbh = ""


def _ensure_worker() -> None:
    global _worker_started
    with _lock:
        if _worker_started:
            return
        _worker_started = True
    threading.Thread(
        target=_worker_loop,
        daemon=True,
        name="video-job-queue",
    ).start()
    print("[VideoQueue] 全局视频分析 Worker 已启动", flush=True)


def queue_status() -> Dict[str, Any]:
    with _lock:
        return {
            "pending": len(_queue),
            "current": _current_slbh,
            "waitingSlbh": list(_queue),
        }


def enqueue_video_job(slbh: str) -> Dict[str, Any]:
    """仅入队，立即返回（不阻塞 HTTP）。

    Worker 串行下载/分析/推送；车检用心跳轮询 fxzt=10/11。
    """
    _ensure_worker()
    with _cv:
        already = slbh in _queue or _current_slbh == slbh
        if not already:
            _queue.append(slbh)
            _cv.notify()
        pending = len(_queue)
        current = _current_slbh
        print(
            f"[VideoQueue] 异步入队 SLBH={slbh} pending={pending} "
            f"current={current} duplicate={already}",
            flush=True,
        )
    session = get_session(slbh) or {}
    return {
        "ok": True,
        "queued": True,
        "async": True,
        "slbh": slbh,
        "fxzt": session.get("fxzt") or FX_START,
        "pending": pending,
        "current": current,
        "message": "已入队，分析完成后请心跳查询 fxzt",
    }


def enqueue_and_wait(slbh: str, timeout: Optional[float] = None) -> Dict[str, Any]:
    """入队并阻塞直到该受理分析结束（或失败/超时）。

    仅当配置 videoJc020Async=false 时由结束信号使用；默认走 enqueue_video_job。
    """
    _ensure_worker()
    cfg = load_exchange_config()
    if timeout is None:
        timeout = float(cfg.get("videoJobWaitSec") or 1800)
    # <=0：一直等到完成（仅同步模式）
    if float(timeout) <= 0:
        wait_timeout = None
    else:
        wait_timeout = max(30.0, min(float(timeout), 7200.0))

    done = threading.Event()
    with _cv:
        cached = _results.get(slbh)
        if cached is not None and _current_slbh != slbh and slbh not in _queue:
            # 刚完成不久仍可读到结果
            return cached
        _waiters.setdefault(slbh, []).append(done)
        if slbh not in _queue and _current_slbh != slbh:
            _queue.append(slbh)
            _cv.notify()
        print(
            f"[VideoQueue] 同步等待入队 SLBH={slbh} pending={len(_queue)} "
            f"current={_current_slbh}",
            flush=True,
        )

    ok = done.wait(timeout=wait_timeout)
    with _lock:
        result = _results.get(slbh)
    if not ok:
        session = get_session(slbh) or {}
        if session.get("fxzt") not in (FX_OK, FX_ERROR):
            session["fxzt"] = FX_ERROR
            tip = "无上限" if wait_timeout is None else f"{int(wait_timeout)}s"
            session["detect_error"] = f"视频分析等待超时({tip})"
            save_session(session)
        return {"ok": False, "message": "等待分析超时", "slbh": slbh}
    return result or {"ok": True, "slbh": slbh}


def _notify_waiters(slbh: str, result: Dict[str, Any]) -> None:
    with _cv:
        _results[slbh] = result
        events = _waiters.pop(slbh, [])
        for ev in events:
            try:
                ev.set()
            except Exception:
                pass
        _cv.notify_all()


def _pop_next() -> Optional[str]:
    global _current_slbh
    with _cv:
        while True:
            if _queue:
                slbh = _queue.pop(0)
                _current_slbh = slbh
                return slbh
            _cv.wait(timeout=1.0)


def _worker_loop() -> None:
    global _current_slbh
    while True:
        slbh = _pop_next()
        if not slbh:
            continue
        try:
            result = _process_job(slbh)
        except Exception as exc:
            print(f"[VideoQueue] 任务异常 SLBH={slbh}: {exc}", flush=True)
            session = get_session(slbh) or {"slbh": slbh}
            session["fxzt"] = FX_ERROR
            session["detect_error"] = str(exc)
            save_session(session)
            result = {"ok": False, "message": str(exc), "slbh": slbh}
        _notify_waiters(slbh, result)
        with _cv:
            _current_slbh = ""
            _cv.notify()


def _process_job(slbh: str) -> Dict[str, Any]:
    from services.exchange_pipeline import (
        push_session_result,
        resolve_nvr,
        start_video_detect,
        _wait_task_done,
    )
    from services.nvr_playback import download_playback_clip

    session = get_session(slbh)
    if not session:
        return {"ok": False, "message": "受理不存在", "slbh": slbh}

    # finish_session 已置 FXZT=1；出队后真正开始拉流/分析 → 2
    if session.get("fxzt") == FX_START:
        pass
    session["fxzt"] = FX_RUNNING
    session["detect_mode"] = "video"
    session["fxsj"] = session.get("fxsj") or time.strftime("%Y-%m-%d %H:%M:%S")
    save_session(session)
    # 视频：排队结束后才记「检测时间」（刚开始检测）
    from services.exchange_store import mark_detect_started
    mark_detect_started(slbh)

    start_time = str(session.get("start_time") or "")
    end_time = str(session.get("end_time") or "")
    jcxbh = str(session.get("jcxbh") or "")

    try:
        nvr = resolve_nvr(jcxbh)
        session["nvr_id"] = nvr.get("id")
        save_session(session)
        clip_path = download_playback_clip(
            nvr,
            start_time=start_time,
            end_time=end_time,
            slbh=slbh,
        )
        session = get_session(slbh) or session
        session["nvr_clip_path"] = clip_path
        session["video_path"] = clip_path
        session["fxzt"] = FX_RUNNING
        save_session(session)

        task_id = start_video_detect(session, video_path=clip_path)
        session = get_session(slbh) or session
        session["task_id"] = task_id
        session["fxzt"] = FX_RUNNING
        session["detect_error"] = ""
        save_session(session)

        cfg = load_exchange_config()
        wait_sec = float(cfg.get("videoDetectTimeoutSec") or 1200)
        status = _wait_task_done(task_id, timeout=max(60.0, wait_sec))
        if status == "error":
            session = get_session(slbh) or session
            session["fxzt"] = FX_ERROR
            session["detect_error"] = session.get("detect_error") or "视频检测失败"
            save_session(session)
            return {"ok": False, "message": "视频检测失败", "slbh": slbh, "task_id": task_id}
        if status == "timeout":
            session = get_session(slbh) or session
            session["fxzt"] = FX_ERROR
            session["detect_error"] = "视频检测超时"
            save_session(session)
            return {"ok": False, "message": "视频检测超时", "slbh": slbh, "task_id": task_id}

        time.sleep(1.5)
        push_session_result(slbh)
        session = get_session(slbh) or session
        return {
            "ok": session.get("fxzt") == FX_OK,
            "message": "完成",
            "slbh": slbh,
            "task_id": task_id,
            "fxzt": session.get("fxzt"),
        }
    except Exception as exc:
        session = get_session(slbh) or session
        session["fxzt"] = FX_ERROR
        session["detect_error"] = str(exc)
        save_session(session)
        print(f"[VideoQueue] SLBH={slbh} 失败: {exc}", flush=True)
        return {"ok": False, "message": str(exc), "slbh": slbh}
