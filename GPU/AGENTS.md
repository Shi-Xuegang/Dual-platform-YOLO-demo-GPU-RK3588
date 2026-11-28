# 项目强制执行规则（全程必须遵守）

1、系统部署目标为 **GPU 服务器（RTX 3060）**，路径固定：
   `/home/xx7x/server/backend`
   唯一访问端口 **18080**（禁用 80 / 5000）：
   页面 / 车检：`http://192.168.40.160:18080/`
   信号：`http://192.168.40.160:18080/heiyan/smoke/signal`
   Flask 同时托管页面与接口；`./service.sh` 启停时会关掉旧端口上的本服务进程。
2、推理使用 CUDA + Ultralytics YOLO（.pt），默认模型 `smoke_yolo26n_1016.pt`；不得依赖 .rknn / NPU。
3、目录结构与业务功能对齐 RK3588 版：业务代码在 `backend/core/`（engines/services/routes/utils），配置在 `backend/conf/`；根目录仅保留 `app.py` / `boot_service.py` / `config.py` 入口。
4、前端修改后需执行 `npm run build:prod`，输出到 `backend/static/`（由 Flask 托管）。
5、生成新代码前检查当前结构，按功能模块分类，避免冗余；注意内存与 CUDA 显存释放。
6、启停：`./service.sh`（转发 `conf/service.sh`）；配置文件路径统一经 `config.conf_path()`。
