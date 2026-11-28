"""林格曼等级计算引擎 - 黑烟检测系统

基于参考代码 calc_ringelmann_vis_fivesample_nobg.py 封装，提供：
- 5 点采样法（四角+中心）计算林格曼等级
- 方案 2：纯灰度分级（无需背景图）
- 证据帧生成、视频片段生成
"""
import os
import cv2
import numpy as np

from utils.ffmpeg_utils import reencode_h264
from engines.rknn_engine import (
    hex_to_bgr,
    format_detection_label,
    get_chinese_font,
    PIL_AVAILABLE,
)

try:
    from PIL import Image, ImageDraw
except Exception:
    Image = None
    ImageDraw = None


# 证据帧叠加文字统一为红色（PIL 用 RGB，OpenCV 用 BGR）
_EVIDENCE_TEXT_RGB = (255, 0, 0)
_EVIDENCE_TEXT_BGR = (0, 0, 255)


def _reencode_with_ffmpeg(input_path, output_path, crf=23):
    """使用 ffmpeg 重新编码视频为 H.264 确保浏览器兼容"""
    # 修复：FFmpeg 失败直接抛出明确异常，禁止静默使用不兼容编码。
    reencode_h264(input_path, output_path, crf=crf)
    print(f"[FFmpeg] 视频重新编码成功: {output_path}")


def clip_rect(px1, py1, px2, py2, w, h):
    """边界裁剪"""
    return (
        max(0, px1),
        max(0, py1),
        min(w - 1, px2),
        min(h - 1, py2)
    )


def get_five_sample_positions(bbox, sample_size):
    """生成 5 个采样框坐标（四角+中心）"""
    x1, y1, x2, y2 = bbox
    w = x2 - x1
    h = y2 - y1
    half = sample_size // 2

    # 5 个采样点位置（按比例）
    center_points = [
        (x1 + w * 0.25, y1 + h * 0.25),
        (x1 + w * 0.75, y1 + h * 0.25),
        (x1 + w * 0.50, y1 + h * 0.50),
        (x1 + w * 0.25, y1 + h * 0.75),
        (x1 + w * 0.75, y1 + h * 0.75),
    ]

    sample_boxes = []
    for (cx, cy) in center_points:
        sx1 = int(round(cx - half))
        sy1 = int(round(cy - half))
        sx2 = int(round(cx + half))
        sy2 = int(round(cy + half))
        sample_boxes.append((sx1, sy1, sx2, sy2))
    return sample_boxes


def calc_single_area_level_gray(frame_gray, area_box, img_w, img_h):
    """计算单个采样区域的林格曼等级（纯灰度绝对方案，兼容旧逻辑）

    灰度分段映射规则：
    0级：212 ~ 255
    1级：170 ~ 211
    2级：128 ~ 169
    3级：85 ~ 127
    4级：42 ~ 84
    5级：0 ~ 41
    线性映射公式：(255 - 平均灰度) / 255 * 5
    """
    x1, y1, x2, y2 = area_box
    fx1, fy1, fx2, fy2 = clip_rect(x1, y1, x2, y2, img_w, img_h)
    smoke_roi = frame_gray[fy1:fy2, fx1:fx2]

    min_pixels = 16
    if smoke_roi.size < min_pixels:
        return 0.0, False, 0.0

    avg_gray = float(np.mean(smoke_roi))
    if is_shadow_like_roi(smoke_roi, avg_gray, None):
        return 0.0, False, round(avg_gray, 2)
    raw_level = (255 - avg_gray) / 255 * 5
    level = np.clip(raw_level, 0, 5)
    return round(float(level), 2), True, round(avg_gray, 2)


def estimate_local_bg_gray(frame_gray, bbox, expand_ratio=0.35):
    """用检测框外扩环形区域估计局部背景灰度（无需单独背景图）。

    取环带较亮分位（P75），减轻烟羽/阴影污染把背景估暗、相对法被压成 1 级的问题。
    """
    if frame_gray is None or getattr(frame_gray, "size", 0) == 0:
        return 128.0
    h, w = frame_gray.shape[:2]
    x1, y1, x2, y2 = [int(v) for v in bbox]
    bw = max(1, x2 - x1)
    bh = max(1, y2 - y1)
    mx = max(2, int(bw * float(expand_ratio)))
    my = max(2, int(bh * float(expand_ratio)))
    ox1, oy1 = max(0, x1 - mx), max(0, y1 - my)
    ox2, oy2 = min(w, x2 + mx), min(h, y2 + my)
    outer = frame_gray[oy1:oy2, ox1:ox2]
    if outer.size < 16:
        return float(np.mean(frame_gray))

    mask = np.ones(outer.shape[:2], dtype=bool)
    ix1, iy1 = max(0, x1 - ox1), max(0, y1 - oy1)
    ix2, iy2 = min(outer.shape[1], x2 - ox1), min(outer.shape[0], y2 - oy1)
    if ix2 > ix1 and iy2 > iy1:
        mask[iy1:iy2, ix1:ix2] = False
    ring = outer[mask]
    if ring.size < 16:
        return float(np.percentile(outer, 75))
    return float(np.percentile(ring, 75))


