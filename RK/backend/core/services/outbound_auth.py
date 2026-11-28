"""黑烟 → 车检：出站 Authorization（黑烟不发票，票来自配置或车检 oauth）。

outbound.mode:
  none   — 不带票（车检白名单/内网）
  static — 使用 outbound.bearerToken（运维粘贴有效 JWT）
  oauth  — POST outbound.oauthTokenUrl 换票（password 模式，对齐 browser 客户端）
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional, Tuple

_cache: Dict[str, Any] = {"token": "", "expires_at": 0.0}


def _sec() -> Dict[str, Any]:
    try:
        from services.exchange_store import load_exchange_config

        cfg = load_exchange_config().get("security") or {}
        return cfg if isinstance(cfg, dict) else {}
    except Exception:
        return {}


def _outbound() -> Dict[str, Any]:
    sec = _sec()
    ob = sec.get("outbound")
    return ob if isinstance(ob, dict) else {}


def _fetch_oauth_token(ob: Dict[str, Any]) -> Tuple[str, str]:
    url = str(ob.get("oauthTokenUrl") or "").strip()
    if not url:
        return "", "未配置 outbound.oauthTokenUrl"
    client_id = str(ob.get("clientId") or "browser").strip() or "browser"
    client_secret = str(ob.get("clientSecret") or client_id).strip()
    username = str(ob.get("username") or "").strip()
    password = str(ob.get("password") or "").strip()
    if not username or not password:
        return "", "oauth 模式需要 username/password"
    form = {
        "grant_type": "password",
        "username": username,
        "password": password,
        "client_id": client_id,
        "client_secret": client_secret,
        "scope": str(ob.get("scope") or "all"),
    }
    body = urllib.parse.urlencode(form).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    # 部分环境还要求 Basic；先表单，失败可再扩展
    try:
        with urllib.request.urlopen(req, timeout=float(ob.get("timeoutSec") or 15)) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw) if raw else {}
    except Exception as exc:
        return "", f"oauth 取票失败: {exc}"
    token = str(
        data.get("access_token")
        or data.get("accessToken")
        or data.get("token")
        or ""
    ).strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    if not token:
        return "", f"oauth 响应无 access_token: {str(data)[:200]}"
    # 默认 12h，提前 5 分钟刷新
    try:
        expires_in = int(data.get("expires_in") or 12 * 3600)
    except (TypeError, ValueError):
        expires_in = 12 * 3600
    _cache["token"] = token
    _cache["expires_at"] = time.time() + max(60, expires_in - 300)
    return token, ""


def get_outbound_bearer_token() -> Tuple[str, str]:
    """返回 (jwt_without_bearer, error_msg)。mode=none 时 token 空且无错误。"""
    ob = _outbound()
    mode = str(ob.get("mode") or "none").strip().lower()
    if mode in ("", "none", "off", "false"):
        return "", ""
    if mode == "static":
        token = str(ob.get("bearerToken") or "").strip()
        if token.lower().startswith("bearer "):
            token = token[7:].strip()
        if not token:
            return "", "outbound.mode=static 但未配置 bearerToken"
        return token, ""
    if mode == "oauth":
        cached = str(_cache.get("token") or "")
        exp = float(_cache.get("expires_at") or 0)
        if cached and time.time() < exp:
            return cached, ""
        return _fetch_oauth_token(ob)
    return "", f"未知 outbound.mode: {mode}"


def authorization_header_value() -> Tuple[Optional[str], str]:
    """供 urllib 使用的完整 Authorization 值；不需要带票时返回 (None, \"\")。"""
    token, err = get_outbound_bearer_token()
    if err:
        return None, err
    if not token:
        return None, ""
    return f"Bearer {token}", ""
