"""NVR 配置路由"""
import time
import socket
from flask import request, jsonify

from config import save_nvr_configs
from services.state import nvr_configs
from services.line_store import (
    delete_line_nvr, get_line_nvr, normalize_line, upsert_line_nvr,
)


def register_nvr_routes(app, broadcast_config_update):
    """注册 NVR 配置相关路由
    
    Args:
        app: Flask 应用实例
        broadcast_config_update: 配置更新广播函数（从 api.py 传入以避免循环导入）
    """
    
    @app.route("/api/nvr/configs", methods=["GET"])
    def get_nvr_configs():
        """获取NVR配置列表。带 line 时只返回该检测线。"""
        line = normalize_line(request.args.get("line"))
        if line:
            return jsonify({"status": "ok", "data": get_line_nvr(line), "line": line})
        return jsonify({"status": "ok", "data": nvr_configs})


    @app.route("/api/nvr/config", methods=["POST"])
    def save_nvr_config():
        """新建或更新NVR配置。带 line 时只改该检测线。"""
        data = request.get_json(silent=True)
        if not data:
            return jsonify({"status": "error", "message": "无效的配置数据"}), 400
        line = normalize_line(request.args.get("line") or data.pop("line", None))
        if line:
            saved = upsert_line_nvr(line, data)
            broadcast_config_update({"type": "nvr_config_updated", "data": saved, "line": line})
            return jsonify({"status": "ok", "data": saved, "line": line})

        config_id = data.get("id")
        if config_id:
            for i, cfg in enumerate(nvr_configs):
                if cfg.get("id") == config_id:
                    nvr_configs[i] = data
                    break
            else:
                data["id"] = config_id
                nvr_configs.append(data)
        else:
            data["id"] = int(time.time() * 1000)
            nvr_configs.append(data)

        save_nvr_configs(nvr_configs)
        broadcast_config_update({"type": "nvr_config_updated", "data": data})
        return jsonify({"status": "ok", "data": data})


    @app.route("/api/nvr/config/<int:config_id>", methods=["DELETE"])
    def delete_nvr_config(config_id):
        """删除NVR配置。带 line 时只删该检测线。"""
        line = normalize_line(request.args.get("line"))
        if line:
            if delete_line_nvr(line, config_id):
                broadcast_config_update({
                    "type": "nvr_config_deleted", "config_id": config_id, "line": line,
                })
                return jsonify({"status": "ok", "message": "删除成功", "line": line})
            return jsonify({"status": "error", "message": "配置不存在"}), 404
        for i, cfg in enumerate(nvr_configs):
            if cfg.get("id") == config_id:
                nvr_configs.pop(i)
                save_nvr_configs(nvr_configs)
                broadcast_config_update({"type": "nvr_config_deleted", "config_id": config_id})
                return jsonify({"status": "ok", "message": "删除成功"})
        return jsonify({"status": "error", "message": "配置不存在"}), 404


    @app.route("/api/nvr/test-connection", methods=["POST"])
    def test_nvr_connection():
        """真实测试：TCP 可达 + OpenCV 实际打开 RTSP 并读一帧（与拉流同一套地址）。"""
        data = request.get_json(silent=True) or {}
        ip = data.get("ip", "")
        port = data.get("port", 0)
        account = data.get("account", "")
        password = data.get("password", "")
        channel = data.get("channel", 1)
        stream_type = data.get("stream_type") or data.get("streamType") or "main"
        preferred_url = (data.get("rtspUrl") or data.get("rtsp_url") or "").strip()

        if not ip or not port:
            return jsonify({"status": "error", "message": "IP地址和端口不能为空"}), 400

        # 1. TCP 连接测试
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(5)
            result = sock.connect_ex((ip, int(port)))
            sock.close()
            if result != 0:
                return jsonify({
                    "status": "error",
                    "reachable": False,
                    "tcp_test": "fail",
                    "rtsp_open": False,
                    "message": f"无法连接到 {ip}:{port}，端口未开放或设备不可达",
                })
        except socket.timeout:
            return jsonify({
                "status": "error",
                "reachable": False,
                "tcp_test": "timeout",
                "rtsp_open": False,
                "message": f"连接超时，无法访问 {ip}:{port}",
            })
        except Exception as e:
            return jsonify({
                "status": "error",
                "reachable": False,
                "tcp_test": "error",
                "rtsp_open": False,
                "message": f"TCP 连接失败: {e}",
            })

        # 2. 与拉流相同的候选 URL，真正用 OpenCV 读一帧
        from utils.rtsp_urls import build_rtsp_url_candidates, try_open_rtsp, mask_rtsp_url

        if not preferred_url:
            preferred_url = (
                f"rtsp://{account}:{password}@{ip}:{port}/stream{channel}/{stream_type}"
                if account else ""
            )

        urls = build_rtsp_url_candidates(
            ip=ip,
            port=port,
            account=account,
            password=password,
            channel=channel,
            stream_type=stream_type,
            preferred_url=preferred_url or None,
        )
        ok, cap, info = try_open_rtsp(urls, read_attempts=3, per_url_log=True)
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass

        if ok:
            return jsonify({
                "status": "ok",
                "reachable": True,
                "tcp_test": "ok",
                "rtsp_open": True,
                "width": info.get("width"),
                "height": info.get("height"),
                "fps": info.get("fps"),
                "working_url": mask_rtsp_url(info.get("url") or ""),
                "tried": info.get("tried"),
                "message": (
                    f"RTSP 拉流探测成功 {info.get('width')}x{info.get('height')}，"
                    f"可用地址: {mask_rtsp_url(info.get('url') or '')}"
                ),
            })

        return jsonify({
            "status": "error",
            "reachable": True,
            "tcp_test": "ok",
            "rtsp_open": False,
            "tried": info.get("tried"),
            "message": (
                f"端口 {ip}:{port} 可达，但无法打开视频流（已试 {info.get('tried')} 个地址）。"
                f"请核对通道号/主子码流路径与账号密码。详情: {info.get('error') or '读帧失败'}"
            ),
        })
