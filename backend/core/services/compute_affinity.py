"""算力分配：按平台分支。

- rk3588：NPU 核选择 + 检测/接口 CPU 绑核 + OpenCV 线程限制
- gpu：仅 OpenCV/BLAS 线程限制；NPU/绑核为空操作
"""
from __future__ import annotations

import os
import threading


def _is_rk() -> bool:
    try:
        from services.platform_mode import is_rk

        return bool(is_rk())
    except Exception:
        return False


def apply_cpu_thread_limits():
    """进程启动时限制 CPU 数学库 / OpenCV 线程数。"""
    try:
        from config import get_runtime_compute_settings

        settings = get_runtime_compute_settings()
        CV2_NUM_THREADS = settings.get("CV2_NUM_THREADS", 4)
        CPU_BLAS_THREADS = settings.get("CPU_BLAS_THREADS", 4)
    except Exception:
        CV2_NUM_THREADS, CPU_BLAS_THREADS = 4, 4

    n_blas = max(1, int(CPU_BLAS_THREADS or 2))
    n_cv = max(1, int(CV2_NUM_THREADS or 2))
    os.environ.setdefault("OMP_NUM_THREADS", str(n_blas))
    os.environ.setdefault("OPENBLAS_NUM_THREADS", str(n_blas))
    os.environ.setdefault("MKL_NUM_THREADS", str(n_blas))
    os.environ.setdefault("NUMEXPR_NUM_THREADS", str(n_blas))

    try:
        import cv2
        cv2.setNumThreads(n_cv)
        print(f"[Compute] OpenCV threads={n_cv}, BLAS threads={n_blas}")
    except Exception as exc:
        print(f"[Compute] 设置 OpenCV 线程失败: {exc}")


def resolve_rknn_load_mode() -> str:
    """优先读 exchange_config.rknnLoadMode，否则用 config.RKNN_LOAD_MODE。GPU 返回 gpu。"""
    if not _is_rk():
        return "gpu"
    try:
        from services.exchange_store import load_exchange_config
        mode = str(load_exchange_config().get("rknnLoadMode") or "").strip().lower()
        if mode in ("auto", "single", "multi"):
            return mode
    except Exception:
        pass
    try:
        from config import RKNN_LOAD_MODE
        mode = str(RKNN_LOAD_MODE or "single").strip().lower()
        if mode in ("auto", "single", "multi"):
            return mode
    except Exception:
        pass
    return "single"


def resolve_npu_core_ids(role: str = "default", load_mode: str | None = None):
    """按业务角色解析应使用的 NPU 核编号列表。GPU 平台返回空列表。"""
    if not _is_rk():
        return []

    try:
        from config import get_runtime_compute_settings

        settings = get_runtime_compute_settings()
        RKNN_ROLE_CORES = settings.get("RKNN_ROLE_CORES") or {}
        RKNN_CORE_COUNT = int(settings.get("RKNN_CORE_COUNT") or 3)
    except Exception:
        return [0]

    mode = str(load_mode or "").strip().lower()
    if mode not in ("auto", "single", "multi"):
        mode = resolve_rknn_load_mode()
    max_core = max(0, int(RKNN_CORE_COUNT or 3) - 1)
    if mode == "auto":
        return list(range(max_core + 1))

    role = (role or "default").strip() or "default"
    mapping = RKNN_ROLE_CORES or {}
    cores = list(mapping.get(role) or mapping.get("default") or [0])
    cleaned = []
    for c in cores:
        try:
            ci = int(c)
        except (TypeError, ValueError):
            continue
        if 0 <= ci <= max_core and ci not in cleaned:
            cleaned.append(ci)
    if not cleaned:
        cleaned = [0]
    return cleaned


# 进程启动时的可用核。绑核之后不能再读当前线程的亲和性，否则检测线程会把自己缩进接口核。
_BASE_CPUS = None


def _online_cpu_ids():
    """进程最初可用的 CPU 编号（只记一次）。"""
    global _BASE_CPUS
    if _BASE_CPUS:
        return list(_BASE_CPUS)
    online = []
    try:
        online = sorted(int(c) for c in os.sched_getaffinity(0))
    except Exception:
        online = []
    if not online:
        n = os.cpu_count() or 1
        online = list(range(max(1, n)))
    _BASE_CPUS = online
    return list(_BASE_CPUS)


def _cpu_max_freq(cpu_id: int):
    path = f"/sys/devices/system/cpu/cpu{cpu_id}/cpufreq/cpuinfo_max_freq"
    try:
        with open(path, "r", encoding="utf-8") as f:
            return int(f.read().strip())
    except Exception:
        return 0


