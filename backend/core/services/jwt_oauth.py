"""对齐 common-function-security：JWT 资源校验（不发票）。

- 签名：HS256，密钥 Constant.SIGNING_KEY（默认 ）
- 头：Authorization: Bearer <jwt>
- L2：Redis 键 auth:Bearer <jwt> 必须存在（PowerAccessDecisionManager.checkTokenValid）
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any, Dict, Optional, Tuple


DEFAULT_SIGNING_KEY = ""
REDIS_AUTH_PREFIX = "auth:Bearer "


def _b64url_decode(segment: str) -> bytes:
    pad = "=" * ((4 - len(segment) % 4) % 4)
    return base64.urlsafe_b64decode((segment + pad).encode("ascii"))


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def extract_bearer_token(authorization: str) -> str:
    """从 Authorization 头取出 JWT（去掉 Bearer 前缀）。"""
    raw = str(authorization or "").strip()
    if not raw:
        return ""
    if raw.lower().startswith("bearer "):
        return raw[7:].strip()
    return raw


def verify_hs256_jwt(
    token: str,
    signing_key: str = DEFAULT_SIGNING_KEY,
    *,
    leeway_sec: int = 30,
) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    """验签 + 过期。返回 (ok, message, payload)。"""
    token = str(token or "").strip()
    if not token or token.count(".") != 2:
        return False, "Token 格式无效", None
    header_b64, payload_b64, sig_b64 = token.split(".")
    try:
        header = json.loads(_b64url_decode(header_b64))
    except Exception:
        return False, "Token 头无法解析", None
    alg = str(header.get("alg") or "").upper()
    if alg != "HS256":
        return False, f"不支持的算法: {alg or '?'}", None
    key = str(signing_key or DEFAULT_SIGNING_KEY).encode("utf-8")
    msg = f"{header_b64}.{payload_b64}".encode("ascii")
    expect = _b64url_encode(hmac.new(key, msg, hashlib.sha256).digest())
    if not hmac.compare_digest(expect, sig_b64):
        return False, "Token 验签失败", None
    try:
        payload = json.loads(_b64url_decode(payload_b64))
    except Exception:
        return False, "Token 载荷无法解析", None
    if not isinstance(payload, dict):
        return False, "Token 载荷无效", None
    exp = payload.get("exp")
    if exp is not None:
        try:
            exp_i = int(exp)
        except (TypeError, ValueError):
            return False, "Token 过期字段无效", None
        # 车检 JWT 的 exp 有时是秒，有时像毫秒（> 1e12）
        now = int(time.time())
        if exp_i > 10_000_000_000:
            exp_i = exp_i // 1000
        if now > exp_i + int(leeway_sec or 0):
            return False, "Token 已过期", None
    return True, "", payload


def redis_auth_key(token: str) -> str:
    return f"{REDIS_AUTH_PREFIX}{str(token or '').strip()}"


def check_token_in_redis(
    token: str,
    *,
    host: str,
    port: int = 6379,
    password: str = "",
    db: int = 0,
    socket_timeout: float = 2.0,
) -> Tuple[bool, str]:
    """L2：键 auth:Bearer <token> 存在则通过（对齐 Java）。"""
    token = str(token or "").strip()
    if not token:
        return False, "Token 为空"
    key = redis_auth_key(token)
    try:
        import redis
    except ImportError:
        return False, "未安装 redis 库"
    try:
        client = redis.Redis(
            host=str(host or "").strip() or "127.0.0.1",
            port=int(port or 6379),
            password=str(password or "") or None,
            db=int(db or 0),
            socket_timeout=float(socket_timeout or 2.0),
            socket_connect_timeout=float(socket_timeout or 2.0),
            decode_responses=True,
        )
        val = client.get(key)
        client.close()
    except Exception as exc:
        return False, f"Redis 校验失败: {exc}"
    if val is None or val == "":
        return False, "Token 在 Redis 中不存在或已失效"
    return True, ""
