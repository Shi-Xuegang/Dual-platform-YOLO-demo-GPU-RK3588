#!/usr/bin/env bash
# 安装 U 盘即插即用（udev 规则）
# 在 GPU 服务器 backend 目录执行：
#   sudo bash conf/install_usb_automount.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SCRIPT="$ROOT/conf/automount_usb.sh"
RULES_DST="/etc/udev/rules.d/99-heiyan-usb-automount.rules"

chmod +x "$SCRIPT"
cat > "$RULES_DST" <<EOF
# 黑烟系统：U 盘分区就绪后自动挂载
ACTION=="add", KERNEL=="sd[a-z][0-9]*", ENV{ID_FS_USAGE}=="filesystem", \\
  RUN+="/bin/bash ${SCRIPT} /dev/%k"
EOF

udevadm control --reload-rules
udevadm trigger --subsystem-match=block || true

echo "已安装: $RULES_DST"
echo "插上 U 盘后会自动挂到 /mnt/usb* ；页面点「刷新」即可看到。"
echo "也可手动：bash conf/automount_usb.sh"
