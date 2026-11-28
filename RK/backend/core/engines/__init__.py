"""推理引擎包 - RK3588 NPU (RKNN)。"""
from engines.inference_engine import (
    create_engine,
    INFERENCE_AVAILABLE,
    INFERENCE_BACKEND,
    RKNN_AVAILABLE,
)
from engines.rknn_engine import (
    RKNNInferenceEngine,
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

__all__ = [
    'create_engine',
    'INFERENCE_AVAILABLE',
    'INFERENCE_BACKEND',
    'RKNN_AVAILABLE',
    'RKNNInferenceEngine',
    'RingelmannEngine',
    'render_evidence_frame',
    'letterbox',
    'draw_boxes_640',
    'merge_overlapping_boxes',
    'hex_to_bgr',
    'format_detection_label',
    'crop_letterbox',
    'OUTPUT_WIDTH',
    'OUTPUT_HEIGHT',
]
