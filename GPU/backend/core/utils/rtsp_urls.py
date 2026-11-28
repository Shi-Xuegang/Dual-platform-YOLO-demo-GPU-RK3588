"""组装并探测 RTSP 地址。"""
from __future__ import annotations

import os
import time
import urllib.parse
from typing import Iterable, List, Optional, Tuple

import cv2


_FFMPEG_QUERY = (
    "rtsp_transport=tcp&stimeout=5000000&max_delay=500000"
    "&fflags=nobuffer&flags=low_delay"
)


def _with_and_without_query(base: str) -> List[str]:
    base = (base or "").strip()
    if not base:
        return []
    bare = base.split("?", 1)[0]
    return [bare, f"{bare}?{_FFMPEG_QUERY}"]


def _auth_prefixes(account: str, password: str) -> List[str]:
    account = account or ""
    password = password or ""
    if not account:
        return [""]
    enc_user = urllib.parse.quote(account, safe="")
    enc_pass = urllib.parse.quote(password, safe="")
    prefixes = [f"{enc_user}:{enc_pass}@"]
    raw = f"{account}:{password}@"
    if raw not in prefixes:
        prefixes.append(raw)
    return prefixes


def mask_rtsp_url(url: str) -> str:
    url = (url or "").strip()
    if not url or "@" not in url or "://" not in url:
        return url
    try:
        scheme, rest = url.split("://", 1)
        host_part = rest.split("@", 1)[-1]
        return f"{scheme}://***@{host_part.split('?', 1)[0]}"
    except Exception:
        return url


def build_rtsp_url_candidates(
    ip: str,
    port=554,
    account: str = "",
    password: str = "",
    channel=1,
    stream_type: str = "main",
    preferred_url: Optional[str] = None,
) -> List[str]:
    """生成去重后的 RTSP URL 列表（先试 preferred / 本系统预览路径）。"""
    ip = (ip or "").strip()
    port = int(port or 554)
    channel = int(channel or 1)
    stream_type = (stream_type or "main").strip().lower()
    if stream_type not in ("main", "sub"):
        stream_type = "main"
    stream_type_code = "01" if stream_type == "main" else "02"
    subtype = 0 if stream_type == "main" else 1

    candidates: List[str] = []

    def add_many(urls: Iterable[str]):
        for u in urls:
            u = (u or "").strip()
            if u and u not in candidates:
                candidates.append(u)

    if preferred_url:
        add_many(_with_and_without_query(preferred_url))

    for auth in _auth_prefixes(account, password):
        host = f"{auth}{ip}:{port}"
        # 本系统前端预览路径
        add_many(_with_and_without_query(f"rtsp://{host}/stream{channel}/{stream_type}"))
        # 海康
        add_many(_with_and_without_query(
            f"rtsp://{host}/Streaming/Channels/{channel}{stream_type_code}"
        ))
        # 部分海康变体
        add_many(_with_and_without_query(
            f"rtsp://{host}/h264/ch{channel}/{stream_type}/av_stream"
        ))
        # 大华
        dahua = f"rtsp://{host}/cam/realmonitor?channel={channel}&subtype={subtype}"
        add_many([dahua, f"{dahua}&{_FFMPEG_QUERY}"])
        # ONVIF
        add_many(_with_and_without_query(f"rtsp://{host}/onvif1"))

    return candidates


def try_open_rtsp(
    urls: List[str],
    *,
    read_attempts: int = 3,
    per_url_log: bool = True,
) -> Tuple[bool, Optional[cv2.VideoCapture], dict]:
    """按候选列表尝试打开并读到一帧。

    Returns:
        (success, cap_or_None, info)
        info: fps/width/height/url/tried/error
    """
    # 强制 TCP，避免 UDP 丢包导致 OpenCV 打不开却端口可达
    os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")

    info = {
        "fps": 25,
        "width": 640,
        "height": 480,
        "url": "",
        "tried": 0,
        "error": "",
    }
    if not urls:
        info["error"] = "无候选 RTSP 地址"
        return False, None, info

    for idx, url in enumerate(urls):
        cap = None
        info["tried"] = idx + 1
        try:
            if per_url_log:
                print(f"[RTSP] 尝试连接 [{idx + 1}/{len(urls)}]: {mask_rtsp_url(url)}")
            cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG)
            if cap is None:
                continue
            try:
                cap.set(cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 8000)
                cap.set(cv2.CAP_PROP_READ_TIMEOUT_MSEC, 5000)
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            except Exception:
                pass

            ok = False
            for _ in range(max(1, read_attempts)):
                if not cap.isOpened():
                    break
                ret, frame = cap.read()
                if ret and frame is not None and getattr(frame, "size", 0) > 0:
                    ok = True
                    break
                time.sleep(0.35)

            if ok:
                info["fps"] = cap.get(cv2.CAP_PROP_FPS) or 25
                info["width"] = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 640)
                info["height"] = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 480)
                info["url"] = url
                if per_url_log:
                    print(
                        f"[RTSP] 连接成功: {info['width']}x{info['height']} "
                        f"@ {info['fps']}fps  url={mask_rtsp_url(url)}"
                    )
                return True, cap, info

            if per_url_log:
                print(f"[RTSP] 无法读帧，换下一地址…")
        except Exception as exc:
            info["error"] = str(exc)
            if per_url_log:
                print(f"[RTSP] 连接异常: {exc}")
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass

    info["error"] = info.get("error") or "所有候选 RTSP 地址均无法读帧"
    if per_url_log:
        print(f"[RTSP] 全部失败（共 {len(urls)} 个候选）")
    return False, None, info
