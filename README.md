# Dual-Platform YOLO Demo（GPU × RK3588）

> 实习 / 作品集项目：一套业务代码同时支持 **NVIDIA GPU（CUDA + Ultralytics）** 与 **瑞芯微 RK3588（NPU + RKNN）** 的视频目标检测演示。  
> 聚焦工程化能力：平台门闸、推理工厂懒加载、离线队列、证据落盘、Web 配置与现场部署脚本。

[![Python](https://img.shields.io/badge/Python-3.8%2B-blue)](.)
[![Vue](https://img.shields.io/badge/Vue-3-42b883)](.)
[![Flask](https://img.shields.io/badge/Flask-API-black)](.)
[![YOLO](https://img.shields.io/badge/YOLO-Ultralytics%20%2F%20RKNN-orange)](.)
[![Platform](https://img.shields.io/badge/Platform-GPU%20%7C%20RK3588-purple)](.)

---

## 仓库结构

| 目录 | 说明 |
|------|------|
| `backend/` | **主运行入口**：Flask API + 前端静态资源；演示部署主要用它 |
| `frontend/` | Vue 3 + TypeScript + Element Plus 源码；`npm run build:prod` → `backend/static/` |
| `GPU/` | 早期 GPU 单平台对照工程（已脱敏，仅供对比） |
| `RK/` | 早期 RK3588 单平台对照工程（已脱敏，仅供对比） |

> 日常开发与演示以根目录 `backend/` + `frontend/` 为准。

---

## 能做什么

- **双平台**：网页选择 GPU / RK3588，写入 `conf/platform.json`；检测进行中禁止切换；同进程只加载一种推理栈  
- **检测入口**：摄像头拉流、单视频、批量离线、HTTP 目录监视自动下载入队  
- **后处理**：检测框绘制、证据帧/短片、可选林格曼等级与车牌 OCR 辅助  
- **运维向**：固定端口 **18080**、systemd 示例脚本、健康检查 `/api/system/health`

---

## 技术栈

| 层级 | 技术 |
|------|------|
| 前端 | Vue 3、TypeScript、Vite、Element Plus |
| 后端 | Python、Flask、OpenCV、NumPy |
| GPU | CUDA、PyTorch、Ultralytics（`.pt`） |
| 边缘 | rknnlite / RKNN（`.rknn`） |
| 数据 | MySQL / MariaDB（密钥本地配置，不入库） |

---

## 架构示意

```text
Web (Vue3)  --:18080-->  Flask
                           ├─ platform_mode  (gpu | rk3588)
                           ├─ inference_engine.create_engine()
                           │     ├─ gpu_engine   (Ultralytics)
                           │     └─ rknn_engine  (NPU)
                           ├─ infer_pool / offline_detect_queue
                           └─ http_watch / evidence / reports
```

---

## 快速开始（开发机）

### 前端

```bash
cd frontend
npm install
npm run build:prod
```

### 后端公共依赖

```bash
cd backend
pip install -r conf/requirements.txt
```

再按目标平台安装推理栈（**不要在同一环境强行装齐两套**）：

- GPU：按本机 CUDA 安装 `torch` / `torchvision`，再装 `ultralytics`  
- RK3588：板端安装 `rknnlite` / `rknn-toolkit-lite2`

### 配置

```bash
# 复制示例后本地填写，勿把真实密码提交到 Git
cp conf/mysql_secret.json.example conf/mysql_secret.json   # 若有 example
# 或参考 conf/mysql_secret.rk.example.json
```

NVR / 监视地址等已改为占位值（`admin` / `YOUR_PASSWORD` / `10.0.0.x`），按你的环境改 `backend/conf/*.json`。

### 启动

```bash
cd backend
./start.sh
# 浏览器打开 http://127.0.0.1:18080/
# 首次选择平台 → 登录 → 配置模型
```

现场细节见 `backend/使用说明.txt`（文中路径与 IP 已中性化）。

---

## 平台差异

| 项 | GPU | RK3588 |
|----|-----|--------|
| 模型 | `.pt` / `.onnx` / `.engine` | `.rknn` |
| 推理 | Ultralytics + CUDA | rknnlite + NPU |
| 库名示例 | `heiyan_detect` | `rk_detect` |

---

## 安全说明（上传 GitHub 前请确认）

本仓库已做脱敏处理，并在 `.gitignore` 中排除：

- `**/mysql_secret.json`、账号口令类文本  
- `node_modules/`、运行时 `outputs/logs/uploads`  
- 大体积权重 `*.pt` / `*.rknn`（需自行放到 `models/`）  
- `.cursor/` 等编辑器目录  

**请勿**把真实密码、客户视频、内网拓扑重新写回后提交。

---

## 简历可写的一句话（示例）

完成双平台（GPU / RK3588）YOLO 检测演示系统的统一化：平台门闸与推理工厂懒加载、离线检测队列与 HTTP 目录监视、证据落盘与 Web 配置，并整理可复现的部署脚本。

---

## License / 用途

学习与实习作品展示。接入真实业务前请自行完成安全与合规评估。
