"""认证相关路由"""
import hashlib
import time as _time
from typing import Optional, Tuple

from flask import request, jsonify


# 用户认证信息
AUTH_USERS = {
    "admin": "xx7x@heiyan2026",
}

AUTH_TOKENS = {}


def current_username() -> Optional[str]:
    """从 Authorization: Bearer <token> 解析登录用户。"""
    auth = request.headers.get("Authorization") or ""
    token = auth.replace("Bearer ", "").strip()
    if not token:
        token = (request.headers.get("X-Auth-Token") or "").strip()
    if not token:
        return None
    return AUTH_TOKENS.get(token)


def require_admin() -> Tuple[bool, Optional[tuple]]:
    """系统配置等管理接口：必须已登录且为 admin。

    返回 (ok, error_response)。ok=False 时 error_response 可直接 return。
    """
    user = current_username()
    if not user:
        return False, (jsonify({"status": "error", "message": "未登录或登录已失效"}), 401)
    if user != "admin":
        return False, (jsonify({"status": "error", "message": "仅管理员可操作"}), 403)
    return True, None


def register_auth_routes(app):
    """注册认证相关路由"""

    @app.route("/api/auth/login", methods=["POST"])
    def auth_login():
        data = request.get_json(silent=True) or {}
        username = data.get("username", "")
        password = data.get("password", "")
        if username in AUTH_USERS and AUTH_USERS[username] == password:
            token = hashlib.md5(f"{username}:{_time.time()}".encode()).hexdigest()
            AUTH_TOKENS[token] = username
            return jsonify({
                "status": "ok",
                "token": token,
                "username": username,
                "role": "admin" if username == "admin" else "user",
            })
        return jsonify({"status": "error", "message": "账号或密码错误"}), 401

    @app.route("/api/auth/me", methods=["GET"])
    def auth_me():
        user = current_username()
        if not user:
            return jsonify({"status": "error", "message": "未登录"}), 401
        return jsonify({
            "status": "ok",
            "data": {
                "username": user,
                "role": "admin" if user == "admin" else "user",
            },
        })

    @app.route("/api/auth/logout", methods=["POST"])
    def auth_logout():
        token = request.headers.get("Authorization", "").replace("Bearer ", "")
        AUTH_TOKENS.pop(token, None)
        return jsonify({"status": "ok"})
