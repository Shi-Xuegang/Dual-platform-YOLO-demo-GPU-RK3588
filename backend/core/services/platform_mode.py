"""运行平台选择：gpu | rk3588。

由用户主动配置并持久化到 conf/platform.json；不做硬件自动探测。
有检测任务运行时禁止切换。
"""
from __future__ import annotations

import json
import os
import threading
from typing import Any, Dict, Optional, Tuple

_lock = threading.RLock()
_VALID = ("gpu", "rk3588")


def _platform_path() -> str:
    try:
        from config import conf_path

        return conf_path("platform.json")
    except Exception:
        base = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        return os.path.join(base, "conf", "platform.json")


def _default_payload() -> Dict[str, Any]:
    return {"platform": None, "configured": False}


def load_platform_config() -> Dict[str, Any]:
    path = _platform_path()
    with _lock:
        if not os.path.isfile(path):
            return _default_payload()
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f) or {}
        except Exception:
            return _default_payload()
        platform = data.get("platform")
        if platform not in _VALID:
            return _default_payload()
        return {
            "platform": platform,
            "configured": bool(data.get("configured", True)),
        }


def save_platform_config(payload: Dict[str, Any]) -> None:
    path = _platform_path()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with _lock:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, path)


def is_configured() -> bool:
    cfg = load_platform_config()
    return bool(cfg.get("configured")) and cfg.get("platform") in _VALID


def get_platform() -> Optional[str]:
    cfg = load_platform_config()
    if not cfg.get("configured"):
        return None
    p = cfg.get("platform")
    return p if p in _VALID else None


def require_platform() -> str:
    """已配置则返回平台；否则抛出 RuntimeError。"""
    p = get_platform()
    if not p:
        raise RuntimeError("请先选择运行平台（GPU 或 RK3588）")
    return p


def is_gpu() -> bool:
    return get_platform() == "gpu"


def is_rk() -> bool:
    return get_platform() == "rk3588"


def detection_busy_reason() -> Optional[str]:
    """有活跃检测/监视任务时返回原因，否则 None。"""
    try:
        from services.state import task_states, task_lock

        busy_status = (
            "pending",
            "starting",
            "running",
            "detecting",
            "finalizing",
            "paused",
            "stopping",
        )
        with task_lock:
            for tid, task in list(task_states.items()):
                if not isinstance(task, dict):
                    continue
                st = str(task.get("status") or "")
                if st in busy_status:
                    return f"任务进行中: {tid} ({st})"
    except Exception:
        pass

    try:
        from services.offline_detect_queue import is_queue_active

        if is_queue_active():
            return "离线检测队列运行中"
    except Exception:
        pass

    try:
        from services import http_watch as hw

        if hw.is_watch_active():
            return "HTTP 目录监视运行中"
    except Exception:
        pass

    try:
        from services.batch_offline import is_batch_active

        if is_batch_active():
            return "批量离线检测运行中"
    except Exception:
        pass

    return None


def is_detection_busy() -> bool:
    return detection_busy_reason() is not None


def assert_can_switch() -> Tuple[bool, str]:
    reason = detection_busy_reason()
    if reason:
        return False, f"检测进行中不可切换平台（{reason}）"
    return True, ""


