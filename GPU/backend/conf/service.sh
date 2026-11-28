#!/bin/bash
# 黑烟检测后台服务管理（日志进文件，不占满 Xshell）
#
# 用法：
#   ./service.sh start      # 后台启动（可关 Xshell）
#   ./service.sh stop       # 停止
#   ./service.sh restart    # 重启
#   ./service.sh status     # 是否在跑 + 端口
#   ./service.sh log        # 看最近日志
#   ./service.sh follow     # 实时跟踪日志（Ctrl+C 只停跟踪，不停服务）
#
# 首次冷启动加载 CUDA 仍需几十秒属正常；之后保持后台运行即可。

set -e
# 本脚本在 conf/；业务根目录为上一级 backend/
CONF_DIR="$(cd "$(dirname "$0")" && pwd)"
SCRIPT_DIR="$(cd "$CONF_DIR/.." && pwd)"
cd "$SCRIPT_DIR"

HOST="${HOST:-0.0.0.0}"
# 唯一对外端口（五位）；禁止再使用 80 / 5000，避免双实例误访问
PORT="${PORT:-18080}"
# 历史遗留端口：启停时一律关掉其上的本服务进程
LEGACY_PORTS="80 5000"
PID_FILE="$SCRIPT_DIR/logs/black-smoke.pid"
LOG_FILE="$SCRIPT_DIR/logs/app.log"
# app.log 无轮转曾撑到 1GB+；启动时按体积归档，并限制保留份数
APP_LOG_MAX_MB="${APP_LOG_MAX_MB:-50}"
APP_LOG_KEEP="${APP_LOG_KEEP:-5}"
mkdir -p "$SCRIPT_DIR/logs"
# 与 config.SERVER_PORT 对齐
export PORT
export HEIYAN_SERVER_PORT="$PORT"

# 启动前：若 app.log 超过阈值则改名归档，并删掉过旧备份
rotate_app_log_if_needed() {
    local max_bytes keep f count
    max_bytes=$((APP_LOG_MAX_MB * 1024 * 1024))
    keep="$APP_LOG_KEEP"
    if [ -f "$LOG_FILE" ]; then
        local sz
        sz="$(wc -c <"$LOG_FILE" 2>/dev/null || echo 0)"
        if [ "${sz:-0}" -ge "$max_bytes" ]; then
            local stamp
            stamp="$(date +%Y%m%d_%H%M%S)"
            mv "$LOG_FILE" "${LOG_FILE}.${stamp}" 2>/dev/null || true
            echo "[日志] app.log 已超过 ${APP_LOG_MAX_MB}MB，已归档为 app.log.${stamp}"
        fi
    fi
    # 只保留最近 APP_LOG_KEEP 个 app.log.* 备份
    count=0
    # shellcheck disable=SC2012
    for f in $(ls -1t "$SCRIPT_DIR/logs"/app.log.* 2>/dev/null || true); do
        count=$((count + 1))
        if [ "$count" -gt "$keep" ]; then
            rm -f "$f" 2>/dev/null || true
        fi
    done
}

resolve_python() {
    local home="${HOME:-/root}"
    local candidates=(
        # 现场常见路径（xx7x / user / root）
        "/home/xx7x/miniconda3/envs/gpu-smoke/bin/python"
        "/home/xx7x/miniconda3/envs/yolo/bin/python"
        "/home/xx7x/anaconda3/envs/gpu-smoke/bin/python"
        "/home/xx7x/anaconda3/envs/yolo/bin/python"
        "/home/user/miniconda3/envs/gpu-smoke/bin/python"
        "/home/user/miniconda3/envs/yolo/bin/python"
        "$home/miniconda3/envs/gpu-smoke/bin/python"
        "$home/miniconda3/envs/yolo/bin/python"
        "$home/anaconda3/envs/gpu-smoke/bin/python"
        "$home/anaconda3/envs/yolo/bin/python"
        "$CONDA_PREFIX/bin/python"
        "$(command -v python3 2>/dev/null || true)"
        "$(command -v python 2>/dev/null || true)"
    )
    local c
    for c in "${candidates[@]}"; do
        [ -n "$c" ] && [ -x "$c" ] || continue
        if "$c" -c "import torch; from ultralytics import YOLO" 2>/dev/null; then
            echo "$c"
            return 0
        fi
    done
    return 1
}

# 探测本机局域网 IPv4（打印访问地址用；可用 HEIYAN_LAN_IP 强制指定）
resolve_lan_ip() {
    if [ -n "${HEIYAN_LAN_IP:-}" ]; then
        echo "$HEIYAN_LAN_IP"
        return 0
    fi
    local ip
    # 1) 默认路由出口地址（最贴近「别人怎么访问我」）
    ip="$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="src"){print $(i+1); exit}}')"
    case "$ip" in
        127.*|169.254.*|"") ;;
        *) echo "$ip"; return 0 ;;
    esac
    # 2) hostname -I 第一个非回环地址
    for ip in $(hostname -I 2>/dev/null || true); do
        case "$ip" in
            127.*|169.254.*|*:*) continue ;;
        esac
        echo "$ip"
        return 0
    done
    echo "127.0.0.1"
}

