"""批量离线视频检测：按 U 盘/系统盘根目录 + IP_文件号扫 mp4，串行静默检测并入库。

- 车牌栏写入视频主名（含序号），如 160.169.13.202_5_1 (101)
- 默认 skip 监管平台上报；无 SLBH 故不车检推送
- 与现有 detecting 任务互斥
"""
from __future__ import annotations

import json
import os
import threading
import time
import traceback
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from config import (
    conf_path,
    get_server_video_roots,
    is_allowed_server_video_path,
)
from services import offline_detect_queue as odq
from services.state import task_lock, task_states

_CONFIG_PATH = conf_path("batch_offline_config.json")

_lock = threading.RLock()
_worker_thread: Optional[threading.Thread] = None

_DEFAULT_CFG = {
    "rootId": "",
    "subPath": "",
    # direct：点选到的目录就是视频目录；ipFileNo：兼容旧「IP_文件号」拼接
    "folderMode": "direct",
    "ip": "",
    "fileNo": "",
    "sinceDatetime": "2026-09-21 12:00:00",
    "line": "",
    # False：批量运行中禁止前台视频/摄像头启动；True：允许前台打断并停止批量队列
    "allowForegroundInterrupt": False,
    # 本次只测前 N 个（mtime 升序）；0 或负数表示全部
    "limitCount": 10,
}

_status: Dict[str, Any] = {
    "state": "idle",  # idle | running | stopping
    "message": "",
    "folder": "",
    "total": 0,
    "done": 0,
    "failed": 0,
    "skipped": 0,
    "currentFile": "",
    "currentTaskId": "",
    "startedAt": "",
    "finishedAt": "",
    "errors": [],  # [{file, message}]
    "queue": [],  # preview names remaining / last list
}


def _broadcast_noop(task_id, message):
    return None


def load_config() -> Dict[str, Any]:
    cfg = dict(_DEFAULT_CFG)
    try:
        if _CONFIG_PATH and os.path.isfile(_CONFIG_PATH):
            with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f) or {}
            if isinstance(data, dict):
                for k in _DEFAULT_CFG:
                    if k in data and data[k] is not None:
                        cfg[k] = data[k]
    except Exception as exc:
        print(f"[BatchOffline] 读配置失败: {exc}", flush=True)
    return cfg