def apply_platform_defaults(platform: str) -> None:
    """首次选择或切换平台时，补齐平台相关默认（不粗暴覆盖已有业务配置）。"""
    platform = (platform or "").strip().lower()
    if platform not in _VALID:
        return
    try:
        from config import platform_defaults, save_config_to_file, load_saved_config
        from services.exchange_store import load_exchange_config, save_exchange_config

        defaults = platform_defaults(platform)
        yolo_defs = defaults.get("yolo") or {}
        saved = load_saved_config() or {}
        if not isinstance(saved, dict):
            saved = {}
        changed = False
        # 首次或模型后缀与平台不符时，切换默认模型文件
        cur_model = str(saved.get("model_file") or "")
        want_model = str(yolo_defs.get("model_file") or "")
        if want_model and (
            not cur_model
            or (platform == "gpu" and cur_model.lower().endswith(".rknn"))
            or (platform == "rk3588" and not cur_model.lower().endswith(".rknn"))
        ):
            saved["model_file"] = want_model
            changed = True
        for k, v in yolo_defs.items():
            if k == "model_file":
                continue
            if k not in saved or saved.get(k) is None:
                saved[k] = v
                changed = True
        if changed:
            save_config_to_file(saved)
            try:
                from services import state as _state

                _state.yolo_config.update(saved)
            except Exception:
                pass

        ex = load_exchange_config()
        ex_defs = defaults.get("exchange") or {}
        ex_changed = False
        for k, v in ex_defs.items():
            if k not in ex or ex.get(k) is None:
                ex[k] = v
                ex_changed = True
        # 切换平台时校正并发上限范围
        try:
            mic = int(ex.get("maxInferConcurrent") or 0)
        except Exception:
            mic = 0
        max_c = int(ex_defs.get("maxInferConcurrentMax") or 6)
        min_c = 1
        if mic < min_c or mic > max_c:
            ex["maxInferConcurrent"] = int(ex_defs.get("maxInferConcurrent") or min_c)
            ex_changed = True
        if platform == "rk3588" and not ex.get("rknnLoadMode"):
            ex["rknnLoadMode"] = "single"
            ex_changed = True

        # 切换平台时校正 MySQL 库名/主机（密码不覆盖）
        mysql_defs = defaults.get("mysql") or {}
        if mysql_defs:
            mysql = dict(ex.get("mysql") or {}) if isinstance(ex.get("mysql"), dict) else {}
            cur_db = str(mysql.get("database") or "")
            want_db = str(mysql_defs.get("database") or "")
            need_mysql = False
            if want_db and cur_db != want_db:
                need_mysql = True
            if platform == "rk3588" and cur_db in ("", "heiyan_detect"):
                need_mysql = True
            if platform == "gpu" and cur_db in ("", "rk_detect"):
                need_mysql = True
            if need_mysql:
                for k, v in mysql_defs.items():
                    mysql[k] = v
                mysql["enabled"] = True
                mysql.pop("password", None)
                ex["mysql"] = mysql
                ex_changed = True
                _write_mysql_secret_defaults(mysql_defs)

        if ex_changed:
            save_exchange_config(ex)
    except Exception as exc:
        print(f"[Platform] 应用默认配置失败: {exc}", flush=True)


def _write_mysql_secret_defaults(mysql_defs: Dict[str, Any]) -> None:
    """按平台写入 mysql_secret.json 的 host/user/database（保留已有密码）。"""
    import json
    import os

    try:
        from config import conf_path

        path = conf_path("mysql_secret.json")
    except Exception:
        return
    data: Dict[str, Any] = {}
    if path and os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f) or {}
        except Exception:
            data = {}
    if not isinstance(data, dict):
        data = {}
    old_pwd = data.get("password")
    for k, v in mysql_defs.items():
        data[k] = v
    data["enabled"] = True
    if old_pwd is not None and str(old_pwd).strip() != "":
        data["password"] = old_pwd
    elif "password" not in data:
        data["password"] = ""
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, path)
        print(
            f"[Platform] 已对齐 mysql_secret.json → "
            f"{data.get('database')}@{data.get('host')}",
            flush=True,
        )
    except Exception as exc:
        print(f"[Platform] 写 mysql_secret.json 失败: {exc}", flush=True)


def set_platform(platform: str, *, force: bool = False) -> Dict[str, Any]:
    """写入平台。已配置且非 force 时需调用方先检查 busy。"""
    platform = (platform or "").strip().lower()
    if platform not in _VALID:
        raise ValueError("platform 必须是 gpu 或 rk3588")
    if not force:
        ok, msg = assert_can_switch()
        if not ok:
            raise RuntimeError(msg)
    payload = {"platform": platform, "configured": True}
    save_platform_config(payload)
    apply_platform_defaults(platform)
    try:
        from config import refresh_platform_compute_attrs

        refresh_platform_compute_attrs()
    except Exception:
        pass
    # 切换平台后清空推理池，避免跨平台残留引擎
    try:
        from services.infer_pool import clear_idle_engines

        clear_idle_engines()
    except Exception:
        pass
    # 重置推理标志探测缓存
    try:
        import engines.inference_engine as ie

        ie._probed_platform = None
        ie.refresh_inference_flags()
    except Exception:
        pass
    return payload


def public_platform_status() -> Dict[str, Any]:
    cfg = load_platform_config()
    busy_reason = detection_busy_reason()
    return {
        "platform": cfg.get("platform"),
        "configured": bool(cfg.get("configured")) and cfg.get("platform") in _VALID,
        "busy": busy_reason is not None,
        "busyReason": busy_reason or "",
        "canSwitch": busy_reason is None,
        "allowed": list(_VALID),
    }
