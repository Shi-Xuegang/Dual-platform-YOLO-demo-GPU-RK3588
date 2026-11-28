"""结构化业务日志。

写入：
  logs/business.jsonl  — JSON 行（主查）
  logs/error.log       — WARNING+ 纯文本摘要
  控制台               — 与原先 print 风格接近的一行摘要（便于 service.sh → app.log）

用法：
  from business_log import blog
  blog("http_watch", "watch.start", "开始监视", listUrl=url)
  blog("offline_queue", "job.fail", "检测失败", level="ERROR", video=name, error=err)
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from datetime import datetime
from logging.handlers import TimedRotatingFileHandler
from typing import Any, Optional

LOG_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "logs")
os.makedirs(LOG_DIR, exist_ok=True)

_LOCK = threading.Lock()
_READY = False
_BIZ_LOGGER: Optional[logging.Logger] = None
_ERR_LOGGER: Optional[logging.Logger] = None

# 允许出现在 JSON 顶层的关联字段（其余进 extra）
_KNOWN_KEYS = frozenset({
    "task_id", "slbh", "video", "source", "plate", "line",
    "duration_ms", "error", "status", "count", "pending",
    "url", "path", "key", "retry", "http_status", "time_source",
    "downloaded", "enqueued", "downloadFailed",
    "skippedBeforeSince", "skippedDone", "skippedQueued", "skippedInflight",
    "fileCount", "mediaOnly", "clearQueue", "fxfs", "oldProgress",
})

_SENSITIVE_SUBSTR = ("password", "token", "secret", "authorization", "passwd")


def _scrub(value: Any) -> Any:
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            lk = str(k).lower()
            if any(s in lk for s in _SENSITIVE_SUBSTR):
                out[k] = "***"
            else:
                out[k] = _scrub(v)
        return out
    if isinstance(value, (list, tuple)):
        return [_scrub(v) for v in value]
    if isinstance(value, str) and len(value) > 800:
        return value[:800] + "…"
    return value


def _ensure_loggers() -> None:
    global _READY, _BIZ_LOGGER, _ERR_LOGGER
    if _READY:
        return
    with _LOCK:
        if _READY:
            return

        biz = logging.getLogger("heiyan.business")
        biz.setLevel(logging.INFO)
        biz.propagate = False
        if not biz.handlers:
            biz_path = os.path.join(LOG_DIR, "business.jsonl")
            fh = TimedRotatingFileHandler(
                biz_path,
                when="midnight",
                interval=1,
                backupCount=30,
                encoding="utf-8",
            )
            fh.setFormatter(logging.Formatter("%(message)s"))
            biz.addHandler(fh)

        err = logging.getLogger("heiyan.business.error")
        err.setLevel(logging.WARNING)
        err.propagate = False
        if not err.handlers:
            err_path = os.path.join(LOG_DIR, "error.log")
            eh = TimedRotatingFileHandler(
                err_path,
                when="midnight",
                interval=1,
                backupCount=30,
                encoding="utf-8",
            )
            eh.setFormatter(logging.Formatter(
                "%(asctime)s [%(levelname)s] %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            ))
            err.addHandler(eh)

        _BIZ_LOGGER = biz
        _ERR_LOGGER = err
        _READY = True


def _level_num(level: str) -> int:
    return {
        "DEBUG": logging.DEBUG,
        "INFO": logging.INFO,
        "WARNING": logging.WARNING,
        "ERROR": logging.ERROR,
        "CRITICAL": logging.CRITICAL,
    }.get(str(level or "INFO").upper(), logging.INFO)


def blog(
    module: str,
    event: str,
    msg: str = "",
    *,
    level: str = "INFO",
    **fields: Any,
) -> None:
    """写一条结构化业务日志。"""
    try:
        _ensure_loggers()
    except Exception:
        return

    level_u = str(level or "INFO").upper()
    now = datetime.now()
    record: dict = {
        "ts": now.strftime("%Y-%m-%d %H:%M:%S"),
        "level": level_u,
        "module": str(module or ""),
        "event": str(event or ""),
        "msg": str(msg or ""),
    }

    extra: dict = {}
    for k, v in fields.items():
        if v is None or v == "":
            continue
        if k in _KNOWN_KEYS:
            record[k] = _scrub(v)
        else:
            extra[k] = _scrub(v)
    if extra:
        record["extra"] = extra

    try:
        line = json.dumps(record, ensure_ascii=False, default=str)
    except Exception:
        line = json.dumps({
            "ts": record["ts"],
            "level": level_u,
            "module": record["module"],
            "event": record["event"],
            "msg": record["msg"],
        }, ensure_ascii=False)

    assert _BIZ_LOGGER is not None and _ERR_LOGGER is not None
    try:
        _BIZ_LOGGER.log(_level_num(level_u), line)
    except Exception:
        pass

    # 控制台 / app.log：可读一行
    bits = [f"[{module}]", event]
    if msg:
        bits.append(str(msg))
    for k in ("slbh", "video", "task_id", "source", "status", "error", "count"):
        if k in record:
            bits.append(f"{k}={record[k]}")
    summary = " ".join(str(b) for b in bits)
    try:
        print(summary, flush=True)
    except Exception:
        pass

    if _level_num(level_u) >= logging.WARNING:
        try:
            _ERR_LOGGER.log(_level_num(level_u), summary)
        except Exception:
            pass


class timed_blog:
    """with timed_blog(...) as t: ... 结束时自动带 duration_ms。"""

    def __init__(self, module: str, event: str, msg: str = "", *, level: str = "INFO", **fields: Any):
        self.module = module
        self.event = event
        self.msg = msg
        self.level = level
        self.fields = dict(fields)
        self._t0 = 0.0
        self.ok = True
        self.error = ""

    def __enter__(self) -> "timed_blog":
        self._t0 = time.perf_counter()
        return self

    def __exit__(self, exc_type, exc, _tb) -> bool:
        ms = int((time.perf_counter() - self._t0) * 1000)
        level = self.level
        fields = dict(self.fields)
        fields["duration_ms"] = ms
        msg = self.msg
        if exc is not None:
            level = "ERROR"
            fields["error"] = str(exc)
            self.ok = False
            self.error = str(exc)
            if not msg:
                msg = "异常"
        elif not self.ok:
            level = "ERROR" if level == "INFO" else level
            if self.error:
                fields["error"] = self.error
        blog(self.module, self.event, msg, level=level, **fields)
        return False
