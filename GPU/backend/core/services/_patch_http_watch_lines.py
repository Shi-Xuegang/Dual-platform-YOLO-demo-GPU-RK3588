# -*- coding: utf-8 -*-
"""One-shot patcher for http_watch multi-line runtime. Delete after use."""
from pathlib import Path

p = Path(__file__).with_name("http_watch.py")
text = p.read_text(encoding="utf-8")

old_push = '''def _push_error(file_name: str, message: str) -> None:
    """写入失败明细；与上一条完全相同则跳过，避免超时刷屏。"""
    msg = str(message or "").strip()
    if not msg:
        return
    fname = str(file_name or "").strip()
    with _lock:
        errs = _status.setdefault("errors", [])
        if errs:
            last = errs[-1] or {}
            if str(last.get("message") or "") == msg and str(last.get("file") or "") == fname:
                return
        errs.append({"file": fname, "message": msg})
        if len(errs) > 80:
            _status["errors"] = errs[-60:]
'''

new_push = '''def _push_error(line, file_name: str, message: str) -> None:
    """写入失败明细；与上一条完全相同则跳过，避免超时刷屏。"""
    msg = str(message or "").strip()
    if not msg:
        return
    fname = str(file_name or "").strip()
    rt = _rt(line)
    with rt.lock:
        errs = rt.status.setdefault("errors", [])
        if errs:
            last = errs[-1] or {}
            if str(last.get("message") or "") == msg and str(last.get("file") or "") == fname:
                return
        errs.append({"file": fname, "message": msg})
        if len(errs) > 80:
            rt.status["errors"] = errs[-60:]
'''

if old_push not in text:
    raise SystemExit("OLD_PUSH not found")
text = text.replace(old_push, new_push, 1)

old_get = '''def get_status() -> Dict[str, Any]:
    _ensure_cleanup_thread()
    cfg = load_config()
    state = _load_state()
    q = odq.get_status()
    with _lock:
        out = dict(_status)
    out["allowForegroundInterrupt"] = bool(cfg.get("allowForegroundInterrupt"))
    out["active"] = out.get("state") in ("running", "stopping")
    out["processedProgress"] = state.get("processedProgress") or out.get("processedProgress") or ""
    out["queue"] = q
    out["config"] = {
        "baseUrl": cfg.get("baseUrl"),
        "relPath": cfg.get("relPath"),
        "sinceDatetime": cfg.get("sinceDatetime"),
        "pollIntervalSec": cfg.get("pollIntervalSec"),
        "retainHours": cfg.get("retainHours"),
        "maxUploadsGb": cfg.get("maxUploadsGb"),
    }
    return out


def is_watch_active() -> bool:
    with _lock:
        return str(_status.get("state") or "") in ("running", "stopping")
'''

new_get = '''def _status_snapshot(line, *, include_queue: bool = False) -> Dict[str, Any]:
    """单线状态快照。"""
    ln = _normalize_watch_line(line)
    rt = _rt(ln)
    cfg = load_config(ln)
    state = _load_state(ln)
    with rt.lock:
        out = dict(rt.status)
    out["line"] = ln
    out["allowForegroundInterrupt"] = bool(cfg.get("allowForegroundInterrupt"))
    out["active"] = out.get("state") in ("running", "stopping")
    out["processedProgress"] = state.get("processedProgress") or out.get("processedProgress") or ""
    out["config"] = {
        "baseUrl": cfg.get("baseUrl"),
        "relPath": cfg.get("relPath"),
        "sinceDatetime": cfg.get("sinceDatetime"),
        "pollIntervalSec": cfg.get("pollIntervalSec"),
        "retainHours": cfg.get("retainHours"),
        "maxUploadsGb": cfg.get("maxUploadsGb"),
        "line": ln,
    }
    if include_queue:
        out["queue"] = odq.get_status()
    return out


def get_status(line: Any = None) -> Dict[str, Any]:
    """line 有值返回单线；无值返回三线汇总（兼容顶栏）。"""
    _ensure_cleanup_thread()
    q = odq.get_status()
    if line not in (None, ""):
        out = _status_snapshot(line, include_queue=False)
        out["queue"] = q
        return out

    lines = {ln: _status_snapshot(ln, include_queue=False) for ln in WATCH_LINES}
    running = [
        ln for ln, st in lines.items()
        if str(st.get("state") or "") in ("running", "stopping")
    ]
    # 顶栏兼容：优先展示第一条运行中的线，否则 01
    primary = running[0] if running else "01"
    out = dict(lines[primary])
    out["lines"] = lines
    out["anyRunning"] = bool(running)
    out["activeCount"] = len(running)
    out["activeLines"] = running
    out["active"] = bool(running)
    out["state"] = "running" if any(
        str(lines[ln].get("state") or "") == "running" for ln in running
    ) else ("stopping" if running else "idle")
    # 汇总下载提示
    downs = [str(lines[ln].get("currentDownload") or "") for ln in running]
    downs = [d for d in downs if d]
    out["currentDownload"] = " | ".join(downs[:3])
    if running:
        out["message"] = f"HTTP 监视中（{'/'.join(running)} 线）"
    out["allowForegroundInterrupt"] = any(
        bool(lines[ln].get("allowForegroundInterrupt")) for ln in WATCH_LINES
    )
    out["queue"] = q
    return out


def is_watch_active(line: Any = None) -> bool:
    if line not in (None, ""):
        rt = _rt(line)
        with rt.lock:
            return str(rt.status.get("state") or "") in ("running", "stopping")
    return any(is_watch_active(ln) for ln in WATCH_LINES)


def current_downloads() -> list:
    outs = []
    for ln in WATCH_LINES:
        rt = _rt(ln)
        with rt.lock:
            cur = str(rt.status.get("currentDownload") or "")
        if cur:
            outs.append(f"{ln}:{cur}")
    return outs
'''

if old_get not in text:
    raise SystemExit("OLD_GET not found")
text = text.replace(old_get, new_get, 1)

p.write_text(text, encoding="utf-8")
print("patched get_status / _push_error")
