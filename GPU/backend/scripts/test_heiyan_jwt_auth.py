#!/usr/bin/env python3
"""黑烟 JWT+IP+Redis(L2) 验收脚本（对齐 common-function-security 资源侧）。

用法（在 backend 目录或设 PYTHONPATH=core）：
  python scripts/test_heiyan_jwt_auth.py
  python scripts/test_heiyan_jwt_auth.py --token "eyJ..."
  python scripts/test_heiyan_jwt_auth.py --base http://127.0.0.1:18080 --live

说明：
  --live 会对真实 /heiyan/smoke/heartbeat 发请求（需 security.enabled=true）
  无 --live 时只做本地验签 + Redis 键探测（不改配置、不打业务接口）
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
_CORE = os.path.join(_ROOT, "core")
for p in (_CORE, _ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)


def _print(title: str, ok: bool, detail: str = ""):
    mark = "PASS" if ok else "FAIL"
    print(f"[{mark}] {title}" + (f" — {detail}" if detail else ""))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--token", default="", help="JWT（不含 Bearer 前缀）")
    ap.add_argument("--base", default="http://127.0.0.1:18080")
    ap.add_argument("--redis-host", default="192.168.40.88")
    ap.add_argument("--redis-port", type=int, default=6379)
    ap.add_argument("--redis-password", default="")
    ap.add_argument("--redis-db", type=int, default=0)
    ap.add_argument("--signing-key", default="")
    ap.add_argument("--live", action="store_true", help="对 /heiyan 发真实请求")
    args = ap.parse_args()

    from services.jwt_oauth import (
        check_token_in_redis,
        redis_auth_key,
        verify_hs256_jwt,
    )

    token = (args.token or "").strip()
    if not token:
        print("未提供 --token：仅演示结构。请粘贴车检登录后的 JWT。")
        print("例：python scripts/test_heiyan_jwt_auth.py --token 'eyJ...' --live")
        return 2

    # 1) 验签
    ok, msg, payload = verify_hs256_jwt(token, args.signing_key)
    _print("L1 验签+过期", ok, msg or f"client_id={(payload or {}).get('client_id')}")
    if not ok:
        return 1

    # 2) Redis L2
    key = redis_auth_key(token)
    rok, rmsg = check_token_in_redis(
        token,
        host=args.redis_host,
        port=args.redis_port,
        password=args.redis_password,
        db=args.redis_db,
    )
    _print(f"L2 Redis 键存在 ({args.redis_host}:{args.redis_port} `{key[:24]}…`)", rok, rmsg)
    if not rok:
        print(
            "提示：若 88 失败，可改试 --redis-host 127.0.0.1；"
            "在对应机器 redis-cli 执行：KEYS 'auth:Bearer *' 看票是否在该实例。"
        )

    if not args.live:
        print("\n未加 --live：跳过 HTTP 用例。配置 security.enabled=true 后加 --live 复测。")
        return 0 if rok else 3

    base = args.base.rstrip("/")
    url = f"{base}/heiyan/smoke/heartbeat"

    def hit(headers: dict) -> tuple:
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                body = resp.read().decode("utf-8", errors="replace")
                return resp.status, body
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")
            return e.code, body

    # 3) 无票
    code, body = hit({})
    _print("HTTP 无 Authorization 应拒绝", code in (401, 403), f"status={code} body={body[:120]}")

    # 4) 坏票
    code, body = hit({"Authorization": "Bearer not.a.jwt"})
    _print("HTTP 非法 JWT 应拒绝", code in (401, 403), f"status={code} body={body[:120]}")

    # 5) 好票
    code, body = hit({"Authorization": f"Bearer {token}"})
    try:
        data = json.loads(body) if body else {}
    except Exception:
        data = {}
    ok_live = code == 200 and (data.get("code") == 200 or data.get("data") is not None or "Success" in body)
    _print("HTTP 合法 Bearer 应通过", ok_live, f"status={code} body={body[:160]}")

    print(
        "\nApifox 手工用例：\n"
        f"  GET  {url}\n"
        "  Header: Authorization: Bearer <JWT>\n"
        "  另测：去掉 Header / 改坏 JWT / 换非白名单出口 IP\n"
    )
    return 0 if ok_live else 4


if __name__ == "__main__":
    sys.exit(main())