pids_on_port() {
    local p="$1"
    ss -lntp 2>/dev/null | grep ":${p} " | sed -n 's/.*pid=\([0-9]*\).*/\1/p' | sort -u
}

# 判定是否本黑烟服务（cmdline / cwd / 环境）
is_our_service_pid() {
    local pid="$1"
    local cmd cwd
    cmd="$(tr '\0' ' ' <"/proc/${pid}/cmdline" 2>/dev/null || true)"
    case "$cmd" in
        *app.py*|*boot_service*|*black-smoke*|*black_smoke*|*heiyan*|*server/backend*)
            return 0
            ;;
    esac
    cwd="$(readlink -f "/proc/${pid}/cwd" 2>/dev/null || true)"
    case "$cwd" in
        *server/backend*|*黑烟*) return 0 ;;
    esac
    # 旧端口上的 python/flask 默认也视为本服务（现场不应再有别的业务占 80/5000）
    if [ "${FORCE_FREE_LEGACY:-1}" = "1" ]; then
        case "$cmd" in
            *python*) return 0 ;;
        esac
    fi
    return 1
}

kill_pids_on_port() {
    local p="$1"
    local label="${2:-端口 $p}"
    local pid
    for pid in $(pids_on_port "$p"); do
        [ -n "$pid" ] || continue
        if is_our_service_pid "$pid"; then
            kill "$pid" 2>/dev/null || true
            sleep 0.3
            if kill -0 "$pid" 2>/dev/null; then
                kill -9 "$pid" 2>/dev/null || true
            fi
            echo "[OK] 已关闭${label}上的本服务进程 pid=$pid"
        else
            echo "[跳过] 端口 ${p} 上的非本服务进程 pid=$pid（未强杀）"
            tr '\0' ' ' <"/proc/${pid}/cmdline" 2>/dev/null || true
            echo
        fi
    done
    return 0
}

# 停掉可能自动拉起旧端口的 systemd 用户单元
disable_legacy_systemd() {
    if command -v systemctl >/dev/null 2>&1; then
        systemctl --user stop black-smoke 2>/dev/null || true
        systemctl --user disable black-smoke 2>/dev/null || true
        systemctl --user reset-failed black-smoke 2>/dev/null || true
        # 少数现场装过系统级
        systemctl stop black-smoke 2>/dev/null || true
        systemctl disable black-smoke 2>/dev/null || true
    fi
}

# 关掉历史 80/5000 上的本服务，保证只剩唯一 PORT
close_legacy_ports() {
    local lp
    for lp in $LEGACY_PORTS; do
        [ "$lp" = "$PORT" ] && continue
        kill_pids_on_port "$lp" "旧端口 ${lp}"
    done
}

is_running() {
    if [ -f "$PID_FILE" ]; then
        local pid
        pid="$(cat "$PID_FILE" 2>/dev/null || true)"
        if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
            return 0
        fi
    fi
    # 兜底：按端口找进程
    if command -v ss >/dev/null 2>&1; then
        ss -lntp 2>/dev/null | grep -q ":${PORT} " && return 0
    fi
    return 1
}

cmd_start() {
    # 先停 systemd 旧单元 + 清掉 80/5000，避免双实例
    disable_legacy_systemd
    close_legacy_ports

    if is_running; then
        echo "[已在运行] 端口 ${PORT} 已被占用，无需重复启动"
        close_legacy_ports
        cmd_status
        return 0
    fi

    local py="${PY:-}"
    if [ -z "$py" ]; then
        py="$(resolve_python || true)"
    fi
    if [ -z "$py" ] || [ ! -x "$py" ]; then
        echo "[错误] 未找到带 torch+ultralytics 的 Python"
        echo "请先查出路径后手动指定，例如："
        echo "  find /home /opt /usr -name conda.sh 2>/dev/null | head"
        echo "  ls /home/xx7x/*/envs/*/bin/python 2>/dev/null"
        echo "  PY=/实际路径/bin/python ./service.sh restart"
        exit 1
    fi

    export BLACK_SMOKE_SERVICE=1
    export PYTHONUNBUFFERED=1
    export MODEL_DIR="${MODEL_DIR:-$SCRIPT_DIR/models}"
    export OPENCV_FFMPEG_LOGLEVEL=8
    export OPENCV_LOG_LEVEL=ERROR

    local lan_ip
    lan_ip="$(resolve_lan_ip)"
    echo "[启动] Python: $py"
    echo "[启动] 日志:   $LOG_FILE"
    echo "[启动] 唯一端口: ${PORT}"
    echo "[启动] 本机:   http://127.0.0.1:${PORT}"
    echo "[启动] 访问:   http://${lan_ip}:${PORT}"
    echo "[启动] 车检:   http://${lan_ip}:${PORT}/heiyan/smoke/signal"
    echo "[提示] 首次加载 CUDA 约需 30～90 秒，可执行: ./service.sh follow"

    rotate_app_log_if_needed

    # 后台启动，标准输出/错误写入日志；断开 SSH 不退出
    nohup "$py" app.py --host "$HOST" --port "$PORT" --no-boot-install \
        >>"$LOG_FILE" 2>&1 &
    local pid=$!
    echo "$pid" >"$PID_FILE"

    # 最多等 90 秒探测端口就绪
    local i
    for i in $(seq 1 90); do
        if ss -lntp 2>/dev/null | grep -q ":${PORT} "; then
            # 启动竞态：systemd 可能又把 :5000 拉起来，再清一次
            close_legacy_ports
            echo "[OK] 服务已就绪 (pid=$pid, port=${PORT})"
            echo "     关 Xshell 不影响运行；看日志: ./service.sh log"
            if ss -lntp 2>/dev/null | grep -qE ':80 |:5000 '; then
                echo "[警告] 仍有旧端口监听，请执行："
                echo "  systemctl --user stop black-smoke; systemctl --user disable black-smoke"
                echo "  kill -9 \$(ss -lntp | sed -n 's/.*:5000 .*pid=\\([0-9]*\\).*/\\1/p')"
                ss -lntp 2>/dev/null | grep -E ':80 |:5000 ' || true
            fi
            return 0
        fi
        if ! kill -0 "$pid" 2>/dev/null; then
            echo "[失败] 进程已退出，请查看日志:"
            tail -n 40 "$LOG_FILE" 2>/dev/null || true
            rm -f "$PID_FILE"
            exit 1
        fi
        sleep 1
        if [ $((i % 10)) -eq 0 ]; then
            echo "  ... 仍在加载 CUDA/模型 (${i}s)"
        fi
    done

    echo "[警告] 90 秒内未检测到端口监听，进程仍在跑；请 ./service.sh follow 查看"
}

