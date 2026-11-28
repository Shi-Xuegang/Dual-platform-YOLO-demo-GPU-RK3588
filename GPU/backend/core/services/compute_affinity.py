"""RK3588 算力分配：NPU 核选择 + CPU/OpenCV 线程限制。

说明：
- 黑烟 YOLO 推理走 NPU（.rknn）；`top` 看不到 NPU，请用 /sys/kernel/debug/rknpu/load
  或前端系统监控 /api/system/monitor。
- RTSP 解码、letterbox、画框、JPEG、车牌 OCR、FFmpeg 仍在 CPU，属正常。
- 默认 auto：单份模型绑定三核由驱动调度，避免旧逻辑「三份模型占满内存且摄像头只用 Core0」。
"""
from __future__ import annotations

import os


def apply_cpu_thread_limits():
    """进程启动时限制 CPU 数学库 / OpenCV 线程数。"""
    try:
        from config import CV2_NUM_THREADS, CPU_BLAS_THREADS
    except Exception:
        CV2_NUM_THREADS, CPU_BLAS_THREADS = 2, 2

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


def resolve_npu_core_ids(role: str = "default"):
    """按业务角色解析应使用的 NPU 核编号列表。"""
    try:
        from config import RKNN_LOAD_MODE, RKNN_ROLE_CORES, RKNN_CORE_COUNT
    except Exception:
        return [0]

    role = (role or "default").strip() or "default"
    mapping = RKNN_ROLE_CORES or {}
    cores = list(mapping.get(role) or mapping.get("default") or [0])
    max_core = max(0, int(RKNN_CORE_COUNT or 3) - 1)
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


def describe_compute_plan(role: str = "default") -> dict:
    try:
        from config import RKNN_LOAD_MODE
        mode = RKNN_LOAD_MODE
    except Exception:
        mode = "auto"
    return {
        "npu_load_mode": mode,
        "npu_role": role,
        "npu_cores": resolve_npu_core_ids(role),
        "note": (
            "黑烟推理在 NPU；拉流解码/预处理/OCR/编码在 CPU。"
            "查看 NPU: cat /sys/kernel/debug/rknpu/load"
        ),
    }
