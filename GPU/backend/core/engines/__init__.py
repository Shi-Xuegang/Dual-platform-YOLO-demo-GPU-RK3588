"""推理引擎包 - GPU (CUDA + Ultralytics .pt)。"""
from engines.inference_engine import (
    create_engine,
    INFERENCE_AVAILABLE,
    INFERENCE_BACKEND,
    RKNN_AVAILABLE,
    GPUInferenceEngine,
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

# 兼容旧名：部分代码仍引用 RKNNInferenceEngine 类型注解
RKNNInferenceEngine = GPUInferenceEngine

__all__ = [
    "create_engine",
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
