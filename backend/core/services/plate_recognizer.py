"""车牌识别（参考萧山 video_detector OCR 逻辑）。

对车牌摄像头 RTSP 缓存帧做 OCR，识别到有效车牌后可将黑烟结果目录
从临时 YYYY-MM-DD_HHMMSS 改名为 YYYY-MM-DD-车牌（冲突则加 _HHMMSS）。
"""
from __future__ import annotations

import math
import os
import re
import json
import shutil
import subprocess
import threading
import time
from datetime import datetime
from typing import Callable, Optional

import cv2
import numpy as np

from config import OUTPUT_DIR, PLATE_OCR_INTERVAL_SEC
from services.state import camera_streams, camera_stream_lock, task_lock, task_states


# 中国大陆车牌（含新能源 8 位）— 与萧山一致
_PLATE_RE = re.compile(
    r"([京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼]"
    r"[A-HJ-NP-Z]"
    r"[A-HJ-NP-Z0-9]{4,5}"
    r"[A-HJ-NP-Z0-9挂学警港澳]?)"
)

_PLACEHOLDER_PLATES = {
    "",
    "无车牌",
    "无更新车牌",
    "未检测到车牌",
    "测试粤A12345",
}

# 临时时间戳目录 / 车牌目录
_TEMP_SESSION_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_(\d{6})(?:_(\d+))?$")
_PLATE_SESSION_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})-(.+?)(?:_(\d{6}))?$"
)
# 带时间戳的车牌目录：YYYY-MM-DD-车牌_HHMMSS（冲突再缀 _序号）
_PLATE_STAMPED_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})-(.+?)_(\d{6})(?:_\d+)?$"
)


def _normalize_plate_text(text: str) -> str:
    if not text:
        return ""
    t = (
        text.upper()
        .replace(" ", "")
        .replace("·", "")
        .replace(".", "")
        .replace("-", "")
        .replace(":", "")
        .replace("：", "")
        .replace("车牌", "")
        .replace("号牌", "")
        .replace("号", "")
    )
    t = t.replace("０", "0").replace("１", "1").replace("２", "2").replace("３", "3")
    t = t.replace("４", "4").replace("５", "5").replace("６", "6").replace("７", "7")
    t = t.replace("８", "8").replace("９", "9")
    return t


# 合法省份简称（与 _PLATE_RE 一致）
_VALID_PROVINCES = set("京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼")

# OSD/远距小字常见省份误读 → 正确简称（沪→户/护/庐 等）
_OCR_PROVINCE_FIX_MAP = {
    "户": "沪",
    "护": "沪",
    "庐": "沪",
    "沪": "沪",
    "淛": "浙",
    "淅": "浙",
    "浙": "浙",
    "苏": "苏",
    "蒜": "苏",
}
# 误读省份字后紧跟号牌字母数字时替换
_OCR_PROVINCE_FIX_RE = re.compile(
    r"([户护庐沪淛淅浙蒜苏])(?=[A-HJ-NP-Z][A-HJ-NP-Z0-9]{4,6})"
)
# 无省份的号牌体：E + G9395 / D12345 等
_PLATE_BODY_RE = re.compile(
    r"^([A-HJ-NP-Z][A-HJ-NP-Z0-9]{4,5}[A-HJ-NP-Z0-9挂学警港澳]?)$"
)


def _apply_ocr_province_fixes(cleaned: str) -> str:
    """把 OCR 误读的省份字纠成合法简称（可多处替换）。"""
    if not cleaned:
        return cleaned

    def _sub(m):
        ch = m.group(1)
        return _OCR_PROVINCE_FIX_MAP.get(ch, ch)

    return _OCR_PROVINCE_FIX_RE.sub(_sub, cleaned)


def _normalize_province_char(ch: str) -> str:
    """单字：误读省份 → 合法简称；已合法则原样；否则空。"""
    if not ch:
        return ""
    c = ch.strip()
    if len(c) != 1:
        return ""
    if c in _OCR_PROVINCE_FIX_MAP:
        return _OCR_PROVINCE_FIX_MAP[c]
    if c in _VALID_PROVINCES:
        return c
    return ""


def find_plate_in_text(text: str) -> str:
    """从 OCR 文本中提取车牌；含省份误读纠错。"""
    cleaned = _normalize_plate_text(text)
    if not cleaned:
        return ""
    m = _PLATE_RE.search(cleaned)
    if m:
        return m.group(1)
    fixed = _apply_ocr_province_fixes(cleaned)
    m = _PLATE_RE.search(fixed)
    if m:
        return m.group(1)
    no_pai = fixed.replace("牌", "")
    m = _PLATE_RE.search(no_pai)
    if m:
        return m.group(1)
    return ""


def stitch_plate_from_ocr_texts(texts) -> str:
    """拼合 RapidOCR 分框结果。

    常见失败：省份「户」与号牌「EG9395」被拆成两条，单条均无法匹配。
    策略：整串拼接 → 省份字 + 号牌体交叉组合。
    """
    parts = []
    for t in texts or []:
        s = (t or "").strip()
        if s:
            parts.append(s)
    if not parts:
        return ""

    # 1) 直接拼（去空格 / 不去空格）
    for blob in ("".join(parts), " ".join(parts)):
        plate = find_plate_in_text(blob)
        if plate:
            return plate

    # 2) 分框：单字省份（或误读） + 号牌体
    provinces = []
    bodies = []
    leftovers = []
    for p in parts:
        c = _normalize_plate_text(p)
        if not c:
            continue
        # 已是完整车牌
        got = find_plate_in_text(c)
        if got:
            return got
        prov = _normalize_province_char(c)
        if prov:
            provinces.append(prov)
            continue
        body_m = _PLATE_BODY_RE.fullmatch(c)
        if body_m:
            bodies.append(body_m.group(1))
            continue
        # 「户EG」「沪E」等半截：再试纠错
        fixed = _apply_ocr_province_fixes(c)
        if fixed != c:
            got = find_plate_in_text(fixed)
            if got:
                return got
        leftovers.append(c)

    for prov in provinces:
        for body in bodies:
            cand = find_plate_in_text(prov + body)
            if cand:
                return cand
        for left in leftovers:
            cand = find_plate_in_text(prov + left)
            if cand:
                return cand
    return ""


def is_clear_plate(plate: str) -> bool:
    p = (plate or "").strip()
    if p in _PLACEHOLDER_PLATES:
        return False
    # 仅拒绝以「测试」开头的占位文案，真实省份简称不受影响
    if p.startswith("测试"):
        return False
    norm = _normalize_plate_text(p)
    if _PLATE_RE.fullmatch(norm):
        return True
    # 宽松：含中文省份 + 总长够（OCR 偶发多一字）
    return len(norm) >= 7 and any("\u4e00" <= c <= "\u9fff" for c in norm) and bool(
        _PLATE_RE.search(norm)
    )


def ocr_backends_available():
    names = []
    for mod in ("rapidocr_onnxruntime", "cnocr", "easyocr", "pytesseract"):
        try:
            __import__(mod)
            names.append(mod)
        except Exception:
            pass
    try:
        r = subprocess.run(["tesseract", "--version"], capture_output=True, timeout=3)
        if r.returncode == 0:
            names.append("tesseract_cli")
    except Exception:
        pass
    return names


