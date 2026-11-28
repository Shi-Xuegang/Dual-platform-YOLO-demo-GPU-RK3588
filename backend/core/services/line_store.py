"""检测线独立配置。最多支持 01～06；实际启用条数跟随 maxInferConcurrent。"""
from __future__ import annotations

import copy
import json
import os
import threading
from typing import Any, Dict, List, Optional, Sequence, Tuple

from config import DEFAULT_MODEL, conf_path, load_nvr_configs, load_saved_config

# 物理上限：与系统配置「同时推理路数」1～6 对齐
ALL_LINES: Tuple[str, ...] = ("01", "02", "03", "04", "05", "06")
LINES = ALL_LINES  # 兼容旧引用
_PATH = conf_path("line_profiles.json")
_lock = threading.Lock()

_YOLO_SKIP = {"available_models", "model_dir", "line", "status", "saved_to"}


def max_line_count() -> int:
    return len(ALL_LINES)


def get_active_line_count() -> int:
    """当前启用的检测线数量（= maxInferConcurrent，钳制在 1～6）。"""
    try:
        from services.exchange_store import load_exchange_config

        n = int(load_exchange_config().get("maxInferConcurrent") or 3)
    except Exception:
        n = 3
    return max(1, min(max_line_count(), n))


def get_active_lines() -> Tuple[str, ...]:
    return ALL_LINES[: get_active_line_count()]


def normalize_line(value: Any) -> str:
    """归一到 01～06；非法返回空串。"""
    text = str(value or "").strip()
    if text in ALL_LINES:
        return text
    if text.isdigit():
        n = int(text)
        if 1 <= n <= max_line_count():
            return f"{n:02d}"
    return ""


def _clean_yolo(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    base = dict(DEFAULT_MODEL)
    if isinstance(raw, dict):
        for key, value in raw.items():
            if key in _YOLO_SKIP:
                continue
            base[key] = value
    return base


def _empty_profiles() -> Dict[str, Dict[str, Any]]:
    saved = _clean_yolo(load_saved_config())
    nvr = load_nvr_configs() or []
    profiles = {}
    for line in ALL_LINES:
        profiles[line] = {
            "yolo": copy.deepcopy(saved),
            "nvr": copy.deepcopy(nvr) if line == "01" else [],
        }
    return profiles


def _load() -> Dict[str, Dict[str, Any]]:
    profiles = _empty_profiles()
    if os.path.isfile(_PATH):
        try:
            with open(_PATH, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                for line in ALL_LINES:
                    item = raw.get(line)
                    if not isinstance(item, dict):
                        continue
                    profiles[line] = {
                        "yolo": _clean_yolo(item.get("yolo")),
                        "nvr": item.get("nvr") if isinstance(item.get("nvr"), list) else [],
                    }
        except (OSError, json.JSONDecodeError):
            pass
    return profiles


def _save(profiles: Dict[str, Dict[str, Any]]) -> None:
    os.makedirs(os.path.dirname(_PATH), exist_ok=True)
    with open(_PATH, "w", encoding="utf-8") as f:
        json.dump(profiles, f, indent=2, ensure_ascii=False)


def ensure_profiles() -> None:
    with _lock:
        if os.path.isfile(_PATH):
            profiles = _load()
        else:
            profiles = _empty_profiles()
        _save(profiles)


def get_line_yolo(line: str) -> Dict[str, Any]:
    key = normalize_line(line)
    if not key:
        return {}
    with _lock:
        profiles = _load()
        return copy.deepcopy(profiles[key]["yolo"])


def save_line_yolo(line: str, data: Dict[str, Any]) -> Dict[str, Any]:
    key = normalize_line(line)
    if not key:
        raise ValueError("检测线仅支持 01～06")
    with _lock:
        profiles = _load()
        profiles[key]["yolo"] = _clean_yolo(data)
        _save(profiles)
        return copy.deepcopy(profiles[key]["yolo"])


def get_line_nvr(line: str) -> List[Dict[str, Any]]:
    key = normalize_line(line)
    if not key:
        return []
    with _lock:
        profiles = _load()
        return copy.deepcopy(profiles[key]["nvr"])


def upsert_line_nvr(line: str, data: Dict[str, Any]) -> Dict[str, Any]:
    key = normalize_line(line)
    if not key:
        raise ValueError("检测线仅支持 01～06")
    import time
    item = dict(data)
    with _lock:
        profiles = _load()
        rows = profiles[key]["nvr"]
        config_id = item.get("id")
        if config_id:
            for i, cfg in enumerate(rows):
                if cfg.get("id") == config_id or str(cfg.get("id")) == str(config_id):
                    rows[i] = item
                    break
            else:
                rows.append(item)
        else:
            item["id"] = int(time.time() * 1000)
            rows.append(item)
        profiles[key]["nvr"] = rows
        _save(profiles)
        return dict(item)


def delete_line_nvr(line: str, config_id: int) -> bool:
    key = normalize_line(line)
    if not key:
        return False
    with _lock:
        profiles = _load()
        rows = profiles[key]["nvr"]
        for i, cfg in enumerate(rows):
            if cfg.get("id") == config_id or str(cfg.get("id")) == str(config_id):
                rows.pop(i)
                profiles[key]["nvr"] = rows
                _save(profiles)
                return True
    return False


def find_line_nvr(line: str, config_id: Any) -> Optional[Dict[str, Any]]:
    if config_id is None:
        return None
    for cfg in get_line_nvr(line):
        if cfg.get("id") == config_id or str(cfg.get("id")) == str(config_id):
            return dict(cfg)
    return None


def list_supported_lines() -> Sequence[str]:
    return ALL_LINES
