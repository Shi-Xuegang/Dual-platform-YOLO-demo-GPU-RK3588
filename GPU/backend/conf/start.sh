#!/bin/bash
# 黑烟检测系统启动脚本（GPU / RTX 3060）
# 部署目录（本机固定）：
#   /home/xx7x/server/backend
#
# 用法（在 backend/ 下）：
#   ./conf/start.sh                 # 前台运行
#   python app.py --install-boot    # 注册用户级开机自启（systemd）
#
# 环境变量：
#   BLACK_SMOKE_SERVICE=1  由 systemd 注入时跳过 pip，加快开机拉起

set -e

# 本脚本在 conf/；业务根目录为上一级 backend/
CONF_DIR="$(cd "$(dirname "$0")" && pwd)"
SCRIPT_DIR="$(cd "$CONF_DIR/.." && pwd)"
cd "$SCRIPT_DIR"

# 期望部署路径（仅作提示；实际以 SCRIPT_DIR / BASE_DIR 为准）
EXPECTED_DIR="/home/xx7x/server/backend"
SERVER_LAN_IP="127.0.0.1"

IS_SERVICE="${BLACK_SMOKE_SERVICE:-0}"

if [ "$IS_SERVICE" != "1" ]; then
    echo "============================================"
    echo "  机动车黑烟检测系统 (GPU / CUDA .pt)"
    echo "============================================"
    echo "  当前目录: ${SCRIPT_DIR}"
    if [ "$SCRIPT_DIR" != "$EXPECTED_DIR" ]; then
        echo "  [提示] 推荐部署路径: ${EXPECTED_DIR}"
    fi
fi

# ---- 选择 Python（优先 conda yolo / 带 torch+ultralytics）----
python_has_yolo() {
    local py="$1"
    [ -x "$py" ] || return 1
    "$py" -c "import torch; from ultralytics import YOLO" 2>/dev/null && return 0
    return 1
}

resolve_python() {
    local candidates=()
    command -v python3 >/dev/null 2>&1 && candidates+=("$(command -v python3)")
    command -v python >/dev/null 2>&1 && candidates+=("$(command -v python)")

    local home="${HOME:-/home/user}"
    for p in \
        "/home/user/miniconda3/envs/gpu-smoke/bin/python" \
        "$home/miniconda3/envs/gpu-smoke/bin/python" \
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
        for envn in gpu-smoke yolo; do
            conda_py="$(conda run -n "$envn" which python 2>/dev/null || true)"
            [ -n "$conda_py" ] && candidates+=("$conda_py")
        done
    fi

    local seen=""
    local c
    for c in "${candidates[@]}"; do
        case " $seen " in
            *" $c "*) continue ;;
        esac
        seen="$seen $c"
        if python_has_yolo "$c"; then
            echo "$c"
            return 0
        fi
    done
    return 1
}

PYTHON_BIN="$(resolve_python || true)"
if [ -z "$PYTHON_BIN" ]; then
    echo "[错误] 未找到已安装 torch + ultralytics 的 Python"
    echo ""
    echo "请任选其一："
    echo "  1) conda activate gpu-smoke   # 再执行 ./start.sh"
    echo "  2) pip install torch ultralytics  # CUDA 版 torch 按机器安装"
    echo ""
    exit 1
fi

echo "[OK] Python: $PYTHON_BIN"
"$PYTHON_BIN" -c "import sys; print(f'       版本: {sys.version.split()[0]}')" || true
"$PYTHON_BIN" -c "import torch; print(f'       CUDA: {torch.cuda.is_available()}  device={torch.cuda.get_device_name(0) if torch.cuda.is_available() else \"N/A\"}')" 2>/dev/null || true

mkdir -p work_uploads uploads outputs models logs data

if ls models/*.pt >/dev/null 2>&1; then
    echo "[OK] models/ 目录已存在 .pt 模型"
else
    echo "[警告] models/ 下未找到 .pt 模型，请放入 smoke_yolo26n_0923.pt"
fi

# 车牌 OCR：无外网时从本地 wheel 安装（不升级 numpy/opencv，避免破坏 torch）
install_local_ocr() {
    if "$PYTHON_BIN" -c "import rapidocr_onnxruntime" 2>/dev/null; then
        echo "[OK] RapidOCR 已可用"
        return 0
    fi
    local wheel_dir="$SCRIPT_DIR/vendor/ocr_wheels"
    if ! ls "$wheel_dir"/*.whl >/dev/null 2>&1; then
        echo "[警告] RapidOCR 未安装，且无 vendor/ocr_wheels；视频车牌识别不可用"
        return 1
    fi
    echo "[OCR] 从本地 wheel 安装 RapidOCR（不访问公网）..."
    "$PYTHON_BIN" -m pip install --no-index --find-links="$wheel_dir" --no-deps \
        rapidocr-onnxruntime onnxruntime pyclipper shapely six pyyaml tqdm \
        coloredlogs flatbuffers protobuf sympy mpmath packaging humanfriendly colorama \
        && echo "[OK] RapidOCR 已从本地 wheel 安装" \
        || echo "[警告] 本地 RapidOCR 安装失败，视频车牌识别不可用"
}

if [ "$IS_SERVICE" != "1" ]; then
    echo "[1/3] 检查依赖（跳过公网 pip，避免 DNS 卡住）..."
    install_local_ocr || true
else
    echo "[服务模式] 跳过依赖安装检查"
    install_local_ocr || true
fi

export FLASK_ENV=production
export PYTHONUNBUFFERED=1
export MODEL_DIR="${MODEL_DIR:-$SCRIPT_DIR/models}"
export OPENCV_FFMPEG_LOGLEVEL="${OPENCV_FFMPEG_LOGLEVEL:-8}"
export OPENCV_LOG_LEVEL="${OPENCV_LOG_LEVEL:-ERROR}"

# 唯一对外端口（与 conf/service.sh / config.SERVER_PORT 一致）
PORT=${PORT:-18080}
HOST=${HOST:-0.0.0.0}
export PORT
export HEIYAN_SERVER_PORT="$PORT"

print_access_urls() {
    echo "  本机(断网可用): http://127.0.0.1:${PORT}"
    echo "                 http://localhost:${PORT}"
    echo "  本机局域网IP:   http://${SERVER_LAN_IP}:${PORT}"
    local has_lan=0
    local ip
    for ip in $(hostname -I 2>/dev/null || true); do
        case "$ip" in
            127.*|169.254.*|*:*) continue ;;
        esac
        if [ "$ip" = "$SERVER_LAN_IP" ]; then
            has_lan=1
            continue
        fi
        if [ "$has_lan" -eq 0 ]; then
            echo "  其它网卡:       http://${ip}:${PORT}"
            has_lan=1
        else
            echo "                 http://${ip}:${PORT}"
        fi
    done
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
    print(f'  [警告] {MODEL_DIR} 目录下未找到 .pt/.onnx/.engine 模型')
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
