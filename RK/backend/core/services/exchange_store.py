"""车检对接会话（本机 JSON + MySQL 双写）。

A1/A2/A3：固定 URL 前缀 /heiyan/smoke/。
业务库 heiyan_detect 只存本系统数据；推送仍走 HTTP A4/A5。
检测证据仍在 outputs/。
"""
from __future__ import annotations

import json
import os
import random
import threading
from datetime import datetime
from typing import Any, Dict, Optional, Tuple

from config import BASE_DIR, SERVER_LAN_IP, SERVER_PORT, conf_path

# 文档中的 projectName：固定值，不做配置项
PROJECT_NAME = "heiyan"
SIGNAL_SUBPATH = "smoke/signal"
HEARTBEAT_SUBPATH = "smoke/heartbeat"
STATUS_SUBPATH = "smoke/status"

_CONFIG_PATH = conf_path("exchange_config.json")
_DATA_FILE = os.path.join(BASE_DIR, "data", "exchange_sessions.json")  # 仅迁移遗留，不再写入
_PROJECT_DIR = os.path.join(BASE_DIR, PROJECT_NAME)
_lock = threading.Lock()
# 内存缓存（进程内）；持久化只走 MySQL detect_session
_sessions_mem: Dict[str, Dict[str, Any]] = {}

FX_QUEUE = "0"
FX_START = "1"
FX_RUNNING = "2"
FX_OK = "10"
FX_ERROR = "11"
FXFS_VIDEO = "0"
FXFS_CAMERA = "1"


def ensure_exchange_paths() -> None:
    """确保 projectName 目录存在（会话不再落 JSON）。"""
    os.makedirs(_PROJECT_DIR, exist_ok=True)
    os.makedirs(os.path.dirname(_DATA_FILE), exist_ok=True)


def _default_exchange_config() -> Dict[str, Any]:
    return {
        "jcztStart": "JC010",
        "jcztEnd": "JC020",
        "detectMode": "auto",
        "detectEnabled": True,
        "autoPush": True,
        # 车牌识别总开关：关则不拉车牌流、不抽帧 OCR；车牌以信号/手填为准
        "plateRecognitionEnabled": False,
        "defaultFxfs": FXFS_CAMERA,
        "defaultSampleVideo": "",
        "lineBindings": {},
        "vehicleScheme": "http",
        "vehicleHost": "192.168.40.88",
        "vehiclePort": 19003,
        "vehicleProjectName": "vehicle-smoke",
        "vehicleApiPrefix": "works/v1",
        "vehicleResultsUrl": "",
        "vehicleUploadUrl": "",
        "timeoutSec": 15,
        "mysql": {
            "enabled": True,
            "host": "127.0.0.1",
            "port": 3306,
            "user": "heiyan_app",
            "password": "",
            "database": "heiyan_detect",
            "charset": "utf8mb4",
        },
        "maxInferConcurrent": 3,
        # RK3588 NPU：single=每路绑单核（适合 2~3 路并行）；auto=三核由驱动调度
        "rknnLoadMode": "single",
        "pushMaxRetry": 3,
        "pushAutoRetry": True,
        "pushRetryIntervalsSec": [30, 120, 300],
        "pushRetryScanSec": 60,
        "outputsMaxSizeMb": 5120,
        "outputsRetentionDays": 7,
        "outputsDiskWarnPercent": 85,
        "videoJc020Async": True,
        "videoJobWaitSec": 1800,
        "videoDetectTimeoutSec": 1200,
        "nvrPlayback": {
            "vendor": "hikvision",
            "maxDurationSec": 900,
            "downloadTimeoutSec": 600,
        },
        "security": {
            "enabled": True,
            "jwtEnabled": True,
            "ipEnabled": True,
            "redisCheck": False,
            "signingKey": "",
            "token": "",
            "allowIps": ["127.0.0.1", "192.168.40.88", "192.168.40."],
            "protectPrefixes": ["/heiyan/"],
            "redis": {
                "host": "192.168.40.88",
                "port": 6379,
                "password": "",
                "db": 0,
            },
            "outbound": {
                "mode": "none",
                "bearerToken": "",
                "oauthTokenUrl": "",
                "clientId": "browser",
                "clientSecret": "",
                "username": "",
                "password": "",
            },
        },
    }


