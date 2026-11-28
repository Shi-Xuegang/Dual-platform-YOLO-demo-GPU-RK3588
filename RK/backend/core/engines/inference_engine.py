"""统一推理引擎 - RK3588 NPU (RKNN) 专用

仅支持 .rknn 模型，在 RK3588 设备上通过 rknnlite 运行。
"""
import os

from engines.rknn_engine import (
    RKNNInferenceEngine,
    letterbox, draw_boxes_640, merge_overlapping_boxes,
    hex_to_bgr, crop_letterbox, _reencode_with_ffmpeg,
    OUTPUT_WIDTH, OUTPUT_HEIGHT
)

try:
    from rknnlite.api import RKNNLite as RKNN
    RKNN_AVAILABLE = True
except ImportError:
    try:
        from rknn.api import RKNN
        RKNN_AVAILABLE = True
    except ImportError:
        RKNN_AVAILABLE = False

INFERENCE_AVAILABLE = RKNN_AVAILABLE
INFERENCE_BACKEND = 'rknn' if RKNN_AVAILABLE else 'none'


def create_engine(
    model_path,
    conf_thresh=None,
    nms_thresh=None,
    model_config=None,
    npu_role="default",
    core_ids=None,
    load_mode=None,
):
    """创建 RKNN 推理引擎

    Args:
        model_path: .rknn 模型路径
        conf_thresh: 置信度阈值
        nms_thresh: NMS IoU 阈值
        model_config: 模型配置字典
        npu_role: smoke_camera / smoke_video / default — 决定默认 NPU 核
        core_ids: 显式指定核列表（覆盖角色映射）
        load_mode: auto|single|multi

    Returns:
        RKNNInferenceEngine 实例
    """
    if not RKNN_AVAILABLE:
        raise RuntimeError(
            "RKNN 不可用！请在 RK3588 设备上安装 rknnlite\n"
            "参考: backend/rk3588_setup.sh"
        )

    if not model_path or not os.path.exists(model_path):
        raise FileNotFoundError(f"模型文件不存在: {model_path}")

    ext = os.path.splitext(model_path)[1].lower()
    if ext != '.rknn':
        raise RuntimeError(
            f"仅支持 .rknn 模型，当前文件: {os.path.basename(model_path)}\n"
            "请将 YOLO 模型转换为 RKNN 格式后放入 models/ 目录"
        )

    try:
        from services.compute_affinity import describe_compute_plan, resolve_rknn_load_mode
        eff_mode = (load_mode or resolve_rknn_load_mode() or "single").strip().lower()
        plan = describe_compute_plan(npu_role, load_mode=eff_mode)
        # 显式 core_ids 优先，保证日志与真实 init 一致
        eff_cores = list(core_ids) if core_ids is not None else plan.get("npu_cores")
        print(
            f"[Engine] NPU 推理 role={npu_role} mode={eff_mode} "
            f"cores={eff_cores} concurrent={plan.get('max_infer_concurrent')}"
        )
    except Exception:
        print(f"[Engine] 使用 NPU 推理 (.rknn 模型) role={npu_role}")

    return RKNNInferenceEngine(
        model_path,
        conf_thresh,
        nms_thresh,
        model_config,
        core_ids=core_ids,
        load_mode=load_mode,
        npu_role=npu_role,
    )
