#!/bin/bash
# 黑烟检测系统启动脚本（GPU / RK3588 二合一）
# 本脚本在 conf/；业务根目录为上一级 backend/
#
# 部署约定：现场只上传 backend/（前端已用 Vite 打进 static/）
# 用法（在 backend/ 下）：
#   chmod +x start.sh service.sh conf/*.sh
#   ./start.sh                 # 前台
#   ./service.sh start         # 后台（若已配置）
#
# 环境变量：
#   BLACK_SMOKE_SERVICE=1  由 systemd 注入时跳过 pip
#   HEIYAN_SERVER_PORT / PORT  默认 18080
#   HEIYAN_DEPLOY_ROOT         可选，覆盖推荐路径提示

set -e

CONF_DIR="$(cd "$(dirname "$0")" && pwd)"
SCRIPT_DIR="$(cd "$CONF_DIR/.." && pwd)"
cd "$SCRIPT_DIR"

IS_SERVICE="${BLACK_SMOKE_SERVICE:-0}"
PORT="${HEIYAN_SERVER_PORT:-${PORT:-18080}}"
HOST="${HOST:-0.0.0.0}"
export PORT HEIYAN_SERVER_PORT="$PORT"

# 读取已持久化的平台（前端首次选择写入 conf/platform.json）
read_platform() {
    local f="$SCRIPT_DIR/conf/platform.json"
    [ -f "$f" ] || { echo ""; return; }
    # 不依赖 jq：简单提取 "platform": "gpu"|"rk3588"
    local p
    p="$(sed -n 's/.*"platform"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$f" | head -n1)"
    case "$p" in
        gpu|rk3588) echo "$p" ;;
        *) echo "" ;;
    esac
}

PLATFORM="$(read_platform)"

if [ "$PLATFORM" = "rk3588" ]; then
    EXPECTED_DIR="${HEIYAN_DEPLOY_ROOT:-/home/xx7x/server}/backend"
    TITLE="RK3588 NPU / .rknn"
elif [ "$PLATFORM" = "gpu" ]; then
    EXPECTED_DIR="${HEIYAN_DEPLOY_ROOT:-/home/xx7x/server}/backend"
    TITLE="GPU CUDA / .pt"
else
    EXPECTED_DIR="${HEIYAN_DEPLOY_ROOT:-$SCRIPT_DIR}"
    TITLE="平台未选择（启动后请在网页选择 GPU 或 RK3588）"
fi

if [ "$IS_SERVICE" != "1" ]; then
    echo "============================================"
    echo "  机动车黑烟检测系统 ($TITLE)"
    echo "============================================"
    echo "  当前目录: ${SCRIPT_DIR}"
    if [ -n "$EXPECTED_DIR" ] && [ "$SCRIPT_DIR" != "$EXPECTED_DIR" ]; then
        echo "  [提示] 推荐部署路径: ${EXPECTED_DIR}"
    fi
    if [ -z "$PLATFORM" ]; then
        echo "  [提示] conf/platform.json 尚未配置；服务可启动，但检测前须在前端选择平台"
    fi
fi

python_has_yolo() {
    local py="$1"
    [ -x "$py" ] || return 1
    "$py" -c "import torch; from ultralytics import YOLO" 2>/dev/null && return 0
    return 1
}

python_has_rknn() {
    local py="$1"
    [ -x "$py" ] || return 1
    "$py" -c "from rknnlite.api import RKNNLite" 2>/dev/null && return 0
    "$py" -c "from rknn.api import RKNN" 2>/dev/null && return 0
    return 1
}

resolve_python_gpu() {
    local candidates=() home="${HOME:-/home/xx7x}"
    command -v python3 >/dev/null 2>&1 && candidates+=("$(command -v python3)")
    command -v python >/dev/null 2>&1 && candidates+=("$(command -v python)")
    for p in \
        "/home/user/miniconda3/envs/gpu-smoke/bin/python" \
        "$home/miniconda3/envs/gpu-smoke/bin/python" \
        "$home/miniconda3/envs/yolo/bin/python" \
        "$home/anaconda3/envs/yolo/bin/python" \
        "$home/mambaforge/envs/yolo/bin/python" \
        "/opt/conda/envs/yolo/bin/python" \
        "${CONDA_PREFIX:-}/bin/python"
    do
        [ -n "$p" ] && [ -x "$p" ] && candidates+=("$p")
    done
    if command -v conda >/dev/null 2>&1; then
        local conda_py envn
        for envn in gpu-smoke yolo; do
            conda_py="$(conda run -n "$envn" which python 2>/dev/null || true)"
            [ -n "$conda_py" ] && candidates+=("$conda_py")
        done
    fi
    local seen="" c
    for c in "${candidates[@]}"; do
        case " $seen " in *" $c "*) continue ;; esac
        seen="$seen $c"
        if python_has_yolo "$c"; then
            echo "$c"
            return 0
        fi
    done
    return 1
}

resolve_python_rk() {
    local candidates=() home="${HOME:-/home/admin}"
    command -v python3 >/dev/null 2>&1 && candidates+=("$(command -v python3)")
    command -v python >/dev/null 2>&1 && candidates+=("$(command -v python)")
    for p in \
        "$home/miniconda3/envs/yolo/bin/python" \
        "$home/anaconda3/envs/yolo/bin/python" \
        "$home/mambaforge/envs/yolo/bin/python" \
        "/opt/conda/envs/yolo/bin/python" \
        "${CONDA_PREFIX:-}/bin/python"
    do
        [ -n "$p" ] && [ -x "$p" ] && candidates+=("$p")
    done
    if command -v conda >/dev/null 2>&1; then
        local conda_py
        conda_py="$(conda run -n yolo which python 2>/dev/null || true)"
        [ -n "$conda_py" ] && candidates+=("$conda_py")
    fi
    local seen="" c
    for c in "${candidates[@]}"; do
        case " $seen " in *" $c "*) continue ;; esac
        seen="$seen $c"
        if python_has_rknn "$c"; then
            echo "$c"
            return 0
        fi
    done
    return 1
}

