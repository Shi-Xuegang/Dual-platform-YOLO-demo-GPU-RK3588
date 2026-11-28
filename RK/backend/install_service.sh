#!/bin/bash
# 通电自启动安装：systemd 常驻 + 开机自动拉起黑烟检测服务
#
# 用法（在 backend 目录执行一次）：
#   sudo ./install_service.sh
#
# 取消：
#   sudo ./uninstall_service.sh

set -e

SERVICE_NAME="black-smoke"
SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

if [ "$(id -u)" -ne 0 ]; then
    echo "[错误] 请使用 sudo 执行："
    echo "  sudo ./install_service.sh"
    exit 1
fi

# sudo 时用原登录用户跑业务，避免 root 写坏 uploads/outputs 权限
if [ -n "${SUDO_USER:-}" ] && [ "$SUDO_USER" != "root" ]; then
    RUN_USER="$SUDO_USER"
else
    RUN_USER="$(id -un)"
fi
RUN_GROUP="$(id -gn "$RUN_USER" 2>/dev/null || id -gn)"
RUN_HOME="$(getent passwd "$RUN_USER" | cut -d: -f6)"
if [ -z "$RUN_HOME" ]; then
    RUN_HOME="/home/$RUN_USER"
fi

echo "============================================"
echo "  安装通电自启动（systemd）"
echo "============================================"
echo "  目录: $SCRIPT_DIR"
echo "  用户: $RUN_USER ($RUN_GROUP)"
echo "  Home: $RUN_HOME"
echo "============================================"

if [ ! -f "$SCRIPT_DIR/app.py" ] || [ ! -f "$SCRIPT_DIR/start.sh" ]; then
    echo "[错误] 请在 backend 目录执行本脚本（需存在 app.py / start.sh）"
    exit 1
fi

chmod +x "$SCRIPT_DIR/start.sh" "$SCRIPT_DIR/install_service.sh" 2>/dev/null || true
if [ -f "$SCRIPT_DIR/uninstall_service.sh" ]; then
    chmod +x "$SCRIPT_DIR/uninstall_service.sh" 2>/dev/null || true
fi

# 用与 start.sh 相同的规则解析带 RKNN 的 Python（在目标用户环境下）
resolve_python_as_user() {
    sudo -u "$RUN_USER" -H bash -lc '
python_has_rknn() {
    local py="$1"
    [ -x "$py" ] || return 1
    "$py" -c "from rknnlite.api import RKNNLite" 2>/dev/null && return 0
    "$py" -c "from rknn.api import RKNN" 2>/dev/null && return 0
    return 1
}
candidates=()
command -v python3 >/dev/null 2>&1 && candidates+=("$(command -v python3)")
command -v python >/dev/null 2>&1 && candidates+=("$(command -v python)")
home="${HOME:-/home/'"$RUN_USER"'}"
for p in \
    "$home/miniconda3/envs/yolo/bin/python" \
    "$home/anaconda3/envs/yolo/bin/python" \
    "$home/mambaforge/envs/yolo/bin/python" \
    "/opt/conda/envs/yolo/bin/python" \
    "${CONDA_PREFIX:-}/bin/python"
do
    [ -n "$p" ] && [ "$p" != "/bin/python" ] && candidates+=("$p")
done
if command -v conda >/dev/null 2>&1; then
    conda_py="$(conda run -n yolo which python 2>/dev/null || true)"
    [ -n "$conda_py" ] && candidates+=("$conda_py")
fi
seen=""
for c in "${candidates[@]}"; do
    case " $seen " in *" $c "*) continue ;; esac
    seen="$seen $c"
    if python_has_rknn "$c"; then
        echo "$c"
        exit 0
    fi
done
exit 1
'
}

echo "[1/4] 解析 RKNN Python..."
PYTHON_BIN="$(resolve_python_as_user || true)"
if [ -z "$PYTHON_BIN" ] || [ ! -x "$PYTHON_BIN" ]; then
    echo "[错误] 未找到已安装 RKNN 的 Python（rknnlite / rknn）"
    echo "  请先: conda activate yolo  或  pip install rknnlite"
    exit 1
fi
echo "[OK] Python: $PYTHON_BIN"

echo "[2/4] 准备目录与依赖..."
mkdir -p "$SCRIPT_DIR/uploads" "$SCRIPT_DIR/outputs" \
         "$SCRIPT_DIR/models" "$SCRIPT_DIR/data" "$SCRIPT_DIR/logs"
