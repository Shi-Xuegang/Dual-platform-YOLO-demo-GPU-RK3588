# conf/ — RK3588 配置与启动

与 GPU 工程同结构。现场访问：**http://\<板子IP\>:18080**

## 必改

1. `mysql_secret.json`（由 example 复制）填写 MySQL 账号密码  
2. `exchange_config.json` 中车检对接 IP/端口、检测线绑定  
3. `yolo_config.json` 已默认 `smoke_yolo26n_1016_rk3588_FLOAT_640.rknn`  
4. `nvr_config.json` / `line_profiles.json` 按现场填写  

## 启动

```bash
cd backend
./conf/start.sh
# 端口默认 18080，可用 HEIYAN_SERVER_PORT 覆盖
```
