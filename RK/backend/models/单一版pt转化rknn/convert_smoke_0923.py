#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
smoke_yolo26n_0923.pt -> ONNX -> RKNN（对齐现网 0820 FLOAT 配置）

环境：WSL Ubuntu + conda env rknn232
  source ~/miniconda/etc/profile.d/conda.sh && conda activate rknn232
  python convert_smoke_0923.py

RKNN 配置（与 smoke_yolo26n_0820_rk3588_FLOAT_640.rknn 二进制一致）:
  mean=[0,0,0]  std=[1,1,1]  rgb2bgr=False  float(无量化)
推理侧 JSON:
  nchw + normalize [0, 1/255] + output_format=nmsed
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
MODELS_DIR = SCRIPT_DIR.parent

PT_PATH = MODELS_DIR / "smoke_yolo26n_0923.pt"
WORK_DIR = SCRIPT_DIR / "_build_0923"
OUT_STEM = "smoke_yolo26n_0923_rk3588_FLOAT_640"
RKNN_PATH = MODELS_DIR / f"{OUT_STEM}.rknn"
JSON_PATH = MODELS_DIR / f"{OUT_STEM}.json"

IMG_SIZE = 640
OPSET = 12
PLATFORM = "rk3588"

# 与现网 0820 FLOAT 一致（Python 侧做 /255，RKNN 内 std=1）
RKNN_MEAN = [[0, 0, 0]]
RKNN_STD = [[1, 1, 1]]
RKNN_RGB2BGR = False


def step1_pt_to_onnx(pt_path: Path, work_dir: Path) -> Path:
    from ultralytics import YOLO
    import onnx

    print("\n" + "=" * 60)
    print("[1/3] PT -> ONNX")
    print("=" * 60)

    if not pt_path.exists():
        raise FileNotFoundError(f"PT 不存在: {pt_path}")

    model = YOLO(str(pt_path))
    print(f"加载: {pt_path}")
    print(f"task={getattr(model, 'task', '?')} names={getattr(model, 'names', '?')}")

    # YOLO26 end2end 会忽略 nms=True；输出仍为 [1,300,6]
    exported = model.export(
        format="onnx",
        imgsz=IMG_SIZE,
        batch=1,
        simplify=True,
        opset=OPSET,
        half=False,
        dynamic=False,
        nms=False,
        device="cpu",
        verbose=True,
    )
    src = Path(exported)
    onnx_path = work_dir / f"{OUT_STEM}.onnx"
    if src.resolve() != onnx_path.resolve():
        shutil.copy2(src, onnx_path)
        # 清理 ultralytics 默认落到 models/ 下的同名 onnx，避免污染
        default_onnx = pt_path.with_suffix(".onnx")
        if default_onnx.exists() and default_onnx.resolve() != onnx_path.resolve():
            try:
                default_onnx.unlink()
                print(f"已清理临时文件: {default_onnx}")
            except OSError as e:
                print(f"清理临时 onnx 失败(可忽略): {e}")

    m = onnx.load(str(onnx_path))
    onnx.checker.check_model(m)
    for out in m.graph.output:
        shape = [d.dim_value if d.dim_value > 0 else (d.dim_param or "?")
                 for d in out.type.tensor_type.shape.dim]
        print(f"ONNX 输出 {out.name}: {shape}")
        if shape != [1, 300, 6]:
            print(f"[WARN] 期望 [1,300,6]，实际 {shape} —— 请确认后处理路径")

    print(f"ONNX: {onnx_path}")
    return onnx_path