resolve_python_any() {
    # 平台未选：优先能跑的环境（先 RK 再 GPU），仅用于把服务拉起来做平台选择
    local py
    py="$(resolve_python_rk || true)"
    [ -n "$py" ] && { echo "$py"; return 0; }
    py="$(resolve_python_gpu || true)"
    [ -n "$py" ] && { echo "$py"; return 0; }
    command -v python3 >/dev/null 2>&1 && { command -v python3; return 0; }
    command -v python >/dev/null 2>&1 && { command -v python; return 0; }
    return 1
}

PYTHON_BIN=""
if [ "$PLATFORM" = "gpu" ]; then
    PYTHON_BIN="$(resolve_python_gpu || true)"
    if [ -z "$PYTHON_BIN" ]; then
        echo "[错误] 未找到已安装 torch + ultralytics 的 Python"
        echo "  conda activate gpu-smoke  或  pip install torch ultralytics"
        exit 1
    fi
elif [ "$PLATFORM" = "rk3588" ]; then
    PYTHON_BIN="$(resolve_python_rk || true)"
    if [ -z "$PYTHON_BIN" ]; then
        echo "[错误] 未找到已安装 RKNN 的 Python"
        echo "  请安装 rknn-toolkit-lite2 / rknnlite，或 conda activate yolo"
        exit 1
    fi
else
    PYTHON_BIN="$(resolve_python_any || true)"
    if [ -z "$PYTHON_BIN" ]; then
        echo "[错误] 未找到可用 Python"
        exit 1
    fi
fi

echo "[OK] Python: $PYTHON_BIN"
"$PYTHON_BIN" -c "import sys; print(f'       版本: {sys.version.split()[0]}')" || true
if [ "$PLATFORM" = "gpu" ]; then
    "$PYTHON_BIN" -c "import torch; print(f'       CUDA: {torch.cuda.is_available()}  device={torch.cuda.get_device_name(0) if torch.cuda.is_available() else \"N/A\"}')" 2>/dev/null || true
fi

mkdir -p work_uploads uploads inbox outputs models logs data heiyan

if [ "$PLATFORM" = "rk3588" ]; then
    if ls models/*.rknn >/dev/null 2>&1; then
        echo "[OK] models/ 已有 .rknn 模型"
    else
        echo "[警告] models/ 下未找到 .rknn"
    fi
elif [ "$PLATFORM" = "gpu" ]; then
    if ls models/*.pt >/dev/null 2>&1; then
        echo "[OK] models/ 已有 .pt 模型"
    else
        echo "[警告] models/ 下未找到 .pt"
    fi
fi

install_local_ocr() {
    if "$PYTHON_BIN" -c "import rapidocr_onnxruntime" 2>/dev/null; then
        echo "[OK] RapidOCR 已可用"
        return 0
    fi
    local wheel_dir="$SCRIPT_DIR/vendor/ocr_wheels"
    if ! ls "$wheel_dir"/*.whl >/dev/null 2>&1; then
        echo "[提示] RapidOCR 未安装（可选）"
        return 1
    fi
    echo "[OCR] 从本地 wheel 安装 RapidOCR..."
    "$PYTHON_BIN" -m pip install --no-index --find-links="$wheel_dir" --no-deps \
        rapidocr-onnxruntime onnxruntime pyclipper shapely six pyyaml tqdm \
        coloredlogs flatbuffers protobuf sympy mpmath packaging humanfriendly colorama \
        && echo "[OK] RapidOCR 已安装" \
        || echo "[警告] RapidOCR 安装失败"
}

if [ "$IS_SERVICE" != "1" ]; then
    echo "[1/3] 检查依赖..."
    if [ -f conf/requirements.txt ]; then
        "$PYTHON_BIN" -m pip install -q -r conf/requirements.txt 2>/dev/null || \
            echo "[警告] 公共依赖安装失败，尝试继续..."
    fi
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

print_access_urls() {
    echo "  监听地址:       0.0.0.0:${PORT}（本机+局域网均可访问）"
    echo "  本机(断网可用): http://127.0.0.1:${PORT}"
    echo "                 http://localhost:${PORT}"
    local has_lan=0 ip
    for ip in $(hostname -I 2>/dev/null || true); do
        case "$ip" in
            127.*|169.254.*|*:*) continue ;;
        esac
        if [ "$has_lan" -eq 0 ]; then
            echo "  局域网:         http://${ip}:${PORT}"
            has_lan=1
        else
            echo "                 http://${ip}:${PORT}"
        fi
    done
    if [ "$has_lan" -eq 0 ]; then
        echo "  局域网: 当前未探测到网卡地址（监听仍为 0.0.0.0:${PORT}）"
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
    print(f'  [警告] {MODEL_DIR} 下未找到 .pt/.onnx/.engine/.rknn 模型')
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

# 确保 static 存在（前端 Vite build:prod 产物）
if [ ! -f static/index.html ]; then
    echo "[警告] 未找到 static/index.html — 请在开发机执行: cd frontend && npm run build:prod"
fi

exec "$PYTHON_BIN" app.py --host "$HOST" --port "$PORT" --no-boot-install