def save_config(updates: Dict[str, Any]) -> Dict[str, Any]:
    cfg = load_config()
    for k in _DEFAULT_CFG:
        if k not in updates or updates[k] is None:
            continue
        if k == "allowForegroundInterrupt":
            cfg[k] = bool(updates[k])
        elif k == "limitCount":
            try:
                cfg[k] = int(updates[k])
            except (TypeError, ValueError):
                cfg[k] = 10
        else:
            cfg[k] = updates[k]
    os.makedirs(os.path.dirname(_CONFIG_PATH) or ".", exist_ok=True)
    with open(_CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    return cfg


def is_batch_active() -> bool:
    with _lock:
        if str(_status.get("state") or "") in ("running", "stopping"):
            return True
    try:
        from services import http_watch as hw
        if hw.is_watch_active():
            return True
    except Exception:
        pass
    return odq.is_queue_active()


def get_status() -> Dict[str, Any]:
    cfg = load_config()
    with _lock:
        out = dict(_status)
    # 供前端状态条 / 开关展示（不含内部 stop_flag）
    out.pop("_stop_flag", None)
    out["allowForegroundInterrupt"] = bool(cfg.get("allowForegroundInterrupt"))
    out["active"] = out.get("state") in ("running", "stopping")
    q = odq.get_status()
    out["sharedQueue"] = q
    # 当前若共用队列在跑 usb，补上来源
    if q.get("currentSource") == "usb" and not out.get("currentFile"):
        out["currentFile"] = q.get("currentFile") or ""
        out["currentTaskId"] = q.get("currentTaskId") or ""
    out["currentSource"] = "usb" if out.get("active") else (q.get("currentSource") or "")
    return out


def foreground_block_message(*, source: str = "") -> Optional[str]:
    """前台视频/摄像头启动前调用。返回阻断文案；None 表示允许。

    - 默认禁止打断批量 / HTTP 监视
    - allowForegroundInterrupt=True 时允许（调用方应再 stop）
    - source=exchange（车检）始终允许（调用方应再 stop）
    """
    usb_on = False
    with _lock:
        usb_on = str(_status.get("state") or "") in ("running", "stopping")
    http_on = False
    try:
        from services import http_watch as hw
        http_on = hw.is_watch_active()
    except Exception:
        http_on = False
    queue_on = odq.is_queue_active()
    if not usb_on and not http_on and not queue_on:
        return None
    src = str(source or "").strip().lower()
    if src in ("exchange", "vehicle", "jc"):
        return None
    cfg = load_config()
    if usb_on and bool(cfg.get("allowForegroundInterrupt")):
        # USB 允许打断时，仍检查 HTTP 监视开关
        pass
    elif usb_on:
        with _lock:
            done = int(_status.get("done") or 0)
            total = int(_status.get("total") or 0)
            cur = str(_status.get("currentFile") or "")
        detail = f"进度 {done}/{total}"
        if cur:
            detail += f"，当前 {cur}"
        return (
            f"批量离线检测进行中（{detail}）。"
            f"请先停止批量，或在「批量离线检测」页开启「允许前台打断」。"
        )
    if http_on:
        try:
            from services import http_watch as hw
            msg = hw.foreground_block_message(source=source)
            if msg:
                return msg
        except Exception:
            return "HTTP 目录监视运行中，请先停止监视。"
    if queue_on and not usb_on and not http_on:
        q = odq.get_status()
        return (
            f"离线检测队列运行中（来源 {q.get('currentSource') or '-'}："
            f"{q.get('currentFile') or ''}）。请稍候或停止对应任务。"
        )
    return None


def prepare_foreground_start(*, source: str = "") -> Optional[str]:
    """前台/车检启动前：若被禁止返回文案；若允许则停止批量/监视/队列。"""
    msg = foreground_block_message(source=source)
    if msg:
        return msg
    if is_batch_active() or odq.is_queue_active():
        try:
            stop_batch()
        except Exception as exc:
            print(f"[BatchOffline] 停止批量失败: {exc}", flush=True)
        try:
            from services import http_watch as hw
            if hw.is_watch_active():
                hw.stop_watch(clear_queue=True)
        except Exception as exc:
            print(f"[BatchOffline] 停止 HTTP 监视失败: {exc}", flush=True)
        try:
            odq.request_stop(source=None)
        except Exception:
            pass
        print(
            f"[BatchOffline] 前台/车检启动，已请求停止离线队列 source={source or 'ui'}",
            flush=True,
        )
    return None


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


def _safe_rel_parts(rel: str) -> Optional[List[str]]:
    rel = str(rel or "").replace("\\", "/").strip().lstrip("/")
    if not rel:
        return []
    parts = []
    for p in rel.split("/"):
        p = p.strip()
        if not p or p == ".":
            continue
        if p == ".." or "/" in p or "\\" in p:
            return None
        parts.append(p)
    return parts


def resolve_folder(
    root_id: str,
    sub_path: str,
    ip: str = "",
    file_no: str = "",
    folder_mode: str = "direct",
) -> Tuple[str, str]:
    """返回 (绝对文件夹路径, 文件夹名)。非法则抛 ValueError。

    folder_mode=direct：root + subPath 即为视频目录（推荐）。
    folder_mode=ipFileNo：root + subPath + IP_文件号（兼容旧流程）。
    """
    root_id = str(root_id or "").strip()
    ip = str(ip or "").strip()
    file_no = str(file_no or "").strip()
    mode = str(folder_mode or "direct").strip().lower() or "direct"
    if not root_id:
        raise ValueError("请选择根目录（U 盘或系统盘）")

    roots = {r["id"]: r for r in get_server_video_roots()}
    root = roots.get(root_id)
    if not root:
        raise ValueError(f"未知根目录: {root_id}（请刷新 U 盘列表）")

    parts = _safe_rel_parts(sub_path)
    if parts is None:
        raise ValueError("子路径非法")

    if mode in ("ip", "ipfileno", "ip_file_no", "legacy"):
        if not ip:
            raise ValueError("请填写 IP，或改用「直接点选目录」模式")
        if not file_no:
            raise ValueError("请填写文件号，或改用「直接点选目录」模式")
        folder_name = f"{ip}_{file_no}"
        if file_no.startswith(ip + "_") or file_no == folder_name:
            folder_name = file_no
        full_parts = list(parts) + [folder_name]
    else:
        # direct：点选到哪一层就扫哪一层
        full_parts = list(parts)
        folder_name = parts[-1] if parts else os.path.basename(root["path"].rstrip("/\\")) or root_id

    folder = os.path.realpath(os.path.join(root["path"], *full_parts)) if full_parts else os.path.realpath(root["path"])
    root_real = os.path.realpath(root["path"])
    try:
        if os.path.commonpath([root_real, folder]) != root_real:
            raise ValueError("目标路径越出允许的根目录")
    except ValueError as exc:
        raise ValueError("目标路径非法") from exc
    if not os.path.isdir(folder):
        raise ValueError(f"文件夹不存在: {folder}")
    return folder, folder_name


def scan_videos(folder: str, since_ts: float) -> List[Dict[str, Any]]:
    """扫描目录内 mp4，mtime >= since_ts；预览按文件名自然序升序。"""
    from utils.name_sort import natural_video_sort_key

    items: List[Dict[str, Any]] = []
    try:
        names = os.listdir(folder)
    except OSError as exc:
        raise ValueError(f"无法读取目录: {exc}") from exc

    for name in names:
        if name.startswith("."):
            continue
        low = name.lower()
        if not low.endswith(".mp4"):
            continue
        full = os.path.join(folder, name)
        if not os.path.isfile(full):
            continue
        try:
            st = os.stat(full)
        except OSError:
            continue
        if float(st.st_mtime) < float(since_ts or 0):
            continue
        real = os.path.realpath(full)
        if not is_allowed_server_video_path(real):
            continue
        stem = os.path.splitext(name)[0]
        items.append({
            "name": name,
            "stem": stem,
            "path": real,
            "mtime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime)),
            "mtimeTs": float(st.st_mtime),
            "sizeMb": round(st.st_size / (1024.0 * 1024.0), 2),
        })
    items.sort(key=lambda x: natural_video_sort_key(x.get("name") or ""))
    return items


def _apply_limit(videos: List[Dict[str, Any]], limit_count: Any) -> Tuple[List[Dict[str, Any]], int]:
    """按 limitCount 截断；返回 (截断后列表, 原始总数)。0/负数=全部。"""
    total = len(videos or [])
    try:
        n = int(limit_count)
    except (TypeError, ValueError):
        n = 10
    if n <= 0 or n >= total:
        return list(videos or []), total
    return list(videos[:n]), total


def list_subdirs(root_id: str, rel_path: str = "") -> Dict[str, Any]:
    """列出根目录下某相对路径的一级子文件夹（供前端下拉/进入）。"""
    root_id = str(root_id or "").strip()
    if not root_id:
        raise ValueError("请先选择根目录")
    roots = {r["id"]: r for r in get_server_video_roots()}
    root = roots.get(root_id)
    if not root:
        raise ValueError(f"未知根目录: {root_id}")

    parts = _safe_rel_parts(rel_path)
    if parts is None:
        raise ValueError("子路径非法")

    cur = os.path.realpath(os.path.join(root["path"], *parts)) if parts else os.path.realpath(root["path"])
    root_real = os.path.realpath(root["path"])
    try:
        if os.path.commonpath([root_real, cur]) != root_real:
            raise ValueError("路径越界")
    except ValueError as exc:
        raise ValueError("路径非法") from exc
    if not os.path.isdir(cur):
        raise ValueError(f"目录不存在: {cur}")

    folders: List[Dict[str, Any]] = []
    try:
        names = sorted(os.listdir(cur), key=lambda x: x.lower())
    except OSError as exc:
        raise ValueError(f"无法读取目录: {exc}") from exc

    for name in names:
        if name.startswith("."):
            continue
        full = os.path.join(cur, name)
        if not os.path.isdir(full):
            continue
        child_rel = "/".join(parts + [name]) if parts else name
        try:
            st = os.stat(full)
            mtime = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime))
        except OSError:
            mtime = ""
        folders.append({
            "name": name,
            "path": child_rel.replace("\\", "/"),
            "mtime": mtime,
        })

    parent_rel = "/".join(parts[:-1]) if parts else ""
    return {
        "rootId": root_id,
        "path": "/".join(parts) if parts else "",
        "parentPath": parent_rel,
        "folders": folders,
    }


