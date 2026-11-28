"""摄像头相关路由"""
import os
import time
import uuid
import json
import threading
import traceback
import cv2
import numpy as np
from datetime import datetime
from flask import request, jsonify, Response, send_file

from config import (
    UPLOAD_DIR, MODEL_DIR, find_model,
    RINGELMANN_STABLE_PERCENTILE, RINGELMANN_STABLE_MIN_FRAMES,
)
from engines import (
    is_inference_available, inference_unavailable_hint, RingelmannEngine,
    letterbox, draw_boxes_640, merge_overlapping_boxes, hex_to_bgr,
    crop_letterbox, render_evidence_frame,
)
from services.infer_pool import (
    acquire_infer_slot, release_infer_slot, acquire_engine, release_engine,
)
from engines.ringelmann_engine import summarize_stable_level
from services.state import (
    task_states, task_lock, camera_streams, camera_stream_lock,
    yolo_config, nvr_configs,
)
from services.evidence import (
    SegmentRecorder, select_highest_evidence, select_evidence_near_level,
    replace_highest_task_evidence,
    stop_task_and_wait, release_task_engines,
    build_camera_session_output_dir, cleanup_old_camera_session_dirs,
    clear_task_output, enforce_outputs_disk_quota,
    camera_result_display_name,
)
from services.plate_recognizer import (
    stream_identity_key, PlateOcrWorker, is_clear_plate,
    ocr_backends_available, build_plate_session_dirname,
    start_plate_preview_ocr, stop_plate_preview_ocr,
    bind_detect_task_to_plate_stream, unbind_detect_task_from_plate_stream,
)
from services.report_store import create_report, update_report_plate_by_task
from services.line_store import find_line_nvr, get_line_yolo, normalize_line
from services.event_report_pipeline import run_multi_event_report_pipeline
from services.frame_quality import QualityTracker, apply_smoke_readability_guard
from services.trial_meta import build_algorithm_snapshot
from services.stream_manager import stop_stream_and_cleanup, interruptible_sleep
from utils.ffmpeg_utils import FFmpegError
from services.exchange_store import is_plate_recognition_enabled


