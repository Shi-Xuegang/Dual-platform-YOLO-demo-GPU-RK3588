"""统一推理引擎 - GPU (CUDA + Ultralytics .pt) 专用

仅支持 .pt / .onnx / .engine，在 RTX 等 NVIDIA GPU 上通过 PyTorch 运行。
接口兼容 RK 版 create_engine(..., npu_role=...) 调用（多余参数忽略）。
"""
from __future__ import annotations

import os

import cv2
import numpy as np

from config import load_model_config
from engines.rknn_engine import (
    RKNNInferenceEngine,
    letterbox,
    draw_boxes_640,
    merge_overlapping_boxes,
    hex_to_bgr,
    crop_letterbox,
    OUTPUT_WIDTH,
    OUTPUT_HEIGHT,
)

try:
    import torch
    CUDA_AVAILABLE = torch.cuda.is_available()
except ImportError:
    CUDA_AVAILABLE = False
    torch = None

try:
    from ultralytics import YOLO
    ULTRALYTICS_AVAILABLE = True
except ImportError:
    ULTRALYTICS_AVAILABLE = False
    YOLO = None

RKNN_AVAILABLE = False
INFERENCE_AVAILABLE = bool(CUDA_AVAILABLE and ULTRALYTICS_AVAILABLE) or bool(ULTRALYTICS_AVAILABLE)
INFERENCE_BACKEND = (
    "gpu" if CUDA_AVAILABLE and ULTRALYTICS_AVAILABLE
    else ("cpu" if ULTRALYTICS_AVAILABLE else "none")
)


class GPUInferenceEngine(RKNNInferenceEngine):
    """GPU 推理引擎：继承通用后处理接口，核心用 Ultralytics YOLO。"""

    def __init__(self, model_path, conf_thresh=None, nms_thresh=None, model_config=None, **_kwargs):
        self.model_path = model_path
        self._active_capture = None
        self._active_writer = None
        self._yolo_model = None
        self._rknn_list = []
        self._infer_core_cursor = 0
        self.npu_role = _kwargs.get("npu_role") or "default"
        self.load_mode = "gpu"
        self.core_ids = []
        self._infer_count = 0

        if not ULTRALYTICS_AVAILABLE:
            raise RuntimeError(
                "ultralytics 未安装\n"
                "请执行: pip install torch torchvision ultralytics"
            )
        if not model_path or not os.path.exists(model_path):
            raise FileNotFoundError(f"模型文件不存在: {model_path}")

        self.model_config = model_config or load_model_config(model_path) or {}
        cfg = self.model_config
        self.imgsz = int(cfg.get("imgsz", 640) or 640)
        self.max_det = int(cfg.get("max_det", 300) or 300)
        self.output_format = "ultralytics"
        self.yolo_version = cfg.get("version", "auto")
        self.conf_thresh = (
            conf_thresh if conf_thresh is not None else cfg.get("conf_thresh", 0.3)
        )
        self.nms_thresh = (
            nms_thresh if nms_thresh is not None else cfg.get("nms_thresh", 0.45)
        )

        self.device = "cuda:0" if CUDA_AVAILABLE else "cpu"
        self._yolo_model = YOLO(model_path)
        self._yolo_model.to(self.device)

        if hasattr(self._yolo_model, "names") and self._yolo_model.names:
            self.class_names = dict(self._yolo_model.names)
            self.num_classes = len(self.class_names)
        else:
            self.class_names = cfg.get("class_names", {0: "black_smoke"})
            self.num_classes = cfg.get("num_classes", 1)

        self._rknn_list = [self._yolo_model]
        print(f"[GPU] 模型加载成功: {os.path.basename(model_path)}")
        print(f"[GPU] 设备: {self.device}, 类别数: {self.num_classes}")
        print(
            f"[GPU] 置信度: {self.conf_thresh}, NMS: {self.nms_thresh}, "
            f"输入尺寸: {self.imgsz} dtype=FP32"
        )

    def next_core_idx(self):
        """GPU 单实例，兼容 RK 路由的 next_core_idx 调用。"""
        return 0

    def _predict(self, image):
        """与 RK FLOAT 对齐：FP32 推理，避免 YOLO26 在 FP16 下出空框。

        不传 half=：Ultralytics 已弃用该参数，每帧都会刷 WARNING 把 app.log 撑爆；
        默认即为 FP32，效果与原先 half=False 一致。
        """
        return self._yolo_model.predict(
            source=image,
            conf=float(self.conf_thresh),
            iou=float(self.nms_thresh),
            imgsz=int(self.imgsz),
            device=self.device,
            verbose=False,
            max_det=int(self.max_det),
        )

    def infer_frame_640(self, frame_640, core_idx=0):
        if frame_640 is None or getattr(frame_640, "size", 0) == 0:
            return [], [], []
        try:
            sz = self.imgsz
            if frame_640.shape[:2] != (sz, sz):
                frame_640 = cv2.resize(frame_640, (sz, sz))
            frame_640 = np.ascontiguousarray(frame_640, dtype=np.uint8)
            results = self._predict(frame_640)
            boxes, scores, class_ids = self._parse_yolo_results(results)
            self._infer_count += 1
            if self._infer_count <= 3 or (not boxes and self._infer_count % 50 == 0):
                print(
                    f"[GPU] infer#{self._infer_count} boxes={len(boxes)} "
                    f"max_score={max(scores) if scores else 0:.3f} "
                    f"conf>={self.conf_thresh}",
                    flush=True,
                )
            return boxes, scores, class_ids
        except Exception as exc:
            print(f"[GPU] 推理异常: {exc}")
            return [], [], []

    def infer_frame(self, frame, core_idx=0):
        if frame is None or getattr(frame, "size", 0) == 0:
            return [], [], []
        try:
            results = self._predict(frame)
            return self._parse_yolo_results(results)
        except Exception as exc:
            print(f"[GPU] 推理异常: {exc}")
            return [], [], []

    @staticmethod
    def _to_numpy(val):
        if val is None:
            return None
        if hasattr(val, "detach"):
            val = val.detach().cpu().numpy()
        elif hasattr(val, "cpu"):
            val = val.cpu().numpy()
        return np.asarray(val)

    @classmethod
    def _parse_yolo_results(cls, results):
        boxes, scores, class_ids = [], [], []
        for r in results or []:
            b = getattr(r, "boxes", None)
            if b is None:
                continue
            xyxy = cls._to_numpy(getattr(b, "xyxy", None))
            confs = cls._to_numpy(getattr(b, "conf", None))
            clses = cls._to_numpy(getattr(b, "cls", None))
            if xyxy is None or len(xyxy) == 0:
                continue
            xyxy = np.atleast_2d(xyxy)
            if confs is None:
                confs = np.ones((xyxy.shape[0],), dtype=np.float32)
            else:
                confs = np.asarray(confs).reshape(-1)
            if clses is None:
                clses = np.zeros((xyxy.shape[0],), dtype=np.int64)
            else:
                clses = np.asarray(clses).reshape(-1)
            for i in range(xyxy.shape[0]):
                x1, y1, x2, y2 = xyxy[i][:4]
                boxes.append([int(x1), int(y1), int(x2), int(y2)])
                scores.append(float(confs[i] if i < len(confs) else 0.0))
                class_ids.append(int(clses[i] if i < len(clses) else 0))
        return boxes, scores, class_ids

    def release(self):
        if self._active_capture is not None:
            try:
                self._active_capture.release()
            except Exception as exc:
                print(f"[GPU] 释放视频输入异常: {exc}")
            self._active_capture = None
        if self._active_writer is not None:
            try:
                self._active_writer.release()
            except Exception as exc:
                print(f"[GPU] 释放视频输出异常: {exc}")
            self._active_writer = None
        self._yolo_model = None
        self._rknn_list = []
        if CUDA_AVAILABLE and torch is not None:
            try:
                torch.cuda.empty_cache()
            except Exception:
                pass
        print("[GPU] 资源已释放")


