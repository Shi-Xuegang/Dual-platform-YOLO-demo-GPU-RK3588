import os
import sys
import argparse

# 必须在导入 cv2 / 打开视频前设置，抑制 FFmpeg H.264 花帧刷屏
# AV_LOG_FATAL=8（比 ERROR=16 更安静）；解码偶发花帧不影响业务
os.environ.setdefault("OPENCV_FFMPEG_LOGLEVEL", "8")
os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")

# 业务包在 core/，配置在 conf/（config 导入时也会注入，此处尽早保证）
_ROOT = os.path.dirname(os.path.realpath(__file__))
for _p in (os.path.join(_ROOT, "core"), _ROOT, os.path.join(_ROOT, "conf")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# CPU 线程上限尽早设置（在大量 import numpy/cv2 之前）
try:
    from services.compute_affinity import apply_cpu_thread_limits
    apply_cpu_thread_limits()
except Exception as _compute_exc:
    print(f"[Compute] 初始化线程限制失败: {_compute_exc}")

from flask import Flask, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException
from flask_cors import CORS
from flask_sock import Sock

from config import (
    BASE_DIR, UPLOAD_DIR, OUTPUT_DIR, MODEL_DIR, CONFIG_FILE,
    SAMPLE_VIDEO_DIR, WORK_UPLOAD_DIR,
    find_model, list_available_models, save_config_to_file,
    format_access_urls, public_base_host,
    DEPLOY_BACKEND_DIR, SERVER_PORT,
)
from engines import INFERENCE_AVAILABLE, INFERENCE_BACKEND
from utils.ffmpeg_utils import FFmpegError, check_ffmpeg_available
from services.state import yolo_config
from routes.api import register_routes


def create_app():
    app = Flask(__name__)
    CORS(app, resources={
        r"/api/*": {
            "origins": "*",
            "methods": ["GET", "POST", "PUT", "DELETE", "OPTIONS"],
            "allow_headers": ["Content-Type", "Range", "Authorization", "X-Auth-Token"],
            "expose_headers": ["Content-Range", "Content-Length", "Accept-Ranges"]
        },
        r"/heiyan/*": {
            "origins": "*",
            "methods": ["GET", "POST", "OPTIONS"],
            "allow_headers": [
                "Content-Type",
                "Authorization",
                "X-Heiyan-Token",
                "X-Api-Token",
            ],
        },
    })
    sock = Sock(app)

    @app.before_request
    def _access_and_log_enter():
        """可选 IP/JWT 防护（对齐车检资源侧）+ 关键写接口进入日志。"""
        from flask import request
        from services.access_guard import access_deny_http_status, check_request_access

        ok, msg = check_request_access(request)
        if not ok:
            path = request.path or ""
            status = access_deny_http_status(msg or "")
            if path.startswith("/heiyan/"):
                return jsonify({"code": status, "data": None, "msg": msg or "禁止访问"}), status
            return jsonify({"status": "error", "message": msg or "禁止访问"}), status

        path = request.path or ""
        if request.method == "POST" and path in (
            "/api/camera/detect/start",
            "/api/camera/detect/stop",
            "/api/detection/start",
            "/api/detection/stop",
            "/api/camera/stream/start",
            "/api/video/upload",
            "/heiyan/smoke/signal",
            "/api/exchange/signal",
        ):
            print(
                f"[API-ENTER] {request.method} {path} from={request.remote_addr}",
                flush=True,
            )

    register_routes(app, sock)

    try:
        from services.heiyan_db import ensure_schema
        ok = ensure_schema()
        if not ok:
            print("[HeiyanDB] 未启用或初始化未成功（业务仍可用，仅无 MySQL 双写）", flush=True)
    except Exception as db_exc:
        print(f"[HeiyanDB] 初始化异常: {db_exc}", flush=True)

    try:
        from services.vehicle_push import start_push_retry_worker
        start_push_retry_worker()
    except Exception as push_exc:
        print(f"[VehiclePush] 自动重试未启动: {push_exc}", flush=True)

    def _is_json_api_path(path: str) -> bool:
        return path.startswith("/api/") or path.startswith("/heiyan/")

    @app.errorhandler(HTTPException)
    def _api_http_error(exc):
        """/api、/heiyan 出错时返回 JSON。默认的 HTML 错误页会被前端当成 JSON 解析失败。"""
        path = request.path or ""
        if _is_json_api_path(path):
            # 车检对接路径沿用文档字段 code/msg
            if path.startswith("/heiyan/"):
                return jsonify({
                    "code": exc.code,
                    "data": None,
                    "msg": exc.description or exc.name,
                }), exc.code
            return jsonify({
                "status": "error",
                "message": exc.description or exc.name,
                "error": exc.name,
            }), exc.code
        return exc.get_response()

    @app.errorhandler(Exception)
    def _api_unexpected_error(exc):
        path = request.path or ""
        if _is_json_api_path(path):
            import traceback
            traceback.print_exc()
            if path.startswith("/heiyan/"):
                return jsonify({
                    "code": 500,
                    "data": None,
                    "msg": str(exc) or "服务器内部错误",
                }), 500
            return jsonify({
                "status": "error",
                "message": str(exc) or "服务器内部错误",
            }), 500
        raise exc

    return app


app = create_app()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="黑烟检测系统后端服务 (GPU / RK3588 二合一)")
    parser.add_argument("--host", default="0.0.0.0", help="监听地址")
    parser.add_argument("--port", type=int, default=SERVER_PORT, help="监听端口")
    parser.add_argument("--static", default="static", help="前端静态文件目录")
    parser.add_argument(
        "--no-boot-install",
        action="store_true",
        help="跳过开机自启注册（systemd 服务内必须带此参数，避免递归安装）",
    )
    parser.add_argument(
        "--install-boot",
        action="store_true",
        help="强制注册用户级开机自启后退出（不启动 Web）",
    )
    parser.add_argument(
        "--install-boot-system",
        action="store_true",
        help="强制注册系统级开机自启后退出（需 root）",
    )
    args = parser.parse_args()

    if args.install_boot or args.install_boot_system:
        from boot_service import install_boot_service
        install_boot_service(
            args.host, args.port, system=bool(args.install_boot_system)
        )
        print(
            f"开机自启已注册。WorkingDirectory={BASE_DIR}\n"
            f"访问: http://{public_base_host()}:{args.port}"
        )
        raise SystemExit(0)

    static_dir = os.path.join(BASE_DIR, args.static)
    if os.path.isdir(static_dir):
        app.static_folder = static_dir
        print(f"  前端静态: {static_dir}")
    else:
        print(f"  [警告] 静态目录不存在: {static_dir}")
        print(f"  请先在前端目录执行: npm run build:prod")

    @app.route("/")
    def index():
        if os.path.isdir(static_dir):
            return send_from_directory(static_dir, "index.html")
        return jsonify({
            "status": "ok",
            "message": "黑烟检测系统后端服务已启动",
            "frontend": "请先构建前端: cd frontend && npm run build:prod"
        })

    @app.route("/<path:path>", methods=["GET", "POST", "PUT", "DELETE"])
    def serve_frontend(path):
        # /api、/heiyan 是后端接口，禁止回退成前端 HTML（否则车检会把页面当成成功响应）
        if path.startswith("api/") or path.startswith("heiyan/"):
            if path.startswith("heiyan/"):
                return jsonify({
                    "code": 404,
                    "data": None,
                    "msg": f"接口未找到: /{path}",
                }), 404
            return jsonify({"status": "error", "message": "API 未找到"}), 404
        file_path = os.path.join(static_dir, path)
        if os.path.isfile(file_path):
            return send_from_directory(static_dir, path)
        if os.path.isdir(static_dir):
            return send_from_directory(static_dir, "index.html")
        return jsonify({"status": "ok", "message": "服务运行中"}), 200


    try:
        from business_log import blog
        blog(
            "app",
            "service.start",
            "后端启动",
            status=f"{args.host}:{args.port}",
            source=INFERENCE_BACKEND,
        )
    except Exception:
        pass

    try:
        from services.platform_mode import get_platform, is_configured
        from engines.inference_engine import refresh_inference_flags
        from config import platform_defaults, refresh_platform_compute_attrs

        refresh_platform_compute_attrs()
        flags = refresh_inference_flags()
        plat = get_platform()
        plat_label = {
            "gpu": "GPU (CUDA/.pt)",
            "rk3588": "RK3588 (NPU/.rknn)",
        }.get(plat or "", "未选择平台")
    except Exception:
        plat = None
        plat_label = "未选择平台"
        flags = {"inference_backend": INFERENCE_BACKEND, "inference_available": INFERENCE_AVAILABLE}

    print("=" * 60)
    print(f"  上海机动车黑烟检测系统 - {plat_label} 后端")
    print("=" * 60)
    print(f"  运行平台: {plat or '未配置（请在前端首次选择）'}")
    print(f"  项目根目录 (BASE_DIR): {BASE_DIR}")
    if os.path.realpath(BASE_DIR) != os.path.realpath(DEPLOY_BACKEND_DIR):
        print(f"  [提示] 推荐部署路径: {DEPLOY_BACKEND_DIR}")
    else:
        print(f"  部署路径: 已匹配 {DEPLOY_BACKEND_DIR}")
    print(f"  样例视频: {SAMPLE_VIDEO_DIR}（仅联调样例，页面上传不写入）")
    print(f"  临时上传: {WORK_UPLOAD_DIR}（页面上传，检测后删除）")
    print(f"  输出目录: {OUTPUT_DIR}")
    print(f"  模型目录 (MODEL_DIR): {MODEL_DIR}")
    print(f"  配置文件: {CONFIG_FILE}")
    print(f"  当前模型配置: {yolo_config.get('model_file', 'N/A')}")
    print(f"  推荐访问: http://{public_base_host()}:{args.port}")

    configured_model = yolo_config.get("model_file", "")
    if configured_model and not find_model(configured_model):
        available = list_available_models()
        if available:
            preferred = None
            if plat == "rk3588":
                preferred = "smoke_yolo26n_1016_rk3588_FLOAT_640.rknn"
            elif plat == "gpu":
                preferred = "smoke_yolo26n_1016.pt"
            fallback = preferred if preferred in available else available[0]
            print(f"  [警告] 配置的模型 '{configured_model}' 不存在，自动切换到 '{fallback}'")
            yolo_config["model_file"] = fallback
            save_config_to_file(yolo_config)
        else:
            print(f"  [警告] 配置的模型 '{configured_model}' 不存在，且 models/ 目录下无可用模型")

    print(f"  可用模型: {list_available_models()}")
    backend_name = str(flags.get("inference_backend") or INFERENCE_BACKEND or "none").upper()
    avail = flags.get("inference_available", INFERENCE_AVAILABLE)
    print(f"  推理引擎: {backend_name} ({'可用' if avail else '不可用'})")

    if plat == "gpu":
        nvenc = cuvid = False
        try:
            from utils.ffmpeg_utils import is_nvenc_available, is_cuvid_available
            nvenc = bool(is_nvenc_available())
            cuvid = bool(is_cuvid_available())
        except Exception:
            pass
        print(f"  视频编码: {'h264_nvenc' if nvenc else 'libx264 (FFmpeg)'}")
        print(f"  视频解码: {'CUVID' if cuvid else 'OpenCV / FFmpeg'}")
    else:
        print("  视频编码: libx264 (FFmpeg)")
        print("  视频解码: OpenCV / FFmpeg")
    print(f"  JPEG 编码: cv2.imencode")
    print(f"  监听网卡: {args.host}:{args.port}（0.0.0.0=本机+局域网同时可访问）")
    print(format_access_urls(args.port))
    print("  WebSocket: 随浏览器当前地址自动连接（localhost 或局域网 IP 均可）")
    print("=" * 60)

    try:
        ffmpeg_binary = check_ffmpeg_available()
        print(f"  FFmpeg: {ffmpeg_binary}")
    except FFmpegError as exc:
        print(f"  [警告] FFmpeg 不可用: {exc}")
        print(f"  [警告] 证据视频生成功能将不可用，但其他功能正常运行")

    if not args.no_boot_install:
        try:
            from boot_service import ensure_boot_service
            ensure_boot_service(args.host, args.port)
        except Exception as boot_exc:
            print(f"  [提示] 开机自启未注册: {boot_exc}")

    # 屏蔽 Werkzeug 开发服务器提示 + 高频轮询访问日志（否则 app.log 暴涨）
    import logging

    # 前端/监视轮询极高频，写进 app.log 无排查价值
    _NOISY_HTTP_MARKERS = (
        "/api/system/monitor",
        "/api/system/clock",
        "/api/batch-offline/status",
        "/api/http-watch/status",
        "/api/http-watch/preview",
        "/api/offline-queue/status",
        "/api/camera/detect/status/",
        "/api/detection/status/",
        "/heiyan/smoke/heartbeat",
    )

    class _QuietWerkzeug(logging.Filter):
        def filter(self, record):
            msg = record.getMessage()
            if "development server" in msg or "production WSGI server" in msg:
                return False
            # 访问日志形如: 192.168.x.x - - [..] "GET /api/... HTTP/1.1" 200 -
            if " HTTP/1." in msg:
                for marker in _NOISY_HTTP_MARKERS:
                    if marker in msg:
                        return False
            return True

    logging.getLogger("werkzeug").addFilter(_QuietWerkzeug())

    app.run(host=args.host, port=args.port, debug=False, threaded=True)