def _shadow_filter_params():
    """读取过暗阴影过滤参数（失败时用默认）。"""
    gray_max, std_max, bg_max, abs_cap = 55.0, 15.0, 145.0, 2.8
    try:
        from config import (
            RINGELMANN_SHADOW_GRAY_MAX as _G,
            RINGELMANN_SHADOW_STD_MAX as _S,
            RINGELMANN_SHADOW_BG_MAX as _B,
            RINGELMANN_DARK_ABS_CAP as _C,
        )
        gray_max, std_max, bg_max, abs_cap = float(_G), float(_S), float(_B), float(_C)
    except Exception:
        pass
    return gray_max, std_max, bg_max, abs_cap


def is_shadow_like_roi(smoke_roi, avg_smoke, bg_gray):
    """判断采样点是否更像车底/地面均匀暗影，而非有纹理的烟羽。

    亮背景下的真浓烟保留（bg 较高时不滤）；暗背景 + 极低灰 + 低方差才剔除。
    bg_gray 为 None 时只看灰度和方差（纯绝对法路径）。
    """
    gray_max, std_max, bg_max, _ = _shadow_filter_params()
    if bg_gray is not None:
        bg = float(bg_gray)
        if bg >= bg_max:
            return False
    if float(avg_smoke) >= gray_max:
        return False
    if smoke_roi is None or getattr(smoke_roi, "size", 0) < 16:
        return False
    return float(np.std(smoke_roi)) <= std_max


def calc_single_area_level_relative(frame_gray, area_box, img_w, img_h, bg_gray):
    """相对 + 绝对混合：避免纯相对法把浓烟压成 1 级。

    - 绝对法：(255-smoke)/255*5（浓烟灰度很低时等级高）
    - 相对法：(bg-smoke)/bg*5（亮背景下更合理）
    - 合成：取二者较大值；亮背景时略抑制绝对法，减轻路面阴影虚高
    - 过暗均匀 ROI（车底阴影）直接判无效，避免等级虚高
    """
    x1, y1, x2, y2 = area_box
    fx1, fy1, fx2, fy2 = clip_rect(x1, y1, x2, y2, img_w, img_h)
    smoke_roi = frame_gray[fy1:fy2, fx1:fx2]
    if smoke_roi.size < 16:
        return 0.0, False, 0.0

    avg_smoke = float(np.mean(smoke_roi))
    bg = float(bg_gray) if bg_gray is not None else 0.0

    if is_shadow_like_roi(smoke_roi, avg_smoke, bg):
        return 0.0, False, round(avg_smoke, 2)

    abs_level = float(np.clip((255.0 - avg_smoke) / 255.0 * 5.0, 0, 5))
    _, _, bg_max, abs_cap = _shadow_filter_params()
    # 背景偏暗时限制绝对法，防止底盘暗区把等级顶到 3～4
    if bg < bg_max and avg_smoke < 70.0:
        abs_level = min(abs_level, float(abs_cap))

    if bg <= 1.0:
        rel_level = abs_level
    else:
        diff = max(0.0, bg - avg_smoke)
        rel_level = float(np.clip((diff / bg) * 5.0, 0, 5))

    # 背景够亮：相对法可信，但仍不得明显低于绝对法（浓黑烟）
    if bg >= 150:
        level = max(rel_level, abs_level * 0.9)
    elif bg >= 100:
        # 中等背景：加权，烟越暗越信绝对法
        w_abs = 0.45 + 0.45 * max(0.0, min(1.0, (100.0 - avg_smoke) / 100.0))
        level = w_abs * abs_level + (1.0 - w_abs) * rel_level
        level = max(level, rel_level, abs_level * 0.85)
    else:
        # 背景偏暗/被烟污染：纯相对会整体偏低，以绝对法为主
        level = max(abs_level, rel_level)

    return round(float(np.clip(level, 0, 5)), 2), True, round(avg_smoke, 2)


def aggregate_sample_levels(levels, method="top2_mean"):
    """五点采样聚合：top2_mean / trim_mean / median / max。"""
    arr = [float(x) for x in (levels or []) if x is not None]
    if not arr:
        return 0.0
    method = (method or "top2_mean").strip().lower()
    if method == "max":
        return round(max(arr), 2)
    if method == "median":
        return round(float(np.median(arr)), 2)
    if method == "trim_mean":
        # 去掉一个最高点后再平均（偏保守，浓烟点少时易偏低）
        if len(arr) >= 3:
            trimmed = sorted(arr)[:-1]
            return round(float(np.mean(trimmed)), 2)
        return round(float(np.mean(arr)), 2)
    # top2_mean：取最高两点平均——保留浓烟信号，又比单点 max 稳
    if len(arr) >= 2:
        top2 = sorted(arr, reverse=True)[:2]
        return round(float(np.mean(top2)), 2)
    return round(arr[0], 2)


