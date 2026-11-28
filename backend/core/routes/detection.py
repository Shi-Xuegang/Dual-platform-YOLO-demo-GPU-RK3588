"""视频检测路由"""
import os
import re
import time
import uuid
import json
import threading
import traceback
import cv2
import numpy as np
from flask import request, jsonify, send_file, send_from_directory, Response

from config import (
    UPLOAD_DIR, WORK_UPLOAD_DIR, SAMPLE_VIDEO_DIR, OUTPUT_DIR, MODEL_DIR, find_model,
    RINGELMANN_SAMPLE_SIZE, RINGELMANN_MODE, RINGELMANN_FPS,
    RINGELMANN_STABLE_PERCENTILE, RINGELMANN_STABLE_MIN_FRAMES,
    get_server_video_roots, is_allowed_server_video_path,
)
from engines import (
    is_inference_available, inference_unavailable_hint, RingelmannEngine,
    letterbox, draw_boxes_640, merge_overlapping_boxes, hex_to_bgr, crop_letterbox,
    render_evidence_frame,
)
from services.infer_pool import (
    acquire_infer_slot, release_infer_slot, acquire_engine, release_engine,
)
from engines.ringelmann_engine import summarize_stable_level
from services.state import task_states, task_lock, yolo_config
from services.line_store import get_line_yolo, normalize_line
from services.evidence import (
    release_task_engines, stop_task_and_wait,
    clear_task_output, reset_evidence_output,
    build_named_session_output_dir, cleanup_old_session_dirs,
    enforce_outputs_disk_quota, _numeric_value,
    select_highest_evidence, select_evidence_near_level,
    replace_highest_task_evidence,
)
from services.report_store import create_report, update_report_plate_by_task
from services.event_report_pipeline import run_multi_event_report_pipeline
from services.frame_quality import QualityTracker, apply_smoke_readability_guard
from services.trial_meta import build_algorithm_snapshot
from services.plate_recognizer import (
    finalize_video_task_plate_dir, reprefix_path, is_clear_plate,
    extract_plate_from_video, apply_video_ocr_result_to_task,
)
from services.exchange_store import is_plate_recognition_enabled


def discard_uploaded_source(task_id, video_path):
    """事件短片落盘后删除 work_uploads/ 中的临时原视频。

    不删除 uploads/ 样例视频。其它任务仍在用同一文件时不删。
    """
    if not video_path:
        return
    try:
        real = os.path.realpath(video_path)
        work_root = os.path.realpath(WORK_UPLOAD_DIR)
        sample_root = os.path.realpath(SAMPLE_VIDEO_DIR)
        # 样例目录一律保留
        try:
            if os.path.commonpath([sample_root, real]) == sample_root and real != sample_root:
                return
        except ValueError:
            pass
        if os.path.commonpath([work_root, real]) != work_root or real == work_root:
            return
    except ValueError:
        return

    with task_lock:
        busy = False
        for tid, task in task_states.items():
            if tid == task_id or not task:
                continue
            other = task.get("video_path") or ""
            if not other:
                continue
            try:
                same = os.path.realpath(other) == real
            except OSError:
                same = False
            if same and task.get("status") in (
                "pending", "starting", "running", "detecting",
                "paused", "stopping", "finalizing",
            ):
                busy = True
                break
        task = task_states.get(task_id)
        if task and (task.get("video_path") or "") == video_path:
            task["video_path"] = ""
    if busy or not os.path.isfile(real):
        return
    try:
        os.remove(real)
        print(f"[Detection] 已删除上传原视频: {real}", flush=True)
    except OSError as exc:
        print(f"[Detection] 删除上传原视频失败: {exc}", flush=True)


def _stop_other_npu_tasks(except_task_id, timeout=15):
    """视频检测启动前：只停其它「视频」任务，不停摄像头多线任务。

    三条检测线摄像头可并行占用推理槽；视频任务之间仍互斥清场，
    避免同 GPU 上多个视频 worker 抢占。
    """
    with task_lock:
        others = []
        for tid, t in task_states.items():
            if tid == except_task_id or not isinstance(t, dict):
                continue
            # 摄像头任务（有 stream_id）：留给多线并行，不在此清场
            if t.get("stream_id"):
                continue
            # 仅视频文件任务
            if not t.get("video_path"):
                continue
            st = t.get("status")
            busy = (
                t.get("engine") is not None
                or t.get("model_loading")
                or st in ("starting", "running", "detecting", "stopping")
            )
            if busy:
                others.append(tid)
    for tid in others:
        print(f"[Detection] 释放其它视频任务: {tid}")
        try:
            stop_task_and_wait(tid, reset=False, timeout=timeout)
        except Exception as exc:
            print(f"[Detection] 停止任务 {tid} 失败: {exc}")
            try:
                release_task_engines(tid)
            except Exception:
                pass


def build_frames_json(task_id):
    """构建检测帧的 JSON 数据"""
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
    """构建证据帧的 JSON 数据"""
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


def _probe_video_meta(video_path):
    """读取视频 fps / 总帧 / 时长。"""
    cap = cv2.VideoCapture(video_path)
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    duration = total_frames / fps if fps > 0 else 0
    cap.release()
    video_fps = round(fps or 25.0, 2)
    return video_fps, total_frames, round(duration, 2)


def _create_pending_video_task(video_path, display_name):
    """为已有服务器视频文件创建 pending 任务（上传与服务器选片共用）。"""
    task_id = str(uuid.uuid4())[:8]
    video_fps, total_frames, duration = _probe_video_meta(video_path)
    with task_lock:
        task_states[task_id] = {
            "status": "pending",
            "progress": 0,
            "current_frame": 0,
            "total_frames": total_frames,
            "smoke_frame_count": 0,
            "fps": video_fps,
            "video_fps": video_fps,
            "detect_fps": 0,
            "infer_fps": 0,
            "video_path": video_path,
            "video_name": display_name,
            "output_dir": "",
            "detection_result": None,
            "evidence_frames": [],
            "ringelmann_samples": [],
            "smoke_clips": [],
            "clip_video_path": None,
            "clip_video_url": "",
            "evidence_clip_path": None,
            "evidence_best_level": 0,
            "statistics": {},
            "report_id": None,
            "stop_event": threading.Event(),
            "pause_event": threading.Event(),
            "reset_requested": False,
            "engine": None,
            "ringelmann_engine": None,
            "thread": None,
            "start_time": time.time(),
            "ws_lock": threading.Lock(),
            "ws_clients": [],
            "source_kind": "server",  # upload 流程会覆盖为 upload
        }
    return {
        "status": "ok",
        "task_id": task_id,
        "video_name": display_name,
        "duration": duration,
        "fps": video_fps,
        "video_fps": video_fps,
        "preview_url": f"/api/video/source/{task_id}",
    }