def step2_onnx_to_rknn(onnx_path: Path, rknn_path: Path) -> Path:
    from rknn.api import RKNN

    print("\n" + "=" * 60)
    print("[2/3] ONNX -> RKNN")
    print("=" * 60)
    print(f"mean={RKNN_MEAN} std={RKNN_STD} rgb2bgr={RKNN_RGB2BGR}")
    print(f"platform={PLATFORM} quantization=False (FLOAT)")

    rknn = RKNN(verbose=True)
    rknn.config(
        mean_values=RKNN_MEAN,
        std_values=RKNN_STD,
        quant_img_RGB2BGR=RKNN_RGB2BGR,
        target_platform=PLATFORM,
    )

    ret = rknn.load_onnx(model=str(onnx_path), input_size_list=[[1, 3, IMG_SIZE, IMG_SIZE]])
    if ret != 0:
        rknn.release()
        raise RuntimeError(f"load_onnx 失败: {ret}")

    ret = rknn.build(do_quantization=False)
    if ret != 0:
        rknn.release()
        raise RuntimeError(f"build 失败: {ret}")

    ret = rknn.export_rknn(str(rknn_path))
    if ret != 0:
        rknn.release()
        raise RuntimeError(f"export_rknn 失败: {ret}")

    rknn.release()
    print(f"RKNN: {rknn_path} ({rknn_path.stat().st_size} bytes)")
    return rknn_path


def step3_write_json_and_verify(rknn_path: Path, json_path: Path) -> None:
    print("\n" + "=" * 60)
    print("[3/3] 写 JSON + 校验 RKNN 配置")
    print("=" * 60)

    cfg = {
        "version": "yolo26",
        "imgsz": IMG_SIZE,
        "num_classes": 1,
        # 与现网 0820 JSON 显示名一致；PT 内 names 为 smoke，仅展示用
        "class_names": {"0": "black_smoke"},
        "platform": PLATFORM,
        "conf_thresh": 0.25,
        "nms_thresh": 0.45,
        "max_det": 300,
        "input_layout": "nchw",
        "color_space": "rgb",
        "normalize": [0.0, 0.00392156862745098],
        "output_format": "nmsed",
    }
    json_path.write_text(json.dumps(cfg, indent=4, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"JSON: {json_path}")

    data = rknn_path.read_bytes()
    mean_m = re.search(rb"'mean':\s*\[([^\]]+)\]", data)
    std_m = re.search(rb"'std':\s*\[([^\]]+)\]", data)
    rgb_m = re.search(rb"'rgb2bgr':\s*(True|False)", data)
    shape_m = re.search(rb"'shape':\s*\[([^\]]+)\].{0,80}'dtype'", data)
    # 优先找 output 的 shape
    out_shape = None
    for m in re.finditer(rb"'shape':\s*\[([^\]]+)\]", data):
        s = m.group(1).decode("ascii", errors="ignore")
        if "300" in s and "6" in s:
            out_shape = s
            break

    mean_s = mean_m.group(1).decode() if mean_m else "?"
    std_s = std_m.group(1).decode() if std_m else "?"
    rgb_s = rgb_m.group(1).decode() if rgb_m else "?"
    print(f"  mean={mean_s}")
    print(f"  std={std_s}")
    print(f"  rgb2bgr={rgb_s}")
    print(f"  output_shape~={out_shape or '?'}")

    ok = ("0, 0, 0" in mean_s or "0,0,0" in mean_s.replace(" ", "")) and (
        "1, 1, 1" in std_s or "1,1,1" in std_s.replace(" ", "")
    ) and rgb_s == "False"
    if not ok:
        raise RuntimeError("RKNN 配置校验未通过，请勿部署")
    print("  [OK] 配置与 0820 FLOAT 对齐")


def main():
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    print("PT  :", PT_PATH)
    print("RKNN:", RKNN_PATH)
    print("JSON:", JSON_PATH)

    onnx_path = step1_pt_to_onnx(PT_PATH, WORK_DIR)
    step2_onnx_to_rknn(onnx_path, RKNN_PATH)
    step3_write_json_and_verify(RKNN_PATH, JSON_PATH)

    print("\n" + "=" * 60)
    print("转换成功")
    print(f"  {RKNN_PATH.name}")
    print(f"  {JSON_PATH.name}")
    print("部署: 在 yolo_config.json / 前端把 model_file 改成上述 .rknn 文件名")
    print("=" * 60)


if __name__ == "__main__":
    main()
