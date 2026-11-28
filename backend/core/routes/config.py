"""配置管理路由"""
from flask import request, jsonify

from config import (
    DEFAULT_MODEL, MODEL_DIR, find_model, list_available_models,
    save_config_to_file, CONFIG_FILE,
)
from engines import create_engine, INFERENCE_BACKEND
from services.state import yolo_config
from services.line_store import get_line_yolo, normalize_line, save_line_yolo
from services.frame_quality import (
    load_quality_config, save_quality_config, get_quality_config_defaults,
)
from services.station_config import (
    load_station_config, save_station_config, get_station_defaults,
)


def register_config_routes(app):
    """注册配置管理路由"""

    def _yolo_view(source):
        config_data = dict(source)
        config_data.setdefault("stream_fps", DEFAULT_MODEL.get("stream_fps", 25))
        config_data.setdefault("default_nvr_id", DEFAULT_MODEL.get("default_nvr_id"))
        config_data.setdefault("fps", DEFAULT_MODEL.get("fps", 10))
        config_data["available_models"] = list_available_models()
        config_data["model_dir"] = MODEL_DIR
        return config_data

    @app.route("/api/config/yolo", methods=["GET"])
    def get_yolo_config():
        line = normalize_line(request.args.get("line"))
        source = get_line_yolo(line) if line else yolo_config
        data = _yolo_view(source)
        if line:
            data["line"] = line
        return jsonify({"status": "ok", "data": data})

    @app.route("/api/config/yolo", methods=["POST"])
    def save_yolo_config():
        global yolo_config
        data = request.get_json(silent=True)
        if not data:
            return jsonify({"status": "error", "message": "无效的配置数据"}), 400
        line = normalize_line(request.args.get("line") or data.get("line"))
        if line:
            saved = save_line_yolo(line, data)
            view = _yolo_view(saved)
            view["line"] = line
            return jsonify({"status": "ok", "data": view, "saved_to": f"line_profiles.json#{line}"})
        yolo_config.update(data)
        save_config_to_file(yolo_config)
        return jsonify({"status": "ok", "data": yolo_config, "saved_to": CONFIG_FILE})

    @app.route("/api/config/quality", methods=["GET"])
    def get_quality_config_api():
        """读取画质/可判读阈值（来自 quality_config.json）。"""
        cfg = load_quality_config(force=True)
        return jsonify({
            "status": "ok",
            "data": cfg,
            "defaults": get_quality_config_defaults(),
        })

    @app.route("/api/config/quality", methods=["POST"])
    def save_quality_config_api():
        """保存画质/可判读阈值，写入 quality_config.json 并刷新缓存。"""
        data = request.get_json(silent=True)
        if not data:
            return jsonify({"status": "error", "message": "无效的画质配置"}), 400
        try:
            saved = save_quality_config(data)
        except Exception as exc:
            return jsonify({"status": "error", "message": f"保存失败: {exc}"}), 500
        return jsonify({
            "status": "ok",
            "data": saved,
            "saved_to": "quality_config.json",
            "message": "画质阈值已保存，下次检测任务生效",
        })

    @app.route("/api/config/features", methods=["GET"])
    def get_runtime_features():
        """页面可读的运行参数（无需管理员）：并行路数、检测模式等。"""
        from services.exchange_store import load_exchange_config, is_plate_recognition_enabled

        cfg = load_exchange_config()
        nvr = dict(cfg.get("nvrPlayback") or {}) if isinstance(cfg.get("nvrPlayback"), dict) else {}
        try:
            from services.platform_mode import get_platform
            plat = get_platform()
        except Exception:
            plat = None
        cap = 6
        try:
            mic = max(1, min(cap, int(cfg.get("maxInferConcurrent") or 3)))
        except (TypeError, ValueError):
            mic = 3
        try:
            from services.line_store import get_active_line_count, get_active_lines
            line_count = int(get_active_line_count())
            active_lines = list(get_active_lines())
        except Exception:
            line_count = mic
            active_lines = [f"{i:02d}" for i in range(1, mic + 1)]
        return jsonify({
            "status": "ok",
            "data": {
                "plateRecognitionEnabled": is_plate_recognition_enabled(),
                "maxInferConcurrent": mic,
                "detectLineCount": line_count,
                "detectLines": active_lines,
                "rknnLoadMode": str(cfg.get("rknnLoadMode") or "single"),
                "platform": plat,
                "detectEnabled": bool(cfg.get("detectEnabled", True)),
                "detectMode": str(cfg.get("detectMode") or "auto"),
                "defaultFxfs": str(cfg.get("defaultFxfs") or "1"),
                "videoJc020Async": bool(cfg.get("videoJc020Async", True)),
                "videoJobWaitSec": int(cfg.get("videoJobWaitSec") or 1800),
                "videoDetectTimeoutSec": int(cfg.get("videoDetectTimeoutSec") or 1200),
                "nvrPlayback": {
                    "maxDurationSec": int(nvr.get("maxDurationSec") or 900),
                    "downloadTimeoutSec": int(nvr.get("downloadTimeoutSec") or 600),
                },
            },
        })

    @app.route("/api/config/features", methods=["POST"])
    def save_runtime_features():
        """保存运行参数白名单（现场可改并行路数等，无需进系统配置全页）。"""
        from services.exchange_store import save_exchange_config, load_exchange_config

        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"status": "error", "message": "请求体须为 JSON 对象"}), 400

        allowed = {
            "maxInferConcurrent",
            "detectEnabled",
            "detectMode",
            "defaultFxfs",
            "plateRecognitionEnabled",
            "videoJc020Async",
            "videoJobWaitSec",
            "videoDetectTimeoutSec",
            "nvrPlayback",
        }
        patch = {k: body[k] for k in allowed if k in body}
        if "rknnLoadMode" in body:
            mode = str(body.get("rknnLoadMode") or "").strip().lower()
            if mode in ("auto", "single", "multi"):
                patch["rknnLoadMode"] = mode
        if not patch:
            return jsonify({"status": "error", "message": "无可保存字段"}), 400
        try:
            save_exchange_config(patch)
            # 复用 GET 视图，保证返回已钳制后的值
            cfg = load_exchange_config()
            nvr = dict(cfg.get("nvrPlayback") or {}) if isinstance(cfg.get("nvrPlayback"), dict) else {}
            cap = 6
            try:
                mic = max(1, min(cap, int(cfg.get("maxInferConcurrent") or 3)))
            except (TypeError, ValueError):
                mic = 3
            try:
                from services.line_store import get_active_line_count, get_active_lines
                line_count = int(get_active_line_count())
                active_lines = list(get_active_lines())
            except Exception:
                line_count = mic
                active_lines = [f"{i:02d}" for i in range(1, mic + 1)]
            return jsonify({
                "status": "ok",
                "message": "已保存",
                "data": {
                    "plateRecognitionEnabled": bool(cfg.get("plateRecognitionEnabled")),
                    "maxInferConcurrent": mic,
                    "detectLineCount": line_count,
                    "detectLines": active_lines,
                    "rknnLoadMode": str(cfg.get("rknnLoadMode") or "single"),
                    "detectEnabled": bool(cfg.get("detectEnabled", True)),
                    "detectMode": str(cfg.get("detectMode") or "auto"),
                    "defaultFxfs": str(cfg.get("defaultFxfs") or "1"),
                    "videoJc020Async": bool(cfg.get("videoJc020Async", True)),
                    "videoJobWaitSec": int(cfg.get("videoJobWaitSec") or 1800),
                    "videoDetectTimeoutSec": int(cfg.get("videoDetectTimeoutSec") or 1200),
                    "nvrPlayback": {
                        "maxDurationSec": int(nvr.get("maxDurationSec") or 900),
                        "downloadTimeoutSec": int(nvr.get("downloadTimeoutSec") or 600),
                    },
                },
            })
        except Exception as exc:
            return jsonify({"status": "error", "message": f"保存失败: {exc}"}), 500

    @app.route("/api/config/station", methods=["GET"])
    def get_station_config_api():
        cfg = load_station_config(force=True)
        return jsonify({
            "status": "ok",
            "data": cfg,
            "defaults": get_station_defaults(),
        })

    @app.route("/api/config/station", methods=["POST"])
    def save_station_config_api():
        data = request.get_json(silent=True)
        if not data:
            return jsonify({"status": "error", "message": "无效的站点配置"}), 400
        try:
            saved = save_station_config(data)
        except Exception as exc:
            return jsonify({"status": "error", "message": f"保存失败: {exc}"}), 500
        return jsonify({
            "status": "ok",
            "data": saved,
            "saved_to": "station_config.json",
            "message": "站点配置已保存，下次创建上报记录生效",
        })

    @app.route("/api/config/yolo/test-load", methods=["POST"])
    def test_load_model():
        data = request.get_json(silent=True) or {}
        model_file = data.get("model_file", "") or yolo_config.get("model_file", "")
        if not model_file:
            return jsonify({"status": "error", "message": "未指定模型文件"}), 400

        full_path = find_model(model_file)
        if not full_path:
            available = list_available_models()
            msg = f"模型文件未找到: {model_file}\n"
            msg += f"模型搜索目录: {MODEL_DIR}\n"
            if available:
                msg += f"可用模型: {', '.join(available)}"
            else:
                msg += "models/ 目录下暂无模型文件（.pt / .onnx / .engine）"
            return jsonify({"status": "error", "message": msg, "available_models": available}), 404

        try:
            engine = create_engine(
                model_path=full_path,
                conf_thresh=yolo_config.get("confidence", 0.3),
                nms_thresh=yolo_config.get("nms_thresh", 0.45),
                npu_role="default",
            )
            model_info = {
                "status": "ok",
                "message": f"模型加载成功: {full_path}",
                "model_path": full_path,
                "mode": INFERENCE_BACKEND.upper(),
                "num_classes": engine.num_classes,
                "class_names": engine.class_names,
                "output_format": engine.output_format,
                "imgsz": engine.imgsz,
                "yolo_version": engine.yolo_version,
                "has_config": bool(engine.model_config),
                "config_file": engine.model_config.get("_config_file", "") if engine.model_config else ""
            }
            engine.release()
            return jsonify(model_info)
        except RuntimeError as e:
            return jsonify({"status": "error", "message": str(e)}), 500
        except Exception as e:
            return jsonify({"status": "error", "message": f"模型加载失败: {str(e)}"}), 500
