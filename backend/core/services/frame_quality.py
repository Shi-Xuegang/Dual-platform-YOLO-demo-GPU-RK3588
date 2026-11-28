"""画面可判读性评估（一期：可配置阈值，E2 确认后调整）。

状态：
  readable   — 可判读
  limited    — 受限（画质边缘，结果需人工留意）
  unreadable — 不可判读（不得当作「未检出疑似黑烟」直接放过）

注意：近黑像素占比不能单独判「不可判读」——黑烟本身会产生大量近黑像素。
整帧过暗仍由 mean_gray 判定；已检出黑烟时不得标 unreadable。
"""
from __future__ import annotations

import json
import os
import threading
from typing import Any, Dict, List, Optional

import cv2
import numpy as np

from config import conf_path

_QUALITY_CONFIG_FILE = conf_path("quality_config.json")
_lock = threading.Lock()
_cached_cfg: Optional[Dict[str, Any]] = None

_DEFAULTS = {
    "enabled": True,
    "sample_every_n": 5,
    "mean_gray_min": 40,
    "mean_gray_max": 220,
    "over_expose_ratio_max": 0.05,
    "under_expose_ratio_max": 0.05,
    "over_thresh": 250,
    "under_thresh": 10,
    "unreadable_ratio": 0.35,
    "limited_ratio": 0.15,
}

STATUS_LABELS = {
    "readable": "可判读",
    "limited": "受限",
    "unreadable": "不可判读",
}


def load_quality_config(force: bool = False) -> Dict[str, Any]:
    global _cached_cfg
    with _lock:
        if _cached_cfg is not None and not force:
            return dict(_cached_cfg)
        cfg = dict(_DEFAULTS)
        if os.path.isfile(_QUALITY_CONFIG_FILE):
            try:
                with open(_QUALITY_CONFIG_FILE, "r", encoding="utf-8-sig") as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    cfg.update(raw)
            except Exception as exc:
                print(f"[Quality] 读取 quality_config.json 失败: {exc}")
        _cached_cfg = cfg
        return dict(cfg)


def get_quality_config_defaults() -> Dict[str, Any]:
    """内置默认值（与 quality_config.json 初始一致）。"""
    return dict(_DEFAULTS)


