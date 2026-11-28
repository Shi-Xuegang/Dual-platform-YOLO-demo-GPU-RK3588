#!/bin/bash
# RK3588 环境初始化脚本
# 首次部署时运行一次

set -e

echo "=== RK3588 黑烟检测环境初始化 ==="

# 安装系统依赖
echo "[1/4] 安装系统依赖..."
apt-get update
apt-get install -y python3 python3-pip python3-venv \
    libopencv-dev python3-opencv \
    libglib2.0-0 libsm6 libxrender1 libxext6

# 安装 RKNN 运行时
echo "[2/4] 检查 RKNN SDK..."
if [ -f /usr/lib/librknnrt.so ]; then
    echo "  RKNN 运行时已安装"
else
    echo "  [提示] 请安装 RKNN SDK："
    echo "    1. 从 https://github.com/rockchip-linux/rknn-toolkit2 下载"
    echo "    2. 将 librknnrt.so 复制到 /usr/lib/"
    echo "    3. 安装 rknnlite: pip install rknnlite"
fi

# 安装 Python 依赖
echo "[3/4] 安装 Python 依赖..."
pip3 install flask flask-cors flask-sock numpy opencv-python Pillow

# 创建必要目录
echo "[4/4] 创建目录..."
mkdir -p uploads outputs
chmod 755 uploads outputs

echo "=== 初始化完成 ==="
echo "  运行 ./start.sh 启动服务"