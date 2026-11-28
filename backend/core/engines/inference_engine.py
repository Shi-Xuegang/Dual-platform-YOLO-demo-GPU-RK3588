"""统一推理引擎工厂：按 conf/platform.json 懒加载 GPU 或 RKNN。

选 gpu 时不 import rknnlite；选 rk3588 时不 import torch/ultralytics。
"""
from __future__ import annotations

import os
from typing import Any, Optional

from engines.rknn_engine import (
    letterbox,
    draw_boxes_640,
    merge_overlapping_boxes,
    hex_to_bgr,
    crop_letterbox,
    OUTPUT_WIDTH,
    OUTPUT_HEIGHT,
)

# 占位：真实可用性在首次 create_engine / probe 时按平台填充
RKNN_AVAILABLE = False
CUDA_AVAILABLE = False
ULTRALYTICS_AVAILABLE = False
INFERENCE_AVAILABLE = False
INFERENCE_BACKEND = "none"
GPUInferenceEngine = None  # type: ignore
RKNNInferenceEngine = None  # type: ignore

_probed_platform: Optional[str] = None


def _probe_for_platform(platform: str) -> None:
    """按当前平台探测依赖，并设置模块级可用性标志。"""
    global RKNN_AVAILABLE, CUDA_AVAILABLE, ULTRALYTICS_AVAILABLE
    global INFERENCE_AVAILABLE, INFERENCE_BACKEND
    global GPUInferenceEngine, RKNNInferenceEngine, _probed_platform

    if _probed_platform == platform:
        return

    if platform == "gpu":
        RKNN_AVAILABLE = False
        try:
            from engines.gpu_engine import (  # noqa: WPS433
                CUDA_AVAILABLE as _cuda,
                ULTRALYTICS_AVAILABLE as _ultra,
                GPUInferenceEngine as _GpuCls,
            )

            CUDA_AVAILABLE = bool(_cuda)
            ULTRALYTICS_AVAILABLE = bool(_ultra)
            GPUInferenceEngine = _GpuCls
            RKNNInferenceEngine = _GpuCls  # 兼容旧类型注解
            INFERENCE_AVAILABLE = ULTRALYTICS_AVAILABLE
            INFERENCE_BACKEND = (
                "gpu" if CUDA_AVAILABLE and ULTRALYTICS_AVAILABLE
                else ("cpu" if ULTRALYTICS_AVAILABLE else "none")
            )
        except Exception as exc:
            CUDA_AVAILABLE = False
            ULTRALYTICS_AVAILABLE = False
            INFERENCE_AVAILABLE = False
            INFERENCE_BACKEND = "none"
            print(f"[Engine] GPU 依赖探测失败: {exc}", flush=True)
    elif platform == "rk3588":
        CUDA_AVAILABLE = False
        ULTRALYTICS_AVAILABLE = False
        try:
            from engines.rknn_engine import RKNNInferenceEngine as _RknnCls  # noqa: WPS433

            RKNNInferenceEngine = _RknnCls
            try:
                from rknnlite.api import RKNNLite as _RKNN  # noqa: F401

                RKNN_AVAILABLE = True
            except ImportError:
                try:
                    from rknn.api import RKNN as _RKNN  # noqa: F401

                    RKNN_AVAILABLE = True
                except ImportError:
                    RKNN_AVAILABLE = False
            INFERENCE_AVAILABLE = RKNN_AVAILABLE
            INFERENCE_BACKEND = "rknn" if RKNN_AVAILABLE else "none"
        except Exception as exc:
            RKNN_AVAILABLE = False
            INFERENCE_AVAILABLE = False
            INFERENCE_BACKEND = "none"
            print(f"[Engine] RKNN 依赖探测失败: {exc}", flush=True)
    else:
        RKNN_AVAILABLE = False
        CUDA_AVAILABLE = False
        ULTRALYTICS_AVAILABLE = False
        INFERENCE_AVAILABLE = False
        INFERENCE_BACKEND = "none"

    _probed_platform = platform
    _sync_package_flags()


def _sync_package_flags() -> None:
    """把本模块标志同步到 engines 包属性，避免「from engines import INFERENCE_AVAILABLE」冻住旧 False。

    注意：其它模块若已 `from engines import INFERENCE_AVAILABLE`，拿到的仍是导入当时的布尔值；
    业务判断请用 is_inference_available()，不要直接读导入进来的常量。
    """
    try:
        import engines as pkg

        pkg.INFERENCE_AVAILABLE = INFERENCE_AVAILABLE
        pkg.INFERENCE_BACKEND = INFERENCE_BACKEND
        pkg.RKNN_AVAILABLE = RKNN_AVAILABLE
        pkg.CUDA_AVAILABLE = CUDA_AVAILABLE
        pkg.ULTRALYTICS_AVAILABLE = ULTRALYTICS_AVAILABLE
        if GPUInferenceEngine is not None:
            pkg.GPUInferenceEngine = GPUInferenceEngine
        if RKNNInferenceEngine is not None:
            pkg.RKNNInferenceEngine = RKNNInferenceEngine
    except Exception:
        pass


