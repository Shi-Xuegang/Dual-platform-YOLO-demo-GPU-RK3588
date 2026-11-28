# Dual-Platform YOLO Demo（GPU × RK3588）

同一套业务代码支持 **NVIDIA GPU（CUDA + Ultralytics）** 与 **瑞芯微 RK3588（NPU + RKNN）** 的视频目标检测演示，含平台切换、推理工厂、离线队列、证据落盘与 Web 配置。

[![Python](https://img.shields.io/badge/Python-3.8%2B-blue)](.)
[![Vue](https://img.shields.io/badge/Vue-3-42b883)](.)
[![Flask](https://img.shields.io/badge/Flask-API-black)](.)
[![YOLO](https://img.shields.io/badge/YOLO-Ultralytics%20%2F%20RKNN-orange)](.)
[![Platform](https://img.shields.io/badge/Platform-GPU%20%7C%20RK3588-purple)](.)

## 功能

- **双平台**：网页选择 GPU / RK3588，写入 `conf/platform.json`；检测进行中禁止切换；同进程只加载一种推理栈
- **检测入口**：摄像头拉流、单视频、批量离线、HTTP 目录监视自动入队
- **后处理**：检测框绘制、证据帧/短片；可选林格曼等级与车牌 OCR
- **运维**：固定端口 **18080**、systemd 示例脚本、健康检查 `/api/system/health`

## 仓库结构

| 目录 | 说明 |
|------|------|
| `backend/` | 主运行入口（Flask API + 静态前端） |
| `frontend/` | Vue 3 源码；`npm run build:prod` → `backend/static/` |
| `GPU/` / `RK/` | 早期单平台对照工程，日常以根目录为准 |

## 技术栈

| 层级 | 技术 |
|------|------|
| 前端 | Vue 3、TypeScript、Vite、Element Plus |
| 后端 | Python、Flask、OpenCV、NumPy |
| GPU | CUDA、PyTorch、Ultralytics（`.pt`） |
| 边缘 | rknnlite / RKNN（`.rknn`） |
| 数据 | MySQL / MariaDB（密钥本地配置，不入库） |

## 架构

```text
Web (Vue3)  --:18080-->  Flask
                           ├─ platform_mode  (gpu | rk3588)
                           ├─ inference_engine.create_engine()
                           │     ├─ gpu_engine   (Ultralytics)
                           │     └─ rknn_engine  (NPU)
                           ├─ infer_pool / offline_detect_queue
                           └─ http_watch / evidence / reports
```

## 快速开始

### 前端

```bash
cd frontend
npm install
npm run build:prod
```

### 后端

```bash
cd backend
pip install -r conf/requirements.txt
```

按目标平台单独安装推理栈（**不要在同一环境强行装齐两套**）：

- **GPU**：按本机 CUDA 安装 `torch` / `torchvision`，再装 `ultralytics`
- **RK3588**：板端安装 `rknnlite` / `rknn-toolkit-lite2`

### 配置与启动

```bash
cp conf/mysql_secret.json.example conf/mysql_secret.json   # 本地填写，勿提交
# 按环境修改 backend/conf/*.json（NVR、监视地址等）

./start.sh
# http://127.0.0.1:18080/  → 选择平台 → 登录 → 配置模型
```

模型权重（`.pt` / `.rknn`）需自行放到 `backend/models/`。现场步骤见 `backend/使用说明.txt`。

## 平台差异

| 项 | GPU | RK3588 |
|----|-----|--------|
| 模型 | `.pt` / `.onnx` / `.engine` | `.rknn` |
| 推理 | Ultralytics + CUDA | rknnlite + NPU |
| 库名示例 | `heiyan_detect` | `rk_detect` |

## 安全与忽略项

`.gitignore` 已排除密钥、`node_modules`、运行时目录与大体积权重。请勿将真实密码、客户视频或内网拓扑提交入库。

## License

仅供学习与演示。接入真实业务前请自行完成安全与合规评估。
