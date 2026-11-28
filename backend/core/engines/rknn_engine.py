"""RKNN 推理引擎封装 - 黑烟检测系统

基于参考代码 rknn_video_infer.py 封装，提供：
- RKNN 模型加载到 3 个 NPU 核心
- 单帧推理 / 完整视频推理
- 强制使用真实 RKNN 推理模式
- 统一使用 640x480 分辨率进行输出（推理在 640x640 上进行，输出前 resize 到 640x480）
"""
import os
import sys
import cv2
import json
import time
import base64
import numpy as np

from utils.ffmpeg_utils import reencode_h264
from config import load_model_config

# 抑制 rknnlite C 层每帧「need NHWC」stderr 刷屏（根因仍应走 NHWC 输入）
_RKNN_SPAM_MARKERS = (
    "need NHWC data format",
    "data format and data buffer will be changed to NHWC",
)
_stderr_filter_installed = False
_nhwc_spam_suppressed = 0


class _RknnSpamFilteredStderr:
    """过滤 RKNN toolkit 重复格式警告，其它输出原样透传。"""

    def __init__(self, real):
        self._real = real
        self._buf = ""

    def write(self, s):
        global _nhwc_spam_suppressed
        if not isinstance(s, str):
            try:
                s = s.decode("utf-8", errors="replace")
            except Exception:
                s = str(s)
        if not s:
            return 0
        self._buf += s
        out_len = 0
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            if any(m in line for m in _RKNN_SPAM_MARKERS):
                _nhwc_spam_suppressed += 1
                if _nhwc_spam_suppressed == 1:
                    tip = (
                        "[RKNN] 已抑制 NHWC/NCHW 格式刷屏警告"
                        "（请确认模型 json 的 input_layout=nhwc；后续同类省略）\n"
                    )
                    out_len += self._real.write(tip)
                continue
            out_len += self._real.write(line + "\n")
        return out_len

    def flush(self):
        if self._buf:
            line = self._buf
            self._buf = ""
            if not any(m in line for m in _RKNN_SPAM_MARKERS):
                self._real.write(line)
        self._real.flush()

    def fileno(self):
        return self._real.fileno()

    def isatty(self):
        return bool(getattr(self._real, "isatty", lambda: False)())

    def __getattr__(self, name):
        return getattr(self._real, name)


def _install_rknn_stderr_filter():
    global _stderr_filter_installed
    if _stderr_filter_installed:
        return
    try:
        if not isinstance(sys.stderr, _RknnSpamFilteredStderr):
            sys.stderr = _RknnSpamFilteredStderr(sys.stderr)
        _stderr_filter_installed = True
    except Exception:
        pass


def _reencode_with_ffmpeg(input_path, output_path, crf=23):
    """使用 ffmpeg 重新编码视频为 H.264 确保浏览器兼容

    Args:
        input_path: 原始视频路径
        output_path: 输出视频路径
        crf: 画质参数 (0=无损, 51=最差, 默认23)

    """
    # 修复：FFmpeg 失败直接抛出明确异常，禁止静默使用不兼容编码。
    reencode_h264(input_path, output_path, crf=crf)
    print(f"[FFmpeg] 视频重新编码成功: {output_path}")

# 强制使用 rknnlite (RK3588)
try:
    from rknnlite.api import RKNNLite as RKNN
    RKNN_AVAILABLE = True
    RKNN_BACKEND = 'rknnlite'
except ImportError:
    try:
        from rknn.api import RKNN
        RKNN_AVAILABLE = True
        RKNN_BACKEND = 'rknn'
    except ImportError:
        RKNN = None
        RKNN_AVAILABLE = False
        RKNN_BACKEND = 'none'

# 统一输出分辨率 - 640x480（推理在 640x640 上进行，输出前 resize）
INPUT_SIZE = 640
OUTPUT_WIDTH = 640
OUTPUT_HEIGHT = 480

# 默认阈值
DEFAULT_CONF_THRESH = 0.3
DEFAULT_NMS_THRESH = 0.45

# 中文字体路径（__file__ = core/engines/xxx.py → backend = 上三级）
_BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
FONT_PATHS = [
    os.path.join(_BACKEND_DIR, "conf", "SIMHEI.TTF"),
    os.path.join(_BACKEND_DIR, "SIMHEI.TTF"),
    os.path.join(_BACKEND_DIR, "fonts", "SIMHEI.TTF"),
    os.path.join(os.path.dirname(__file__), "SIMHEI.TTF"),
    "SIMHEI.TTF",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/wqy-microhei/wqy-microhei.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/google-droid/DroidSansFallback.ttf",
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
]

try:
    from PIL import Image, ImageDraw, ImageFont
    PIL_AVAILABLE = True
except Exception:
    PIL_AVAILABLE = False


def get_chinese_font(size=24):
    """加载中文字体"""
    for font_path in FONT_PATHS:
        if os.path.exists(font_path):
            try:
                return ImageFont.truetype(font_path, size)
            except Exception:
                pass
    try:
        return ImageFont.load_default()
    except Exception:
        return None


def draw_chinese_text(img, text, position, font_size=24, color=(255, 255, 255), bg_color=(0, 0, 255)):
    """在图像上绘制中文文本

    注意：输入的 color 和 bg_color 为 BGR 格式（OpenCV格式），
    内部使用 PIL 时需转换为 RGB 格式。
    """
    if not PIL_AVAILABLE:
        cv2.putText(img, text, position, cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)
        return img

    img_pil = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    draw = ImageDraw.Draw(img_pil)
    font = get_chinese_font(font_size)

    # BGR -> RGB 转换（PIL 使用 RGB）
    rgb_color = (color[2], color[1], color[0])
    rgb_bg_color = (bg_color[2], bg_color[1], bg_color[0])

    if font:
        bbox = draw.textbbox((0, 0), text, font=font)
        text_width = bbox[2] - bbox[0]
        text_height = bbox[3] - bbox[1]
    else:
        text_width = len(text) * font_size
        text_height = font_size

    x, y = position
    draw.rectangle([x, y, x + text_width, y + text_height], fill=rgb_bg_color)

    if font:
        draw.text((x, y), text, font=font, fill=rgb_color)
    else:
        draw.text((x, y), text, fill=rgb_color)

    return cv2.cvtColor(np.array(img_pil), cv2.COLOR_RGB2BGR)


