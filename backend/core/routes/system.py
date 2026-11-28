"""系统监控路由"""
import time
from datetime import datetime, timezone, timedelta

import psutil
from flask import jsonify, request

from engines import is_inference_available, refresh_inference_flags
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
        """综合健康：推理依赖 / MySQL / 磁盘 / 并发配置。"""
        from services.exchange_store import load_exchange_config

        cfg = load_exchange_config()
        warn_pct = float(cfg.get("outputsDiskWarnPercent") or 85)
        disk = psutil.disk_usage("/")
        flags = refresh_inference_flags()
        platform = str(flags.get("platform") or "")
        infer_ok = bool(flags.get("inference_available"))
        cuda_ok = bool(flags.get("cuda_available"))
        rknn_ok = bool(flags.get("rknn_available"))
        cuda_name = ""
        if platform == "gpu" and cuda_ok:
            try:
                import torch
                cuda_name = torch.cuda.get_device_name(0) if torch.cuda.is_available() else ""
            except Exception:
                pass
        mysql_info = {"ok": False, "message": "未检查"}
        try:
            from services.heiyan_db import ping_mysql
            mysql_info = ping_mysql()
        except Exception as exc:
            mysql_info = {"ok": False, "message": str(exc)}
        disk_warn = float(disk.percent) >= warn_pct
        # 与历史单平台行为对齐：
        # - GPU：推理可用 + CUDA（原 health 要求 cuda_ok）
        # - RK3588：推理可用即可（不要求 CUDA）
        if platform == "gpu":
            accel_ok = bool(cuda_ok)
        elif platform == "rk3588":
            accel_ok = bool(rknn_ok or infer_ok)
        else:
            accel_ok = False
        ok = (
            is_inference_available(refresh=False)
            and accel_ok
            and bool(mysql_info.get("ok"))
            and not disk_warn
        )
        return jsonify({
            "status": "ok" if ok else "degraded",
            "data": {
                "ok": ok,
                "inference": {
                    "backend": flags.get("inference_backend"),
                    "available": infer_ok,
                    "platform": platform or None,
                    "cuda": cuda_ok,
                    "rknn": rknn_ok,
                    "device": cuda_name,
                    "maxInferConcurrent": int(cfg.get("maxInferConcurrent") or 1),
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

    @app.route("/api/system/platform", methods=["GET"])
    def get_platform():
        """当前运行平台（gpu | rk3588）及是否可切换。"""
        from services.platform_mode import public_platform_status

        return jsonify({"status": "ok", "data": public_platform_status()})

    @app.route("/api/system/platform", methods=["PUT", "POST"])
    def put_platform():
        """设置运行平台。首次未配置可匿名写入；之后须管理员且非 busy。"""
        from services.platform_mode import (
            is_configured,
            public_platform_status,
            set_platform,
        )
        from routes.auth import require_admin

        data = request.get_json(silent=True) or {}
        platform = str(data.get("platform") or "").strip().lower()
        if platform not in ("gpu", "rk3588"):
            return jsonify({"status": "error", "message": "platform 必须是 gpu 或 rk3588"}), 400

        already = is_configured()
        if already:
            ok, err = require_admin()
            if not ok:
                return err

        try:
            set_platform(platform, force=False)
        except RuntimeError as exc:
            return jsonify({
                "status": "error",
                "message": str(exc),
                "data": public_platform_status(),
            }), 409
        except ValueError as exc:
            return jsonify({"status": "error", "message": str(exc)}), 400

        # 切换后刷新推理可用性探测
        try:
            from engines.inference_engine import refresh_inference_flags

            refresh_inference_flags()
        except Exception:
            pass

        return jsonify({
            "status": "ok",
            "message": f"已切换到 {platform}",
            "data": public_platform_status(),
        })

    @app.route("/api/system/env", methods=["GET"])
    def system_env():
        """返回当前运行环境信息：推理引擎、编解码器、平台。"""
        from services.platform_mode import get_platform, public_platform_status
        from engines.inference_engine import refresh_inference_flags

        flags = refresh_inference_flags()
        platform = flags.get("platform") or get_platform()
        env_info = {
            "platform": platform,
            "platformStatus": public_platform_status(),
            "inference_backend": flags.get("inference_backend") or INFERENCE_BACKEND,
            "inference_available": bool(flags.get("inference_available")),
            "rknn_available": bool(flags.get("rknn_available")),
            "cuda_available": bool(flags.get("cuda_available")),
            "deployment": platform or "unset",
            "compute": {},
        }
        try:
            from utils.ffmpeg_utils import is_nvenc_available, is_cuvid_available
            env_info["nvenc_available"] = bool(is_nvenc_available())
            env_info["cuvid_available"] = bool(is_cuvid_available())
        except Exception:
            env_info["nvenc_available"] = False
            env_info["cuvid_available"] = False
        try:
            from services.compute_affinity import describe_compute_plan
            from config import get_runtime_compute_settings

            settings = get_runtime_compute_settings()
            env_info["compute"] = {
                **describe_compute_plan("smoke_camera"),
                "video_plan": describe_compute_plan("smoke_video"),
                "rknn_load_mode": settings.get("RKNN_LOAD_MODE"),
                "cv2_num_threads": settings.get("CV2_NUM_THREADS"),
                "cpu_blas_threads": settings.get("CPU_BLAS_THREADS"),
            }
        except Exception as exc:
            env_info["compute"] = {"error": str(exc)}
        return jsonify(env_info)