def summarize_stable_level(levels, percentile=90, min_frames=3):
    """任务级稳定等级：正样本分位数；样本过少时用中位数（不用单帧 max）。"""
    pos = []
    for x in levels or []:
        try:
            v = float(x)
        except (TypeError, ValueError):
            continue
        if v > 0:
            pos.append(v)
    if not pos:
        return 0.0
    if len(pos) < max(1, int(min_frames or 1)):
        return round(float(np.median(pos)), 2)
    pct = float(np.clip(float(percentile), 0, 100))
    return round(float(np.percentile(pos, pct)), 2)


def draw_result_frame(frame, bbox, info, draw_config=None):
    """绘制证据帧：检测框(带标签) + 采样区 + 等级文字 + 置信度文字

    绘制样式从YOLO draw_config读取，与检测结果帧保持一致。
    调用方必须传入干净帧（不含前置绘制）。

    Args:
        frame: BGR格式图像帧
        bbox: 目标检测框 [x1, y1, x2, y2]
        info: 林格曼等级计算结果
        draw_config: YOLO绘制配置字典，支持以下字段：
            - box_color: 检测框颜色（hex，如"#FF0000"）
            - label_name: 标签名称（如"黑烟"）
            - label_text_color: 标签文字颜色（hex）
            - label_bg_color: 标签背景颜色（hex）
            - box_line_width: 检测框线宽
    """
    vis = frame.copy()
    x1, y1, x2, y2 = [int(v) for v in bbox]
    five_boxes = info.get("five_sample_boxes", [])
    h, w = vis.shape[:2]

    # 从draw_config读取绘制参数；检测框强制红线，标签为实际置信度（如黑烟0.87）
    config = draw_config or {}
    box_color_bgr = (0, 0, 255)
    label_name = config.get("label_name", "黑烟")
    text_color_bgr = hex_to_bgr(config.get("label_text_color", "#FFFFFF"))
    bg_color_bgr = (0, 0, 255)
    line_width = config.get("box_line_width", 2)
    lw = max(2, int(line_width))

    # 1. 绘制检测目标框（红线）
    cv2.rectangle(vis, (x1, y1), (x2, y2), box_color_bgr, lw)

    # 2. 绘制标签：黑烟 + 该目标实际置信度（无括号）
    conf_val = info.get("confidence", 0)
    label_text = format_detection_label(conf_val, label_name)
    font_size = max(14, int(18 * max(w, h) / 640))
    label_font = get_chinese_font(font_size) if PIL_AVAILABLE else None
    padding = 4

    if PIL_AVAILABLE and label_font and Image is not None:
        img_pil = Image.fromarray(cv2.cvtColor(vis, cv2.COLOR_BGR2RGB))
        draw = ImageDraw.Draw(img_pil)
        bbox_text = draw.textbbox((0, 0), label_text, font=label_font)
        text_w = bbox_text[2] - bbox_text[0] + padding * 2
        text_h = bbox_text[3] - bbox_text[1] + padding * 2
        label_x = x1
        label_y = max(0, y1 - text_h - 2)
        if label_x + text_w > w:
            label_x = max(0, w - text_w)
        draw.rectangle([(label_x, label_y), (label_x + text_w, label_y + text_h)],
                       fill=(bg_color_bgr[2], bg_color_bgr[1], bg_color_bgr[0]))
        draw.text((label_x + padding, label_y + padding), label_text, font=label_font,
                  fill=(text_color_bgr[2], text_color_bgr[1], text_color_bgr[0]))
        vis = cv2.cvtColor(np.array(img_pil), cv2.COLOR_RGB2BGR)
    else:
        # OpenCV 无法画中文：用 ASCII，避免乱码
        label_y_pos = max(y1 - 8, 20)
        cv2.putText(
            vis, f"smoke{conf_val:.2f}", (x1, label_y_pos),
            cv2.FONT_HERSHEY_SIMPLEX, 0.6, box_color_bgr, 2,
        )

    # 3. 绘制采样框（5点采样位置）- 始终绘制，即使部分超出边界
    for (sx1, sy1, sx2, sy2) in five_boxes:
        sx1, sy1, sx2, sy2 = int(sx1), int(sy1), int(sx2), int(sy2)
        # 裁剪到图像边界内
        cx1, cy1, cx2, cy2 = clip_rect(sx1, sy1, sx2, sy2, w, h)
        if cx2 > cx1 and cy2 > cy1:
            cv2.rectangle(vis, (cx1, cy1), (cx2, cy2), _EVIDENCE_TEXT_BGR, 1)

    # 4. 绘制林格曼等级（红色文字）
    level_val = info.get("ringelmann_level", 0.0)
    level_text = f"林格曼黑烟判定等级：{level_val:.1f}"
    level_font_size = max(16, int(22 * max(w, h) / 640))
    level_font = get_chinese_font(level_font_size) if PIL_AVAILABLE else None

    if PIL_AVAILABLE and level_font and Image is not None:
        img_pil = Image.fromarray(cv2.cvtColor(vis, cv2.COLOR_BGR2RGB))
        draw = ImageDraw.Draw(img_pil)
        draw.text((10, 10), level_text, font=level_font, fill=_EVIDENCE_TEXT_RGB)
        vis = cv2.cvtColor(np.array(img_pil), cv2.COLOR_RGB2BGR)
    else:
        cv2.putText(
            vis, f"Ringelmann: {level_val:.1f}", (10, 28),
            cv2.FONT_HERSHEY_SIMPLEX, 0.7, _EVIDENCE_TEXT_BGR, 2,
        )

    return vis