def split_detect_and_api_cpus(detect_count: int = 2):
    """划出检测线程用的大核，其余留给接口。

    RK3588：cpu0–3 为 A55，cpu4–7 为 A76。优先读主频，读不到时按这个布局。
    可用核太少时不拆，避免接口没有核。
    """
    cpus = _online_cpu_ids()
    freqs = {c: _cpu_max_freq(c) for c in cpus}
    known = [f for f in freqs.values() if f > 0]
    if known:
        top = max(known)
        big = [c for c in cpus if freqs[c] >= int(top * 0.9)]
    elif len(cpus) >= 8:
        big = [c for c in cpus if c >= 4]
    else:
        big = list(cpus)

    big = [c for c in big if c in cpus]
    little = [c for c in cpus if c not in big]
    # 大核按编号取前 N 个，剩下的大核仍归接口
    n = max(1, int(detect_count or 1))
    if len(cpus) <= n or not big:
        return [], list(cpus)
    detect = big[:n]
    if len(detect) < n:
        # 大核不够时从其余核补，但至少留 1 个核给接口
        for c in cpus:
            if c not in detect:
                detect.append(c)
            if len(detect) >= n:
                break
    api = [c for c in cpus if c not in detect]
    if not api:
        return [], list(cpus)
    return detect, api


def _set_current_thread_affinity(cpus, label: str) -> bool:
    if not cpus or not hasattr(os, "sched_setaffinity"):
        return False
    try:
        tid = int(threading.get_native_id())
    except Exception:
        tid = 0
    mask = {int(c) for c in cpus}
    try:
        os.sched_setaffinity(tid, mask)
        print(f"[Compute] {label} 线程绑核 CPU={sorted(mask)} tid={tid}", flush=True)
        return True
    except Exception as exc:
        print(f"[Compute] {label} 绑核失败: {exc}", flush=True)
        return False


def apply_api_cpu_affinity():
    """主线程绑到接口核。GPU / 非 Linux 为空操作。"""
    if not _is_rk():
        return False
    try:
        from config import get_runtime_compute_settings

        detect_n = int(get_runtime_compute_settings().get("DETECT_CPU_COUNT") or 2)
    except Exception:
        detect_n = 2
    if not hasattr(os, "sched_setaffinity"):
        print("[Compute] 当前系统不支持绑核，检测与接口共用全部核", flush=True)
        return False
    detect, api = split_detect_and_api_cpus(detect_n)
    if not detect or not api:
        print("[Compute] CPU 核数不足，检测与接口共用全部核", flush=True)
        return False
    ok = _set_current_thread_affinity(api, "接口")
    if ok:
        print(
            f"[Compute] 检测预留 CPU={detect}，接口 CPU={api}",
            flush=True,
        )
    return ok


def bind_detect_thread(label: str = "检测"):
    """在检测工作线程入口调用。GPU 平台为空操作。"""
    if not _is_rk():
        return False
    try:
        from config import get_runtime_compute_settings

        detect_n = int(get_runtime_compute_settings().get("DETECT_CPU_COUNT") or 2)
    except Exception:
        detect_n = 2
    detect, api = split_detect_and_api_cpus(detect_n)
    if not detect:
        return False
    return _set_current_thread_affinity(detect, label)


def describe_compute_plan(role: str = "default", load_mode: str | None = None) -> dict:
    if not _is_rk():
        max_infer = 6
        try:
            from services.exchange_store import load_exchange_config
            max_infer = max(1, min(6, int(load_exchange_config().get("maxInferConcurrent") or 1)))
        except Exception:
            pass
        return {
            "npu_load_mode": "gpu",
            "npu_role": role,
            "npu_cores": [],
            "max_infer_concurrent": max_infer,
            "note": "GPU 平台：YOLO 走 CUDA/CPU；无 NPU 分核。",
        }

    mode = str(load_mode or "").strip().lower()
    if mode not in ("auto", "single", "multi"):
        mode = resolve_rknn_load_mode()
    max_infer = 3
    try:
        from services.exchange_store import load_exchange_config
        max_infer = max(1, min(6, int(load_exchange_config().get("maxInferConcurrent") or 3)))
    except Exception:
        pass
    return {
        "npu_load_mode": mode,
        "npu_role": role,
        "npu_cores": resolve_npu_core_ids(role, load_mode=mode),
        "max_infer_concurrent": max_infer,
        "note": (
            "黑烟推理在 NPU；拉流解码/预处理/OCR/编码在 CPU。"
            "查看 NPU: cat /sys/kernel/debug/rknpu/load ；"
            "ps/top 中 TTY 列的「?」表示无控制终端，属正常。"
        ),
    }
