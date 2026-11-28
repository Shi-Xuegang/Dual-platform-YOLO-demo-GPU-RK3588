"""站点配置（StationCode / 站名 / 时钟偏差阈值）。"""
from __future__ import annotations

import json
import os
import threading
from typing import Any, Dict

from config import conf_path

_STATION_CONFIG_FILE = conf_path("station_config.json")
_lock = threading.Lock()
_cached: Dict[str, Any] | None = None

_DEFAULTS = {
    "stationCode": "31010501",
    "stationName": "检测站",
    "lineName": "",
    "clockSkewWarnSec": 5,
}


def get_station_defaults() -> Dict[str, Any]:
    return dict(_DEFAULTS)


def load_station_config(force: bool = False) -> Dict[str, Any]:
    global _cached
    with _lock:
        if _cached is not None and not force:
            return dict(_cached)
        cfg = dict(_DEFAULTS)
        if os.path.isfile(_STATION_CONFIG_FILE):
            try:
                with open(_STATION_CONFIG_FILE, "r", encoding="utf-8-sig") as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    cfg.update(raw)
            except Exception as exc:
                print(f"[Station] 读取 station_config.json 失败: {exc}")
        cfg["stationCode"] = str(cfg.get("stationCode") or _DEFAULTS["stationCode"]).strip()
        cfg["stationName"] = str(cfg.get("stationName") or _DEFAULTS["stationName"]).strip()
        cfg["lineName"] = str(cfg.get("lineName") or "").strip()
        try:
            cfg["clockSkewWarnSec"] = max(1, int(cfg.get("clockSkewWarnSec") or 5))
        except (TypeError, ValueError):
            cfg["clockSkewWarnSec"] = 5
        _cached = cfg
        return dict(cfg)


def save_station_config(data: Dict[str, Any]) -> Dict[str, Any]:
    global _cached
    if not isinstance(data, dict):
        raise ValueError("无效的站点配置")
    current = load_station_config(force=True)
    for key in ("stationCode", "stationName", "lineName", "clockSkewWarnSec", "comment"):
        if key in data:
            current[key] = data[key]
    current["stationCode"] = str(current.get("stationCode") or "").strip() or _DEFAULTS["stationCode"]
    current["stationName"] = str(current.get("stationName") or "").strip() or _DEFAULTS["stationName"]
    current["lineName"] = str(current.get("lineName") or "").strip()
    try:
        current["clockSkewWarnSec"] = max(1, int(current.get("clockSkewWarnSec") or 5))
    except (TypeError, ValueError):
        current["clockSkewWarnSec"] = 5
    current.setdefault("comment", "站点编码等现场可改；时钟偏差告警阈值单位为秒")
    with _lock:
        with open(_STATION_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(current, f, ensure_ascii=False, indent=2)
            f.write("\n")
        _cached = dict(current)
        return dict(_cached)
