"""车牌识别路由"""
import os
import json
from datetime import datetime
from flask import request, jsonify

from services.state import task_states, task_lock, camera_streams, camera_stream_lock
from services.plate_recognizer import (
    is_clear_plate, ocr_backends_available, apply_plate_to_task,
    normalize_plate_roi, DEFAULT_PLATE_ROI, extract_plate_from_video,
    apply_video_ocr_result_to_task, finalize_video_task_plate_dir,
)
from services.report_store import update_report_plate_by_task
from services.exchange_store import is_plate_recognition_enabled


def register_plate_routes(app):
    """注册车牌识别相关路由"""

    @app.route("/api/plate/save", methods=["POST"])
    def save_plate_info():
        """保存车牌信息到 JSON 文件（视频测试和摄像头检测分开存储）

        重要：只同步到请求指定的 task_id / task_ids。
        禁止把一次手填车牌广播到内存里所有历史视频/摄像头任务，
        否则上报列表会出现「全部变成同一个车牌」。
        """
        data = request.get_json(silent=True) or {}
        mode = data.get("mode", "video")
        # 与 report_store 统一：backend/data/
        data_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
        os.makedirs(data_dir, exist_ok=True)
        file_path = os.path.join(data_dir, f"plate_{mode}.json")

        plate_data = {
            "plate": data.get("plate", ""),
            "plateColor": data.get("plateColor", ""),
            "updatedAt": datetime.now().isoformat()
        }
        try:
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump(plate_data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            return jsonify({"code": -1, "msg": f"保存失败: {e}"})

        plate_val = (plate_data["plate"] or "").strip()
        color_val = plate_data.get("plateColor") or ""
        # 用户点「保存车牌」即信任：同步到指定任务与其上报记录
        # （不再要求 is_clear_plate；OCR 路径仍自行校验）
        if plate_val:
            try:
                explicit: list = []
                one = str(data.get("task_id") or "").strip()
                if one:
                    explicit.append(one)
                raw_ids = data.get("task_ids") or []
                if isinstance(raw_ids, (list, tuple)):
                    for x in raw_ids:
                        s = str(x or "").strip()
                        if s and s not in explicit:
                            explicit.append(s)

                if explicit:
                    targets = list(explicit)
                elif mode == "camera":
                    # 未传 task_id：仅同步「正在检测」的摄像头任务，不含已完成历史
                    with task_lock:
                        targets = [
                            tid for tid, t in task_states.items()
                            if t.get("status") in ("detecting", "finalizing")
                            and t.get("stream_id")
                        ]
                else:
                    # 视频测试未传 task_id：只写 plate_video.json，不改任何任务/台账
                    targets = []

                for tid in targets:
                    if tid not in task_states:
                        # 任务已不在内存：仍按 task_id 纠正已入库上报
                        try:
                            update_report_plate_by_task(tid, plate_val, color_val)
                        except Exception as exc:
                            print(f"[Plate] update_report_plate 失败 tid={tid}: {exc}", flush=True)
                        continue
                    try:
                        # 国标车牌走完整流程；非国标（测试号/文件名）直接写入任务字段
                        applied = apply_plate_to_task(
                            tid, plate_val, color_val, source="manual"
                        )
                        if not applied:
                            with task_lock:
                                t = task_states.get(tid)
                                if t is not None:
                                    t["plate"] = plate_val
                                    t["plate_color"] = color_val or t.get("plate_color") or ""
                                    t["plate_source"] = "manual"
                    except Exception as exc:
                        print(f"[Plate] apply_plate_to_task 失败 tid={tid}: {exc}", flush=True)
                    try:
                        update_report_plate_by_task(tid, plate_val, color_val)
                    except Exception as exc:
                        print(f"[Plate] update_report_plate 失败 tid={tid}: {exc}", flush=True)
            except Exception as exc:
                print(f"[Plate] 同步任务车牌失败（文件已保存）: {exc}", flush=True)
        return jsonify({"code": 0, "msg": "保存成功"})


    @app.route("/api/plate/load", methods=["GET"])
    def load_plate_info():
        """加载车牌信息"""
        mode = request.args.get("mode", "video")
        data_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
        file_path = os.path.join(data_dir, f"plate_{mode}.json")
        if os.path.exists(file_path):
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    plate_data = json.load(f)
                return jsonify({"code": 0, "data": plate_data})
            except Exception as e:
                return jsonify({"code": -1, "msg": f"加载失败: {e}"})
        return jsonify({"code": 0, "data": {"plate": "", "plateColor": ""}})


    @app.route("/api/video/extract-plate", methods=["POST"])
    def video_extract_plate():
        """开始检测后从上传视频抽帧识别车牌（左下角优先，全屏兜底）。

        请求体：{"task_id": "xxxx"}
        返回：{"status": "ok", "data": {plate, plateColor, source, samples, reason}}
        """
        if not is_plate_recognition_enabled():
            return jsonify({
                "status": "error",
                "message": "车牌识别功能已关闭；请在系统配置中开启",
            }), 400
        data = request.get_json(silent=True) or {}
        task_id = (data.get("task_id") or "").strip()
        if not task_id:
            return jsonify({"status": "error", "message": "缺少 task_id"}), 400

        with task_lock:
            task = task_states.get(task_id)
            video_path = (task or {}).get("video_path") or ""
            existing = ((task or {}).get("plate") or "").strip()
        if not task:
            return jsonify({"status": "error", "message": "无效的任务ID"}), 404
        if not video_path or not os.path.isfile(video_path):
            return jsonify({"status": "error", "message": "视频文件不存在"}), 404

        if is_clear_plate(existing):
            with task_lock:
                color = (task_states.get(task_id) or {}).get("plate_color") or "视频检测"
            try:
                update_report_plate_by_task(task_id, existing, color)
            except Exception as exc:
                print(f"[PlateOCR] 缓存车牌回写上报失败: {exc}")
            return jsonify({
                "status": "ok",
                "data": {
                    "plate": existing,
                    "plateColor": color,
                    "source": "cached",
                    "samples": 0,
                    "hits": 0,
                    "reason": "ok",
                },
            })

        try:
            result = extract_plate_from_video(video_path, task_id=task_id)
        except Exception as exc:
            print(f"[PlateOCR] 视频车牌识别失败 task={task_id}: {exc}")
            return jsonify({"status": "error", "message": f"车牌识别失败: {exc}"}), 500

        if not (result.get("plate") or "").strip():
            result["plate"] = "无车牌"
            result["plateColor"] = result.get("plateColor") or "视频检测"
            result["reason"] = result.get("reason") or "not_found"

        result = apply_video_ocr_result_to_task(task_id, result)
        print(
            f"[PlateOCR] 视频识牌完成 task={task_id} plate={result.get('plate')} "
            f"source={result.get('source')} samples={result.get('samples')} "
            f"hits={result.get('hits')} reason={result.get('reason')}"
        )
        return jsonify({"status": "ok", "data": result})


    @app.route("/api/plate/ocr-status", methods=["GET"])
    def plate_ocr_status():
        """查询车牌 OCR 后端与当前任务/流上的车牌状态。

        参数：
          task_id   — 检测任务（可选）
          stream_id — 车牌拉流 id（可选，用于无检测时的预览识牌）
        """
        task_id = request.args.get("task_id", "")
        stream_id = request.args.get("stream_id", "")
        info = {
            "backends": ocr_backends_available(),
            "plate": "",
            "plateColor": "",
            "output_dir": "",
            "source": "",
            "plate_time": "",
            "history": [],
            "ocr_running": False,
            "stream_id": stream_id or "",
        }
        if stream_id:
            with camera_stream_lock:
                stream = camera_streams.get(stream_id) or {}
                worker = stream.get("plate_ocr_worker")
                alive = bool(
                    worker
                    and getattr(worker, "_thread", None)
                    and worker._thread.is_alive()
                )
                info.update({
                    "plate": stream.get("plate") or "",
                    "plateColor": stream.get("plate_color") or "",
                    "source": stream.get("plate_source") or "",
                    "plate_time": stream.get("plate_time") or "",
                    "history": list(stream.get("plate_history") or []),
                    "ocr_running": alive,
                    "role": stream.get("role") or "",
                    "ocr_raw": stream.get("plate_ocr_raw") or "",
                    "ocr_last_try": stream.get("plate_ocr_last_try") or "",
                    "ocr_miss": bool(stream.get("plate_ocr_miss")),
                    "ocr_blur": stream.get("plate_ocr_blur", 0),
                    "ocr_blur_ok": stream.get("plate_ocr_blur_ok", True),
                    "ocr_score": stream.get("plate_ocr_score", 0),
                    "ocr_reason": stream.get("plate_ocr_reason") or "",
                    "ocr_pending": stream.get("plate_ocr_pending") or "",
                    "ocr_pending_hits": stream.get("plate_ocr_pending_hits") or 0,
                    "ocr_hint": stream.get("plate_ocr_hint") or "",
                    "ocr_done": bool(stream.get("plate_ocr_done")),
                    "plate_roi": normalize_plate_roi(
                        stream.get("plate_roi") or DEFAULT_PLATE_ROI
                    ),
                })
        if task_id:
            with task_lock:
                task = task_states.get(task_id) or {}
                # 任务上的车牌优先覆盖展示
                if task.get("plate"):
                    info.update({
                        "plate": task.get("plate") or "",
                        "plateColor": task.get("plate_color") or "",
                        "output_dir": task.get("output_dir") or "",
                        "source": task.get("plate_source") or "",
                        "plate_time": task.get("plate_time") or "",
                    })
        return jsonify({"status": "ok", "data": info})


    @app.route("/api/plate/roi", methods=["GET", "POST"])
    def plate_roi():
        """获取 / 设置车牌 OCR 检测框（归一化坐标 x,y,w,h ∈ [0,1]）。"""
        if request.method == "GET":
            stream_id = request.args.get("stream_id", "")
            if not stream_id:
                return jsonify({"status": "error", "message": "缺少 stream_id"}), 400
            with camera_stream_lock:
                stream = camera_streams.get(stream_id)
                if not stream:
                    return jsonify({"status": "error", "message": "流不存在"}), 404
                roi = normalize_plate_roi(stream.get("plate_roi") or DEFAULT_PLATE_ROI)
                stream["plate_roi"] = roi
            return jsonify({"status": "ok", "data": {"stream_id": stream_id, "roi": roi}})

        data = request.get_json(silent=True) or {}
        stream_id = data.get("stream_id") or ""
        if not stream_id:
            return jsonify({"status": "error", "message": "缺少 stream_id"}), 400
        roi = normalize_plate_roi(data.get("roi") or data)
        with camera_stream_lock:
            stream = camera_streams.get(stream_id)
            if not stream:
                return jsonify({"status": "error", "message": "流不存在"}), 404
            stream["plate_roi"] = roi
        print(f"[PlateOCR] 更新检测框 stream={stream_id} roi={roi}", flush=True)
        return jsonify({"status": "ok", "data": {"stream_id": stream_id, "roi": roi}})


