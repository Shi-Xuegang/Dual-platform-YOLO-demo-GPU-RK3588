"""摄像头流与关联检测任务的统一清理。"""
import time
import threading

from services.state import (
    camera_streams, camera_stream_lock,
    task_states, task_lock,
)
from services.evidence import stop_task_and_wait


def stop_detects_for_stream(stream_id, timeout=15):
    """停止绑定到指定 stream_id 的检测任务。"""
    with task_lock:
        task_ids = [
            tid for tid, task in task_states.items()
            if task.get("stream_id") == stream_id
            and task.get("status") in ("starting", "running", "detecting", "stopping")
        ]

    results = []
    for tid in task_ids:
        try:
            ok, msg = stop_task_and_wait(tid, reset=False, timeout=timeout)
            results.append((tid, ok, msg))
            print(f"[Cleanup] 停止检测任务 {tid}: ok={ok}, {msg}")
        except Exception as exc:
            results.append((tid, False, str(exc)))
            print(f"[Cleanup] 停止检测任务 {tid} 异常: {exc}")
    return results


def force_release_stream_objects(stream):
    """释放 cap / writer，并丢掉缓存帧以降低内存占用。"""
    if not stream:
        return
    # 先停挂在流上的预览 OCR
    worker = stream.get("plate_ocr_worker")
    if worker is not None:
        try:
            worker.stop(timeout=2.0)
        except Exception:
            pass
        stream["plate_ocr_worker"] = None
        stream["ocr_bind_task_id"] = None
    for key in ("cap", "frame_writer"):
        obj = stream.get(key)
        if obj is not None:
            try:
                obj.release()
            except Exception:
                pass
            stream[key] = None
    stream["latest_frame"] = None


def stop_stream_and_cleanup(stream_id, also_stop_detect=True, join_timeout=8):
    """标记停止 → 等待线程 → 释放句柄 → 从字典移除。

    Returns:
        (ok, message)
    """
    if also_stop_detect:
        stop_detects_for_stream(stream_id)

    with camera_stream_lock:
        if stream_id not in camera_streams:
            return True, "流不存在或已停止"
        stream = camera_streams[stream_id]
        stream["status"] = "stopping"
        thread_ref = stream.get("thread")

    if thread_ref and thread_ref is not threading.current_thread() and thread_ref.is_alive():
        thread_ref.join(timeout=join_timeout)

    with camera_stream_lock:
        stream = camera_streams.pop(stream_id, None)
        if stream is not None:
            # 若线程仍未退出，再强制释放一次
            force_release_stream_objects(stream)
            stream["status"] = "stopped"
            stream["thread"] = None

    # 线程若还活着，给短暂宽限后再返回（避免无限挂起）
    if thread_ref and thread_ref.is_alive():
        time.sleep(0.5)
        if thread_ref.is_alive():
            return False, f"流线程未在 {join_timeout}s 内退出，已强制释放句柄"

    return True, "摄像头流已停止并释放资源"


def interruptible_sleep(stream_id, seconds, step=0.2):
    """可被 stopping 状态打断的 sleep，用于重连等待。"""
    elapsed = 0.0
    while elapsed < seconds:
        with camera_stream_lock:
            stream = camera_streams.get(stream_id)
            if not stream or stream.get("status") in ("stopping", "stopped"):
                return False
        time.sleep(step)
        elapsed += step
    return True