def register_detection_routes(app, serve_video_with_range, broadcast_to_ws):
    """注册视频检测相关路由"""

    @app.route("/api/video/upload", methods=["POST"])
    def upload_video():
        if "file" not in request.files:
            return jsonify({"status": "error", "message": "未找到上传文件"}), 400

        file = request.files["file"]
        if not file.filename:
            return jsonify({"status": "error", "message": "文件名为空"}), 400

        task_id_probe = str(uuid.uuid4())[:8]
        # 按原始视频名落盘（去掉路径；清洗非法字符；同名覆盖）
        raw_name = os.path.basename(str(file.filename).replace("\\", "/")).strip()
        stem, ext = os.path.splitext(raw_name)
        stem = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", stem).strip(" .")
        if not stem:
            stem = f"video_{task_id_probe}"
        if not ext:
            ext = ".mp4"
        video_name = f"{stem}{ext}"
        video_path = os.path.join(WORK_UPLOAD_DIR, video_name)

        try:
            os.makedirs(WORK_UPLOAD_DIR, exist_ok=True)
            file.save(video_path)
        except Exception as exc:
            traceback.print_exc()
            return jsonify({
                "status": "error",
                "message": f"保存上传视频失败: {exc}",
            }), 500

        result = _create_pending_video_task(video_path, video_name)
        with task_lock:
            t = task_states.get(result["task_id"])
            if t:
                t["source_kind"] = "upload"
        return jsonify(result)

    @app.route("/api/video/server-roots", methods=["GET"])
    def list_server_video_roots():
        """列出可浏览的服务器视频根目录；附带 U 盘诊断提示。"""
        from config import diagnose_usb_mounts
        roots = [
            {"id": r["id"], "label": r["label"]}
            for r in get_server_video_roots()
        ]
        diag = diagnose_usb_mounts()
        return jsonify({
            "status": "ok",
            "data": roots,
            "usb": diag,
        })

    @app.route("/api/video/usb-remount-utf8", methods=["POST"])
    def usb_remount_utf8():
        """将已挂载 U 盘按 UTF-8 重挂，修复中文名 ??（需免密 sudo）。"""
        from config import remount_usb_utf8
        data = request.get_json(silent=True) or {}
        mount_point = str(data.get("path") or data.get("mount") or "").strip()
        result = remount_usb_utf8(mount_point)
        status = 200 if result.get("ok") else 500
        return jsonify({"status": "ok" if result.get("ok") else "error", **result}), status

    def _safe_relpath_under_root(root_path: str, rel: str):
        """把相对路径规范到 root 内；非法返回 None。"""
        rel = str(rel or "").replace("\\", "/").strip().lstrip("/")
        if not rel:
            return ""
        parts = []
        for p in rel.split("/"):
            p = p.strip()
            if not p or p == ".":
                continue
            if p == ".." or "/" in p or "\\" in p:
                return None
            parts.append(p)
        safe_rel = "/".join(parts)
        full = os.path.realpath(os.path.join(root_path, *parts)) if parts else os.path.realpath(root_path)
        root_real = os.path.realpath(root_path)
        try:
            if os.path.commonpath([root_real, full]) != root_real:
                return None
        except ValueError:
            return None
        return safe_rel

    @app.route("/api/video/server-list", methods=["GET"])
    def list_server_videos():
        """列出某根目录（可带子路径）下的文件夹 + 视频文件，便于进入 U 盘子目录选片。"""
        root_id = (request.args.get("root") or "inbox").strip()
        rel = (request.args.get("path") or request.args.get("subdir") or "").strip()
        roots = {r["id"]: r for r in get_server_video_roots()}
        root = roots.get(root_id)
        if not root:
            return jsonify({"status": "error", "message": f"未知目录: {root_id}"}), 400
        root_path = root["path"]
        safe_rel = _safe_relpath_under_root(root_path, rel)
        if safe_rel is None:
            return jsonify({"status": "error", "message": "非法路径"}), 400
        cur_path = (
            os.path.join(root_path, *safe_rel.split("/"))
            if safe_rel else root_path
        )
        if not os.path.isdir(cur_path):
            return jsonify({"status": "error", "message": "目录不存在"}), 404

        folders = []
        files = []
        from config import decode_fs_name, names_look_garbled, diagnose_usb_mounts
        try:
            # bytes 列举：误用 latin1 读 GBK 卷时，可尝试按 gb18030 还原显示名
            raw_entries = []
            for nb in os.listdir(os.fsencode(cur_path)):
                if not isinstance(nb, bytes):
                    fs_name = str(nb)
                    disp = decode_fs_name(fs_name)
                else:
                    fs_name = os.fsdecode(nb)  # 系统原名，用于 open/stat
                    disp = None
                    for enc in ("utf-8", "gb18030", "gbk", "cp936"):
                        try:
                            cand = nb.decode(enc)
                            if any("\u4e00" <= c <= "\u9fff" for c in cand):
                                disp = cand
                                break
                            if disp is None:
                                disp = cand
                        except UnicodeDecodeError:
                            continue
                    if disp is None:
                        disp = decode_fs_name(fs_name)
                raw_entries.append((fs_name, disp))
            raw_entries.sort(key=lambda x: (x[1] or x[0]).lower())
        except OSError as exc:
            return jsonify({
                "status": "error",
                "message": f"无法读取目录: {exc}",
            }), 500
        video_exts = {".mp4", ".avi", ".mov", ".mkv", ".ts", ".flv", ".wmv", ".m4v"}
        for fs_name, disp_name in raw_entries:
            if fs_name.startswith("."):
                continue
            full = os.path.join(cur_path, fs_name)
            # path 必须用系统原名，保证进入子目录/选片能打开
            child_rel = f"{safe_rel}/{fs_name}" if safe_rel else fs_name
            try:
                st = os.stat(full)
                mtime = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime))
            except OSError:
                mtime = ""
                st = None
            show = disp_name or fs_name
            if os.path.isdir(full):
                folders.append({
                    "kind": "dir",
                    "name": show,
                    "path": child_rel.replace("\\", "/"),
                    "root": root_id,
                    "sizeMb": "",
                    "mtime": mtime,
                })
                continue
            if not os.path.isfile(full):
                continue
            ext = os.path.splitext(fs_name)[1].lower()
            if ext not in video_exts:
                continue
            size_mb = round((st.st_size if st else 0) / (1024.0 * 1024.0), 2)
            files.append({
                "kind": "file",
                "name": show,
                "path": child_rel.replace("\\", "/"),
                "root": root_id,
                "sizeMb": size_mb,
                "mtime": mtime,
            })
            if len(folders) + len(files) >= 400:
                break
        # 文件夹在前，再视频
        entries = folders + files
        charset_hint = ""
        if names_look_garbled([e["name"] for e in entries]):
            diag = diagnose_usb_mounts()
            charset_hint = diag.get("hint") or (
                "中文名显示为 ??，多为 U 盘挂载未带 UTF-8。"
                "请点「修复中文名」或执行 bash conf/remount_usb_utf8.sh 后刷新。"
            )
        return jsonify({
            "status": "ok",
            "data": {
                "root": root_id,
                "label": root["label"],
                "path": safe_rel,
                "folders": folders,
                "files": files,
                "entries": entries,
                "charsetHint": charset_hint,
            },
        })

    @app.route("/api/video/server-select", methods=["POST"])
    def select_server_video():
        """从服务器已有文件创建检测任务（无需本机上传；支持子目录相对路径）。"""
        data = request.get_json(silent=True) or {}
        root_id = str(data.get("root") or "").strip()
        # 兼容：path=子目录/文件.mp4 或 name=仅文件名（根目录）
        rel = str(data.get("path") or data.get("name") or "").strip()
        if not root_id or not rel:
            return jsonify({"status": "error", "message": "缺少 root 或 path"}), 400

        roots = {r["id"]: r for r in get_server_video_roots()}
        root = roots.get(root_id)
        if not root:
            return jsonify({"status": "error", "message": f"未知目录: {root_id}"}), 400
        safe_rel = _safe_relpath_under_root(root["path"], rel)
        if safe_rel is None or not safe_rel:
            return jsonify({"status": "error", "message": "非法路径"}), 400
        video_path = os.path.join(root["path"], *safe_rel.split("/"))
        if not is_allowed_server_video_path(video_path):
            return jsonify({
                "status": "error",
                "message": "文件不存在或不在允许的服务器目录内",
            }), 404

        display_name = os.path.basename(safe_rel)
        result = _create_pending_video_task(os.path.realpath(video_path), display_name)
        with task_lock:
            t = task_states.get(result["task_id"])
            if t:
                t["source_kind"] = "server"
                t["server_root"] = root_id
                t["server_relpath"] = safe_rel
        return jsonify(result)

    @app.route("/api/video/source/<task_id>", methods=["GET"])
    def get_task_source_video(task_id):
        """预览任务原视频（上传或服务器选片）。"""
        task = task_states.get(task_id)
        if not task:
            return jsonify({"status": "error", "message": "任务不存在"}), 404
        path = task.get("video_path") or ""
        if not path or not os.path.isfile(path):
            return jsonify({"status": "error", "message": "视频文件不存在"}), 404
        return serve_video_with_range(path, mimetype="video/mp4")


    @app.route("/api/detection/start", methods=["POST"])
    def start_detection():
        data = request.get_json(silent=True) or {}
        task_id = data.get("task_id")
        start_time_sec = _numeric_value(
            data.get("start_time", 0), 0
        )  # 从前端当前播放时间开始
        line_key = normalize_line(data.get("line") or data.get("jcxbh"))
        line_yolo = get_line_yolo(line_key) if line_key else {}

        if not task_id or task_id not in task_states:
            return jsonify({"status": "error", "message": "无效的任务ID"}), 404

        # 批量离线默认互斥：禁止前台视频测试打断（除非开关打开）
        try:
            from services.batch_offline import prepare_foreground_start
            src = str(data.get("source") or "").strip()
            block = prepare_foreground_start(source=src)
            if block:
                return jsonify({
                    "status": "error",
                    "error": "批量离线检测占用中",
                    "detail": block,
                    "message": block,
                }), 409
        except Exception as batch_exc:
            print(f"[Detection] 批量互斥检查跳过: {batch_exc}", flush=True)

        with task_lock:
            task = task_states[task_id]
            worker = task.get("thread")
            if task.get("status") == "starting" or (worker and worker.is_alive()):
                return jsonify({
                    "status": "error",
                    "error": "检测正在进行中",
                    "detail": "检测正在启动或旧线程尚未退出，请先停止或重置"
                }), 409

            # 先标记启动中，防止并发请求重复初始化 NPU
            task["status"] = "starting"
            task["stop_event"].clear()
            if task.get("pause_event") is None:
                task["pause_event"] = threading.Event()
            task["pause_event"].clear()
            task["reset_requested"] = False
            if line_key:
                task["jcxbh"] = line_key
                task["line_yolo"] = line_yolo or {}
            display_name = task.get("video_name") or task_id
            video_base_dir, output_dir = build_named_session_output_dir(
                display_name, fallback_id=task_id
            )
            task["output_dir"] = output_dir
            video_path = task.get("video_path", "")
            fps = task.get("fps", 25)

        try:
            release_task_engines(task_id)
            # 摄像头检测若仍占着 NPU，视频检测会卡在 create_engine / init_runtime
            _stop_other_npu_tasks(task_id)
            if not video_path or not os.path.isfile(video_path):
                raise FileNotFoundError(f"待检测视频不存在: {video_path}")

            model_file = (line_yolo or yolo_config).get("model_file", "")
            full_model_path = find_model(model_file)
            if not full_model_path:
                raise FileNotFoundError(
                    f"模型文件未找到: {model_file}，请确认模型位于 {MODEL_DIR}"
                )
            if not is_inference_available():
                raise RuntimeError(inference_unavailable_hint())
            print(f"[Detection] 将使用模型: {full_model_path}")
            print(f"[Detection] 视频文件: {video_path}")
            print(f"[Detection] 结果目录: {output_dir}")

        except Exception as exc:
            with task_lock:
                task = task_states.get(task_id)
                cancelled = bool(task and task.get("status") != "starting")
                if task and not cancelled:
                    task["status"] = "error"
                    task["error_message"] = str(exc)
                    task["engine"] = None
                    task["ringelmann_engine"] = None
            if cancelled:
                return jsonify({
                    "status": "error",
                    "error": "视频检测启动已取消",
                    "detail": "任务在初始化期间被停止或重置"
                }), 409
            print(f"[Detection] 启动失败 ({task_id}): {exc}")
            traceback.print_exc()
            return jsonify({
                "status": "error",
                "error": "视频检测启动失败",
                "detail": str(exc)
            }), 500

        with task_lock:
            task = task_states.get(task_id)
            if not task:
                return jsonify({"status": "error", "message": "任务不存在"}), 404
            if (
                task.get("status") != "starting"
                or task.get("stop_event").is_set()
            ):
                return jsonify({
                    "status": "error",
                    "error": "视频检测启动已取消",
                    "detail": "任务在初始化期间被停止或重置"
                }), 409

            task["progress"] = 0
            task["current_frame"] = 0
            task["smoke_frame_count"] = 0
            task["stop_event"].clear()
            if task.get("pause_event") is None:
                task["pause_event"] = threading.Event()
            task["pause_event"].clear()
            task["reset_requested"] = False
            task["detection_result"] = None
            task["evidence_frames"] = []
            task["smoke_clips"] = []
            task["clip_video_path"] = None
            task["clip_video_url"] = ""
            task["evidence_clip_path"] = None
            task["evidence_best_level"] = 0
            task["statistics"] = {}
            task["error_message"] = ""
            # 新一轮检测：重置车牌目录改名标志（新 output_dir 需要能再次改名）
            task["plate_dir_finalized"] = False

            # 计算起始帧
            start_frame = int(start_time_sec * fps)
            task["start_frame"] = start_frame

        # 启动工作线程，模型加载在线程内异步进行
        # broadcast_to_ws 必须显式传入：detection_worker 在模块级，拿不到路由闭包
        thread = threading.Thread(
            target=detection_worker,
            args=(task_id, full_model_path, output_dir, broadcast_to_ws),
            daemon=True
        )
        with task_lock:
            task_states[task_id]["thread"] = thread

        try:
            thread.start()
        except Exception as exc:
            release_task_engines(task_id)
            with task_lock:
                task_states[task_id]["status"] = "error"
                task_states[task_id]["thread"] = None
                task_states[task_id]["error_message"] = str(exc)
            traceback.print_exc()
            return jsonify({
                "status": "error",
                "error": "视频检测线程启动失败",
                "detail": str(exc)
            }), 500

        return jsonify({"status": "ok", "message": "检测已启动", "task_id": task_id})


    @app.route("/api/detection/pause", methods=["POST"])
    def pause_detection():
        data = request.get_json(silent=True) or {}
        task_id = data.get("task_id")
        if not task_id or task_id not in task_states:
            return jsonify({"status": "error", "message": "无效的任务ID"}), 404

        with task_lock:
            task = task_states[task_id]
            status = task.get("status")
            if status not in ("running", "starting", "paused"):
                return jsonify({
                    "status": "error",
                    "message": f"当前状态不可暂停: {status}"
                }), 409
            if task.get("pause_event") is None:
                task["pause_event"] = threading.Event()
            task["pause_event"].set()
            task["status"] = "paused"

        try:
            broadcast_to_ws(task_id, {
                "type": "progress",
                "data": {
                    "phase": "paused",
                    "progress": task_states[task_id].get("progress", 0),
                    "current_frame": task_states[task_id].get("current_frame", 0),
                    "frame": task_states[task_id].get("current_frame", 0),
                    "total_frames": task_states[task_id].get("total_frames", 0),
                    "smoke_frames": task_states[task_id].get("smoke_frame_count", 0),
                }
            })
        except Exception:
            pass
        return jsonify({"status": "ok", "message": "检测已暂停", "task_id": task_id})


    @app.route("/api/detection/resume", methods=["POST"])
    def resume_detection():
        data = request.get_json(silent=True) or {}
        task_id = data.get("task_id")
        if not task_id or task_id not in task_states:
            return jsonify({"status": "error", "message": "无效的任务ID"}), 404

        with task_lock:
            task = task_states[task_id]
            status = task.get("status")
            worker = task.get("thread")
            if status != "paused" and not (
                worker and worker.is_alive() and task.get("pause_event")
                and task["pause_event"].is_set()
            ):
                return jsonify({
                    "status": "error",
                    "message": f"当前状态不可继续: {status}"
                }), 409
            if task.get("pause_event") is None:
                task["pause_event"] = threading.Event()
            task["pause_event"].clear()
            task["status"] = "running"

        try:
            broadcast_to_ws(task_id, {
                "type": "progress",
                "data": {
                    "phase": "running",
                    "progress": task_states[task_id].get("progress", 0),
                    "current_frame": task_states[task_id].get("current_frame", 0),
                    "frame": task_states[task_id].get("current_frame", 0),
                    "total_frames": task_states[task_id].get("total_frames", 0),
                    "smoke_frames": task_states[task_id].get("smoke_frame_count", 0),
                }
            })
        except Exception:
            pass
        return jsonify({"status": "ok", "message": "检测已继续", "task_id": task_id})


    @app.route("/api/detection/stop", methods=["POST"])
    def stop_detection():
        data = request.get_json(silent=True) or {}
        task_id = data.get("task_id")
        reset = bool(data.get("reset", False))

        if not task_id or task_id not in task_states:
            return jsonify({"status": "error", "message": "无效的任务ID"}), 404

        try:
            ok, message = stop_task_and_wait(task_id, reset=reset)
        except Exception as exc:
            traceback.print_exc()
            return jsonify({
                "status": "error",
                "error": "视频检测停止失败",
                "detail": str(exc)
            }), 500

        if not ok:
            return jsonify({
                "status": "error",
                "error": "视频检测线程未退出",
                "detail": message
            }), 409

        with task_lock:
            result = task_states.get(task_id, {}).get("detection_result") or {}
        return jsonify({
            "status": "ok",
            "message": message,
            "reset": reset,
            "detection_result": result
        })


    @app.route("/api/detection/status/<task_id>", methods=["GET"])
    def get_detection_status(task_id):
        if task_id not in task_states:
            return jsonify({"status": "error", "message": "任务不存在"}), 404

        task = task_states[task_id]
        detection_result = task.get("detection_result") or {}

        is_running = task.get("status") in ("running", "starting", "paused")

        video_fps = task.get("video_fps", task.get("fps", 25))
        infer_fps = task.get("infer_fps") or task.get("detect_fps") or 0
        payload = {
            "task_id": task_id,
            "status": task.get("status", "pending"),
            "is_running": is_running,
            "paused": task.get("status") == "paused"
                or bool(task.get("pause_event") and task["pause_event"].is_set()),
            "progress": task.get("progress", 0),
            "current_frame": task.get("current_frame", 0),
            "total_frames": task.get("total_frames", 0),
            "smoke_frames": task.get("smoke_frame_count", 0),
            "smoke_clips": list(task.get("smoke_clips") or []),
            "evidence_frames": list(task.get("evidence_frames") or []),
            "fps": video_fps,
            "video_fps": video_fps,
            "detect_fps": task.get("detect_fps", 0),
            "infer_fps": infer_fps,
            "detection_result": detection_result,
            "statistics": task.get("statistics", {}),
            "error_message": task.get("error_message", ""),
            "model_loading": bool(task.get("model_loading", False)),
            "max_ringelmann_level": max(
                (float(f.get("ringelmann_level") or 0) for f in (task.get("evidence_frames") or [])),
                default=0.0,
            ),
            "readability": task.get("readability") or detection_result.get("readability") or {},
        }
        return jsonify({
            "status": "ok",
            "data": payload,
            "task_id": task_id,
            "is_running": is_running,
            "progress": payload["progress"],
            "current_frame": payload["current_frame"],
            "total_frames": payload["total_frames"],
            "smoke_frames": payload["smoke_frames"],
            "fps": payload["fps"],
            "video_fps": payload["video_fps"],
            "infer_fps": payload["infer_fps"],
            "detection_result": detection_result,
            "statistics": payload["statistics"],
            "error_message": payload["error_message"],
        })


    @app.route("/api/detection/result/<task_id>", methods=["GET"])
    def get_detection_result(task_id):
        if task_id not in task_states:
            return jsonify({"status": "error", "message": "任务不存在"}), 404

        task = task_states[task_id]
        detection_result = task.get("detection_result") or {}
        statistics = task.get("statistics") or detection_result.get("statistics") or {}

        # 典型片段 URL：优先任务内已写好的地址（多事件管线常写 /api/report/file/...）
        # 其次本地路径 → /api/detection/clip；再按 report_id 校验文件后拼路径
        clip_path = task.get("clip_video_path") or task.get("evidence_clip_path") or ""
        clip_video_url = str(task.get("clip_video_url") or "").strip()
        if not clip_video_url and clip_path and os.path.exists(clip_path):
            clip_video_url = f"/api/detection/clip/{task_id}"
        if not clip_video_url:
            rid = task.get("report_id")
            if rid is not None and str(rid).strip() != "":
                try:
                    from services.report_store import resolve_report_media_path
                    if resolve_report_media_path(int(rid), "黑烟典型片段.mp4"):
                        clip_video_url = f"/api/report/file/{rid}/黑烟典型片段.mp4"
                except Exception:
                    pass

        # 兼容旧字段：与典型片段同一文件
        evidence_clip_url = clip_video_url

        result_video = detection_result.get("output_video") or ""
        result_video_url = ""
        if result_video and os.path.exists(result_video):
            result_video_url = f"/api/detection/result-video/{task_id}"

        evidence_frames = build_evidence_json(task_id)
        ringelmann_level = detection_result.get(
            "ringelmann_max_level",
            task.get("evidence_best_level", 0),
        )
        readability = task.get("readability") or detection_result.get("readability") or {}

        video_fps = task.get("video_fps", task.get("fps", 25))
        infer_fps = task.get("infer_fps") or task.get("detect_fps") or 0
        return jsonify({
            "status": "ok",
            "data": {
                "task_id": task_id,
                "video_name": task.get("video_name", ""),
                "fps": video_fps,
                "video_fps": video_fps,
                "detect_fps": task.get("detect_fps", 0),
                "infer_fps": infer_fps,
                "total_frames": detection_result.get("total_frames", 0),
                "smoke_frames": task.get("smoke_frame_count", 0),
                "ringelmann_level": ringelmann_level,
                "evidence_frames": evidence_frames,
                "clip_video_url": clip_video_url,
                "result_video_url": result_video_url,
                "evidence_clip_url": evidence_clip_url,
                "evidence_best_level": task.get("evidence_best_level", ringelmann_level),
                "detection_stats": statistics,
                "clip_start_sec": task.get("clip_start_sec", 0),
                "clip_end_sec": task.get("clip_end_sec", 0),
                "clip_duration_sec": task.get("clip_duration_sec", 0),
                "readability": readability,
                "readability_status": readability.get("readabilityStatus") or "",
                "readability_label": readability.get("readabilityLabel") or "",
                "report_id": task.get("report_id"),
                "plate": task.get("plate") or "",
                "plate_color": task.get("plate_color") or "",
            }
        })


    @app.route("/api/detection/result-video/<task_id>", methods=["GET"])
    def get_result_video(task_id):
        task = task_states.get(task_id)
        if not task:
            return jsonify({"status": "error", "message": "任务不存在"}), 404

        output_dir = task.get("output_dir", "")
        result = task.get("detection_result") or {}
        output_video = result.get("output_video", "")

        if not output_video or not os.path.exists(output_video):
            for f in os.listdir(output_dir) if os.path.isdir(output_dir) else []:
                if f.endswith(('.mp4', '.avi', '.mov')):
                    output_video = os.path.join(output_dir, f)
                    break

        if not output_video or not os.path.exists(output_video):
            return jsonify({"status": "error", "message": "结果视频不存在"}), 404

        filename = os.path.basename(output_video)
        file_size = os.path.getsize(output_video)
        range_header = request.headers.get("Range", "")

        if range_header:
            import re
            range_match = re.match(r"bytes=(\d+)-(\d*)", range_header)
            if range_match:
                start = int(range_match.group(1))
                end_str = range_match.group(2)
                end = int(end_str) if end_str else file_size - 1
                end = min(end, file_size - 1)
                content_length = end - start + 1

                with open(output_video, 'rb') as f:
                    f.seek(start)
                    data = f.read(content_length)

                resp = Response(data, status=206)
                resp.headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"
                resp.headers["Accept-Ranges"] = "bytes"
                resp.headers["Content-Type"] = "video/mp4"
                resp.headers["Content-Length"] = str(content_length)
                resp.headers["Cache-Control"] = "public, max-age=3600"
                return resp

        with open(output_video, 'rb') as f:
            data = f.read()

        resp = Response(data, status=200)
        resp.headers["Content-Type"] = "video/mp4"
        resp.headers["Content-Length"] = str(file_size)
        resp.headers["Accept-Ranges"] = "bytes"
        resp.headers["Cache-Control"] = "public, max-age=3600"
        resp.headers["Content-Disposition"] = f'inline; filename="{filename}"'
        return resp


    @app.route("/api/detection/files/<task_id>", methods=["GET"])
    def list_result_files(task_id):
        """列出任务的所有结果文件"""
        task = task_states.get(task_id)
        if not task:
            return jsonify({"status": "error", "message": "任务不存在"}), 404

        output_dir = task.get("output_dir", "")
        if not os.path.isdir(output_dir):
            return jsonify({"status": "ok", "data": {"images": [], "videos": [], "json_files": []}})

        images = []
        videos = []
        json_files = []

        for root, dirs, files in os.walk(output_dir):
            for f in files:
                full_path = os.path.join(root, f)
                rel_path = os.path.relpath(full_path, output_dir)
                url = f"/api/detection/result-image/{task_id}/{rel_path.replace(os.sep, '/')}"

                if f.lower().endswith(('.jpg', '.jpeg', '.png', '.bmp')):
                    images.append({
                        "filename": f,
                        "relative_path": rel_path,
                        "url": url,
                        "size": os.path.getsize(full_path)
                    })
                elif f.lower().endswith(('.mp4', '.avi', '.mov')):
                    videos.append({
                        "filename": f,
                        "relative_path": rel_path,
                        "url": f"/api/detection/result-video/{task_id}",
                        "size": os.path.getsize(full_path)
                    })
                elif f.lower().endswith('.json'):
                    json_files.append({
                        "filename": f,
                        "relative_path": rel_path,
                        "size": os.path.getsize(full_path)
                    })

        return jsonify({
            "status": "ok",
            "data": {
                "images": sorted(images, key=lambda x: x["relative_path"]),
                "videos": sorted(videos, key=lambda x: x["relative_path"]),
                "json_files": sorted(json_files, key=lambda x: x["relative_path"]),
                "output_dir": output_dir
            }
        })


    @app.route("/api/detection/result-image/<task_id>/<path:filename>", methods=["GET"])
    def get_result_image(task_id, filename):
        """获取检测结果图片（支持多目录查找）"""
        task = task_states.get(task_id)
        if not task:
            return jsonify({"status": "error", "message": "任务不存在"}), 404

        output_dir = task.get("output_dir", "")

        # 构建多个可能的搜索路径
        search_paths = [
            os.path.join(output_dir, "detected_images", filename),
            os.path.join(output_dir, "evidence_frames", filename),
            os.path.join(output_dir, "clips", filename),
            os.path.join(output_dir, filename),
        ]

        # 如果 filename 中已包含子目录前缀，直接尝试
        if "/" in filename or "\\" in filename:
            search_paths.insert(0, os.path.join(output_dir, filename))

        # 查找第一个存在的文件
        image_path = None
        for path in search_paths:
            if os.path.exists(path):
                image_path = path
                break

        if not image_path:
            return jsonify({"status": "error", "message": f"图片不存在: {filename}"}), 404

        return send_file(
            image_path,
            mimetype="image/jpeg",
            as_attachment=False
        )


    @app.route("/api/detection/evidence-clip/<task_id>", methods=["GET"])
    def get_video_evidence_clip(task_id):
        """获取15s证据视频（视频检测）"""
        if task_id not in task_states:
            return jsonify({"status": "error", "message": "任务不存在"}), 404

        task = task_states[task_id]
        evidence_path = task.get("evidence_clip_path") or task.get("clip_video_path")
        if not evidence_path or not os.path.exists(evidence_path):
            return jsonify({"status": "error", "message": "典型片段不存在"}), 404

        return serve_video_with_range(evidence_path, mimetype='video/mp4')


    @app.route("/api/detection/clip/<task_id>", methods=["GET"])
    def get_clip_video(task_id):
        """获取视频片段（与证据视频共用同一文件，兼容旧 clips/ 路径）"""
        task = task_states.get(task_id)
        if not task:
            return jsonify({"status": "error", "message": "任务不存在"}), 404

        clip_path = task.get("clip_video_path") or task.get("evidence_clip_path") or ""

        if not clip_path or not os.path.exists(clip_path):
            output_dir = task.get("output_dir", "")
            # 优先根目录典型片段，再兼容历史文件名 / clips/
            for name in ("黑烟典型片段.mp4", "证据视频.mp4"):
                cand = os.path.join(output_dir, name)
                if os.path.isfile(cand):
                    clip_path = cand
                    break
            if (not clip_path or not os.path.exists(clip_path)) and os.path.isdir(output_dir):
                clips_dir = os.path.join(output_dir, "clips")
                if os.path.isdir(clips_dir):
                    for f in sorted(os.listdir(clips_dir)):
                        if f.endswith(('.mp4', '.avi')):
                            clip_path = os.path.join(clips_dir, f)
                            break
            # 多事件管线：片段在 events/event_XX/ 下
            if (not clip_path or not os.path.exists(clip_path)) and os.path.isdir(output_dir):
                events_root = os.path.join(output_dir, "events")
                if os.path.isdir(events_root):
                    for sub in sorted(os.listdir(events_root)):
                        ev_dir = os.path.join(events_root, sub)
                        if not os.path.isdir(ev_dir):
                            continue
                        cand = os.path.join(ev_dir, "黑烟典型片段.mp4")
                        if os.path.isfile(cand):
                            clip_path = cand
                            break

        if not clip_path or not os.path.exists(clip_path):
            return jsonify({"status": "error", "message": "视频片段不存在"}), 404

        return serve_video_with_range(clip_path, mimetype='video/mp4')


    @app.route("/api/detection/frames/<task_id>", methods=["GET"])
    def get_smoke_frames(task_id):
        """获取烟雾帧列表"""
        task = task_states.get(task_id)
        if not task:
            return jsonify({"status": "error", "message": "任务不存在"}), 404

        frames = build_frames_json(task_id)
        return jsonify({"status": "ok", "data": frames})


    @app.route("/api/detection/evidence/<task_id>", methods=["GET"])
    def get_evidence_frames(task_id):
        """获取证据帧列表"""
        task = task_states.get(task_id)
        if not task:
            return jsonify({"status": "error", "message": "任务不存在"}), 404

        evidence = build_evidence_json(task_id)
        return jsonify({"status": "ok", "data": evidence})


