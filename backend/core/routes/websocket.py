"""WebSocket 路由"""
import json
from flask import jsonify

from services.state import (
    task_states, config_ws_clients, config_ws_lock
)


def register_websocket_routes(sock):
    """注册 WebSocket 相关路由
    
    Args:
        sock: SockJS 实例
    """

    @sock.route("/ws/detection/<task_id>")
    def detection_ws(ws, task_id):
        task = task_states.get(task_id)
        if not task:
            try:
                ws.send(json.dumps({"type": "error", "data": {"message": "任务不存在"}}))
            except Exception:
                pass
            return

        with task["ws_lock"]:
            if ws not in task["ws_clients"]:
                task["ws_clients"].append(ws)

        try:
            ws.send(json.dumps({
                "type": "connected",
                "data": {"task_id": task_id, "status": task["status"]}
            }))

            while True:
                try:
                    ws.receive(timeout=60)
                except Exception:
                    break
        except Exception:
            pass
        finally:
            task = task_states.get(task_id)
            if task:
                with task["ws_lock"]:
                    if ws in task.get("ws_clients", []):
                        task["ws_clients"].remove(ws)


    @sock.route("/ws/config")
    def config_ws(ws):
        """配置更新WebSocket - 推送NVR配置变更通知"""
        with config_ws_lock:
            if ws not in config_ws_clients:
                config_ws_clients.append(ws)

        try:
            ws.send(json.dumps({"type": "connected", "data": {"message": "配置更新通道已连接"}}))
            while True:
                try:
                    ws.receive(timeout=60)
                except Exception:
                    break
        except Exception:
            pass
        finally:
            with config_ws_lock:
                if ws in config_ws_clients:
                    config_ws_clients.remove(ws)