def _cfg(name: str, default):
    try:
        from config import (
            PLATE_OCR_BLUR_VAR_MIN,
            PLATE_OCR_MIN_SCORE,
            PLATE_OCR_CONFIRM_HITS,
            PLATE_OCR_SCALES,
            PLATE_OCR_BLUR_RETRY_SEC,
            PLATE_OCR_INTERVAL_SEC,
            PLATE_OCR_RESTART_SEC,
            PLATE_OCR_MAX_SIDE,
            PLATE_OCR_ORT_THREADS,
            PLATE_OCR_MOTION_MAD_MIN,
        )
        mapping = {
            "blur_min": PLATE_OCR_BLUR_VAR_MIN,
            "min_score": PLATE_OCR_MIN_SCORE,
            "confirm_hits": PLATE_OCR_CONFIRM_HITS,
            "scales": PLATE_OCR_SCALES,
            "blur_retry": PLATE_OCR_BLUR_RETRY_SEC,
            "interval": PLATE_OCR_INTERVAL_SEC,
            "restart": PLATE_OCR_RESTART_SEC,
            "max_side": PLATE_OCR_MAX_SIDE,
            "ort_threads": PLATE_OCR_ORT_THREADS,
            "motion_mad": PLATE_OCR_MOTION_MAD_MIN,
        }
        return mapping.get(name, default)
    except Exception:
        return default


def estimate_blur_variance(img_bgr: np.ndarray) -> float:
    """Laplacian 方差：越低越模糊。"""
    if img_bgr is None or getattr(img_bgr, "size", 0) == 0:
        return 0.0
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def _has_yellow_plate_region(img_bgr: np.ndarray) -> bool:
    """是否含明显黄牌区域（黑字黄底）——用于增强路径选择。"""
    return guess_plate_color(img_bgr) == "黄"


def _plate_color_rois(frame: np.ndarray) -> list:
    """车牌判色专用 ROI：正中偏下 + 中下聚焦（避免整帧背景干扰）。"""
    if frame is None or getattr(frame, "size", 0) == 0:
        return []
    h, w = frame.shape[:2]
    specs = [
        (0.40, 0.88, 0.18, 0.82),
        (0.48, 0.85, 0.25, 0.75),
        (0.30, 0.75, 0.20, 0.80),
    ]
    rois = []
    for y0, y1, x0, x1 in specs:
        crop = frame[int(h * y0): int(h * y1), int(w * x0): int(w * x1)]
        if crop is not None and crop.size > 0:
            rois.append(crop)
    return rois


def guess_plate_color(img_bgr: np.ndarray) -> str:
    """在给定图像块上判车牌底色，返回前端选项值：蓝 / 黄 / ''。

    提高饱和度阈值，减少天空、墙面误判；需黄/蓝像素占比足够才认定。
    """
    if img_bgr is None or getattr(img_bgr, "size", 0) == 0:
        return ""
    try:
        hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV)
    except Exception:
        return ""
    # 高饱和黄 / 蓝
    yellow = cv2.inRange(hsv, (15, 80, 80), (40, 255, 255))
    blue = cv2.inRange(hsv, (95, 70, 40), (130, 255, 255))
    total = float(yellow.size) or 1.0
    y_ratio = float(cv2.countNonZero(yellow)) / total
    b_ratio = float(cv2.countNonZero(blue)) / total
    # 面积太小不可信
    if y_ratio < 0.04 and b_ratio < 0.04:
        return ""
    # 明显占优才判定
    if y_ratio >= b_ratio * 1.25 and y_ratio >= 0.05:
        return "黄"
    if b_ratio >= y_ratio * 1.15 and b_ratio >= 0.05:
        return "蓝"
    if y_ratio > b_ratio and y_ratio >= 0.08:
        return "黄"
    if b_ratio > y_ratio and b_ratio >= 0.08:
        return "蓝"
    return ""


def guess_plate_color_from_frame(frame: np.ndarray) -> str:
    """对整帧：优先在车牌 ROI 上判色，取各 ROI 中最可靠结果。"""
    if frame is None or getattr(frame, "size", 0) == 0:
        return ""
    votes = {"蓝": 0, "黄": 0}
    for roi in _plate_color_rois(frame):
        c = guess_plate_color(roi)
        if c in votes:
            votes[c] += 1
    if votes["蓝"] == 0 and votes["黄"] == 0:
        # 兜底：中心偏下一块再试，仍不用整帧
        h, w = frame.shape[:2]
        crop = frame[int(h * 0.42): int(h * 0.90), int(w * 0.15): int(w * 0.85)]
        return guess_plate_color(crop)
    if votes["黄"] > votes["蓝"]:
        return "黄"
    if votes["蓝"] > votes["黄"]:
        return "蓝"
    # 票数相同：再比一次最大 ROI
    rois = _plate_color_rois(frame)
    return guess_plate_color(rois[0]) if rois else ""


def _enhance_for_distant_plate(img_bgr: np.ndarray, for_yellow: bool = False) -> list:
    """生成少量增强图（控制数量以降低 CPU）。"""
    if img_bgr is None or img_bgr.size == 0:
        return []
    outs = [img_bgr]
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
    eq = clahe.apply(gray)
    outs.append(cv2.cvtColor(eq, cv2.COLOR_GRAY2BGR))

    if for_yellow or _has_yellow_plate_region(img_bgr):
        blur = cv2.GaussianBlur(gray, (3, 3), 0)
        thr = cv2.adaptiveThreshold(
            blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 8
        )
        outs.append(cv2.cvtColor(thr, cv2.COLOR_GRAY2BGR))
        outs.append(cv2.cvtColor(255 - thr, cv2.COLOR_GRAY2BGR))
    else:
        blur = cv2.GaussianBlur(eq, (0, 0), 1.2)
        sharp = cv2.addWeighted(eq, 1.5, blur, -0.5, 0)
        outs.append(cv2.cvtColor(sharp, cv2.COLOR_GRAY2BGR))
    return outs


def _frame_motion_mad(prev_small: np.ndarray, cur_bgr: np.ndarray) -> float:
    """缩略图灰度 MAD，用于判断画面是否几乎静止。"""
    if cur_bgr is None or cur_bgr.size == 0:
        return 999.0
    try:
        gray = cv2.cvtColor(cur_bgr, cv2.COLOR_BGR2GRAY)
        small = cv2.resize(gray, (160, 90), interpolation=cv2.INTER_AREA)
        if prev_small is None or prev_small.shape != small.shape:
            return 999.0
        return float(np.mean(np.abs(small.astype(np.float32) - prev_small.astype(np.float32))))
    except Exception:
        return 999.0


def _shrink_preview_gray(frame_bgr: np.ndarray):
    if frame_bgr is None or frame_bgr.size == 0:
        return None
    try:
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        return cv2.resize(gray, (160, 90), interpolation=cv2.INTER_AREA)
    except Exception:
        return None


def _parse_rapid_item(item) -> tuple:
    """兼容 RapidOCR 多种返回结构 → (text, score) 或 ("", 0)。"""
    try:
        if item is None:
            return "", 0.0
        if isinstance(item, dict):
            text = str(item.get("text") or item.get("txt") or "").strip()
            score = float(item.get("score") or item.get("confidence") or 0.0)
            return text, score
        if isinstance(item, (list, tuple)):
            if len(item) >= 3 and not isinstance(item[0], str):
                text = str(item[1] or "").strip()
                try:
                    score = float(item[2])
                except Exception:
                    score = 0.0
            elif len(item) >= 2 and isinstance(item[0], str):
                text = str(item[0] or "").strip()
                try:
                    score = float(item[1])
                except Exception:
                    score = 0.0
            elif len(item) >= 2:
                text = str(item[1] or "").strip()
                try:
                    score = float(item[2]) if len(item) > 2 else 0.0
                except Exception:
                    score = 0.0
            else:
                return "", 0.0
            return text, score
        return str(item).strip(), 0.0
    except Exception:
        return "", 0.0


def _ensure_ort_thread_env():
    """限制 ONNX Runtime / OpenMP 线程，避免 RapidOCR 打满 CPU。"""
    n = max(1, int(_cfg("ort_threads", 1) or 1))
    for key in (
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "MKL_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
        "ORT_INTRA_OP_NUM_THREADS",
        "ORT_INTER_OP_NUM_THREADS",
    ):
        os.environ.setdefault(key, str(n))
    return n


