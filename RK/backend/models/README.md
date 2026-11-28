# 放置 RKNN 模型文件

将编译好的 `.rknn` 模型文件放置在此目录。

## 支持的命名规则
- 默认模型: `smoke_yolo26n_1016_rk3588_FLOAT_640.rknn`
- 伴随配置: `smoke_yolo26n_1016_rk3588_FLOAT_640.json`（与模型同名，自动加载）
- 其他模型: 自定义命名，在前端 YOLO 配置中指定文件名

> `.pt` 仅作转换参考，推理只加载 `.rknn`。

## 模型配置文件（JSON）

系统支持自动加载模型配置文件，实现多模型自适应（单类/多类、不同输入尺寸、不同输出格式）。

### 命名规则
配置文件与模型文件**同名**，扩展名为 `.json`：
```
models/
├── yolov8s_black_smoke.rknn      # 模型文件
├── yolov8s_black_smoke.json      # 配置文件（自动加载）
├── yolov11_multi_640.rknn
├── yolov11_multi_640.json
└── yolo26s_smoke_512.rknn
    yolo26s_smoke_512.json
```

### 配置文件字段
| 字段 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| `version` | string | 否 | `"yolov8"` | YOLO版本: yolov8/yolov11/yolo26 |
| `imgsz` | int | 否 | `640` | 模型输入尺寸 |
| `num_classes` | int | 否 | 由class_names推断 | 类别数量 |
| `class_names` | dict/list | 否 | `{0:"black_smoke"}` | 类别ID到名称映射 |
| `platform` | string | 否 | `"rk3588"` | 目标平台 |
| `conf_thresh` | float | 否 | `0.25` | 默认置信度阈值（前端可覆盖） |
| `nms_thresh` | float | 否 | `0.45` | NMS IoU阈值（前端可覆盖） |
| `max_det` | int | 否 | `300` | 最大检测数 |
| `input_layout` | string | 否 | `"nchw"` | 输入布局: nchw/nhwc |
| `color_space` | string | 否 | `"rgb"` | 色彩空间: rgb/bgr |
| `normalize` | [float, float] | 否 | `[0, 1/255]` | 归一化: [mean, std] |
| `output_format` | string | 否 | `"auto"` | 输出格式: auto/raw/nmsed |

### 输出格式说明
- `raw`: YOLOv8/v11 默认输出，shape=`[1, 4+nc, 8400]`，需推理端做NMS
- `nmsed`: YOLO26 end2end 输出，shape=`[1, K, 6]`，已做NMS+排序
- `auto`: 根据输出shape自动判断（推荐）

### 示例配置（单类 YOLO26）
可直接参考本目录下的 `smoke_yolo26n_0820_rk3588_FLOAT_640.json`：
```json
{
    "version": "yolo26",
    "imgsz": 640,
    "num_classes": 1,
    "class_names": { "0": "black_smoke" },
    "platform": "rk3588",
    "conf_thresh": 0.25,
    "nms_thresh": 0.45,
    "max_det": 300,
    "input_layout": "nchw",
    "color_space": "rgb",
    "normalize": [0.0, 0.00392156862745098],
    "output_format": "nmsed"
}
```

## 无配置文件时的行为
如果找不到同名 `.json` 配置文件，系统使用默认参数：
- 单类检测（black_smoke）
- 640x640 输入
- NHWC 布局，不归一化（向后兼容旧模型）
- 自动检测输出格式

## 模型查找规则
系统会按以下顺序查找模型文件：
1. 直接路径（如果配置的是绝对路径）
2. 系统根目录下的相对路径
3. 本 models 目录下直接匹配
4. 本 models 目录下递归查找
5. backend 目录下递归查找（兜底）

## 环境变量
可以通过 `MODEL_DIR` 环境变量指定其他模型目录：
```bash
export MODEL_DIR=/path/to/your/models
```
