"""车检信号驱动检测 + A4/A5 推送。

模式按「本条会话」detect_mode（来自信号 fxfs 或配置）：
- video：JC010 仅登记；JC020 入全局队列，NVR 按时间段回放 → 视频分析 → 推送。
- camera：JC010 后三线可并行实时拉流；JC020 停检并同步等收尾推送。
配置 detectMode=auto 时，每条 JC010 的 fxfs（1=摄像头，0=视频）决定走哪条路径。
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
import urllib.request
from typing import Any, Dict, List, Optional

import cv2

from config import SAMPLE_VIDEO_DIR, SERVER_PORT, find_model
from engines import is_inference_available, inference_unavailable_hint
from services.evidence import (
    build_named_session_output_dir,
    stop_task_and_wait,
)
from services.exchange_store import (
    FX_ERROR,
    FX_OK,
    FX_QUEUE,
    FX_RUNNING,
    FX_START,
    find_session_by_task,
    get_detect_mode,
    get_line_binding,
    get_session,
    load_exchange_config,
    save_session,
)
from services.report_store import get_reports_by_task
from services.state import (
    camera_stream_lock,
    camera_streams,
    nvr_configs,
    task_lock,
    task_states,
    yolo_config,
)
from services.vehicle_push import push_analysis


def _broadcast_noop(task_id, message):
    try:
        print(
            f"[Exchange] task={task_id} ws={message.get('type')}",
            flush=True,
        )
    except Exception:
        pass


def _api_json(method: str, path: str, payload: Optional[dict] = None, timeout: float = 30):
    url = f"http://127.0.0.1:{SERVER_PORT}{path}"
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw) if raw else {}


def resolve_sample_video(jcxbh: str) -> str:
    cfg = load_exchange_config()
    binding = get_line_binding(jcxbh)
    name = (
        (binding.get("sampleVideo") or "").strip()
        or str(cfg.get("defaultSampleVideo") or "").strip()
    )
    if not name:
        raise FileNotFoundError("未配置 sampleVideo / defaultSampleVideo")
    if os.path.isabs(name):
        path = name
    else:
        path = os.path.join(SAMPLE_VIDEO_DIR, name)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"样例视频不存在: {path}")
    return path


def _pick_nvr_by_id(nvr_id: Any, pool: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if nvr_id is None:
        return None
    for cfg in pool:
        if cfg.get("id") == nvr_id or str(cfg.get("id")) == str(nvr_id):
            return dict(cfg)
    for cfg in nvr_configs:
        if cfg.get("id") == nvr_id or str(cfg.get("id")) == str(nvr_id):
            return dict(cfg)
    return None


def resolve_nvr(jcxbh: str) -> Dict[str, Any]:
    """兼容旧调用：返回黑烟主摄（第 1 路）。"""
    nvrs = resolve_smoke_nvrs(jcxbh)
    if not nvrs:
        raise ValueError(f"检测线 {jcxbh} 未配置 NVR")
    return nvrs[0]


def resolve_smoke_nvrs(jcxbh: str) -> List[Dict[str, Any]]:
    """同线最多两路黑烟 NVR（并行检测）。

    优先级：lineBindings.nvrId / nvrId2 → yolo.default_nvr_id / default_nvr_id_2
    → 线 NVR 池前两台。
    """
    from services.line_store import get_line_nvr, get_line_yolo, normalize_line

    binding = get_line_binding(jcxbh)
    line = normalize_line(jcxbh)
    pool = list(get_line_nvr(line)) if line else []
    if not pool:
        pool = list(nvr_configs)
    yolo = get_line_yolo(line) if line else {}
    yolo = yolo if isinstance(yolo, dict) else {}

    id1 = binding.get("nvrId")
    if id1 is None:
        id1 = yolo.get("default_nvr_id")
    id2 = binding.get("nvrId2")
    if id2 is None:
        id2 = yolo.get("default_nvr_id_2")

    out: List[Dict[str, Any]] = []
    seen = set()

    def _add(item: Optional[Dict[str, Any]]) -> None:
        if not item:
            return
        key = str(item.get("id") or "")
        if key and key in seen:
            return
        if key:
            seen.add(key)
        out.append(item)

    _add(_pick_nvr_by_id(id1, pool))
    _add(_pick_nvr_by_id(id2, pool))
    if not out:
        for cfg in pool[:2]:
            _add(dict(cfg))
    if not out:
        raise ValueError(f"检测线 {jcxbh} 未配置黑烟 NVR")
    return out


def _collect_evidence_files(report: Dict[str, Any]) -> List[str]:
    files: List[str] = []
    output_dir = report.get("outputDir") or ""
    if not output_dir or not os.path.isdir(output_dir):
        return files
    from services.media_naming import collect_mp4_in_dir

    clip = report.get("clipVideoPath") or ""
    if clip and os.path.isfile(clip):
        files.append(clip)
    else:
        mp4s = collect_mp4_in_dir(output_dir)
        if mp4s:
            files.append(mp4s[0])
        else:
            for name in ("黑烟典型片段.mp4", "evidence_clip.mp4"):
                p = os.path.join(output_dir, name)
                if os.path.isfile(p):
                    files.append(p)
                    break
    detected = os.path.join(output_dir, "detected_images")
    if os.path.isdir(detected):
        pics = sorted(
            f for f in os.listdir(detected)
            if f.lower().endswith((".jpg", ".jpeg", ".png"))
        )
        for fname in pics[:6]:
            files.append(os.path.join(detected, fname))
    if len(files) <= 1:
        evidence_dir = os.path.join(output_dir, "evidence_frames")
        if os.path.isdir(evidence_dir):
            pics = sorted(
                f for f in os.listdir(evidence_dir)
                if f.lower().endswith((".jpg", ".jpeg", ".png"))
            )
            for fname in pics[:6]:
                files.append(os.path.join(evidence_dir, fname))
    return files


def push_session_result(slbh: str) -> Dict[str, Any]:
    cfg = load_exchange_config()
    if not cfg.get("autoPush", True):
        return {"ok": False, "message": "autoPush 已关闭"}
    session = get_session(slbh)
    if not session:
        return {"ok": False, "message": "受理不存在"}
    task_ids = list(session.get("task_ids") or [])
    primary = session.get("task_id") or ""
    if primary and primary not in task_ids:
        task_ids.insert(0, primary)
    reports: List[Dict[str, Any]] = []
    for tid in task_ids:
        if tid:
            reports.extend(get_reports_by_task(tid) or [])
    report = None
    if reports:
        # 双路黑烟：取林格曼更高的一路作为主推送；证据仍在各路 outputs/
        report = max(
            reports,
            key=lambda r: float(r.get("ringelmannLevel") or 0),
        )
    # 无报表也推一条（无黑烟）
    if report is None:
        report = {
            "vlpn": session.get("hphm") or "",
            "vlpn_color": "",
            "detectTime": (
                session.get("detect_start_time")
                or session.get("fxsj")
                or session.get("end_time")
                or ""
            ),
            "startTime": session.get("start_time") or "",
            "endTime": session.get("end_time") or "",
            "ringelmannLevel": 0,
            "readabilityLabel": "可判读",
            "detectMethod": (
                "camera"
                if str(session.get("detect_mode") or get_detect_mode()).strip().lower()
                == "camera"
                else "video"
            ),
            "reportData": {
                "StationCode": "",
                "Flow_K": 0,
                "ER1": 0,
                "ER2": 0,
                "ER3": 0,
                "ERA": 0,
                "EL": 1.0,
                "ED": 1,
                "VIN": session.get("clsbdh") or "",
            },
        }
    files = _collect_evidence_files(report) if report.get("outputDir") else []
    result = push_analysis(slbh, report=report, files=files)
    session = get_session(slbh) or session
    # 本机已有分析结果时，fxzt 一律记成功；A4/A5 失败只体现在 push_status
    # （车检未开 5001 Connection refused 时不应把整条判成 fxzt=11）
    has_local = bool(report) or bool(session.get("last_result"))
    if result.get("ok") or has_local:
        session["fxzt"] = FX_OK
    session["push_result"] = {
        "ok": result.get("ok"),
        "message": result.get("message"),
        "resultsUrl": result.get("resultsUrl"),
    }
    save_session(session)
    return result


def start_video_detect(session: Dict[str, Any], video_path: str = "") -> str:
    """启动本地视频文件检测。video_path 优先（NVR 回放落盘）；否则回退样例（仅联调）。"""
    from routes.detection import detection_worker

    # 车检优先：批量运行中则停止批量队列再测
    try:
        from services.batch_offline import prepare_foreground_start
        prepare_foreground_start(source="exchange")
    except Exception as batch_exc:
        print(f"[Exchange] 批量互斥处理跳过: {batch_exc}", flush=True)

    path = str(video_path or session.get("nvr_clip_path") or session.get("video_path") or "").strip()
    if not path or not os.path.isfile(path):
        path = resolve_sample_video(session.get("jcxbh") or "")
    video_path = path
    task_id = str(uuid.uuid4())[:8]
    cap = cv2.VideoCapture(video_path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    cap.release()
    video_fps = round(float(fps) or 25.0, 2)
    display_name = os.path.basename(video_path)
    _, output_dir = build_named_session_output_dir(display_name, fallback_id=task_id)

    from services.line_store import get_line_yolo, normalize_line
    line_key = normalize_line(session.get("jcxbh"))
    line_yolo = get_line_yolo(line_key) if line_key else {}
    model_file = (line_yolo or yolo_config).get("model_file", "")
    full_model_path = find_model(model_file)
    if not full_model_path:
        raise FileNotFoundError(f"模型未找到: {model_file}")
    if not is_inference_available():
        raise RuntimeError(inference_unavailable_hint())

    with task_lock:
        task_states[task_id] = {
            "status": "starting",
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
            "output_dir": output_dir,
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
            "start_frame": 0,
            "ws_lock": threading.Lock(),
            "ws_clients": [],
            "exchange_slbh": session.get("slbh"),
            "jcxbh": line_key,
            "line_yolo": line_yolo or {},
            "plate": session.get("hphm") or "",
            "plate_color": "视频检测",
            "plate_source": "exchange",
        }

    thread = threading.Thread(
        target=detection_worker,
        args=(task_id, full_model_path, output_dir, _broadcast_noop),
        daemon=True,
        name=f"exchange-video-{task_id}",
    )
    with task_lock:
        task_states[task_id]["thread"] = thread
        task_states[task_id]["pause_event"].clear()
    thread.start()
    return task_id


def _wait_stream_ready(stream_id: str, timeout_sec: float = 30) -> None:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        with camera_stream_lock:
            stream = camera_streams.get(stream_id) or {}
            if stream.get("cap") is not None and stream.get("status") in (
                "connected", "streaming", "running", "reconnecting"
            ):
                return
        time.sleep(0.5)
    raise RuntimeError(f"摄像头流连接超时 stream={stream_id}")


def _start_one_smoke_stream(nvr: Dict[str, Any], jcxbh: str) -> str:
    stream_resp = _api_json("POST", "/api/camera/stream/start", {
        "nvr_config_id": nvr.get("id"),
        "ip": nvr.get("ip"),
        "port": nvr.get("port", 554),
        "account": nvr.get("account"),
        "password": nvr.get("password"),
        "channel": nvr.get("channel", 1),
        "stream_type": nvr.get("streamType") or nvr.get("stream_type") or "main",
        "rtspUrl": nvr.get("rtspUrl") or "",
        "role": "smoke",
        "line": jcxbh or "",
    }, timeout=60)
    if stream_resp.get("status") != "ok":
        raise RuntimeError(
            stream_resp.get("message") or stream_resp.get("detail") or "拉流失败"
        )
    stream_id = stream_resp.get("stream_id")
    if not stream_id:
        raise RuntimeError("拉流未返回 stream_id")
    _wait_stream_ready(stream_id)
    return stream_id


def _start_one_smoke_detect(
    stream_id: str,
    jcxbh: str,
    session: Dict[str, Any],
    *,
    smoke_channel: int = 1,
    nvr: Optional[Dict[str, Any]] = None,
) -> str:
    detect_resp = _api_json("POST", "/api/camera/detect/start", {
        "stream_id": stream_id,
        "line": jcxbh or "",
        "source": "exchange",
        "exchange_slbh": session.get("slbh") or "",
        # 车检自动流：车牌以信号 HPHM 为准（不在此拉独立车牌流）
    }, timeout=60)
    if detect_resp.get("status") != "ok":
        raise RuntimeError(
            detect_resp.get("detail")
            or detect_resp.get("message")
            or detect_resp.get("error")
            or "摄像头检测启动失败"
        )
    task_id = detect_resp.get("task_id")
    if not task_id:
        raise RuntimeError("未返回检测 task_id")
    nvr = nvr if isinstance(nvr, dict) else {}
    with task_lock:
        task = task_states.get(task_id)
        if task:
            task["exchange_slbh"] = session.get("slbh")
            task["smoke_channel"] = int(smoke_channel or 1)
            task["nvr_id"] = nvr.get("id")
            task["channel_label"] = (
                f"通道{int(smoke_channel or 1)}"
                + (f"（ch{nvr.get('channel')}）" if nvr.get("channel") is not None else "")
            )
            # 车牌以车检开始信号为准
            if session.get("hphm"):
                task["plate"] = session.get("hphm")
                task["plate_source"] = "exchange"
                task["plate_color"] = session.get("hpzl") or task.get("plate_color") or ""
            if session.get("clsbdh"):
                task["clsbdh"] = session.get("clsbdh")
    return task_id


def start_camera_detect(session: Dict[str, Any]) -> str:
    """同线两路黑烟并行拉流+检测；返回主任务 id（第 1 路）。"""
    jcxbh = session.get("jcxbh") or ""
    nvrs = resolve_smoke_nvrs(jcxbh)
    stream_ids: List[str] = []
    started_nvrs: List[Dict[str, Any]] = []
    task_ids: List[str] = []
    errors: List[str] = []

    # 先并行拉流（串行 API 调用即可，两路 RTSP 各自建连）
    for idx, nvr in enumerate(nvrs):
        try:
            sid = _start_one_smoke_stream(nvr, jcxbh)
            stream_ids.append(sid)
            started_nvrs.append(nvr)
            print(
                f"[Exchange] 黑烟{idx + 1} 拉流成功 nvr={nvr.get('id')} stream={sid}",
                flush=True,
            )
        except Exception as exc:
            errors.append(f"黑烟{idx + 1}拉流失败: {exc}")
            print(f"[Exchange] {errors[-1]}", flush=True)

    if not stream_ids:
        raise RuntimeError("; ".join(errors) or "无可用黑烟摄像头")

    for idx, sid in enumerate(stream_ids):
        nvr = started_nvrs[idx] if idx < len(started_nvrs) else {}
        try:
            tid = _start_one_smoke_detect(
                sid, jcxbh, session, smoke_channel=idx + 1, nvr=nvr
            )
            task_ids.append(tid)
            print(
                f"[Exchange] 黑烟{idx + 1} 开检成功 stream={sid} task={tid}",
                flush=True,
            )
        except Exception as exc:
            errors.append(f"黑烟{idx + 1}开检失败: {exc}")
            print(f"[Exchange] {errors[-1]}", flush=True)

    if not task_ids:
        raise RuntimeError("; ".join(errors) or "双路开检均失败")

    session["stream_ids"] = stream_ids
    session["task_ids"] = task_ids
    session["stream_id"] = stream_ids[0]
    session["nvr_ids"] = [n.get("id") for n in nvrs[: len(stream_ids)]]
    if errors:
        session["detect_warn"] = "; ".join(errors)
    return task_ids[0]


def _run_start(slbh: str) -> None:
    """仅 camera 模式在 JC010 后调用：实时拉流分析（三线可并行）。"""
    session = get_session(slbh)
    if not session:
        return
    cfg = load_exchange_config()
    if not cfg.get("detectEnabled", True):
        print(f"[Exchange] detectEnabled=false，跳过开检 SLBH={slbh}", flush=True)
        return
    mode = str(session.get("detect_mode") or get_detect_mode()).strip().lower()
    if mode != "camera":
        print(f"[Exchange] video 模式 JC010 仅登记，不开检 SLBH={slbh}", flush=True)
        return
    try:
        session["detect_mode"] = mode
        session["fxzt"] = FX_RUNNING
        save_session(session)
        # 摄像头：真正开检时刻（非信号到达时刻；二次 JC010 只改 start_time 不重入此处）
        from services.exchange_store import mark_detect_started
        mark_detect_started(slbh)
        task_id = start_camera_detect(session)
        stream_ids = list(session.get("stream_ids") or [])
        task_ids = list(session.get("task_ids") or [])
        stream_id = session.get("stream_id")
        session = get_session(slbh) or session
        session["task_id"] = task_id
        if stream_id:
            session["stream_id"] = stream_id
        if stream_ids:
            session["stream_ids"] = stream_ids
        if task_ids:
            session["task_ids"] = task_ids
        session["fxzt"] = FX_RUNNING
        session["detect_error"] = ""
        save_session(session)
        print(
            f"[Exchange] 已开检 SLBH={slbh} mode=camera "
            f"tasks={task_ids or [task_id]} streams={stream_ids or [stream_id]}",
            flush=True,
        )
    except Exception as exc:
        session = get_session(slbh) or session
        session["fxzt"] = FX_ERROR
        session["detect_error"] = str(exc)
        save_session(session)
        print(f"[Exchange] 开检失败 SLBH={slbh}: {exc}", flush=True)


def _wait_task_done(task_id: str, timeout: float = 600) -> str:
    deadline = time.time() + timeout
    while time.time() < deadline:
        with task_lock:
            task = task_states.get(task_id) or {}
            status = task.get("status") or ""
        if status in ("completed", "error", "reset", "stopped"):
            return status
        time.sleep(1.0)
    return "timeout"


def _run_finish(slbh: str) -> None:
    session = get_session(slbh)
    if not session:
        return
    task_ids = list(session.get("task_ids") or [])
    primary = session.get("task_id") or ""
    if primary and primary not in task_ids:
        task_ids.insert(0, primary)
    mode = session.get("detect_mode") or get_detect_mode()
    try:
        any_error = False
        for task_id in task_ids:
            if not task_id:
                continue
            with task_lock:
                status = (task_states.get(task_id) or {}).get("status") or ""
            if status in ("starting", "running", "detecting", "paused", "finalizing"):
                stop_task_and_wait(task_id, reset=False, timeout=120)
            status = _wait_task_done(task_id, timeout=120)
            if status == "error":
                any_error = True
            elif status == "timeout":
                any_error = True
        # 双路其一失败时先记下；若后续仍能组出报表，push_session_result 会把 fxzt 纠回 10
        if any_error:
            session = get_session(slbh) or session
            session["detect_error"] = (
                session.get("detect_error") or "停检时存在任务异常/超时"
            )
            session["fxzt"] = FX_ERROR
            save_session(session)
        else:
            time.sleep(1.5)
        if mode == "camera":
            stream_ids = list(session.get("stream_ids") or [])
            sid0 = session.get("stream_id")
            if sid0 and sid0 not in stream_ids:
                stream_ids.insert(0, sid0)
            for sid in stream_ids:
                if not sid:
                    continue
                try:
                    _api_json("POST", "/api/camera/stream/stop", {
                        "stream_id": sid,
                    }, timeout=30)
                except Exception as exc:
                    print(f"[Exchange] 停流失败 stream={sid}: {exc}", flush=True)
        push_session_result(slbh)
    except Exception as exc:
        session = get_session(slbh) or session
        session["fxzt"] = FX_ERROR
        session["detect_error"] = str(exc)
        save_session(session)
        print(f"[Exchange] 结束流程失败 SLBH={slbh}: {exc}", flush=True)


def schedule_start_detect(slbh: str) -> None:
    """camera：后台开检；video：JC010 不入队分析。按会话 detect_mode 判断。"""
    session = get_session(slbh)
    mode = str(
        (session or {}).get("detect_mode") or get_detect_mode()
    ).strip().lower()
    if mode != "camera":
        return
    threading.Thread(
        target=_run_start,
        args=(slbh,),
        daemon=True,
        name=f"exchange-start-{slbh[-8:]}",
    ).start()


def schedule_finish_detect(slbh: str) -> None:
    threading.Thread(
        target=_run_finish,
        args=(slbh,),
        daemon=True,
        name=f"exchange-finish-{slbh[-8:]}",
    ).start()


def finish_detect_and_wait(slbh: str) -> Dict[str, Any]:
    """JC020 收尾：

    - video（默认）：仅入全局队列后立即返回；Worker 串行下片/分析/推送，
      车检用心跳查 fxzt=10/11。配置 videoJc020Async=false 可恢复同步等待。
    - camera：停流并同步等本条收尾推送完成（通常较短）。
    """
    session = get_session(slbh)
    if not session:
        return {"ok": False, "message": "受理不存在"}
    mode = str(session.get("detect_mode") or get_detect_mode()).strip().lower()

    if mode == "video":
        cfg = load_exchange_config()
        async_end = str(cfg.get("videoJc020Async", True)).lower() not in (
            "0", "false", "no", "off",
        )
        # finish_session 已置 FXZT=1
        if session.get("fxzt") not in (FX_START, FX_RUNNING, FX_QUEUE):
            session["fxzt"] = FX_START
            save_session(session)
        if async_end:
            from services.video_job_queue import enqueue_video_job
            return enqueue_video_job(slbh)
        from services.video_job_queue import enqueue_and_wait
        return enqueue_and_wait(slbh)

    # camera：同步执行收尾（与原先异步 _run_finish 相同逻辑）
    _run_finish(slbh)
    session = get_session(slbh) or session
    return {
        "ok": session.get("fxzt") == FX_OK,
        "slbh": slbh,
        "fxzt": session.get("fxzt"),
        "message": session.get("detect_error") or "",
    }


def on_detect_completed(task_id: str) -> None:
    """检测线程正常完成后调用：若尚未因 JC020 推送，则自动推一次。"""
    session = find_session_by_task(task_id)
    if not session:
        with task_lock:
            slbh = (task_states.get(task_id) or {}).get("exchange_slbh") or ""
        if slbh:
            session = get_session(slbh)
    if not session:
        return
    if session.get("push_status") == "success":
        return
    # video 队列会在 JC020 等待路径里自行推送；无结束时间不推
    if not session.get("end_time"):
        cfg = load_exchange_config()
        if str(cfg.get("pushBeforeEnd") or "").lower() in ("1", "true", "yes"):
            push_session_result(session["slbh"])
        return
    # camera 模式：_run_finish / finish_detect_and_wait 也会推；这里防重复
    mode = str(session.get("detect_mode") or get_detect_mode()).strip().lower()
    if mode == "video":
        return
    push_session_result(session["slbh"])