def save_quality_config(data: Dict[str, Any]) -> Dict[str, Any]:
    """保存画质阈值到 quality_config.json，并刷新内存缓存（下次检测立即生效）。"""
    global _cached_cfg
    if not isinstance(data, dict):
        raise ValueError("无效的画质配置")

    current = load_quality_config(force=True)
    # 只更新已知字段，保留 comment 等扩展键
    allowed = set(_DEFAULTS.keys()) | {"comment"}
    for key, value in data.items():
        if key in allowed:
            current[key] = value

    # 类型与范围校正
    current["enabled"] = bool(current.get("enabled", True))
    current["sample_every_n"] = max(1, int(current.get("sample_every_n") or 5))
    current["mean_gray_min"] = float(current.get("mean_gray_min", 40))
    current["mean_gray_max"] = float(current.get("mean_gray_max", 220))
    current["over_expose_ratio_max"] = float(current.get("over_expose_ratio_max", 0.05))
    current["under_expose_ratio_max"] = float(current.get("under_expose_ratio_max", 0.05))
    current["over_thresh"] = int(current.get("over_thresh", 250))
    current["under_thresh"] = int(current.get("under_thresh", 10))
    current["unreadable_ratio"] = float(current.get("unreadable_ratio", 0.35))
    current["limited_ratio"] = float(current.get("limited_ratio", 0.15))
    if current["mean_gray_min"] > current["mean_gray_max"]:
        current["mean_gray_min"], current["mean_gray_max"] = (
            current["mean_gray_max"], current["mean_gray_min"]
        )
    current.setdefault(
        "comment",
        "一期画质：mean_gray 判过暗/过亮；近黑像素最多「受限」；有烟不标不可判读；"
        "有烟且均灰舒适区时白底板过亮不再标受限",
    )

    with _lock:
        with open(_QUALITY_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(current, f, ensure_ascii=False, indent=2)
            f.write("\n")
        _cached_cfg = dict(current)
        return dict(_cached_cfg)


def analyze_frame(frame_bgr: np.ndarray, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """分析单帧画质，返回均值灰度、过/欠曝占比与单帧状态。"""
    cfg = cfg or load_quality_config()
    if frame_bgr is None or getattr(frame_bgr, "size", 0) == 0:
        return {
            "status": "unreadable",
            "mean_gray": 0.0,
            "over_ratio": 1.0,
            "under_ratio": 1.0,
            "reason": "empty_frame",
        }

    if len(frame_bgr.shape) == 3:
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    else:
        gray = frame_bgr

    # 降采样减轻 RK3588 CPU 压力
    h, w = gray.shape[:2]
    if max(h, w) > 640:
        scale = 640.0 / float(max(h, w))
        gray = cv2.resize(
            gray,
            (max(1, int(w * scale)), max(1, int(h * scale))),
            interpolation=cv2.INTER_AREA,
        )

    mean_gray = float(np.mean(gray))
    total = float(gray.size) or 1.0
    over_thresh = int(cfg.get("over_thresh", 250))
    under_thresh = int(cfg.get("under_thresh", 10))
    over_ratio = float(np.count_nonzero(gray >= over_thresh)) / total
    under_ratio = float(np.count_nonzero(gray <= under_thresh)) / total

    mean_min = float(cfg.get("mean_gray_min", 40))
    mean_max = float(cfg.get("mean_gray_max", 220))
    over_max = float(cfg.get("over_expose_ratio_max", 0.05))
    under_max = float(cfg.get("under_expose_ratio_max", 0.05))

    reasons = []
    bad = False
    edge = False
    if mean_gray < mean_min or mean_gray > mean_max:
        bad = True
        reasons.append("mean_gray_out_of_range")
    elif mean_gray < mean_min + 10 or mean_gray > mean_max - 10:
        edge = True
        reasons.append("mean_gray_near_edge")

    if over_ratio > over_max:
        bad = True
        reasons.append("over_expose")
    elif over_ratio > over_max * 0.6:
        edge = True
        reasons.append("over_expose_edge")

    # 近黑像素占比：黑烟会制造大量近黑点，禁止单独抬升为 unreadable。
    # 真正全黑/过暗由上方 mean_gray 负责；此处最多标「受限」。
    if under_ratio > under_max:
        edge = True
        reasons.append("under_dark_pixels")
    elif under_ratio > under_max * 0.6:
        edge = True
        reasons.append("under_dark_pixels_edge")

    if bad:
        status = "unreadable"
    elif edge:
        status = "limited"
    else:
        status = "readable"

    return {
        "status": status,
        "mean_gray": round(mean_gray, 2),
        "over_ratio": round(over_ratio, 4),
        "under_ratio": round(under_ratio, 4),
        "reason": ",".join(reasons) if reasons else "ok",
    }


def apply_smoke_readability_guard(
    summary: Optional[Dict[str, Any]],
    *,
    smoke_frame_count: int = 0,
    ringelmann_max_level: float = 0.0,
) -> Dict[str, Any]:
    """已检出黑烟时的画质护栏。

    1) 不得标「不可判读」→ 降至「受限」（仍提示留意，但不弹「不得放过」）。
    2) 若整段均灰仍落在舒适区（默认约 60～200）：白底板过亮斑块、
       黑烟近黑像素导致的「受限」视为可判读。真过暗/真过亮（均灰越界）仍保留提醒。
    """
    if not summary:
        return {
            "readabilityStatus": "readable",
            "readabilityLabel": STATUS_LABELS["readable"],
            "sampleCount": 0,
        }
    out = dict(summary)
    has_smoke = int(smoke_frame_count or 0) > 0 or float(ringelmann_max_level or 0) > 0
    if not has_smoke:
        return out

    status = (out.get("readabilityStatus") or "").strip()
    if status == "unreadable":
        out["readabilityStatus"] = "limited"
        out["readabilityLabel"] = STATUS_LABELS["limited"]
        out["smokeGuardApplied"] = True
        prev = (out.get("reason") or "").strip()
        out["reason"] = f"{prev},smoke_guard" if prev else "smoke_guard"
        status = "limited"

    # 均灰舒适区：相对配置阈值各留约 20 的边距（默认 40～220 → 60～200）
    qcfg = out.get("qualityConfig") or {}
    try:
        mean_min = float(qcfg.get("mean_gray_min", _DEFAULTS["mean_gray_min"]))
        mean_max = float(qcfg.get("mean_gray_max", _DEFAULTS["mean_gray_max"]))
    except (TypeError, ValueError):
        mean_min = float(_DEFAULTS["mean_gray_min"])
        mean_max = float(_DEFAULTS["mean_gray_max"])
    try:
        mean_avg = float(out.get("meanGrayAvg") or 0)
    except (TypeError, ValueError):
        mean_avg = 0.0
    mid_lo = mean_min + 20.0
    mid_hi = mean_max - 20.0
    if mid_lo > mid_hi:
        mid_lo, mid_hi = mean_min, mean_max

    if status == "limited" and mid_lo <= mean_avg <= mid_hi:
        out["readabilityStatus"] = "readable"
        out["readabilityLabel"] = STATUS_LABELS["readable"]
        out["smokeBrightBgGuardApplied"] = True
        prev = (out.get("reason") or "").strip()
        out["reason"] = (
            f"{prev},smoke_bright_bg_guard" if prev else "smoke_bright_bg_guard"
        )
    return out


class QualityTracker:
    """检测过程中按间隔抽样，任务结束汇总三态。"""

    def __init__(self, cfg: Optional[Dict[str, Any]] = None):
        self.cfg = cfg or load_quality_config()
        self.enabled = bool(self.cfg.get("enabled", True))
        self.sample_every_n = max(1, int(self.cfg.get("sample_every_n", 5) or 5))
        self._samples: List[Dict[str, Any]] = []
        self._processed = 0

    def maybe_sample(self, frame_bgr: np.ndarray, frame_idx: int = 0) -> Optional[Dict[str, Any]]:
        if not self.enabled:
            return None
        self._processed += 1
        if (self._processed - 1) % self.sample_every_n != 0:
            return None
        result = analyze_frame(frame_bgr, self.cfg)
        result["frame_idx"] = int(frame_idx)
        self._samples.append(result)
        return result

    def summarize(self) -> Dict[str, Any]:
        if not self.enabled:
            return {
                "readabilityStatus": "readable",
                "readabilityLabel": STATUS_LABELS["readable"],
                "sampleCount": 0,
                "unreadableRatio": 0.0,
                "limitedRatio": 0.0,
                "meanGrayAvg": 0.0,
                "qualityConfig": {
                    k: self.cfg.get(k) for k in (
                        "mean_gray_min", "mean_gray_max",
                        "over_expose_ratio_max", "under_expose_ratio_max",
                        "unreadable_ratio", "limited_ratio",
                    )
                },
                "disabled": True,
            }

        n = len(self._samples)
        if n == 0:
            return {
                "readabilityStatus": "limited",
                "readabilityLabel": STATUS_LABELS["limited"],
                "sampleCount": 0,
                "unreadableRatio": 0.0,
                "limitedRatio": 0.0,
                "meanGrayAvg": 0.0,
                "reason": "no_samples",
                "qualityConfig": {
                    k: self.cfg.get(k) for k in (
                        "mean_gray_min", "mean_gray_max",
                        "over_expose_ratio_max", "under_expose_ratio_max",
                        "unreadable_ratio", "limited_ratio",
                    )
                },
            }

        unreadable_n = sum(1 for s in self._samples if s.get("status") == "unreadable")
        limited_n = sum(1 for s in self._samples if s.get("status") == "limited")
        unreadable_ratio = unreadable_n / float(n)
        limited_ratio = limited_n / float(n)
        mean_avg = float(np.mean([float(s.get("mean_gray") or 0) for s in self._samples]))

        u_th = float(self.cfg.get("unreadable_ratio", 0.35))
        l_th = float(self.cfg.get("limited_ratio", 0.15))
        if unreadable_ratio >= u_th:
            status = "unreadable"
        elif (unreadable_ratio + limited_ratio) >= l_th:
            status = "limited"
        else:
            status = "readable"

        return {
            "readabilityStatus": status,
            "readabilityLabel": STATUS_LABELS.get(status, status),
            "sampleCount": n,
            "unreadableCount": unreadable_n,
            "limitedCount": limited_n,
            "unreadableRatio": round(unreadable_ratio, 4),
            "limitedRatio": round(limited_ratio, 4),
            "meanGrayAvg": round(mean_avg, 2),
            "qualityConfig": {
                k: self.cfg.get(k) for k in (
                    "mean_gray_min", "mean_gray_max",
                    "over_expose_ratio_max", "under_expose_ratio_max",
                    "unreadable_ratio", "limited_ratio",
                )
            },
        }
