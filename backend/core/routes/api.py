"""HTTP / WebSocket 路由注册（组装各子模块，保留共享助手）。"""
import os
import json
import threading
import re
import base64
from flask import request, jsonify, send_file, send_from_directory, Response

from config import UPLOAD_DIR, OUTPUT_DIR, SAMPLE_VIDEO_DIR, WORK_UPLOAD_DIR
from services.state import (
    task_states, task_lock,
    config_ws_clients, config_ws_lock,
)
from services.evidence import (
    select_highest_evidence, select_evidence_near_level, _numeric_value,
)


def serve_video_with_range(file_path, mimetype='video/mp4'):
    """支持HTTP Range请求的视频文件服务 支持拖进度条播视频(HTTP Range请求头)"""
    try:
        file_size = os.path.getsize(file_path)
    except (OSError, IOError):
        return jsonify({"status": "error", "message": "文件不存在"}), 404

    range_header = request.headers.get('Range', '')
    if range_header:
        range_match = re.match(r'bytes=(\d*)-(\d*)', range_header)
        if range_match:
            start = int(range_match.group(1)) if range_match.group(1) else 0
            end = int(range_match.group(2)) if range_match.group(2) else file_size - 1
            end = min(end, file_size - 1)

            if start > end:
                return jsonify({"status": "error", "message": "范围无效"}), 416

            content_length = end - start + 1
            with open(file_path, 'rb') as f:
                f.seek(start)   # 文件指针跳到字节偏移，不必从头读
                data = f.read(content_length)

            resp = Response(data, status=206, mimetype=mimetype)
            resp.headers.add('Content-Range', f'bytes {start}-{end}/{file_size}')
            resp.headers.add('Content-Length', str(content_length))
            resp.headers.add('Accept-Ranges', 'bytes')
            resp.headers.add('Cache-Control', 'no-cache, must-revalidate')
            return resp

    return send_file(file_path, mimetype=mimetype, conditional=True)


def broadcast_to_ws(task_id, message):
    """向任务 WebSocket 客户端推送消息（不阻塞检测线程）。

    flask-sock 的 ws.send 在客户端未及时读时可能同步阻塞，
    若在推理循环里直接 send，会出现「模型已加载、进度一直不动」。
    """
    task = task_states.get(task_id)
    if not task:
        return

    try:
        # (ensure_ascii=False 保留中文)
        payload = json.dumps(message, ensure_ascii=False)
    except Exception:
        return

    def _send_all():
        """发送消息到所有订阅任务的客户端"""
        dead = []
        try:
            lock = task.get("ws_lock")
            if lock is None:
                return
            with lock:
                clients = list(task.get("ws_clients") or [])
                for ws in clients:
                    try:
                        ws.send(payload)
                    except Exception:
                        dead.append(ws)
                if dead:
                    clients_alive = task.get("ws_clients") or []
                    for ws in dead:
                        if ws in clients_alive:
                            clients_alive.remove(ws)
        except Exception:
            pass

    try:
        threading.Thread(
            target=_send_all,
            name=f"ws-broadcast-{task_id[:8]}",
            daemon=True,
        ).start()
    except Exception:
        # 线程创建失败时退化为同步发送，但仍吞掉异常
        try:
            _send_all()
        except Exception:
            pass


def broadcast_config_update(message):
    """向所有订阅配置更新的客户端广播消息 配置变更通知前端"""
    try:
        with config_ws_lock:
            for ws in config_ws_clients:
                try:
                    ws.send(json.dumps(message, ensure_ascii=False))
                except Exception:
                    pass
    except Exception:
        pass


def encode_image_base64(image_path):
    if not image_path or not os.path.exists(image_path):
        return None
    try:
        with open(image_path, "rb") as f:
            data = f.read()
        return base64.b64encode(data).decode("utf-8")
    except Exception:
        return None


