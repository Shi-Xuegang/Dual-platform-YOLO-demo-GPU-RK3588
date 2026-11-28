"""系统配置（管理员）：车检 A4/A5、MySQL、磁盘清理、试连。"""
from __future__ import annotations

import os
import socket
import urllib.error
import urllib.request
from typing import Any, Dict
from urllib.parse import urlparse

import psutil
from flask import jsonify, request

from config import OUTPUT_DIR
from routes.auth import require_admin
from services.exchange_store import (
    load_exchange_config,
    public_exchange_config,
    save_exchange_config,
    vehicle_results_url,
    vehicle_upload_url,
)


def _probe_http_url(url: str, timeout: float = 8.0) -> Dict[str, Any]:
    """试连：TCP + 轻量 HTTP POST（空 JSON）。能连上即视为可达（4xx 也算通）。"""
    url = str(url or "").strip()
    if not url:
        return {"ok": False, "message": "URL 为空"}
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return {"ok": False, "message": f"URL 无效: {url}"}

    host = parsed.hostname
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        with socket.create_connection((host, port), timeout=min(timeout, 5.0)):
            pass
    except OSError as exc:
        return {
            "ok": False,
            "url": url,
            "message": f"TCP 连接失败 {host}:{port} — {exc}",
        }

    body = b"{}"
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Content-Length": str(len(body)),
            "User-Agent": "heiyan-system-config-probe/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = int(getattr(resp, "status", 200) or 200)
            raw = resp.read(256)
            snippet = raw.decode("utf-8", errors="replace")[:120]
            return {
                "ok": True,
                "url": url,
                "httpStatus": status,
                "message": f"可达（HTTP {status}）",
                "snippet": snippet,
            }
    except urllib.error.HTTPError as exc:
        # 4xx/5xx 仍说明服务在听，路径可能拒空包
        status = int(exc.code or 0)
        snippet = ""
        try:
            snippet = (exc.read(256) or b"").decode("utf-8", errors="replace")[:120]
        except Exception:
            pass
        return {
            "ok": True,
            "url": url,
            "httpStatus": status,
            "message": f"服务可达（HTTP {status}，空包可能被拒属正常）",
            "snippet": snippet,
        }
    except Exception as exc:
        return {
            "ok": False,
            "url": url,
            "message": f"HTTP 请求失败: {exc}",
        }


def _outputs_disk_info() -> Dict[str, Any]:
    cfg = load_exchange_config()
    warn_pct = float(cfg.get("outputsDiskWarnPercent") or 85)
    try:
        usage = psutil.disk_usage(OUTPUT_DIR if os.path.isdir(OUTPUT_DIR) else "/")
    except Exception:
        usage = psutil.disk_usage("/")
    outputs_bytes = 0
    if os.path.isdir(OUTPUT_DIR):
        try:
            from services.evidence import get_dir_size_bytes
            outputs_bytes = int(get_dir_size_bytes(OUTPUT_DIR) or 0)
        except Exception:
            outputs_bytes = 0
    return {
        "mountTotal": usage.total,
        "mountUsed": usage.used,
        "mountFree": usage.free,
        "mountPercent": usage.percent,
        "warnPercent": warn_pct,
        "warn": float(usage.percent) >= warn_pct,
        "outputsPath": OUTPUT_DIR,
        "outputsBytes": outputs_bytes,
        "outputsMaxSizeMb": cfg.get("outputsMaxSizeMb"),
        "outputsRetentionDays": cfg.get("outputsRetentionDays"),
    }


def _validate_vehicle_outbound(body: Dict[str, Any]) -> str:
    """回传地址：完整 URL 或至少主机，二选一；URL 须为 http(s)。"""
    results = str(body.get("vehicleResultsUrl") or "").strip()
    upload = str(body.get("vehicleUploadUrl") or "").strip()
    host = str(body.get("vehicleHost") or "").strip()
    if not results and not upload and not host:
        return "请填写结果/影像完整 URL，或至少填写回退拼接的主机 IP"
    for label, url in (("结果回传 URL", results), ("影像上传 URL", upload)):
        if not url:
            continue
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return f"{label} 无效，须为 http(s)://主机/路径"
    return ""


