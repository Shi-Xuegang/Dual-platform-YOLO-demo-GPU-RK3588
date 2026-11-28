"""对接访问控制：对齐 common-function-security 资源侧（JWT + 可选 Redis）+ IP 白名单。

默认只保护 /heiyan/*。黑烟不实现 /oauth/token（不发票）。
失败时返回业务可读 msg；HTTP 401（票）/ 403（IP）。
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Tuple

from flask import Request

from services.jwt_oauth import (
    DEFAULT_SIGNING_KEY,
    check_token_in_redis,
    extract_bearer_token,
    verify_hs256_jwt,
)


def _security_cfg() -> Dict[str, Any]:
    try:
        from services.exchange_store import load_exchange_config

        cfg = load_exchange_config().get("security") or {}
        return cfg if isinstance(cfg, dict) else {}
    except Exception:
        return {}


def _redis_password(sec: Dict[str, Any]) -> str:
    rcfg = sec.get("redis") if isinstance(sec.get("redis"), dict) else {}
    pwd = str(rcfg.get("password") or "").strip()
    if pwd:
        return pwd
    env = str(os.environ.get("HEIYAN_AUTH_REDIS_PASSWORD") or "").strip()
    if env:
        return env
    try:
        from config import conf_path

        path = conf_path("redis_secret.json")
        if path and os.path.isfile(path):
            import json

            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f) or {}
            pwd = str(data.get("password") or data.get("authPassword") or "").strip()
            if pwd:
                return pwd
    except Exception:
        pass
    # 现场中间件默认（与车检 SIGNING_KEY / Redis 口令一致）
    return ""


def _check_ip(req: Request, allow_ips: List[str]) -> Tuple[bool, str]:
    if not allow_ips:
        return True, ""
    remote = (req.headers.get("X-Forwarded-For") or req.remote_addr or "").split(",")[0].strip()
    if remote in ("127.0.0.1", "::1", "localhost"):
        return True, ""
    if remote in allow_ips:
        return True, ""
    matched = any(
        (str(ip).endswith(".") and remote.startswith(str(ip))) or remote == str(ip)
        for ip in allow_ips
    )
    if matched:
        return True, ""
    return False, f"IP 未授权: {remote}"


def _check_jwt_l2(req: Request, sec: Dict[str, Any]) -> Tuple[bool, str]:
    auth_header = (
        req.headers.get("Authorization")
        or req.headers.get("authorization")
        or ""
    )
    token = extract_bearer_token(auth_header)
    if not token:
        return False, "缺少 Authorization: Bearer Token"

    signing_key = str(sec.get("signingKey") or DEFAULT_SIGNING_KEY).strip() or DEFAULT_SIGNING_KEY
    ok, msg, _payload = verify_hs256_jwt(token, signing_key)
    if not ok:
        return False, msg or "Token 无效"

    # L2：Redis 存在性（可关；关则仅 L1）
    if str(sec.get("redisCheck", True)).lower() in ("0", "false", "no", "off"):
        return True, ""

    rcfg = sec.get("redis") if isinstance(sec.get("redis"), dict) else {}
    host = str(rcfg.get("host") or "192.168.40.88").strip()
    try:
        port = int(rcfg.get("port") or 6379)
    except (TypeError, ValueError):
        port = 6379
    try:
        db = int(rcfg.get("db") or 0)
    except (TypeError, ValueError):
        db = 0
    ok, msg = check_token_in_redis(
        token,
        host=host,
        port=port,
        password=_redis_password(sec),
        db=db,
    )
    if not ok:
        return False, msg or "Token Redis 校验失败"
    return True, ""


def check_request_access(req: Request) -> Tuple[bool, str]:
    """返回 (ok, message)。未启用防护时始终 ok。"""
    sec = _security_cfg()
    if not sec.get("enabled"):
        return True, ""

    path = req.path or ""
    protect_prefixes = sec.get("protectPrefixes") or ["/heiyan/"]
    if not isinstance(protect_prefixes, list):
        protect_prefixes = ["/heiyan/"]
    need = any(path.startswith(str(p)) for p in protect_prefixes)
    if not need:
        return True, ""

    # OPTIONS 预检放行（对齐资源服务器 permit OPTIONS）
    if (req.method or "").upper() == "OPTIONS":
        return True, ""

    # IP 白名单
    ip_on = str(sec.get("ipEnabled", True)).lower() not in ("0", "false", "no", "off")
    if ip_on:
        allow_ips: List[str] = list(sec.get("allowIps") or [])
        ok, msg = _check_ip(req, allow_ips)
        if not ok:
            return False, msg

    # JWT（对齐车检 Authorization: Bearer）
    jwt_on = str(sec.get("jwtEnabled", True)).lower() not in ("0", "false", "no", "off")
    if jwt_on:
        ok, msg = _check_jwt_l2(req, sec)
        if not ok:
            return False, msg
        return True, ""

    # 兼容旧共享 Token（仅当显式关闭 JWT 且配置了 token 时）
    legacy = str(sec.get("token") or "").strip()
    if legacy:
        got = (
            req.headers.get("X-Heiyan-Token")
            or req.headers.get("X-Api-Token")
            or req.args.get("token")
            or ""
        )
        if str(got).strip() != legacy:
            return False, "Token 无效或缺失"
    return True, ""


def access_deny_http_status(message: str) -> int:
    """IP 问题 403；票问题 401。"""
    msg = str(message or "")
    if msg.startswith("IP "):
        return 403
    return 401