def refresh_inference_flags() -> dict:
    """供 /api/system/env 调用：按已配置平台刷新标志。"""
    try:
        from services.platform_mode import get_platform

        platform = get_platform()
    except Exception:
        platform = None
    if platform:
        _probe_for_platform(platform)
    _sync_package_flags()
    return {
        "platform": platform,
        "inference_backend": INFERENCE_BACKEND,
        "inference_available": INFERENCE_AVAILABLE,
        "rknn_available": RKNN_AVAILABLE,
        "cuda_available": CUDA_AVAILABLE,
        "ultralytics_available": ULTRALYTICS_AVAILABLE,
    }


def is_inference_available(*, refresh: bool = True) -> bool:
    """运行时判断推理是否可用（勿用导入时的 INFERENCE_AVAILABLE 常量）。

    GPU：ultralytics 可用即为 True（有 CUDA 时 backend=gpu，否则 cpu）
    RK3588：rknnlite/rknn 可用即为 True
    """
    if refresh:
        refresh_inference_flags()
    else:
        try:
            from services.platform_mode import get_platform

            platform = get_platform()
        except Exception:
            platform = None
        if platform:
            _probe_for_platform(platform)
        _sync_package_flags()
    return bool(INFERENCE_AVAILABLE)


def inference_unavailable_hint(platform: Optional[str] = None) -> str:
    """按平台给出「推理不可用」说明（GPU / RK 文案分开，避免串台）。"""
    p = (platform or "").strip().lower()
    if not p:
        try:
            from services.platform_mode import get_platform

            p = (get_platform() or "").strip().lower()
        except Exception:
            p = ""
    if p == "gpu":
        return (
            "推理引擎不可用！请安装: pip install torch torchvision ultralytics"
            "（并确认 CUDA 驱动正常）"
        )
    if p == "rk3588":
        return "推理引擎不可用！请在 RK3588 上安装 rknnlite"
    return "推理引擎不可用！请先在系统中选择 GPU 或 RK3588 平台"


def create_engine(
    model_path,
    conf_thresh=None,
    nms_thresh=None,
    model_config=None,
    npu_role="default",
    core_ids=None,
    load_mode=None,
    **_kwargs,
) -> Any:
    from services.platform_mode import require_platform

    platform = require_platform()
    _probe_for_platform(platform)

    if platform == "gpu":
        from engines.gpu_engine import create_gpu_engine

        return create_gpu_engine(
            model_path,
            conf_thresh=conf_thresh,
            nms_thresh=nms_thresh,
            model_config=model_config,
            npu_role=npu_role,
            core_ids=core_ids,
            load_mode=load_mode,
            **_kwargs,
        )

    # rk3588
    if not RKNN_AVAILABLE:
        raise RuntimeError(
            "RKNN 不可用！请在 RK3588 设备上安装 rknnlite\n"
            "参考: backend/tools 或板端 rknn-toolkit-lite2"
        )
    if not model_path or not os.path.exists(model_path):
        raise FileNotFoundError(f"模型文件不存在: {model_path}")

    ext = os.path.splitext(model_path)[1].lower()
    if ext != ".rknn":
        raise RuntimeError(
            f"当前为 RK3588 部署，仅支持 .rknn：{os.path.basename(model_path)}"
        )

    from engines.rknn_engine import RKNNInferenceEngine as _Eng

    try:
        from services.compute_affinity import describe_compute_plan, resolve_rknn_load_mode

        eff_mode = (load_mode or resolve_rknn_load_mode() or "single").strip().lower()
        plan = describe_compute_plan(npu_role, load_mode=eff_mode)
        eff_cores = list(core_ids) if core_ids is not None else plan.get("npu_cores")
        print(
            f"[Engine] NPU 推理 role={npu_role} mode={eff_mode} "
            f"cores={eff_cores} concurrent={plan.get('max_infer_concurrent')}"
        )
    except Exception:
        print(f"[Engine] 使用 NPU 推理 (.rknn 模型) role={npu_role}")

    return _Eng(
        model_path,
        conf_thresh,
        nms_thresh,
        model_config,
        core_ids=core_ids,
        load_mode=load_mode,
        npu_role=npu_role,
    )
