"""HTTP 目录监视路由（支持 01/02/03 三线并行）。"""
from flask import request, jsonify

from services import http_watch as hw
from services import offline_detect_queue as odq


def _req_line(data=None) -> str:
    """从 query / body 取线号，默认 01。"""
    data = data if isinstance(data, dict) else {}
    raw = (
        data.get("line")
        or request.args.get("line")
        or request.args.get("jcxbh")
        or ""
    )
    return hw._normalize_watch_line(raw)


def register_http_watch_routes(app):
    @app.route("/api/http-watch/config", methods=["GET"])
    def http_watch_get_config():
        line = request.args.get("line")
        if line in (None, ""):
            # 无 line：返回三线配置汇总 + 默认 01 扁平字段（兼容旧前端）
            all_cfg = hw.load_all_configs()
            primary = dict(all_cfg.get("01") or hw.load_config("01"))
            primary["lines"] = all_cfg
            return jsonify({"status": "ok", "data": primary})
        cfg = hw.load_config(line)
        return jsonify({"status": "ok", "data": cfg})

    @app.route("/api/http-watch/config", methods=["POST"])
    def http_watch_save_config():
        data = request.get_json(silent=True) or {}
        line = _req_line(data)
        cfg = hw.save_config(data, line=line)
        return jsonify({"status": "ok", "data": cfg})

    @app.route("/api/http-watch/dirs", methods=["GET"])
    def http_watch_dirs():
        """列出远程 HTTP 目录下的一级子文件夹（点选浏览）。"""
        base = (request.args.get("baseUrl") or request.args.get("base") or "").strip()
        rel = (request.args.get("path") or "").strip()
        line = _req_line()
        if not base:
            cfg = hw.load_config(line)
            base = str(cfg.get("baseUrl") or "").strip()
        try:
            data = hw.list_remote_dirs(base, rel)
            return jsonify({"status": "ok", "data": data})
        except Exception as exc:
            return jsonify({
                "status": "error",
                "message": hw._humanize_error(exc, action="list"),
            }), 400

    @app.route("/api/http-watch/preview", methods=["POST"])
    def http_watch_preview():
        data = request.get_json(silent=True) or {}
        line = _req_line(data)
        cfg = hw.load_config(line)
        for k in (
            "baseUrl", "relPath", "sinceDatetime", "line",
            "pollIntervalSec", "stableWaitSec", "retainHours", "maxUploadsGb",
            "allowForegroundInterrupt", "previewLimit",
        ):
            if k in data and data[k] is not None:
                cfg[k] = data[k]
        cfg["line"] = line
        try:
            try:
                max_head = int(data["maxHead"]) if data.get("maxHead") is not None else 80
            except (TypeError, ValueError):
                max_head = 80
            info = hw.preview(cfg, max_head=max_head, line=line)
            return jsonify({"status": "ok", "data": info})
        except Exception as exc:
            return jsonify({
                "status": "error",
                "message": hw._humanize_error(exc, action="list"),
            }), 400

    @app.route("/api/http-watch/start", methods=["POST"])
    def http_watch_start():
        data = request.get_json(silent=True) or {}
        if "line" not in data or data.get("line") in (None, ""):
            data = dict(data)
            data["line"] = _req_line(data)
        result = hw.start_watch(data)
        if not result.get("ok"):
            return jsonify({
                "status": "error",
                "message": result.get("message") or "启动失败",
                **result,
            }), 400
        return jsonify({"status": "ok", **result})

    @app.route("/api/http-watch/stop", methods=["POST"])
    def http_watch_stop():
        data = request.get_json(silent=True) or {}
        # body.line 有值则停单线；all=true / 无 line 则停全部（顶栏）
        all_flag = bool(data.get("all") or data.get("allLines"))
        line = data.get("line")
        if all_flag or line in (None, "", "all", "*"):
            result = hw.stop_watch(clear_queue=True, all_lines=True)
        else:
            result = hw.stop_watch(clear_queue=True, line=line)
        if not result.get("ok"):
            return jsonify({
                "status": "error",
                "message": result.get("message") or "停止失败",
                **result,
            }), 400
        return jsonify({"status": "ok", **result})

    @app.route("/api/http-watch/status", methods=["GET"])
    def http_watch_status():
        line = request.args.get("line")
        if line in (None, ""):
            return jsonify({"status": "ok", "data": hw.get_status()})
        return jsonify({"status": "ok", "data": hw.get_status(line)})

    @app.route("/api/http-watch/cleanup", methods=["POST"])
    def http_watch_cleanup():
        data = request.get_json(silent=True) or {}
        line = _req_line(data)
        cfg = hw.load_config(line)
        retain = data.get("retainHours", cfg.get("retainHours"))
        max_gb = data.get("maxUploadsGb", cfg.get("maxUploadsGb"))
        try:
            info = hw.cleanup_uploads(
                int(retain if retain is not None else 168),
                float(max_gb if max_gb is not None else 20),
            )
            return jsonify({"status": "ok", "data": info})
        except Exception as exc:
            return jsonify({"status": "error", "message": str(exc)}), 400

    @app.route("/api/http-watch/reset-progress", methods=["POST"])
    def http_watch_reset_progress():
        """已处理进度改回与起始时间一致，并清空已处理标记。"""
        data = request.get_json(silent=True) or {}
        line = _req_line(data)
        since = data.get("sinceDatetime")
        if since is None:
            since = None
        else:
            since = str(since).strip()
        result = hw.reset_processed_progress(since, line=line)
        if not result.get("ok"):
            return jsonify({"status": "error", "message": result.get("message") or "重置失败"}), 400
        return jsonify({"status": "ok", "data": result, "message": result.get("message")})

    @app.route("/api/offline-queue/status", methods=["GET"])
    def offline_queue_status():
        return jsonify({"status": "ok", "data": odq.get_status()})

    @app.route("/api/offline-queue/stop", methods=["POST"])
    def offline_queue_stop():
        """停止共用离线检测队列（清排队 + 中断当前任务）。

        顶栏在「监视已停、队列仍在检」时依赖此接口；
        body.source 可选 usb / http_watch / http_watch:01。
        """
        data = request.get_json(silent=True) or {}
        source = data.get("source")
        if source is not None:
            source = str(source).strip() or None
        result = odq.request_stop(source=source)
        try:
            from business_log import blog
            blog(
                "offline_queue",
                "stop.request",
                "顶栏/接口请求停止队列",
                source=source or "all",
                cleared=result.get("cleared"),
            )
        except Exception:
            pass
        return jsonify({
            "status": "ok",
            "message": "已请求停止检测队列",
            "data": result,
        })
