"""推理引擎包 - 按 platform.json 分发 GPU / RK3588。"""
from engines.inference_engine import (
    create_engine,
    refresh_inference_flags,
    is_inference_available,
    inference_unavailable_hint,
    INFERENCE_AVAILABLE,
    INFERENCE_BACKEND,
    RKNN_AVAILABLE,
    CUDA_AVAILABLE,
    ULTRALYTICS_AVAILABLE,
)
from engines.rknn_engine import (
    letterbox,
    draw_boxes_640,
    merge_overlapping_boxes,
    hex_to_bgr,
    format_detection_label,
    crop_letterbox,
    OUTPUT_WIDTH,
    OUTPUT_HEIGHT,
)
from engines.ringelmann_engine import RingelmannEngine, render_evidence_frame

# 兼容：部分代码仍引用 RKNNInferenceEngine / GPUInferenceEngine 类型名
try:
    from engines.rknn_engine import RKNNInferenceEngine
except Exception:  # pragma: no cover
    RKNNInferenceEngine = None  # type: ignore

GPUInferenceEngine = None  # 仅在 gpu 路径懒加载后由 inference_engine 填充

__all__ = [
    "create_engine",
    "refresh_inference_flags",
    "is_inference_available",
    "inference_unavailable_hint",
    "INFERENCE_AVAILABLE",
    "INFERENCE_BACKEND",
    "RKNN_AVAILABLE",
    "CUDA_AVAILABLE",
    "ULTRALYTICS_AVAILABLE",
    "GPUInferenceEngine",
    "RKNNInferenceEngine",
    "RingelmannEngine",
    "render_evidence_frame",
    "letterbox",
    "draw_boxes_640",
    "merge_overlapping_boxes",
    "hex_to_bgr",
    "format_detection_label",
    "crop_letterbox",
    "OUTPUT_WIDTH",
    "OUTPUT_HEIGHT",
]