def render_evidence_frame(frame, bbox, info, confidence=0.0, draw_config=None):
    """统一绘制实时和最终证据帧。"""
    # 修复：所有证据阶段统一使用完整绘制，避免实时帧缺少采样框和等级文字。
    draw_info = dict(info or {})
    draw_info["confidence"] = float(confidence or 0.0)
    evidence_img = draw_result_frame(
        frame, bbox, draw_info, draw_config=draw_config
    )

    conf_text = f"置信度：{float(confidence or 0.0):.2f}"
    if PIL_AVAILABLE and Image is not None:
        img_pil = Image.fromarray(
            cv2.cvtColor(evidence_img, cv2.COLOR_BGR2RGB)
        )
        draw = ImageDraw.Draw(img_pil)
        font = get_chinese_font(18)
        if font:
            draw.text((10, 36), conf_text, font=font, fill=_EVIDENCE_TEXT_RGB)
            return cv2.cvtColor(np.array(img_pil), cv2.COLOR_RGB2BGR)

    cv2.putText(
        evidence_img, f"conf: {float(confidence or 0.0):.2f}", (10, 48),
        cv2.FONT_HERSHEY_SIMPLEX, 0.6, _EVIDENCE_TEXT_BGR, 2
    )
    return evidence_img


class RingelmannEngine:
    """林格曼等级计算引擎

    A: 五点 trim_mean/median 聚合
    B: 检测框外局部背景相对变暗
    C: 任务级分位稳定等级见 summarize_stable_level
    """

    def __init__(
        self,
        sample_size=20,
        mode=2,
        fps=25,
        aggregate=None,
        use_local_bg=None,
        bg_expand_ratio=None,
    ):
        """初始化林格曼引擎

        Args:
            sample_size: 采样框像素大小
            mode: 计算模式 (2=主路径；保留兼容)
            fps: 视频帧率
            aggregate: 五点聚合方式 trim_mean | median | max；None 读 config
            use_local_bg: 是否用局部背景相对法；None 读 config
            bg_expand_ratio: 背景环相对检测框的外扩比例；None 读 config
        """
        cfg_agg, cfg_bg, cfg_exp = "top2_mean", True, 0.35
        try:
            from config import (
                RINGELMANN_AGGREGATE as _AGG,
                RINGELMANN_USE_LOCAL_BG as _BG,
                RINGELMANN_BG_EXPAND_RATIO as _EXP,
            )
            cfg_agg, cfg_bg, cfg_exp = _AGG, bool(_BG), float(_EXP)
        except Exception:
            pass

        self.sample_size = sample_size
        self.mode = mode
        self.fps = fps
        self.aggregate = (aggregate if aggregate is not None else cfg_agg) or "top2_mean"
        self.aggregate = str(self.aggregate).strip().lower()
        self.use_local_bg = (
            bool(use_local_bg) if use_local_bg is not None else bool(cfg_bg)
        )
        self.bg_expand_ratio = float(
            bg_expand_ratio if bg_expand_ratio is not None else cfg_exp
        )

    def calc_level(self, frame, bbox):
        """计算单帧单目标的林格曼等级

        Returns:
            dict: ringelmann_level 为五点聚合结果；max_area_level 保留五点最大便于对照
        """
        img_h, img_w = frame.shape[:2]
        five_boxes = get_five_sample_positions(bbox, self.sample_size)
        gray_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

        bg_gray = None
        if self.use_local_bg:
            bg_gray = estimate_local_bg_gray(
                gray_frame, bbox, expand_ratio=self.bg_expand_ratio
            )

        area_levels = []
        gray_values = []
        shadow_rejected = 0
        min_valid = 2
        try:
            from config import RINGELMANN_MIN_VALID_SAMPLES as _MIN_V
            min_valid = max(1, int(_MIN_V))
        except Exception:
            pass

        for box in five_boxes:
            if self.use_local_bg and bg_gray is not None:
                lv, valid, avg_g = calc_single_area_level_relative(
                    gray_frame, box, img_w, img_h, bg_gray
                )
            else:
                lv, valid, avg_g = calc_single_area_level_gray(
                    gray_frame, box, img_w, img_h
                )
            gray_values.append(avg_g)
            if valid:
                area_levels.append(lv)
            elif avg_g > 0:
                shadow_rejected += 1

        if len(area_levels) < min_valid:
            return {
                "valid_roi": False,
                "ringelmann_level": 0.0,
                "all_area_levels": area_levels,
                "max_area_level": 0.0,
                "five_sample_boxes": five_boxes,
                "sample_size": self.sample_size,
                "each_box_gray": gray_values,
                "bg_gray": round(float(bg_gray), 2) if bg_gray is not None else None,
                "aggregate": self.aggregate,
                "use_local_bg": self.use_local_bg,
                "shadow_rejected": shadow_rejected,
                "valid_sample_count": len(area_levels),
                "suspect_chassis_shadow": False,
            }

        max_level = max(area_levels)
        agg_level = aggregate_sample_levels(area_levels, self.aggregate)

        # 框偏上半幅 + 采样整体很暗：常见于车底/顶棚结构，而非烟羽
        # （周围亮背景会抬高相对法，把暗金属误判成 3 级）
        bx1, by1, bx2, by2 = [float(v) for v in bbox]
        cy = ((by1 + by2) * 0.5) / max(float(img_h), 1.0)
        valid_grays = [float(g) for g in gray_values if g is not None and float(g) > 0]
        mean_gray = float(np.mean(valid_grays)) if valid_grays else 255.0
        suspect_chassis = bool(cy < 0.45 and mean_gray < 55.0 and agg_level >= 2.0)
        if suspect_chassis:
            # 仍保留细节字段，但等级压低，避免当主证据
            agg_level = min(float(agg_level), 1.5)
            max_level = min(float(max_level), 1.5)

        return {
            "valid_roi": True,
            "ringelmann_level": agg_level,
            "all_area_levels": area_levels,
            "max_area_level": max_level,
            "five_sample_boxes": five_boxes,
            "sample_size": self.sample_size,
            "each_box_gray": gray_values,
            "bg_gray": round(float(bg_gray), 2) if bg_gray is not None else None,
            "aggregate": self.aggregate,
            "use_local_bg": self.use_local_bg,
            "shadow_rejected": shadow_rejected,
            "valid_sample_count": len(area_levels),
            "suspect_chassis_shadow": suspect_chassis,
            "bbox_cy": round(cy, 3),
            "mean_sample_gray": round(mean_gray, 2),
        }

    def calc_all_frames(self, frames_data, progress_callback=None):
        """批量计算所有检测帧的林格曼等级

        Args:
            frames_data: 检测结果数据列表，每个元素包含：
                - frame_idx: 帧索引
                - image_filename: 截图文件名
                - image_path: 标注帧路径（带检测框，仅用于显示）
                - clean_image_path: 干净帧路径（无检测框，用于等级计算）
                - targets: 目标列表
            progress_callback: 进度回调 callback(percent, current, total)

        Returns:
            list: 更新后的 frames_data（每个 target 增加 ringelmann_level 和 ringelmann_detail）
        """
        total = len(frames_data)
        if total == 0:
            return frames_data

        for idx, frame_info in enumerate(frames_data):
            # 优先使用干净帧（无检测框）计算等级，避免检测框像素干扰灰度值
            image_path = frame_info.get("clean_image_path", "") or frame_info.get("image_path", "")
            if not image_path or not os.path.exists(image_path):
                continue

            # 使用 imdecode 兼容中文路径
            try:
                with open(image_path, "rb") as f:
                    img_buf = np.frombuffer(f.read(), dtype=np.uint8)
                frame_img = cv2.imdecode(img_buf, cv2.IMREAD_COLOR)
            except Exception:
                frame_img = None
            if frame_img is None:
                continue

            targets = frame_info.get("targets", [])
            for target in targets:
                bbox_dict = target.get("bbox", {})
                bbox = [bbox_dict.get("x1", 0), bbox_dict.get("y1", 0),
                        bbox_dict.get("x2", 0), bbox_dict.get("y2", 0)]

                calc_info = self.calc_level(frame_img, bbox)
                target["ringelmann_level"] = calc_info["ringelmann_level"]
                target["ringelmann_detail"] = calc_info

            # 进度回调
            if progress_callback:
                progress = (idx + 1) / total * 100
                progress_callback(progress, idx + 1, total)

        return frames_data

    def generate_evidence_frames(
        self,
        frames_data,
        max_level,
        top_n=1,
        output_dir=None,
        draw_config=None,
        target_level=None,
    ):
        """生成证据帧：按高置信 + 排气口邻域优选（林格曼仅辅助）。

        Args:
            frames_data: 已计算林格曼等级的帧数据列表
            max_level: 最低纳入阈值（传 0 可纳入全部正样本）
            top_n: 兼容旧调用，当前固定只返回 1 帧
            output_dir: 输出目录
            draw_config: YOLO绘制配置
            target_level: 稳定等级弱约束；None 则不按等级贴近

        Returns:
            list: 证据帧信息列表
        """
        from services.evidence import score_evidence_item

        qualified_frames = []
        for frame_info in frames_data:
            for target in frame_info.get("targets", []):
                try:
                    level = float(target.get("ringelmann_level", 0.0) or 0.0)
                except (TypeError, ValueError):
                    level = 0.0
                detail = target.get("ringelmann_detail") or {}
                if detail.get("valid_roi") is False:
                    continue
                # 车底/顶棚暗影不得作为证据帧（与实时路径一致）
                if detail.get("suspect_chassis_shadow"):
                    continue
                if level > 0 and level >= float(max_level or 0.0):
                    qualified_frames.append({
                        "frame_info": frame_info,
                        "target": target,
                        "confidence": float(target.get("confidence", 0.0) or 0.0),
                        "ringelmann_level": level,
                        "bbox": target.get("bbox") or {},
                        "frame_w": 640,
                        "frame_h": 480,
                        "shadow_rejected": int(detail.get("shadow_rejected") or 0),
                        "valid_sample_count": int(detail.get("valid_sample_count") or 0),
                        "suspect_chassis_shadow": bool(
                            detail.get("suspect_chassis_shadow")
                        ),
                    })

        if not qualified_frames:
            print(f"[Ringelmann] 无达到等级阈值 {max_level} 的正样本帧")
            return []

        qualified_frames.sort(
            key=lambda item: (
                -score_evidence_item(item, target_level=target_level),
                int(item["frame_info"].get("frame_idx", 0) or 0),
            )
        )
        selected = qualified_frames[: max(1, int(top_n or 1))]

        evidence_frames = []
        for item in selected:
            frame_info = item["frame_info"]
            target = item["target"]
            # 优先使用干净帧路径（clean_image_path），避免检测框嵌套
            image_path = frame_info.get("clean_image_path", "") or frame_info.get("image_path", "")

            if not image_path or not os.path.exists(image_path):
                continue

            try:
                with open(image_path, "rb") as f:
                    img_buf = np.frombuffer(f.read(), dtype=np.uint8)
                frame_img = cv2.imdecode(img_buf, cv2.IMREAD_COLOR)
            except Exception:
                frame_img = None
            if frame_img is None:
                continue

            bbox_dict = target.get("bbox", {})
            bbox = [bbox_dict.get("x1", 0), bbox_dict.get("y1", 0),
                    bbox_dict.get("x2", 0), bbox_dict.get("y2", 0)]
            calc_info = target.get("ringelmann_detail", self.calc_level(frame_img, bbox))

            evidence_img = render_evidence_frame(
                frame_img,
                bbox,
                calc_info,
                confidence=target.get("confidence", 0.0),
                draw_config=draw_config
            )

            # 保存证据帧
            if output_dir:
                os.makedirs(output_dir, exist_ok=True)
                frame_idx = frame_info.get("frame_idx", 0)
                filename = f"evidence_frame_{frame_idx:06d}_level_{item['ringelmann_level']:.1f}.jpg"
                save_path = os.path.join(output_dir, filename)
                try:
                    ext = os.path.splitext(save_path)[1]
                    success, buf = cv2.imencode(ext, evidence_img)
                    if success:
                        with open(save_path, "wb") as f:
                            f.write(buf.tobytes())
                except Exception:
                    pass
                evidence_frames.append({
                    "frame_idx": frame_idx,
                    "level": item["ringelmann_level"],
                    "ringelmann_level": item["ringelmann_level"],
                    "confidence": item["confidence"],
                    "save_path": save_path,
                    "image_filename": frame_info.get("image_filename", ""),
                    "bbox": dict(bbox_dict) if isinstance(bbox_dict, dict) else bbox_dict,
                    "frame_w": int(frame_img.shape[1]),
                    "frame_h": int(frame_img.shape[0]),
                })
            else:
                evidence_frames.append({
                    "frame_idx": frame_info.get("frame_idx", 0),
                    "level": item["ringelmann_level"],
                    "ringelmann_level": item["ringelmann_level"],
                    "confidence": item["confidence"],
                    "image_filename": frame_info.get("image_filename", ""),
                    "bbox": dict(bbox_dict) if isinstance(bbox_dict, dict) else bbox_dict,
                })

        print(f"[Ringelmann] 生成 {len(evidence_frames)} 张证据帧")
        return evidence_frames

    def generate_clip_video(self, video_path, center_frame, duration_sec=5, output_dir=None, output_name=None):
        """生成以某帧为中心的视频片段

        Args:
            video_path: 原始视频路径
            center_frame: 中心帧索引
            duration_sec: 片段时长（秒）
            output_dir: 输出目录
            output_name: 输出文件名（不含扩展名），默认自动生成

        Returns:
            str: 输出视频路径，失败返回 None
        """
        # 先获取视频元数据（fps, 总帧数）
        meta_cap = cv2.VideoCapture(video_path)
        if not meta_cap.isOpened():
            print(f"[Ringelmann] 无法打开视频: {video_path}")
            return None
        fps = meta_cap.get(cv2.CAP_PROP_FPS)
        if fps <= 0:
            fps = self.fps
        total_frames = int(meta_cap.get(cv2.CAP_PROP_FRAME_COUNT))
        meta_cap.release()

        half_duration_frames = int(duration_sec * fps / 2)
        start_frame = max(0, center_frame - half_duration_frames)
        end_frame = min(total_frames - 1, center_frame + half_duration_frames)
        frame_count = end_frame - start_frame + 1

        if frame_count <= 0:
            print("[Ringelmann] 无效的帧范围")
            return None

        cap = cv2.VideoCapture(video_path)
        cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)

        frames = []
        for _ in range(frame_count):
            ret, frame = cap.read()
            if not ret:
                break
            frames.append(frame)

        cap.release()

        if not frames:
            print("[Ringelmann] 未读取到任何帧")
            return None

        # 写入视频
        if output_dir:
            os.makedirs(output_dir, exist_ok=True)
            if output_name:
                output_path = os.path.join(output_dir, f"{output_name}.mp4")
            else:
                video_name = os.path.splitext(os.path.basename(video_path))[0]
                output_path = os.path.join(output_dir, f"clip_{video_name}_center{center_frame}.mp4")
        else:
            video_dir = os.path.dirname(video_path)
            if output_name:
                output_path = os.path.join(video_dir, f"{output_name}.mp4")
            else:
                video_name = os.path.splitext(os.path.basename(video_path))[0]
                output_path = os.path.join(video_dir, f"clip_{video_name}_center{center_frame}.mp4")

        h, w = frames[0].shape[:2]
        writer = None
        fourcc_codes = ['avc1', 'mp4v', 'h264', 'XVID']
        for fc in fourcc_codes:
            try:
                fourcc = cv2.VideoWriter_fourcc(*fc)
                writer = cv2.VideoWriter(output_path, fourcc, fps, (w, h))
                if writer.isOpened():
                    print(f"[Ringelmann] 片段视频编码: {fc}")
                    break
                else:
                    writer.release()
                    writer = None
            except Exception:
                continue

        if writer is None or not (hasattr(writer, 'isOpened') and writer.isOpened()):
            try:
                from utils.video_writer import create_video_writer
                writer = create_video_writer(output_path, fps, (w, h))
                print(f"[Ringelmann] 片段视频编码: FFmpeg(libx264)")
            except Exception as e:
                print(f"[Ringelmann] 无法创建视频片段文件: {e}")
                return None

        for frame in frames:
            writer.write(frame)

        writer.release()

        # 使用 ffmpeg 重新编码确保浏览器兼容 H.264
        if output_path and os.path.exists(output_path):
            temp_path = output_path + '.temp.mp4'
            _reencode_with_ffmpeg(output_path, temp_path)
            os.replace(temp_path, output_path)
            print(f"[Ringelmann] 片段视频已转换为 H.264: {output_path}")

        print(f"[Ringelmann] 视频片段已生成: {output_path} ({len(frames)} 帧)")
        return output_path

    def create_video_from_frames(self, frames_data, output_dir=None,
                                 output_name=None, center_frame=0,
                                 duration_sec=5, fps=25,
                                 playback_speed=0.75, select_all=False):
        """从检测到的黑烟帧图片合成证据/典型片段视频

        检测结果帧通常较少，直接按采集 fps 写入会过快。默认 0.75 倍速，
        并对离散帧展示帧率做上限（默认 5fps），使播放更清晰。

        Args:
            frames_data: 检测帧数据列表（含 image_path, frame_idx, targets）
            output_dir: 输出目录
            output_name: 输出文件名（不含扩展名）
            center_frame: 中心帧索引（select_all=False 时按时间窗筛选）
            duration_sec: 片段时长（秒），用于按源帧索引筛选窗口
            fps: 源视频/流帧率（用于窗口筛选；写入帧率另算）
            playback_speed: 播放倍速，默认 0.75（慢于实时）
            select_all: True 时使用全部有效检测帧（证据视频）

        Returns:
            str: 输出视频路径，失败返回 None
        """
        if not frames_data or len(frames_data) == 0:
            print("[Ringelmann] 无可用帧用于合成视频")
            return None

        src_fps = float(fps) if fps and fps > 0 else 25.0
        speed = float(playback_speed) if playback_speed and playback_speed > 0 else 1.0
        # 离散检测帧展示基线：不超过 5fps，再乘倍速 → 默认约 3.75fps
        display_base_fps = min(src_fps, 5.0)
        write_fps = max(1.0, display_base_fps * speed)

        if select_all:
            selected = [
                f for f in frames_data
                if f.get("image_path") and os.path.exists(f.get("image_path", ""))
            ]
            start_idx, end_idx = 0, 0
            if selected:
                idxs = [f.get("frame_idx", 0) for f in selected]
                start_idx, end_idx = min(idxs), max(idxs)
            print(f"[Ringelmann] 证据视频选帧: 全部有效帧 select_all=True")
        else:
            half_frames = int(duration_sec * src_fps / 2)
            start_idx = center_frame - half_frames
            end_idx = center_frame + half_frames

            selected = [
                f for f in frames_data
                if start_idx <= f.get("frame_idx", 0) <= end_idx
                and f.get("image_path") and os.path.exists(f.get("image_path", ""))
            ]

            # 如果筛选结果太少，放宽范围（但仍需有效image_path）
            if len(selected) < 3:
                selected = [
                    f for f in frames_data
                    if f.get("image_path") and os.path.exists(f.get("image_path", ""))
                ]

        # 按帧索引排序
        selected.sort(key=lambda f: f.get("frame_idx", 0))

        if len(selected) == 0:
            print("[Ringelmann] 无可用帧（所有帧均无有效image_path）")
            return None

        print(
            f"[Ringelmann] 选中 {len(selected)} 帧用于合成视频 "
            f"(center={center_frame}, range=[{start_idx},{end_idx}], "
            f"write_fps={write_fps:.2f}, speed={speed})"
        )

        # 读取帧图像（直接使用检测结果帧，已带红框标注，无需额外绘制）
        frames = []
        for fd in selected:
            img_path = fd.get("image_path", "")
            try:
                with open(img_path, "rb") as f:
                    img_buf = np.frombuffer(f.read(), dtype=np.uint8)
                img = cv2.imdecode(img_buf, cv2.IMREAD_COLOR)
                if img is not None and img.size > 0:
                    frames.append(img)
            except Exception as e:
                print(f"[Ringelmann] 读取帧失败 {img_path}: {e}")
                continue

        if not frames:
            print("[Ringelmann] 未读取到任何有效帧图像")
            return None

        print(f"[Ringelmann] 成功读取 {len(frames)} 帧图像")

        # 统一尺寸（使用第一帧的尺寸）
        h, w = frames[0].shape[:2]

        # 输出路径
        if output_dir:
            os.makedirs(output_dir, exist_ok=True)
            if output_name:
                output_path = os.path.join(output_dir, f"{output_name}.mp4")
            else:
                output_path = os.path.join(output_dir, "clip_from_frames.mp4")
        else:
            output_path = "clip_from_frames.mp4"

        # 创建视频写入器：优先 cv2，回退 FFmpeg libx264
        writer = None
        fourcc_codes = ['mp4v', 'avc1', 'h264', 'XVID']
        for fourcc_code in fourcc_codes:
            try:
                fourcc = cv2.VideoWriter_fourcc(*fourcc_code)
                writer = cv2.VideoWriter(output_path, fourcc, write_fps, (w, h))
                if writer.isOpened():
                    print(f"[Ringelmann] 视频写入器: {w}x{h}, 编码: {fourcc_code}, 帧率: {write_fps:.2f}")
                    break
                else:
                    writer.release()
                    writer = None
            except Exception:
                continue

        if writer is None or not (hasattr(writer, 'isOpened') and writer.isOpened()):
            try:
                from utils.video_writer import create_video_writer
                writer = create_video_writer(output_path, write_fps, (w, h))
                print(f"[Ringelmann] 视频写入器: {w}x{h}, 编码: FFmpeg(libx264), 帧率: {write_fps:.2f}")
            except Exception as e:
                print(f"[Ringelmann] 无法创建视频合成文件: {e}")
                return None

        for frame in frames:
            writer.write(frame)

        writer.release()

        # 使用 ffmpeg 重新编码确保浏览器兼容
        if output_path and os.path.exists(output_path):
            temp_path = output_path + '.temp.mp4'
            _reencode_with_ffmpeg(output_path, temp_path)
            os.replace(temp_path, output_path)
            print(f"[Ringelmann] 帧合成视频已转换为 H.264: {output_path}")

        file_size = os.path.getsize(output_path) if os.path.exists(output_path) else 0
        duration_est = len(frames) / write_fps if write_fps > 0 else 0
        print(
            f"[Ringelmann] 帧合成视频已生成: {output_path} "
            f"({len(frames)} 帧, ~{duration_est:.1f}s @ {write_fps:.2f}fps, {file_size} 字节)"
        )
        return output_path

    def get_statistics(self, frames_data):
        """计算检测统计信息

        Args:
            frames_data: 已计算林格曼等级的帧数据列表

        Returns:
            dict: 统计信息
        """
        all_levels = []
        frame_max_levels = []

        for frame_info in frames_data:
            frame_levels = []
            for target in frame_info.get("targets", []):
                level = target.get("ringelmann_level", 0.0)
                all_levels.append(level)
                frame_levels.append(level)

            if frame_levels:
                frame_max_levels.append(max(frame_levels))

        if not all_levels:
            return {
                "total_targets": 0,
                "total_frames": len(frames_data),
                "avg_level_float": 0.0,
                "avg_level_int": 0,
                "max_level_float": 0.0,
                "max_level_int": 0,
                "valid_target_count": 0,
                "smoke_total_seconds": 0.0,
                "max_level_duration": 0.0
            }

        fps = self.fps
        frame_gap = 1.0 / fps if fps > 0 else 0

        max_float_level = max(all_levels)
        avg_float_level = np.mean(all_levels)
        valid_count = sum(1 for lv in all_levels if lv > 0)
        total_smoke_sec = sum(frame_gap for lv in frame_max_levels if lv > 0)
        max_duration_sec = sum(frame_gap for lv in frame_max_levels if round(lv) >= round(max_float_level))

        return {
            "total_targets": len(all_levels),
            "total_frames": len(frames_data),
            "valid_target_count": valid_count,
            "avg_level_float": round(float(avg_float_level), 2),
            "avg_level_int": round(float(avg_float_level)),
            "max_level_float": round(float(max_float_level), 2),
            "max_level_int": round(float(max_float_level)),
            "smoke_total_seconds": round(total_smoke_sec, 2),
            "max_level_duration": round(max_duration_sec, 2),
            "fps": fps,
            "single_frame_interval_sec": round(frame_gap, 4)
        }
