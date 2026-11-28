"""监管平台上报适配（mock | http | off）+ 约 2 分钟 SLA 记录。"""
from __future__ import annotations

import json
import os
import time
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from config import conf_path
_CONFIG_PATH = conf_path("platform_config.json")


def load_platform_config() -> Dict[str, Any]:
    defaults = {
        "mode": "mock",
        "url": "",
        "timeoutSec": 15,
        "slaSecAfterDetectDone": 120,
    }
    try:
        with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            defaults.update(data)
    except Exception:
        pass
    return defaults


def build_platform_payload(record: Dict[str, Any]) -> Dict[str, Any]:
    """构造平台上报载荷（后续可对齐 HJ1238）。"""
    rd = record.get("reportData") or {}
    return {
        "requestId": str(uuid.uuid4()),
        "inspectionNum": rd.get("InspectionNum") or "",
        "stationCode": rd.get("StationCode") or record.get("stationCode") or "",
        "stationName": rd.get("StationName") or record.get("stationName") or "",
        "lineName": rd.get("LineName") or "",
        "vlpn": record.get("vlpn") or rd.get("VLPN") or "",
        "vlpnColor": record.get("vlpn_color") or rd.get("VLPNColor") or "",
        "detectTime": record.get("detectTime") or rd.get("CheckTime") or "",
        "detectMethod": record.get("detectMethod") or "",
        "ringelmannLevel": record.get("ringelmannLevel") or 0,
        "eventIndex": record.get("eventIndex") or 0,
        "eventCount": record.get("eventCount") or 0,
        "eventStartSec": record.get("eventStartSec"),
        "eventEndSec": record.get("eventEndSec"),
        "eventPeakSec": record.get("eventPeakSec"),
        "clipUrl": record.get("clipUrl") or "",
        "evidenceCount": len(record.get("evidenceClips") or []),
        "smokeImageCount": len(record.get("smokeClips") or []),
        "taskId": record.get("task_id") or "",
        "reportId": record.get("id"),
    }


def _http_upload(url: str, payload: Dict[str, Any], timeout: float) -> Dict[str, Any]:
    import urllib.request

    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        try:
            data = json.loads(raw) if raw else {}
        except Exception:
            data = {"raw": raw}
        return {"ok": True, "response": data, "httpStatus": getattr(resp, "status", 200)}


def upload_one_report(record: Dict[str, Any], cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """上报单条记录，返回平台状态字段。"""
    cfg = cfg or load_platform_config()
    mode = str(cfg.get("mode") or "mock").strip().lower()
    timeout = float(cfg.get("timeoutSec") or 15)
    payload = build_platform_payload(record)
    request_id = payload.get("requestId") or str(uuid.uuid4())
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    if mode == "off":
        return {
            "platformStatus": "pending",
            "platformMessage": "平台上报已关闭 (mode=off)",
            "platformUploadedAt": "",
            "platformMode": mode,
            "platformRequestId": request_id,
        }

    if mode == "http":
        url = (cfg.get("url") or "").strip()
        if not url:
            return {
                "platformStatus": "failed",
                "platformMessage": "mode=http 但未配置 url",
                "platformUploadedAt": now,
                "platformMode": mode,
                "platformRequestId": request_id,
            }
        try:
            _http_upload(url, payload, timeout)
            return {
                "platformStatus": "success",
                "platformMessage": "HTTP 上报成功",
                "platformUploadedAt": now,
                "platformMode": mode,
                "platformRequestId": request_id,
            }
        except Exception as exc:
            return {
                "platformStatus": "failed",
                "platformMessage": f"HTTP 上报失败: {exc}",
                "platformUploadedAt": now,
                "platformMode": mode,
                "platformRequestId": request_id,
            }

    # mock：视为成功，保留完整流程
    return {
        "platformStatus": "success",
        "platformMessage": "mock 上报成功（平台未对接）",
        "platformUploadedAt": now,
        "platformMode": "mock",
        "platformRequestId": request_id,
    }


def upload_reports_after_detect(
    report_ids: List[int],
    session_output_dir: str = "",
    detect_done_ts: Optional[float] = None,
) -> Dict[str, Any]:
    """检测收尾后批量平台上报，并写 SLA 日志。"""
    from services.report_store import (
        get_report_detail,
        update_report_platform_status,
    )

    cfg = load_platform_config()
    sla_sec = float(cfg.get("slaSecAfterDetectDone") or 120)
    start_ts = float(detect_done_ts or time.time())
    results = []

    for rid in report_ids or []:
        record = get_report_detail(int(rid))
        if not record:
            results.append({"id": rid, "platformStatus": "failed", "platformMessage": "记录不存在"})
            continue
        status = upload_one_report(record, cfg)
        update_report_platform_status(int(rid), **status)
        results.append({"id": rid, **status})

    elapsed = time.time() - start_ts
    within = elapsed <= sla_sec
    sla_flag = "WITHIN_SLA" if within else "SLA_EXCEEDED"
    print(
        f"[PlatformUpload] {sla_flag} elapsed={elapsed:.1f}s sla={sla_sec}s "
        f"reports={len(results)} mode={cfg.get('mode')}",
        flush=True,
    )

    sla_payload = {
        "detectDoneAt": datetime.fromtimestamp(start_ts).strftime("%Y-%m-%d %H:%M:%S"),
        "finishedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "elapsedSec": round(elapsed, 2),
        "slaSec": sla_sec,
        "withinSla": within,
        "flag": sla_flag,
        "mode": cfg.get("mode"),
        "results": results,
    }
    if session_output_dir and os.path.isdir(session_output_dir):
        try:
            path = os.path.join(session_output_dir, "platform_upload_sla.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(sla_payload, f, ensure_ascii=False, indent=2)
        except Exception as exc:
            print(f"[PlatformUpload] 写 SLA 失败: {exc}", flush=True)

    return sla_payload