def _read_bootstrap_file() -> Dict[str, Any]:
    """仅作 MySQL 启动引导：读 conf/exchange_config.json（可很瘦）。"""
    try:
        with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
            raw = json.load(f)
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def _write_bootstrap_file(mysql_cfg: Dict[str, Any]) -> None:
    """磁盘只保留 MySQL 连接引导（无密码）；业务配置在 heiyan_setting。"""
    mysql = {k: v for k, v in dict(mysql_cfg or {}).items() if k != "password"}
    payload = {
        "mysql": mysql,
        "comment": (
            "仅保留 MySQL 启动连接；A4/A5/安全/磁盘等业务配置在库表 heiyan_setting"
            "（cfg_key=exchange）。密码见 mysql_secret.json 或环境变量。"
        ),
    }
    os.makedirs(os.path.dirname(_CONFIG_PATH) or ".", exist_ok=True)
    with open(_CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.write("\n")


def _merge_security_dict(base: Dict[str, Any], incoming: Dict[str, Any]) -> Dict[str, Any]:
    """security 深合并：库/文件旧结构缺 jwt/redis/outbound 时用默认补齐，不被整段盖掉。"""
    out = dict(base or {})
    inc = dict(incoming or {})
    for sub in ("redis", "outbound"):
        if sub in inc and isinstance(inc.get(sub), dict):
            sub_merged = dict(out.get(sub) or {})
            sub_merged.update(dict(inc.pop(sub)))
            out[sub] = sub_merged
    out.update(inc)
    return out


def load_exchange_config() -> Dict[str, Any]:
    """优先 MySQL heiyan_setting；文件仅合并 mysql 引导块。"""
    defaults = _default_exchange_config()
    file_raw = _read_bootstrap_file()
    if file_raw:
        # 兼容旧完整文件：先整包合并，再被 DB 覆盖
        for key, value in file_raw.items():
            if key in ("redis", "projectName", "signalPath", "heartbeatPath", "comment"):
                continue
            if key == "mysql" and isinstance(value, dict):
                merged = dict(defaults.get("mysql") or {})
                merged.update(value)
                defaults["mysql"] = merged
                continue
            if key == "security" and isinstance(value, dict):
                defaults["security"] = _merge_security_dict(
                    defaults.get("security") or {}, value
                )
                continue
            defaults[key] = value
    try:
        from services.heiyan_db import SETTING_EXCHANGE, get_setting, mysql_enabled
        if mysql_enabled():
            db_cfg = get_setting(SETTING_EXCHANGE)
            if isinstance(db_cfg, dict) and db_cfg:
                for key, value in db_cfg.items():
                    if key in ("redis", "projectName", "signalPath", "heartbeatPath", "comment"):
                        continue
                    if key == "mysql" and isinstance(value, dict):
                        merged = dict(defaults.get("mysql") or {})
                        # DB 里的空密码不覆盖引导文件/密钥
                        incoming = dict(value)
                        if not str(incoming.get("password") or "").strip():
                            incoming.pop("password", None)
                        merged.update(incoming)
                        defaults["mysql"] = merged
                        continue
                    if key == "security" and isinstance(value, dict):
                        defaults["security"] = _merge_security_dict(
                            defaults.get("security") or {}, value
                        )
                        continue
                    defaults[key] = value
    except Exception:
        pass
    return defaults


def get_jczt_codes() -> Tuple[str, str]:
    cfg = load_exchange_config()
    start = str(cfg.get("jcztStart") or "JC010").strip().upper()
    end = str(cfg.get("jcztEnd") or "JC020").strip().upper()
    return start, end


def get_configured_detect_mode() -> str:
    """配置档：auto | video | camera。"""
    cfg = load_exchange_config()
    mode = str(cfg.get("detectMode") or "auto").strip().lower()
    if mode in ("auto", "video", "camera"):
        return mode
    return "auto"


def get_default_fxfs() -> str:
    """信号未带 fxfs 时的回落：优先 defaultFxfs；否则按强制 detectMode。"""
    cfg = load_exchange_config()
    if cfg.get("defaultFxfs") is not None and str(cfg.get("defaultFxfs")).strip() != "":
        raw = str(cfg.get("defaultFxfs")).strip()
        return FXFS_VIDEO if raw == FXFS_VIDEO else FXFS_CAMERA
    forced = get_configured_detect_mode()
    if forced == "camera":
        return FXFS_CAMERA
    if forced == "video":
        return FXFS_VIDEO
    return FXFS_CAMERA


def is_plate_recognition_enabled() -> bool:
    """系统配置「车牌识别」开关；默认关。"""
    try:
        cfg = load_exchange_config()
        return bool(cfg.get("plateRecognitionEnabled"))
    except Exception:
        return False


def get_detect_mode() -> str:
    """兼容旧调用：返回 video|camera（auto 时按 defaultFxfs 折算）。分支请优先用会话 detect_mode。"""
    forced = get_configured_detect_mode()
    if forced == "camera":
        return "camera"
    if forced == "video":
        return "video"
    return "camera" if get_default_fxfs() == FXFS_CAMERA else "video"


def mode_from_fxfs(fxfs: Any) -> str:
    return "camera" if str(fxfs or "").strip() == FXFS_CAMERA else "video"


def resolve_fxfs_from_payload(payload: Optional[Dict[str, Any]]) -> Optional[str]:
    """信号里的 fxfs/FXFS：0=视频，1=摄像头；无则 None。"""
    raw = normalize_signal_payload(payload)
    val = raw.get("FXFS")
    if val in (None, ""):
        return None
    text = str(val).strip()
    if text in (FXFS_VIDEO, FXFS_CAMERA):
        return text
    if text in ("video", "VIDEO"):
        return FXFS_VIDEO
    if text in ("camera", "CAMERA"):
        return FXFS_CAMERA
    return None


def resolve_session_fxfs(payload: Optional[Dict[str, Any]] = None) -> str:
    """按配置 + 本条信号决定分析方式。

    - detectMode=camera/video：整站强制
    - detectMode=auto：优先信号 fxfs，否则 defaultFxfs
    """
    forced = get_configured_detect_mode()
    if forced == "camera":
        return FXFS_CAMERA
    if forced == "video":
        return FXFS_VIDEO
    from_signal = resolve_fxfs_from_payload(payload)
    if from_signal is not None:
        return from_signal
    return get_default_fxfs()


def resolve_session_mode(payload: Optional[Dict[str, Any]] = None, fxfs: Any = None) -> str:
    if fxfs is None:
        fxfs = resolve_session_fxfs(payload)
    return mode_from_fxfs(fxfs)


def get_line_binding(jcxbh: str) -> Dict[str, Any]:
    cfg = load_exchange_config()
    bindings = cfg.get("lineBindings") or {}
    if not isinstance(bindings, dict):
        return {}
    key = str(jcxbh or "").strip()
    if key in bindings and isinstance(bindings[key], dict):
        return dict(bindings[key])
    # 兼容 "01" / "1"
    alt = key.lstrip("0") or "0"
    if alt in bindings and isinstance(bindings[alt], dict):
        return dict(bindings[alt])
    padded = key.zfill(2)
    if padded in bindings and isinstance(bindings[padded], dict):
        return dict(bindings[padded])
    return {}


def find_session_by_task(task_id: str) -> Optional[Dict[str, Any]]:
    tid = str(task_id or "").strip()
    if not tid:
        return None
    with _lock:
        rows = list(_sessions_mem.values())
    for item in rows:
        if str(item.get("task_id") or "") == tid:
            return dict(item)
        tids = item.get("task_ids") or []
        if tid in [str(t) for t in tids]:
            return dict(item)
    # 内存未命中：扫最近会话
    for item in list_sessions(limit=200):
        if str(item.get("task_id") or "") == tid:
            return dict(item)
        tids = item.get("task_ids") or []
        if tid in [str(t) for t in tids]:
            return dict(item)
    return None


def signal_url_path() -> str:
    return f"/{PROJECT_NAME}/{SIGNAL_SUBPATH}"


def status_url_path() -> str:
    return f"/{PROJECT_NAME}/{STATUS_SUBPATH}"


def public_status_url(port: Optional[int] = None) -> str:
    p = int(port or SERVER_PORT)
    return f"http://{SERVER_LAN_IP}:{p}{status_url_path()}"


def heartbeat_url_path() -> str:
    return f"/{PROJECT_NAME}/{HEARTBEAT_SUBPATH}"


def public_signal_url(port: Optional[int] = None) -> str:
    p = int(port or SERVER_PORT)
    return f"http://127.0.0.1:{p}{signal_url_path()}"


def public_heartbeat_url(port: Optional[int] = None) -> str:
    p = int(port or SERVER_PORT)
    return f"http://127.0.0.1:{p}{heartbeat_url_path()}"


def vehicle_base_url() -> str:
    """车检根地址。可用 vehicleBaseUrl 整段覆盖，或 host/port。"""
    cfg = load_exchange_config()
    scheme = str(cfg.get("vehicleScheme") or "http").strip().rstrip(":/")
    host = str(cfg.get("vehicleHost") or "192.168.40.88").strip()
    port = int(cfg.get("vehiclePort") or 19003)
    explicit = str(cfg.get("vehicleBaseUrl") or "").strip().rstrip("/")
    if explicit:
        return explicit
    return f"{scheme}://{host}:{port}"


def vehicle_project_name() -> str:
    """车检侧路径前缀（A4/A5），与本机 /heiyan 收信号前缀独立。"""
    cfg = load_exchange_config()
    name = str(cfg.get("vehicleProjectName") or "vehicle-smoke").strip().strip("/")
    return name or "vehicle-smoke"


def vehicle_api_prefix() -> str:
    """车检 API 中间段，默认 works/v1（可由 vehicleApiPrefix 覆盖）。"""
    cfg = load_exchange_config()
    raw = str(cfg.get("vehicleApiPrefix") or "works/v1").strip().strip("/")
    return raw or "works/v1"


def vehicle_results_url() -> str:
    """A4 结果推送地址。优先完整 URL（vehicleResultsUrl），否则按主机+前缀拼接。"""
    cfg = load_exchange_config()
    explicit = str(cfg.get("vehicleResultsUrl") or "").strip()
    if explicit:
        return explicit.rstrip("/")
    return f"{vehicle_base_url()}/{vehicle_project_name()}/{vehicle_api_prefix()}/smoke/results"


def vehicle_upload_url() -> str:
    """A5 影像上传地址。优先完整 URL（vehicleUploadUrl），否则按主机+前缀拼接。"""
    cfg = load_exchange_config()
    explicit = str(cfg.get("vehicleUploadUrl") or "").strip()
    if explicit:
        return explicit.rstrip("/")
    return f"{vehicle_base_url()}/{vehicle_project_name()}/{vehicle_api_prefix()}/file/upload"


def save_exchange_config(patch: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """合并后写入 MySQL heiyan_setting；磁盘仅保留 MySQL 引导（无密码）。

    mysql.password 非空时写入 conf/mysql_secret.json。
    """
    ensure_exchange_paths()
    current = load_exchange_config()
    patch = dict(patch or {})
    mysql_pwd = ""
    for nest in ("mysql", "security", "nvrPlayback"):
        if nest not in patch or not isinstance(patch.get(nest), dict):
            continue
        base = dict(current.get(nest) or {})
        incoming = dict(patch.pop(nest))
        if nest == "mysql":
            mysql_pwd = str(incoming.pop("password", "") or "").strip()
            incoming.pop("passwordSet", None)
        if nest == "security":
            incoming.pop("tokenSet", None)
            incoming.pop("signingKeySet", None)
            if "token" in incoming and str(incoming.get("token") or "").strip() == "":
                incoming.pop("token", None)
            if "signingKey" in incoming and str(incoming.get("signingKey") or "").strip() == "":
                incoming.pop("signingKey", None)
            for sub in ("redis", "outbound"):
                if sub in incoming and isinstance(incoming.get(sub), dict):
                    sub_base = dict(base.get(sub) or {})
                    sub_in = dict(incoming.pop(sub))
                    if sub == "redis":
                        sub_in.pop("passwordSet", None)
                        if "password" in sub_in and str(sub_in.get("password") or "").strip() == "":
                            sub_in.pop("password", None)
                    if sub == "outbound":
                        for k in ("bearerTokenSet", "passwordSet", "clientSecretSet"):
                            sub_in.pop(k, None)
                        for k in ("bearerToken", "password", "clientSecret"):
                            if k in sub_in and str(sub_in.get(k) or "").strip() == "":
                                sub_in.pop(k, None)
                    sub_base.update(sub_in)
                    incoming[sub] = sub_base
        base.update(incoming)
        current[nest] = base

    skip_keys = {
        "redis", "projectName", "signalPath", "heartbeatPath", "comment",
        "effectiveResultsUrl", "effectiveUploadUrl", "passwordSet", "tokenSet",
        "localSignalUrl", "localHeartbeatUrl", "localStatusUrl",
    }
    for key, value in patch.items():
        if key in skip_keys:
            continue
        current[key] = value

    # RK3588：推理并发与 NPU 加载模式归一化
    try:
        n = int(current.get("maxInferConcurrent") or 3)
    except (TypeError, ValueError):
        n = 3
    current["maxInferConcurrent"] = max(1, min(3, n))
    mode = str(current.get("rknnLoadMode") or "single").strip().lower()
    if mode not in ("auto", "single", "multi"):
        mode = "single"
    current["rknnLoadMode"] = mode
    for tkey, default, lo, hi in (
        ("videoDetectTimeoutSec", 1200, 60, 7200),
        ("videoJobWaitSec", 1800, 60, 10800),
    ):
        try:
            tv = int(current.get(tkey) or default)
        except (TypeError, ValueError):
            tv = default
        current[tkey] = max(lo, min(hi, tv))
    if "detectEnabled" in current:
        current["detectEnabled"] = bool(current.get("detectEnabled"))

    # 入库：去掉密码
    to_db = dict(current)
    mysql_db = dict(to_db.get("mysql") or {})
    mysql_db.pop("password", None)
    to_db["mysql"] = mysql_db
    try:
        from services.heiyan_db import SETTING_EXCHANGE, set_setting
        if not set_setting(SETTING_EXCHANGE, to_db):
            print("[Exchange] 写入 heiyan_setting 失败，仍更新引导文件", flush=True)
    except Exception as exc:
        print(f"[Exchange] 写入 heiyan_setting 异常: {exc}", flush=True)

    _write_bootstrap_file(mysql_db)

    if mysql_pwd:
        secret_path = conf_path("mysql_secret.json")
        secret: Dict[str, Any] = {}
        try:
            if os.path.isfile(secret_path):
                with open(secret_path, "r", encoding="utf-8") as f:
                    raw_secret = json.load(f)
                if isinstance(raw_secret, dict):
                    secret = raw_secret
        except Exception:
            secret = {}
        secret["password"] = mysql_pwd
        with open(secret_path, "w", encoding="utf-8") as f:
            json.dump(secret, f, ensure_ascii=False, indent=2)
            f.write("\n")

    return public_exchange_config()


def public_exchange_config() -> Dict[str, Any]:
    """供系统配置页展示（密码脱敏；附带当前生效的 A4/A5 URL）。"""
    cfg = load_exchange_config()
    out: Dict[str, Any] = {
        k: (dict(v) if isinstance(v, dict) else v) for k, v in cfg.items()
    }
    mysql = dict(out.get("mysql") or {})
    has_pwd = bool(str(mysql.get("password") or "").strip())
    try:
        secret_path = conf_path("mysql_secret.json")
        if os.path.isfile(secret_path):
            with open(secret_path, "r", encoding="utf-8") as f:
                secret = json.load(f) or {}
            if str(secret.get("password") or "").strip():
                has_pwd = True
    except Exception:
        pass
    mysql["password"] = ""
    mysql["passwordSet"] = has_pwd
    out["mysql"] = mysql

    sec = dict(out.get("security") or {})
    token_set = bool(str(sec.get("token") or "").strip())
    sec["tokenSet"] = token_set
    # 密钥不回传前端明文
    if sec.get("signingKey"):
        sec["signingKeySet"] = True
        sec["signingKey"] = ""
    rcfg = dict(sec.get("redis") or {}) if isinstance(sec.get("redis"), dict) else {}
    if rcfg.get("password"):
        rcfg["passwordSet"] = True
        rcfg["password"] = ""
    sec["redis"] = rcfg
    ob = dict(sec.get("outbound") or {}) if isinstance(sec.get("outbound"), dict) else {}
    if ob.get("bearerToken"):
        ob["bearerTokenSet"] = True
        ob["bearerToken"] = ""
    if ob.get("password"):
        ob["passwordSet"] = True
        ob["password"] = ""
    if ob.get("clientSecret"):
        ob["clientSecretSet"] = True
        ob["clientSecret"] = ""
    sec["outbound"] = ob
    out["security"] = sec

    out["effectiveResultsUrl"] = vehicle_results_url()
    out["effectiveUploadUrl"] = vehicle_upload_url()
    out["localSignalUrl"] = public_signal_url()
    out["localHeartbeatUrl"] = public_heartbeat_url()
    out["localStatusUrl"] = public_status_url()
    return out


def new_slbh() -> str:
    now = datetime.now()
    return f"INS_{now.strftime('%Y%m%d%H%M%S')}_{random.randint(1000, 9999)}"


def _now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def save_session(session: Dict[str, Any]) -> None:
    """持久化到 MySQL；进程内缓存便于同请求读写。"""
    session["updated_at"] = _now_text()
    slbh = str(session.get("slbh") or "").strip()
    if not slbh:
        return
    with _lock:
        _sessions_mem[slbh] = dict(session)
    try:
        from services.heiyan_db import upsert_session
        upsert_session(session)
    except Exception as exc:
        print(f"[Exchange] MySQL 写会话失败: {exc}", flush=True)


def get_session(slbh: str) -> Optional[Dict[str, Any]]:
    slbh = str(slbh or "").strip()
    if not slbh:
        return None
    with _lock:
        cached = _sessions_mem.get(slbh)
        if cached:
            return dict(cached)
    try:
        from services.heiyan_db import fetch_session_by_slbh
        row = fetch_session_by_slbh(slbh)
        if row:
            with _lock:
                _sessions_mem[slbh] = dict(row)
            return dict(row)
    except Exception as exc:
        print(f"[Exchange] MySQL 读会话失败: {exc}", flush=True)
    return None


def find_open_session(jcxbh: str, hphm: str) -> Optional[Dict[str, Any]]:
    jcxbh = str(jcxbh or "").strip()
    hphm = str(hphm or "").strip()
    with _lock:
        rows = list(_sessions_mem.values())
    rows.sort(key=lambda item: item.get("start_time") or "", reverse=True)
    for item in rows:
        if item.get("jcxbh") == jcxbh and item.get("hphm") == hphm and not item.get("end_time"):
            if item.get("fxzt") in (FX_QUEUE, FX_START, FX_RUNNING):
                return dict(item)
    try:
        from services.heiyan_db import find_open_session_db
        row = find_open_session_db(jcxbh, hphm)
        if row:
            with _lock:
                _sessions_mem[str(row.get("slbh") or "")] = dict(row)
            return dict(row)
    except Exception as exc:
        print(f"[Exchange] MySQL 查进行中会话失败: {exc}", flush=True)
    return None


def list_sessions(limit: int = 50) -> list:
    try:
        from services.heiyan_db import list_sessions_db
        rows = list_sessions_db(limit=limit)
        with _lock:
            for r in rows:
                sid = str(r.get("slbh") or "")
                if sid:
                    _sessions_mem[sid] = dict(r)
        return rows
    except Exception as exc:
        print(f"[Exchange] MySQL 列会话失败，回落内存: {exc}", flush=True)
    with _lock:
        rows = list(_sessions_mem.values())
    rows.sort(key=lambda item: item.get("updated_at") or "", reverse=True)
    return rows[: max(1, min(int(limit or 50), 200))]


def normalize_signal_payload(payload: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """车检字段名统一为大写；兼容小写及 JCXBM→JCXBH 别名。"""
    raw = payload if isinstance(payload, dict) else {}
    out: Dict[str, Any] = {}
    for key, value in raw.items():
        if key is None:
            continue
        out[str(key).strip().upper()] = value
    # 检测线：部分车检发 jcxbm，本系统统一 JCXBH
    if not str(out.get("JCXBH") or "").strip() and out.get("JCXBM") not in (None, ""):
        out["JCXBH"] = out.get("JCXBM")
    return out


def _apply_signal_fields(session: Dict[str, Any], payload: Dict[str, Any], which: str) -> None:
    """把车检信号全量字段写入会话（已知列 + signal_* 原文）。"""
    payload = normalize_signal_payload(payload)
    if payload.get("HPHM") not in (None, ""):
        session["hphm"] = str(payload.get("HPHM")).strip()
    if payload.get("HPZL") not in (None, ""):
        session["hpzl"] = str(payload.get("HPZL")).strip()
    if payload.get("CLSBDH") not in (None, ""):
        session["clsbdh"] = str(payload.get("CLSBDH")).strip()
    if payload.get("JCXBH") not in (None, ""):
        session["jcxbh"] = str(payload.get("JCXBH")).strip()
    if payload.get("JCZT") not in (None, ""):
        session["jczt"] = str(payload.get("JCZT")).strip().upper()
    # 保留原始报文，便于排查与全量入库（MySQL payload_json 会整包会话）
    key = "signal_start" if which == "start" else "signal_end"
    session[key] = dict(payload)
    # 其它未映射字段一并挂到 extras，避免丢失
    known = {"HPHM", "HPZL", "CLSBDH", "JCXBH", "TIME", "JCZT", "JCXBM", "FXFS"}
    extras = {k: v for k, v in payload.items() if k not in known}
    if extras:
        bucket = session.get("signal_extras") if isinstance(session.get("signal_extras"), dict) else {}
        bucket[which] = extras
        session["signal_extras"] = bucket


def parse_exchange_time(raw: Any) -> Optional[datetime]:
    """解析车检 TIME / 会话时间字符串；失败返回 None。"""
    s = str(raw or "").strip()
    if not s:
        return None
    s = s.replace("T", " ")
    candidates = [s, s[:19], s[:16]]
    fmts = (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y/%m/%d %H:%M:%S",
        "%Y/%m/%d %H:%M",
        "%Y%m%d%H%M%S",
        "%Y%m%d%H%M",
    )
    for text in candidates:
        text = text.strip()
        if not text:
            continue
        for fmt in fmts:
            try:
                return datetime.strptime(text, fmt)
            except ValueError:
                continue
    return None


def mark_detect_started(slbh: str, when: Optional[str] = None) -> None:
    """记录「真正开始检测」时刻（排队结束后）；已有则不覆盖。"""
    session = get_session(str(slbh or "").strip())
    if not session:
        return
    if str(session.get("detect_start_time") or "").strip():
        return
    session["detect_start_time"] = str(when or _now_text()).strip()
    save_session(session)


def start_session(payload: Dict[str, Any]) -> Dict[str, Any]:
    """JC010：全量登记，FXZT=0（等待结束时间 / 入队）。

    同线同牌未结束时再次 JC010：只覆盖开始时间/字段，不新建受理、不重开已在跑的摄像头检测。
    """
    payload = normalize_signal_payload(payload)
    hphm = str(payload.get("HPHM") or "").strip()
    jcxbh = str(payload.get("JCXBH") or "").strip()
    existing = find_open_session(jcxbh, hphm)
    now = _now_text()
    fxfs = resolve_session_fxfs(payload)
    mode = mode_from_fxfs(fxfs)
    if existing:
        # 已在检测中（有 task）时保持 fxzt，避免被打回排队态
        if not existing.get("task_id") and existing.get("fxzt") not in (FX_RUNNING, FX_START):
            existing["fxzt"] = FX_QUEUE
        existing["fxfs"] = fxfs or existing.get("fxfs")
        existing["start_time"] = str(payload.get("TIME") or existing.get("start_time") or now)
        existing["detect_mode"] = mode or existing.get("detect_mode")
        existing["video_source"] = existing.get("detect_mode") or mode
        _apply_signal_fields(existing, payload, "start")
        save_session(existing)
        return existing

    session = {
        "slbh": new_slbh(),
        "hphm": hphm,
        "hpzl": str(payload.get("HPZL") or "").strip(),
        "clsbdh": str(payload.get("CLSBDH") or "").strip(),
        "jcxbh": jcxbh,
        "fxzt": FX_QUEUE,
        "fxfs": fxfs,
        "start_time": str(payload.get("TIME") or now),
        "end_time": "",
        "detect_start_time": "",
        "fxsj": now,
        "detect_mode": mode,
        "video_source": mode,
    }
    _apply_signal_fields(session, payload, "start")
    save_session(session)
    return session


def finish_session(payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """JC020：写结束时间，FXZT=1（已入队 / 开始分析）。

    结束时间必须严格晚于开始时间（相等也不行），否则抛 ValueError。
    """
    payload = normalize_signal_payload(payload)
    hphm = str(payload.get("HPHM") or "").strip()
    jcxbh = str(payload.get("JCXBH") or "").strip()
    session = find_open_session(jcxbh, hphm)
    if not session:
        return None
    now = _now_text()
    end_raw = str(payload.get("TIME") or now).strip() or now
    start_raw = str(session.get("start_time") or "").strip()
    start_dt = parse_exchange_time(start_raw)
    end_dt = parse_exchange_time(end_raw)
    if start_dt and end_dt and end_dt <= start_dt:
        raise ValueError(
            f"结束时间不合理：结束({end_raw})不能早于或等于开始({start_raw})"
        )
    session["end_time"] = end_raw
    session["fxzt"] = FX_START
    session["fxsj"] = now
    # 结束信号一般沿用 JC010 已定模式；若当时未定且配置为 auto，允许用本包 fxfs 补齐
    if not session.get("fxfs"):
        session["fxfs"] = resolve_session_fxfs(payload)
    if not session.get("detect_mode"):
        session["detect_mode"] = mode_from_fxfs(session.get("fxfs"))
    session["video_source"] = session.get("detect_mode") or mode_from_fxfs(session.get("fxfs"))
    _apply_signal_fields(session, payload, "end")
    save_session(session)
    return session


def to_signal_data(session: Dict[str, Any]) -> Dict[str, Any]:
    """A1/A2 返回 data：业务字段一律小写（与车检入参风格一致）。"""
    return {
        "slbh": session.get("slbh") or "",
        "hphm": session.get("hphm") or "",
        "clsbdh": session.get("clsbdh") or "",
        "fxzt": session.get("fxzt") or FX_QUEUE,
        "fxfs": session.get("fxfs") or get_default_fxfs(),
        "fxsj": session.get("fxsj") or session.get("start_time") or "",
    }


def to_heartbeat_session(session: Dict[str, Any]) -> Dict[str, Any]:
    """A3 心跳会话项：业务字段一律小写。"""
    return {
        "slbh": session.get("slbh") or "",
        "hphm": session.get("hphm") or "",
        "clsbdh": session.get("clsbdh") or "",
        "jcxbh": session.get("jcxbh") or "",
        "fxzt": session.get("fxzt") or FX_QUEUE,
        "fxfs": session.get("fxfs") or get_default_fxfs(),
        "fxsj": session.get("fxsj") or session.get("start_time") or "",
        "start_time": session.get("start_time") or "",
        "end_time": session.get("end_time") or "",
    }


def list_active_sessions_for_heartbeat(limit: int = 50) -> list:
    """兼容旧调用：进行中优先。心跳接口本身已不再返回 sessions。"""
    rows = list_sessions(limit=max(1, min(int(limit or 50), 200)))
    active = [r for r in rows if r.get("fxzt") in (FX_QUEUE, FX_START, FX_RUNNING)]
    active.sort(key=lambda item: item.get("updated_at") or "", reverse=True)
    if len(active) >= limit:
        return [to_heartbeat_session(r) for r in active[:limit]]
    rest = [r for r in rows if r.get("fxzt") not in (FX_QUEUE, FX_START, FX_RUNNING)]
    rest.sort(key=lambda item: item.get("updated_at") or "", reverse=True)
    return [to_heartbeat_session(r) for r in (active + rest)[:limit]]


def resolve_session(slbh: str) -> Optional[Dict[str, Any]]:
    """按受理号取会话（内存缓存 → MySQL）。"""
    return get_session(slbh)


def build_status_payload(slbh: str) -> Optional[Dict[str, Any]]:
    """车检按受理号查询：分析状态 + 推送状态 + 本机媒体 URL。"""
    session = resolve_session(slbh)
    if not session:
        return None

    push_status = str(session.get("push_status") or "")
    push_message = str(session.get("push_message") or "")
    result_status = str(session.get("result_status") or "")
    result_message = str(session.get("result_message") or "")
    media_status = str(session.get("media_status") or "")
    media_message = str(session.get("media_message") or "")
    retry_count = 0
    fxzt = str(session.get("fxzt") or FX_QUEUE)
    try:
        from services.heiyan_db import get_session_push_meta
        meta = get_session_push_meta(slbh) or {}
        if meta.get("push_status"):
            push_status = str(meta.get("push_status") or push_status)
        if meta.get("push_message") not in (None, ""):
            push_message = str(meta.get("push_message") or push_message)
        if meta.get("result_status") not in (None, ""):
            result_status = str(meta.get("result_status") or result_status)
        if meta.get("result_message") not in (None, ""):
            result_message = str(meta.get("result_message") or result_message)
        if meta.get("media_status") not in (None, ""):
            media_status = str(meta.get("media_status") or media_status)
        if meta.get("media_message") not in (None, ""):
            media_message = str(meta.get("media_message") or media_message)
        if meta.get("fxzt"):
            fxzt = str(meta.get("fxzt") or fxzt)
        try:
            retry_count = int(meta.get("push_retry") or 0)
        except (TypeError, ValueError):
            retry_count = 0
    except Exception:
        pass

    media: list = []
    try:
        from services.heiyan_db import list_media_items
        media = list_media_items(slbh=slbh)
    except Exception as exc:
        print(f"[Exchange] 读取媒体失败 SLBH={slbh}: {exc}", flush=True)

    delivery = {
        "status": push_status,
        "message": push_message,
        "result": {"status": result_status, "message": result_message},
        "media": {"status": media_status, "message": media_message},
        "retry_count": retry_count,
    }

    return {
        "slbh": str(session.get("slbh") or slbh),
        "hphm": str(session.get("hphm") or ""),
        "fxzt": fxzt,
        "start_time": str(session.get("start_time") or ""),
        "end_time": str(session.get("end_time") or ""),
        # 总览（兼容旧字段）
        "push_status": push_status,
        "push_message": push_message,
        # 分项：结果回传 / 影像回传（语义名，不用 a4/a5）
        "result_status": result_status,
        "result_message": result_message,
        "media_status": media_status,
        "media_message": media_message,
        "delivery": delivery,
        "media": media,
    }