def letterbox(img, new_shape=640):
    """将图像等比例缩放并填充至目标尺寸

    Returns:
        padded: 填充后的图像 (new_shape x new_shape x 3) BGR格式
        scale: 缩放比例
        dx: x方向填充偏移（左）
        dy: y方向填充偏移（上）
        nw: 缩放后图像宽度
        nh: 缩放后图像高度
    """
    h, w = img.shape[:2]
    scale = min(new_shape / h, new_shape / w)
    nh, nw = int(h * scale), int(w * scale)
    resized = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
    # 保持BGR格式，不转RGB
    padded = np.zeros((new_shape, new_shape, 3), dtype=np.uint8)
    padded.fill(128)  # 灰色填充
    dx, dy = (new_shape - nw) // 2, (new_shape - nh) // 2
    padded[dy:dy + nh, dx:dx + nw] = resized
    return padded, scale, dx, dy, nw, nh


def crop_letterbox(img, dx, dy, nw, nh):
    """裁掉 letterbox 的灰色填充区域，只保留实际画面内容
    
    Args:
        img: letterbox 后的图像（new_shape x new_shape）
        dx: x方向左填充量
        dy: y方向上填充量
        nw: 缩放后图像宽度
        nh: 缩放后图像高度
    
    Returns:
        cropped: 裁剪后的图像（nh x nw）
    """
    return img[dy:dy + nh, dx:dx + nw].copy()


def calculate_iou(box1, box2):
    """计算两个框的 IoU"""
    x1_1, y1_1, x2_1, y2_1 = box1
    x1_2, y1_2, x2_2, y2_2 = box2

    inter_x1 = max(x1_1, x1_2)
    inter_y1 = max(y1_1, y1_2)
    inter_x2 = min(x2_1, x2_2)
    inter_y2 = min(y2_1, y2_2)

    inter_area = max(0, inter_x2 - inter_x1) * max(0, inter_y2 - inter_y1)
    area1 = (x2_1 - x1_1) * (y2_1 - y1_1)
    area2 = (x2_2 - x1_2) * (y2_2 - y1_2)
    union_area = area1 + area2 - inter_area

    if union_area == 0:
        return 0.0
    return inter_area / union_area


def merge_overlapping_boxes(boxes, scores, iou_threshold=0.2, class_ids=None):
    """合并重叠度高于阈值的检测框

    如果提供 class_ids，只合并同一类别的框，保持多类别语义正确。
    返回值与输入一致：有 class_ids 时返回三元组，无则返回二元组。
    """
    if len(boxes) <= 1:
        if class_ids is not None:
            return boxes, scores, class_ids
        return boxes, scores

    merged_boxes = []
    merged_scores = []
    merged_class_ids = [] if class_ids is not None else None
    visited = [False] * len(boxes)

    for i in range(len(boxes)):
        if visited[i]:
            continue

        current_box = list(boxes[i])
        current_scores = [scores[i]]
        current_cls = class_ids[i] if class_ids is not None else None
        visited[i] = True

        for j in range(i + 1, len(boxes)):
            if visited[j]:
                continue
            # 多类别模型：不同类别不合并
            if class_ids is not None and class_ids[j] != current_cls:
                continue

            iou = calculate_iou(current_box, boxes[j])
            if iou >= iou_threshold:
                current_box[0] = min(current_box[0], boxes[j][0])
                current_box[1] = min(current_box[1], boxes[j][1])
                current_box[2] = max(current_box[2], boxes[j][2])
                current_box[3] = max(current_box[3], boxes[j][3])
                current_scores.append(scores[j])
                visited[j] = True

        merged_boxes.append(current_box)
        merged_scores.append(sum(current_scores) / len(current_scores))
        if merged_class_ids is not None:
            merged_class_ids.append(current_cls)

    if merged_class_ids is not None:
        return merged_boxes, merged_scores, merged_class_ids
    return merged_boxes, merged_scores


def hex_to_bgr(hex_color):
    """将 #RRGGBB 转为 BGR 元组"""
    if not hex_color:
        return (0, 0, 255)
    hex_color = hex_color.lstrip('#')
    if len(hex_color) == 6:
        r, g, b = int(hex_color[0:2], 16), int(hex_color[2:4], 16), int(hex_color[4:6], 16)
        return (b, g, r)
    return (0, 0, 255)


def format_detection_label(confidence, label_name="黑烟"):
    """统一检测框标签文案：黑烟（置信度）"""
    name = (label_name or "黑烟").strip()
    if name.lower() in ("black_smoke", "smoke"):
        name = "黑烟"
    try:
        conf = float(confidence)
    except (TypeError, ValueError):
        conf = 0.0
    return f"{name}（{conf:.2f}）"


def draw_boxes_640(frame_640, boxes_640, scores, class_name="黑烟",
                   box_color=(0, 0, 255), text_color=(255, 255, 255),
                   bg_color=(0, 0, 255), line_width=2):
    """在图像上绘制检测框（红线 +「黑烟（置信度）」标签）"""
    frame = frame_640.copy()
    h, w = frame.shape[:2]

    # 全部检测路径统一红框
    box_color = (0, 0, 255)
    bg_color = (0, 0, 255)

    scale_factor = max(w, h) / 640.0
    lw = max(2, int(line_width * scale_factor))
    font_size = max(16, int(24 * scale_factor))
    padding = max(2, int(4 * scale_factor))

    rgb_text = (text_color[2], text_color[1], text_color[0])
    rgb_bg = (bg_color[2], bg_color[1], bg_color[0])

    for (x1, y1, x2, y2), conf in zip(boxes_640, scores):
        x1 = max(0, min(int(x1), w - 1))
        y1 = max(0, min(int(y1), h - 1))
        x2 = max(0, min(int(x2), w - 1))
        y2 = max(0, min(int(y2), h - 1))

        if x2 <= x1 or y2 <= y1:
            continue

        cv2.rectangle(frame, (x1, y1), (x2, y2), box_color, lw)
        label = format_detection_label(conf, class_name)

        if PIL_AVAILABLE and get_chinese_font(font_size):
            font = get_chinese_font(font_size)
            img_pil = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            draw = ImageDraw.Draw(img_pil)
            bbox = draw.textbbox((0, 0), label, font=font)
            text_w = bbox[2] - bbox[0] + padding * 2
            text_h = bbox[3] - bbox[1] + padding * 2

            label_x = x1
            label_y = max(0, y1 - text_h - 2)
            if label_x + text_w > w:
                label_x = max(0, w - text_w)

            draw.rectangle([(label_x, label_y), (label_x + text_w, label_y + text_h)],
                           fill=rgb_bg)
            draw.text((label_x + padding, label_y + padding), label, font=font,
                      fill=rgb_text)
            frame = cv2.cvtColor(np.array(img_pil), cv2.COLOR_RGB2BGR)
        else:
            label_y_pos = max(0, y1 - 8)
            cv2.putText(frame, label, (x1, label_y_pos),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, box_color, 2)
    return frame