def _rapid_ocr_items(img_bgr: np.ndarray, try_rgb: bool = False) -> list:
    """返回 [(text, score), ...]。默认只跑 BGR；引擎单例 + 限线程。"""
    if img_bgr is None or img_bgr.size == 0:
        return []
    if getattr(_rapid_ocr_items, "_unavailable", False):
        return []
    try:
        from rapidocr_onnxruntime import RapidOCR
        engine = getattr(_rapid_ocr_items, "_rapid", None)
        if engine is None:
            _ensure_ort_thread_env()
            n = max(1, int(_cfg("ort_threads", 1) or 1))
            # 兼容不同版本构造参数
            try:
                engine = RapidOCR(intra_op_num_threads=n, inter_op_num_threads=1)
            except TypeError:
                try:
                    engine = RapidOCR(num_threads=n)
                except TypeError:
                    engine = RapidOCR()
            _rapid_ocr_items._rapid = engine
            print(f"[PlateOCR] RapidOCR 已初始化 ort_threads={n}")

        def _run(img):
            out = engine(img)
            if isinstance(out, tuple) and len(out) >= 1:
                result = out[0]
            else:
                result = out
            items = []
            if not result:
                return items
            for item in result:
                text, score = _parse_rapid_item(item)
                if text:
                    items.append((text, score))
            return items

        items = _run(img_bgr)
        if items or not try_rgb:
            return items
        try:
            rgb = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)
            return _run(rgb)
        except Exception:
            return items
    except ImportError as exc:
        _rapid_ocr_items._unavailable = True
        print(
            f"[PlateOCR] RapidOCR 未安装: {exc}。"
            "请离线安装 backend/vendor/ocr_wheels（见项目根目录 使用说明.txt）"
        )
        return []
    except Exception as exc:
        print(f"[PlateOCR] rapidocr 异常: {exc}")
        return []


def _ocr_image_to_text(img_bgr: np.ndarray) -> str:
    """兼容旧调用：拼合文本（不含分数过滤）。"""
    items = _rapid_ocr_items(img_bgr)
    if items:
        return " ".join(t for t, _ in items)
    if img_bgr is None or img_bgr.size == 0:
        return ""
    try:
        from cnocr import CnOcr
        engine = getattr(_ocr_image_to_text, "_cnocr", None)
        if engine is None:
            engine = CnOcr()
            _ocr_image_to_text._cnocr = engine
        out = engine.ocr(img_bgr)
        if out:
            return " ".join(
                item.get("text", "") if isinstance(item, dict) else str(item[0])
                for item in out
            )
    except Exception:
        pass
    return ""


def _vehicle_plate_rois(frame: np.ndarray) -> list:
    """精简 ROI：正中 + 中下（少切块 = 更快）。"""
    h, w = frame.shape[:2]
    rois = []
    specs = [
        (0.20, 0.80, 0.12, 0.88),  # 正中
        (0.40, 0.95, 0.15, 0.85),  # 中下
    ]
    for y0, y1, x0, x1 in specs:
        crop = frame[int(h * y0): int(h * y1), int(w * x0): int(w * x1)]
        if crop is not None and crop.size > 0:
            rois.append(crop)
    return rois


# 默认车牌检测框（画面归一化坐标 0~1）：中下部
DEFAULT_PLATE_ROI = {"x": 0.15, "y": 0.38, "w": 0.70, "h": 0.35}


def normalize_plate_roi(roi) -> dict:
    """将 ROI 规范为 {x,y,w,h}，均落在 [0,1]，且有最小宽高。"""
    base = dict(DEFAULT_PLATE_ROI)
    if not isinstance(roi, dict):
        return base
    try:
        x = float(roi.get("x", base["x"]))
        y = float(roi.get("y", base["y"]))
        w = float(roi.get("w", base["w"]))
        h = float(roi.get("h", base["h"]))
    except (TypeError, ValueError):
        return base
    x = max(0.0, min(0.95, x))
    y = max(0.0, min(0.95, y))
    w = max(0.08, min(1.0 - x, w))
    h = max(0.08, min(1.0 - y, h))
    return {"x": round(x, 4), "y": round(y, 4), "w": round(w, 4), "h": round(h, 4)}


def crop_frame_by_norm_roi(frame: np.ndarray, roi) -> np.ndarray:
    """按归一化 ROI 裁剪；失败则返回原图。"""
    if frame is None or getattr(frame, "size", 0) == 0:
        return frame
    r = normalize_plate_roi(roi)
    fh, fw = frame.shape[:2]
    x1 = int(fw * r["x"])
    y1 = int(fh * r["y"])
    x2 = int(fw * (r["x"] + r["w"]))
    y2 = int(fh * (r["y"] + r["h"]))
    x1 = max(0, min(fw - 2, x1))
    y1 = max(0, min(fh - 2, y1))
    x2 = max(x1 + 2, min(fw, x2))
    y2 = max(y1 + 2, min(fh, y2))
    crop = frame[y1:y2, x1:x2]
    if crop is None or crop.size == 0:
        return frame
    return crop


def _resize_for_ocr(img: np.ndarray, max_side: int = 640) -> np.ndarray:
    if img is None or img.size == 0:
        return img
    h, w = img.shape[:2]
    m = max(h, w)
    if m <= max_side:
        return img
    s = max_side / float(m)
    return cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)


