"""车检模块交互：A1/A2 开始结束信号、A3 心跳、受理状态查询。

正式地址（同机）：
  POST http://127.0.0.1:{port}/heiyan/smoke/signal
  GET  http://127.0.0.1:{port}/heiyan/smoke/heartbeat
  GET  http://127.0.0.1:{port}/heiyan/smoke/status?slbh=xxx
兼容旧路径 /api/exchange/*。
"""
import os

from flask import abort, jsonify, request, send_file

from services.exchange_store import (
    build_status_payload,
    ensure_exchange_paths,
    finish_session,
    get_detect_mode,
    get_jczt_codes,
    get_session,
    heartbeat_url_path,
    list_sessions,
    normalize_signal_payload,
    public_heartbeat_url,
    public_signal_url,
    public_status_url,
    signal_url_path,
    start_session,
    status_url_path,
    to_signal_data,
    vehicle_results_url,
    vehicle_upload_url,
)
from services.vehicle_push import build_result_body, push_analysis
from services.exchange_pipeline import (
    finish_detect_and_wait,
    schedule_start_detect,
)

try:
    from business_log import blog
except Exception:  # pragma: no cover
    def blog(module, event, msg="", **fields):  # type: ignore
        print(f"[{module}] {event} {msg}", flush=True)


def _signal_ok(session):
    return jsonify({
        "code": 200,
        "data": to_signal_data(session),
        "msg": "请求成功",
    })


def _signal_fail(msg, code=400):
    return jsonify({"code": code, "data": None, "msg": msg}), code


def _read_signal_json():
    """读取信号 JSON：兼容小写键、错误/缺失 Content-Type（Apifox 偶发 text/plain）。"""
    import json as _json
    data = request.get_json(silent=True, force=True)
    if isinstance(data, dict):
        return data
    raw = request.get_data(cache=True, as_text=True) or ""
    raw = raw.strip()
    if not raw:
        return {}
    try:
        parsed = _json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _handle_signal():
    # 车检可能发小写 hphm/jczt；normalize 后内部统一成大写键
    payload = normalize_signal_payload(_read_signal_json())
    hphm = str(payload.get("HPHM") or "").strip()
    jczt = str(payload.get("JCZT") or "").strip().upper()
    start_code, end_code = get_jczt_codes()
    if not hphm:
        return _signal_fail("缺少车牌号 HPHM")
    if jczt == start_code:
        session = start_session(payload)
        # 按本条会话模式：video 仅登记；camera 后台实时开检
        mode = str(session.get("detect_mode") or get_detect_mode()).strip().lower()
        if mode == "camera" and not session.get("task_id"):
            schedule_start_detect(session["slbh"])
        blog(
            "exchange",
            "signal.start",
            "开始信号",
            slbh=session["slbh"],
            plate=hphm,
            line=str(payload.get("JCXBH") or ""),
            status=str(session.get("fxzt") or ""),
            source=mode,
            fxfs=session.get("fxfs"),
        )
        return _signal_ok(session)
    if jczt == end_code:
        try:
            session = finish_session(payload)
        except ValueError as exc:
            blog(
                "exchange",
                "signal.end_reject",
                "结束信号拒绝",
                level="WARNING",
                plate=hphm,
                error=str(exc),
            )
            return _signal_fail(str(exc))
        if not session:
            return _signal_fail("未找到进行中的受理")
        # JC020：video 默认异步入队即返回；camera 同步收尾
        mode = str(session.get("detect_mode") or get_detect_mode()).strip().lower()
        blog(
            "exchange",
            "signal.end",
            "结束信号入队/收尾",
            slbh=session["slbh"],
            plate=hphm,
            status=str(session.get("fxzt") or ""),
            source=mode,
        )
        finish_result = finish_detect_and_wait(session["slbh"])
        session = get_session(session["slbh"]) or session
        async_queued = bool(finish_result.get("async") or finish_result.get("queued"))
        blog(
            "exchange",
            "signal.end_done",
            "已入队(异步)" if async_queued else "结束完成",
            slbh=session["slbh"],
            status=str(session.get("fxzt") or ""),
            pending=finish_result.get("pending") if async_queued else None,
            source=mode,
        )
        return _signal_ok(session)
    return _signal_fail(f"JCZT 仅支持 {start_code} 或 {end_code}")


def _handle_heartbeat():
    """A3 心跳：仅存活探测，不返回会话列表。查单车状态用 /heiyan/smoke/status?slbh=。"""
    return jsonify({
        "code": 200,
        "data": {"zt": "Success"},
        "msg": "请求成功",
    })


def _handle_status():
    """按受理编号查询单条任务状态（分析 + 推送 + 媒体 URL）。"""
    slbh = (
        request.args.get("slbh")
        or request.args.get("SLBH")
        or ""
    ).strip()
    if not slbh:
        body = request.get_json(silent=True) or {}
        slbh = str(body.get("slbh") or body.get("SLBH") or "").strip()
    if not slbh:
        return jsonify({"code": 400, "data": None, "msg": "缺少受理编号 slbh"}), 400
    data = build_status_payload(slbh)
    if not data:
        return jsonify({"code": 404, "data": None, "msg": "受理不存在"}), 404
    return jsonify({"code": 200, "data": data, "msg": "请求成功"})