def build_frames_json(task_id):
    """构建帧数据JSON 用于前端展示检测结果"""
    task = task_states.get(task_id)
    if not task:
        return []

    output_dir = task.get("output_dir", "")
    detections = task.get("detection_result", {}).get("detections", [])

    frames = []
    for det in detections:
        frame_idx = det.get("frame_idx", 0)
        image_filename = det.get("image_filename", "")
        image_path = os.path.join(output_dir, "detected_images", image_filename)

        max_conf = 0.0
        max_level = 0.0
        for t in det.get("targets", []):
            if t.get("confidence", 0) > max_conf:
                max_conf = t.get("confidence", 0)
            if (t.get("ringelmann_level") or 0) > max_level:
                max_level = (t.get("ringelmann_level") or 0)

        frames.append({
            "id": frame_idx,
            "url": f"/api/detection/result-image/{task_id}/{image_filename}",
            "timestamp": det.get("timestamp", ""),
            "confidence": round(max_conf, 4),
            "ringelmann_level": round(max_level, 2)
        })

    return frames


def build_evidence_json(task_id):
    """构建帧数据JSON 用于前端展示检测结果"""
    task = task_states.get(task_id)
    if not task:
        return []

    det = task.get("detection_result") or {}
    stable = (
        det.get("ringelmann_stable_level")
        or det.get("ringelmann_max_level")
        or task.get("evidence_best_level")
        or 0
    )
    evidence_list = select_evidence_near_level(
        task.get("evidence_frames", []), stable
    ) or select_highest_evidence(task.get("evidence_frames", []))
    result = []
    for ev in evidence_list:
        filename = ev.get("image_filename", "")
        level = (ev.get("ringelmann_level") or ev.get("level") or 0)
        conf = ev.get("confidence", 0)
        save_path = ev.get("save_path", "")
        frame_idx = ev.get("frame_idx", 0)
        evidence_url = ev.get("url", "")
        if not evidence_url:
            evidence_url = (
                f"/api/detection/result-image/{task_id}/"
                f"{os.path.basename(save_path) if save_path else filename}"
            )
        result.append({
            "id": frame_idx,
            "url": evidence_url,
            "confidence": round(_numeric_value(conf), 4),
            "ringelmann_level": round(_numeric_value(level), 2)
        })
    return result


def get_task_info(task_id):
    """获取任务信息 用于前端展示任务状态"""
    with task_lock:
        task = task_states.get(task_id)
        if not task:
            return None
        return {
            "status": task["status"],
            "progress": task.get("progress", 0),
            "current_frame": task.get("current_frame", 0),
            "total_frames": task.get("total_frames", 0),
            "smoke_frame_count": task.get("smoke_frame_count", 0),
            "fps": task.get("fps", 0),
            "video_name": task.get("video_name", "")
        }


def register_routes(app, sock):
    """注册全部 HTTP / WebSocket 路由（组装各子模块）。"""
    from routes.auth import register_auth_routes
    from routes.config import register_config_routes
    from routes.nvr import register_nvr_routes
    from routes.camera import register_camera_routes
    from routes.detection import register_detection_routes
    from routes.plate import register_plate_routes
    from routes.report import register_report_routes
    from routes.system import register_system_routes
    from routes.system_config import register_system_config_routes
    from routes.websocket import register_websocket_routes
    from routes.exchange import register_exchange_routes
    from routes.batch_offline import register_batch_offline_routes
    from routes.http_watch import register_http_watch_routes

    register_auth_routes(app)
    register_config_routes(app)
    register_nvr_routes(app, broadcast_config_update)
    register_camera_routes(app, serve_video_with_range, broadcast_to_ws)
    register_detection_routes(app, serve_video_with_range, broadcast_to_ws)
    register_plate_routes(app)  # 视频测试「保存车牌」等 /api/plate/*
    register_report_routes(app)
    register_system_routes(app)
    register_system_config_routes(app)
    register_exchange_routes(app)
    register_batch_offline_routes(app)
    register_http_watch_routes(app)
    register_websocket_routes(sock)

    @app.route("/uploads/<path:filename>")
    def sample_video_file(filename):
        """样例视频目录 uploads/（不对页面上传开放写入）。"""
        return send_from_directory(SAMPLE_VIDEO_DIR, filename)

    @app.route("/work_uploads/<path:filename>")
    def work_uploaded_file(filename):
        """页面上传的临时视频。"""
        return send_from_directory(WORK_UPLOAD_DIR, filename)

    @app.route("/outputs/<path:filename>")
    def output_file(filename):
        return send_from_directory(OUTPUT_DIR, filename)