def extract_plate_from_frame(frame: np.ndarray, full_frame_only: bool = False) -> tuple:
    """车牌提取：快路径优先；黄牌专用增强；命中即返回。

    Args:
        frame: BGR 图像
        full_frame_only: True 时只对整幅输入做 OCR（用于用户框选裁剪后的区域）

    Returns:
        (plate, debug_raw, meta)
    """
    meta = {
        "blur": 0.0,
        "blur_ok": True,
        "best_score": 0.0,
        "reason": "",
        "plate_color": "",
    }
    if frame is None or getattr(frame, "size", 0) == 0:
        meta["reason"] = "empty_frame"
        return "", "[空帧]", meta

    blur_min = float(_cfg("blur_min", 35.0) or 35.0)
    min_score = float(_cfg("min_score", 0.50) or 0.50)
    scales = tuple(_cfg("scales", (1.0, 2.0)) or (1.0, 2.0))
    max_side = int(_cfg("max_side", 640) or 640)
    want_yellow = False
    # 先用 ROI 粗判是否可能黄牌（决定要不要走黄牌增强），不用整帧
    _pre_color = guess_plate_color_from_frame(frame)
    want_yellow = _pre_color == "黄"

    blur = estimate_blur_variance(frame)
    meta["blur"] = round(blur, 2)
    if blur < blur_min:
        meta["blur_ok"] = False
        meta["reason"] = "blurry"
        return "", f"[画面模糊 blur={blur:.1f}<{blur_min}]", meta

    candidates = []
    raw_bits = []

    def _consume_items(items, tag: str) -> bool:
        """写入候选；分框拼合省份+号牌；若已有达标车牌返回 True。"""
        if not items:
            return False
        score_floor = max(0.28, float(min_score) * 0.55)
        for text, score in items:
            raw_bits.append(f"{text}({score:.2f})")
            if score < score_floor:
                continue
            plate = find_plate_in_text(text) or find_plate_in_text(text.replace(" ", ""))
            if plate and is_clear_plate(plate):
                # 已过 score_floor：误读省份纠成合法牌也应收录
                candidates.append((plate, float(score), f"{tag}:{text}"))

        # RapidOCR 常把「户」与「EG9395」拆成两条；整帧拼合再试
        if not any(c[1] >= score_floor for c in candidates):
            texts = [t for t, _ in items if t]
            stitched = stitch_plate_from_ocr_texts(texts)
            if stitched and is_clear_plate(stitched):
                join_score = max((float(s) for _, s in items), default=0.0)
                if join_score < score_floor:
                    join_score = score_floor
                candidates.append(
                    (stitched, join_score, f"{tag}:join:{''.join(texts)[:32]}")
                )
                raw_bits.append(f"join→{stitched}({join_score:.2f})")

        return any(c[1] >= score_floor for c in candidates)

    def _try_img(img, tag: str, try_rgb: bool = False) -> bool:
        items = _rapid_ocr_items(img, try_rgb=try_rgb)
        if items and _consume_items(items, tag):
            return True
        return False

    # —— 快路径：整帧原图 / 灰度 / 黄牌增强 ——
    full0 = _resize_for_ocr(frame, max_side)

    if not _try_img(full0, "full", try_rgb=False):
        gray_bgr = cv2.cvtColor(cv2.cvtColor(full0, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
        if not _try_img(gray_bgr, "gray"):
            if want_yellow:
                for i, enh in enumerate(_enhance_for_distant_plate(full0, for_yellow=True)[2:4]):
                    if _try_img(enh, f"yenh{i}"):
                        break
            if not candidates:
                _try_img(full0, "full_rgb", try_rgb=True)

    # —— 慢路径：少量 ROI × 少尺度（仅未命中且非用户框选裁剪时）——
    if not candidates and not full_frame_only:
        for roi_i, roi in enumerate(_vehicle_plate_rois(frame)):
            rh, rw = roi.shape[:2]
            if min(rh, rw) < 1:
                continue
            for sc in scales:
                if sc != 1.0:
                    scaled = cv2.resize(
                        roi, None, fx=sc, fy=sc, interpolation=cv2.INTER_CUBIC
                    )
                else:
                    scaled = roi
                scaled = _resize_for_ocr(scaled, max_side)
                if _try_img(scaled, f"roi{roi_i}@x{sc}"):
                    break
                if want_yellow:
                    for j, enh in enumerate(
                        _enhance_for_distant_plate(scaled, for_yellow=True)[1:3]
                    ):
                        if _try_img(enh, f"roi{roi_i}y{j}"):
                            break
                if candidates:
                    break
            if candidates:
                break
    elif not candidates and full_frame_only:
        # 用户框选区域：再试一档放大
        for sc in (1.5, 2.0):
            scaled = cv2.resize(frame, None, fx=sc, fy=sc, interpolation=cv2.INTER_CUBIC)
            scaled = _resize_for_ocr(scaled, max_side)
            if _try_img(scaled, f"crop@x{sc}"):
                break

    debug = " | ".join(raw_bits)[:300]
    if not raw_bits:
        meta["reason"] = "ocr_empty"
        return "", f"[OCR无文字 blur={meta['blur']} yellow={want_yellow}]", meta
    if not candidates:
        meta["reason"] = "no_high_conf_plate"
        return "", debug, meta

    candidates.sort(key=lambda x: (x[1], len(x[0])), reverse=True)
    best_plate, best_score, best_raw = candidates[0]
    meta["best_score"] = round(best_score, 3)
    meta["reason"] = "ok"
    # 识到车牌后再做 ROI 判色（与前端 蓝/黄 选项一致）
    meta["plate_color"] = guess_plate_color_from_frame(frame) or _pre_color or ""
    return best_plate, best_raw[:200] or debug, meta


# —— 视频抽帧识牌（左下角优先，全屏兜底）——
# 左下角车牌区域（归一化 x,y,w,h）：左 60% × 下 55%
VIDEO_PLATE_BOTTOM_LEFT_ROI = {"x": 0.0, "y": 0.45, "w": 0.60, "h": 0.55}
try:
    from config import GPU_DEPLOYMENT as _GPU_OCR
except Exception:
    _GPU_OCR = False
# 片头密抽 + 后段稀抽；确认次数 GPU 略降、RK 保守
VIDEO_PLATE_FRONT_SEC = 10.0
VIDEO_PLATE_FRONT_INTERVAL_SEC = 1.0  # 前 10 秒：一秒一帧
VIDEO_PLATE_TAIL_SAMPLES = 10         # 剩余时长：共抽 10 帧
VIDEO_PLATE_MAX_SAMPLES = int(
    VIDEO_PLATE_FRONT_SEC / VIDEO_PLATE_FRONT_INTERVAL_SEC
) + VIDEO_PLATE_TAIL_SAMPLES  # 约 20，兼容旧调用方
VIDEO_PLATE_CONFIRM_HITS = 2 if _GPU_OCR else 3


def _uniform_frame_indices(start: int, end: int, n: int) -> list:
    """闭区间 [start, end] 内均匀取 n 个帧序号。"""
    if end < start or n <= 0:
        return []
    span = end - start
    n = min(int(n), span + 1)
    if n <= 1:
        return [start]
    return [int(round(start + span * i / (n - 1))) for i in range(n)]


def _video_sample_indices(
    total_frames: int,
    fps: float = 25.0,
    front_sec: float = VIDEO_PLATE_FRONT_SEC,
    front_interval_sec: float = VIDEO_PLATE_FRONT_INTERVAL_SEC,
    tail_samples: int = VIDEO_PLATE_TAIL_SAMPLES,
) -> list:
    """前 front_sec 秒每秒 1 帧；剩余时长再均匀抽 tail_samples 帧。

    片长 ≤ front_sec 时只抽片头（一秒一帧），不再额外抽后段。
    """
    if total_frames <= 0:
        return []
    fps = max(float(fps or 25.0), 1.0)
    last = total_frames - 1
    duration = total_frames / fps
    front_sec = max(0.0, float(front_sec))
    front_interval_sec = max(0.1, float(front_interval_sec))
    tail_samples = max(0, int(tail_samples))

    indices: list = []
    # 前 10 秒：t=0,1,2,… 各取一帧（不超过片长）
    front_end_sec = min(front_sec, duration)
    t = 0.0
    while t < front_end_sec - 1e-6:
        idx = int(round(t * fps))
        if idx > last:
            break
        indices.append(idx)
        t += front_interval_sec

    # 剩余：从前窗结束后到片尾，均匀共抽 10 帧
    if duration > front_sec + 1e-6 and tail_samples > 0:
        rem_start = min(last, int(math.ceil(front_sec * fps)))
        if indices and rem_start <= indices[-1]:
            rem_start = indices[-1] + 1
        if rem_start <= last:
            indices.extend(_uniform_frame_indices(rem_start, last, tail_samples))

    seen = set()
    out = []
    for i in indices:
        i = max(0, min(last, int(i)))
        if i not in seen:
            seen.add(i)
            out.append(i)
    return out


def extract_plate_from_video(
    video_path: str,
    max_samples: int = VIDEO_PLATE_MAX_SAMPLES,
    task_id: str = "",
) -> dict:
    """从上传视频抽帧识别车牌。

    抽帧：前 10 秒一秒一帧；剩余时长再均匀抽 10 帧。
    OCR：
      1) 第一轮只裁剪左下角区域（视频叠加车牌通常位于左下角）；
      2) 未达确认次数时，第二轮整帧全屏 OCR 兜底。
    同一车牌跨帧命中 VIDEO_PLATE_CONFIRM_HITS 次才确认写入（GPU 默认 2，RK 默认 3）；
    禁止单帧高分直通，避免路边文字/OSD 误识一次就填入车牌号。

    max_samples 保留兼容旧调用，实际抽帧由片头/后段策略决定。

    Returns:
        {"plate", "plateColor", "source", "samples", "hits", "reason"}
        source: "bottom_left" | "full_frame" | "soft_best" | ""
    """
    _ = task_id
    result = {
        "plate": "",
        "plateColor": "",
        "source": "",
        "samples": 0,
        "hits": 0,
        "reason": "",
    }
    if not ocr_backends_available():
        result["reason"] = "no_ocr_backend"
        print(
            "[PlateOCR] 无 OCR 引擎，视频识牌跳过。"
            "请安装 vendor/ocr_wheels 中的 RapidOCR"
        )
        return result
    if not video_path or not os.path.isfile(video_path):
        result["reason"] = "video_not_found"
        return result

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        result["reason"] = "open_failed"
        return result

    need_hits = max(1, int(VIDEO_PLATE_CONFIRM_HITS or 3))
    _ = max_samples  # 兼容旧调用；抽帧改由片头/后段策略决定

    try:
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0) or 25.0
        indices = _video_sample_indices(total_frames, fps=fps)
        result["samples"] = len(indices)
        if not indices:
            result["reason"] = "no_frames"
            return result

        def _read_frame(idx: int):
            cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, idx))
            ok, frame = cap.read()
            return frame if ok else None

        def _run_pass(use_bottom_left: bool):
            """返回 (plate, cand, soft_best)。未达确认次数时 soft_best 仍保留。"""
            candidates = {}
            best_partial = None
            for idx in indices:
                frame = _read_frame(idx)
                if frame is None or getattr(frame, "size", 0) == 0:
                    continue
                # full_frame_only=True：把裁剪图当作整帧，不再按中心 ROI 二次裁剪
                roi_img = (
                    crop_frame_by_norm_roi(frame, VIDEO_PLATE_BOTTOM_LEFT_ROI)
                    if use_bottom_left else frame
                )
                try:
                    plate, _raw, meta = extract_plate_from_frame(
                        roi_img, full_frame_only=True
                    )
                except Exception as exc:
                    print(f"[PlateOCR] 视频抽帧识别异常 idx={idx}: {exc}")
                    plate, meta = "", {}
                if plate and is_clear_plate(plate):
                    score = float((meta or {}).get("best_score") or 0.0)
                    cand = candidates.setdefault(
                        plate, {"count": 0, "score": 0.0, "color": ""}
                    )
                    cand["count"] += 1
                    if score > cand["score"]:
                        cand["score"] = score
                        cand["color"] = (meta or {}).get("plate_color") or cand["color"]
                    if (
                        best_partial is None
                        or cand["count"] > best_partial[1]["count"]
                        or (
                            cand["count"] == best_partial[1]["count"]
                            and cand["score"] > best_partial[1]["score"]
                        )
                    ):
                        best_partial = (plate, cand)
                    if cand["count"] >= need_hits:
                        return plate, cand, None
            if best_partial is not None:
                print(
                    f"[PlateOCR] 视频候选未达确认次数 plate={best_partial[0]} "
                    f"hits={best_partial[1]['count']}/{need_hits} "
                    f"mode={'bl' if use_bottom_left else 'full'}"
                )
            return "", None, best_partial

        # 第一轮：左下角优先
        plate, cand, soft = _run_pass(use_bottom_left=True)
        soft_best = soft
        if plate:
            result.update({
                "plate": plate,
                "plateColor": cand["color"],
                "source": "bottom_left",
                "hits": cand["count"],
                "reason": "ok",
            })
            return result

        # 第二轮：全屏兜底
        plate, cand, soft = _run_pass(use_bottom_left=False)
        if plate:
            result.update({
                "plate": plate,
                "plateColor": cand["color"],
                "source": "full_frame",
                "hits": cand["count"],
                "reason": "ok",
            })
            return result
        if soft and (
            soft_best is None
            or soft[1]["count"] > soft_best[1]["count"]
            or (
                soft[1]["count"] == soft_best[1]["count"]
                and soft[1]["score"] > soft_best[1]["score"]
            )
        ):
            soft_best = soft

        # 两轮均未达确认次数：采用最高票候选（至少 1 次）
        if soft_best and soft_best[1].get("count", 0) >= 1:
            plate, info = soft_best
            result.update({
                "plate": plate,
                "plateColor": info.get("color") or "视频检测",
                "source": "soft_best",
                "hits": info.get("count") or 1,
                "reason": "ok",
            })
            print(
                f"[PlateOCR] 采用未达确认次数的最佳候选 plate={plate} "
                f"hits={info.get('count')}"
            )
            return result

        # 抽帧次数用尽仍无一致车牌：明确标为「无车牌」，避免界面一直空白
        result["plate"] = "无车牌"
        result["plateColor"] = "视频检测"
        result["source"] = ""
        result["hits"] = 0
        result["reason"] = "not_found"
        print(
            f"[PlateOCR] 视频抽帧达上限仍无车牌 samples={result.get('samples')} "
            f"→ 标记为无车牌"
        )
        return result
    finally:
        cap.release()


