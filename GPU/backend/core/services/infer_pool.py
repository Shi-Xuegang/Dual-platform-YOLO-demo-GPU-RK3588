"""推理并发限制 + 多引擎复用池（支持多检测线并行）。"""
from __future__ import annotations

import os
import threading
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

_sem_lock = threading.Lock()
_semaphore: Optional[threading.Semaphore] = None
_sem_limit = 1

_cache_lock = threading.Lock()
# key -> idle engines（最多保留 maxInferConcurrent 个，避免踢掉其它线正在用的实例）
_idle_engines: Dict[Tuple[str, float, float], List[Any]] = defaultdict(list)
_idle_count = 0


def _load_limit() -> int:
    try:
        from services.exchange_store import load_exchange_config
        n = int(load_exchange_config().get("maxInferConcurrent") or 1)
        return max(1, min(4, n))
    except Exception:
        return 1


def get_infer_semaphore() -> threading.Semaphore:
    global _semaphore, _sem_limit
    limit = _load_limit()
    with _sem_lock:
        if _semaphore is None or limit != _sem_limit:
            _sem_limit = limit
            _semaphore = threading.Semaphore(limit)
            print(f"[InferPool] 并发上限={limit}", flush=True)
        return _semaphore


def acquire_infer_slot(timeout: float = 600) -> bool:
    return bool(get_infer_semaphore().acquire(timeout=timeout))


def release_infer_slot() -> None:
    try:
        get_infer_semaphore().release()
    except ValueError:
        pass


def _key(model_path: str, conf: float, nms: float) -> Tuple[str, float, float]:
    return (os.path.realpath(model_path), float(conf), float(nms))


def acquire_engine(model_path: str, conf_thresh: float = 0.3, nms_thresh: float = 0.45):
    """优先从空闲池取引擎；否则新建。调用方用完后应 release_engine。"""
    global _idle_count
    from engines import create_engine

    conf = float(conf_thresh if conf_thresh is not None else 0.3)
    nms = float(nms_thresh if nms_thresh is not None else 0.45)
    want = _key(model_path, conf, nms)
    with _cache_lock:
        pool = _idle_engines.get(want) or []
        if pool:
            eng = pool.pop()
            _idle_count = max(0, _idle_count - 1)
            print(f"[InferPool] 复用模型 {os.path.basename(model_path)} idle={_idle_count}", flush=True)
            return eng
    return create_engine(model_path, conf_thresh=conf, nms_thresh=nms)


def release_engine(
    engine: Any,
    model_path: str = "",
    conf_thresh: float = 0.3,
    nms_thresh: float = 0.45,
    keep: bool = True,
) -> None:
    """任务结束：默认放回空闲池；池满或 keep=False 则真正释放。"""
    global _idle_count
    if engine is None:
        return
    if not keep or not model_path:
        try:
            engine.release()
        except Exception:
            pass
        return
    conf = float(conf_thresh if conf_thresh is not None else 0.3)
    nms = float(nms_thresh if nms_thresh is not None else 0.45)
    want = _key(model_path, conf, nms)
    limit = _load_limit()
    with _cache_lock:
        if _idle_count >= limit:
            try:
                engine.release()
            except Exception:
                pass
            print(
                f"[InferPool] 空闲池已满({limit})，释放 {os.path.basename(model_path)}",
                flush=True,
            )
            return
        _idle_engines[want].append(engine)
        _idle_count += 1
        print(
            f"[InferPool] 模型已入池 {os.path.basename(model_path)} idle={_idle_count}/{limit}",
            flush=True,
        )