def detection_worker(task_id, model_path, output_dir, broadcast_to_ws):
    """视频检测工作线程 - 异步加载模型并执行检测

    broadcast_to_ws 必须由路由注册处显式传入（本函数在模块级，不在闭包内）。
    """
    with task_lock:
        line_yolo = (task_states.get(task_id) or {}).get("line_yolo")
    yc = line_yolo if isinstance(line_yolo, dict) and line_yolo else yolo_config
    engine = None
    ringelmann = None
    cap = None
    quality_tracker = QualityTracker()
    got_infer_slot = False
    conf_thresh = float(yc.get("confidence", 0.3) or 0.3)
    nms_thresh = float(yc.get("nms_thresh", 0.45) or 0.45)

    try:
        try:
            from services.compute_affinity import bind_detect_thread
            bind_detect_thread("视频检测")
        except Exception as _aff_exc:
            print(f"[Detection] CPU 亲和性绑定失败: {_aff_exc}", flush=True)
        # 1. 在工作线程中异步加载模型
        print(f"[Detection] 开始加载模型: {model_path}", flush=True)
        with task_lock:
            task = task_states.get(task_id)
            if task:
                task["model_loading"] = True
                task["status"] = "starting"
        # 磁盘清理放在模型加载前的工作线程内，避免堵死 /api/detection/start
        try:
            video_base = os.path.dirname(output_dir) if output_dir else ""
            if video_base:
                cleanup_old_session_dirs(base_dir=video_base)
            # 顺带扫整棵 outputs：删除保存超过保留天数（默认 7×24h）的会话
            try:
                cleanup_old_session_dirs(base_dir=None, scan_prefixes=("",))
            except Exception as _ce:
                print(f"[Detection] outputs 全量清理警告: {_ce}", flush=True)
            clear_task_output(output_dir)
            enforce_outputs_disk_quota(protect_dirs=[output_dir], force=False)
            print(f"[Detection] 结果目录就绪: {output_dir}", flush=True)
        except Exception as disk_exc:
            print(f"[Detection] 目录清理警告(继续检测): {disk_exc}", flush=True)

        if not acquire_infer_slot(timeout=600):
            raise RuntimeError("推理队列繁忙，请稍后重试")
        got_infer_slot = True
        # npu_role 不固定：由 InferPool 按 pool_0/1/2 分核，避免多路全挤 Core1
        engine = acquire_engine(
            model_path,
            conf_thresh=conf_thresh,
            nms_thresh=nms_thresh,
            npu_role=None,
        )
        ringelmann = RingelmannEngine(
            sample_size=RINGELMANN_SAMPLE_SIZE,
            mode=RINGELMANN_MODE,
            fps=RINGELMANN_FPS
        )
        
        with task_lock:
            task = task_states.get(task_id)
            if not task:
                raise RuntimeError("任务不存在")
            if task.get("stop_event").is_set():
                raise RuntimeError("任务已取消")
            
            task["engine"] = engine
            task["ringelmann_engine"] = ringelmann
            task["model_loading"] = False
            task["status"] = "running"
        
        print(f"[Detection] 模型加载完成，开始检测", flush=True)
        
        # 2. 打开视频文件
        with task_lock:
            task = task_states.get(task_id)
            video_path = task.get("video_path", "")
            fps = task.get("fps", 25)
            start_frame = task.get("start_frame", 0)
            total_frames_hint = int(task.get("total_frames") or 0)
        
        print(
            f"[Detection] 打开视频 path={video_path} fps={fps} "
            f"start_frame={start_frame} total_frames={total_frames_hint}",
            flush=True,
        )
        # 流式读取（禁止整段预解码：会 OOM 拖死服务，导致上传/摄像头一并不可用）
        cap = cv2.VideoCapture(video_path, cv2.CAP_FFMPEG)
        if not cap.isOpened():
            cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            raise RuntimeError(f"无法打开视频: {video_path}")
        try:
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        except Exception:
            pass
        if start_frame > 0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)

        # 3. 准备输出目录
        detected_images_dir = os.path.join(output_dir, "detected_images")
        clean_frames_dir = os.path.join(output_dir, "clean_frames")
        with task_lock:
            _src_kind = str((task_states.get(task_id) or {}).get("source_kind") or "")
        # 批量离线 / HTTP 监视：无前端实时预览，少写中间 JPG，减轻写盘与目录膨胀
        silent_bulk = _src_kind in ("batch_offline", "http_watch")
        os.makedirs(detected_images_dir, exist_ok=True)
        if not silent_bulk:
            os.makedirs(clean_frames_dir, exist_ok=True)
        if silent_bulk:
            print(
                f"[Detection] 静默批量模式 source={_src_kind}：跳过滚动预览落盘",
                flush=True,
            )

        # 4. 检测配置
        box_color_str = yc.get("draw_config", {}).get("box_color", "#FF0000")
        box_color = hex_to_bgr(box_color_str)
        line_width = yc.get("draw_config", {}).get("box_line_width", 2)
        class_name = yc.get("draw_config", {}).get("label_name", "黑烟")
        if str(class_name).lower() in ("black_smoke", "smoke"):
            class_name = "黑烟"
        
        detect_fps = float(yc.get("fps", 10) or 10)
        video_fps_val = float(fps) if fps and fps > 0 else 25.0
        frame_interval = max(1, int(video_fps_val / detect_fps)) if detect_fps > 0 else 1
        with task_lock:
            task = task_states.get(task_id)
            if task:
                task["video_fps"] = round(video_fps_val, 2)
                task["fps"] = round(video_fps_val, 2)
                task["detect_fps"] = round(detect_fps, 2)
                task["infer_fps"] = round(detect_fps, 2)  # 开始前先显示配置目标值
        print(
            f"[Detection] 推理配置 video_fps={video_fps_val} detect_fps={detect_fps} "
            f"frame_interval={frame_interval} conf={yc.get('confidence', 0.3)}",
            flush=True,
        )

        # 通知前端：模型已就绪，开始跑帧
        try:
            broadcast_to_ws(task_id, {
                "type": "progress",
                "data": {
                    "progress": 0,
                    "current_frame": start_frame,
                    "frame": start_frame,
                    "total_frames": total_frames_hint,
                    "smoke_frames": 0,
                    "fps": video_fps_val,
                    "video_fps": round(video_fps_val, 2),
                    "detect_fps": round(detect_fps, 2),
                    "infer_fps": round(detect_fps, 2),
                    "phase": "running",
                }
            })
        except Exception:
            pass
        
        # 5. 检测循环（流式 read；立即 copy 避免 OpenCV 内部缓冲被推理占用导致二次 read 卡死）
        smoke_frame_count = 0
        recent_frames = []          # 滚动预览（磁盘约 40 张）
        all_smoke_frames = []       # 全量轻量索引（不可截断，供多事件切分）
        max_recent = 40
        last_progress_push = 0.0
        processed_infer_frames = 0
        infer_clock_start = None
        actual_infer_fps = detect_fps
        frame_idx = start_frame
        
        while True:
            # 检查停止 / 暂停信号
            with task_lock:
                task = task_states.get(task_id)
                if not task:
                    break
                if task.get("stop_event").is_set():
                    print(f"[Detection] 收到停止信号", flush=True)
                    break
                if task.get("reset_requested"):
                    print(f"[Detection] 收到重置信号", flush=True)
                    break
                pause_ev = task.get("pause_event")
                stop_ev = task.get("stop_event")

            # 暂停：不读下一帧，等 resume 或 stop
            if pause_ev is not None and pause_ev.is_set():
                while pause_ev.is_set():
                    if stop_ev is not None and stop_ev.is_set():
                        break
                    with task_lock:
                        t2 = task_states.get(task_id)
                        if not t2 or t2.get("reset_requested"):
                            break
                    time.sleep(0.2)
                with task_lock:
                    task = task_states.get(task_id)
                    if not task or task.get("stop_event").is_set() or task.get("reset_requested"):
                        break
                continue

            ret, frame = cap.read()
            if not ret:
                break
            # 必须拷贝：否则后续推理与 OpenCV 解码共享缓冲，板上易卡死
            frame = frame.copy()

            # 一期：画质抽样（可判读 / 受限 / 不可判读）
            quality_tracker.maybe_sample(frame, frame_idx=frame_idx)

            # 跳帧处理
            if frame_idx % frame_interval != 0:
                frame_idx += 1
                continue
            
            # 更新进度
            with task_lock:
                task = task_states.get(task_id)
                if task:
                    total_f = max(1, int(task.get("total_frames") or 1))
                    task["current_frame"] = frame_idx
                    task["progress"] = min(99, int((frame_idx / total_f) * 100))
                    progress_val = task["progress"]
                    total_frames_val = task.get("total_frames", 0)
                else:
                    progress_val = 0
                    total_frames_val = 0

            # 周期性推送进度（异步 broadcast，不阻塞推理）
            now_ts = time.time()
            if now_ts - last_progress_push >= 0.5:
                last_progress_push = now_ts
                try:
                    broadcast_to_ws(task_id, {
                        "type": "progress",
                        "data": {
                            "progress": progress_val,
                            "current_frame": frame_idx,
                            "frame": frame_idx,
                            "total_frames": total_frames_val,
                            "smoke_frames": smoke_frame_count,
                            "fps": video_fps_val,
                            "video_fps": round(video_fps_val, 2),
                            "detect_fps": round(detect_fps, 2),
                            "infer_fps": round(actual_infer_fps, 1),
                        }
                    })
                except Exception:
                    pass
            
            # 预处理
            try:
                frame_640, scale, dx, dy, nw, nh = letterbox(frame, 640)
            except Exception as e:
                print(f"[Detection] letterbox异常: {e}", flush=True)
                frame_idx += 1
                continue
            
            # 推理
            boxes_640 = []
            scores = []
            class_ids_640 = []
            try:
                if engine:
                    t0 = time.time()
                    if infer_clock_start is None:
                        infer_clock_start = t0
                    boxes_640, scores, class_ids_640 = engine.infer_frame_640(
                        frame_640,
                        core_idx=engine.next_core_idx() if hasattr(engine, "next_core_idx") else 0,
                    )
                    processed_infer_frames += 1
                    elapsed_infer = time.time() - infer_clock_start
                    if elapsed_infer > 0:
                        actual_infer_fps = processed_infer_frames / elapsed_infer
                    with task_lock:
                        t_fps = task_states.get(task_id)
                        if t_fps:
                            t_fps["infer_fps"] = round(actual_infer_fps, 1)
                    # 降噪：前 3 帧 + 每 100 帧打一次，避免 app.log 被进度刷满
                    if processed_infer_frames <= 3 or processed_infer_frames % 100 == 0:
                        print(
                            f"[Detection] 推理帧#{processed_infer_frames} frame_idx={frame_idx} "
                            f"boxes={len(boxes_640) if boxes_640 is not None else 0} "
                            f"cost={(time.time()-t0)*1000:.1f}ms "
                            f"infer_fps={actual_infer_fps:.1f} progress={progress_val}%",
                            flush=True,
                        )
            except Exception as e:
                print(f"[Detection] 推理异常: {e}", flush=True)
                traceback.print_exc()
            
            # 后处理
            if boxes_640:
                try:
                    boxes_640, scores, class_ids_640 = merge_overlapping_boxes(
                        boxes_640, scores, iou_threshold=0.2, class_ids=class_ids_640
                    )

                    # 裁剪 letterbox 边
                    cropped_clean_640 = crop_letterbox(frame_640, dx, dy, nw, nh)
                    
                    # 映射检测框坐标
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
                    
                    # 绘制检测框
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
                    
                    smoke_frame_count += 1

                    # 少落盘：交互检测保留滚动预览约 40 张；静默批量只算内存、不写预览 JPG
                    image_filename = f"frame_{frame_idx:06d}.jpg"
                    image_path = os.path.join(detected_images_dir, image_filename)
                    crop_scale_x = 640 / nw if nw > 0 else 1.0
                    crop_scale_y = 480 / nh if nh > 0 else 1.0
                    scaled_boxes = []
                    for (bx1, by1, bx2, by2) in mapped_boxes:
                        scaled_boxes.append([
                            int(bx1 * crop_scale_x),
                            int(by1 * crop_scale_y),
                            int(bx2 * crop_scale_x),
                            int(by2 * crop_scale_y),
                        ])
                    annotated_out = None
                    clean_out = None
                    try:
                        annotated_out = cv2.resize(annotated_cropped, (640, 480))
                        if cropped_clean_640 is not None:
                            clean_out = cv2.resize(cropped_clean_640, (640, 480))
                        if not silent_bulk:
                            success, buf = cv2.imencode(
                                '.jpg', annotated_out, [cv2.IMWRITE_JPEG_QUALITY, 85]
                            )
                            if success:
                                with open(image_path, "wb") as f:
                                    f.write(buf.tobytes())
                        else:
                            image_path = ""
                    except Exception as e:
                        print(f"[Detection] 保存预览帧异常: {e}")

                    targets = []
                    for (x1, y1, x2, y2), conf, cid in zip(
                        scaled_boxes, mapped_scores, mapped_class_ids
                    ):
                        targets.append({
                            "confidence": round(float(conf), 4),
                            "class_id": int(cid),
                            "bbox": {
                                "x1": int(x1), "y1": int(y1),
                                "x2": int(x2), "y2": int(y2),
                            },
                        })

                    evidence_path_for_index = ""
                    try:
                        ef_img = clean_out if clean_out is not None else annotated_out
                        if ringelmann and ef_img is not None:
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

                                if (
                                    level_info.get("valid_roi")
                                    and (level_info.get("ringelmann_level") or 0) > 0
                                    # 上半幅暗结构不落证据，避免车底阴影当 3 级典型帧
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
                                        f"evidence_{frame_idx:06d}_{target_idx:02d}.jpg"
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
                                                f"/api/detection/result-image/"
                                                f"{task_id}/{ev_filename}"
                                            ),
                                            "save_path": ev_path,
                                            "confidence": target["confidence"],
                                            "ringelmann_level": (
                                                level_info.get("ringelmann_level") or 0.0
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
                                        if replace_highest_task_evidence(task_id, ev_data):
                                            try:
                                                broadcast_to_ws(task_id, {
                                                    "type": "evidence_frame",
                                                    "data": ev_data,
                                                })
                                            except Exception:
                                                pass
                    except Exception as e:
                        print(f"[Detection] 林格曼计算异常: {e}")

                    boxes_out = [
                        [
                            t["bbox"]["x1"], t["bbox"]["y1"],
                            t["bbox"]["x2"], t["bbox"]["y2"],
                        ]
                        for t in targets
                    ]
                    scores_out = [t["confidence"] for t in targets]
                    max_level_rt = max(
                        ((t.get("ringelmann_level") or 0) for t in targets),
                        default=0.0,
                    )
                    image_url = (
                        f"/api/detection/result-image/{task_id}/{image_filename}"
                    )
                    ts_sec = frame_idx / max(1.0, float(fps or 25))

                    # 全量轻量索引（不可截断）
                    _ref = clean_out if clean_out is not None else annotated_out
                    _fh, _fw = (
                        _ref.shape[:2] if _ref is not None else (480, 640)
                    )
                    all_smoke_frames.append({
                        "frame_idx": frame_idx,
                        "timestamp": ts_sec,
                        "boxes": boxes_out,
                        "scores": scores_out,
                        "targets": targets,
                        "confidence": (
                            round(float(max(scores_out)), 4) if scores_out else 0
                        ),
                        "ringelmann_level": max_level_rt,
                        "image_path": image_path if os.path.isfile(image_path) else "",
                        "evidence_path": evidence_path_for_index,
                        "frame_w": int(_fw),
                        "frame_h": int(_fh),
                    })

                    # 滚动预览：交互检测才维护；静默批量跳过
                    if not silent_bulk:
                        recent_frames.append({
                            "frame_idx": frame_idx,
                            "image_path": image_path,
                            "boxes": boxes_out,
                            "scores": scores_out,
                            "targets": targets,
                        })
                        if len(recent_frames) > max_recent:
                            old = recent_frames.pop(0)
                            old_path = old.get("image_path") or ""
                            if old_path and os.path.isfile(old_path):
                                try:
                                    os.remove(old_path)
                                except OSError:
                                    pass

                        try:
                            broadcast_to_ws(task_id, {
                                "type": "frame_detected",
                                "data": {
                                    "frame_idx": frame_idx,
                                    "image_filename": image_filename,
                                    "image_url": image_url,
                                    "boxes": boxes_out,
                                    "scores": scores_out,
                                    "confidence": (
                                        round(float(max(scores_out)), 4)
                                        if scores_out else 0
                                    ),
                                    "ringelmann_level": max_level_rt,
                                    "targets": targets,
                                },
                            })
                        except Exception:
                            pass

                    with task_lock:
                        task = task_states.get(task_id)
                        if task:
                            task["smoke_frame_count"] = smoke_frame_count
                            if not silent_bulk:
                                clips = task.setdefault("smoke_clips", [])
                                clips.append({
                                    "id": f"frame_{frame_idx}",
                                    "frame_idx": frame_idx,
                                    "timestamp": ts_sec,
                                    "confidence": (
                                        round(float(max(scores_out)), 4)
                                        if scores_out else 0
                                    ),
                                    "ringelmann_level": max_level_rt,
                                    "ringelmannLevel": max_level_rt,
                                    "frame_url": image_url,
                                })
                                if len(clips) > 40:
                                    from services.gallery_sample import (
                                        select_typical_smoke_clips,
                                    )
                                    task["smoke_clips"] = select_typical_smoke_clips(clips)
                    print(
                        f"[Detection] 后处理完成 frame_idx={frame_idx}",
                        flush=True,
                    )
                
                except Exception as e:
                    print(f"[Detection] 后处理异常: {e}", flush=True)
                    traceback.print_exc()

            frame_idx += 1
        
        # 6. 生成检测结果
        last_idx = frame_idx
        print(f"[Detection] 检测完成: 总帧={last_idx}, 黑烟帧={smoke_frame_count}", flush=True)
        quality_summary = apply_smoke_readability_guard(
            quality_tracker.summarize(),
            smoke_frame_count=smoke_frame_count,
        )
        print(
            f"[Detection] 可判读状态={quality_summary.get('readabilityLabel')} "
            f"samples={quality_summary.get('sampleCount')} "
            f"smoke_guard={quality_summary.get('smokeGuardApplied', False)}",
            flush=True,
        )

        fps_val = 25.0
        video_name = ""
        evidence_frames = []
        detections = []
        max_level = 0.0

        with task_lock:
            task = task_states.get(task_id)
            if not task:
                return

            fps_val = float(task.get("fps") or 25) or 25.0
            video_name = task.get("video_name", "")
            evidence_candidates = list(task.get("evidence_frames", []))
            level_samples = [
                float(s.get("level") or 0)
                for s in (task.get("ringelmann_samples") or [])
                if float(s.get("level") or 0) > 0
            ]

            for rf in recent_frames:
                detections.append({
                    "frame_idx": rf["frame_idx"],
                    "image_filename": os.path.basename(rf["image_path"]),
                    "image_path": rf["image_path"],
                    "targets": rf.get("targets", [])
                })

            peak_level = 0.0
            for det in detections:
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
            # 对外仍用 ringelmann_max_level 字段，语义改为稳定等级（C）
            max_level = stable_level if stable_level > 0 else peak_level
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

            print(
                f"[Detection] 林格曼稳定等级={max_level:.2f} "
                f"峰值={peak_level:.2f} samples={len(level_samples)} "
                f"p={RINGELMANN_STABLE_PERCENTILE}",
                flush=True,
            )

            final_infer_fps = round(float(actual_infer_fps or detect_fps or 0), 1)
            result_json = {
                "video_name": video_name,
                "fps": fps_val,
                "video_fps": round(fps_val, 2),
                "detect_fps": round(float(detect_fps or 0), 2),
                "infer_fps": final_infer_fps,
                "total_frames": frame_idx,
                "total_detected_frames": smoke_frame_count,
                "detections": detections,
                "ringelmann_max_level": round(max_level, 2),
                "ringelmann_stable_level": round(max_level, 2),
                "ringelmann_peak_level": round(peak_level, 2),
                "readability": quality_summary,
            }
            json_path = os.path.join(output_dir, "detection_results.json")
            with open(json_path, "w", encoding="utf-8") as f:
                json.dump(result_json, f, ensure_ascii=False, indent=4)

            task["video_fps"] = round(fps_val, 2)
            task["detect_fps"] = round(float(detect_fps or 0), 2)
            task["infer_fps"] = final_infer_fps
            task["detection_result"] = {
                "video_name": video_name,
                "fps": fps_val,
                "video_fps": round(fps_val, 2),
                "detect_fps": round(float(detect_fps or 0), 2),
                "infer_fps": final_infer_fps,
                "total_frames": frame_idx,
                "total_detected_frames": smoke_frame_count,
                "output_json": json_path,
                "detections": detections,
                "statistics": {},
                "ringelmann_max_level": round(max_level, 2),
                "ringelmann_stable_level": round(max_level, 2),
                "ringelmann_peak_level": round(peak_level, 2),
                "readability": quality_summary,
            }
            task["evidence_frames"] = evidence_frames
            task["readability"] = quality_summary
            task["statistics"] = {}
            # 合成视频前先标记为收尾中，避免前端过早拉结果拿不到 clip
            task["status"] = "finalizing"
            task["progress"] = 95

        # 6b. 抽帧识牌（受系统配置「车牌识别」开关）/ 按车牌改目录名
        # 批量文件名 / HTTP / 手填 / 车检信号：禁止收尾 OCR 覆盖
        evidence_best_level = round(max_level, 2)
        old_output_dir = output_dir
        finalize_info = {}
        try:
            with task_lock:
                _task_snap = task_states.get(task_id) or {}
                _plate_now = (_task_snap.get("plate") or "").strip()
                _has_plate = is_clear_plate(_plate_now)
                _video_path = _task_snap.get("video_path") or video_path or ""
                _src_kind = str(_task_snap.get("source_kind") or "")
                _plate_src = str(_task_snap.get("plate_source") or "")
                _protect_ocr = (
                    _plate_src in (
                        "manual",
                        "batch_offline",
                        "http_watch",
                        "exchange",
                        "signal",
                    )
                    or _src_kind in ("batch_offline", "http_watch")
                    or bool(_task_snap.get("skip_platform_upload") and _plate_now)
                )
            if (
                (not _has_plate)
                and (not _protect_ocr)
                and is_plate_recognition_enabled()
                and _video_path
            ):
                try:
                    ocr_result = extract_plate_from_video(_video_path, task_id=task_id)
                    apply_video_ocr_result_to_task(task_id, ocr_result)
                except Exception as ocr_exc:
                    print(f"[Detection] 抽帧识牌异常: {ocr_exc}", flush=True)
            elif _protect_ocr and _plate_now:
                print(
                    f"[Detection] 跳过收尾OCR(保留{_plate_src or _src_kind}) "
                    f"task={task_id} plate={_plate_now}",
                    flush=True,
                )
            with task_lock:
                _has_plate = is_clear_plate((task_states.get(task_id) or {}).get("plate") or "")
            if _has_plate:
                finalize_info = finalize_video_task_plate_dir(task_id)
        except Exception as e:
            print(f"[Detection] 车牌目录改名异常: {e}", flush=True)
            finalize_info = {}
        final_dir = finalize_info.get("output_dir") or output_dir
        if final_dir and final_dir != output_dir:
            output_dir = final_dir
            for fr in all_smoke_frames:
                for key in ("image_path", "evidence_path"):
                    p = fr.get(key) or ""
                    if p:
                        fr[key] = reprefix_path(p, old_output_dir, output_dir)
        if finalize_info.get("renamed"):
            with task_lock:
                _t = task_states.get(task_id) or {}
                evidence_frames = _t.get("evidence_frames", evidence_frames)

        with task_lock:
            task = task_states.get(task_id)
            if not task:
                return
            task["evidence_best_level"] = evidence_best_level
            task["status"] = "finalizing"
            task["progress"] = 96
            video_name = task.get("video_name", video_name)
            video_path_for_cut = task.get("video_path") or video_path
            report_plate = (task.get("plate") or "").strip()
            report_plate_color = (task.get("plate_color") or "").strip() or "视频检测"
            skip_platform = bool(task.get("skip_platform_upload"))

        # 7. 多事件一事一报 + 平台 mock 上报 + 清理大批量帧
        clip_url = ""
        primary_report_id = None
        try:
            pipe = run_multi_event_report_pipeline(
                task_id=task_id,
                detect_method="video",
                session_output_dir=output_dir,
                all_smoke_frames=all_smoke_frames,
                fps=fps_val,
                total_frames=frame_idx,
                video_name=video_name,
                source_video=video_path_for_cut,
                segments_dir="",
                vlpn=report_plate,
                vlpn_color=report_plate_color if report_plate else "",
                readability=quality_summary,
                model_path=model_path,
                algorithm_snapshot=build_algorithm_snapshot(model_path),
                fallback_level=max_level,
                fallback_evidence_frames=evidence_frames,
                skip_platform_upload=skip_platform,
            )
            primary_report_id = pipe.get("primary_report_id")
            if primary_report_id is not None:
                with task_lock:
                    if task_id in task_states:
                        task_states[task_id]["report_id"] = primary_report_id
                        task_states[task_id]["report_ids"] = pipe.get("report_ids") or []
            # 详情短视频：有真实 clip 才挂 URL（无黑烟空台账不挂，避免前端一直转圈/404）
            try:
                clip_found = False
                for meta in (pipe.get("events") or pipe.get("packaged") or []):
                    cp = (meta or {}).get("clipPath") or ""
                    if cp and os.path.isfile(cp):
                        clip_found = True
                        with task_lock:
                            if task_id in task_states:
                                task_states[task_id]["clip_video_path"] = cp
                                task_states[task_id]["evidence_clip_path"] = cp
                        break
                if clip_found and primary_report_id is not None:
                    clip_url = (
                        f"/api/report/file/{primary_report_id}/黑烟典型片段.mp4"
                    )
                elif clip_found:
                    clip_url = f"/api/detection/clip/{task_id}"
            except Exception as path_exc:
                print(f"[Report] 回写 clip 路径失败: {path_exc}", flush=True)
            print(
                f"[Report] 视频多事件上报完成: task_id={task_id}, "
                f"events={pipe.get('event_count')}, "
                f"report_ids={pipe.get('report_ids')}, "
                f"plate={report_plate or '(空)'}",
                flush=True,
            )
            # 抽帧识牌 / 批量文件名车牌：收尾后再同步一次台账
            with task_lock:
                late = task_states.get(task_id) or {}
                late_plate = (late.get("plate") or "").strip()
                late_color = (late.get("plate_color") or "").strip() or "视频检测"
                force_plate = bool(
                    late.get("skip_platform_upload")
                    or late.get("source_kind") in ("batch_offline", "http_watch")
                    or late.get("plate_source") in ("manual", "batch_offline", "http_watch")
                )
            if late_plate and (force_plate or is_clear_plate(late_plate)):
                if update_report_plate_by_task(task_id, late_plate, late_color):
                    print(
                        f"[Report] 收尾补写车牌 task={task_id} plate={late_plate}",
                        flush=True,
                    )
            # 短片已写入 events/；仅删除 work_uploads 临时原片，不删 uploads 样例
            discard_uploaded_source(task_id, video_path_for_cut)
        except Exception as e:
            print(f"[Report] 多事件上报失败: {e}", flush=True)
            traceback.print_exc()

        with task_lock:
            task = task_states.get(task_id)
            if not task:
                return
            task["clip_video_url"] = clip_url
            task["status"] = "completed"
            task["progress"] = 100

        # 8. 推送完成消息
        broadcast_to_ws(task_id, {
            "type": "completed",
            "data": {
                "ringelmann_level": round(max_level, 2),
                "evidence_count": len(evidence_frames),
                "video_name": video_name,
                "total_frames": frame_idx,
                "smoke_frames": smoke_frame_count,
                "clip_video_url": clip_url,
                "report_id": primary_report_id,
                "video_fps": round(float(fps_val or 25), 2),
                "detect_fps": round(float(detect_fps or 0), 2),
                "infer_fps": round(float(actual_infer_fps or detect_fps or 0), 1),
                "readability_status": quality_summary.get("readabilityStatus"),
                "readability_label": quality_summary.get("readabilityLabel"),
            }
        })
        try:
            from services.exchange_pipeline import on_detect_completed
            on_detect_completed(task_id)
        except Exception as push_exc:
            print(f"[Exchange] 完成后处理失败: {push_exc}", flush=True)
    except Exception as e:
        print(f"[Detection] 异常: {e}")
        traceback.print_exc()
        with task_lock:
            task = task_states.get(task_id)
            if task and not task.get("reset_requested"):
                task["status"] = "error"
                task["error_message"] = str(e)
        broadcast_to_ws(task_id, {
            "type": "error",
            "data": {"message": str(e)}
        })
    finally:
        # 释放资源
        with task_lock:
            task = task_states.get(task_id)
            if task:
                task["model_loading"] = False
        if cap:
            try:
                cap.release()
            except Exception:
                pass
        if engine is not None:
            try:
                release_engine(
                    engine,
                    model_path=model_path,
                    conf_thresh=conf_thresh,
                    nms_thresh=nms_thresh,
                    keep=True,
                )
            except Exception as e:
                print(f"[Detection] 模型资源释放异常: {e}")
        if got_infer_slot:
            release_infer_slot()
        with task_lock:
            task = task_states.get(task_id)
            if task:
                task["engine"] = None
                task["ringelmann_engine"] = None
                if task.get("thread") is threading.current_thread():
                    task["thread"] = None
        print(f"[Detection] 资源清理完成 (task_id={task_id})", flush=True)