def apply_video_ocr_result_to_task(task_id: str, result: dict) -> dict:
    """把视频抽帧 OCR 结果写入任务，并回写已生成的上报记录。

    优先级：manual / 车检信号 / 批量·HTTP 文件名 不被 OCR（含「无车牌」）覆盖。
    """
    from services.report_store import update_report_plate_by_task

    plate = (result.get("plate") or "").strip()
    if not plate:
        return result
    plate_color = (result.get("plateColor") or "").strip() or "视频检测"
    result["plateColor"] = plate_color
    source = "video_ocr" if is_clear_plate(plate) else "video_ocr_none"

    task_status = ""
    skipped = False
    with task_lock:
        task = task_states.get(task_id)
        if task is not None:
            task_status = (task.get("status") or "").strip()
            existing = (task.get("plate") or "").strip()
            existing_src = (task.get("plate_source") or "").strip()
            source_kind = (task.get("source_kind") or "").strip()
            # 手填 / 批量文件名 / HTTP 监视文件名 / 车检信号：OCR 不得覆盖
            protect_sources = (
                "manual",
                "batch_offline",
                "http_watch",
                "exchange",
                "signal",
            )
            protected = (
                existing_src in protect_sources
                or source_kind in ("batch_offline", "http_watch")
                or bool(task.get("skip_platform_upload") and existing)
            )
            if protected and existing:
                result["plate"] = existing
                result["plateColor"] = (task.get("plate_color") or "").strip() or plate_color
                result["reason"] = "kept_protected_plate"
                result["source"] = existing_src or source_kind or "protected"
                skipped = True
                print(
                    f"[PlateOCR] 保留既有车牌(不覆盖) task={task_id} "
                    f"src={existing_src or source_kind} plate={existing} "
                    f"ocr={plate}",
                    flush=True,
                )
            elif is_clear_plate(existing) and existing != plate:
                plate = existing
                result["plate"] = plate
                skipped = True
            else:
                # 「无车牌」等占位：若已有非空文件名牌也不覆盖
                if (not is_clear_plate(plate)) and existing and existing not in (
                    "无车牌",
                    "未识别",
                    "未知车牌",
                ):
                    result["plate"] = existing
                    result["reason"] = "kept_existing_nonempty"
                    skipped = True
                else:
                    task["plate"] = plate
                    if not (task.get("plate_color") or "").strip():
                        task["plate_color"] = plate_color
                    task["plate_source"] = source
                    task["plate_time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    if skipped:
        return result

    if is_clear_plate(plate):
        try:
            if update_report_plate_by_task(task_id, plate, plate_color):
                result["report_updated"] = True
                print(
                    f"[PlateOCR] 已同步上报车牌 task={task_id} plate={plate}",
                    flush=True,
                )
        except Exception as exc:
            print(f"[PlateOCR] 同步上报车牌失败: {exc}")

    if task_status in ("completed", "finalizing") and is_clear_plate(plate):
        try:
            fin = finalize_video_task_plate_dir(task_id)
            if fin.get("renamed"):
                result["dir_renamed"] = True
        except Exception as exc:
            print(f"[PlateOCR] 收尾改名失败: {exc}")
    return result


# —— 视频检测结果目录按车牌改名（检测收尾阶段调用）——
# 任务内存状态中需要随目录改名而修正前缀的绝对路径字段
_TASK_PATH_KEYS = (
    "clip_video_path",
    "evidence_clip_path",
    "result_video_path",
    "output_video_path",
)


def reprefix_path(value, old_dir: str, new_dir: str) -> str:
    """把路径字符串中的旧目录前缀替换为新目录；非路径前缀原样返回。"""
    if not isinstance(value, str) or not value:
        return value
    if value == old_dir or value.startswith(old_dir + os.sep):
        return new_dir + value[len(old_dir):]
    return value


def _reprefix_obj(obj, old_dir: str, new_dir: str):
    """递归修正 dict/list 结构内所有命中旧目录前缀的字符串。"""
    if isinstance(obj, dict):
        return {k: _reprefix_obj(v, old_dir, new_dir) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_reprefix_obj(v, old_dir, new_dir) for v in obj]
    if isinstance(obj, str):
        return reprefix_path(obj, old_dir, new_dir)
    return obj


def _rewrite_result_json_paths(new_dir: str, old_dir: str):
    """改名后重写 detection_results.json 内部残留的旧绝对路径。"""
    json_path = os.path.join(new_dir, "detection_results.json")
    if not os.path.isfile(json_path):
        return
    try:
        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(_reprefix_obj(data, old_dir, new_dir), f, ensure_ascii=False, indent=4)
    except Exception as exc:
        print(f"[Plate] 重写 detection_results.json 路径失败: {exc}")


def finalize_video_task_plate_dir(task_id: str) -> dict:
    """检测收尾：若任务已识别到车牌，把结果目录改名为 YYYY-MM-DD-车牌。

    只能在检测线程写完所有产物（图片/JSON/片段视频）后调用，
    否则中途改名会导致后续文件仍写到旧路径、结果分裂到两个目录。

    幂等：task["plate_dir_finalized"] 保证 worker 收尾与 OCR 接口
    两个触发方只有一个真正执行改名与路径修正。

    Returns:
        {"renamed", "plate", "output_dir", "skipped"}
    """
    result = {"renamed": False, "plate": "", "output_dir": "", "skipped": ""}

    with task_lock:
        task = task_states.get(task_id)
        if not task:
            result["skipped"] = "no_task"
            return result
        if task.get("plate_dir_finalized"):
            result["skipped"] = "already"
            result["plate"] = task.get("plate") or ""
            result["output_dir"] = task.get("output_dir") or ""
            return result
        plate = task.get("plate") or ""
        old_dir = task.get("output_dir") or ""

    if not is_clear_plate(plate):
        result["skipped"] = "no_plate"
        result["output_dir"] = old_dir
        return result
    if not old_dir or not os.path.isdir(old_dir):
        result["skipped"] = "no_dir"
        result["plate"] = plate
        result["output_dir"] = old_dir
        return result

    # 目录改名是 IO 操作，放在 task_lock 外执行
    try:
        new_dir, renamed = rename_session_dir_to_plate(old_dir, plate)
    except Exception as exc:
        print(f"[Plate] 视频结果目录改名失败 task={task_id}: {exc}")
        new_dir, renamed = old_dir, False

    result.update({"plate": plate, "renamed": bool(renamed), "output_dir": new_dir})

    with task_lock:
        task = task_states.get(task_id)
        if task is None:
            # 任务已被重置/删除：目录已改名也无法回写状态
            return result
        if task.get("plate_dir_finalized"):
            result["skipped"] = "already"
            return result
        if renamed and new_dir and new_dir != old_dir:
            task["output_dir"] = new_dir
            for key in _TASK_PATH_KEYS:
                if task.get(key):
                    task[key] = reprefix_path(task[key], old_dir, new_dir)
            if isinstance(task.get("detection_result"), dict):
                task["detection_result"] = _reprefix_obj(
                    task["detection_result"], old_dir, new_dir
                )
            for key in ("evidence_frames", "smoke_clips"):
                if isinstance(task.get(key), list):
                    task[key] = _reprefix_obj(task[key], old_dir, new_dir)
        # 无论本次是否真正改名，都标记完成，避免对同一任务反复做 IO
        task["plate_dir_finalized"] = True

    if renamed and new_dir and new_dir != old_dir:
        print(f"[Plate] 视频结果目录已按车牌改名: {old_dir} -> {new_dir}")
        _rewrite_result_json_paths(new_dir, old_dir)
        try:
            from services.report_store import update_task_output_paths
            update_task_output_paths(task_id, old_dir, new_dir)
        except Exception as exc:
            print(f"[Plate] 同步上报记录路径失败 task={task_id}: {exc}")

    return result


def sanitize_plate_for_dirname(plate: str) -> str:
    """车牌号转为安全目录名片段（保留中文省份简称）。"""
    p = _normalize_plate_text(plate)
    p = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", p)
    return (p or "未知车牌")[:32]


def _session_date_time(dir_name: str, now=None):
    """从目录名解析 (YYYY-MM-DD, HHMMSS)。

    兼容：
      - 临时目录 2026-09-29_153012 / 2026-09-29_153012_1
      - 车牌目录 2026-09-29-沪A12345 / 2026-09-29-沪A12345_153012
    解析不到时退化为当前时间。
    """
    n = now or datetime.now()
    m = _TEMP_SESSION_RE.match(dir_name or "")
    if m:
        return m.group(1), m.group(2)
    m = _PLATE_STAMPED_RE.match(dir_name or "")
    if m:
        return m.group(1), m.group(3)
    return n.strftime("%Y-%m-%d"), n.strftime("%H%M%S")


def build_plate_session_dirname(plate: str, now=None, time_part: str = "") -> str:
    """生成 YYYY-MM-DD-车牌_HHMMSS 目录名（车牌后始终带时分秒）。"""
    n = now or datetime.now()
    stamp_date = n.strftime("%Y-%m-%d")
    hhmmss = time_part or n.strftime("%H%M%S")
    return f"{stamp_date}-{sanitize_plate_for_dirname(plate)}_{hhmmss}"


def rename_session_dir_to_plate(current_output_dir: str, plate: str, now=None):
    """将临时目录改名为 YYYY-MM-DD-车牌_HHMMSS（沿用原检测时间戳，冲突加 _序号）。

    Returns:
        (new_dir, renamed: bool)
    """
    if not current_output_dir or not is_clear_plate(plate):
        return current_output_dir, False

    current_output_dir = os.path.abspath(current_output_dir)
    if not os.path.isdir(current_output_dir):
        return current_output_dir, False

    parent = os.path.dirname(current_output_dir)
    cur_name = os.path.basename(current_output_dir)
    # 沿用原目录上的检测时刻，而非改名时刻
    date_part, time_part = _session_date_time(cur_name, now=now)
    safe_plate = sanitize_plate_for_dirname(plate)
    base_name = f"{date_part}-{safe_plate}_{time_part}"
    target = os.path.join(parent, base_name)

    # 已是带该车牌与时间戳的命名，无需再改
    if cur_name == base_name or cur_name.startswith(base_name + "_"):
        return current_output_dir, False

    if os.path.exists(target):
        idx = 1
        while os.path.exists(f"{target}_{idx}"):
            idx += 1
        target = f"{target}_{idx}"

    output_root = os.path.realpath(OUTPUT_DIR)
    try:
        target_real = os.path.realpath(os.path.dirname(target))
        if os.path.commonpath([output_root, target_real]) != output_root:
            raise RuntimeError(f"拒绝改名到 outputs 之外: {target}")
        current_real = os.path.realpath(current_output_dir)
        if os.path.commonpath([output_root, current_real]) != output_root:
            raise RuntimeError(f"拒绝改名 outputs 之外的源目录: {current_output_dir}")
    except ValueError as exc:
        raise RuntimeError(f"路径校验失败: {exc}") from exc

    shutil.move(current_output_dir, target)
    print(f"[Plate] 结果目录已改名: {current_output_dir} -> {target}")
    return target, True


def stream_identity_key(stream: dict) -> str:
    """用于判断两路摄像头是否为同一物理源。"""
    stream = stream or {}
    if stream.get("is_local"):
        return f"local:{stream.get('device_index', 0)}"
    ip = str(stream.get("ip") or "").strip()
    channel = stream.get("channel") or 1
    port = stream.get("port") or 554
    return f"rtsp:{ip}:{port}:{channel}"


def apply_plate_to_task(task_id: str, plate: str, plate_color: str = "", source: str = "ocr"):
    """将识别车牌写入任务，并尝试把临时结果目录改名为车牌目录。

    source=manual 时允许覆盖已有清晰 OCR 牌；其它来源仍 first-clear-wins。
    """
    if not task_id or not is_clear_plate(plate):
        return None

    force = (source or "").strip() == "manual"
    with task_lock:
        task = task_states.get(task_id)
        if not task:
            return None
        existing_src = (task.get("plate_source") or "").strip()
        if (
            (not force)
            and task.get("plate")
            and is_clear_plate(task.get("plate"))
            and existing_src != "manual"
        ):
            existing = task.get("plate")
            color = task.get("plate_color") or plate_color or ""
            out_dir = task.get("output_dir")
        else:
            existing = ""
            color = ""
            out_dir = ""
    if existing:
        try:
            from services.report_store import update_report_plate_by_task
            update_report_plate_by_task(task_id, existing, color)
        except Exception as exc:
            print(f"[Plate] 同步已有车牌到上报失败 task={task_id}: {exc}")
        return {
            "plate": existing,
            "plateColor": color,
            "output_dir": out_dir,
            "renamed": False,
        }

    with task_lock:
        old_dir = task.get("output_dir") or ""
        new_dir = old_dir
        renamed = False
        try:
            if old_dir and _TEMP_SESSION_RE.match(os.path.basename(old_dir)):
                new_dir, renamed = rename_session_dir_to_plate(old_dir, plate)
            elif old_dir and not _PLATE_SESSION_RE.match(os.path.basename(old_dir)):
                # 非标准临时名也尝试改名
                new_dir, renamed = rename_session_dir_to_plate(old_dir, plate)
        except Exception as exc:
            print(f"[Plate] 目录改名失败: {exc}")
            new_dir = old_dir
            renamed = False

        task["plate"] = plate
        task["plate_color"] = plate_color or task.get("plate_color") or ""
        task["plate_source"] = source
        task["plate_time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if renamed and new_dir:
            task["output_dir"] = new_dir
            # 同步 segment_recorder 路径（如已创建）
            recorder = task.get("segment_recorder")
            if recorder is not None and hasattr(recorder, "segments_dir"):
                recorder.segments_dir = os.path.join(new_dir, "segments")

        out = {
            "plate": plate,
            "plateColor": task.get("plate_color") or "",
            "output_dir": task.get("output_dir"),
            "renamed": renamed,
            "source": source,
        }
    try:
        from services.report_store import update_report_plate_by_task
        update_report_plate_by_task(
            task_id, plate, plate_color or out.get("plateColor") or ""
        )
    except Exception as exc:
        print(f"[Plate] 同步上报车牌失败 task={task_id}: {exc}")
    return out


class PlateOcrWorker:
    """对车牌流 latest_frame 做周期性 OCR。

    - 拉流预览模式：task_id 为空，结果写入 camera_streams[plate_stream_id]
    - 检测模式：绑定 task_id，识别成功后 apply_plate_to_task
    - 也可通过 stream['ocr_bind_task_id'] 在预览 Worker 上顺带写入检测任务
    """

    def __init__(
        self,
        plate_stream_id: str,
        task_id: str = None,
        interval_sec: float = None,
        on_plate: Optional[Callable] = None,
    ):
        self.plate_stream_id = plate_stream_id
        self.task_id = (task_id or "").strip() or None
        self.interval_sec = float(
            interval_sec if interval_sec is not None else (PLATE_OCR_INTERVAL_SEC or 2.0)
        )
        self.on_plate = on_plate
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        name = f"plate-ocr-{self.task_id or self.plate_stream_id}"
        self._thread = threading.Thread(target=self._run, name=name, daemon=True)
        self._thread.start()

    def stop(self, timeout=5.0):
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)

    def _store_on_stream(self, plate: str, source: str = "ocr_preview", plate_color: str = ""):
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with camera_stream_lock:
            stream = camera_streams.get(self.plate_stream_id)
            if not stream:
                return None
            stream["plate"] = plate
            if plate_color:
                stream["plate_color"] = plate_color
            else:
                stream["plate_color"] = stream.get("plate_color") or ""
            stream["plate_source"] = source
            stream["plate_time"] = now
            history = stream.setdefault("plate_history", [])
            history.append({
                "plate": plate,
                "time": now,
                "source": source,
            })
            if len(history) > 20:
                del history[:-20]
            bind_tid = (stream.get("ocr_bind_task_id") or "").strip() or None
            return {
                "plate": plate,
                "plateColor": stream.get("plate_color") or "",
                "time": now,
                "source": source,
                "bind_task_id": bind_tid,
                "history": list(history),
            }

    def _run(self):
        backends = ocr_backends_available()
        mode = "detect" if self.task_id else "preview"
        print(
            f"[PlateOCR] 启动 mode={mode} stream={self.plate_stream_id} "
            f"task={self.task_id or '-'} backends={backends or ['无(仅能手动车牌)']}"
        )
        if not backends:
            print("[PlateOCR] 警告: 未检测到 OCR 后端，预览识牌将一直为空")

        last_frame_id = -1
        prev_small = None
        blur_retry = float(_cfg("blur_retry", 3.0) or 3.0)
        restart_sec = float(_cfg("restart", 8.0) or 8.0)
        motion_mad_min = float(_cfg("motion_mad", 2.5) or 0.0)
        normal_interval = float(
            self.interval_sec if self.interval_sec else (_cfg("interval", 2.5) or 2.5)
        )
        _ensure_ort_thread_env()

        while not self._stop.is_set():
            # 检测任务若已结束则退出（仅 detect 模式）
            if self.task_id:
                with task_lock:
                    task = task_states.get(self.task_id)
                    if not task or task.get("status") in ("stopped", "completed", "error"):
                        break

            frame = None
            frame_id = -1
            with camera_stream_lock:
                stream = camera_streams.get(self.plate_stream_id)
                if not stream or stream.get("status") in ("stopped", "stopping"):
                    if not self.task_id:
                        break
                    self._stop.wait(0.5)
                    continue
                cached = stream.get("latest_frame")
                frame_id = int(stream.get("frame_count") or 0)
                if cached is not None and frame_id != last_frame_id:
                    frame = cached.copy()
                    last_frame_id = frame_id

            wait_sec = normal_interval

            if frame is not None:
                use_user_roi = False
                with camera_stream_lock:
                    stream = camera_streams.get(self.plate_stream_id)
                    roi_cfg = None
                    if stream is not None:
                        roi_cfg = stream.get("plate_roi")
                        if not roi_cfg:
                            roi_cfg = normalize_plate_roi(DEFAULT_PLATE_ROI)
                            stream["plate_roi"] = roi_cfg
                if roi_cfg:
                    frame = crop_frame_by_norm_roi(frame, roi_cfg)
                    use_user_roi = True

                # 画面几乎无变化则跳过本轮 OCR，显著降低 CPU
                mad = _frame_motion_mad(prev_small, frame)
                cur_small = _shrink_preview_gray(frame)
                if (
                    motion_mad_min > 0
                    and prev_small is not None
                    and mad < motion_mad_min
                ):
                    prev_small = cur_small if cur_small is not None else prev_small
                    with camera_stream_lock:
                        stream = camera_streams.get(self.plate_stream_id)
                        if stream is not None:
                            stream["plate_ocr_hint"] = "画面静止，跳过本轮"
                            stream["plate_ocr_reason"] = "static_skip"
                    self._stop.wait(normal_interval)
                    continue
                prev_small = cur_small if cur_small is not None else prev_small

                try:
                    plate, raw_text, meta = extract_plate_from_frame(
                        frame, full_frame_only=use_user_roi
                    )
                except Exception as exc:
                    print(f"[PlateOCR] 识别异常: {exc}")
                    plate, raw_text, meta = "", "", {"reason": "exception"}

                reason = (meta or {}).get("reason") or ""
                is_blurry = reason == "blurry" or (meta or {}).get("blur_ok") is False
                color_guess = (meta or {}).get("plate_color") or ""

                with camera_stream_lock:
                    stream = camera_streams.get(self.plate_stream_id)
                    if stream is not None:
                        stream["plate_ocr_raw"] = (raw_text or "")[:200]
                        stream["plate_ocr_last_try"] = datetime.now().strftime(
                            "%Y-%m-%d %H:%M:%S"
                        )
                        stream["plate_ocr_blur"] = (meta or {}).get("blur", 0)
                        stream["plate_ocr_blur_ok"] = not is_blurry
                        stream["plate_ocr_score"] = (meta or {}).get("best_score", 0)
                        stream["plate_ocr_done"] = False
                        if is_blurry:
                            stream["plate_ocr_reason"] = "blurry"
                            stream["plate_ocr_hint"] = "车牌模糊"
                            stream["plate_ocr_pending"] = ""
                            stream["plate_ocr_pending_hits"] = 0
                            stream["plate_ocr_miss"] = True
                        elif reason == "ocr_empty":
                            stream["plate_ocr_reason"] = "ocr_empty"
                            stream["plate_ocr_hint"] = "OCR未检出文字"
                            stream["plate_ocr_miss"] = True
                        else:
                            stream["plate_ocr_reason"] = reason or ""
                            stream["plate_ocr_hint"] = ""

                        need = max(1, int(_cfg("confirm_hits", 1) or 1))
                        pending = stream.get("plate_ocr_pending") or ""
                        hits = int(stream.get("plate_ocr_pending_hits") or 0)
                        if (not is_blurry) and plate and is_clear_plate(plate):
                            if plate == pending:
                                hits += 1
                            else:
                                pending = plate
                                hits = 1
                            stream["plate_ocr_pending"] = pending
                            stream["plate_ocr_pending_hits"] = hits
                            if hits < need:
                                print(
                                    f"[PlateOCR] 候选车牌待确认 {plate} "
                                    f"({hits}/{need}) score={(meta or {}).get('best_score')}"
                                )
                                plate = ""
                                stream["plate_ocr_hint"] = f"候选确认中 {hits}/{need}"
                            else:
                                stream["plate_ocr_pending"] = ""
                                stream["plate_ocr_pending_hits"] = 0
                        stream["plate_ocr_miss"] = not bool(plate)

                if is_blurry:
                    print(
                        f"[PlateOCR] 车牌模糊，{blur_retry:.0f}s 后重试 "
                        f"blur={(meta or {}).get('blur')}"
                    )
                    wait_sec = blur_retry
                elif plate and not is_clear_plate(plate):
                    print(f"[PlateOCR] 未通过校验: {plate!r}")
                    plate = ""
                elif is_clear_plate(plate):
                    source = "ocr_rtsp" if self.task_id else "ocr_preview"
                    info = self._store_on_stream(
                        plate, source=source, plate_color=color_guess
                    )
                    with camera_stream_lock:
                        stream = camera_streams.get(self.plate_stream_id)
                        if stream is not None:
                            stream["plate_ocr_done"] = False
                            stream["plate_ocr_reason"] = "cooldown"
                            stream["plate_ocr_hint"] = f"已识别，{restart_sec:.0f}秒后再次识别"
                            stream["plate_ocr_miss"] = False
                            if color_guess:
                                stream["plate_color"] = color_guess
                    print(
                        f"[PlateOCR] 确认车牌 {plate}，{restart_sec:.0f}s 后再次识别 "
                        f"mode={mode} score={(meta or {}).get('best_score')} "
                        f"color={color_guess}"
                    )

                    bind_tid = self.task_id
                    if not bind_tid and info:
                        bind_tid = info.get("bind_task_id")
                    if bind_tid:
                        result = apply_plate_to_task(
                            bind_tid, plate, plate_color=color_guess, source=source
                        )
                        if result and info is not None:
                            info = {
                                **info,
                                **{
                                    k: result.get(k)
                                    for k in ("output_dir", "renamed")
                                    if k in (result or {})
                                },
                            }

                    if self.on_plate and info:
                        try:
                            self.on_plate(info)
                        except Exception:
                            pass

                    wait_sec = restart_sec

            self._stop.wait(wait_sec)

        with camera_stream_lock:
            stream = camera_streams.get(self.plate_stream_id)
            if stream is not None:
                stream["plate_ocr_worker"] = None
                if stream.get("plate_ocr_reason") == "blurry":
                    stream["plate_ocr_hint"] = "车牌模糊"
                elif stream.get("plate") and is_clear_plate(stream.get("plate")):
                    stream["plate_ocr_hint"] = stream.get("plate_ocr_hint") or "已识别"

        print(f"[PlateOCR] 结束 mode={mode} stream={self.plate_stream_id}")



def start_plate_preview_ocr(stream_id: str, on_plate: Optional[Callable] = None) -> Optional[PlateOcrWorker]:
    """车牌拉流成功后启动预览 OCR（无检测任务也可识牌）。"""
    if not stream_id:
        return None
    with camera_stream_lock:
        stream = camera_streams.get(stream_id)
        if not stream:
            return None
        existing = stream.get("plate_ocr_worker")
        if existing and getattr(existing, "_thread", None) and existing._thread.is_alive():
            return existing
        worker = PlateOcrWorker(
            plate_stream_id=stream_id,
            task_id=None,
            on_plate=on_plate,
        )
        stream["plate_ocr_worker"] = worker
        stream.setdefault("plate_history", [])
        stream.setdefault("plate_roi", normalize_plate_roi(DEFAULT_PLATE_ROI))
        stream["plate"] = stream.get("plate") or ""
        stream["plate_time"] = stream.get("plate_time") or ""
        stream["plate_source"] = stream.get("plate_source") or ""
        # 重新拉流识牌：清除「已完成」标记，允许再次识别
        stream["plate_ocr_done"] = False
        stream["plate_ocr_hint"] = ""
        stream["plate_ocr_pending"] = ""
        stream["plate_ocr_pending_hits"] = 0
    worker.start()
    return worker


def stop_plate_preview_ocr(stream_id: str, timeout: float = 3.0):
    """停止挂在流上的预览 OCR。"""
    worker = None
    with camera_stream_lock:
        stream = camera_streams.get(stream_id)
        if stream:
            worker = stream.get("plate_ocr_worker")
            stream["plate_ocr_worker"] = None
            stream["ocr_bind_task_id"] = None
    if worker:
        try:
            worker.stop(timeout=timeout)
        except Exception as exc:
            print(f"[PlateOCR] 停止预览 OCR 失败: {exc}")


def bind_detect_task_to_plate_stream(plate_stream_id: str, detect_task_id: str) -> bool:
    """检测开始时：把已在跑的预览 OCR 挂到检测任务，避免重复开线程。"""
    if not plate_stream_id or not detect_task_id:
        return False
    existing_plate = ""
    with camera_stream_lock:
        stream = camera_streams.get(plate_stream_id)
        if not stream:
            return False
        stream["ocr_bind_task_id"] = detect_task_id
        existing_plate = stream.get("plate") or ""
        worker = stream.get("plate_ocr_worker")
        alive = bool(worker and getattr(worker, "_thread", None) and worker._thread.is_alive())
    if existing_plate and is_clear_plate(existing_plate):
        apply_plate_to_task(detect_task_id, existing_plate, source="ocr_preview")
    return alive


def unbind_detect_task_from_plate_stream(plate_stream_id: str, detect_task_id: str = ""):
    with camera_stream_lock:
        stream = camera_streams.get(plate_stream_id)
        if not stream:
            return
        bind = (stream.get("ocr_bind_task_id") or "").strip()
        if not detect_task_id or bind == detect_task_id:
            stream["ocr_bind_task_id"] = None