def register_exchange_routes(app):
    ensure_exchange_paths()

    signal_path = signal_url_path()
    heartbeat_path = heartbeat_url_path()
    status_path = status_url_path()

    @app.route(signal_path, methods=["POST"])
    def exchange_signal_official():
        """A1/A2 共用正式路径。"""
        return _handle_signal()

    @app.route(heartbeat_path, methods=["GET"])
    def exchange_heartbeat_official():
        """A3 心跳正式路径。"""
        return _handle_heartbeat()

    @app.route(status_path, methods=["GET"])
    def exchange_status_official():
        """按 SLBH 查询受理状态。"""
        return _handle_status()

    @app.route("/heiyan/media/<slbh>/<path:filename>", methods=["GET"])
    def exchange_media_by_slbh(slbh, filename):
        """对外媒体：/heiyan/media/{slbh}/{文件名}（无 report_id）。"""
        from services.media_naming import resolve_heiyan_media_file

        slbh = str(slbh or "").strip()
        filename = os.path.basename(str(filename or "").strip())
        full = resolve_heiyan_media_file(slbh, filename)
        if not full:
            abort(404)
        return send_file(full, conditional=True)

    # 兼容此前联调路径
    @app.route("/api/exchange/signal", methods=["POST"])
    def exchange_signal_legacy():
        return _handle_signal()

    @app.route("/api/exchange/heartbeat", methods=["GET"])
    def exchange_heartbeat_legacy():
        return _handle_heartbeat()

    @app.route("/api/exchange/status", methods=["GET"])
    @app.route("/api/exchange/status/<slbh>", methods=["GET"])
    def exchange_status_legacy(slbh=None):
        if slbh and not (request.args.get("slbh") or request.args.get("SLBH")):
            data = build_status_payload(slbh)
            if not data:
                return jsonify({"code": 404, "data": None, "msg": "受理不存在"}), 404
            return jsonify({"code": 200, "data": data, "msg": "请求成功"})
        return _handle_status()

    @app.route("/api/exchange/sessions", methods=["GET"])
    def exchange_sessions():
        try:
            limit = int(request.args.get("limit") or 50)
        except ValueError:
            limit = 50
        return jsonify({
            "status": "ok",
            "data": list_sessions(max(1, min(limit, 200))),
            "endpoints": {
                "signal": public_signal_url(),
                "heartbeat": public_heartbeat_url(),
                "status": public_status_url(),
            },
        })

    @app.route("/api/exchange/push/<slbh>", methods=["POST"])
    def exchange_push(slbh):
        """手动触发结果/影像回传。Body 可选 mediaOnly=true 只补影像。"""
        body = request.get_json(silent=True) or {}
        result = body.get("result") if isinstance(body.get("result"), dict) else body
        files = body.get("files") if isinstance(body.get("files"), list) else []
        report_record = body.get("report") if isinstance(body.get("report"), dict) else None
        media_only = bool(body.get("mediaOnly") or body.get("media_only"))
        # 纯标志请求时不要把整包当 result 字段
        if media_only or body.get("mediaOnly") is not None or body.get("files") is not None:
            if not isinstance(body.get("result"), dict):
                result = None
        report = push_analysis(
            slbh,
            result=result,
            report=report_record,
            files=files,
            media_only=media_only,
            schedule_retry_on_fail=False,
        )
        http_status = 200 if report.get("ok") or report.get("message", "").startswith("未配置") else 502
        if not report.get("ok") and "受理不存在" in str(report.get("message")):
            http_status = 404
        return jsonify({"status": "ok" if report.get("ok") else "pending", "data": report}), http_status

    @app.route("/api/exchange/push-retry", methods=["POST"])
    def exchange_push_retry():
        """扫描失败/部分成功受理并后台重推（受 pushMaxRetry 限制）。"""
        from services.vehicle_push import retry_failed_pushes
        body = request.get_json(silent=True) or {}
        try:
            limit = int(body.get("limit") or request.args.get("limit") or 20)
        except (TypeError, ValueError):
            limit = 20
        data = retry_failed_pushes(limit=max(1, min(limit, 100)))
        return jsonify({"status": "ok", "data": data})

    @app.route("/api/exchange/push-failed", methods=["GET"])
    def exchange_push_failed():
        """列出回传失败或部分成功的受理会话。"""
        from services.heiyan_db import list_sessions_for_push
        try:
            limit = int(request.args.get("limit") or 50)
        except ValueError:
            limit = 50
        rows = list_sessions_for_push(need_retry=True, limit=max(1, min(limit, 200)))
        return jsonify({"status": "ok", "data": rows})

    @app.route("/api/exchange/reconcile", methods=["GET"])
    def exchange_reconcile():
        """JSON 与 MySQL 条数对账。"""
        from services.heiyan_db import reconcile_summary
        data = reconcile_summary()
        return jsonify({"status": "ok" if data.get("ok") else "error", "data": data})

    @app.route("/api/exchange/queue", methods=["GET"])
    def exchange_queue():
        """视频全局队列状态。"""
        from services.video_job_queue import queue_status
        return jsonify({"status": "ok", "data": queue_status()})

    @app.route("/api/exchange/preview/<slbh>", methods=["GET"])
    def exchange_preview(slbh):
        """只组 A4（含 media URL），不向车检发送。"""
        session = get_session(slbh)
        if not session:
            return jsonify({"code": 404, "data": None, "msg": "受理不存在"}), 404
        return jsonify({
            "code": 200,
            "data": build_result_body(session),
            "resultsUrl": vehicle_results_url(),
            "uploadUrl": vehicle_upload_url(),
            "msg": "请求成功",
        })

    from config import SERVER_PORT, public_base_host

    print(
        f"[Exchange] A1/A2: POST {public_signal_url()}\n"
        f"[Exchange] A3:    GET  {public_heartbeat_url()}\n"
        f"[Exchange] 状态:  GET  {public_status_url()}?slbh=\n"
        f"[Exchange] 媒体:  GET  http://{public_base_host()}:{int(SERVER_PORT)}/heiyan/media/<slbh>/<文件名>\n"
        f"[Exchange] A4:    POST {vehicle_results_url()}\n"
        f"[Exchange] A5:    POST {vehicle_upload_url()}",
        flush=True,
    )
