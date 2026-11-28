#!/bin/bash
# 黑烟检测系统启动脚本（RK3588 / NPU / .rknn）
# 本脚本在 conf/；业务根目录为上一级 backend/
#
# 用法（在 backend/ 下）：
#   ./conf/start.sh
#   ./start.sh
#
# 环境变量：
#   BLACK_SMOKE_SERVICE=1  由 systemd 注入时跳过 pip
#   HEIYAN_SERVER_PORT / PORT  默认 18080

set -e

CONF_DIR="$(cd "$(dirname "$0")" && pwd)"
SCRIPT_DIR="$(cd "$CONF_DIR/.." && pwd)"
cd "$SCRIPT_DIR"

EXPECTED_DIR="${HEIYAN_DEPLOY_ROOT:-/home/xx7x/server}/backend"
IS_SERVICE="${BLACK_SMOKE_SERVICE:-0}"

if [ "$IS_SERVICE" != "1" ]; then
    echo "============================================"
    echo "  机动车黑烟检测系统 (RK3588 NPU)"
    echo "============================================"
    echo "  当前目录: ${SCRIPT_DIR}"
    if [ "$SCRIPT_DIR" != "$EXPECTED_DIR" ]; then
        echo "  [提示] 推荐部署路径: ${EXPECTED_DIR}"
    fi
fi

python_has_rknn() {
    local py="$1"
    [ -x "$py" ] || return 1
    "$py" -c "from rknnlite.api import RKNNLite" 2>/dev/null && return 0
    "$py" -c "from rknn.api import RKNN" 2>/dev/null && return 0
    return 1
}

resolve_python() {
    local candidates=()
    command -v python3 >/dev/null 2>&1 && candidates+=("$(command -v python3)")
    command -v python >/dev/null 2>&1 && candidates+=("$(command -v python)")

    local home="${HOME:-/home/admin}"
    for p in \
        "$home/miniconda3/envs/yolo/bin/python" \
        "$home/anaconda3/envs/yolo/bin/python" \
        "$home/mambaforge/envs/yolo/bin/python" \
        "/opt/conda/envs/yolo/bin/python" \
        "$CONDA_PREFIX/bin/python"
    do
        [ -n "$p" ] && candidates+=("$p")
    done

    if command -v conda >/dev/null 2>&1; then
        local conda_py
        conda_py="$(conda run -n yolo which python 2>/dev/null || true)"
        [ -n "$conda_py" ] && candidates+=("$conda_py")
    fi

    local seen="" c
    for c in "${candidates[@]}"; do
        case " $seen " in
            *" $c "*) continue ;;
        esac
        seen="$seen $c"
        if python_has_rknn "$c"; then
            echo "$c"
            return 0
        fi
    done
    return 1
}

PYTHON_BIN="$(resolve_python || true)"
if [ -z "$PYTHON_BIN" ]; then
    echo "[错误] 未找到已安装 RKNN 的 Python 环境"
    echo "  1) conda activate yolo && ./conf/start.sh"
    echo "  2) 安装 rknn-toolkit-lite2 / rknnlite"
    exit 1
fi

echo "[OK] Python: $PYTHON_BIN"
"$PYTHON_BIN" -c "import sys; print(f'       版本: {sys.version.split()[0]}')" || true

mkdir -p uploads work_uploads inbox outputs models logs data heiyan

if ls models/*.rknn >/dev/null 2>&1; then
    echo "[OK] models/ 已有 RKNN 模型"
else
    echo "[警告] models/ 下未找到 .rknn，请先放入转换好的模型"
fi

if [ "$IS_SERVICE" != "1" ]; then
    echo "[1/3] 检查 Python 依赖..."
    "$PYTHON_BIN" -m pip install -q -r conf/requirements.txt 2>/dev/null || {
        echo "[警告] 依赖安装失败，尝试继续..."
    }
else
    echo "[服务模式] 跳过依赖安装检查"
fi

export FLASK_ENV=production
export PYTHONUNBUFFERED=1
export MODEL_DIR="${MODEL_DIR:-$SCRIPT_DIR/models}"
export OPENCV_FFMPEG_LOGLEVEL="${OPENCV_FFMPEG_LOGLEVEL:-8}"
export OPENCV_LOG_LEVEL="${OPENCV_LOG_LEVEL:-ERROR}"

PORT="${HEIYAN_SERVER_PORT:-${PORT:-18080}}"
HOST="${HOST:-0.0.0.0}"

print_access_urls() {
    echo "  本机(断网可用): http://127.0.0.1:${PORT}"
    echo "                 http://localhost:${PORT}"
    local has_lan=0 ip
    for ip in $(hostname -I 2>/dev/null || true); do
        case "$ip" in
            127.*|169.254.*|*:*) continue ;;
        esac
        if [ "$has_lan" -eq 0 ]; then
            echo "  局域网(有网):   http://${ip}:${PORT}"
            has_lan=1
        else
            echo "                 http://${ip}:${PORT}"
        fi
    done
    if [ "$has_lan" -eq 0 ]; then
        echo "  局域网: 当前无网卡地址；插上网线后用 http://<板子IP>:${PORT}"
    fi
}

if [ "$IS_SERVICE" != "1" ]; then
    echo "[2/3] 检查模型文件..."
    "$PYTHON_BIN" -c "
from config import find_model, list_available_models, MODEL_DIR
import os
models = list_available_models()
if models:
    print(f'  可用模型: {len(models)} 个')
    for m in models:
        path = find_model(m)
        size_mb = os.path.getsize(path) / (1024*1024) if path else 0
        print(f'    - {m} ({size_mb:.1f} MB)')
else:
    print(f'  [警告] {MODEL_DIR} 目录下未找到 .rknn 模型文件')
" || true

    echo "[3/3] 启动黑烟检测服务..."
    print_access_urls
    echo "  模型目录: ${MODEL_DIR}"
    echo "  按 Ctrl+C 停止服务"
    echo "============================================"
else
    echo "[服务模式] 启动  HOST=${HOST} PORT=${PORT}  MODEL_DIR=${MODEL_DIR}"
    print_access_urls
fi

exec "$PYTHON_BIN" app.py --host "$HOST" --port "$PORT" --no-boot-install
