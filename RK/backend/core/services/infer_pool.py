"""推理并发限制 + 多引擎复用池（RK3588：默认并发 3，按 NPU 核分槽）。"""
from __future__ import annotations

import os
import threading
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

_sem_lock = threading.Lock()
_semaphore: Optional[threading.Semaphore] = None
_sem_limit = 3

_cache_lock = threading.Lock()
# key -> idle engines（最多保留 maxInferConcurrent 个）
_idle_engines: Dict[Tuple[str, float, float, str], List[Any]] = defaultdict(list)
_idle_count = 0
_next_slot = 0


def _load_limit() -> int:
    try:
        from services.exchange_store import load_exchange_config
        n = int(load_exchange_config().get("maxInferConcurrent") or 3)
        return max(1, min(3, n))
    except Exception:
        return 3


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


def _key(model_path: str, conf: float, nms: float, role: str) -> Tuple[str, float, float, str]:
    return (os.path.realpath(model_path), float(conf), float(nms), str(role or "default"))


def _alloc_role(npu_role: Optional[str]) -> str:
    """未指定角色时按槽位轮询 pool_0/1/2，使多路落到不同 NPU 核。"""
    global _next_slot
    role = (npu_role or "").strip()
    if role:
        return role
    limit = _load_limit()
    with _cache_lock:
        slot = _next_slot % max(1, limit)
        _next_slot += 1
    return f"pool_{slot}"


def _try_pop_idle(
    model_path: str,
    conf: float,
    nms: float,
    prefer_role: str,
    allow_any_pool: bool,
) -> Optional[Any]:
    """在锁内取出空闲引擎：先精确匹配 prefer_role，再可选任意 pool_*。"""
    global _idle_count
    real = os.path.realpath(model_path)
    want = _key(model_path, conf, nms, prefer_role)
    pool = _idle_engines.get(want) or []
    if pool:
        eng = pool.pop()
        _idle_count = max(0, _idle_count - 1)
        return eng
    if not allow_any_pool:
        return None
    for key, idle_list in list(_idle_engines.items()):
        if not idle_list:
            continue
        if key[0] != real:
            continue
        if abs(float(key[1]) - conf) > 1e-9 or abs(float(key[2]) - nms) > 1e-9:
            continue
        # 仅复用分槽角色，避免误拿固定 smoke_*（若仍有历史实例）
        role_name = str(key[3] or "")
        if not role_name.startswith("pool_"):
            continue
        eng = idle_list.pop()
        _idle_count = max(0, _idle_count - 1)
        return eng
    return None


def acquire_engine(
    model_path: str,
    conf_thresh: float = 0.3,
    nms_thresh: float = 0.45,
    npu_role: Optional[str] = None,
):
    """优先从空闲池取引擎；否则新建。调用方用完后应 release_engine。

    npu_role 为空时轮询 pool_0/1/2（对应 NPU Core0/1/2），实现多路分核。
    """
    from engines import create_engine

    conf = float(conf_thresh if conf_thresh is not None else 0.3)
    nms = float(nms_thresh if nms_thresh is not None else 0.45)
    auto = not bool((npu_role or "").strip())
    role = _alloc_role(npu_role)
    with _cache_lock:
        eng = _try_pop_idle(model_path, conf, nms, role, allow_any_pool=auto)
        if eng is not None:
            used = getattr(eng, "npu_role", role) or role
            print(
                f"[InferPool] 复用模型 {os.path.basename(model_path)} "
                f"role={used} idle={_idle_count}",
                flush=True,
            )
            return eng
    print(
        f"[InferPool] 新建引擎 {os.path.basename(model_path)} "
        f"role={role} mode=single",
        flush=True,
    )
    return create_engine(
        model_path,
        conf_thresh=conf,
        nms_thresh=nms,
        npu_role=role,
        load_mode="single",
    )


def release_engine(
    engine: Any,
    model_path: str = "",
    conf_thresh: float = 0.3,
    nms_thresh: float = 0.45,
    keep: bool = True,
    npu_role: Optional[str] = None,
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
    role = (npu_role or getattr(engine, "npu_role", None) or "default")
    want = _key(model_path, conf, nms, role)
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
            f"[InferPool] 模型已入池 {os.path.basename(model_path)} "
            f"role={role} idle={_idle_count}/{limit}",
            flush=True,
        )
