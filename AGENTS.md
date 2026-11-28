# 项目强制执行规则（全程必须遵守）

编写、修改、调试、部署代码时必须遵守；动手前默认通读全文。
现场操作步骤见 `backend/使用说明.txt`（勿把使用说明写回本文件）。

---

## 1. 交付

1. 现场只上传 `backend/`。不上传 `frontend/`、不上传 `node_modules`。
2. 改前端后必须在开发机执行 `cd frontend && npm run build:prod`，产物进 `backend/static/`。Agent 改完前端后主动执行该命令（用户明确禁止时除外）。
3. 业务端口固定 **18080**。禁止使用 80、5000。
4. 运行与修改以根目录 `backend/`、`frontend/` 为准。`GPU/`、`RK/` 只作对照，不作为运行入口。

---

## 2. 平台

1. 不做硬件自动探测。平台由网页选择，写入 `backend/conf/platform.json`。
2. 检测任务运行中禁止切换平台。
3. 同一进程只加载一种推理栈：GPU 不加载 rknnlite；RK3588 不加载 torch/ultralytics。
4. 推理环境由现场事先装好（GPU：CUDA+Ultralytics；RK：rknnlite）。

---

## 3. 代码

1. 业务在 `backend/core/`，配置在 `backend/conf/`；入口为 `app.py` / `boot_service.py` / `config.py`。
2. 配置路径统一经 `config.conf_path()`。
3. 先查现有结构再写代码；按模块分类；删掉无用代码。
4. 业务单路径复用；平台差异只放在引擎、算力、配置 UI。
5. 任务结束释放引擎；GPU 释放 CUDA cache；RK 注意 NPU/内存。

---

## 4. 协作

1. 指令有歧义时先反问，确认后再改。
2. 大范围架构变更先说明再实施。
3. 不把密码、`mysql_secret.json` 等密钥写入文档。
