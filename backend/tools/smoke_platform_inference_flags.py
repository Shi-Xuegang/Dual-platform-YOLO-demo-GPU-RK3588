#!/usr/bin/env python3
"""双平台推理标志冒烟：验证 is_inference_available 不冻死、GPU/RK 文案与探测分支。

不依赖真实 CUDA / NPU；用 mock 注入探测结果。
用法（在 backend 目录）:
  python tools/smoke_platform_inference_flags.py
"""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE = os.path.join(ROOT, "core")
for p in (CORE, ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)


def _reset(ie):
    ie._probed_platform = None
    ie.INFERENCE_AVAILABLE = False
    ie.INFERENCE_BACKEND = "none"
    ie.CUDA_AVAILABLE = False
    ie.ULTRALYTICS_AVAILABLE = False
    ie.RKNN_AVAILABLE = False
    ie.GPUInferenceEngine = None
    ie.RKNNInferenceEngine = None


def main() -> int:
    import engines.inference_engine as ie

    # 1) 旧写法会冻死 False；新 API 必须读到探测后的 True
    _reset(ie)
    frozen = ie.INFERENCE_AVAILABLE  # 模拟 from engines import INFERENCE_AVAILABLE
    assert frozen is False

    ie.ULTRALYTICS_AVAILABLE = True
    ie.CUDA_AVAILABLE = True
    ie.INFERENCE_AVAILABLE = True
    ie.INFERENCE_BACKEND = "gpu"
    ie._probed_platform = "gpu"
    ie._sync_package_flags()

    assert frozen is False, "布尔常量导入后应仍为旧值（证明为何不能再用它判断）"
    assert ie.is_inference_available(refresh=False) is True, "运行时 API 应读到 True"

    # 2) 提示文案按平台分离
    assert "ultralytics" in ie.inference_unavailable_hint("gpu")
    assert "rknnlite" in ie.inference_unavailable_hint("rk3588")
    assert "选择" in ie.inference_unavailable_hint("")

    # 3) GPU 探测：不要求 rknnlite；有 ultralytics 即 available
    _reset(ie)

    class _FakeGpu:
        pass

    import types

    fake_gpu = types.ModuleType("engines.gpu_engine")
    fake_gpu.CUDA_AVAILABLE = True
    fake_gpu.ULTRALYTICS_AVAILABLE = True
    fake_gpu.GPUInferenceEngine = _FakeGpu
    sys.modules["engines.gpu_engine"] = fake_gpu

    ie._probe_for_platform("gpu")
    assert ie.INFERENCE_AVAILABLE is True
    assert ie.INFERENCE_BACKEND == "gpu"
    assert ie.RKNN_AVAILABLE is False
    assert ie.is_inference_available(refresh=False) is True

    # 4) 切到 RK：清空探测缓存后应重探，且不沿用 GPU 的 True 而不查 rknn
    ie._probed_platform = None
    # 不注入 rknnlite → RK 应为 False
    ie._probe_for_platform("rk3588")
    # 若本机碰巧装了 rknnlite，则 True；否则 False。两边都合法，关键是 backend 标记正确。
    if ie.RKNN_AVAILABLE:
        assert ie.INFERENCE_BACKEND == "rknn"
        assert ie.is_inference_available(refresh=False) is True
    else:
        assert ie.INFERENCE_AVAILABLE is False
        assert ie.INFERENCE_BACKEND == "none"
        assert ie.is_inference_available(refresh=False) is False

    # 5) 再切回 GPU，应重新可用（mock 仍在）
    ie._probed_platform = None
    ie._probe_for_platform("gpu")
    assert ie.is_inference_available(refresh=False) is True
    assert ie.INFERENCE_BACKEND == "gpu"

    print("PASS: GPU/RK inference flags + is_inference_available + hints")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