def preview(cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    cfg = cfg or load_config()
    since_ts = _parse_since(cfg.get("sinceDatetime") or "")
    folder, folder_name = resolve_folder(
        cfg.get("rootId") or "",
        cfg.get("subPath") or "",
        cfg.get("ip") or "",
        cfg.get("fileNo") or "",
        folder_mode=str(cfg.get("folderMode") or "direct"),
    )
    all_videos = scan_videos(folder, since_ts)
    videos, matched = _apply_limit(all_videos, cfg.get("limitCount"))
    try:
        limit_n = int(cfg.get("limitCount") or 0)
    except (TypeError, ValueError):
        limit_n = 10
    return {
        "folder": folder,
        "folderName": folder_name,
        "sinceDatetime": cfg.get("sinceDatetime") or "",
        "limitCount": limit_n,
        "matchedCount": matched,
        "count": len(videos),
        "videos": videos,
    }


def _worker_loop(cfg: Dict[str, Any], videos: List[Dict[str, Any]], folder: str):
    """将 U 盘视频全部入共用队列，等待本批结束。"""
    global _worker_thread
    stop_flag = threading.Event()
    pending: Dict[str, str] = {}  # job_id -> name
    done_ev = threading.Event()

    with _lock:
        _status["state"] = "running"
        _status["message"] = "批量检测进行中（共用队列）"
        _status["folder"] = folder
        _status["total"] = len(videos)
        _status["done"] = 0
        _status["failed"] = 0
        _status["skipped"] = 0
        _status["errors"] = []
        _status["queue"] = [v["name"] for v in videos]
        _status["startedAt"] = time.strftime("%Y-%m-%d %H:%M:%S")
        _status["finishedAt"] = ""
        _status["_stop_flag"] = stop_flag

    line_key = str(cfg.get("line") or "").strip()

    def _on_finished(result: Dict[str, Any]) -> None:
        job = result.get("job") or {}
        jid = str(job.get("id") or "")
        name = str(job.get("name") or pending.get(jid) or "")
        with _lock:
            pending.pop(jid, None)
            if name and name in (_status.get("queue") or []):
                try:
                    _status["queue"].remove(name)
                except ValueError:
                    pass
            if result.get("ok"):
                _status["done"] += 1
                _status["message"] = f"已完成: {name}"
            else:
                _status["failed"] += 1
                _status["errors"].append({
                    "file": name,
                    "message": str(result.get("error") or result.get("status") or "failed"),
                })
            if not pending:
                done_ev.set()

    try:
        for item in videos:
            if stop_flag.is_set():
                break
            plate = str(item.get("stem") or "").strip() or item["name"]
            with _lock:
                # 先占位，避免极短任务回调早于 pending 登记
                pass
            jid = odq.enqueue(
                source="usb",
                path=item["path"],
                name=item["name"],
                plate=plate,
                line=line_key,
                meta={"folder": folder},
                on_finished=_on_finished,
            )
            with _lock:
                pending[jid] = item["name"]
                _status["currentFile"] = item["name"]
                _status["message"] = f"已入队: {item['name']}"

        # 等待本批全部完成或停止
        while not done_ev.is_set():
            with _lock:
                if _status.get("state") == "stopping":
                    stop_flag.set()
                cur_q = odq.get_status()
                if cur_q.get("currentSource") == "usb":
                    _status["currentFile"] = cur_q.get("currentFile") or _status.get("currentFile")
                    _status["currentTaskId"] = cur_q.get("currentTaskId") or ""
                    _status["message"] = cur_q.get("message") or _status.get("message")
                alive = bool(pending)
            if stop_flag.is_set():
                odq.request_stop(source="usb")
                with _lock:
                    _status["skipped"] = max(
                        0, int(_status["total"]) - int(_status["done"]) - int(_status["failed"])
                    )
                    _status["message"] = "已停止（剩余未测）"
                    pending.clear()
                break
            if not alive:
                break
            done_ev.wait(timeout=0.8)
    except Exception:
        traceback.print_exc()
    finally:
        with _lock:
            _status["state"] = "idle"
            _status["currentFile"] = ""
            _status["currentTaskId"] = ""
            _status["finishedAt"] = time.strftime("%Y-%m-%d %H:%M:%S")
            if not _status.get("message"):
                _status["message"] = "批量结束"
            elif "停止" not in str(_status.get("message")):
                _status["message"] = (
                    f"批量结束：完成 {_status['done']}/"
                    f"{_status['total']}，失败 {_status['failed']}"
                )
            _status.pop("_stop_flag", None)
            _worker_thread = None
        print(
            f"[BatchOffline] 结束 done={_status.get('done')} "
            f"failed={_status.get('failed')} total={_status.get('total')}",
            flush=True,
        )


def start_batch(cfg_updates: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    global _worker_thread
    with _lock:
        if _status.get("state") in ("running", "stopping") or (
            _worker_thread and _worker_thread.is_alive()
        ):
            return {"ok": False, "message": "批量任务已在运行中"}

    if cfg_updates:
        cfg = save_config(cfg_updates)
    else:
        cfg = load_config()

    try:
        info = preview(cfg)
    except Exception as exc:
        return {"ok": False, "message": str(exc)}

    videos = info.get("videos") or []
    if not videos:
        return {
            "ok": False,
            "message": (
                f"未找到符合条件的 mp4（目录={info.get('folder')}，"
                f"起始={cfg.get('sinceDatetime')}）"
            ),
            "preview": info,
        }

    conflict = odq.any_busy_detection()

    def _run():
        _worker_loop(cfg, videos, info["folder"])

    with _lock:
        _status["state"] = "running"
        _status["message"] = "正在启动批量检测…"
        t = threading.Thread(target=_run, daemon=True, name="batch-offline-queue")
        _worker_thread = t
        t.start()

    matched = int(info.get("matchedCount") or len(videos))
    msg = f"已启动，本次 {len(videos)} 个"
    if matched > len(videos):
        msg += f"（匹配共 {matched} 个，已按数量上限截断）"
    return {
        "ok": True,
        "message": msg,
        "preview": info,
        "conflictHint": conflict or "",
        "status": get_status(),
    }


def stop_batch() -> Dict[str, Any]:
    with _lock:
        if _status.get("state") not in ("running", "stopping"):
            return {"ok": False, "message": "当前没有运行中的批量任务", "status": get_status()}
        _status["state"] = "stopping"
        _status["message"] = "正在停止…"
        stop_flag = _status.get("_stop_flag")
    if isinstance(stop_flag, threading.Event):
        stop_flag.set()
    odq.request_stop(source="usb")
    return {"ok": True, "message": "已请求停止", "status": get_status()}
