"""HTTP 目录监视：从同网段主机拉取 mp4 到 uploads/，再入共用离线检测队列。

约定：
- baseUrl + 可选相对路径；解析 HTML/JSON 中的 .mp4 链接
- 仅处理时间 ≥ 起始时间；另存「已处理进度」作下限加速
- 下载失败下轮再试；检测失败记一条，不再自动重试
- uploads/ 按 mtime 超过 7×24 小时清理；总大小超 20GB 先删最旧
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
import traceback
import uuid
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Set, Tuple

from config import SAMPLE_VIDEO_DIR, conf_path
from services import offline_detect_queue as odq
from services.state import task_lock, task_states

try:
    from business_log import blog
except Exception:  # pragma: no cover
    def blog(module, event, msg="", **fields):  # type: ignore
        print(f"[{module}] {event} {msg}", flush=True)

_CONFIG_PATH = conf_path("http_watch_config.json")
_STATE_PATH = conf_path("http_watch_state.json")
# 状态文件读改写必须串行：轮询线程与 on_finished 回调并发时，
# 旧内存快照会把已 done 的条目又盖回 queued（表现为「上报已有、预览仍排队中」）。
_state_io_lock = threading.RLock()


def _humanize_error(exc: Any, *, action: str = "") -> str:
    """把 urllib/网络异常转成现场可读说明（仍附简短原文便于排障）。"""
    raw = str(exc or "").strip()
    if raw.startswith("<") and raw.endswith(">"):
        raw = raw[1:-1].strip()
    # 去掉常见前缀，避免「download: download: …」
    for prefix in ("download:", "enqueue:", "list:", "poll:"):
        if raw.lower().startswith(prefix):
            raw = raw[len(prefix):].strip()
            break
    low = raw.lower()

    if "no route to host" in low or "errno 113" in low:
        tip = "连不上提供视频的电脑（可能已关机、断网、IP 变了，或不在同一网段）"
    elif "network is unreachable" in low or "errno 101" in low:
        tip = "网络不可达（请检查网线/Wi‑Fi，以及是否与 GPU 同一局域网）"
    elif "timed out" in low or "timeout" in low:
        tip = "连接超时（请确认对方已开 HTTP 服务，且防火墙已放行对应端口）"
    elif "connection refused" in low or "errno 111" in low or "10061" in low:
        tip = "端口拒绝连接（HTTP 服务未开，或端口号填错）"
    elif (
        "name or service not known" in low
        or "getaddrinfo failed" in low
        or "nodename nor servname" in low
        or "errno 11001" in low
    ):
        tip = "地址无法解析（请检查「电脑地址」是否填写正确）"
    elif "http error 404" in low or re.search(r"\b404\b", low):
        tip = "远程目录不存在（路径选错，或文件夹已删除/改名）"
    elif "http error 403" in low or re.search(r"\b403\b", low):
        tip = "远程拒绝访问（对方服务无权限或禁止目录浏览）"
    elif "http error" in low:
        tip = "远程 HTTP 返回错误"
    elif (
        "errno 2" in low
        or "no such file or directory" in low
    ) and (".part" in low or "uploads" in low or "->" in raw):
        tip = "本机落盘失败（下载临时文件丢失或 uploads 目录不可用）"
    elif "errno 2" in low or "no such file or directory" in low:
        tip = "本机文件路径不存在"
    elif "errno 13" in low or "permission denied" in low:
        tip = "本机无写权限（检查 uploads 目录权限）"
    elif "disk" in low and ("space" in low or "quota" in low):
        tip = "本机磁盘空间不足"
    else:
        tip = "访问远程目录失败"

    action_label = {
        "download": "下载失败",
        "list": "列出目录失败",
        "enqueue": "入队失败",
        "poll": "轮询失败",
        "start": "无法启动监视",
        "detect": "检测失败",
    }.get(action, "")
    head = f"{action_label}：{tip}" if action_label else tip
    if raw and raw.lower() not in tip.lower():
        return f"{head}（{raw}）"
    return head


def _push_error(line, file_name: str, message: str) -> None:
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

_DEFAULT_CFG = {
    # 填「提供视频的那台电脑」局域网 IP，不要填 GPU 的 127.0.0.1
    "baseUrl": "http://192.168.40.133:21345/",
    "relPath": "",
    "sinceDatetime": "2026-09-21 12:00:00",
    "line": "01",
    "pollIntervalSec": 15,
    "stableWaitSec": 3,
    "retainHours": 168,  # 7*24
    "maxUploadsGb": 20,
    "allowForegroundInterrupt": False,
    # 待处理预览列表条数上限；0=不限制（全部返回）
    "previewLimit": 500,
}

try:
    from services.line_store import ALL_LINES as WATCH_LINES
except Exception:
    WATCH_LINES = ("01", "02", "03", "04", "05", "06")


def _normalize_watch_line(line: Any = None) -> str:
    """归一到 01～06；空或非法回退 01。"""
    try:
        from services.line_store import normalize_line
        ln = normalize_line(line)
    except Exception:
        ln = str(line or "").strip()
        if ln.isdigit():
            n = int(ln)
            ln = f"{n:02d}" if 1 <= n <= 6 else ""
        elif ln not in WATCH_LINES:
            ln = ""
    return ln if ln in WATCH_LINES else "01"


def _watch_source(line: Any = None) -> str:
    return f"http_watch:{_normalize_watch_line(line)}"


def _empty_status(line: str = "01") -> Dict[str, Any]:
    return {
        "line": _normalize_watch_line(line),
        "state": "idle",  # idle | running | stopping
        "message": "",
        "listUrl": "",
        "lastPollAt": "",
        "downloaded": 0,
        "enqueued": 0,
        "detectDone": 0,
        "detectFailed": 0,
        "skipped": 0,
        "currentDownload": "",
        "errors": [],
        "processedProgress": "",
        "startedAt": "",
        "finishedAt": "",
    }


def _empty_line_state() -> Dict[str, Any]:
    return {
        "processed": {},
        "processedProgress": "",
        "firstSeen": {},
        "metaCache": {},
    }


class _LineRuntime:
    """单条检测线的监视运行时（线程 / 状态 / inflight）。"""

    def __init__(self, line: str):
        self.line = _normalize_watch_line(line)
        self.lock = threading.RLock()
        self.thread: Optional[threading.Thread] = None
        self.stop_flag = threading.Event()
        self.inflight: Set[str] = set()
        self.status: Dict[str, Any] = _empty_status(self.line)


_runtimes: Dict[str, _LineRuntime] = {ln: _LineRuntime(ln) for ln in WATCH_LINES}
_cleanup_thread: Optional[threading.Thread] = None
_cleanup_lock = threading.RLock()


def _rt(line: Any = None) -> _LineRuntime:
    return _runtimes[_normalize_watch_line(line)]


class _HrefParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hrefs: List[str] = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() != "a":
            return
        for k, v in attrs:
            if k.lower() == "href" and v:
                self.hrefs.append(v)


def _parse_since(text: str) -> float:
    raw = str(text or "").strip()
    if not raw:
        return 0.0
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y/%m/%d %H:%M:%S",
        "%Y/%m/%d %H:%M",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M",
        "%Y-%m-%d",
    ):
        try:
            return datetime.strptime(raw, fmt).timestamp()
        except ValueError:
            continue
    raise ValueError(f"无法解析日期时间: {raw}")


def _fmt_ts(ts: float) -> str:
    if not ts or ts <= 0:
        return ""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))


def _apply_cfg_fields(dst: Dict[str, Any], src: Dict[str, Any]) -> None:
    for k in _DEFAULT_CFG:
        if k not in src or src[k] is None:
            continue
        if k in ("pollIntervalSec", "stableWaitSec", "retainHours", "maxUploadsGb", "previewLimit"):
            try:
                dst[k] = int(src[k])
            except (TypeError, ValueError):
                dst[k] = _DEFAULT_CFG[k]
        elif k == "allowForegroundInterrupt":
            dst[k] = bool(src[k])
        else:
            dst[k] = src[k]


def _read_config_file() -> Dict[str, Any]:
    """读盘并迁移：旧扁平配置 → lines 分片。"""
    root: Dict[str, Any] = {"lines": {}}
    try:
        if os.path.isfile(_CONFIG_PATH):
            with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f) or {}
            if isinstance(data, dict):
                if isinstance(data.get("lines"), dict):
                    for ln in WATCH_LINES:
                        cfg = dict(_DEFAULT_CFG)
                        cfg["line"] = ln
                        raw = data["lines"].get(ln)
                        if isinstance(raw, dict):
                            _apply_cfg_fields(cfg, raw)
                        cfg["line"] = ln
                        root["lines"][ln] = cfg
                else:
                    # 旧扁平：整包迁到对应线（或 01）
                    migrate_line = _normalize_watch_line(data.get("line") or "01")
                    for ln in WATCH_LINES:
                        cfg = dict(_DEFAULT_CFG)
                        cfg["line"] = ln
                        if ln == migrate_line:
                            _apply_cfg_fields(cfg, data)
                            cfg["line"] = ln
                        root["lines"][ln] = cfg
    except Exception as exc:
        print(f"[HttpWatch] 读配置失败: {exc}", flush=True)
    for ln in WATCH_LINES:
        if ln not in root["lines"]:
            cfg = dict(_DEFAULT_CFG)
            cfg["line"] = ln
            root["lines"][ln] = cfg
    return root


def _write_config_file(root: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(_CONFIG_PATH) or ".", exist_ok=True)
    out_lines: Dict[str, Any] = {}
    for ln in WATCH_LINES:
        cfg = dict(_DEFAULT_CFG)
        cfg["line"] = ln
        raw = (root.get("lines") or {}).get(ln)
        if isinstance(raw, dict):
            _apply_cfg_fields(cfg, raw)
        cfg["line"] = ln
        # 落盘时不重复写 line 字段到嵌套内亦可；保留便于人工查看
        out_lines[ln] = {k: cfg[k] for k in _DEFAULT_CFG}
    with open(_CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump({"lines": out_lines}, f, ensure_ascii=False, indent=2)


def load_config(line: Any = None) -> Dict[str, Any]:
    """加载单线配置；line 空则默认 01（兼容旧调用）。"""
    ln = _normalize_watch_line(line)
    root = _read_config_file()
    cfg = dict(root["lines"].get(ln) or dict(_DEFAULT_CFG))
    cfg["line"] = ln
    return cfg


def load_all_configs() -> Dict[str, Dict[str, Any]]:
    root = _read_config_file()
    return {ln: dict(root["lines"][ln]) for ln in WATCH_LINES}


def save_config(updates: Dict[str, Any], line: Any = None) -> Dict[str, Any]:
    """保存单线配置。updates.line 或参数 line 指定分片。"""
    updates = updates if isinstance(updates, dict) else {}
    ln = _normalize_watch_line(updates.get("line") if updates.get("line") not in (None, "") else line)
    root = _read_config_file()
    cfg = dict(root["lines"].get(ln) or dict(_DEFAULT_CFG))
    _apply_cfg_fields(cfg, updates)
    cfg["line"] = ln
    root.setdefault("lines", {})[ln] = cfg
    _write_config_file(root)
    return cfg


def _trim_line_state(state: Dict[str, Any]) -> None:
    processed = state.get("processed") or {}
    if len(processed) > 5000:
        items = sorted(
            processed.items(),
            key=lambda kv: str((kv[1] or {}).get("at") or ""),
        )
        state["processed"] = dict(items[-4000:])
    first_seen = state.get("firstSeen") or {}
    if len(first_seen) > 5000:
        items = sorted(first_seen.items(), key=lambda kv: str(kv[1] or ""))
        state["firstSeen"] = dict(items[-4000:])
    meta_cache = state.get("metaCache") or {}
    if len(meta_cache) > 5000:
        items = sorted(
            meta_cache.items(),
            key=lambda kv: str((kv[1] or {}).get("at") or ""),
        )
        state["metaCache"] = dict(items[-4000:])


def _load_all_states_raw() -> Dict[str, Any]:
    """读全部分片状态（无锁）。旧扁平状态迁到 01。"""
    root: Dict[str, Any] = {ln: _empty_line_state() for ln in WATCH_LINES}
    try:
        if os.path.isfile(_STATE_PATH):
            with open(_STATE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f) or {}
            if isinstance(data, dict):
                # 新格式：顶层键为 01/02/03
                if any(k in data for k in WATCH_LINES) and "processed" not in data:
                    for ln in WATCH_LINES:
                        raw = data.get(ln)
                        if not isinstance(raw, dict):
                            continue
                        st = _empty_line_state()
                        if isinstance(raw.get("processed"), dict):
                            st["processed"] = raw["processed"]
                        st["processedProgress"] = str(raw.get("processedProgress") or "")
                        if isinstance(raw.get("firstSeen"), dict):
                            st["firstSeen"] = raw["firstSeen"]
                        if isinstance(raw.get("metaCache"), dict):
                            st["metaCache"] = raw["metaCache"]
                        root[ln] = st
                else:
                    # 旧扁平
                    st = _empty_line_state()
                    if isinstance(data.get("processed"), dict):
                        st["processed"] = data["processed"]
                    st["processedProgress"] = str(data.get("processedProgress") or "")
                    if isinstance(data.get("firstSeen"), dict):
                        st["firstSeen"] = data["firstSeen"]
                    if isinstance(data.get("metaCache"), dict):
                        st["metaCache"] = data["metaCache"]
                    root["01"] = st
    except Exception as exc:
        print(f"[HttpWatch] 读状态失败: {exc}", flush=True)
    return root


def _load_state(line: Any = "01") -> Dict[str, Any]:
    """读单线监视状态。调用方若要读改写，必须持有 _state_io_lock。"""
    ln = _normalize_watch_line(line)
    root = _load_all_states_raw()
    st = root.get(ln) or _empty_line_state()
    return {
        "processed": dict(st.get("processed") or {}),
        "processedProgress": str(st.get("processedProgress") or ""),
        "firstSeen": dict(st.get("firstSeen") or {}),
        "metaCache": dict(st.get("metaCache") or {}),
    }


def _save_state(line: Any, state: Dict[str, Any]) -> None:
    """写单线监视状态。调用方若在读改写路径中，必须持有 _state_io_lock。"""
    ln = _normalize_watch_line(line)
    _trim_line_state(state)
    root = _load_all_states_raw()
    root[ln] = {
        "processed": state.get("processed") or {},
        "processedProgress": str(state.get("processedProgress") or ""),
        "firstSeen": state.get("firstSeen") or {},
        "metaCache": state.get("metaCache") or {},
    }
    os.makedirs(os.path.dirname(_STATE_PATH) or ".", exist_ok=True)
    with open(_STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(root, f, ensure_ascii=False, indent=2)


def _sync_state_view(target: Optional[Dict[str, Any]], disk: Dict[str, Any]) -> None:
    """把磁盘最新状态同步回调用方持有的 state 视图，避免继续用脏缓存写回。"""
    if target is None:
        return
    target["processed"] = disk.get("processed") or {}
    target["processedProgress"] = str(disk.get("processedProgress") or "")
    target["firstSeen"] = disk.get("firstSeen") or {}
    target["metaCache"] = disk.get("metaCache") or {}


def _purge_processed_aliases(
    processed: Dict[str, Any],
    keep_key: str,
    *,
    name: str = "",
    when_status: str = "",
) -> int:
    """写入终态时清掉同 URL / 同文件名的 queued、downloaded 别名，避免预览仍显示排队中。"""
    if when_status not in ("done", "detect_failed"):
        return 0
    keep_c = _canonical_url_key(keep_key) or keep_key
    base = os.path.basename(str(name or "")).strip()
    removed = 0
    for k, v in list(processed.items()):
        if k == keep_key:
            continue
        if not isinstance(v, dict):
            continue
        st = str(v.get("status") or "")
        if st in ("done", "detect_failed") and (_canonical_url_key(k) or k) != keep_c:
            # 其它已完成记录保留
            if base and os.path.basename(str(v.get("name") or "")) == base:
                # 同名终态重复键可删
                pass
            else:
                continue
        same_url = bool(keep_c) and (_canonical_url_key(k) or k) == keep_c
        same_name = bool(base) and os.path.basename(str(v.get("name") or "")) == base
        if same_url or (same_name and st in ("queued", "downloaded", "pending", "")):
            processed.pop(k, None)
            removed += 1
    return removed


def _status_snapshot(line, *, include_queue: bool = False) -> Dict[str, Any]:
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


def _quote_path_segment(seg: str) -> str:
    """单段路径 UTF-8 percent-encode（先 unquote 避免重复编码）。"""
    if not seg:
        return seg
    decoded = urllib.parse.unquote(seg)
    return urllib.parse.quote(decoded, safe="!$&'()*+,;=:@")


def _encode_url(url: str) -> str:
    """编码 URL 路径中的非 ASCII（中文文件夹名等），避免 ascii codec 报错。"""
    raw = str(url or "").strip()
    if not raw:
        return raw
    parsed = urllib.parse.urlsplit(raw)
    parts = [_quote_path_segment(p) for p in parsed.path.split("/")]
    new_path = "/".join(parts)
    # query 里若有非 ascii 也处理
    q = parsed.query
    if q and any(ord(c) > 127 for c in q):
        q = urllib.parse.quote(urllib.parse.unquote(q), safe="=&%:/?")
    return urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc, new_path, q, parsed.fragment)
    )


def build_list_url(cfg: Optional[Dict[str, Any]] = None) -> str:
    cfg = cfg or load_config()
    base = str(cfg.get("baseUrl") or "").strip()
    if not base:
        raise ValueError("请填写 baseUrl")
    if not base.endswith("/"):
        base += "/"
    rel = str(cfg.get("relPath") or "").replace("\\", "/").strip().lstrip("/")
    if rel:
        segs = [_quote_path_segment(p) for p in rel.split("/") if p.strip()]
        rel = "/".join(segs) + "/"
    return _encode_url(urllib.parse.urljoin(base, rel))


def _http_get(url: str, timeout: float = 30.0) -> Tuple[bytes, Dict[str, str]]:
    safe_url = _encode_url(url)
    req = urllib.request.Request(
        safe_url,
        headers={"User-Agent": "HeiYan-HttpWatch/1.0"},
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        headers = {k.lower(): v for k, v in resp.headers.items()}
        return resp.read(), headers


def _guess_mtime_from_name(name: str) -> float:
    """从文件名里抠常见时间戳。"""
    stem = os.path.splitext(name)[0]
    patterns = [
        (r"(20\d{2})(\d{2})(\d{2})[_T\-]?(\d{2})(\d{2})(\d{2})", "%Y%m%d%H%M%S"),
        (r"(20\d{2})-(\d{2})-(\d{2})[ _](\d{2})[:-](\d{2})[:-](\d{2})", None),
    ]
    for pat, fmt in patterns:
        m = re.search(pat, stem)
        if not m:
            continue
        try:
            if fmt:
                raw = "".join(m.groups())
                return datetime.strptime(raw, fmt).timestamp()
            g = m.groups()
            return datetime(
                int(g[0]), int(g[1]), int(g[2]), int(g[3]), int(g[4]), int(g[5])
            ).timestamp()
        except ValueError:
            continue
    return 0.0


def _parse_http_date(val: str) -> float:
    if not val:
        return 0.0
    # RFC 2822 / HTTP date
    try:
        from email.utils import parsedate_to_datetime

        dt = parsedate_to_datetime(val)
        if dt is not None:
            return dt.timestamp()
    except Exception:
        pass
    return 0.0


def _apply_meta_headers(it: Dict[str, Any], headers: Dict[str, str]) -> None:
    """从响应头写入 mtime / size。"""
    if not it.get("mtimeTs"):
        ts = _parse_http_date(headers.get("last-modified") or "")
        if ts:
            it["mtimeTs"] = ts
            it["timeSource"] = "http"
    if not it.get("size"):
        # Content-Length；Range 响应也可能是 Content-Range: bytes 0-0/12345
        size = 0
        try:
            size = int(headers.get("content-length") or 0)
        except ValueError:
            size = 0
        if size <= 0:
            cr = headers.get("content-range") or ""
            m = re.search(r"/(\d+)\s*$", cr)
            if m:
                try:
                    size = int(m.group(1))
                except ValueError:
                    size = 0
        if size > 0:
            it["size"] = size


def _head_one_item(it: Dict[str, Any], timeout: float = 2.5) -> None:
    """对单个远程文件补 size / Last-Modified（原地改 it）。

    先 HEAD；失败或不全时再 Range GET 1 字节（兼容部分只支持 GET 的服务）。
    """
    if it.get("mtimeTs") and it.get("size"):
        return
    url = str(it.get("url") or "")
    if not url:
        return
    encoded = _encode_url(url)
    # 1) HEAD
    try:
        req = urllib.request.Request(
            encoded,
            headers={"User-Agent": "HeiYan-HttpWatch/1.0"},
            method="HEAD",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            h = {k.lower(): v for k, v in resp.headers.items()}
        _apply_meta_headers(it, h)
    except Exception:
        pass
    if it.get("mtimeTs") and it.get("size"):
        return
    # 2) 轻量 GET：只要响应头，读 1 字节后关闭
    try:
        req = urllib.request.Request(
            encoded,
            headers={
                "User-Agent": "HeiYan-HttpWatch/1.0",
                "Range": "bytes=0-0",
            },
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            h = {k.lower(): v for k, v in resp.headers.items()}
            try:
                resp.read(1)
            except Exception:
                pass
        _apply_meta_headers(it, h)
    except Exception:
        return


def _apply_meta_cache(items: List[Dict[str, Any]], meta_cache: Dict[str, Any]) -> None:
    """用本地 metaCache 填 mtime/size，避免重复 HEAD。"""
    if not meta_cache:
        return
    for it in items:
        if it.get("mtimeTs") and it.get("size"):
            continue
        key = it.get("key") or _item_key(it)
        if not key:
            continue
        rec = meta_cache.get(key)
        if not isinstance(rec, dict):
            continue
        if not it.get("mtimeTs"):
            try:
                ts = float(rec.get("mtimeTs") or 0)
            except (TypeError, ValueError):
                ts = 0.0
            if ts > 0:
                it["mtimeTs"] = ts
                it["timeSource"] = str(rec.get("timeSource") or "cache")
        if not it.get("size"):
            try:
                sz = int(rec.get("size") or 0)
            except (TypeError, ValueError):
                sz = 0
            if sz > 0:
                it["size"] = sz


def _enrich_items_meta(
    items: List[Dict[str, Any]],
    *,
    meta_cache: Optional[Dict[str, Any]] = None,
    max_head: int = 40,
) -> Dict[str, Any]:
    """目录列表常无 size/mtime：先吃缓存，再串行 HEAD 补齐（有上限）。

    ★ http.server 单线程，禁止高并发 HEAD。
    ★ max_head：本轮最多新 HEAD 多少个；0=不限制（仅手动预览建议）。
      监视轮询用较小上限，避免每 15s 对几百个文件全量 HEAD 卡死。
    """
    cache = meta_cache if isinstance(meta_cache, dict) else {}
    _apply_meta_cache(items, cache)
    need = [it for it in items if not (it.get("mtimeTs") and it.get("size"))]
    headed = 0
    if max_head < 0:
        max_head = 0
    todo = need if max_head == 0 else need[: max(0, int(max_head))]
    now_s = time.strftime("%Y-%m-%d %H:%M:%S")
    for it in todo:
        _head_one_item(it)
        headed += 1
        key = it.get("key") or _item_key(it)
        if not key:
            continue
        if it.get("mtimeTs") or it.get("size"):
            cache[key] = {
                "mtimeTs": float(it.get("mtimeTs") or 0),
                "size": int(it.get("size") or 0),
                "timeSource": str(it.get("timeSource") or "http"),
                "at": now_s,
            }
    return {
        "need": len(need),
        "headed": headed,
        "cachedHit": max(0, len(items) - len(need)),
        "metaCache": cache,
    }


def list_remote_videos(
    cfg: Optional[Dict[str, Any]] = None,
    *,
    max_head: int = 40,
) -> Dict[str, Any]:
    """列出远程目录中的 mp4。

    max_head：本轮允许新发起的 HEAD 数；监视轮询默认 40，手动预览可传 0=尽量全补。
    """
    cfg = cfg or load_config()
    ln = _normalize_watch_line(cfg.get("line"))
    list_url = build_list_url(cfg)
    body, headers = _http_get(list_url, timeout=40.0)
    ctype = (headers.get("content-type") or "").lower()
    text = body.decode("utf-8", errors="ignore")

    items: List[Dict[str, Any]] = []
    if "json" in ctype or text.strip().startswith(("[", "{")):
        items = _parse_json_listing(text, list_url)
    else:
        items = _parse_html_listing(text, list_url)

    # 先挂 key，便于吃缓存
    for it in items:
        it["key"] = _item_key(it)

    now_s = time.strftime("%Y-%m-%d %H:%M:%S")
    with _state_io_lock:
        state = _load_state(ln)
        first_seen = state.setdefault("firstSeen", {})
        meta_cache = state.setdefault("metaCache", {})
        enrich_info = _enrich_items_meta(
            items, meta_cache=meta_cache, max_head=max_head,
        )
        state["metaCache"] = enrich_info.get("metaCache") or meta_cache
        for it in items:
            key = it.get("key") or _item_key(it)
            if not it.get("mtimeTs"):
                name_ts = _guess_mtime_from_name(it.get("name") or "")
                if name_ts > 0:
                    it["mtimeTs"] = name_ts
                    it["timeSource"] = "filename"
                else:
                    if key not in first_seen:
                        first_seen[key] = now_s
                    try:
                        it["mtimeTs"] = _parse_since(first_seen[key])
                    except ValueError:
                        it["mtimeTs"] = time.time()
                    it["timeSource"] = "firstSeen"
            else:
                it["timeSource"] = it.get("timeSource") or "http"
            it["mtime"] = _fmt_ts(float(it.get("mtimeTs") or 0))
            it["key"] = key
        state["firstSeen"] = first_seen
        _save_state(ln, state)

    from utils.name_sort import natural_video_sort_key

    # 预览/入队顺序：括号前名称升序，再按括号内序号数字升序（避免 (21) 排在 (3) 前）
    items.sort(key=lambda x: natural_video_sort_key(str(x.get("name") or "")))
    return {
        "listUrl": list_url,
        "count": len(items),
        "videos": items,
        "enrich": {
            "need": enrich_info.get("need"),
            "headed": enrich_info.get("headed"),
            "cachedHit": enrich_info.get("cachedHit"),
            "maxHead": max_head,
        },
    }


def _parse_json_listing(text: str, list_url: str) -> List[Dict[str, Any]]:
    data = json.loads(text)
    rows = data
    if isinstance(data, dict):
        rows = data.get("videos") or data.get("files") or data.get("data") or []
    out: List[Dict[str, Any]] = []
    if not isinstance(rows, list):
        return out
    for row in rows:
        if isinstance(row, str):
            name = os.path.basename(urllib.parse.urlparse(row).path) or row
            url = urllib.parse.urljoin(list_url, row)
            if not name.lower().endswith(".mp4"):
                continue
            out.append({"name": name, "url": url, "mtimeTs": 0.0, "size": 0})
            continue
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or row.get("file") or "").strip()
        url = str(row.get("url") or row.get("href") or "").strip()
        if not url and name:
            url = urllib.parse.urljoin(list_url, name)
        if not name and url:
            name = os.path.basename(urllib.parse.urlparse(url).path)
        if not name.lower().endswith(".mp4"):
            continue
        mtime_ts = 0.0
        for key in ("mtime", "lastModified", "last_modified", "time"):
            if row.get(key) is None:
                continue
            val = row.get(key)
            if isinstance(val, (int, float)):
                mtime_ts = float(val)
                if mtime_ts > 1e12:
                    mtime_ts /= 1000.0
                break
            try:
                mtime_ts = _parse_since(str(val))
                break
            except ValueError:
                mtime_ts = _parse_http_date(str(val))
                if mtime_ts:
                    break
        try:
            size = int(row.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        out.append({
            "name": name,
            "url": urllib.parse.urljoin(list_url, url),
            "mtimeTs": mtime_ts,
            "size": size,
            "timeSource": "json",
        })
    return out


def _parse_html_listing(text: str, list_url: str) -> List[Dict[str, Any]]:
    parser = _HrefParser()
    try:
        parser.feed(text)
    except Exception:
        parser.hrefs = re.findall(r'href=["\']([^"\']+\.mp4)["\']', text, flags=re.I)
    seen: Set[str] = set()
    out: List[Dict[str, Any]] = []
    for href in parser.hrefs:
        href = href.strip()
        if not href or href.startswith("#") or href.startswith("?"):
            continue
        low = href.lower().split("?")[0]
        if not low.endswith(".mp4"):
            continue
        url = urllib.parse.urljoin(list_url, href)
        name = os.path.basename(urllib.parse.urlparse(url).path)
        name = urllib.parse.unquote(name)
        if not name.lower().endswith(".mp4"):
            continue
        if url in seen:
            continue
        seen.add(url)
        out.append({"name": name, "url": url, "mtimeTs": 0.0, "size": 0})
    return out


def _safe_rel_parts(rel: str) -> Optional[List[str]]:
    rel = str(rel or "").replace("\\", "/").strip().lstrip("/")
    if not rel:
        return []
    parts: List[str] = []
    for p in rel.split("/"):
        p = p.strip()
        if not p or p == ".":
            continue
        if p == ".." or "/" in p or "\\" in p:
            return None
        parts.append(p)
    return parts


def _parse_html_folders(text: str, list_url: str) -> List[Dict[str, Any]]:
    """从目录页解析子文件夹链接（python -m http.server / Nginx autoindex）。"""
    parser = _HrefParser()
    try:
        parser.feed(text)
    except Exception:
        parser.hrefs = re.findall(r'href=["\']([^"\']+)["\']', text, flags=re.I)
    seen: Set[str] = set()
    out: List[Dict[str, Any]] = []
    for href in parser.hrefs:
        href = (href or "").strip()
        if not href or href.startswith("#") or href.startswith("?") or href.startswith("javascript:"):
            continue
        # 只要目录：以 / 结尾，或无明显文件扩展名
        path_only = href.split("?")[0]
        name = urllib.parse.unquote(path_only.rstrip("/").split("/")[-1] if path_only else "")
        if not name or name in (".", ".."):
            continue
        low = name.lower()
        # 跳过常见文件
        if "." in low and not path_only.rstrip("/").endswith(name):
            # href 带扩展名且不是目录斜杠 → 当文件跳过
            pass
        is_dir = path_only.endswith("/") or ("." not in name)
        if path_only.lower().endswith((".mp4", ".avi", ".mkv", ".mov", ".jpg", ".png", ".txt", ".json", ".html", ".htm", ".css", ".js")):
            is_dir = False
        if path_only.endswith("/"):
            is_dir = True
        if not is_dir:
            continue
        child_url = urllib.parse.urljoin(list_url, href if href.endswith("/") else href + "/")
        if child_url in seen:
            continue
        try:
            base_host = urllib.parse.urlparse(list_url).netloc
            child_host = urllib.parse.urlparse(child_url).netloc
            if base_host and child_host and base_host != child_host:
                continue
        except Exception:
            continue
        seen.add(child_url)
        out.append({"name": name, "url": child_url})
    out.sort(key=lambda x: str(x.get("name") or "").lower())
    return out


def list_remote_dirs(base_url: str, rel_path: str = "") -> Dict[str, Any]:
    """列出 baseUrl 下某相对路径的一级子文件夹（供前端点选，对齐批量离线 dirs）。"""
    base = str(base_url or "").strip()
    if not base:
        raise ValueError("请先填写 baseUrl")
    if not base.endswith("/"):
        base += "/"
    parts = _safe_rel_parts(rel_path)
    if parts is None:
        raise ValueError("相对路径非法")
    rel_enc = "/".join(_quote_path_segment(p) for p in parts)
    if rel_enc:
        rel_enc += "/"
    list_url = _encode_url(urllib.parse.urljoin(base, rel_enc))
    body, headers = _http_get(list_url, timeout=30.0)
    ctype = (headers.get("content-type") or "").lower()
    text = body.decode("utf-8", errors="ignore")
    folders_raw: List[Dict[str, Any]] = []
    if "json" in ctype or text.strip().startswith(("[", "{")):
        try:
            data = json.loads(text)
            rows = data.get("folders") or data.get("dirs") or data.get("data") if isinstance(data, dict) else data
            if isinstance(rows, list):
                for row in rows:
                    if isinstance(row, str):
                        name = row.strip("/").split("/")[-1]
                        path = "/".join(parts + [name]) if parts else name
                        folders_raw.append({"name": name, "path": path})
                    elif isinstance(row, dict):
                        name = str(row.get("name") or "").strip().strip("/")
                        if not name:
                            continue
                        path = str(row.get("path") or "").strip().strip("/")
                        if not path:
                            path = "/".join(parts + [name]) if parts else name
                        folders_raw.append({"name": name, "path": path.replace("\\", "/")})
        except Exception:
            folders_raw = []
    if not folders_raw:
        for f in _parse_html_folders(text, list_url):
            name = str(f.get("name") or "")
            path = "/".join(parts + [name]) if parts else name
            folders_raw.append({"name": name, "path": path})

    parent = "/".join(parts[:-1]) if parts else ""
    return {
        "baseUrl": base,
        "path": "/".join(parts) if parts else "",
        "parentPath": parent,
        "listUrl": list_url,
        "folders": folders_raw,
    }


def _item_key(it: Dict[str, Any]) -> str:
    """远程文件去重键：只用稳定身份，禁止拼 size/mtime。

    旧实现用 url|size|mtime，但目录列表常缺长度/时间，下轮 HEAD 补全后
    key 会变，已 done 的条目对不上 → 同一视频被反复下载检测。
    """
    url = str(it.get("url") or "").strip()
    if url:
        parts = urllib.parse.urlsplit(url)
        # unquote 路径，避免 %20 与空格被当成两个文件
        path = urllib.parse.unquote(parts.path or "")
        host = (parts.netloc or "").lower()
        scheme = (parts.scheme or "http").lower()
        return urllib.parse.urlunsplit((scheme, host, path, "", ""))
    name = str(it.get("name") or "").strip()
    return f"name:{name}" if name else ""


def _canonical_url_key(raw: str) -> str:
    """把任意 url 或旧 key 前缀规范成与 _item_key 一致的形式。"""
    s = str(raw or "").strip()
    if not s:
        return ""
    if "|" in s and s.startswith(("http://", "https://")):
        s = s.split("|", 1)[0]
    if s.startswith(("http://", "https://")):
        return _item_key({"url": s})
    return s


def _lookup_processed(
    processed: Dict[str, Any],
    key: str,
    it: Optional[Dict[str, Any]] = None,
) -> Tuple[str, Dict[str, Any]]:
    """查去重表；兼容旧 key「url|size|mtime」，命中后返回 (实际键, 记录)。"""
    rec = processed.get(key) if key else None
    if isinstance(rec, dict) and rec:
        return key, rec
    want = _canonical_url_key(key) or (_item_key(it) if it else "")
    if want:
        for k, v in list(processed.items()):
            if not isinstance(v, dict) or not v:
                continue
            ck = _canonical_url_key(str(k))
            if ck == want or str(k) == want or str(k).startswith(want + "|"):
                return str(k), v
    return key, {}


def _demote_orphaned_queued(line, state: Optional[Dict[str, Any]] = None) -> int:
    """监视启动时：把遗留 queued 降为 downloaded，只允许补入队一次，禁止每轮重入。"""
    ln = _normalize_watch_line(line)
    n = 0
    with _state_io_lock:
        disk = _load_state(ln)
        processed = disk.setdefault("processed", {})
        for _k, v in list(processed.items()):
            if not isinstance(v, dict):
                continue
            if str(v.get("status") or "") == "queued":
                v["status"] = "downloaded"
                n += 1
        if n:
            _save_state(ln, disk)
        _sync_state_view(state, disk)
    if n:
        blog(
            "http_watch",
            "recover.queued",
            "孤儿 queued 降为 downloaded",
            level="WARNING",
            count=n,
            line=ln,
        )
    return n


def _effective_since_ts(cfg: Dict[str, Any], state: Dict[str, Any]) -> float:
    """过滤水位只用「起始时间」（唯一时间过滤条件）。

    processedProgress 仅作界面展示（最近完成时间），不参与跳过。
    是否已处理看 processed 去重标记（done/detect_failed 等）。
    整批重检：重置已处理进度 → 清标记 + 进度回到起始时间。
    """
    _ = state  # 保留参数兼容调用方
    return _parse_since(cfg.get("sinceDatetime") or "")


def reset_processed_progress(
    since_datetime: Optional[str] = None,
    line: Any = None,
) -> Dict[str, Any]:
    """将已处理进度改回与起始时间一致，并清空已处理标记以便重新入队/预览。"""
    ln = _normalize_watch_line(line)
    cfg = load_config(ln)
    target = str(
        since_datetime if since_datetime is not None else cfg.get("sinceDatetime") or ""
    ).strip()
    if target:
        try:
            _parse_since(target)
        except ValueError:
            return {"ok": False, "message": f"起始时间无效: {target}"}
    with _state_io_lock:
        state = _load_state(ln)
        old_prog = str(state.get("processedProgress") or "")
        old_count = len(state.get("processed") or {})
        state["processedProgress"] = target
        state["processed"] = {}
        _save_state(ln, state)
    rt = _rt(ln)
    with rt.lock:
        # 会话计数也一并清零，避免界面仍显示上一轮「完成/入队/下载」
        rt.status["processedProgress"] = target
        rt.status["downloaded"] = 0
        rt.status["enqueued"] = 0
        rt.status["detectDone"] = 0
        rt.status["detectFailed"] = 0
        rt.status["skipped"] = 0
        rt.status["currentDownload"] = ""
        rt.status["errors"] = []
        rt.status["lastPollAt"] = ""
        rt.status["startedAt"] = ""
        rt.status["finishedAt"] = ""
        rt.status["message"] = (
            f"已重置进度 → {target or '（空，仅按起始时间）'}，"
            f"清除 {old_count} 条已处理标记，本线计数已清零"
        )
    blog(
        "http_watch",
        "progress.reset",
        "重置已处理进度",
        level="WARNING",
        count=old_count,
        status=target or "",
        oldProgress=old_prog,
        line=ln,
    )
    return {
        "ok": True,
        "message": "已处理进度已改回与起始时间一致，本线计数已清零",
        "processedProgress": target,
        "previousProgress": old_prog,
        "clearedProcessed": old_count,
        "sinceDatetime": str(cfg.get("sinceDatetime") or ""),
        "line": ln,
        "status": _status_snapshot(ln, include_queue=False),
    }


def preview(
    cfg: Optional[Dict[str, Any]] = None,
    *,
    max_head: int = 80,
    line: Any = None,
) -> Dict[str, Any]:
    """预览待处理列表。"""
    ln = _normalize_watch_line(
        (cfg or {}).get("line") if cfg and cfg.get("line") not in (None, "") else line
    )
    cfg = cfg or load_config(ln)
    cfg = dict(cfg)
    cfg["line"] = ln
    listing = list_remote_videos(cfg, max_head=max_head)
    state = _load_state(ln)
    since_ts = _effective_since_ts(cfg, state)
    processed = state.get("processed") or {}
    videos = []
    for it in listing.get("videos") or []:
        mt = float(it.get("mtimeTs") or 0)
        if mt and mt < since_ts:
            continue
        key = it.get("key") or _item_key(it)
        _, rec = _lookup_processed(processed, key, it)
        st = str(rec.get("status") or "")
        it2 = dict(it)
        it2["processStatus"] = st or "pending"
        if st in ("done", "detect_failed"):
            continue
        videos.append(it2)
    try:
        preview_limit = int(
            cfg.get("previewLimit") if cfg.get("previewLimit") is not None else 500
        )
    except (TypeError, ValueError):
        preview_limit = 500
    if preview_limit <= 0:
        shown = videos
    else:
        shown = videos[: min(preview_limit, 5000)]
    return {
        "listUrl": listing.get("listUrl"),
        "remoteCount": listing.get("count"),
        "sinceEffective": _fmt_ts(since_ts),
        "processedProgress": state.get("processedProgress") or "",
        "pendingCount": len(videos),
        "previewLimit": preview_limit,
        "videos": shown,
        "line": ln,
    }


def _safe_local_name(remote_name: str, key: str) -> str:
    base = os.path.basename(remote_name) or "video.mp4"
    stem, ext = os.path.splitext(base)
    ext = ext or ".mp4"
    stem = re.sub(r"[^\w\u4e00-\u9fff\-\.\(\) ]+", "_", stem).strip("._ ") or "video"
    digest = hashlib.md5(key.encode("utf-8", errors="ignore")).hexdigest()[:8]
    return f"{stem}_{digest}{ext}"


def _download_to_uploads(url: str, local_name: str) -> str:
    """拉取远程 mp4 到 uploads/。用唯一 .part 名，避免多线路并发 unlink 同名临时文件。"""
    os.makedirs(SAMPLE_VIDEO_DIR, exist_ok=True)
    if not os.path.isdir(SAMPLE_VIDEO_DIR):
        raise OSError(f"uploads 目录不可用: {SAMPLE_VIDEO_DIR}")
    final_path = os.path.join(SAMPLE_VIDEO_DIR, local_name)
    # 唯一临时名：同名 .part 被另一线程删掉时，Linux 上仍打开的 fd 写的是已 unlink inode，
    # 关闭后路径消失，os.replace 会报 Errno 2（与远程目录/权重无关）。
    part_path = os.path.join(
        SAMPLE_VIDEO_DIR,
        f"{local_name}.{uuid.uuid4().hex[:10]}.part",
    )
    req = urllib.request.Request(
        _encode_url(url),
        headers={"User-Agent": "HeiYan-HttpWatch/1.0"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=600.0) as resp, open(part_path, "wb") as f:
            while True:
                chunk = resp.read(1024 * 256)
                if not chunk:
                    break
                f.write(chunk)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        if not os.path.isfile(part_path):
            raise FileNotFoundError(
                f"下载临时文件丢失（可能被清理或并发冲突）: {part_path}"
            )
        size = os.path.getsize(part_path)
        if size <= 0:
            raise OSError(f"下载结果为空文件: {local_name}")
        os.replace(part_path, final_path)
    except Exception:
        try:
            if os.path.isfile(part_path):
                os.remove(part_path)
        except OSError:
            pass
        raise
    return final_path


def _mark_processed(
    line,
    state: Optional[Dict[str, Any]],
    key: str,
    *,
    status: str,
    name: str,
    local_path: str = "",
    error: str = "",
    mtime_ts: float = 0.0,
) -> Dict[str, Any]:
    """原子更新一条 processed（先读盘再改再写）。"""
    ln = _normalize_watch_line(line)
    key = _canonical_url_key(key) or str(key or "").strip()
    record = {
        "status": status,
        "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "name": name,
        "localPath": local_path,
        "error": error,
        "mtimeTs": mtime_ts,
    }
    with _state_io_lock:
        disk = _load_state(ln)
        processed = disk.setdefault("processed", {})
        processed[key] = record
        _purge_processed_aliases(
            processed, key, name=name, when_status=status,
        )
        if status == "done" and mtime_ts > 0:
            cur = str(disk.get("processedProgress") or "")
            cur_ts = 0.0
            if cur:
                try:
                    cur_ts = _parse_since(cur)
                except ValueError:
                    cur_ts = 0.0
            if mtime_ts >= cur_ts:
                disk["processedProgress"] = _fmt_ts(mtime_ts)
        _save_state(ln, disk)
        _sync_state_view(state, disk)
    rt = _rt(ln)
    with rt.lock:
        rt.status["processedProgress"] = (state or disk).get("processedProgress") or ""
    return record


def _is_in_detect_pipeline(line, key: str, name: str) -> bool:
    """该文件是否仍在 inflight / 离线队列中。"""
    ln = _normalize_watch_line(line)
    rt = _rt(ln)
    key_c = _canonical_url_key(key) or key
    base = os.path.basename(str(name or "")).strip()
    with rt.lock:
        for k in list(rt.inflight):
            ck = _canonical_url_key(k) or k
            if k == key or ck == key_c:
                return True
    try:
        q = odq.get_status()
    except Exception:
        return False
    src_want = _watch_source(ln)
    cur_name = str(q.get("currentFile") or "")
    cur_src = str(q.get("currentSource") or "")
    if base and cur_name and (
        cur_name == base or cur_name == name or os.path.basename(cur_name) == base
    ):
        if odq._source_matches(cur_src, src_want) or odq._source_matches(cur_src, "http_watch"):
            # 同线或未标注线的旧任务
            if cur_src in ("", "http_watch") or cur_src == src_want:
                return True
    for item in q.get("queue") or []:
        js = str(item.get("source") or "")
        if not (js == src_want or js in ("http_watch", "")):
            continue
        n = str(item.get("name") or "")
        if base and (n == base or n == name or os.path.basename(n) == base):
            return True
    return False


def _looks_already_detected(name: str) -> bool:
    base = os.path.basename(str(name or "")).strip()
    if not base:
        return False
    stem = os.path.splitext(base)[0]
    if not stem:
        return False
    try:
        from config import OUTPUT_DIR

        root = OUTPUT_DIR
        if not os.path.isdir(root):
            return False
        candidates = {stem, stem.replace(" ", "_"), stem.replace(" ", "")}
        for d in os.listdir(root):
            if d in candidates or d.startswith(stem + "_") or d.startswith(stem + "/"):
                full = os.path.join(root, d)
                if os.path.isdir(full):
                    return True
    except Exception:
        pass
    return False


def _heal_orphan_queued(
    line,
    state: Optional[Dict[str, Any]],
    key: str,
    *,
    name: str,
    local_path: str = "",
    mtime_ts: float = 0.0,
) -> str:
    ln = _normalize_watch_line(line)
    rt = _rt(ln)
    if _looks_already_detected(name):
        _mark_processed(
            ln, state, key,
            status="done",
            name=name,
            local_path=local_path,
            mtime_ts=mtime_ts,
        )
        with rt.lock:
            rt.inflight.discard(key)
            rt.inflight.discard(_canonical_url_key(key) or key)
        blog(
            "http_watch",
            "heal.queued_done",
            "孤儿 queued 已有检测结果，标为完成",
            level="WARNING",
            video=name,
            key=key,
            line=ln,
        )
        return "done"
    _mark_processed(
        ln, state, key,
        status="downloaded",
        name=name,
        local_path=local_path,
        mtime_ts=mtime_ts,
    )
    with rt.lock:
        rt.inflight.discard(key)
        rt.inflight.discard(_canonical_url_key(key) or key)
    blog(
        "http_watch",
        "heal.queued_demote",
        "孤儿 queued 降为 downloaded，允许补检",
        level="WARNING",
        video=name,
        key=key,
        line=ln,
    )
    return "downloaded"


def _busy_upload_paths() -> Set[str]:
    busy: Set[str] = set()
    with task_lock:
        for t in task_states.values():
            if not isinstance(t, dict):
                continue
            if t.get("status") not in (
                "pending", "starting", "running", "detecting",
                "paused", "stopping", "finalizing",
            ):
                continue
            p = t.get("video_path") or ""
            if p:
                try:
                    busy.add(os.path.realpath(p))
                except OSError:
                    busy.add(p)
    for ln in WATCH_LINES:
        rt = _rt(ln)
        with rt.lock:
            cur = str(rt.status.get("currentDownload") or "")
        if cur:
            busy.add(os.path.realpath(cur) if os.path.exists(cur) else cur)
    return busy


def cleanup_uploads(
    retain_hours: int = 168,
    max_gb: float = 20.0,
) -> Dict[str, Any]:
    """删除 uploads 中超过保留时长的文件；超容量再删最旧。"""
    root = SAMPLE_VIDEO_DIR
    os.makedirs(root, exist_ok=True)
    now = time.time()
    retain_sec = max(1, int(retain_hours)) * 3600
    busy = _busy_upload_paths()
    files: List[Dict[str, Any]] = []
    removed: List[str] = []
    for name in os.listdir(root):
        if name.startswith("."):
            continue
        full = os.path.join(root, name)
        if not os.path.isfile(full):
            continue
        if full.endswith(".part"):
            try:
                st = os.stat(full)
            except OSError:
                continue
            if now - st.st_mtime > 7200:
                try:
                    real = os.path.realpath(full)
                    if real not in busy:
                        os.remove(full)
                        removed.append(name)
                except OSError:
                    pass
            continue
        try:
            st = os.stat(full)
            real = os.path.realpath(full)
        except OSError:
            continue
        files.append({
            "name": name,
            "path": full,
            "real": real,
            "mtime": st.st_mtime,
            "size": st.st_size,
        })

    for f in files:
        if f["real"] in busy:
            continue
        if now - float(f["mtime"]) >= retain_sec:
            try:
                os.remove(f["path"])
                removed.append(f["name"])
                f["gone"] = True
            except OSError:
                pass

    remain = [f for f in files if not f.get("gone") and os.path.isfile(f["path"])]
    total = sum(int(f["size"]) for f in remain)
    limit = max(1.0, float(max_gb)) * (1024 ** 3)
    if total > limit:
        remain.sort(key=lambda x: float(x["mtime"]))
        for f in remain:
            if total <= limit:
                break
            if f["real"] in busy:
                continue
            try:
                os.remove(f["path"])
                removed.append(f["name"])
                total -= int(f["size"])
            except OSError:
                pass

    remain_bytes = 0
    try:
        for name in os.listdir(root):
            full = os.path.join(root, name)
            if os.path.isfile(full):
                remain_bytes += int(os.path.getsize(full))
    except OSError:
        remain_bytes = total

    return {
        "removed": removed,
        "removedCount": len(removed),
        "remainBytes": remain_bytes,
    }


def _ensure_cleanup_thread() -> None:
    global _cleanup_thread
    with _cleanup_lock:
        if _cleanup_thread and _cleanup_thread.is_alive():
            return

        def _loop():
            while True:
                try:
                    # 清理策略取各线中最严（保留小时最小、容量最小）
                    cfgs = load_all_configs()
                    retain = min(int(c.get("retainHours") or 168) for c in cfgs.values())
                    max_gb = min(float(c.get("maxUploadsGb") or 20) for c in cfgs.values())
                    cleanup_uploads(retain, max_gb)
                except Exception as exc:
                    blog(
                        "http_watch",
                        "cleanup.uploads_fail",
                        "uploads 清理失败",
                        level="ERROR",
                        error=str(exc),
                    )
                try:
                    from services.evidence import cleanup_old_session_dirs
                    cleanup_old_session_dirs(base_dir=None, scan_prefixes=("",))
                except Exception as exc:
                    blog(
                        "http_watch",
                        "cleanup.outputs_fail",
                        "outputs 清理失败",
                        level="ERROR",
                        error=str(exc),
                    )
                for _ in range(180):
                    time.sleep(10)

        t = threading.Thread(target=_loop, daemon=True, name="http-watch-cleanup")
        _cleanup_thread = t
        t.start()


def _on_detect_finished(result: Dict[str, Any]) -> None:
    job = result.get("job") or {}
    meta = job.get("meta") or {}
    ln = _normalize_watch_line(
        meta.get("watchLine") or job.get("line") or meta.get("line")
    )
    rt = _rt(ln)
    key = str(meta.get("key") or "").strip()
    name = str(job.get("name") or meta.get("remoteName") or "")
    mtime_ts = float(meta.get("mtimeTs") or 0)
    local_path = str(job.get("path") or "")
    if not key:
        key = _item_key({
            "url": meta.get("url") or "",
            "name": name or meta.get("remoteName") or "",
        })
    key = _canonical_url_key(key) or key
    if not key:
        blog(
            "http_watch",
            "detect.no_key",
            "检测结束但无去重 key",
            level="ERROR",
            video=name,
            line=ln,
        )
        return
    src = _watch_source(ln)
    if result.get("ok"):
        _mark_processed(
            ln, None, key,
            status="done",
            name=name,
            local_path=local_path,
            mtime_ts=mtime_ts,
        )
        with rt.lock:
            rt.inflight.discard(key)
            rt.inflight.discard(_canonical_url_key(key) or key)
            rt.status["detectDone"] = int(rt.status.get("detectDone") or 0) + 1
            rt.status["message"] = f"检测完成: {name}"
        blog("http_watch", "detect.done", "检测完成", video=name, key=key, source=src, line=ln)
    else:
        err = str(result.get("error") or result.get("status") or "failed")
        _mark_processed(
            ln, None, key,
            status="detect_failed",
            name=name,
            local_path=local_path,
            error=err,
            mtime_ts=mtime_ts,
        )
        with rt.lock:
            rt.inflight.discard(key)
            rt.inflight.discard(_canonical_url_key(key) or key)
            rt.status["detectFailed"] = int(rt.status.get("detectFailed") or 0) + 1
        _push_error(ln, name, _humanize_error(err, action="detect"))
        blog(
            "http_watch",
            "detect.fail",
            "检测失败",
            level="ERROR",
            video=name,
            key=key,
            error=err,
            source=src,
            line=ln,
        )


def _watch_loop(line, cfg: Dict[str, Any]) -> None:
    ln = _normalize_watch_line(line)
    rt = _rt(ln)
    list_url = ""
    try:
        list_url = build_list_url(cfg)
    except Exception as exc:
        with rt.lock:
            rt.status["state"] = "idle"
            rt.status["message"] = str(exc)
            rt.thread = None
        return

    with rt.lock:
        rt.status["state"] = "running"
        rt.status["line"] = ln
        rt.status["listUrl"] = list_url
        rt.status["message"] = f"HTTP 监视运行中（{ln} 线）"
        rt.status["startedAt"] = time.strftime("%Y-%m-%d %H:%M:%S")
        rt.status["finishedAt"] = ""
        rt.status["downloaded"] = 0
        rt.status["enqueued"] = 0
        rt.status["detectDone"] = 0
        rt.status["detectFailed"] = 0
        rt.status["skipped"] = 0
        rt.status["errors"] = []

    try:
        _demote_orphaned_queued(ln)
    except Exception as exc:
        blog(
            "http_watch",
            "recover.fail",
            "启动恢复 queued 失败",
            level="ERROR",
            error=str(exc),
            line=ln,
        )

    _ensure_cleanup_thread()
    blog(
        "http_watch",
        "watch.start",
        "开始监视",
        url=list_url,
        status=str(cfg.get("sinceDatetime") or ""),
        line=ln,
    )

    try:
        while not rt.stop_flag.is_set():
            cfg = load_config(ln)
            interval = max(5, int(cfg.get("pollIntervalSec") or 15))
            try:
                _poll_once(ln, cfg)
            except Exception as exc:
                traceback.print_exc()
                nice = _humanize_error(exc, action="poll")
                with rt.lock:
                    rt.status["message"] = nice
                _push_error(ln, "", nice)
                blog(
                    "http_watch",
                    "poll.fail",
                    nice,
                    level="ERROR",
                    error=str(exc),
                    url=list_url,
                    line=ln,
                )
            with rt.lock:
                rt.status["lastPollAt"] = time.strftime("%Y-%m-%d %H:%M:%S")
            for _ in range(interval):
                if rt.stop_flag.is_set():
                    break
                time.sleep(1.0)
    finally:
        with rt.lock:
            rt.status["state"] = "idle"
            rt.status["currentDownload"] = ""
            rt.status["finishedAt"] = time.strftime("%Y-%m-%d %H:%M:%S")
            if rt.stop_flag.is_set():
                rt.status["message"] = f"监视已停止（{ln} 线）"
            elif not rt.status.get("message"):
                rt.status["message"] = f"监视结束（{ln} 线）"
            rt.thread = None
        blog("http_watch", "watch.stop", "监视结束", url=list_url, line=ln)


def _poll_once(line, cfg: Dict[str, Any]) -> None:
    ln = _normalize_watch_line(line)
    rt = _rt(ln)
    listing = list_remote_videos(cfg, max_head=40)
    state = _load_state(ln)
    since_ts = _effective_since_ts(cfg, state)
    processed = state.get("processed") or {}
    stable_wait = max(0, int(cfg.get("stableWaitSec") or 0))

    videos = list(listing.get("videos") or [])
    # 轮询下载按 mtime 升序，旧文件优先；预览列表仍可按文件名排
    videos.sort(key=lambda x: float(x.get("mtimeTs") or 0))
    poll_stats = {
        "found": len(videos),
        "skippedBeforeSince": 0,
        "skippedDone": 0,
        "skippedQueued": 0,
        "skippedInflight": 0,
        "downloaded": 0,
        "enqueued": 0,
        "downloadFailed": 0,
    }

    for it in videos:
        if rt.stop_flag.is_set():
            break
        with _state_io_lock:
            fresh = _load_state(ln)
            _sync_state_view(state, fresh)
            processed = state.get("processed") or {}
            since_ts = _effective_since_ts(cfg, state)

        mt = float(it.get("mtimeTs") or 0)
        if mt and mt < since_ts:
            with rt.lock:
                rt.status["skipped"] = int(rt.status.get("skipped") or 0) + 1
            poll_stats["skippedBeforeSince"] += 1
            continue
        key = it.get("key") or _item_key(it)
        if not key:
            continue
        found_key, rec = _lookup_processed(processed, key, it)
        st = str(rec.get("status") or "")
        if st in ("done", "detect_failed"):
            if found_key and found_key != key:
                _mark_processed(
                    ln, state, key,
                    status=st,
                    name=str(rec.get("name") or it.get("name") or ""),
                    local_path=str(rec.get("localPath") or ""),
                    error=str(rec.get("error") or ""),
                    mtime_ts=float(rec.get("mtimeTs") or mt or 0),
                )
                processed = state.get("processed") or {}
            poll_stats["skippedDone"] += 1
            continue

        with rt.lock:
            already_inflight = key in rt.inflight or (
                bool(found_key) and found_key in rt.inflight
            )
        if already_inflight:
            poll_stats["skippedInflight"] += 1
            continue

        local_path = str(rec.get("localPath") or "")
        name = str(it.get("name") or rec.get("name") or "video.mp4")
        if st == "queued":
            if _is_in_detect_pipeline(ln, key, name):
                poll_stats["skippedQueued"] += 1
                continue
            healed = _heal_orphan_queued(
                ln, state, key,
                name=name,
                local_path=local_path,
                mtime_ts=float(rec.get("mtimeTs") or mt or 0),
            )
            processed = state.get("processed") or {}
            if healed == "done":
                poll_stats["skippedDone"] += 1
                continue
            st = "downloaded"
            _, rec = _lookup_processed(processed, key, it)
            local_path = str(rec.get("localPath") or local_path)
        if st == "downloaded":
            if found_key and found_key != key and str(rec.get("status") or "") == "downloaded":
                _mark_processed(
                    ln, state, key,
                    status="downloaded",
                    name=name,
                    local_path=local_path,
                    mtime_ts=float(rec.get("mtimeTs") or mt or 0),
                )
                processed = state.get("processed") or {}
            if local_path and os.path.isfile(local_path):
                if _enqueue_local(ln, it, local_path, key, state):
                    poll_stats["enqueued"] += 1
                    processed = state.get("processed") or {}
                continue
            st = ""

        name = str(it.get("name") or "video.mp4")
        url = str(it.get("url") or "")
        if not url:
            continue

        if stable_wait:
            time.sleep(min(stable_wait, 10))

        local_name = _safe_local_name(name, key)
        with rt.lock:
            rt.status["currentDownload"] = name
            rt.status["message"] = f"下载中: {name}"
        try:
            t0 = time.perf_counter()
            local_path = _download_to_uploads(url, local_name)
            with rt.lock:
                rt.status["downloaded"] = int(rt.status.get("downloaded") or 0) + 1
                rt.status["currentDownload"] = ""
                rt.status["message"] = f"下载完成，正在入队: {name}"
            _mark_processed(
                ln, state, key,
                status="downloaded",
                name=name,
                local_path=local_path,
                mtime_ts=mt,
            )
            poll_stats["downloaded"] += 1
            blog(
                "http_watch",
                "download.ok",
                "下载完成",
                video=name,
                path=local_path,
                duration_ms=int((time.perf_counter() - t0) * 1000),
                time_source=str(it.get("timeSource") or ""),
                line=ln,
            )
            # 停止请求不会打断正在进行的下载；落盘后若已要求停止则不入队，
            # 下次开启监视会从 downloaded 状态继续入队检测。
            if rt.stop_flag.is_set():
                with rt.lock:
                    rt.status["message"] = f"已停止；文件已落盘待下次检测: {name}"
                continue
            ok = _enqueue_local(ln, it, local_path, key, state)
            if ok:
                poll_stats["enqueued"] += 1
            else:
                with rt.lock:
                    rt.status["message"] = f"下载完成但入队失败，下轮重试: {name}"
        except Exception as exc:
            nice = _humanize_error(exc, action="download")
            with rt.lock:
                rt.status["currentDownload"] = ""
                rt.status["message"] = f"{nice}；下轮重试：{name}"
            _push_error(ln, name, nice)
            poll_stats["downloadFailed"] += 1
            blog(
                "http_watch",
                "download.fail",
                nice,
                level="ERROR",
                video=name,
                error=str(exc),
                line=ln,
            )
        finally:
            with rt.lock:
                if str(rt.status.get("currentDownload") or "") == name:
                    rt.status["currentDownload"] = ""
                msg = str(rt.status.get("message") or "")
                if msg.startswith("下载中:"):
                    rt.status["message"] = f"HTTP 监视运行中（{ln} 线）"

    with rt.lock:
        if not str(rt.status.get("currentDownload") or ""):
            msg = str(rt.status.get("message") or "")
            if (not msg) or msg.startswith("下载中:") or "正在启动" in msg:
                rt.status["message"] = f"HTTP 监视运行中，等待新文件（{ln} 线）"

    if (
        poll_stats["downloaded"]
        or poll_stats["enqueued"]
        or poll_stats["downloadFailed"]
        or poll_stats["found"] == 0
    ):
        blog(
            "http_watch",
            "poll.summary",
            "轮询摘要",
            count=poll_stats["found"],
            downloaded=poll_stats["downloaded"],
            enqueued=poll_stats["enqueued"],
            downloadFailed=poll_stats["downloadFailed"],
            skippedBeforeSince=poll_stats["skippedBeforeSince"],
            skippedDone=poll_stats["skippedDone"],
            skippedQueued=poll_stats["skippedQueued"],
            skippedInflight=poll_stats["skippedInflight"],
            line=ln,
        )


def _enqueue_local(
    line,
    it: Dict[str, Any],
    local_path: str,
    key: str,
    state: Dict[str, Any],
) -> bool:
    """入共用检测队列。成功返回 True。"""
    ln = _normalize_watch_line(line)
    rt = _rt(ln)
    src = _watch_source(ln)
    with _state_io_lock:
        fresh = _load_state(ln)
        _sync_state_view(state, fresh)
    _, rec = _lookup_processed(state.get("processed") or {}, key, it)
    st = str(rec.get("status") or "")
    if st in ("done", "detect_failed", "queued"):
        return True
    key = _canonical_url_key(key) or key
    with rt.lock:
        if key in rt.inflight:
            return True
        rt.inflight.add(key)
    name = str(it.get("name") or os.path.basename(local_path))
    plate = os.path.splitext(name)[0]
    mt = float(it.get("mtimeTs") or 0)
    try:
        odq.enqueue(
            source=src,
            path=local_path,
            name=name,
            plate=plate,
            line=ln,
            meta={
                "key": key,
                "url": it.get("url"),
                "remoteName": name,
                "mtimeTs": mt,
                "watchLine": ln,
            },
            on_finished=_on_detect_finished,
        )
    except Exception as exc:
        with rt.lock:
            rt.inflight.discard(key)
        _push_error(ln, name, _humanize_error(exc, action="enqueue"))
        blog(
            "http_watch",
            "enqueue.fail",
            "入队失败",
            level="ERROR",
            video=name,
            error=str(exc),
            line=ln,
        )
        return False
    _mark_processed(
        ln, state, key,
        status="queued",
        name=name,
        local_path=local_path,
        mtime_ts=mt,
    )
    with rt.lock:
        rt.status["enqueued"] = int(rt.status.get("enqueued") or 0) + 1
        rt.status["currentDownload"] = ""
        rt.status["message"] = f"已入队检测: {name}"
    blog(
        "http_watch",
        "enqueue.ok",
        "已入队检测",
        video=name,
        path=local_path,
        key=key,
        source=src,
        line=ln,
        time_source=str(it.get("timeSource") or ""),
    )
    return True


def start_watch(cfg_updates: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    updates = cfg_updates if isinstance(cfg_updates, dict) else {}
    ln = _normalize_watch_line(updates.get("line") if updates else None)
    rt = _rt(ln)
    with rt.lock:
        if rt.status.get("state") in ("running", "stopping") or (
            rt.thread and rt.thread.is_alive()
        ):
            return {
                "ok": False,
                "message": f"{ln} 线 HTTP 监视已在运行",
                "status": get_status(ln),
            }

    if updates:
        cfg = save_config(updates, line=ln)
    else:
        cfg = load_config(ln)

    try:
        preview(cfg, max_head=40, line=ln)
    except Exception as exc:
        return {
            "ok": False,
            "message": _humanize_error(exc, action="start"),
            "status": get_status(ln),
        }

    rt.stop_flag.clear()

    def _run():
        _watch_loop(ln, cfg)

    with rt.lock:
        rt.status["state"] = "running"
        rt.status["line"] = ln
        rt.status["message"] = f"正在启动 HTTP 监视（{ln} 线）…"
        t = threading.Thread(target=_run, daemon=True, name=f"http-watch-{ln}")
        rt.thread = t
        t.start()

    return {
        "ok": True,
        "message": f"已启动 {ln} 线 HTTP 监视",
        "status": get_status(ln),
        "line": ln,
    }


def stop_watch(
    *,
    clear_queue: bool = True,
    line: Any = None,
    all_lines: bool = False,
) -> Dict[str, Any]:
    """停止监视。line 指定单线；all_lines 或 line 空且 all_lines 时停全部。

    兼容旧调用 stop_watch()：若有任一运行中则停全部（顶栏场景）。
    """
    if all_lines or line in (None, "", "all", "*"):
        # 旧无参 stop：停全部运行中的线
        stopped = []
        any_active = False
        for ln in WATCH_LINES:
            rt = _rt(ln)
            with rt.lock:
                active = rt.status.get("state") in ("running", "stopping")
            if active:
                any_active = True
                with rt.lock:
                    rt.status["state"] = "stopping"
                    rt.status["message"] = f"正在停止监视（{ln} 线）…"
                rt.stop_flag.set()
                stopped.append(ln)
        if clear_queue:
            odq.request_stop(source="http_watch")
        if not any_active and not stopped:
            return {
                "ok": False,
                "message": "当前没有运行中的监视",
                "status": get_status(),
            }
        blog(
            "http_watch",
            "watch.stop_request",
            "已请求停止全部监视",
            clearQueue=clear_queue,
            lines=",".join(stopped),
        )
        return {
            "ok": True,
            "message": f"已请求停止监视（{','.join(stopped) or '无'}）",
            "status": get_status(),
            "stoppedLines": stopped,
        }

    ln = _normalize_watch_line(line)
    rt = _rt(ln)
    with rt.lock:
        if rt.status.get("state") not in ("running", "stopping"):
            return {
                "ok": False,
                "message": f"{ln} 线当前没有运行中的监视",
                "status": get_status(ln),
            }
        rt.status["state"] = "stopping"
        rt.status["message"] = f"正在停止监视（{ln} 线）…"
    rt.stop_flag.set()
    if clear_queue:
        odq.request_stop(source=_watch_source(ln))
    blog(
        "http_watch",
        "watch.stop_request",
        "已请求停止监视",
        clearQueue=clear_queue,
        line=ln,
    )
    return {
        "ok": True,
        "message": f"已请求停止 {ln} 线监视",
        "status": get_status(ln),
        "line": ln,
    }


def foreground_block_message(*, source: str = "") -> Optional[str]:
    if not is_watch_active() and not odq.is_queue_active():
        return None
    src = str(source or "").strip().lower()
    if src in ("exchange", "vehicle", "jc"):
        return None
    # 任一运行中的线允许打断则放行
    if is_watch_active():
        allow = False
        for ln in WATCH_LINES:
            if is_watch_active(ln) and bool(load_config(ln).get("allowForegroundInterrupt")):
                allow = True
                break
        if allow:
            return None
    if not is_watch_active():
        return None
    downs = current_downloads()
    detail = "HTTP 监视运行中"
    if downs:
        detail += f"（{', '.join(downs)}）"
    return (
        f"{detail}。请先停止监视，或在「HTTP目录监视」页开启「允许前台打断」。"
    )