cmd_stop() {
    local stopped=0
    disable_legacy_systemd
    if [ -f "$PID_FILE" ]; then
        local pid
        pid="$(cat "$PID_FILE" 2>/dev/null || true)"
        if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
            kill "$pid" 2>/dev/null || true
            sleep 1
            if kill -0 "$pid" 2>/dev/null; then
                kill -9 "$pid" 2>/dev/null || true
            fi
            echo "[OK] 已停止 pid=$pid"
            stopped=1
        fi
        rm -f "$PID_FILE"
    fi
    # 清掉当前 PORT + 历史 80/5000 上的本服务
    local p before
    for p in "$PORT" $LEGACY_PORTS; do
        before="$(pids_on_port "$p")"
        kill_pids_on_port "$p" "端口 ${p}"
        [ -n "$before" ] && stopped=1
    done
    sleep 1
    if [ "$stopped" -eq 0 ]; then
        echo "[提示] 当前没有在运行的服务"
    fi
}

cmd_restart() {
    cmd_stop || true
    sleep 1
    cmd_start
}

cmd_status() {
    if is_running; then
        local pid=""
        [ -f "$PID_FILE" ] && pid="$(cat "$PID_FILE" 2>/dev/null || true)"
        local lan_ip
        lan_ip="$(resolve_lan_ip)"
        echo "[运行中] pid=${pid:-?}  port=${PORT}"
        ss -lntp 2>/dev/null | grep ":${PORT} " || true
        echo "  本机: http://127.0.0.1:${PORT}/"
        echo "  页面: http://${lan_ip}:${PORT}/"
        echo "  车检: http://${lan_ip}:${PORT}/heiyan/smoke/signal"
        echo "  日志: $LOG_FILE"
    else
        echo "[未运行] 期望唯一端口 ${PORT}"
    fi
    # 提醒是否还有旧端口残留
    local lp
    for lp in $LEGACY_PORTS; do
        if ss -lntp 2>/dev/null | grep -q ":${lp} "; then
            echo "[警告] 旧端口 ${lp} 仍有监听，请执行 ./service.sh stop 或手动排查："
            ss -lntp 2>/dev/null | grep ":${lp} " || true
        fi
    done
}

cmd_log() {
    if [ ! -f "$LOG_FILE" ]; then
        echo "暂无日志: $LOG_FILE"
        return 0
    fi
    tail -n "${1:-80}" "$LOG_FILE"
}

cmd_follow() {
    if [ ! -f "$LOG_FILE" ]; then
        echo "暂无日志，请先 ./service.sh start"
        exit 1
    fi
    echo "跟踪日志中（Ctrl+C 退出跟踪，服务继续跑）..."
    tail -n 30 -f "$LOG_FILE"
}

case "${1:-}" in
    start)   cmd_start ;;
    stop)    cmd_stop ;;
    restart) cmd_restart ;;
    status)  cmd_status ;;
    log)     cmd_log "${2:-80}" ;;
    follow)  cmd_follow ;;
    *)
        echo "用法: $0 {start|stop|restart|status|log|follow}"
        echo "  start    后台启动，日志写入 logs/app.log"
        echo "  stop     停止服务"
        echo "  restart  重启"
        echo "  status   查看是否运行"
        echo "  log      看最近 80 行日志（可 ./service.sh log 200）"
        echo "  follow   实时看日志（不停服务）"
        exit 1
        ;;
esac
