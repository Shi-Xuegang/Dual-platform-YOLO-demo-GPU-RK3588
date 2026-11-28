"""批量离线检测 HTTP 路由。"""
from flask import request, jsonify

from config import get_server_video_roots, diagnose_usb_mounts
from services import batch_offline as bo


def register_batch_offline_routes(app):
    @app.route("/api/batch-offline/roots", methods=["GET"])
    def batch_offline_roots():
        roots = [
            {
                "id": r["id"],
                "label": r["label"],
                "path": r["path"],
                **({"displayPath": r["displayPath"]} if r.get("displayPath") else {}),
            }
            for r in get_server_video_roots()
        ]
        try:
            diag = diagnose_usb_mounts()
        except Exception as exc:
            diag = {"ok": False, "message": str(exc)}
        return jsonify({"status": "ok", "data": roots, "usb": diag})

    @app.route("/api/batch-offline/config", methods=["GET"])
    def batch_offline_get_config():
        return jsonify({"status": "ok", "data": bo.load_config()})

    @app.route("/api/batch-offline/config", methods=["POST"])
    def batch_offline_save_config():
        data = request.get_json(silent=True) or {}
        cfg = bo.save_config(data)
        return jsonify({"status": "ok", "data": cfg})

    @app.route("/api/batch-offline/dirs", methods=["GET"])
    def batch_offline_dirs():
        """列出根目录下某相对路径的一级子文件夹。"""
        root_id = (request.args.get("root") or request.args.get("rootId") or "").strip()
        rel = (request.args.get("path") or "").strip()
        try:
            data = bo.list_subdirs(root_id, rel)
            return jsonify({"status": "ok", "data": data})
        except Exception as exc:
            return jsonify({"status": "error", "message": str(exc)}), 400

    @app.route("/api/batch-offline/preview", methods=["POST"])
    def batch_offline_preview():
        data = request.get_json(silent=True) or {}
        cfg = bo.load_config()
        for k in (
            "rootId", "subPath", "folderMode", "ip", "fileNo", "sinceDatetime", "line",
            "allowForegroundInterrupt", "limitCount",
        ):
            if k in data and data[k] is not None:
                cfg[k] = data[k]
        try:
            info = bo.preview(cfg)
            return jsonify({"status": "ok", "data": info})
        except Exception as exc:
            return jsonify({"status": "error", "message": str(exc)}), 400

    @app.route("/api/batch-offline/start", methods=["POST"])
    def batch_offline_start():
        data = request.get_json(silent=True) or {}
        result = bo.start_batch(data if data else None)
        if not result.get("ok"):
            return jsonify({"status": "error", "message": result.get("message") or "启动失败", **result}), 400
        return jsonify({"status": "ok", **result})

    @app.route("/api/batch-offline/stop", methods=["POST"])
    def batch_offline_stop():
        result = bo.stop_batch()
        if not result.get("ok"):
            return jsonify({"status": "error", "message": result.get("message") or "停止失败", **result}), 400
        return jsonify({"status": "ok", **result})

    @app.route("/api/batch-offline/status", methods=["GET"])
    def batch_offline_status():
        return jsonify({"status": "ok", "data": bo.get_status()})
