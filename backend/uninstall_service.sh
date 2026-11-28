#!/bin/bash
# 取消通电自启动并移除 systemd 服务
#
# 用法：
#   sudo ./uninstall_service.sh

set -e

SERVICE_NAME="black-smoke"
SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"

if [ "$(id -u)" -ne 0 ]; then
    echo "[错误] 请使用 sudo 执行："
    echo "  sudo ./uninstall_service.sh"
    exit 1
fi

echo "============================================"
echo "  卸载通电自启动服务: $SERVICE_NAME"
echo "============================================"

if systemctl list-unit-files 2>/dev/null | grep -q "^${SERVICE_NAME}.service"; then
    systemctl stop "$SERVICE_NAME" 2>/dev/null || true
    systemctl disable "$SERVICE_NAME" 2>/dev/null || true
fi

if [ -f "$SERVICE_FILE" ]; then
    rm -f "$SERVICE_FILE"
    echo "[OK] 已删除 $SERVICE_FILE"
else
    echo "[提示] 未找到 $SERVICE_FILE（可能已卸载）"
fi

systemctl daemon-reload
systemctl reset-failed "$SERVICE_NAME" 2>/dev/null || true

echo "============================================"
echo "  已取消开机自启"
echo "  需要手动启动时：cd backend && ./start.sh"
echo "============================================"
