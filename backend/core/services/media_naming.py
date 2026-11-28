"""检测媒体对外命名与 URL（方案 B 精简版）。

文件名：
  短视频  {车牌}_{chN}_e{事件}_clip{段}_L{级}.mp4
  抽检图  {车牌}_{chN}_e{事件}_img{序号}_L{级}.jpg

对外 URL（推车检）：
  http://{LAN}:{port}/heiyan/media/{slbh}/{文件名}

页面内部仍可用 /api/report/file/{report_id}/...
"""
from __future__ import annotations

import os
import re
from typing import Any, List, Optional

# 文件名禁止字符
_BAD = re.compile(r'[\\/:*?"<>|\s]+')


def sanitize_plate_for_media(plate: str) -> str:
    p = str(plate or "").strip() or "未知车牌"
    p = _BAD.sub("_", p)
    return p[:64] or "未知车牌"


def smoke_channel_tag(channel: Any) -> str:
    try:
        n = int(channel or 1)
    except (TypeError, ValueError):
        n = 1
    return f"ch{max(1, n)}"


def level_tag(level: Any) -> int:
    try:
        lv = int(round(float(level or 0)))
    except (TypeError, ValueError):
        lv = 0
    return max(0, min(5, lv))


def build_clip_filename(
    plate: str,
    channel: Any,
    event_index: int,
    clip_index: int,
    level: Any,
) -> str:
    """clip_index 从 1 起。"""
    return (
        f"{sanitize_plate_for_media(plate)}_{smoke_channel_tag(channel)}"
        f"_e{max(1, int(event_index or 1)):02d}"
        f"_clip{max(1, int(clip_index or 1)):02d}"
        f"_L{level_tag(level)}.mp4"
    )


def build_img_filename(
    plate: str,
    channel: Any,
    event_index: int,
    img_index: int,
    level: Any,
    *,
    kind: str = "img",
) -> str:
    """img_index 从 1 起。kind=img 抽检图；kind=ev 证据帧（避免同 basename 冲突）。"""
    prefix = "ev" if str(kind or "").lower() == "ev" else "img"
    return (
        f"{sanitize_plate_for_media(plate)}_{smoke_channel_tag(channel)}"
        f"_e{max(1, int(event_index or 1)):02d}"
        f"_{prefix}{max(1, int(img_index or 1)):02d}"
        f"_L{level_tag(level)}.jpg"
    )


def heiyan_media_url(slbh: str, filename: str) -> str:
    """车检可访问的对外媒体 URL。"""
    from config import SERVER_PORT, public_base_host

    slbh = str(slbh or "").strip()
    name = os.path.basename(str(filename or "").strip())
    if not slbh or not name:
        return ""
    base = f"http://{public_base_host()}:{int(SERVER_PORT)}"
    return f"{base}/heiyan/media/{slbh}/{name}"


def is_safe_media_basename(name: str) -> bool:
    name = str(name or "")
    if not name or name in (".", "..") or "/" in name or "\\" in name:
        return False
    if ".." in name:
        return False
    return True


def _candidate_roots_for_slbh(slbh: str) -> List[str]:
    """受理号对应的本机会话/事件输出根目录。"""
    roots: List[str] = []
    seen = set()

    def add(path: str):
        path = str(path or "").strip()
        if not path or not os.path.isdir(path):
            return
        try:
            real = os.path.realpath(path)
        except OSError:
            return
        if real in seen:
            return
        seen.add(real)
        roots.append(real)

    try:
        from services.exchange_store import get_session

        sess = get_session(slbh) or {}
        add(sess.get("session_output_dir") or sess.get("output_dir") or "")
        for p in sess.get("output_dirs") or []:
            add(p)
    except Exception:
        pass

    try:
        from services.heiyan_db import fetch_session_by_slbh

        row = fetch_session_by_slbh(slbh) or {}
        add(row.get("session_output_dir") or row.get("output_dir") or "")
    except Exception:
        pass

    try:
        from services.report_store import _load_all, _lock as report_lock

        with report_lock:
            records = list(_load_all())
        for rec in records:
            if str(rec.get("slbh") or "") != str(slbh):
                continue
            add(rec.get("sessionOutputDir") or "")
            add(rec.get("outputDir") or "")
            # 事件目录的上一级也是会话根
            out = str(rec.get("outputDir") or "")
            if out and os.path.basename(os.path.dirname(out)) == "events":
                add(os.path.dirname(os.path.dirname(out)))
    except Exception:
        pass

    return roots


def resolve_heiyan_media_file(slbh: str, filename: str) -> Optional[str]:
    """按受理号 + 文件名在 outputs 下定位实体文件。"""
    slbh = str(slbh or "").strip()
    name = os.path.basename(str(filename or "").strip())
    if not slbh or not is_safe_media_basename(name):
        return None

    # 快路径：detect_media 表按 slbh 匹配 basename
    try:
        from services.heiyan_db import ensure_schema, _connect

        if ensure_schema():
            conn = _connect()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT file_path FROM detect_media WHERE slbh=%s "
                        "ORDER BY sort_no ASC, id ASC",
                        (slbh,),
                    )
                    for row in cur.fetchall() or []:
                        path = str(row.get("file_path") or "")
                        if path and os.path.basename(path) == name and os.path.isfile(path):
                            return path
            finally:
                conn.close()
    except Exception:
        pass

    for root in _candidate_roots_for_slbh(slbh):
        # 直接命中根目录
        direct = os.path.join(root, name)
        if os.path.isfile(direct):
            return direct
        # 递归一层事件目录（events/event_XX/ 及 detected_images）
        try:
            for dirpath, _dirnames, filenames in os.walk(root):
                # 限制深度，避免扫过大目录
                rel = os.path.relpath(dirpath, root)
                depth = 0 if rel == "." else rel.count(os.sep) + 1
                if depth > 4:
                    continue
                if name in filenames:
                    full = os.path.join(dirpath, name)
                    if os.path.isfile(full):
                        return full
        except OSError:
            continue
    return None


def collect_mp4_in_dir(output_dir: str) -> List[str]:
    """事件/会话目录下短视频（新名 clip / 旧名 黑烟典型片段）。"""
    if not output_dir or not os.path.isdir(output_dir):
        return []
    out: List[str] = []
    try:
        for fname in sorted(os.listdir(output_dir)):
            low = fname.lower()
            if not low.endswith(".mp4"):
                continue
            if (
                "_clip" in low
                or "黑烟" in fname
                or "典型" in fname
                or "evidence_clip" in low
            ):
                out.append(os.path.join(output_dir, fname))
    except OSError:
        pass
    return out