def _auto_detect_output_format(raw_shape_tuple, num_classes):
    """根据推理输出 shape 与 num_classes 推断 raw / nmsed 格式

    - nmsed (YOLO26 end2end): [1, K, 6]  — 6列 = x1y1x2y2 + score + cls_id
    - raw    (YOLOv8/v11):   [1, 4+nc, 8400]
    """
    s = tuple(int(x) for x in raw_shape_tuple if isinstance(x, int))
    if len(s) == 3 and s[0] == 1 and (s[2] == 6 or s[1] == 6):
        return "nmsed"
    if len(s) == 3 and s[0] == 1 and (s[1] == 4 + num_classes or s[2] == 4 + num_classes):
        return "raw"
    if len(s) >= 2:
        last = s[-1]
        mid = s[-2]
        if last == 6 or mid == 6:
            return "nmsed"
        if abs(last - (4 + num_classes)) <= 5 or abs(mid - (4 + num_classes)) <= 5:
            return "raw"
    return "raw"


class RKNNInferenceEngine:
    """RKNN 推理引擎 - 强制使用真实 RKNN 推理

    所有推理和绘制都在 640x640 分辨率下进行，确保坐标一致性。
    """

    def __init__(
        self,
        model_path,
        conf_thresh=None,
        nms_thresh=None,
        model_config=None,
        core_ids=None,
        load_mode=None,
        npu_role="default",
    ):
        """初始化推理引擎

        Args:
            model_path: RKNN 模型文件路径
            conf_thresh: 置信度阈值（None 时从模型配置或默认值读取）
            nms_thresh: NMS IoU 阈值（None 时从模型配置或默认值读取）
            model_config: 模型配置字典（可选，不传则自动从同名 JSON 加载）
            core_ids: 使用的 NPU 核编号列表，如 [0] 或 [0,1]
            load_mode: auto|single|multi，默认读 config.RKNN_LOAD_MODE
            npu_role: 业务角色，用于解析默认核（smoke_camera / smoke_video）

        Raises:
            RuntimeError: RKNN 不可用时抛出
            FileNotFoundError: 模型文件不存在时抛出
        """
        self.model_path = model_path
        self._rknn_list = []
        self._active_capture = None
        self._active_writer = None
        self._infer_core_cursor = 0
        self.npu_role = npu_role or "default"

        try:
            from services.compute_affinity import resolve_npu_core_ids, resolve_rknn_load_mode
            resolved = resolve_rknn_load_mode()
            self.load_mode = (load_mode or resolved or "single").strip().lower()
            # 核解析必须用「实际 load_mode」，避免 Engine 日志写 auto 而 runtime 却 single
            self.core_ids = (
                list(core_ids)
                if core_ids is not None
                else resolve_npu_core_ids(self.npu_role, load_mode=self.load_mode)
            )
        except Exception:
            self.load_mode = (load_mode or "single").strip().lower()
            self.core_ids = list(core_ids) if core_ids is not None else [0]

        if not RKNN_AVAILABLE:
            raise RuntimeError(
                "RKNN 不可用！请确认:\n"
                "1. 在 RK3588 设备上运行\n"
                "2. 已安装 rknnlite 库: pip install rknnlite\n"
                "3. 或者安装 rknn 库: pip install rknn-toolkit-lite2\n"
                f"当前后端: {RKNN_BACKEND}"
            )

        if not model_path or not os.path.exists(model_path):
            raise FileNotFoundError(
                f"模型文件不存在: {model_path}\n"
                "请确认:\n"
                "1. 模型文件已放置在 models/ 目录下\n"
                "2. 配置中的模型文件名与实际文件匹配\n"
                "3. 可以通过环境变量 MODEL_DIR 指定模型目录"
            )

        # ---- 加载模型配置（自动查找同名 .json）----
        self.model_config = model_config
        if not self.model_config:
            self.model_config = load_model_config(model_path) or {}

        cfg = self.model_config
        self.num_classes = cfg.get('num_classes', 1)
        self.class_names = cfg.get('class_names', {0: 'black_smoke'})
        self.output_format = cfg.get('output_format', 'auto')
        self.imgsz = cfg.get('imgsz', INPUT_SIZE)
        self.color_space = cfg.get('color_space', 'rgb')
        # 默认 NHWC + 归一化到0-1，匹配 RKNN 模型原生输入格式
        self.normalize = cfg.get('normalize', [0.0, 1.0 / 255.0])
        self.input_layout = str(cfg.get('input_layout', 'nhwc') or 'nhwc').strip().lower()
        self.max_det = cfg.get('max_det', 300)
        self.yolo_version = cfg.get('version', 'auto')
        self._layout_forced = False

        # FLOAT YOLO26 板上实测要 NHWC；误标 nchw 会每帧 C 库 stderr 刷屏
        model_base = os.path.basename(model_path or "").upper()
        if self.input_layout == "nchw" and "FLOAT" in model_base:
            print(
                "[RKNN] 配置 input_layout=nchw 与板上 FLOAT .rknn 运行时不符，"
                "已强制改为 nhwc（避免 need NHWC 刷屏）"
            )
            self.input_layout = "nhwc"
            self._layout_forced = True

        # conf/nms：显式参数 > 模型配置 > 默认值
        self.conf_thresh = conf_thresh if conf_thresh is not None else cfg.get('conf_thresh', 0.3)
        self.nms_thresh = nms_thresh if nms_thresh is not None else cfg.get('nms_thresh', 0.45)

        if cfg:
            print(f"[RKNN] 模型配置: {cfg.get('_config_file', '(内置默认)')}")
            print(f"[RKNN] 版本={self.yolo_version} 类别数={self.num_classes} "
                  f"输出格式={self.output_format} 输入尺寸={self.imgsz} "
                  f"布局={self.input_layout} 色彩空间={self.color_space}")
            if self.class_names:
                names_preview = dict(list(self.class_names.items())[:10])
                print(f"[RKNN] 类别名: {names_preview}"
                      f"{' ...(截断)' if len(self.class_names) > 10 else ''}")
        else:
            print(f"[RKNN] 未找到模型配置文件，使用默认参数(单类/640/nhwc/归一化)")

        _install_rknn_stderr_filter()
        self._init_rknn()

    def _core_mask_map(self):
        """核编号 -> rknnlite core_mask 常量。"""
        return {
            0: getattr(RKNN, "NPU_CORE_0", 1),
            1: getattr(RKNN, "NPU_CORE_1", 2),
            2: getattr(RKNN, "NPU_CORE_2", 4),
        }

    def _auto_multi_core_mask(self):
        """三核联合 mask（若运行库支持）。"""
        return getattr(RKNN, "NPU_CORE_0_1_2", None)

    def _load_one_runtime(self, core_mask, label):
        rknn = RKNN()
        if rknn.load_rknn(self.model_path) != 0:
            rknn.release()
            raise RuntimeError(f"{label}: load_rknn 失败")
        if rknn.init_runtime(core_mask=core_mask) != 0:
            rknn.release()
            raise RuntimeError(f"{label}: init_runtime 失败")
        self._rknn_list.append(rknn)
        print(f"[RKNN] {label} 加载成功 (mask={core_mask})")

    def _init_rknn(self):
        """按算力策略加载 NPU（默认 auto：单实例绑三核，省内存且真正吃到 NPU）。"""
        print(f"[RKNN] 正在加载模型: {self.model_path}")
        print(f"[RKNN] 后端: {RKNN_BACKEND}, mode={self.load_mode}, role={self.npu_role}, cores={self.core_ids}")

        errors = []
        mode = self.load_mode

        # auto：优先单 runtime + NPU_CORE_0_1_2
        if mode == "auto":
            multi = self._auto_multi_core_mask()
            if multi is not None:
                try:
                    self._load_one_runtime(multi, "NPU_AUTO(0+1+2)")
                    print("[RKNN] 使用 auto 三核调度（单份模型）")
                    return
                except Exception as exc:
                    errors.append(str(exc))
                    print(f"[RKNN] auto 三核失败，回退单核: {exc}")
            mode = "single"

        mask_map = self._core_mask_map()
        if mode == "multi":
            target_cores = self.core_ids or [0]
        else:
            target_cores = (self.core_ids or [0])[:1]

        for cid in target_cores:
            mask = mask_map.get(int(cid))
            if mask is None:
                errors.append(f"未知核编号: {cid}")
                continue
            try:
                self._load_one_runtime(mask, f"NPU_CORE_{cid}")
            except Exception as exc:
                errors.append(str(exc))

        if not self._rknn_list:
            error_msg = "[RKNN] 所有 NPU 核心加载失败！\n"
            error_msg += "错误详情:\n"
            for err in errors:
                error_msg += f"  - {err}\n"
            error_msg += "\n请检查:\n"
            error_msg += "1. 模型文件是否为 RK3588 平台编译的 .rknn 文件\n"
            error_msg += "2. RKNN 运行库版本是否匹配\n"
            error_msg += "3. 设备 NPU 是否正常"
            raise RuntimeError(error_msg)

        print(f"[RKNN] 成功加载 {len(self._rknn_list)} 个 runtime，cores={target_cores}")

    def next_core_idx(self):
        """多 runtime 时轮询；单 runtime 恒为 0。"""
        n = len(self._rknn_list) or 1
        idx = self._infer_core_cursor % n
        self._infer_core_cursor = (self._infer_core_cursor + 1) % n
        return idx

    def _prepare_input(self, frame):
        """根据模型配置准备输入张量

        处理颜色空间、归一化、布局转换，返回 (input_tensor, data_format_kwargs)。
        无配置时保持旧引擎行为：NHWC + 0-255 + RGB。
        """
        # 颜色空间
        if self.color_space.lower() == 'rgb':
            img = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        else:
            img = frame

        img = img.astype(np.float32)

        # 归一化（无配置时不归一化，保持向后兼容）
        if self.normalize is not None:
            mean, std = float(self.normalize[0]), float(self.normalize[1])
            img = (img - mean) * std

        # 布局以模型 json 的 input_layout 为准。
        # 本仓库 FLOAT YOLO26 .rknn 运行时需要 NHWC；若误标 nchw，RKNN 会每帧告警并内部转 NHWC。
        df_kwargs = {}
        layout = (self.input_layout or "nhwc").lower()
        if layout == "nchw":
            img = img.transpose(2, 0, 1)  # HWC -> CHW
            img = np.ascontiguousarray(np.expand_dims(img, axis=0))  # (1, 3, H, W)
            df_kwargs["data_format"] = "nchw"
        else:
            img = np.ascontiguousarray(np.expand_dims(img, axis=0))  # (1, H, W, 3)
            df_kwargs["data_format"] = "nhwc"


        return img, df_kwargs

    def _postprocess_raw(self, output):
        """后处理 raw 格式输出（YOLOv8 / YOLOv11）

        输出 shape: [1, 4+nc, 8400] 或 [4+nc, 8400] 或 [8400, 4+nc]
        返回 imgsz 坐标系的 (boxes, scores, class_ids)
        """
        arr = np.asarray(output)

        # 去 batch 维
        if arr.ndim == 3 and arr.shape[0] == 1:
            arr = arr[0]
        if arr.ndim != 2:
            return [], [], []

        rows, cols = arr.shape
        expected_feat = 4 + self.num_classes

        # 判断方向并转置为 [N, 4+nc]
        if rows == expected_feat and cols > rows:
            pred = arr.T
        elif cols == expected_feat and rows > cols:
            pred = arr
        else:
            # 启发式：哪个维度更接近 4+nc
            if abs(rows - expected_feat) <= abs(cols - expected_feat):
                pred = arr.T
            else:
                pred = arr

        box_xywh = pred[:, :4]
        cls_scores = pred[:, 4:]

        # 自适应类别维度
        actual_nc = cls_scores.shape[1]
        if actual_nc != self.num_classes:
            if actual_nc < self.num_classes:
                self.num_classes = actual_nc
            else:
                cls_scores = cls_scores[:, :self.num_classes]

        cls_ids = cls_scores.argmax(axis=1)
        cls_confs = cls_scores.max(axis=1)
        conf_mask = cls_confs >= self.conf_thresh
        if not np.any(conf_mask):
            return [], [], []

        xywh = box_xywh[conf_mask]
        confs = cls_confs[conf_mask].astype(np.float32)
        ids = cls_ids[conf_mask].astype(int)

        cx, cy, bw, bh = xywh[:, 0], xywh[:, 1], xywh[:, 2], xywh[:, 3]
        x1 = cx - bw / 2.0
        y1 = cy - bh / 2.0
        x2 = cx + bw / 2.0
        y2 = cy + bh / 2.0

        sz = self.imgsz
        x1 = np.clip(x1, 0, sz - 1)
        y1 = np.clip(y1, 0, sz - 1)
        x2 = np.clip(x2, 0, sz - 1)
        y2 = np.clip(y2, 0, sz - 1)

        valid = (x2 - x1) > 2
        valid &= (y2 - y1) > 2
        if not np.any(valid):
            return [], [], []

        x1, y1, x2, y2 = x1[valid], y1[valid], x2[valid], y2[valid]
        confs, ids = confs[valid], ids[valid]

        # NMS
        nms_boxes = np.stack([x1, y1, x2 - x1, y2 - y1], axis=1).astype(np.float32).tolist()
        indices = cv2.dnn.NMSBoxes(nms_boxes, confs.tolist(), self.conf_thresh, self.nms_thresh)
        if len(indices) == 0:
            return [], [], []
        indices = np.asarray(indices).flatten()

        if len(indices) > self.max_det:
            order = np.argsort(confs[indices])[::-1][:self.max_det]
            indices = indices[order]

        boxes = np.stack([x1[indices].astype(int), y1[indices].astype(int),
                          x2[indices].astype(int), y2[indices].astype(int)], axis=1)
        return boxes.tolist(), confs[indices].tolist(), ids[indices].tolist()

    def _postprocess_nmsed(self, output):
        """后处理 nmsed 格式输出（YOLO26 end2end）

        输出 shape: [1, K, 6] 或 [K, 6] 或 [6, K]
        6列 = [x1, y1, x2, y2, score, class_id]（已 NMS + 已排序）
        返回 imgsz 坐标系的 (boxes, scores, class_ids)
        """
        arr = np.asarray(output).astype(np.float64, copy=False)

        if arr.ndim == 3 and arr.shape[0] == 1:
            arr = arr[0]

        rows, cols = arr.shape
        if cols == 6:
            pass
        elif rows == 6:
            arr = arr.T
        else:
            if abs(cols - 6) <= abs(rows - 6) and cols in range(4, 10):
                pass
            elif rows in range(4, 10):
                arr = arr.T
            else:
                return [], [], []

        x1, y1 = arr[:, 0], arr[:, 1]
        x2, y2 = arr[:, 2], arr[:, 3]
        scores, cls_ids = arr[:, 4], arr[:, 5]

        # 检测最后两列是否被交换（score列像class_id整数）
        is_int_like = np.allclose(scores, np.round(scores), atol=1e-3)
        if is_int_like and scores.max() < max(32, self.num_classes * 2):
            cls_ids, scores = arr[:, 4], arr[:, 5]

        mask = np.isfinite(scores) & (scores >= self.conf_thresh)
        mask &= (x2 - x1) > 1.0
        mask &= (y2 - y1) > 1.0
        mask &= (cls_ids >= 0) & (cls_ids < max(1, self.num_classes) + 128)
        if not np.any(mask):
            return [], [], []

        x1, y1, x2, y2 = x1[mask], y1[mask], x2[mask], y2[mask]
        scores = scores[mask].astype(np.float32)
        cls_ids = np.rint(cls_ids[mask]).astype(np.int64)

        sz = self.imgsz
        x1 = np.clip(x1, 0, sz - 1)
        y1 = np.clip(y1, 0, sz - 1)
        x2 = np.clip(x2, 0, sz - 1)
        y2 = np.clip(y2, 0, sz - 1)

        valid = (x2 - x1) > 2
        valid &= (y2 - y1) > 2
        if not np.any(valid):
            return [], [], []

        x1, y1, x2, y2 = x1[valid], y1[valid], x2[valid], y2[valid]
        scores, cls_ids = scores[valid], cls_ids[valid]

        order = np.argsort(scores)[::-1][:self.max_det]
        boxes = np.stack([x1[order].astype(int), y1[order].astype(int),
                          x2[order].astype(int), y2[order].astype(int)], axis=1)
        return boxes.tolist(), scores[order].tolist(), cls_ids[order].tolist()

    def _postprocess(self, output):
        """统一后处理入口，根据 output_format 自动分派"""
        fmt = self.output_format
        if fmt == 'auto':
            fmt = _auto_detect_output_format(np.asarray(output).shape, self.num_classes)

        if fmt == 'nmsed':
            return self._postprocess_nmsed(output)
        return self._postprocess_raw(output)

    def infer_frame(self, frame, core_idx=0):
        """对单帧进行 RKNN 推理（任意分辨率输入）

        内部 letterbox 到 self.imgsz，推理后坐标映射回原始帧坐标系。

        Returns:
            boxes: [[x1,y1,x2,y2], ...] 原始帧坐标系
            scores: [float, ...]
            class_ids: [int, ...]
        """
        if not self._rknn_list:
            raise RuntimeError("无可用的 RKNN 推理核心")

        try:
            input_img, scale, dx, dy, nw, nh = letterbox(frame, self.imgsz)
            input_tensor, df_kwargs = self._prepare_input(input_img)

            rknn = self._rknn_list[core_idx % len(self._rknn_list)]
            outputs = rknn.inference(inputs=[input_tensor], **df_kwargs)
            del input_tensor
            if not outputs:
                return [], [], []

            boxes, scores, class_ids = self._postprocess(outputs[0])
            if not boxes:
                return [], [], []

            h_img, w_img = frame.shape[:2]
            mapped_boxes, mapped_scores, mapped_ids = [], [], []
            for box, score, cid in zip(boxes, scores, class_ids):
                x1, y1, x2, y2 = box
                mx1 = int((x1 - dx) / scale)
                my1 = int((y1 - dy) / scale)
                mx2 = int((x2 - dx) / scale)
                my2 = int((y2 - dy) / scale)
                mx1 = max(0, min(mx1, w_img - 1))
                my1 = max(0, min(my1, h_img - 1))
                mx2 = max(0, min(mx2, w_img - 1))
                my2 = max(0, min(my2, h_img - 1))
                if mx2 > mx1 and my2 > my1:
                    mapped_boxes.append([mx1, my1, mx2, my2])
                    mapped_scores.append(score)
                    mapped_ids.append(cid)

            return mapped_boxes, mapped_scores, mapped_ids

        except Exception as e:
            print(f"[RKNN] 推理异常: {e}")
            return [], [], []

    def infer_frame_640(self, frame_640, core_idx=0):
        """在 imgsz×imgsz 帧上进行推理，返回 imgsz 坐标系的框

        Returns:
            boxes: imgsz坐标系下的框 [[x1,y1,x2,y2], ...]
            scores: 置信度 [float, ...]
            class_ids: 类别ID [int, ...]
        """
        if not self._rknn_list:
            raise RuntimeError("无可用的 RKNN 推理核心")

        try:
            if frame_640 is None or frame_640.size == 0:
                return [], [], []

            sz = self.imgsz
            if frame_640.shape[:2] != (sz, sz):
                h, w = frame_640.shape[:2]
                if h <= 0 or w <= 0:
                    return [], [], []
                frame_640 = cv2.resize(frame_640, (sz, sz))

            if frame_640.dtype != np.uint8:
                frame_640 = frame_640.astype(np.uint8)

            input_tensor, df_kwargs = self._prepare_input(frame_640)

            rknn = self._rknn_list[core_idx % len(self._rknn_list)]
            outputs = rknn.inference(inputs=[input_tensor], **df_kwargs)
            del input_tensor
            if not outputs:
                return [], [], []

            return self._postprocess(outputs[0])

        except Exception as e:
            print(f"[RKNN] 推理异常: {e}")
            return [], [], []

    def infer_video(self, video_path, output_dir, progress_callback=None,
                    frame_callback=None, draw_config=None, start_frame=0,
                    detect_fps=None, on_every_frame=None):
        """完整视频 RKNN 推理（统一 640x640 分辨率）

        Args:
            video_path: 视频文件路径
            output_dir: 输出目录
            progress_callback: 进度回调 callback(percent, frame_idx, total_frames)
            frame_callback: 帧检测回调 callback(frame_idx, image_url, boxes, scores)
            draw_config: 绘制配置字典，包含 box_color, label_name, label_text_color, label_bg_color, box_line_width
            start_frame: 从第几帧开始检测（0 = 从头开始）
            detect_fps: 检测帧率（每秒检测的帧数），None则使用视频原始帧率
            on_every_frames: 每帧回调（用于切片录制） callback(frame, frame_idx)

        Yields:
            dict: 包含进度信息的字典
        """
        # 解析绘制配置
        if draw_config is not None and isinstance(draw_config, dict) and len(draw_config) > 0:
            box_color = hex_to_bgr(draw_config.get('box_color', '#FF0000'))
            class_name = draw_config.get('label_name', '黑烟')
            text_color = hex_to_bgr(draw_config.get('label_text_color', '#FFFFFF'))
            bg_color = hex_to_bgr(draw_config.get('label_bg_color', '#FF0000'))
            line_width = int(draw_config.get('box_line_width', 2))
        else:
            box_color = (0, 0, 255)
            class_name = '黑烟'
            text_color = (255, 255, 255)
            bg_color = (0, 0, 255)
            line_width = 2
        video_name = os.path.basename(video_path)
        output_path = os.path.join(output_dir, f"result_640_{video_name}")

        # 带重试的视频打开（防止文件被占用）
        cap = None
        max_retries = 3

        for attempt in range(max_retries):
            cap = cv2.VideoCapture(video_path)
            if cap.isOpened():
                break
            print(f"[RKNN] 视频打开重试 {attempt + 1}/{max_retries}: {video_path}")
            if cap:
                cap.release()
                cap = None
            import time as _time
            _time.sleep(0.5)

        if cap is None or not cap.isOpened():
            print(f"[RKNN] 无法打开视频: {video_path}")
            yield {"error": f"无法打开视频: {video_path}"}
            return
        self._active_capture = cap

        fps = cap.get(cv2.CAP_PROP_FPS)
        raw_width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        raw_height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

        if fps <= 0:
            fps = 25.0
        if total_frames <= 0:
            total_frames = 100
        if raw_width <= 0 or raw_height <= 0:
            raw_width, raw_height = 640, 480

        print(f"[RKNN] 视频: {video_name}, 原始分辨率: {raw_width}x{raw_height}, FPS: {fps}, 总帧: {total_frames}")

        os.makedirs(output_dir, exist_ok=True)
        detected_images_dir = os.path.join(output_dir, "detected_images")
        os.makedirs(detected_images_dir, exist_ok=True)
        clean_frames_dir = os.path.join(output_dir, "clean_frames")
        os.makedirs(clean_frames_dir, exist_ok=True)

        # 统一使用 640x480 输出 - 优先 cv2，回退 FFmpeg libx264
        out = None
        fourcc_codes = ['mp4v', 'avc1', 'h264', 'XVID']
        for fourcc_code in fourcc_codes:
            try:
                fourcc = cv2.VideoWriter_fourcc(*fourcc_code)
                out = cv2.VideoWriter(output_path, fourcc, fps, (OUTPUT_WIDTH, OUTPUT_HEIGHT))
                if out.isOpened():
                    self._active_writer = out
                    print(f"[RKNN] 视频输出: {OUTPUT_WIDTH}x{OUTPUT_HEIGHT}, 编码: {fourcc_code}")
                    break
                else:
                    out.release()
                    out = None
            except Exception:
                continue
        if not out or not (hasattr(out, 'isOpened') and out.isOpened()):
            print("[RKNN] 使用 FFmpeg 编码 (libx264)")
            try:
                from utils.video_writer import create_video_writer
                out = create_video_writer(output_path, fps, (OUTPUT_WIDTH, OUTPUT_HEIGHT))
                self._active_writer = out
                print(f"[RKNN] 视频输出: {OUTPUT_WIDTH}x{OUTPUT_HEIGHT}, 编码: FFmpeg(libx264)")
            except Exception as e:
                print(f"[RKNN] 无法创建视频输出文件: {e}")
                out = None

        frame_idx = 0
        core_idx = 0
        smoke_frame_count = 0
        detections = []
        effective_total = max(1, total_frames - start_frame)

        # 计算帧跳过间隔（根据检测帧率）
        skip_interval = 1
        output_fps = fps
        if detect_fps is not None and detect_fps > 0 and detect_fps < fps:
            skip_interval = max(1, round(fps / detect_fps))
            output_fps = detect_fps
            print(f"[RKNN] 检测帧率: {detect_fps} fps, 视频帧率: {fps} fps, 跳过间隔: {skip_interval}, 输出帧率: {output_fps}")
        elif detect_fps is not None and detect_fps >= fps:
            output_fps = fps
            print(f"[RKNN] 检测帧率 >= 视频帧率，全帧检测: {fps} fps")

        # 重新创建视频写入器使用正确的输出帧率
        if out is not None and skip_interval > 1:
            out.release()
            self._active_writer = None
            out = None
            fourcc_codes_retry = ['mp4v', 'avc1', 'h264', 'XVID']
            for fourcc_code in fourcc_codes_retry:
                try:
                    fourcc = cv2.VideoWriter_fourcc(*fourcc_code)
                    out = cv2.VideoWriter(output_path, fourcc, output_fps, (OUTPUT_WIDTH, OUTPUT_HEIGHT))
                    if out.isOpened():
                        self._active_writer = out
                        print(f"[RKNN] 视频输出重设: {OUTPUT_WIDTH}x{OUTPUT_HEIGHT}, 编码: {fourcc_code}, 帧率: {output_fps}")
                        break
                    else:
                        out.release()
                        out = None
                except Exception:
                    continue
            if not out or not (hasattr(out, 'isOpened') and out.isOpened()):
                try:
                    from utils.video_writer import create_video_writer
                    out = create_video_writer(output_path, output_fps, (OUTPUT_WIDTH, OUTPUT_HEIGHT))
                    self._active_writer = out
                    print(f"[RKNN] 视频输出重设: {OUTPUT_WIDTH}x{OUTPUT_HEIGHT}, 编码: FFmpeg(libx264), 帧率: {output_fps}")
                except Exception as e:
                    print(f"[RKNN] 视频重设失败: {e}")
                    out = None

        # 跳到起始帧
        if start_frame > 0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)
            print(f"[RKNN] 从第 {start_frame} 帧开始检测")

        while True:
            ret, raw_frame = cap.read()
            if not ret:
                break

            actual_frame_idx = start_frame + frame_idx

            # 每帧回调（用于切片录制，写入原始画面）
            if on_every_frame is not None:
                try:
                    on_every_frame(raw_frame, actual_frame_idx)
                except Exception as e:
                    print(f"[RKNN] on_every_frame 回调异常: {e}")

            # 帧跳过：只在需要推理的帧上执行检测
            if skip_interval > 1 and frame_idx % skip_interval != 0:
                frame_idx += 1
                # 仍写入原始帧到输出视频（保持视频时间长度）- 裁掉灰色边再resize到640x480
                if out:
                    frame_640, _, s_dx, s_dy, s_nw, s_nh = letterbox(raw_frame, self.imgsz)
                    # 裁掉灰色letterbox填充区域
                    cropped = crop_letterbox(frame_640, s_dx, s_dy, s_nw, s_nh)
                    frame_480 = cv2.resize(cropped, (OUTPUT_WIDTH, OUTPUT_HEIGHT))
                    out.write(frame_480)
                continue

            # 1. Letterbox 到 imgsz×imgsz
            frame_640, scale, dx, dy, nw, nh = letterbox(raw_frame, self.imgsz)

            # 2. 在 imgsz 帧上进行推理
            boxes_640, scores, class_ids_640 = self.infer_frame_640(frame_640, core_idx)
            if self._rknn_list:
                core_idx = (core_idx + 1) % len(self._rknn_list)

            # 3. 绘制检测框（仅用于保存的黑烟帧和输出视频）
            if boxes_640:
                boxes_640, scores, class_ids_640 = merge_overlapping_boxes(
                    boxes_640, scores, iou_threshold=0.2, class_ids=class_ids_640)

                # 先裁掉letterbox灰色边，避免检测框被裁剪
                cropped_clean_640 = crop_letterbox(frame_640, dx, dy, nw, nh)

                # 将检测框坐标从imgsz letterbox空间映射到裁剪后的nh x nw空间
                mapped_boxes_v = []
                mapped_scores = []
                mapped_class_ids = []
                for (bx1, by1, bx2, by2), conf, cid in zip(boxes_640, scores, class_ids_640):
                    mx1 = max(0, bx1 - dx)
                    my1 = max(0, by1 - dy)
                    mx2 = min(nw, bx2 - dx)
                    my2 = min(nh, by2 - dy)
                    if mx2 > mx1 and my2 > my1:
                        mapped_boxes_v.append([mx1, my1, mx2, my2])
                        mapped_scores.append(conf)
                        mapped_class_ids.append(cid)

                # 在裁剪后的帧上绘制检测框
                if mapped_boxes_v:
                    annotated_cropped = draw_boxes_640(
                        cropped_clean_640, mapped_boxes_v, mapped_scores,
                        class_name=class_name, box_color=box_color,
                        text_color=text_color, bg_color=bg_color,
                        line_width=line_width
                    )
                else:
                    annotated_cropped = cropped_clean_640
                smoke_frame_count += 1

                total_seconds = actual_frame_idx / fps
                minutes = int(total_seconds // 60)
                seconds = int(total_seconds % 60)
                time_str = f"{minutes:02d}:{seconds:02d}"

                # 4. 保存检测帧图片 - resize到输出分辨率
                image_filename = f"frame_{actual_frame_idx:06d}.jpg"
                image_path = os.path.join(detected_images_dir, image_filename)
                clean_image_path = os.path.join(clean_frames_dir, image_filename)
                try:
                    annotated_out = cv2.resize(annotated_cropped, (OUTPUT_WIDTH, OUTPUT_HEIGHT))
                    ext = '.jpg'
                    success, buf = cv2.imencode(ext, annotated_out, [cv2.IMWRITE_JPEG_QUALITY, 90])
                    if success:
                        with open(image_path, "wb") as f:
                            f.write(buf.tobytes())

                    # 保存干净帧（无检测框标注）用于证据帧生成
                    clean_out = cv2.resize(cropped_clean_640, (OUTPUT_WIDTH, OUTPUT_HEIGHT))
                    success_clean, buf_clean = cv2.imencode(ext, clean_out, [cv2.IMWRITE_JPEG_QUALITY, 90])
                    if success_clean:
                        with open(clean_image_path, "wb") as f:
                            f.write(buf_clean.tobytes())
                except Exception:
                    pass

                # 5. 坐标缩放参数（裁剪后cropped空间到输出空间）
                crop_scale_x = OUTPUT_WIDTH / nw if nw > 0 else 1.0
                crop_scale_y = OUTPUT_HEIGHT / nh if nh > 0 else 1.0

                # 5a. 触发帧回调（用于实时推送）- 坐标缩放到输出空间
                if frame_callback:
                    try:
                        boxes_out = [
                            [int(x1 * crop_scale_x), int(y1 * crop_scale_y),
                             int(x2 * crop_scale_x), int(y2 * crop_scale_y)]
                            for (x1, y1, x2, y2) in mapped_boxes_v
                        ]
                        frame_callback(actual_frame_idx, image_filename, boxes_out, mapped_scores)
                    except Exception:
                        pass

                # 6. 构建检测结果数据 - bbox坐标缩放到输出空间
                targets = []
                for (x1, y1, x2, y2), conf, cid in zip(mapped_boxes_v, mapped_scores, mapped_class_ids):
                    targets.append({
                        "confidence": round(float(conf), 4),
                        "class_id": int(cid),
                        "class_name": self.class_names.get(int(cid), f"cls_{cid}"),
                        "bbox": {
                            "x1": int(x1 * crop_scale_x),
                            "y1": int(y1 * crop_scale_y),
                            "x2": int(x2 * crop_scale_x),
                            "y2": int(y2 * crop_scale_y)
                        },
                        "ringelmann_level": 0.0
                    })

                detections.append({
                    "frame_idx": actual_frame_idx,
                    "timestamp": time_str,
                    "image_filename": image_filename,
                    "image_path": image_path,
                    "clean_image_path": clean_image_path,
                    "targets": targets
                })
            else:
                annotated_cropped = crop_letterbox(frame_640, dx, dy, nw, nh)

            # 7. 写入 640x480 输出视频 - 使用裁剪后的帧（避免检测框被裁剪）
            if out is not None and out.isOpened():
                try:
                    annotated_out = cv2.resize(annotated_cropped, (OUTPUT_WIDTH, OUTPUT_HEIGHT))
                    out.write(annotated_out)
                except Exception:
                    pass

            # 8. 进度回调（推理阶段占 0~90%，预留 90~100% 给重编码/收尾）
            if frame_idx % 5 == 0 or frame_idx >= effective_total - 1:
                progress = (frame_idx + 1) / max(1, effective_total) * 90.0
                progress = min(90.0, progress)
                if progress_callback:
                    try:
                        progress_callback(progress, actual_frame_idx, total_frames)
                    except InterruptedError:
                        cap.release()
                        self._active_capture = None
                        if out is not None:
                            out.release()
                            self._active_writer = None
                        raise
                yield {
                    "progress": progress,
                    "frame_idx": frame_idx,
                    "total_frames": total_frames,
                    "detected": len(detections)
                }

            frame_idx += 1

        cap.release()
        self._active_capture = None
        if out is not None:
            out.release()
            self._active_writer = None

        # 实际读完的帧可能少于 OpenCV 声称的总帧数，按真实处理量收尾
        processed = max(1, frame_idx)
        if total_frames != processed:
            print(f"[RKNN] OpenCV总帧={total_frames}, 实际处理={processed}，进度按实际帧数收尾")
        reported_total = processed

        if progress_callback:
            try:
                progress_callback(90.0, start_frame + processed - 1, reported_total)
            except InterruptedError:
                raise

        # 使用 ffmpeg 重新编码确保浏览器兼容 H.264
        if output_path and os.path.exists(output_path):
            if progress_callback:
                try:
                    progress_callback(93.0, start_frame + processed - 1, reported_total)
                except InterruptedError:
                    raise
            temp_path = output_path + '.temp.mp4'
            try:
                _reencode_with_ffmpeg(output_path, temp_path)
                os.replace(temp_path, output_path)
                print(f"[RKNN] 视频已转换为 H.264: {output_path}")
            except Exception as e:
                print(f"[RKNN] H.264 重编码失败，保留原始输出: {e}")
                if os.path.exists(temp_path):
                    try:
                        os.remove(temp_path)
                    except OSError:
                        pass

        if progress_callback:
            try:
                progress_callback(96.0, start_frame + processed - 1, reported_total)
            except InterruptedError:
                raise

        # 保存检测结果 JSON
        result_json = {
            "video_name": video_name,
            "video_path": video_path,
            "fps": fps,
            "raw_width": raw_width,
            "raw_height": raw_height,
            "output_size": f"{OUTPUT_WIDTH}x{OUTPUT_HEIGHT}",
            "total_frames": reported_total,
            "processed_frames": processed,
            "total_detected_frames": smoke_frame_count,
            "detected_images_dir": "detected_images",
            "output_video": output_path,
            "detections": detections
        }

        json_path = os.path.join(output_dir, "detection_results.json")
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(result_json, f, ensure_ascii=False, indent=4)

        if progress_callback:
            try:
                progress_callback(98.0, start_frame + processed - 1, reported_total)
            except InterruptedError:
                raise

        print(f"[RKNN] 视频推理完成: {video_name}, 检测帧: {smoke_frame_count}/{processed}")
        yield {
            "progress": 98.0,
            "frame_idx": reported_total,
            "total_frames": reported_total,
            "detected": len(detections),
            "output_video": output_path,
            "output_json": json_path,
            "detection_results": result_json
        }

    def release(self):
        """释放 RKNN 资源"""
        # 修复：无论推理在哪个阶段异常，都先释放 OpenCV 句柄再释放 NPU。
        if self._active_capture is not None:
            try:
                self._active_capture.release()
            except Exception as e:
                print(f"[RKNN] 释放视频输入异常: {e}")
            finally:
                self._active_capture = None
        if self._active_writer is not None:
            try:
                self._active_writer.release()
            except Exception as e:
                print(f"[RKNN] 释放视频输出异常: {e}")
            finally:
                self._active_writer = None
        for rknn in self._rknn_list:
            try:
                rknn.release()
            except Exception as e:
                print(f"[RKNN] 释放异常: {e}")
        self._rknn_list = []
        print("[RKNN] 资源已释放")

    def __del__(self):
        self.release()