chown -R "$RUN_USER:$RUN_GROUP" \
    "$SCRIPT_DIR/uploads" "$SCRIPT_DIR/outputs" "$SCRIPT_DIR/data" \
    "$SCRIPT_DIR/logs" 2>/dev/null || true

sudo -u "$RUN_USER" -H bash -lc "\"$PYTHON_BIN\" -m pip install -q flask flask-cors flask-sock numpy opencv-python Pillow psutil 2>/dev/null" || true

if ls "$SCRIPT_DIR"/models/*.rknn >/dev/null 2>&1; then
    echo "[OK] 已找到 RKNN 模型"
else
    echo "[警告] models/ 下暂无 .rknn，服务仍会自启，但检测不可用"
fi

HOST="${HOST:-0.0.0.0}"
PORT="${HEIYAN_SERVER_PORT:-${PORT:-18080}}"
MODEL_DIR="${MODEL_DIR:-$SCRIPT_DIR/models}"
LOG_FILE="$SCRIPT_DIR/logs/service.log"
USER_PATH="$(sudo -u "$RUN_USER" -H bash -lc 'echo "$PATH"')"

# 若已有前台 start.sh / 旧进程占用端口，先尝试停掉同名服务
systemctl stop "$SERVICE_NAME" 2>/dev/null || true

echo "[3/4] 写入 systemd: $SERVICE_FILE"
cat > "$SERVICE_FILE" <<EOF
[Unit]
Description=Black Smoke Detection System (RK3588)
Documentation=file://$SCRIPT_DIR
# 只等本地磁盘，不等 network-online：断网通电也要能起服务，本机 localhost:18080 可用
After=local-fs.target
DefaultDependencies=yes

[Service]
Type=simple
User=$RUN_USER
Group=$RUN_GROUP
WorkingDirectory=$SCRIPT_DIR
ExecStart=$SCRIPT_DIR/start.sh
Restart=always
RestartSec=8
KillMode=mixed
TimeoutStopSec=45
TimeoutStartSec=120

Environment=PYTHONUNBUFFERED=1
Environment=FLASK_ENV=production
Environment=MODEL_DIR=$MODEL_DIR
Environment=HOST=$HOST
Environment=PORT=$PORT
Environment=PATH=$USER_PATH
Environment=HOME=$RUN_HOME
Environment=BLACK_SMOKE_SERVICE=1
Environment=OPENCV_FFMPEG_LOGLEVEL=8
Environment=OPENCV_LOG_LEVEL=ERROR

StandardOutput=append:$LOG_FILE
StandardError=append:$LOG_FILE

[Install]
WantedBy=multi-user.target
EOF

# 确保 start.sh 可执行且属主正确
chown "$RUN_USER:$RUN_GROUP" "$SCRIPT_DIR/start.sh" 2>/dev/null || true
chmod +x "$SCRIPT_DIR/start.sh"

echo "[4/4] 启用开机自启并启动..."
systemctl daemon-reload
systemctl enable "$SERVICE_NAME"
systemctl restart "$SERVICE_NAME"
sleep 2

if systemctl is-active --quiet "$SERVICE_NAME"; then
    echo "============================================"
    echo "  安装成功：通电后将自动启动"
    echo "  服务名: $SERVICE_NAME"
    echo "  访问  : http://127.0.0.1:$PORT  （板子本机、断网可用）"
    echo "          http://<板子局域网IP>:$PORT  （有网时其它电脑）"
    echo "  日志  : $LOG_FILE"
    echo "          sudo journalctl -u $SERVICE_NAME -f"
    echo ""
    echo "  常用命令:"
    echo "    sudo systemctl status $SERVICE_NAME"
    echo "    sudo systemctl restart $SERVICE_NAME"
    echo "    sudo systemctl stop $SERVICE_NAME"
    echo "    sudo ./uninstall_service.sh   # 取消自启并移除服务"
    echo "============================================"
    systemctl --no-pager --full status "$SERVICE_NAME" || true
else
    echo "[错误] 服务未能启动，请查看："
    echo "  sudo systemctl status $SERVICE_NAME"
    echo "  sudo journalctl -u $SERVICE_NAME -n 80 --no-pager"
    echo "  tail -n 80 $LOG_FILE"
    exit 1
fi