def create_engine(
    model_path,
    conf_thresh=None,
    nms_thresh=None,
    model_config=None,
    npu_role="default",
    core_ids=None,
    load_mode=None,
    **_kwargs,
):
    """创建 GPU 推理引擎（兼容 RK 路由传入的 npu_role/core_ids/load_mode）。"""
    if not ULTRALYTICS_AVAILABLE:
        raise RuntimeError(
            "ultralytics 不可用！请安装: pip install torch torchvision ultralytics"
        )
    if not model_path or not os.path.exists(model_path):
        raise FileNotFoundError(f"模型文件不存在: {model_path}")

    ext = os.path.splitext(model_path)[1].lower()
    if ext == ".rknn":
        raise RuntimeError(
            f"当前为 GPU 部署，不支持 .rknn：{os.path.basename(model_path)}\n"
            "请使用 .pt 模型（如 smoke_yolo26n_0923.pt）"
        )
    if ext not in (".pt", ".onnx", ".engine", ""):
        print(f"[Engine] 警告: 非常规扩展名 {ext}，仍尝试按 YOLO 加载")

    device = "CUDA" if CUDA_AVAILABLE else "CPU"
    print(
        f"[Engine] 使用 {device} + Ultralytics 推理 "
        f"model={os.path.basename(model_path)} role={npu_role}"
    )
    return GPUInferenceEngine(
        model_path,
        conf_thresh=conf_thresh,
        nms_thresh=nms_thresh,
        model_config=model_config,
        npu_role=npu_role,
        core_ids=core_ids,
        load_mode=load_mode or "gpu",
    )
