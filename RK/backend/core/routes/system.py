"""系统监控路由"""
import time
from datetime import datetime, timezone, timedelta

import psutil
from flask import jsonify, request

from engines import INFERENCE_BACKEND, INFERENCE_AVAILABLE
from services.system_monitor import get_system_monitor_data
from services.station_config import load_station_config

# 东八区
_BJ_TZ = timezone(timedelta(hours=8))


def register_system_routes(app):
    """注册系统监控相关路由"""

    @app.route("/api/system/status", methods=["GET"])
    def get_system_status():
        """获取系统状态"""
        cpu_percent = psutil.cpu_percent(interval=0.1)
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage("/")

        return jsonify({
            "status": "ok",
            "data": {
                "cpu": {
                    "percent": cpu_percent,
                    "cores": psutil.cpu_count(),
                },
                "memory": {
                    "total": memory.total,
                    "available": memory.available,
                    "percent": memory.percent,
                    "used": memory.used,
                },
                "disk": {
                    "total": disk.total,
                    "used": disk.used,
                    "free": disk.free,
                    "percent": disk.percent,
                },
            }
        })

    @app.route("/api/system/monitor", methods=["GET"])
    def system_monitor():
        """系统资源实时快照：CPU、内存、NPU、温度、磁盘、网络。"""
        try:
            return jsonify(get_system_monitor_data())
        except Exception as exc:
            return jsonify({"status": "error", "message": f"系统监控异常: {exc}"}), 500

    @app.route("/api/system/clock", methods=["GET"])
    def system_clock():
        """设备时钟与浏览器时间偏差检查。

        可选参数 client_epoch_ms：浏览器 Date.now()，用于计算偏差秒数。
        """
        station = load_station_config()
        warn_sec = int(station.get("clockSkewWarnSec") or 5)
        now = datetime.now(_BJ_TZ)
        server_epoch_ms = int(time.time() * 1000)
        skew_sec = None
        client_raw = request.args.get("client_epoch_ms")
        if client_raw is not None and str(client_raw).strip() != "":
            try:
                client_ms = int(float(client_raw))
                skew_sec = round((server_epoch_ms - client_ms) / 1000.0, 3)
            except (TypeError, ValueError):
                skew_sec = None
        skewed = skew_sec is not None and abs(skew_sec) > warn_sec
        return jsonify({
            "status": "ok",
            "data": {
                "serverTime": now.strftime("%Y-%m-%d %H:%M:%S"),
                "serverEpochMs": server_epoch_ms,
                "timezone": "Asia/Shanghai(+08)",
                "skewSec": skew_sec,
                "warnSec": warn_sec,
                "skewed": skewed,
                "message": (
                    f"设备时间与浏览器相差约 {abs(skew_sec):.1f}s，请核对校时（阈值 {warn_sec}s）"
                    if skewed else "时钟正常"
                ),
            }
        })

    @app.route("/api/system/health", methods=["GET"])
    def system_health():
        """综合健康：NPU / MySQL / 磁盘 / 推理并发配置。"""
        from services.exchange_store import load_exchange_config

        cfg = load_exchange_config()
        warn_pct = float(cfg.get("outputsDiskWarnPercent") or 85)
        disk = psutil.disk_usage("/")
        rknn_ok = False
        device_name = "RK3588 NPU"
        try:
            from engines.inference_engine import RKNN_AVAILABLE
            rknn_ok = bool(RKNN_AVAILABLE)
        except Exception:
            pass
        mysql_info = {"ok": False, "message": "未检查"}
        try:
            from services.heiyan_db import ping_mysql
            mysql_info = ping_mysql()
        except Exception as exc:
            mysql_info = {"ok": False, "message": str(exc)}
        disk_warn = float(disk.percent) >= warn_pct
        ok = bool(INFERENCE_AVAILABLE) and rknn_ok and bool(mysql_info.get("ok")) and not disk_warn
        return jsonify({
            "status": "ok" if ok else "degraded",
            "data": {
                "ok": ok,
                "inference": {
                    "backend": INFERENCE_BACKEND,
                    "available": INFERENCE_AVAILABLE,
                    "rknn": rknn_ok,
                    "cuda": False,
                    "device": device_name if rknn_ok else "",
                    "maxInferConcurrent": int(cfg.get("maxInferConcurrent") or 3),
                    "rknnLoadMode": str(cfg.get("rknnLoadMode") or "single"),
                },
                "mysql": mysql_info,
                "disk": {
                    "total": disk.total,
                    "used": disk.used,
                    "free": disk.free,
                    "percent": disk.percent,
                    "warnPercent": warn_pct,
                    "warn": disk_warn,
                    "outputsMaxSizeMb": cfg.get("outputsMaxSizeMb"),
                    "outputsRetentionDays": cfg.get("outputsRetentionDays"),
                },
            },
        }), (200 if ok else 503)

    @app.route("/api/system/env", methods=["GET"])
    def system_env():
        """返回当前运行环境信息：推理引擎、编解码器、GPU 状态。"""
        env_info = {
            "inference_backend": INFERENCE_BACKEND,
            "inference_available": INFERENCE_AVAILABLE,
            "rknn_available": False,
            "cuda_available": False,
            "deployment": "rk3588",
            "compute": {},
        }
        try:
            from engines.inference_engine import RKNN_AVAILABLE
            env_info["rknn_available"] = bool(RKNN_AVAILABLE)
            env_info["cuda_available"] = False
        except Exception:
            pass
        try:
            from utils.ffmpeg_utils import is_nvenc_available, is_cuvid_available
            env_info["nvenc_available"] = bool(is_nvenc_available())
            env_info["cuvid_available"] = bool(is_cuvid_available())
        except Exception:
            env_info["nvenc_available"] = False
            env_info["cuvid_available"] = False
        try:
            from services.compute_affinity import describe_compute_plan, resolve_rknn_load_mode
            from config import CV2_NUM_THREADS, CPU_BLAS_THREADS
            _mode = resolve_rknn_load_mode()
            env_info["compute"] = {
                **describe_compute_plan("smoke_camera", load_mode=_mode),
                "video_plan": describe_compute_plan("smoke_video", load_mode=_mode),
                "rknn_load_mode": _mode,
                "cv2_num_threads": CV2_NUM_THREADS,
                "cpu_blas_threads": CPU_BLAS_THREADS,
            }
        except Exception as exc:
            env_info["compute"] = {"error": str(exc)}
        return jsonify(env_info)