def register_system_config_routes(app):
    """注册系统配置相关路由（仅管理员）。"""

    @app.route("/api/system/config", methods=["GET"])
    def system_config_get():
        ok, err = require_admin()
        if not ok:
            return err
        data = public_exchange_config()
        data["disk"] = _outputs_disk_info()
        return jsonify({"status": "ok", "data": data})

    @app.route("/api/system/config", methods=["POST"])
    def system_config_save():
        ok, err = require_admin()
        if not ok:
            return err
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"status": "error", "message": "请求体须为 JSON 对象"}), 400
        # 允许只改并发等局部字段：用当前配置补齐后再校验回传地址
        vehicle_keys = (
            "vehicleResultsUrl", "vehicleUploadUrl", "vehicleHost",
            "vehicleScheme", "vehiclePort", "vehicleProjectName", "vehicleApiPrefix",
        )
        if any(k in body for k in vehicle_keys):
            check = dict(load_exchange_config())
            check.update({k: body[k] for k in vehicle_keys if k in body})
            bad = _validate_vehicle_outbound(check)
            if bad:
                return jsonify({"status": "error", "message": bad}), 400
        try:
            data = save_exchange_config(body)
            data["disk"] = _outputs_disk_info()
            # 并发变更后立刻刷新信号量，使新上限对后续任务生效
            try:
                from services.infer_pool import get_infer_semaphore
                get_infer_semaphore()
            except Exception:
                pass
            return jsonify({"status": "ok", "data": data, "message": "已保存"})
        except Exception as exc:
            return jsonify({"status": "error", "message": f"保存失败: {exc}"}), 500

    @app.route("/api/system/config/test-vehicle", methods=["POST"])
    def system_config_test_vehicle():
        """试连 A4/A5。Body 可选 resultsUrl / uploadUrl / target=results|upload|both。"""
        ok, err = require_admin()
        if not ok:
            return err
        body = request.get_json(silent=True) or {}
        target = str(body.get("target") or "both").strip().lower()
        results_url = str(body.get("resultsUrl") or "").strip() or vehicle_results_url()
        upload_url = str(body.get("uploadUrl") or "").strip() or vehicle_upload_url()
        cfg = load_exchange_config()
        timeout = float(body.get("timeoutSec") or cfg.get("timeoutSec") or 8)

        out: Dict[str, Any] = {}
        if target in ("results", "a4", "both", "all"):
            out["results"] = _probe_http_url(results_url, timeout=timeout)
        if target in ("upload", "a5", "both", "all"):
            out["upload"] = _probe_http_url(upload_url, timeout=timeout)

        items = [v for v in out.values() if isinstance(v, dict)]
        all_ok = bool(items) and all(bool(v.get("ok")) for v in items)
        return jsonify({
            "status": "ok" if all_ok else "error",
            "data": out,
            "message": "试连完成" if all_ok else "部分或全部不可达",
        }), (200 if all_ok else 502)

    @app.route("/api/system/config/test-mysql", methods=["POST"])
    def system_config_test_mysql():
        ok, err = require_admin()
        if not ok:
            return err
        try:
            from services.heiyan_db import ping_mysql
            info = ping_mysql()
            return jsonify({
                "status": "ok" if info.get("ok") else "error",
                "data": info,
                "message": info.get("message") or ("连接成功" if info.get("ok") else "连接失败"),
            }), (200 if info.get("ok") else 502)
        except Exception as exc:
            return jsonify({"status": "error", "message": str(exc)}), 500

    @app.route("/api/system/config/disk", methods=["GET"])
    def system_config_disk():
        ok, err = require_admin()
        if not ok:
            return err
        return jsonify({"status": "ok", "data": _outputs_disk_info()})

    @app.route("/api/system/config/cleanup-outputs", methods=["POST"])
    def system_config_cleanup_outputs():
        """按 outputsRetentionDays 立即清理过期结果目录。"""
        ok, err = require_admin()
        if not ok:
            return err
        body = request.get_json(silent=True) or {}
        retain = body.get("retainDays")
        try:
            from services.evidence import cleanup_old_session_dirs, enforce_outputs_disk_quota
            # scan_prefixes 含 ""：startswith("") 对任意目录名成立，覆盖摄像头/视频等全部业务目录
            removed = cleanup_old_session_dirs(
                base_dir=None,
                retain_days=int(retain) if retain not in (None, "") else None,
                scan_prefixes=("",),
            )
            quota = enforce_outputs_disk_quota(force=True)
            return jsonify({
                "status": "ok",
                "data": {
                    "removedByDays": len(removed or []),
                    "removed": (removed or [])[:50],
                    "quota": quota,
                    "disk": _outputs_disk_info(),
                },
                "message": (
                    f"已按天数清理 {len(removed or [])} 个目录"
                    f"；配额清理 {len((quota or {}).get('removed') or [])} 个"
                ),
            })
        except Exception as exc:
            return jsonify({"status": "error", "message": f"清理失败: {exc}"}), 500
