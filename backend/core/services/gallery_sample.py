"""检测图抽检：时间窗抽稀 + 软上限（可配置），替代写死的 24 张。

配置（yolo_config.json，可选）：
  gallery_min_interval_sec  默认 0.5
  gallery_soft_max          默认 80
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Sequence

# 默认：0.5s 窗内留最高级；软顶 80（再按事件时长自适应压一层）
DEFAULT_GALLERY_MIN_INTERVAL_SEC = 0.5
DEFAULT_GALLERY_SOFT_MAX = 80


def _safe_float(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def load_gallery_sample_config() -> Dict[str, float]:
    """从 yolo_config.json 读抽检参数；失败则用默认。"""
    interval = DEFAULT_GALLERY_MIN_INTERVAL_SEC
    soft_max = float(DEFAULT_GALLERY_SOFT_MAX)
    try:
        from config import conf_path
        import json

        path = conf_path("yolo_config.json")
        if path and os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as f:
                cfg = json.load(f) or {}
            if cfg.get("gallery_min_interval_sec") is not None:
                interval = max(0.05, float(cfg["gallery_min_interval_sec"]))
            if cfg.get("gallery_soft_max") is not None:
                soft_max = max(8.0, float(cfg["gallery_soft_max"]))
    except Exception:
        pass
    return {
        "min_interval_sec": interval,
        "soft_max": int(soft_max),
    }


def _clip_ts(clip: Dict[str, Any]) -> float:
    if clip.get("timestamp") is not None:
        return _safe_float(clip.get("timestamp"))
    # 兼容任务内 smoke_clips / 帧索引
    if clip.get("frame_idx") is not None:
        return _safe_float(clip.get("frame_idx"))
    return 0.0


def _clip_level(clip: Dict[str, Any]) -> float:
    return _safe_float(
        clip.get("ringelmannLevel")
        or clip.get("ringelmann_level")
        or clip.get("level")
    )


def _clip_conf(clip: Dict[str, Any]) -> float:
    return _safe_float(clip.get("confidence") or clip.get("score"))


def _clip_rank(clip: Dict[str, Any]) -> float:
    return _clip_level(clip) * 1000.0 + _clip_conf(clip)


def adaptive_soft_max(clips: Sequence[Dict[str, Any]], configured: int) -> int:
    """按事件时长自适应：约 2 张/秒，夹在 [8, configured] 之间。"""
    configured = max(8, int(configured or DEFAULT_GALLERY_SOFT_MAX))
    if not clips:
        return configured
    ts_list = [_clip_ts(c) for c in clips]
    duration = max(ts_list) - min(ts_list)
    if duration <= 0:
        return configured
    return max(8, min(configured, int(duration * 2) + 1))


def thin_by_interval(
    clips: List[Dict[str, Any]],
    min_interval_sec: float,
) -> List[Dict[str, Any]]:
    """固定时间窗：窗内只留等级最高（同级比置信度）。"""
    if not clips:
        return []
    if min_interval_sec <= 0:
        return list(clips)
    ordered = sorted(clips, key=lambda c: (_clip_ts(c), _clip_rank(c)))
    kept: List[Dict[str, Any]] = []
    window_start = _clip_ts(ordered[0])
    best = ordered[0]
    for clip in ordered[1:]:
        ts = _clip_ts(clip)
        if ts - window_start < min_interval_sec:
            if _clip_rank(clip) > _clip_rank(best):
                best = clip
        else:
            kept.append(best)
            window_start = ts
            best = clip
    kept.append(best)
    return kept


def enforce_soft_max(
    clips: List[Dict[str, Any]],
    soft_max: int,
) -> List[Dict[str, Any]]:
    """超过软顶时时间轴均匀再抽，并强制保留峰值帧。"""
    soft_max = max(1, int(soft_max))
    if len(clips) <= soft_max:
        return list(clips)
    ordered = sorted(clips, key=lambda c: (_clip_ts(c), _clip_rank(c)))
    n = len(ordered)
    indices = set()
    if soft_max == 1:
        indices.add(0)
    else:
        for i in range(soft_max):
            indices.add(int(round(i * (n - 1) / (soft_max - 1))))
    peak_i = max(range(n), key=lambda i: (_clip_rank(ordered[i]), i))
    if peak_i not in indices:
        farthest = max(indices, key=lambda i: abs(i - peak_i))
        indices.discard(farthest)
        indices.add(peak_i)
    return [ordered[i] for i in sorted(indices)]


def select_typical_smoke_clips(
    clips: List[Dict[str, Any]],
    max_count: Optional[int] = None,
    min_interval_sec: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """上报/任务检测图抽检入口。

    1) 按 min_interval_sec 时间窗抽稀（默认 0.5s）
    2) 软上限 = min(配置 soft_max 或入参 max_count, 按时长自适应)
    3) 峰值帧始终保留
    """
    if not clips:
        return []
    cfg = load_gallery_sample_config()
    interval = (
        float(min_interval_sec)
        if min_interval_sec is not None
        else float(cfg["min_interval_sec"])
    )
    cfg_soft = int(cfg["soft_max"])
    if max_count is None:
        configured_cap = cfg_soft
    elif int(max_count) <= 40:
        # 兼容旧调用 select_typical_smoke_clips(clips, 24|40)：改走配置软顶
        configured_cap = cfg_soft
    else:
        configured_cap = int(max_count)

    thinned = thin_by_interval(clips, interval)
    cap = adaptive_soft_max(thinned, configured_cap)
    return enforce_soft_max(thinned, cap)


def pick_gallery_frames(
    frames: Sequence[Dict[str, Any]],
    fps: float = 25.0,
    max_n: Optional[int] = None,
    min_interval_sec: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """事件打包用：帧字典 → 抽检列表（与 select_typical_smoke_clips 同策略）。"""
    fps = max(float(fps or 25.0), 1.0)
    normalized: List[Dict[str, Any]] = []
    for fr in frames or []:
        item = dict(fr)
        if item.get("timestamp") is None and item.get("frame_idx") is not None:
            item["timestamp"] = _safe_float(item.get("frame_idx")) / fps
        normalized.append(item)
    return select_typical_smoke_clips(
        normalized,
        max_count=max_n,
        min_interval_sec=min_interval_sec,
    )