def register_camera_routes(app, serve_video_with_range, broadcast_to_ws):
    """注册摄像头相关路由"""

    @app.route("/api/camera/stream/start", methods=["POST"])
    def start_camera_stream():
        """启动摄像头RTSP流捕获 - 支持多种RTSP URL格式和FFmpeg参数"""
        data = request.get_json(silent=True) or {}
        nvr_config_id = data.get("nvr_config_id")
        ip = data.get("ip", "")
        port = data.get("port", 554)
        account = data.get("account", "")
        password = data.get("password", "")
        channel = data.get("channel", 1)
        stream_type = data.get("stream_type", "main")
        # role: smoke=黑烟拉流；plate=车牌（受系统配置「车牌识别」开关控制）
        role = str(data.get("role") or "smoke").strip().lower()
        if role == "plate" and not is_plate_recognition_enabled():
            return jsonify({
                "status": "error",
                "message": "车牌识别功能已关闭；请在系统配置中开启，或以车检信号/手填车牌为准",
            }), 400
        if role not in ("smoke", "plate"):
            role = "smoke"
        line_key = normalize_line(data.get("line") or data.get("jcxbh"))
        infer_cfg = get_line_yolo(line_key) if line_key else yolo_config

        if not ip or not port:
            return jsonify({"status": "error", "message": "无效的摄像头配置"}), 400

        candidate_key = stream_identity_key({
            "ip": ip, "port": port, "channel": channel, "is_local": False
        })
        with camera_stream_lock:
            for sid, existing in camera_streams.items():
                if existing.get("status") in ("stopped", "stopping"):
                    continue
                if stream_identity_key(existing) != candidate_key:
                    continue
                exist_role = existing.get("role") or "smoke"
                if exist_role != role:
                    return jsonify({
                        "status": "error",
                        "message": (
                            f"该摄像头已被「{'黑烟' if exist_role == 'smoke' else '车牌'}」占用，"
                            "请先停止另一侧拉流后再启动"
                        ),
                    }), 409
                # 同角色已在拉流：直接复用，避免二次开 RTSP（多数摄像头只允许 1～2 路）
                if existing.get("status") in ("connected", "streaming", "running", "reconnecting"):
                    ocr_backends = ocr_backends_available()
                    ocr_started = False
                    if role == "plate" and is_plate_recognition_enabled():
                        try:
                            start_plate_preview_ocr(sid)
                            ocr_started = True
                        except Exception:
                            pass
                    return jsonify({
                        "status": "ok",
                        "stream_id": sid,
                        "task_id": existing.get("task_id") or sid,
                        "message": "已复用现有拉流连接",
                        "reused": True,
                        "width": existing.get("width"),
                        "height": existing.get("height"),
                        "fps": existing.get("fps"),
                        "role": exist_role,
                        "plate_ocr_started": ocr_started,
                        "plate_ocr_backends": ocr_backends,
                    })

        # 优先使用请求体 / NVR 配置中已验证过的 rtspUrl
        preferred_url = (data.get("rtspUrl") or data.get("rtsp_url") or "").strip()
        if not preferred_url and nvr_config_id is not None:
            try:
                pools = []
                if line_key:
                    found = find_line_nvr(line_key, nvr_config_id)
                    pools.append([found] if found else [])
                pools.append(nvr_configs)
                for cfg in [item for pool in pools for item in pool]:
                    if cfg.get("id") == nvr_config_id or str(cfg.get("id")) == str(nvr_config_id):
                        preferred_url = (cfg.get("rtspUrl") or cfg.get("rtsp_url") or "").strip()
                        # 若前端未带齐账号密码，用库里的补全
                        if not account:
                            account = cfg.get("account") or account
                        if not password:
                            password = cfg.get("password") or password
                        break
            except Exception:
                pass

        from utils.rtsp_urls import build_rtsp_url_candidates
        rtsp_urls = build_rtsp_url_candidates(
            ip=ip,
            port=port,
            account=account,
            password=password,
            channel=channel,
            stream_type=stream_type,
            preferred_url=preferred_url or None,
        )
        if not rtsp_urls:
            return jsonify({"status": "error", "message": "无法生成 RTSP 地址，请检查摄像头配置"}), 400

        stream_id = str(uuid.uuid4())[:8]
        task_id = str(uuid.uuid4())[:8]
        # 仅拉流不创建 outputs；开始检测时再建日期时间子目录
        output_dir = ""

        with camera_stream_lock:
            camera_streams[stream_id] = {
                "rtsp_url": rtsp_urls[0],
                "output_dir": output_dir,
                "task_id": task_id,
                "status": "connecting",
                "frame_writer": None,
                "frame_count": 0,
                "cap": None,
                "latest_frame": None,
                "fps": 25,
                "target_fps": max(1, int((infer_cfg or yolo_config).get("stream_fps") or 25)),
                "line": line_key,
                "width": 640,
                "height": 480,
                "reconnect_thread": None,
                "stream_id": stream_id,
                "channel": channel,
                "stream_type": stream_type,
                "ip": ip,
                "port": port,
                "account": account,
                "password": password,
                "rtsp_urls": rtsp_urls,
                "nvr_config_id": nvr_config_id,
                "role": role,
            }

        # 使用列表作为线程间通信的容器
        connect_result = [{"success": False, "cap": None, "fps": 25, "width": 640, "height": 480, "url": "", "error": ""}]

        def connect_stream():
            from utils.rtsp_urls import try_open_rtsp
            ok, cap, info = try_open_rtsp(rtsp_urls, read_attempts=3, per_url_log=True)
            connect_result[0]["success"] = ok
            connect_result[0]["cap"] = cap
            connect_result[0]["fps"] = info.get("fps") or 25
            connect_result[0]["width"] = info.get("width") or 640
            connect_result[0]["height"] = info.get("height") or 480
            connect_result[0]["url"] = info.get("url") or ""
            connect_result[0]["error"] = info.get("error") or ""

        connect_thread = threading.Thread(target=connect_stream, daemon=True)
        connect_thread.start()
        # 候选较多时放宽总超时
        connect_thread.join(timeout=max(45, 6 * min(12, len(rtsp_urls))))

        if connect_thread.is_alive():
            print(f"[Camera] RTSP连接超时")
            with camera_stream_lock:
                camera_streams.pop(stream_id, None)
            return jsonify({"status": "error", "message": "摄像头连接超时，请检查网络或配置"}), 500

        result = connect_result[0]
        if not result["success"] or result["cap"] is None:
            with camera_stream_lock:
                camera_streams.pop(stream_id, None)
            from utils.rtsp_urls import mask_rtsp_url
            hint = preferred_url or (rtsp_urls[0] if rtsp_urls else "")
            return jsonify({
                "status": "error",
                "message": (
                    "摄像头连接失败：端口可能可达，但无法打开视频流。"
                    f"请在 NVR 配置页用「测试连接」核对通道/码流路径。"
                    f"优先地址: {mask_rtsp_url(hint)}"
                    + (f"；{result.get('error')}" if result.get("error") else "")
                ),
            }), 500

        with camera_stream_lock:
            camera_streams[stream_id]["cap"] = result["cap"]
            source_fps = result["fps"] or 25
            target_fps = max(1, int((infer_cfg or yolo_config).get("stream_fps") or 25))
            camera_streams[stream_id]["source_fps"] = source_fps
            camera_streams[stream_id]["target_fps"] = target_fps
            # 对外/检测侧使用目标拉流帧率
            camera_streams[stream_id]["fps"] = target_fps
            camera_streams[stream_id]["width"] = result["width"]
            camera_streams[stream_id]["height"] = result["height"]
            camera_streams[stream_id]["status"] = "connected"

        fps = target_fps
        w = result["width"]
        h = result["height"]
        # 预览拉流不落盘，避免未检测就创建 outputs 目录
        with camera_stream_lock:
            camera_streams[stream_id]["frame_writer"] = None
            camera_streams[stream_id]["output_video_path"] = None

        def stream_thread():
            try:
                frame_idx = 0
                cap = camera_streams[stream_id]["cap"]
                writer = camera_streams[stream_id]["frame_writer"]
                last_emit_at = 0.0

                while True:
                    with camera_stream_lock:
                        stream_data = camera_streams.get(stream_id)
                        if not stream_data:
                            break
                        status = stream_data.get("status", "")
                        if status == "stopping" or status == "stopped":
                            break
                        cap = stream_data.get("cap")
                        writer = stream_data.get("frame_writer")
                        target_fps_loop = max(1, int(stream_data.get("target_fps") or yolo_config.get("stream_fps") or 25))
                        if cap is None:
                            break

                    # 使用grab+retrieve替代read，减少FFmpeg阻塞
                    try:
                        grabbed = cap.grab()
                    except Exception:
                        grabbed = False

                    if not grabbed:
                        # grab失败，尝试完整read
                        try:
                            ret, frame = cap.read()
                        except Exception:
                            ret, frame = False, None
                        if not ret:
                            print(f"[Camera] 读取帧失败，尝试重连...")
                            with camera_stream_lock:
                                if stream_id in camera_streams:
                                    if camera_streams[stream_id].get("status") == "stopping":
                                        break
                                    camera_streams[stream_id]["status"] = "reconnecting"

                            try:
                                cap.release()
                            except Exception:
                                pass

                            rtsp_urls = camera_streams[stream_id].get("rtsp_urls", [])
                            reconnected = False
                            for url in rtsp_urls:
                                try:
                                    with camera_stream_lock:
                                        if stream_id not in camera_streams or camera_streams[stream_id].get("status") == "stopping":
                                            break
                                    new_cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG)
                                    if new_cap is None or not new_cap.isOpened():
                                        continue
                                    if hasattr(new_cap, 'set'):
                                        new_cap.set(cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 5000)
                                        new_cap.set(cv2.CAP_PROP_READ_TIMEOUT_MSEC, 3000)
                                        new_cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                                    ret_test, test_frame = new_cap.read()
                                    if ret_test and test_frame is not None:
                                        with camera_stream_lock:
                                            camera_streams[stream_id]["cap"] = new_cap
                                            camera_streams[stream_id]["status"] = "connected"
                                            camera_streams[stream_id]["source_fps"] = new_cap.get(cv2.CAP_PROP_FPS) or 25
                                            camera_streams[stream_id]["width"] = int(new_cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or 640
                                            camera_streams[stream_id]["height"] = int(new_cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or 480
                                        cap = new_cap
                                        reconnected = True
                                        print(f"[Camera] 重连成功")
                                        break
                                    else:
                                        try:
                                            new_cap.release()
                                        except Exception:
                                            pass
                                except Exception as e:
                                    print(f"[Camera] 重连尝试失败: {e}")
                                    if 'new_cap' in dir() and new_cap:
                                        try:
                                            new_cap.release()
                                        except Exception:
                                            pass

                            if not reconnected:
                                print(f"[Camera] 重连失败，等待后重试...")
                                if not interruptible_sleep(stream_id, 3.0):
                                    break
                                continue
                            continue
                    else:
                        # grab成功，用retrieve解码
                        try:
                            ret, frame = cap.retrieve()
                        except Exception:
                            ret, frame = False, None
                        if not ret:
                            continue

                    # 按目标拉流帧率节流：始终读流清缓冲，仅按 target_fps 更新 latest_frame
                    now = time.time()
                    frame_interval = 1.0 / max(1, target_fps_loop)
                    if last_emit_at > 0 and (now - last_emit_at) < frame_interval:
                        continue
                    last_emit_at = now

                    with camera_stream_lock:
                        if stream_id not in camera_streams:
                            break
                        camera_streams[stream_id]["frame_count"] = frame_idx
                        camera_streams[stream_id]["target_fps"] = target_fps_loop
                        camera_streams[stream_id]["fps"] = target_fps_loop
                        if frame is not None and frame.size > 0:
                            camera_streams[stream_id]["latest_frame"] = frame.copy()

                    if writer and writer.isOpened():
                        writer.write(frame)

                    frame_idx += 1

            except Exception as e:
                print(f"[Camera] 流异常: {e}")
            finally:
                with camera_stream_lock:
                    if stream_id in camera_streams:
                        camera_streams[stream_id]["status"] = "stopped"
                        try:
                            if camera_streams[stream_id].get("cap"):
                                camera_streams[stream_id]["cap"].release()
                        except Exception:
                            pass
                        try:
                            if camera_streams[stream_id].get("frame_writer"):
                                camera_streams[stream_id]["frame_writer"].release()
                        except Exception:
                            pass
                        camera_streams[stream_id]["cap"] = None
                        camera_streams[stream_id]["frame_writer"] = None
                        camera_streams[stream_id]["latest_frame"] = None

        t = threading.Thread(target=stream_thread, daemon=True)
        t.start()

        with camera_stream_lock:
            if stream_id in camera_streams:
                camera_streams[stream_id]["thread"] = t

        ocr_started = False
        ocr_backends = ocr_backends_available()
        if role == "plate" and is_plate_recognition_enabled():
            try:
                start_plate_preview_ocr(stream_id)
                ocr_started = True
            except Exception as exc:
                print(f"[Camera] 启动车牌预览 OCR 失败: {exc}")

        fps = camera_streams[stream_id].get("fps", 25)
        w = camera_streams[stream_id].get("width", 640)
        h = camera_streams[stream_id].get("height", 480)

        return jsonify({
            "status": "ok",
            "stream_id": stream_id,
            "task_id": task_id,
            "role": role,
            "message": "摄像头连接成功",
            "fps": fps,
            "width": w,
            "height": h,
            "plate_ocr_started": ocr_started,
            "plate_ocr_backends": ocr_backends,
        })


    @app.route("/api/camera/stream/stop", methods=["POST"])
    def stop_camera_stream():
        """停止摄像头流，并级联停止关联检测，彻底释放 RTSP/本地设备。"""
        data = request.get_json(silent=True) or {}
        stream_id = data.get("stream_id", "")
        if not stream_id:
            return jsonify({"status": "error", "message": "缺少 stream_id"}), 400

        ok, message = stop_stream_and_cleanup(stream_id, also_stop_detect=True)
        if not ok:
            return jsonify({
                "status": "error",
                "error": "摄像头流停止超时",
                "detail": message
            }), 409
        return jsonify({"status": "ok", "message": message})

    @app.route("/api/camera/detect/start", methods=["POST"])
    def start_camera_detect():
        """开始摄像头检测"""
        data = request.get_json(silent=True) or {}
        stream_id = data.get("stream_id", "")
        task_id = data.get("task_id", "")
        plate_stream_id = data.get("plate_stream_id", "") or ""

        # 批量离线默认互斥；车检 source=exchange 可打断并停批量
        try:
            from services.batch_offline import prepare_foreground_start
            src = str(data.get("source") or "").strip()
            if data.get("exchange_slbh"):
                src = src or "exchange"
            block = prepare_foreground_start(source=src)
            if block:
                return jsonify({
                    "status": "error",
                    "error": "批量离线检测占用中",
                    "detail": block,
                    "message": block,
                }), 409
        except Exception as batch_exc:
            print(f"[Camera] 批量互斥检查跳过: {batch_exc}", flush=True)

        with camera_stream_lock:
            stream = camera_streams.get(stream_id)
            plate_stream = camera_streams.get(plate_stream_id) if plate_stream_id else None

        line_key = normalize_line(
            data.get("line") or data.get("jcxbh") or (stream or {}).get("line")
        )
        line_yolo = get_line_yolo(line_key) if line_key else None

        if not stream:
            return jsonify({"status": "error", "message": "摄像头流不存在"}), 400
        if not stream.get("cap"):
            return jsonify({"status": "error", "message": "摄像头流已断开，请重新拉流"}), 400
        if (stream.get("role") or "smoke") == "plate":
            return jsonify({
                "status": "error",
                "message": "当前流为车牌摄像头，请使用黑烟摄像头开始检测"
            }), 400

        if plate_stream_id and not is_plate_recognition_enabled():
            print(
                f"[Camera] 车牌识别已关闭，忽略 plate_stream_id={plate_stream_id}",
                flush=True,
            )
            plate_stream_id = ""
            plate_stream = None
        elif plate_stream_id:
            if not plate_stream:
                return jsonify({"status": "error", "message": "车牌摄像头流不存在"}), 400

        detect_task_id = task_id if task_id else str(uuid.uuid4())[:8]
        # 每次检测先建临时 YYYY-MM-DD_HHMMSS；有车牌后再改名为 YYYY-MM-DD-车牌
        display_name = camera_result_display_name(stream)
        camera_base_dir, output_dir = build_camera_session_output_dir(
            stream, fallback_id=detect_task_id
        )

        with task_lock:
            active_task = next((
                item for item in task_states.values()
                if item.get("stream_id") == stream_id
                and item.get("status") in ("starting", "detecting", "stopping")
                and item.get("thread")
                and item["thread"].is_alive()
            ), None)
        if active_task:
            return jsonify({
                "status": "error",
                "error": "检测正在进行中",
                "detail": "当前摄像头已有检测线程运行，请先结束或重置"
            }), 409

        # 仅做轻量校验（不扫盘、不加载模型），保证 HTTP 快速返回，避免「开始检测」一直转圈
        model_file = (line_yolo or yolo_config).get("model_file", "")
        full_model_path = find_model(model_file)
        if not full_model_path:
            return jsonify({
                "status": "error",
                "error": "摄像头检测启动失败",
                "detail": f"模型文件未找到: {model_file}，请确认模型位于 {MODEL_DIR}"
            }), 500
        if not is_inference_available():
            return jsonify({
                "status": "error",
                "error": "摄像头检测启动失败",
                "detail": inference_unavailable_hint(),
            }), 500

        # 先登记任务，再做磁盘清理：这样重置时不会出现「任务不存在」
        stream_fps = stream.get("fps", 25) or 25
        with task_lock:
            task_states[detect_task_id] = {
                "status": "starting",
                "stream_id": stream_id,
                "plate_stream_id": plate_stream_id or "",
                "output_dir": output_dir,
                "detection_result": None,
                "evidence_frames": [],
                "ringelmann_samples": [],
                "clip_video_path": None,
                "evidence_clip_path": None,
                "statistics": {},
                "progress": 0,
                "smoke_frame_count": 0,
                "smoke_clips": [],
                "fps": stream_fps,
                "video_name": display_name,
                "plate": "",
                "plate_color": "",
                "plate_source": "",
                "plate_time": "",
                "ws_clients": [],
                "ws_lock": threading.Lock(),
                "stop_event": threading.Event(),
                "reset_requested": False,
                "thread": None,
                "engine": None,
                "ringelmann_engine": None,
                "segment_recorder": None,
                "plate_ocr_worker": None,
                "model_loading": True,
                "jcxbh": line_key,
                "line_yolo": line_yolo or {},
            }

        # 初始化切片录制器（用于生成15s证据视频）
        segments_dir = os.path.join(output_dir, "segments")
        segment_recorder = SegmentRecorder(
            segments_dir=segments_dir,
            fps=stream_fps,
            frame_size=(640, 480)
        )
        with task_lock:
            if detect_task_id in task_states:
                task_states[detect_task_id]["segment_recorder"] = segment_recorder

        plate_ocr_worker = None
        if is_plate_recognition_enabled() and plate_stream_id:
            def _on_plate_recognized(info):
                try:
                    broadcast_to_ws(detect_task_id, {
                        "type": "plate_recognized",
                        "data": info or {},
                    })
                except Exception:
                    pass
                try:
                    from config import BASE_DIR
                    data_dir = os.path.join(BASE_DIR, "data")
                    os.makedirs(data_dir, exist_ok=True)
                    plate_path = os.path.join(data_dir, "plate_camera.json")
                    with open(plate_path, "w", encoding="utf-8") as f:
                        json.dump({
                            "plate": (info or {}).get("plate", ""),
                            "plateColor": (info or {}).get("plateColor", ""),
                            "updatedAt": datetime.now().isoformat(),
                            "source": (info or {}).get("source", "ocr_rtsp"),
                        }, f, ensure_ascii=False, indent=2)
                except Exception as exc:
                    print(f"[Plate] 写入 plate_camera.json 失败: {exc}")

            # 优先复用车牌流上已启动的预览 OCR，避免双开占 CPU
            reused = bind_detect_task_to_plate_stream(plate_stream_id, detect_task_id)
            if reused:
                print(
                    f"[Camera Detect] 复用车牌预览 OCR: plate_stream={plate_stream_id}, "
                    f"backends={ocr_backends_available() or ['无']}"
                )
            else:
                plate_ocr_worker = PlateOcrWorker(
                    plate_stream_id=plate_stream_id,
                    task_id=detect_task_id,
                    on_plate=_on_plate_recognized,
                )
                with task_lock:
                    if detect_task_id in task_states:
                        task_states[detect_task_id]["plate_ocr_worker"] = plate_ocr_worker
                plate_ocr_worker.start()
                print(
                    f"[Camera Detect] 已启动车牌 OCR: plate_stream={plate_stream_id}, "
                    f"backends={ocr_backends_available() or ['无']}"
                )
            # 预览复用时也挂上回调（通过替换 worker.on_plate）
            if reused:
                with camera_stream_lock:
                    w = (camera_streams.get(plate_stream_id) or {}).get("plate_ocr_worker")
                if w is not None:
                    prev_cb = w.on_plate

                    def _combined(info):
                        if prev_cb:
                            try:
                                prev_cb(info)
                            except Exception:
                                pass
                        _on_plate_recognized(info)

                    w.on_plate = _combined
                with task_lock:
                    if detect_task_id in task_states:
                        task_states[detect_task_id]["plate_ocr_worker"] = (
                            camera_streams.get(plate_stream_id) or {}
                        ).get("plate_ocr_worker")

        # 启动检测线程：磁盘清理 + 模型加载 + 推理均在线程内，HTTP 立即返回
        def camera_detect_worker():
            nonlocal output_dir, segment_recorder
            engine = None
            out = None
            got_infer_slot = False
            yc = line_yolo if isinstance(line_yolo, dict) and line_yolo else yolo_config
            conf_thresh = float(yc.get("confidence", 0.3) or 0.3)
            nms_thresh = float(yc.get("nms_thresh", 0.45) or 0.45)
            try:
                try:
                    from services.compute_affinity import bind_detect_thread
                    bind_detect_thread("摄像头检测")
                except Exception as _aff_exc:
                    print(f"[Camera Detect] CPU 亲和性绑定失败: {_aff_exc}", flush=True)
                # 0) 磁盘清理放到线程内，避免堵死「开始检测」HTTP
                try:
                    print(f"[Camera Detect] 准备结果目录: {output_dir}", flush=True)
                    cleanup_old_camera_session_dirs(base_dir=camera_base_dir)
                    clear_task_output(output_dir)
                    # force=False：有巡检间隔，避免每次启动全量扫盘卡死
                    enforce_outputs_disk_quota(protect_dirs=[output_dir], force=False)
                    # clear 会删掉 segments；重建切片录制器
                    os.makedirs(os.path.join(output_dir, "segments"), exist_ok=True)
                    segment_recorder = SegmentRecorder(
                        segments_dir=os.path.join(output_dir, "segments"),
                        fps=stream_fps,
                        frame_size=(640, 480),
                    )
                    print(f"[Camera Detect] 结果目录就绪: {output_dir}", flush=True)
                except Exception as disk_exc:
                    print(f"[Camera Detect] 目录清理警告(继续检测): {disk_exc}", flush=True)

                with task_lock:
                    if detect_task_id in task_states:
                        task_states[detect_task_id]["status"] = "detecting"
                        task_states[detect_task_id]["output_dir"] = output_dir
                        task_states[detect_task_id]["segment_recorder"] = segment_recorder

                # 1) 在工作线程加载模型（并发槽 + 引擎复用），避免阻塞 feed
                print(f"[Camera Detect] 开始加载模型: {full_model_path}", flush=True)
                if not acquire_infer_slot(timeout=600):
                    raise RuntimeError("推理队列繁忙，请稍后重试")
                got_infer_slot = True
                # 与视频/HTTP 共用 pool_0/1/2 分核，避免多线全挤同一核
                engine = acquire_engine(
                    full_model_path,
                    conf_thresh=conf_thresh,
                    nms_thresh=nms_thresh,
                    npu_role=None,
                )
                ringelmann = RingelmannEngine()
                with task_lock:
                    if detect_task_id in task_states:
                        task_states[detect_task_id]["engine"] = engine
                        task_states[detect_task_id]["ringelmann_engine"] = ringelmann
                        task_states[detect_task_id]["model_loading"] = False
                        task_states[detect_task_id]["status"] = "detecting"
                print("[Camera Detect] 模型加载完成，开始检测", flush=True)

                # 2) 统一吃拉流缓存 latest_frame，不再开第二路 RTSP / 共享 cap
                print("[Camera Detect] 使用拉流缓存帧 latest_frame（不开第二路 RTSP）")
                fps = stream.get("fps", 25) or 25
                if fps <= 0:
                    fps = 25

                detected_images_dir = os.path.join(output_dir, "detected_images")
                os.makedirs(detected_images_dir, exist_ok=True)
                clean_frames_dir = os.path.join(output_dir, "clean_frames")
                os.makedirs(clean_frames_dir, exist_ok=True)

                detect_video_path = None
                out = None

                frame_idx = 0
                smoke_frame_count = 0
                # 跨日换目录：记录本次 session 的日历日
                session_day = datetime.now().date()

                box_color_str = yc.get("draw_config", {}).get("box_color", "#FF0000")
                box_color = hex_to_bgr(box_color_str)  # draw_boxes_640 内部强制红框
                line_width = yc.get("draw_config", {}).get("box_line_width", 2)
                class_name = yc.get("draw_config", {}).get("label_name", "黑烟")
                if str(class_name).lower() in ("black_smoke", "smoke"):
                    class_name = "黑烟"

                max_detect_frames = 40  # 滚动预览磁盘上限（少落盘）
                recent_frames = []
                all_smoke_frames = []  # 全量轻量索引，不可截断

                detect_fps_config = yc.get("fps", 10)
                skip_interval = max(1, round(fps / max(1, detect_fps_config)))
                print(f"[Camera Detect] 摄像头帧率: {fps}fps, 检测帧率: {detect_fps_config}fps, 跳过间隔: {skip_interval}")

                consecutive_empty = 0
                max_consecutive_empty = 100  # latest_frame 连续为空才计失败
                no_frame_timeout_sec = 15.0  # 有缓存但长时间无新 frame_id 才退出
                last_frame_id = -1
                last_frame_ok_at = time.time()
                quality_tracker = QualityTracker()

                while True:
                    with task_lock:
                        task_state = task_states.get(detect_task_id, {})
                        stop_event = task_state.get("stop_event")
                        if (
                            (stop_event is not None and stop_event.is_set())
                            or task_state.get("status") in ("stopping", "stopped")
                        ):
                            print("[Camera Detect] 收到停止指令，退出检测循环")
                            break

                    with camera_stream_lock:
                        current_stream = camera_streams.get(stream_id)
                    if not current_stream or current_stream.get("status") == "stopped":
                        print("[Camera Detect] 流已停止，退出检测循环")
                        break

                    # 系统日期跨天后，新建当天保存目录
                    today = datetime.now().date()
                    if today != session_day:
                        try:
                            print(
                                f"[Camera Detect] 跨日换目录: {session_day} -> {today}"
                            )
                            if segment_recorder is not None:
                                try:
                                    segment_recorder._close_writer()
                                except Exception:
                                    pass
                            with task_lock:
                                known_plate = (
                                    task_states.get(detect_task_id, {}).get("plate") or ""
                                )
                            if is_clear_plate(known_plate):
                                # 已有车牌：新的一天用 YYYY-MM-DD-车牌_HHMMSS（冲突加 _序号）
                                _base = camera_base_dir
                                plate_name = build_plate_session_dirname(known_plate)
                                new_output_dir = os.path.join(_base, plate_name)
                                if os.path.exists(new_output_dir):
                                    idx = 1
                                    while os.path.exists(f"{new_output_dir}_{idx}"):
                                        idx += 1
                                    new_output_dir = f"{new_output_dir}_{idx}"
                            else:
                                _base, new_output_dir = build_camera_session_output_dir(
                                    stream, fallback_id=detect_task_id
                                )
                            clear_task_output(new_output_dir)
                            output_dir = new_output_dir
                            detected_images_dir = os.path.join(
                                output_dir, "detected_images"
                            )
                            clean_frames_dir = os.path.join(output_dir, "clean_frames")
                            os.makedirs(detected_images_dir, exist_ok=True)
                            os.makedirs(clean_frames_dir, exist_ok=True)
                            segment_recorder = SegmentRecorder(
                                segments_dir=os.path.join(output_dir, "segments"),
                                fps=fps,
                                frame_size=(640, 480),
                            )
                            with task_lock:
                                if detect_task_id in task_states:
                                    task_states[detect_task_id]["output_dir"] = output_dir
                                    task_states[detect_task_id]["segment_recorder"] = (
                                        segment_recorder
                                    )
                            enforce_outputs_disk_quota(
                                protect_dirs=[output_dir], force=True
                            )
                            session_day = today
                            print(f"[Camera Detect] 跨日新目录: {output_dir}")
                        except Exception as rollover_exc:
                            print(f"[Camera Detect] 跨日换目录失败: {rollover_exc}")
                            traceback.print_exc()
                            # 避免每帧重试刷屏：失败也推进日期标记，下一自然日再试
                            session_day = today

                    # 车牌 OCR 可能已将临时目录改名为 YYYY-MM-DD-车牌，同步本地路径
                    with task_lock:
                        synced_dir = (
                            task_states.get(detect_task_id, {}).get("output_dir") or ""
                        )
                        synced_recorder = task_states.get(
                            detect_task_id, {}
                        ).get("segment_recorder")
                    if (
                        synced_dir
                        and synced_dir != output_dir
                        and os.path.isdir(synced_dir)
                    ):
                        output_dir = synced_dir
                        detected_images_dir = os.path.join(
                            output_dir, "detected_images"
                        )
                        clean_frames_dir = os.path.join(output_dir, "clean_frames")
                        os.makedirs(detected_images_dir, exist_ok=True)
                        os.makedirs(clean_frames_dir, exist_ok=True)
                        if synced_recorder is not None:
                            segment_recorder = synced_recorder

                    # 磁盘配额巡检（有最短间隔，超 5GB 删最旧 80% 会话目录）
                    try:
                        enforce_outputs_disk_quota(protect_dirs=[output_dir])
                    except Exception:
                        pass

                    frame = None
                    with camera_stream_lock:
                        stream_data = camera_streams.get(stream_id)
                        if stream_data:
                            cached_frame = stream_data.get("latest_frame")
                            current_frame_idx = stream_data.get("frame_count", 0)
                        else:
                            cached_frame = None
                            current_frame_idx = 0

                    if cached_frame is not None and current_frame_idx > last_frame_id:
                        frame = cached_frame.copy()
                        last_frame_id = current_frame_idx
                        consecutive_empty = 0
                        last_frame_ok_at = time.time()
                        quality_tracker.maybe_sample(frame, frame_idx=frame_idx)
                    elif cached_frame is None:
                        # 缓存为空：真正异常，累计后退出
                        consecutive_empty += 1
                        if consecutive_empty >= max_consecutive_empty:
                            print(f"[Camera Detect] 连续{consecutive_empty}次 latest_frame 为空，退出检测")
                            break
                        time.sleep(0.03)
                        continue
                    else:
                        # 有缓存但 frame_id 未更新：正常等待，不计入失败
                        if (time.time() - last_frame_ok_at) >= no_frame_timeout_sec:
                            print(
                                f"[Camera Detect] 超过{no_frame_timeout_sec:.0f}s无新缓存帧"
                                f"（last_id={last_frame_id}），退出检测"
                            )
                            break
                        time.sleep(0.03)
                        continue

                    try:
                        frame_640, scale, dx, dy, nw, nh = letterbox(frame, 640)
                    except Exception as e:
                        print(f"[Camera Detect] letterbox异常: {e}")
                        continue

                    try:
                        segment_recorder.write_frame(frame, frame_idx, level=0.0)
                    except Exception:
                        pass

                    if skip_interval > 1 and frame_idx % skip_interval != 0:
                        frame_idx += 1
                        with task_lock:
                            if detect_task_id in task_states:
                                task_states[detect_task_id]["progress"] = frame_idx
                        continue

                    boxes_640 = []
                    scores = []
                    class_ids_640 = []
                    try:
                        if engine:
                            boxes_640, scores, class_ids_640 = engine.infer_frame_640(
                                frame_640,
                                core_idx=engine.next_core_idx() if hasattr(engine, "next_core_idx") else 0,
                            )
                    except Exception as e:
                        print(f"[Camera Detect] 推理异常: {e}")
                        boxes_640, scores, class_ids_640 = [], [], []

                    if boxes_640 and (dx > 0 or dy > 0):
                        try:
                            filtered_boxes = []
                            filtered_scores = []
                            filtered_class_ids = []
                            for (x1, y1, x2, y2), conf, cid in zip(boxes_640, scores, class_ids_640):
                                cx = (x1 + x2) / 2
                                cy = (y1 + y2) / 2
                                valid_x1, valid_y1 = dx, dy
                                valid_x2 = dx + int(frame.shape[1] * scale)
                                valid_y2 = dy + int(frame.shape[0] * scale)
                                if valid_x2 <= valid_x1:
                                    valid_x2 = 640
                                if valid_y2 <= valid_y1:
                                    valid_y2 = 640
                                if valid_x1 <= cx <= valid_x2 and valid_y1 <= cy <= valid_y2:
                                    filtered_boxes.append([x1, y1, x2, y2])
                                    filtered_scores.append(conf)
                                    filtered_class_ids.append(cid)
                            boxes_640 = filtered_boxes
                            scores = filtered_scores
                            class_ids_640 = filtered_class_ids
                        except Exception:
                            pass

                    # 绘制检测框（用于保存的黑烟帧）
                    annotated_640 = frame_640
                    cropped_clean_640 = None
                    mapped_boxes = []
                    if boxes_640:
                        try:
                            boxes_640, scores, class_ids_640 = merge_overlapping_boxes(
                                boxes_640, scores, iou_threshold=0.2, class_ids=class_ids_640)

                            # 先裁掉letterbox灰色边，避免检测框被裁剪
                            cropped_clean_640 = crop_letterbox(frame_640, dx, dy, nw, nh)

                            # 将检测框坐标从640x640 letterbox空间映射到裁剪后的nh x nw空间
                            mapped_boxes = []
                            mapped_scores = []
                            mapped_class_ids = []
                            for (bx1, by1, bx2, by2), conf, cid in zip(boxes_640, scores, class_ids_640):
                                mx1 = max(0, bx1 - dx)
                                my1 = max(0, by1 - dy)
                                mx2 = min(nw, bx2 - dx)
                                my2 = min(nh, by2 - dy)
                                if mx2 > mx1 and my2 > my1:
                                    mapped_boxes.append([mx1, my1, mx2, my2])
                                    mapped_scores.append(conf)
                                    mapped_class_ids.append(cid)

                            # 在裁剪后的帧上绘制检测框
                            if mapped_boxes:
                                annotated_cropped = draw_boxes_640(
                                    cropped_clean_640, mapped_boxes, mapped_scores,
                                    class_name=class_name,
                                    box_color=box_color,
                                    text_color=(255, 255, 255),
                                    bg_color=box_color,
                                    line_width=line_width
                                )
                            else:
                                annotated_cropped = cropped_clean_640
                            scores = mapped_scores
                        except Exception as e:
                            print(f"[Camera Detect] 绘制检测框异常: {e}")
                            annotated_cropped = crop_letterbox(frame_640, dx, dy, nw, nh)
                            cropped_clean_640 = annotated_cropped
                            mapped_boxes = boxes_640
                            mapped_class_ids = class_ids_640
                    
                        smoke_frame_count += 1

                        # 少落盘：仅滚动预览 JPG；林格曼内存计算；segments 全程保留至打包
                        image_filename = f"frame_{frame_idx:06d}.jpg"
                        image_path = os.path.join(detected_images_dir, image_filename)
                        annotated_out = None
                        clean_out = None
                        try:
                            annotated_out = cv2.resize(annotated_cropped, (640, 480))
                            if cropped_clean_640 is not None:
                                clean_out = cv2.resize(cropped_clean_640, (640, 480))
                            success, buf = cv2.imencode(
                                '.jpg', annotated_out, [cv2.IMWRITE_JPEG_QUALITY, 85]
                            )
                            if success:
                                with open(image_path, "wb") as f:
                                    f.write(buf.tobytes())
                        except Exception:
                            pass

                        crop_scale_x = 640 / nw if nw > 0 else 1.0
                        crop_scale_y = 480 / nh if nh > 0 else 1.0
                        scaled_boxes = []
                        for (bx1, by1, bx2, by2) in (mapped_boxes if mapped_boxes else boxes_640):
                            scaled_boxes.append([
                                int(bx1 * crop_scale_x),
                                int(by1 * crop_scale_y),
                                int(bx2 * crop_scale_x),
                                int(by2 * crop_scale_y)
                            ])

                        targets = []
                        for (x1, y1, x2, y2), conf, cid in zip(
                            scaled_boxes, scores, mapped_class_ids
                        ):
                            targets.append({
                                "confidence": round(float(conf), 4),
                                "class_id": int(cid),
                                "class_name": engine.class_names.get(
                                    int(cid), f"cls_{cid}"
                                ),
                                "bbox": {
                                    "x1": x1, "y1": y1, "x2": x2, "y2": y2
                                },
                            })

                        evidence_path_for_index = ""
                        try:
                            ef_img = clean_out if clean_out is not None else annotated_out
                            if scores and ef_img is not None:
                                for target_idx, target in enumerate(targets):
                                    bbox_d = target["bbox"]
                                    bbox = [
                                        bbox_d["x1"], bbox_d["y1"],
                                        bbox_d["x2"], bbox_d["y2"],
                                    ]
                                    level_info = ringelmann.calc_level(ef_img, bbox)
                                    target["ringelmann_level"] = (
                                        level_info.get("ringelmann_level") or 0.0
                                    )
                                    target["ringelmann_detail"] = level_info
                                    segment_recorder.update_segment_level(
                                        frame_idx,
                                        (level_info.get("ringelmann_level") or 0.0),
                                    )
                                    if (
                                        level_info.get("valid_roi")
                                        and (level_info.get("ringelmann_level") or 0) > 0
                                        and not level_info.get("suspect_chassis_shadow")
                                    ):
                                        draw_cfg = yc.get("draw_config", {})
                                        evidence_img = render_evidence_frame(
                                            ef_img, bbox, level_info,
                                            confidence=target.get("confidence", 0.0),
                                            draw_config=draw_cfg,
                                        )
                                        evidence_dir = os.path.join(
                                            output_dir, "evidence_frames"
                                        )
                                        os.makedirs(evidence_dir, exist_ok=True)
                                        ev_filename = (
                                            f"evidence_{frame_idx:06d}_"
                                            f"{target_idx:02d}.jpg"
                                        )
                                        ev_path = os.path.join(evidence_dir, ev_filename)
                                        ev_success, ev_buf = cv2.imencode(
                                            '.jpg', evidence_img,
                                            [cv2.IMWRITE_JPEG_QUALITY, 90],
                                        )
                                        if ev_success:
                                            with open(ev_path, "wb") as evf:
                                                evf.write(ev_buf.tobytes())
                                            evidence_path_for_index = ev_path
                                            ev_data = {
                                                "frame_idx": frame_idx,
                                                "url": (
                                                    f"/api/camera/evidence/"
                                                    f"{detect_task_id}/{ev_filename}"
                                                ),
                                                "save_path": ev_path,
                                                "confidence": target["confidence"],
                                                "ringelmann_level": (
                                                    level_info.get("ringelmann_level")
                                                    or 0.0
                                                ),
                                                "timestamp": frame_idx / max(1, fps),
                                                "bbox": dict(bbox_d),
                                                "frame_w": int(ef_img.shape[1]),
                                                "frame_h": int(ef_img.shape[0]),
                                                "shadow_rejected": int(
                                                    level_info.get("shadow_rejected") or 0
                                                ),
                                                "valid_sample_count": int(
                                                    level_info.get("valid_sample_count") or 0
                                                ),
                                                "suspect_chassis_shadow": bool(
                                                    level_info.get("suspect_chassis_shadow")
                                                ),
                                                "bg_gray": level_info.get("bg_gray"),
                                            }
                                            if replace_highest_task_evidence(
                                                detect_task_id, ev_data
                                            ):
                                                broadcast_to_ws(detect_task_id, {
                                                    "type": "evidence_frame",
                                                    "data": ev_data,
                                                })
                        except Exception as e:
                            print(
                                f"[Camera Detect] 实时等级计算异常 "
                                f"frame={frame_idx}: {e}"
                            )
                            traceback.print_exc()

                        max_level_rt = max(
                            ((t.get("ringelmann_level") or 0) for t in targets),
                            default=0.0,
                        )
                        ts_sec = frame_idx / max(1.0, float(fps or 25))
                        _ref = clean_out if clean_out is not None else annotated_out
                        _fh, _fw = (
                            _ref.shape[:2] if _ref is not None else (480, 640)
                        )
                        all_smoke_frames.append({
                            "frame_idx": frame_idx,
                            "timestamp": ts_sec,
                            "boxes": scaled_boxes,
                            "scores": list(scores or []),
                            "targets": targets,
                            "confidence": (
                                round(float(max(scores)), 4) if scores else 0
                            ),
                            "ringelmann_level": max_level_rt,
                            "image_path": (
                                image_path if os.path.isfile(image_path) else ""
                            ),
                            "evidence_path": evidence_path_for_index,
                            "frame_w": int(_fw),
                            "frame_h": int(_fh),
                        })
                        recent_frames.append({
                            "frame_idx": frame_idx,
                            "image_path": image_path,
                            "boxes": scaled_boxes,
                            "scores": scores,
                            "targets": targets,
                        })

                        try:
                            broadcast_to_ws(detect_task_id, {
                                "type": "frame_detected",
                                "data": {
                                    "frame_idx": frame_idx,
                                    "image_filename": image_filename,
                                    "confidence": (
                                        round(float(max(scores)), 4)
                                        if scores else 0
                                    ),
                                    "targets": targets,
                                },
                            })
                        except Exception:
                            pass

                        with task_lock:
                            if detect_task_id in task_states:
                                clips = task_states[detect_task_id].setdefault(
                                    "smoke_clips", []
                                )
                                clips.append({
                                    "id": f"frame_{frame_idx}",
                                    "frame_idx": frame_idx,
                                    "timestamp": ts_sec,
                                    "confidence": (
                                        round(float(max(scores)), 4)
                                        if scores else 0
                                    ),
                                    "ringelmann_level": max_level_rt,
                                    "frame_url": (
                                        f"/api/camera/frame/"
                                        f"{detect_task_id}/{image_filename}"
                                    ),
                                })
                                if len(clips) > 40:
                                    from services.gallery_sample import (
                                        select_typical_smoke_clips,
                                    )
                                    task_states[detect_task_id]["smoke_clips"] = (
                                        select_typical_smoke_clips(clips)
                                    )

                    # 滚动预览超限：删最旧磁盘文件（索引 all_smoke_frames 不截断）
                    if len(recent_frames) > max_detect_frames:
                        old = recent_frames.pop(0)
                        old_path = old.get("image_path") or ""
                        if old_path and os.path.isfile(old_path):
                            try:
                                os.remove(old_path)
                            except OSError:
                                pass

                    frame_idx += 1

                    # 更新进度（真实已处理帧数，不再封顶 100）
                    with task_lock:
                        if detect_task_id in task_states:
                            task_states[detect_task_id]["progress"] = frame_idx
                            task_states[detect_task_id]["smoke_frame_count"] = smoke_frame_count

                # 停止时：执行林格曼等级判定
                print(f"[Camera Detect] 检测完成: 总帧={frame_idx}, 黑烟帧={smoke_frame_count}")

                with task_lock:
                    reset_requested = task_states.get(
                        detect_task_id, {}
                    ).get("reset_requested", False)
                if reset_requested:
                    # 修复：重置只负责快速退出，禁止继续生成证据、视频和结果文件。
                    print(f"[Camera Detect] 重置任务跳过结果生成: {detect_task_id}")
                    return

                # 准备检测结果：优先复用实时已算好的 targets（含林格曼/暗影标记）
                detections_data = []
                try:
                    for rf in recent_frames:
                        targets = list(rf.get("targets") or [])
                        if not targets:
                            for (x1, y1, x2, y2), conf in zip(
                                rf.get("boxes", []), rf.get("scores", [])
                            ):
                                targets.append({
                                    "confidence": round(float(conf), 4),
                                    "bbox": {
                                        "x1": int(x1),
                                        "y1": int(y1),
                                        "x2": int(x2),
                                        "y2": int(y2),
                                    },
                                })
                        # 证据帧使用干净帧路径（clean_image_path），避免检测框嵌套
                        # 前端显示和clip合成使用 image_path（带检测框标注）
                        orig_image_path = rf.get("image_path", "")
                        clean_path = rf.get("clean_image_path", orig_image_path)
                        detections_data.append({
                            "frame_idx": rf["frame_idx"],
                            "image_filename": os.path.basename(orig_image_path),
                            "image_path": orig_image_path,
                            "clean_image_path": clean_path,
                            "targets": targets,
                        })
                except Exception as e:
                    print(f"[Camera Detect] 准备检测结果异常: {e}")

                # 边检测边计算：等级已在实时检测时存入targets，跳过批量重算
                frames_data = detections_data

                with task_lock:
                    reset_requested = task_states.get(
                        detect_task_id, {}
                    ).get("reset_requested", False)
                if reset_requested:
                    return

                peak_level = 0.0
                level_samples = []
                with task_lock:
                    level_samples = [
                        float(s.get("level") or 0)
                        for s in (
                            task_states.get(detect_task_id, {}).get("ringelmann_samples")
                            or []
                        )
                        if float(s.get("level") or 0) > 0
                    ]
                    evidence_candidates = list(
                        task_states.get(detect_task_id, {}).get("evidence_frames") or []
                    )
                try:
                    for det in frames_data:
                        for t in det.get("targets", []):
                            lv = float(t.get("ringelmann_level") or 0)
                            if lv > 0:
                                level_samples.append(lv)
                            if lv > peak_level:
                                peak_level = lv
                except Exception:
                    pass

                stable_level = summarize_stable_level(
                    level_samples,
                    percentile=RINGELMANN_STABLE_PERCENTILE,
                    min_frames=RINGELMANN_STABLE_MIN_FRAMES,
                )
                max_level = stable_level if stable_level > 0 else peak_level
                print(
                    f"[Camera Detect] 林格曼稳定等级: {max_level} "
                    f"峰值: {peak_level} samples={len(level_samples)}"
                )

                evidence_frames = select_evidence_near_level(
                    evidence_candidates, max_level
                )
                if not evidence_frames and evidence_candidates:
                    evidence_frames = select_highest_evidence(evidence_candidates)
                keep_paths = {
                    ef.get("save_path") for ef in evidence_frames if ef.get("save_path")
                }
                for cand in evidence_candidates:
                    p = cand.get("save_path", "")
                    if p and p not in keep_paths and os.path.isfile(p):
                        try:
                            os.remove(p)
                        except OSError:
                            pass

                print(f"[Camera Detect] 证据帧候选: {len(evidence_candidates)} → 选用 {len(evidence_frames)}")
                for ef in evidence_frames:
                    print(
                        f"  - frame_idx={ef.get('frame_idx')}, "
                        f"level={(ef.get('ringelmann_level') or ef.get('level') or 0)}, "
                        f"save_path={ef.get('save_path', 'N/A')}"
                    )

                # 回退：实时证据帧为空时，批量计算补生成（按稳定等级贴近选取）
                if not evidence_frames and frames_data:
                    print("[Camera Detect] 实时证据帧为空，回退到批量计算")
                    try:
                        frames_data = ringelmann.calc_all_frames(detections_data)
                        level_samples = []
                        peak_level = 0.0
                        for det in frames_data:
                            for t in det.get("targets", []):
                                lv = float(t.get("ringelmann_level") or 0)
                                if lv > 0:
                                    level_samples.append(lv)
                                if lv > peak_level:
                                    peak_level = lv
                        stable_level = summarize_stable_level(
                            level_samples,
                            percentile=RINGELMANN_STABLE_PERCENTILE,
                            min_frames=RINGELMANN_STABLE_MIN_FRAMES,
                        )
                        max_level = stable_level if stable_level > 0 else peak_level
                        evidence_dir = os.path.join(output_dir, "evidence_frames")
                        os.makedirs(evidence_dir, exist_ok=True)
                        evidence_frames = ringelmann.generate_evidence_frames(
                            frames_data,
                            max_level=0.01,
                            top_n=1,
                            output_dir=evidence_dir,
                            draw_config=yc.get("draw_config", {}),
                            target_level=max_level,
                        )
                        evidence_frames = select_evidence_near_level(
                            evidence_frames, max_level
                        ) or select_highest_evidence(evidence_frames)
                        print(
                            f"[Camera Detect] 批量回退生成证据帧: {len(evidence_frames)} 帧, "
                            f"stable={max_level}, peak={peak_level}"
                        )
                    except Exception as e:
                        print(f"[Camera Detect] 批量回退也失败: {e}")
                        traceback.print_exc()

                quality_summary = apply_smoke_readability_guard(
                    quality_tracker.summarize(),
                    smoke_frame_count=smoke_frame_count,
                    ringelmann_max_level=max_level,
                )
                print(
                    f"[Camera Detect] 可判读状态={quality_summary.get('readabilityLabel')} "
                    f"samples={quality_summary.get('sampleCount')} "
                    f"smoke_guard={quality_summary.get('smokeGuardApplied', False)}"
                )

                evidence_best_level = round(float(max_level or 0), 2)
                statistics = {}
                try:
                    statistics = ringelmann.get_statistics(frames_data)
                except Exception:
                    pass

                with task_lock:
                    task_now = task_states.get(detect_task_id, {}) or {}
                    synced_output = task_now.get("output_dir") or output_dir
                    task_plate = task_now.get("plate") or ""
                    task_plate_color = task_now.get("plate_color") or ""
                    readability_for_report = (
                        task_now.get("readability") or quality_summary
                    )
                    if detect_task_id in task_states:
                        task_states[detect_task_id]["evidence_frames"] = evidence_frames
                        task_states[detect_task_id]["evidence_best_level"] = (
                            evidence_best_level
                        )
                        task_states[detect_task_id]["statistics"] = statistics
                        task_states[detect_task_id]["readability"] = quality_summary
                        task_states[detect_task_id]["status"] = "finalizing"
                        task_states[detect_task_id]["progress"] = 96
                        task_states[detect_task_id]["smoke_frame_count"] = (
                            smoke_frame_count
                        )
                        task_states[detect_task_id]["video_name"] = display_name
                output_dir = synced_output
                segments_dir = os.path.join(output_dir, "segments")

                # 多事件一事一报（segments 保留至打包完成，pipeline 内 cleanup）
                clip_url = None
                primary_report_id = None
                report_level = round(float(max_level or 0), 2)
                try:
                    # 关闭当前切片写入器，便于 ffmpeg 读取完整 segment 文件
                    try:
                        segment_recorder._close_writer()
                    except Exception:
                        pass
                    pipe = run_multi_event_report_pipeline(
                        task_id=detect_task_id,
                        detect_method="camera",
                        session_output_dir=output_dir,
                        all_smoke_frames=all_smoke_frames,
                        fps=fps,
                        total_frames=frame_idx,
                        video_name=display_name,
                        source_video="",
                        segments_dir=segments_dir,
                        vlpn=task_plate,
                        vlpn_color=task_plate_color,
                        readability=readability_for_report,
                        model_path=full_model_path,
                        algorithm_snapshot=build_algorithm_snapshot(full_model_path),
                        fallback_level=report_level,
                        fallback_evidence_frames=evidence_frames,
                    )
                    primary_report_id = pipe.get("primary_report_id")
                    if primary_report_id is not None:
                        clip_url = (
                            f"/api/report/file/{primary_report_id}/黑烟典型片段.mp4"
                        )
                        with task_lock:
                            if detect_task_id in task_states:
                                task_states[detect_task_id]["report_id"] = (
                                    primary_report_id
                                )
                                task_states[detect_task_id]["report_ids"] = (
                                    pipe.get("report_ids") or []
                                )
                    print(
                        f"[Report] 摄像头多事件上报完成: task_id={detect_task_id}, "
                        f"events={pipe.get('event_count')}, "
                        f"report_ids={pipe.get('report_ids')}, level={report_level}",
                        flush=True,
                    )
                    with task_lock:
                        late = task_states.get(detect_task_id) or {}
                        late_plate = (late.get("plate") or "").strip()
                        late_color = (late.get("plate_color") or "").strip()
                        force_plate = bool(
                            late.get("skip_platform_upload")
                            or late.get("source_kind")
                            in ("batch_offline", "http_watch")
                            or late.get("plate_source")
                            in ("manual", "batch_offline", "http_watch", "signal", "exchange")
                        )
                    if late_plate and (force_plate or is_clear_plate(late_plate)):
                        if update_report_plate_by_task(
                            detect_task_id, late_plate, late_color
                        ):
                            print(
                                f"[Report] 收尾补写车牌 task={detect_task_id} "
                                f"plate={late_plate}",
                                flush=True,
                            )
                except Exception as e:
                    print(f"[Report] 摄像头多事件上报失败: {e}", flush=True)
                    traceback.print_exc()
                finally:
                    try:
                        segment_recorder.cleanup()
                    except Exception:
                        pass

                max_level = report_level
                with task_lock:
                    if detect_task_id in task_states:
                        task_states[detect_task_id]["clip_video_url"] = clip_url
                        task_states[detect_task_id]["status"] = "completed"
                        task_states[detect_task_id]["progress"] = 100

                broadcast_to_ws(detect_task_id, {
                    "type": "completed",
                    "data": {
                        "ringelmann_level": round(max_level, 2),
                        "evidence_count": len(evidence_frames),
                        "clip_video_url": clip_url,
                        "evidence_best_level": evidence_best_level,
                        "report_id": primary_report_id,
                        "video_name": display_name,
                        "total_frames": frame_idx,
                        "smoke_frames": smoke_frame_count,
                        "readability": quality_summary,
                        "readability_status": quality_summary.get("readabilityStatus"),
                        "readability_label": quality_summary.get("readabilityLabel"),
                    }
                })
                try:
                    from services.exchange_pipeline import on_detect_completed
                    on_detect_completed(detect_task_id)
                except Exception as push_exc:
                    print(f"[Exchange] 摄像头完成后处理失败: {push_exc}", flush=True)

            except Exception as e:
                print(f"[Camera Detect] 异常: {e}")
                traceback.print_exc()
                with task_lock:
                    reset_requested = task_states.get(
                        detect_task_id, {}
                    ).get("reset_requested", False)
                    if detect_task_id in task_states and not reset_requested:
                        task_states[detect_task_id]["status"] = "error"
                if not reset_requested:
                    broadcast_to_ws(detect_task_id, {
                        "type": "error",
                        "data": {"message": str(e)}
                    })
            finally:
                # 解绑预览 OCR；仅停止「专属于本检测任务」的 Worker，保留拉流预览识牌
                try:
                    if plate_stream_id:
                        unbind_detect_task_from_plate_stream(
                            plate_stream_id, detect_task_id
                        )
                    with task_lock:
                        worker = task_states.get(detect_task_id, {}).get(
                            "plate_ocr_worker"
                        )
                        if detect_task_id in task_states:
                            task_states[detect_task_id]["plate_ocr_worker"] = None
                    if (
                        worker is not None
                        and getattr(worker, "task_id", None) == detect_task_id
                    ):
                        worker.stop(timeout=3.0)
                except Exception as exc:
                    print(f"[Camera Detect] 停止车牌OCR异常: {exc}")
                # 确保视频写入器被释放
                if out:
                    try:
                        out.release()
                    except Exception:
                        pass
                    out = None
                # 工作线程退出：模型放回缓存并释放并发槽
                if engine is not None:
                    try:
                        release_engine(
                            engine,
                            model_path=full_model_path,
                            conf_thresh=conf_thresh,
                            nms_thresh=nms_thresh,
                            keep=True,
                        )
                    except Exception as exc:
                        print(f"[Camera Detect] 模型资源释放异常: {exc}")
                if got_infer_slot:
                    release_infer_slot()
                with task_lock:
                    task = task_states.get(detect_task_id)
                    if task:
                        task["engine"] = None
                        task["ringelmann_engine"] = None
                        task["model_loading"] = False
                        task["plate_ocr_worker"] = None
                        if task.get("thread") is threading.current_thread():
                            task["thread"] = None
                print(f"[Camera Detect] 资源清理完成 (task_id={detect_task_id})")

        t = threading.Thread(target=camera_detect_worker, daemon=True)
        with task_lock:
            task_states[detect_task_id]["thread"] = t
        try:
            t.start()
        except Exception as exc:
            release_task_engines(detect_task_id)
            with task_lock:
                task_states[detect_task_id]["status"] = "error"
                task_states[detect_task_id]["thread"] = None
            traceback.print_exc()
            return jsonify({
                "status": "error",
                "error": "摄像头检测启动失败",
                "detail": str(exc)
            }), 500

        return jsonify({
            "status": "ok",
            "task_id": detect_task_id,
            "message": "检测已启动"
        })


    @app.route("/api/camera/detect/stop", methods=["POST"])
    def stop_camera_detect():
        """停止摄像头检测"""
        data = request.get_json(silent=True) or {}
        task_id = data.get("task_id", "")
        reset = bool(data.get("reset", False))

        if not task_id or task_id not in task_states:
            return jsonify({"status": "error", "message": "任务不存在"}), 404

        try:
            ok, message = stop_task_and_wait(task_id, reset=reset)
        except Exception as exc:
            traceback.print_exc()
            return jsonify({
                "status": "error",
                "error": "摄像头检测停止失败",
                "detail": str(exc)
            }), 500

        if not ok:
            return jsonify({
                "status": "error",
                "error": "摄像头检测线程未退出",
                "detail": message
            }), 409

        return jsonify({
            "status": "ok",
            "message": message,
            "reset": reset
        })


    @app.route("/api/camera/detect/status/<task_id>", methods=["GET"])
    def get_camera_detect_status(task_id):
        """获取摄像头检测状态（用于轮询）"""
        if task_id not in task_states:
            return jsonify({"status": "error", "message": "任务不存在"}), 404

        task = task_states[task_id]
        detection_result = task.get("detection_result", {})
        # 接口层：按稳定等级贴近选证据；无稳定值时回退最高等级
        _stable = (
            (detection_result or {}).get("ringelmann_stable_level")
            or (detection_result or {}).get("ringelmann_max_level")
            or task.get("evidence_best_level")
            or 0
        )
        evidence_frames = select_evidence_near_level(
            task.get("evidence_frames", []), _stable
        ) or select_highest_evidence(task.get("evidence_frames", []))
        clip_video_path = task.get("clip_video_path")

        # 生成证据帧URL列表（兼容实时格式和最终格式）
        evidence_frame_urls = []
        for ef in evidence_frames:
            url = ef.get("url", "")
            if not url:
                save_path = ef.get("save_path", "")
                if save_path and os.path.exists(save_path):
                    filename = os.path.basename(save_path)
                    url = f"/api/camera/evidence/{task_id}/{filename}"
            if url:
                evidence_frame_urls.append({
                    "id": ef.get("frame_idx", 0),
                    "url": url,
                    "confidence": ef.get("confidence", 0),
                    "ringelmann_level": (ef.get("ringelmann_level") or ef.get("level") or 0)
                })

        # 生成黑烟帧URL列表（优先使用task中实时更新的smoke_clips）
        smoke_clips = task.get("smoke_clips", [])
        if not smoke_clips and detection_result:
            detections = detection_result.get("detections", [])
            for det in detections:
                frame_idx = det.get("frame_idx", 0)
                targets = det.get("targets", [])
                if targets:
                    max_conf = max((t.get("confidence", 0) for t in targets), default=0)
                    ringelmann_lv = max(((t.get("ringelmann_level") or 0) for t in targets), default=0)
                    img_filename = det.get("image_filename", "")
                    if img_filename:
                        smoke_clips.append({
                            "id": f"frame_{frame_idx}",
                            "frame_idx": frame_idx,
                            "timestamp": frame_idx / max(1, task.get("fps", 25)),
                            "confidence": max_conf,
                            "ringelmann_level": ringelmann_lv,
                            "frame_url": f"/api/camera/frame/{task_id}/{img_filename}"
                        })

        # 黑烟典型片段 URL（兼容旧 evidence_clip 字段）
        clip_video_url = None
        evidence_clip_url = None
        path = task.get("clip_video_path") or task.get("evidence_clip_path") or clip_video_path
        if path and os.path.exists(path):
            clip_video_url = f"/api/camera/clip/{task_id}"
            evidence_clip_url = clip_video_url

        is_running = task.get("status") in ("starting", "detecting", "stopping")

        detection_result_dict = detection_result if isinstance(detection_result, dict) else {}

        # 完成后用稳定等级；进行中用样本分位，避免实时尖峰把界面打成 4 级
        max_level = detection_result_dict.get("ringelmann_max_level", 0)
        peak_level = detection_result_dict.get("ringelmann_peak_level", 0)
        if task.get("status") != "completed":
            live_samples = [
                float(s.get("level") or 0)
                for s in (task.get("ringelmann_samples") or [])
                if float(s.get("level") or 0) > 0
            ]
            if smoke_clips:
                live_samples.extend(
                    float(c.get("ringelmann_level") or 0)
                    for c in smoke_clips
                    if float(c.get("ringelmann_level") or 0) > 0
                )
            if live_samples:
                peak_level = max(live_samples)
                max_level = summarize_stable_level(
                    live_samples,
                    percentile=RINGELMANN_STABLE_PERCENTILE,
                    min_frames=RINGELMANN_STABLE_MIN_FRAMES,
                ) or peak_level

        return jsonify({
            "task_id": task_id,
            "is_running": is_running,
            "status": task.get("status"),
            "total_frames": detection_result_dict.get("total_frames", task.get("progress", 0)),
            "fps": task.get("infer_fps") or task.get("fps", 25),
            "infer_fps": task.get("infer_fps") or task.get("fps", 25),
            "smoke_frames": task.get("smoke_frame_count", 0),
            "smoke_clips": smoke_clips,
            "max_ringelmann_level": max_level,
            "ringelmann_peak_level": peak_level,
            "evidence_frames": evidence_frame_urls,
            "clip_video_url": clip_video_url,
            "evidence_clip_url": evidence_clip_url,
            "evidence_best_level": task.get("evidence_best_level", 0),
            "clip_start": task.get("clip_start_sec", 0),
            "clip_end": task.get("clip_end_sec", 0),
            "clip_duration": task.get("clip_duration_sec", 5.0),
            "progress": task.get("progress", 0),
            "model_loading": bool(task.get("model_loading", False)),
            "plate": task.get("plate") or "",
            "plate_color": task.get("plate_color") or "",
            "plate_source": task.get("plate_source") or "",
            "plate_time": task.get("plate_time") or "",
            "output_dir": task.get("output_dir") or "",
        })


    @app.route("/api/camera/detect/result/<task_id>", methods=["GET"])
    def get_camera_detect_result(task_id):
        """获取摄像头检测最终结果"""
        if task_id not in task_states:
            return jsonify({"status": "error", "message": "任务不存在"}), 404

        task = task_states[task_id]
        if task.get("status") != "completed":
            return jsonify({"status": "error", "message": "任务尚未完成"}), 400

        detection_result = task.get("detection_result") or {}
        _stable = (
            detection_result.get("ringelmann_stable_level")
            or detection_result.get("ringelmann_max_level")
            or task.get("evidence_best_level")
            or 0
        )
        evidence_frames = select_evidence_near_level(
            task.get("evidence_frames", []), _stable
        ) or select_highest_evidence(task.get("evidence_frames", []))
        clip_video_path = task.get("clip_video_path")

        # 生成证据帧URL
        evidence_frame_urls = []
        for ef in evidence_frames:
            save_path = ef.get("save_path", "")
            if save_path and os.path.exists(save_path):
                filename = os.path.basename(save_path)
                frame_idx = ef.get("frame_idx", 0)
                evidence_frame_urls.append({
                    "id": frame_idx,
                    "url": f"/api/camera/evidence/{task_id}/{filename}",
                    "confidence": ef.get("confidence", 0),
                    "ringelmann_level": (ef.get("ringelmann_level") or ef.get("level") or 0)
                })

        # 生成黑烟帧列表（优先使用task中已累积的smoke_clips）
        smoke_clips = task.get("smoke_clips", [])
        if not smoke_clips and detection_result:
            detections = detection_result.get("detections", [])
            for det in detections:
                frame_idx = det.get("frame_idx", 0)
                targets = det.get("targets", [])
                if targets:
                    max_conf = max((t.get("confidence", 0) for t in targets), default=0)
                    ringelmann_lv = max(((t.get("ringelmann_level") or 0) for t in targets), default=0)
                    img_filename = det.get("image_filename", "")
                    if img_filename:
                        smoke_clips.append({
                            "id": f"frame_{frame_idx}",
                            "frame_idx": frame_idx,
                            "timestamp": frame_idx / max(1, task.get("fps", 25)),
                            "confidence": max_conf,
                            "ringelmann_level": ringelmann_lv,
                            "frame_url": f"/api/camera/frame/{task_id}/{img_filename}"
                        })

        # 黑烟典型片段 URL（兼容旧 evidence_clip 字段）
        clip_video_url = None
        evidence_clip_url = None
        path = task.get("clip_video_path") or task.get("evidence_clip_path") or clip_video_path
        if path and os.path.exists(path):
            clip_video_url = f"/api/camera/clip/{task_id}"
            evidence_clip_url = clip_video_url

        return jsonify({
            "task_id": task_id,
            "video_name": task.get("video_name", "camera_stream"),
            "fps": detection_result.get("fps", 25),
            "total_frames": detection_result.get("total_frames", 0),
            "smoke_frames": task.get("smoke_frame_count", 0),
            "max_ringelmann_level": detection_result.get("ringelmann_max_level", 0),
            "evidence_frames": evidence_frame_urls,
            "smoke_clips": smoke_clips,
            "clip_video_url": clip_video_url,
            "evidence_clip_url": evidence_clip_url,
            "evidence_best_level": task.get("evidence_best_level", 0),
            "clip_start": task.get("clip_start_sec", 0),
            "clip_end": task.get("clip_end_sec", 0),
            "clip_duration": task.get("clip_duration_sec", 5.0),
            "statistics": detection_result.get("statistics", {}),
            "detections": detection_result.get("detections", [])
        })


    @app.route("/api/camera/configs/<stream_id>", methods=["GET"])
    def get_camera_stream_info(stream_id):
        """获取摄像头流状态"""
        with camera_stream_lock:
            stream = camera_streams.get(stream_id)
        if stream:
            return jsonify({
                "status": "ok",
                "data": {
                    "status": stream.get("status"),
                    "frame_count": stream.get("frame_count", 0),
                    "fps": stream.get("fps", 25)
                }
            })
        return jsonify({"status": "error", "message": "流不存在"}), 404


    @app.route("/api/camera/feed/<stream_id>", methods=["GET"])
    def camera_feed(stream_id):
        """MJPEG视频流端点 - 用于前端实时显示摄像头画面
    
        注意：此端点仅使用stream线程缓存的latest_frame，
        绝不直接访问cap（避免与流线程的grab/retrieve产生竞争导致段错误）
        """
        def generate():
            frame_delay = 0.04
            consecutive_misses = 0
            while True:
                with camera_stream_lock:
                    stream = camera_streams.get(stream_id)
                    if not stream:
                        break
                    frame = stream.get("latest_frame")
                    status = stream.get("status", "")

                if status == "stopped" or status == "error":
                    break

                # 仅使用缓存帧，不直接访问cap（防止线程竞争导致段错误）
                if frame is not None and frame.size > 0:
                    consecutive_misses = 0
                    try:
                        encode_success, buf = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 75])
                        if encode_success:
                            yield (b'--frame\r\n'
                                   b'Content-Type: image/jpeg\r\n\r\n' + buf.tobytes() + b'\r\n')
                    except Exception:
                        pass
                else:
                    consecutive_misses += 1
                    if consecutive_misses > 100:
                        print(f"[Camera Feed] 连续{consecutive_misses}次无帧数据，可能流已断开")
                        break

                time.sleep(frame_delay)

        return Response(generate(), mimetype='multipart/x-mixed-replace; boundary=frame')


    @app.route("/api/camera/snapshot/<stream_id>", methods=["GET"])
    def get_camera_snapshot(stream_id):
        """获取摄像头当前帧快照
    
        注意：此端点仅使用stream线程缓存的latest_frame，
        绝不直接访问cap（避免与流线程的grab/retrieve产生竞争导致段错误）
        """
        with camera_stream_lock:
            stream = camera_streams.get(stream_id)
    
        if not stream:
            return jsonify({"status": "error", "message": "流不存在"}), 404

        # 仅使用缓存帧，不直接访问cap
        frame = stream.get("latest_frame")
    
        if frame is None or frame.size == 0:
            return jsonify({"status": "error", "message": "暂无可用帧数据，请稍后重试"}), 503

        # 编码为JPEG
        try:
            success, buf = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
            if success:
                return Response(buf.tobytes(), mimetype='image/jpeg')
        except Exception as e:
            print(f"[Camera Snapshot] 帧编码异常: {e}")
        return jsonify({"status": "error", "message": "编码失败"}), 500


    @app.route("/api/camera/frame/<task_id>/<filename>", methods=["GET"])
    def get_camera_frame(task_id, filename):
        """获取检测帧图片"""
        if task_id not in task_states:
            return jsonify({"status": "error", "message": "任务不存在"}), 404

        task = task_states[task_id]
        output_dir = task.get("output_dir", "")
        if not output_dir:
            return jsonify({"status": "error", "message": "目录不存在"}), 404

        image_path = os.path.join(output_dir, "detected_images", filename)
        if not os.path.exists(image_path):
            return jsonify({"status": "error", "message": "文件不存在"}), 404

        return send_file(image_path, mimetype='image/jpeg')


    @app.route("/api/camera/evidence/<task_id>/<frame_id>", methods=["GET"])
    def get_camera_evidence_frame(task_id, frame_id):
        """获取证据帧图片"""
        if task_id not in task_states:
            return jsonify({"status": "error", "message": "任务不存在"}), 404

        task = task_states[task_id]
        output_dir = task.get("output_dir", "")
        if not output_dir:
            return jsonify({"status": "error", "message": "目录不存在"}), 404

        # 优先尝试从evidence_frames目录中查找文件（扁平文件结构）
        evidence_dir = os.path.join(output_dir, "evidence_frames")
        file_path = os.path.join(evidence_dir, frame_id)
        if os.path.isfile(file_path):
            return send_file(file_path, mimetype='image/jpeg')

        # 兼容旧版目录结构: output_dir/evidence_frames/<frame_id>/evidence.jpg
        sub_dir = os.path.join(evidence_dir, frame_id)
        if os.path.isdir(sub_dir):
            for f in os.listdir(sub_dir):
                if f.endswith(('.jpg', '.jpeg', '.png')):
                    return send_file(os.path.join(sub_dir, f), mimetype='image/jpeg')

        # 兜底：在evidence_frames目录中搜索匹配的文件
        if os.path.isdir(evidence_dir):
            for f in os.listdir(evidence_dir):
                if f == frame_id or (frame_id in f and f.endswith(('.jpg', '.jpeg', '.png'))):
                    return send_file(os.path.join(evidence_dir, f), mimetype='image/jpeg')

        return jsonify({"status": "error", "message": "证据帧不存在"}), 404


    @app.route("/api/camera/clip/<task_id>", methods=["GET"])
    def get_camera_clip_video(task_id):
        """获取合成视频片段（与证据视频共用同一文件）"""
        if task_id not in task_states:
            return jsonify({"status": "error", "message": "任务不存在"}), 404

        task = task_states[task_id]
        clip_path = task.get("clip_video_path") or task.get("evidence_clip_path")
        if not clip_path or not os.path.exists(clip_path):
            return jsonify({"status": "error", "message": "视频不存在"}), 404

        return serve_video_with_range(clip_path, mimetype='video/mp4')


    @app.route("/api/camera/evidence-clip/<task_id>", methods=["GET"])
    def get_camera_evidence_clip(task_id):
        """获取15s证据视频（摄像头检测）"""
        if task_id not in task_states:
            return jsonify({"status": "error", "message": "任务不存在"}), 404

        task = task_states[task_id]
        evidence_path = task.get("evidence_clip_path") or task.get("clip_video_path")
        if not evidence_path or not os.path.exists(evidence_path):
            return jsonify({"status": "error", "message": "典型片段不存在"}), 404

        return serve_video_with_range(evidence_path, mimetype='video/mp4')


    @app.route("/api/camera/detect/result-video/<task_id>", methods=["GET"])
    def get_camera_result_video(task_id):
        """获取摄像头检测结果视频（带检测框的完整视频）"""
        if task_id not in task_states:
            return jsonify({"status": "error", "message": "任务不存在"}), 404

        task = task_states[task_id]
        detection_result = task.get("detection_result") or {}
        output_video = detection_result.get("output_video", "")

        if not output_video or not os.path.exists(output_video):
            output_dir = task.get("output_dir", "")
            if output_dir and os.path.isdir(output_dir):
                for f in os.listdir(output_dir):
                    if f.endswith(('.mp4', '.avi', '.mov')) and 'clip' not in f.lower():
                        output_video = os.path.join(output_dir, f)
                        break

        if not output_video or not os.path.exists(output_video):
            return jsonify({"status": "error", "message": "结果视频不存在"}), 404

        return serve_video_with_range(output_video, mimetype='video/mp4')



    @app.route("/api/camera/stream/status/<stream_id>", methods=["GET"])
    def get_camera_stream_status(stream_id):
        """获取摄像头流状态"""
        with camera_stream_lock:
            stream = camera_streams.get(stream_id)

        if not stream:
            return jsonify({"status": "error", "message": "流不存在"}), 404

        return jsonify({
            "status": "ok",
            "data": {
                "stream_id": stream_id,
                "status": stream.get("status"),
                "frame_count": stream.get("frame_count", 0),
                "fps": stream.get("fps", 25),
                "width": stream.get("width"),
                "height": stream.get("height"),
                "role": stream.get("role", "smoke"),
            }
        })


