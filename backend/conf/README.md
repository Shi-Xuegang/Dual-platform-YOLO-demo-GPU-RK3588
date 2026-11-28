# 烟尘检测系统后端（GPU / RTX 3060）

## 本机部署路径（固定）

```
/home/xx7x/server/backend
```

服务器 IP：`127.0.0.1`  
访问：`http://127.0.0.1:5000`

目录结构与 RK3588 版对齐：`engines/` `services/` `routes/` `utils/`。

## 推理

- 默认模型：`models/smoke_yolo26n_0923.pt`（Ultralytics YOLO）
- 需要 CUDA 驱动 + PyTorch（CUDA 版）+ ultralytics
- 可选：FFmpeg NVENC / CUVID

## 启动

```bash
cd /home/xx7x/server/backend
chmod +x start.sh
./start.sh
# 或
python3 app.py --host 0.0.0.0 --port 5000
```

开机自启：

```bash
cd /home/xx7x/server/backend
python3 app.py --install-boot
systemctl --user status black-smoke
```

## 依赖

```bash
cd /home/xx7x/server/backend
pip install -r requirements.txt
# torch 按本机 CUDA 单独安装，例如：
# pip install torch torchvision --index-url https://download.pytorch.org/whl/cu121
```

前端已打包在 `static/`；若改前端源码，在开发机执行 `npm run build:prod` 后再覆盖 `static/`。

更细的运维 / 对接说明见项目根目录 `使用说明.txt`。
