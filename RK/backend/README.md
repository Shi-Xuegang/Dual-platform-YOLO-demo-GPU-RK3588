# 双平台 YOLO 烟尘检测演示 — RK3588 后端

与 GPU 工程功能对齐：`core/` 业务包 + `conf/` 配置；推理仍为 **NPU / `.rknn`**。

## 结构

- `app.py` / `config.py` — 入口与全局配置（默认端口 **18080**）
- `core/` — routes / services / engines / utils
- `conf/` — `yolo_config.json`、`exchange_config.json`、`mysql_secret.json`、启动脚本等
- `models/` — `.rknn` + 同名 `.json`；转换脚本在 `models/单一版pt转化rknn/`
- `static/` — 前端 `npm run build:prod` 产物

## 板上启动

```bash
cd backend
# 填写 MySQL：复制 conf/mysql_secret.json.example → conf/mysql_secret.json
./conf/start.sh
# 或 systemd：
sudo ./install_service.sh
```

访问：`http://<板子IP>:18080`

## 关键差异（相对 GPU）

| 项 | RK3588 |
|----|--------|
| 模型 | 仅 `.rknn` |
| 并发 | `maxInferConcurrent=2`，NPU 分核 `pool_0`/`pool_1` |
| 台账 | MySQL 单写（无 JSON 双写） |
| 编解码 | FFmpeg libx264 / OpenCV（无 NVENC） |

## 依赖

见 `conf/requirements.txt`。`rknnlite` 需板端安装；OCR 请用 **aarch64** wheel。
