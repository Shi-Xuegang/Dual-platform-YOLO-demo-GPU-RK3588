"""按文档 A4/A5 向车检 HTTP 推送结果/影像。

地址由 exchange_config 拼出，例如：
  A4 http://192.168.40.88:19003/vehicle-smoke/works/v1/smoke/results
  A5 http://192.168.40.88:19003/vehicle-smoke/works/v1/file/upload
不写对方库。本机结果仍在 outputs/。

A4：固定 16 业务字段 + 附加 media[]（本机可访问 HTTP URL）。
A5：multipart 上传文件本体，并附带 fileUrl（同一文件的本机 HTTP 地址）。
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.request
from typing import Any, Dict, List, Optional

from services.exchange_store import (
    FXFS_CAMERA,
    get_session,
    load_exchange_config,
    save_session,
    vehicle_results_url,
    vehicle_upload_url,
)
from services.station_config import load_station_config

try:
    from business_log import blog
except Exception:  # pragma: no cover
    def blog(module, event, msg="", **fields):  # type: ignore
        print(f"[{module}] {event} {msg}", flush=True)


# 回传分项状态（对外语义名，避免 a4/a5 代号）
# pending=待回传 success=已回传 failed=失败 skipped=无需回传（无影像）
ST_PENDING = "pending"
ST_SUCCESS = "success"
ST_FAILED = "failed"
ST_SKIPPED = "skipped"
# 总览：partial=结果已回传、影像未齐
ST_PARTIAL = "partial"

_retry_worker_started = False
_scheduled_lock = threading.Lock()
_scheduled_slbh: set = set()


# 文档 A4 固定 16 字段（业务键不可删）；其后可附加 media
A4_FIELD_KEYS = (
    "HPHM", "HPYS", "CLSBDH", "JCSJ", "JCFS", "JCZBM",
    "LMGDJ", "KPDZT", "GXSXS", "PFPD",
    "PFJG1", "PFJG2", "PFJG3", "PJJG", "PFXZ", "SLBH",
)


def collect_media_for_push(slbh: str, report_id: int = 0) -> List[Dict[str, str]]:
    """本机检测证据 → 车检可访问的 http URL 列表（type / name / url / path）。"""
    items: List[Dict[str, Any]] = []
    try:
        from services.heiyan_db import list_media_items
        items = list_media_items(slbh=slbh, report_id=int(report_id or 0))
    except Exception as exc:
        print(f"[VehiclePush] 收集媒体 URL 失败: {exc}", flush=True)
        items = []
    out: List[Dict[str, str]] = []
    seen: set = set()
    for item in items or []:
        url = str(item.get("url") or "").strip()
        path = str(item.get("path") or "").strip()
        key = url or path
        if not key or key in seen:
            continue
        seen.add(key)
        name = os.path.basename(path) if path else (url.rsplit("/", 1)[-1] if url else "")
        out.append({
            "type": str(item.get("type") or ""),
            "name": name,
            "url": url,
            "path": path,
        })
    return out


def _text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _num_text(value: Any) -> str:
    if value is None or value == "":
        return ""
    try:
        return f"{float(value):.2f}"
    except (TypeError, ValueError):
        return _text(value)


def _normalize_jcsj(value: Any) -> str:
    """检测时间统一为 YYYY-MM-DD HH:MM:SS（能解析则规范化，否则原样截断）。"""
    raw = _text(value).replace("T", " ").replace("/", "-")
    if not raw:
        return ""
    # 已是 19 位标准格式
    if len(raw) >= 19 and raw[4] == "-" and raw[10] == " ":
        return raw[:19]
    digits = "".join(ch for ch in raw if ch.isdigit())
    if len(digits) >= 14:
        return (
            f"{digits[0:4]}-{digits[4:6]}-{digits[6:8]} "
            f"{digits[8:10]}:{digits[10:12]}:{digits[12:14]}"
        )
    return raw[:19]


def build_result_body(
    session: Dict[str, Any],
    result: Optional[Dict[str, Any]] = None,
    report: Optional[Dict[str, Any]] = None,
    media: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """组装 A4：固定 16 业务键 + media（本机可访问的证据 URL 列表）。

    media 项：{type, name, url}。无证据时 media=[]。
    """
    result = result or {}
    report = report or {}
    rd = report.get("reportData") if isinstance(report.get("reportData"), dict) else {}
    station = load_station_config()

    fxfs = _text(session.get("fxfs") or "")
    if fxfs == FXFS_CAMERA:
        jcfs = "摄像头"
    elif fxfs == "0":
        jcfs = "视频检测"
    else:
        method = _text(report.get("detectMethod"))
        jcfs = "摄像头" if method == "camera" else "视频检测"

    readability = _text(report.get("readabilityLabel") or rd.get("ReadabilityStatus"))
    if readability in ("readable", "可判读"):
        readability = "可判读"
    elif readability in ("unreadable", "limited", "不可判读"):
        readability = "不可判读"

    ed = rd.get("ED")
    if ed in (1, "1", "合格"):
        pfpd = "合格"
    elif ed in (0, "0", "不合格"):
        pfpd = "不合格"
    else:
        pfpd = ""

    raw = {
        "HPHM": _text(result.get("HPHM") or report.get("vlpn") or session.get("hphm")),
        "HPYS": _text(result.get("HPYS") or report.get("vlpn_color") or session.get("hpys")),
        "CLSBDH": _text(result.get("CLSBDH") or session.get("clsbdh") or rd.get("VIN")),
        "JCSJ": _normalize_jcsj(
            result.get("JCSJ") or report.get("detectTime") or session.get("end_time") or session.get("fxsj")
        ),
        "JCFS": _text(result.get("JCFS") or jcfs),
        "JCZBM": _text(result.get("JCZBM") or rd.get("StationCode") or station.get("stationCode")),
        "LMGDJ": _num_text(
            result.get("LMGDJ") if result.get("LMGDJ") not in (None, "")
            else report.get("ringelmannLevel") or rd.get("RingelmannLevel")
        ),
        "KPDZT": _text(result.get("KPDZT") or readability),
        "GXSXS": _num_text(
            result.get("GXSXS") if result.get("GXSXS") not in (None, "") else rd.get("Flow_K")
        ),
        "PFPD": _text(result.get("PFPD") or pfpd),
        "PFJG1": _num_text(
            result.get("PFJG1") if result.get("PFJG1") not in (None, "") else rd.get("ER1")
        ),
        "PFJG2": _num_text(
            result.get("PFJG2") if result.get("PFJG2") not in (None, "") else rd.get("ER2")
        ),
        "PFJG3": _num_text(
            result.get("PFJG3") if result.get("PFJG3") not in (None, "") else rd.get("ER3")
        ),
        "PJJG": _num_text(
            result.get("PJJG") if result.get("PJJG") not in (None, "") else rd.get("ERA")
        ),
        "PFXZ": _num_text(
            result.get("PFXZ") if result.get("PFXZ") not in (None, "") else rd.get("EL")
        ),
        "SLBH": _text(session.get("slbh") or result.get("SLBH")),
    }
    body: Dict[str, Any] = {k: raw.get(k, "") for k in A4_FIELD_KEYS}
    # 额外：证据可访问 URL（不替代 A5 文件上传；不对外暴露磁盘 path）
    if media is None:
        raw_media = collect_media_for_push(_text(session.get("slbh") or result.get("SLBH")))
        media = [
            {"type": m.get("type") or "", "name": m.get("name") or "", "url": m.get("url") or ""}
            for m in raw_media
            if str(m.get("url") or "").strip()
        ]
    body["media"] = list(media or [])
    return body


def _auth_headers() -> Dict[str, str]:
    """出站 JWT（可配）；取票失败时打日志但不阻断——由车检侧决定是否拒收。"""
    try:
        from services.outbound_auth import authorization_header_value

        value, err = authorization_header_value()
        if err:
            print(f"[VehiclePush] 出站 Authorization 未就绪: {err}", flush=True)
        if value:
            return {"Authorization": value}
    except Exception as exc:
        print(f"[VehiclePush] 出站 Authorization 异常: {exc}", flush=True)
    return {}


def _post_json(url: str, payload: Dict[str, Any], timeout: float) -> Dict[str, Any]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json; charset=utf-8"}
    headers.update(_auth_headers())
    req = urllib.request.Request(
        url,
        data=body,
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        try:
            data = json.loads(raw) if raw else {}
        except Exception:
            data = {"raw": raw}
        return {"ok": True, "response": data}


def _post_file(
    url: str,
    file_path: str,
    timeout: float,
    slbh: str,
    file_url: str = "",
    media_type: str = "",
) -> Dict[str, Any]:
    """A5：上传文件本体，并附带本机可访问 URL（fileUrl）供车检落库对照。"""
    filename = os.path.basename(file_path)
    boundary = "----SmokeExchangeBoundary"
    with open(file_path, "rb") as f:
        file_bytes = f.read()

    def part(name: str, value: str) -> bytes:
        return (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{value}\r\n"
        ).encode("utf-8")

    file_head = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode("utf-8")
    tail = f"\r\n--{boundary}--\r\n".encode("utf-8")
    extra = b""
    if file_url:
        extra += part("fileUrl", file_url)
    if media_type:
        extra += part("mediaType", media_type)
    if filename:
        extra += part("fileName", filename)
    payload = part("SLBH", slbh) + extra + file_head + file_bytes + tail
    headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    headers.update(_auth_headers())
    req = urllib.request.Request(
        url,
        data=payload,
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return {"ok": True, "response": raw}


def _compose_overall(result_st: str, media_st: str) -> tuple:
    """合成总览状态与说明。"""
    if result_st == ST_FAILED:
        return ST_FAILED, "结果回传失败"
    if result_st == ST_SUCCESS:
        if media_st in (ST_SUCCESS,):
            return ST_SUCCESS, "结果与影像已回传"
        if media_st in (ST_SKIPPED, ""):
            return ST_SUCCESS, "结果已回传（无影像）"
        if media_st == ST_FAILED:
            return ST_PARTIAL, "结果已回传，影像待补传"
        if media_st == ST_PENDING:
            return ST_PARTIAL, "结果已回传，影像待回传"
    if result_st in ("", ST_PENDING) and media_st == ST_FAILED:
        return ST_FAILED, "影像回传失败"
    return ST_PENDING, "待回传"


def _persist_delivery(
    session: Dict[str, Any],
    *,
    result_status: str,
    result_message: str,
    media_status: str,
    media_message: str,
    body: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    overall, overall_msg = _compose_overall(result_status, media_status)
    # 分项说明优先拼进总览，便于一眼看懂
    if result_status == ST_FAILED and result_message:
        overall_msg = result_message
    elif media_status == ST_FAILED and media_message and overall == ST_PARTIAL:
        overall_msg = f"结果已回传，影像失败: {media_message}"
    elif media_status == ST_FAILED and media_message and overall == ST_FAILED:
        overall_msg = media_message

    session["result_status"] = result_status
    session["result_message"] = result_message
    session["media_status"] = media_status
    session["media_message"] = media_message
    session["push_status"] = overall
    session["push_message"] = overall_msg
    if overall == ST_SUCCESS:
        session["fxzt"] = "10"
    if body is not None:
        session["last_result"] = body
    save_session(session)
    try:
        from services.heiyan_db import update_push_status
        update_push_status(
            str(session.get("slbh") or ""),
            overall,
            overall_msg,
            fxzt=session.get("fxzt") or "",
            result_status=result_status,
            result_message=result_message,
            media_status=media_status,
            media_message=media_message,
        )
    except Exception:
        pass
    _sync_report_push_status(str(session.get("slbh") or ""), overall, overall_msg)
    return {
        "status": overall,
        "message": overall_msg,
        "result": {"status": result_status, "message": result_message},
        "media": {"status": media_status, "message": media_message},
    }


def push_analysis(
    slbh: str,
    result: Optional[Dict[str, Any]] = None,
    report: Optional[Dict[str, Any]] = None,
    files: Optional[List[str]] = None,
    *,
    media_only: bool = False,
    schedule_retry_on_fail: bool = True,
) -> Dict[str, Any]:
    """回传结果（A4）与影像（A5）。优先 MySQL；失败不改磁盘结果。

    media_only=True：结果已成功时只补传影像，避免重复灌结果。
    """
    session = get_session(slbh)
    if not session:
        return {"ok": False, "message": "受理不存在"}

    cfg = load_exchange_config()
    timeout = float(cfg.get("timeoutSec") or 15)

    db_result = None
    db_files: List[str] = []
    media_items: List[Dict[str, str]] = []
    report_id = 0
    try:
        from services.heiyan_db import get_result_a4_by_slbh, list_media_paths
        db_result = get_result_a4_by_slbh(slbh)
        if db_result and db_result.get("_report_id"):
            report_id = int(db_result["_report_id"])
            db_files = list_media_paths(report_id=report_id)
        if not db_files:
            db_files = list_media_paths(slbh=slbh)
    except Exception as exc:
        blog(
            "vehicle_push",
            "mysql.fallback",
            "读 MySQL 失败，回退内存/报表",
            level="WARNING",
            slbh=slbh,
            error=str(exc),
        )

    merge_result = dict(db_result or {})
    merge_result.pop("_report_id", None)
    if result:
        merge_result.update({k: v for k, v in result.items() if v not in (None, "")})

    media_items = collect_media_for_push(slbh, report_id=report_id)
    # A4 只带可访问 URL（不暴露本机磁盘 path）
    media_for_a4 = [
        {"type": m.get("type") or "", "name": m.get("name") or "", "url": m.get("url") or ""}
        for m in media_items
        if str(m.get("url") or "").strip()
    ]
    path_to_meta = {
        os.path.realpath(m["path"]): m
        for m in media_items
        if m.get("path") and os.path.isfile(m["path"])
    }

    body = build_result_body(session, merge_result, report, media=media_for_a4)
    upload_files = list(files or [])
    if not upload_files and db_files:
        upload_files = db_files

    # 结果已成功则默认可只补影像
    prev_result_ok = str(session.get("result_status") or "") == ST_SUCCESS
    if not media_only and prev_result_ok and str(session.get("media_status") or "") == ST_FAILED:
        media_only = True

    results_url = vehicle_results_url()
    upload_url = vehicle_upload_url()
    out: Dict[str, Any] = {
        "slbh": slbh,
        "resultsUrl": results_url,
        "uploadUrl": upload_url,
        "result": body,
        "files": [],
        "mediaOnly": media_only,
    }

    try:
        from services.heiyan_db import bump_push_retry
        out["pushRetry"] = bump_push_retry(slbh)
    except Exception:
        out["pushRetry"] = 0

    result_st = str(session.get("result_status") or "")
    result_msg = str(session.get("result_message") or "")
    media_st = ST_PENDING
    media_msg = ""

    if not media_only:
        try:
            sent = _post_json(results_url, body, timeout)
            out["resultResponse"] = sent.get("response")
            result_st, result_msg = ST_SUCCESS, "已回传"
        except Exception as exc:
            result_st, result_msg = ST_FAILED, f"结果回传失败: {exc}"
            delivery = _persist_delivery(
                session,
                result_status=result_st,
                result_message=result_msg,
                media_status=ST_PENDING,
                media_message="结果未成功，影像未尝试",
                body=body,
            )
            out["ok"] = False
            out["message"] = delivery["message"]
            out["delivery"] = delivery
            blog(
                "vehicle_push",
                "push.result_fail",
                "结果回传失败",
                level="ERROR",
                slbh=slbh,
                error=result_msg,
                retry=out.get("pushRetry"),
            )
            if schedule_retry_on_fail:
                schedule_push_retry(slbh)
            return out
    else:
        result_st = ST_SUCCESS if prev_result_ok else result_st or ST_SUCCESS
        result_msg = result_msg or "已回传（本次仅补影像）"

    if not upload_files:
        media_st, media_msg = ST_SKIPPED, "无影像文件"
    else:
        for path in upload_files:
            if not path or not os.path.isfile(path):
                out["files"].append({"path": path, "ok": False, "message": "文件不存在"})
                continue
            meta = path_to_meta.get(os.path.realpath(path)) or {}
            file_url = str(meta.get("url") or "").strip()
            media_type = str(meta.get("type") or "").strip()
            try:
                uploaded = _post_file(
                    upload_url,
                    path,
                    timeout,
                    slbh,
                    file_url=file_url,
                    media_type=media_type,
                )
                out["files"].append({
                    "path": path,
                    "url": file_url,
                    "ok": True,
                    "response": uploaded.get("response"),
                })
            except Exception as exc:
                out["files"].append({
                    "path": path,
                    "url": file_url,
                    "ok": False,
                    "message": str(exc),
                })
        failed = [item for item in out["files"] if not item.get("ok")]
        if failed:
            media_st = ST_FAILED
            media_msg = "; ".join(
                f"{os.path.basename(str(i.get('path') or ''))}: {i.get('message')}" for i in failed[:3]
            )
        else:
            media_st, media_msg = ST_SUCCESS, f"已回传 {len(out['files'])} 个文件"

    delivery = _persist_delivery(
        session,
        result_status=result_st,
        result_message=result_msg,
        media_status=media_st,
        media_message=media_msg,
        body=body,
    )
    out["ok"] = delivery["status"] == ST_SUCCESS
    out["message"] = delivery["message"]
    out["delivery"] = delivery
    blog(
        "vehicle_push",
        "push.done",
        delivery["message"] or "推送结束",
        level="INFO" if out["ok"] else "WARNING",
        slbh=slbh,
        status=delivery.get("status"),
        retry=out.get("pushRetry"),
        mediaOnly=media_only,
        fileCount=len(out.get("files") or []),
    )
    if delivery["status"] in (ST_FAILED, ST_PARTIAL) and schedule_retry_on_fail:
        schedule_push_retry(slbh)
    return out


def _sync_report_push_status(slbh: str, status: str, message: str = "") -> None:
    """把推送状态写回上报 JSON + MySQL，便于页面筛选。"""
    try:
        from services.report_store import _load_all, _save_all, _lock
        from services.heiyan_db import update_report_fields

        touched: List[Dict[str, Any]] = []
        with _lock:
            records = _load_all()
            for r in records:
                if str(r.get("slbh") or "") == str(slbh):
                    r["pushStatus"] = status
                    r["pushMessage"] = message or ""
                    touched.append(dict(r))
            if touched:
                _save_all(records)
        for r in touched:
            rid = r.get("id")
            if rid is None:
                continue
            try:
                update_report_fields(int(rid), {"report_json": r})
            except Exception:
                pass
    except Exception as exc:
        print(f"[VehiclePush] 同步上报推送状态失败: {exc}", flush=True)


def _retry_intervals(cfg: Dict[str, Any]) -> List[int]:
    raw = cfg.get("pushRetryIntervalsSec")
    if isinstance(raw, (list, tuple)) and raw:
        out = []
        for x in raw:
            try:
                out.append(max(5, int(x)))
            except (TypeError, ValueError):
                continue
        if out:
            return out
    return [30, 120, 300]


def schedule_push_retry(slbh: str, delay_sec: Optional[float] = None) -> bool:
    """失败后延迟再推一次（受 pushMaxRetry / pushAutoRetry 约束）。"""
    if not slbh:
        return False
    cfg = load_exchange_config()
    if not cfg.get("pushAutoRetry", True):
        return False
    max_retry = int(cfg.get("pushMaxRetry") or 3)
    try:
        from services.heiyan_db import get_session_push_meta
        meta = get_session_push_meta(slbh) or {}
        retry_n = int(meta.get("push_retry") or 0)
    except Exception:
        retry_n = 0
    if retry_n >= max_retry:
        blog(
            "vehicle_push",
            "retry.skip",
            "已达重试上限",
            level="WARNING",
            slbh=slbh,
            retry=max_retry,
        )
        return False

    intervals = _retry_intervals(cfg)
    idx = min(max(retry_n - 1, 0), len(intervals) - 1)
    wait = float(delay_sec if delay_sec is not None else intervals[idx])

    with _scheduled_lock:
        if slbh in _scheduled_slbh:
            return False
        _scheduled_slbh.add(slbh)

    def _run():
        try:
            time.sleep(wait)
            print(f"[VehiclePush] 自动重试 SLBH={slbh} wait={wait:.0f}s retry={retry_n}", flush=True)
            push_analysis(slbh, schedule_retry_on_fail=True)
        except Exception as exc:
            print(f"[VehiclePush] 自动重试异常 SLBH={slbh}: {exc}", flush=True)
        finally:
            with _scheduled_lock:
                _scheduled_slbh.discard(slbh)

    threading.Thread(target=_run, daemon=True, name=f"push-auto-{slbh[-8:]}").start()
    return True


def retry_failed_pushes(limit: int = 20) -> Dict[str, Any]:
    """扫描回传失败/部分成功且未超次数的受理，后台重推。"""
    from services.heiyan_db import list_sessions_for_push

    cfg = load_exchange_config()
    max_retry = int(cfg.get("pushMaxRetry") or 3)
    rows = list_sessions_for_push(need_retry=True, limit=limit)
    queued = []
    skipped = []
    for row in rows:
        slbh = str(row.get("slbh") or "")
        retry_n = int(row.get("push_retry") or 0)
        if not slbh:
            continue
        if retry_n >= max_retry:
            skipped.append({"slbh": slbh, "reason": f"已达重试上限 {max_retry}"})
            continue
        with _scheduled_lock:
            if slbh in _scheduled_slbh:
                skipped.append({"slbh": slbh, "reason": "已在延迟重试队列"})
                continue
        media_only = (
            str(row.get("result_status") or "") == ST_SUCCESS
            and str(row.get("media_status") or "") == ST_FAILED
        )
        threading.Thread(
            target=push_analysis,
            kwargs={"slbh": slbh, "media_only": media_only, "schedule_retry_on_fail": True},
            daemon=True,
            name=f"push-retry-{slbh[-8:]}",
        ).start()
        queued.append({"slbh": slbh, "pushRetry": retry_n, "mediaOnly": media_only})
    return {"queued": queued, "skipped": skipped, "maxRetry": max_retry}


def start_push_retry_worker() -> None:
    """启动后台扫描：定时捞取失败/部分成功并重推。"""
    global _retry_worker_started
    if _retry_worker_started:
        return
    # Flask debug 双进程时只在子进程启
    if os.environ.get("WERKZEUG_RUN_MAIN") == "false":
        return
    _retry_worker_started = True

    def _loop():
        while True:
            try:
                cfg = load_exchange_config()
                interval = int(cfg.get("pushRetryScanSec") or 60)
                interval = max(15, interval)
                if cfg.get("pushAutoRetry", True) and cfg.get("autoPush", True):
                    data = retry_failed_pushes(limit=20)
                    if data.get("queued"):
                        print(
                            f"[VehiclePush] 定时重试排队 {len(data['queued'])} 条",
                            flush=True,
                        )
                time.sleep(interval)
            except Exception as exc:
                print(f"[VehiclePush] 重试扫描异常: {exc}", flush=True)
                time.sleep(60)

    threading.Thread(target=_loop, daemon=True, name="push-retry-scan").start()
    print("[VehiclePush] 已启动回传自动重试扫描", flush=True)
