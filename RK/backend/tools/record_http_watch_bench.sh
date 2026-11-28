#!/usr/bin/env bash
# RK3588 · HTTP 监视全方位压测日志（格式对齐 GPU 的 parallel3_*.log）
#
# 每隔 INTERVAL 秒采样一次，写入 logs/http_watch_bench_时间戳.log
# 每段包含：NPU 三核、CPU/内存、业务进程、离线队列、HTTP 监视状态
#
# 用法（在 backend 目录，建议另开终端，业务服务保持运行）：
#   chmod +x tools/record_http_watch_bench.sh
#   ./tools/record_http_watch_bench.sh
#   ./tools/record_http_watch_bench.sh -i 2
#   ./tools/record_http_watch_bench.sh -H http://127.0.0.1:18080 -i 2
#   sudo ./tools/record_http_watch_bench.sh    # 若读不到 NPU load，用 sudo
#
# 测法建议：
#   1) 先启动本脚本开始记日志
#   2) 浏览器打开 HTTP 监视，按需启 01/02/03
#   3) 跑完 Ctrl+C 停脚本，把 logs/http_watch_bench_*.log 拿回来分析
#
# 字段约定：
#   - NPU/频率读不到时写 NA（附原因），不要写成「?」以免与 ps TTY 列混淆
#   - ps 输出里 TTY「?」= 无控制终端，后台服务正常

set -euo pipefail

INTERVAL=2
HOST="${HEIYAN_BENCH_HOST:-http://127.0.0.1:18080}"
OUT=""
NPU_LOAD="/sys/kernel/debug/rknpu/load"
FREQ_CANDIDATES=(
  "/sys/class/devfreq/fdab0000.npu/cur_freq"
  "/sys/class/devfreq/fde40000.npu/cur_freq"
  "/sys/devices/platform/fde40000.npu/devfreq/fde40000.npu/cur_freq"
  "/sys/devices/platform/fdab0000.npu/devfreq/fdab0000.npu/cur_freq"
)

usage() {
  sed -n '2,24p' "$0" | sed 's/^# //;s/^#//'
  exit 0
}

while getopts ":i:H:o:h" opt; do
  case "$opt" in
    i) INTERVAL="$OPTARG" ;;
    H) HOST="$OPTARG" ;;
    o) OUT="$OPTARG" ;;
    h) usage ;;
    *) usage ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
LOG_DIR="$BACKEND_DIR/logs"
mkdir -p "$LOG_DIR"

if [[ -z "$OUT" ]]; then
  OUT="$LOG_DIR/http_watch_bench_$(date '+%Y%m%d_%H%M%S').log"
fi

curl_get() {
  local url="$1"
  curl -sS --max-time 3 "$url" 2>/dev/null || echo "{\"status\":\"error\",\"message\":\"curl_failed\",\"url\":\"$url\"}"
}

read_npu_raw() {
  if [[ -r "$NPU_LOAD" ]]; then
    cat "$NPU_LOAD" 2>/dev/null || true
  elif [[ -e "$NPU_LOAD" ]]; then
    echo "NPU_LOAD_PERMISSION_DENIED (try: sudo $0)"
  else
    echo "NPU_LOAD_MISSING ($NPU_LOAD)"
  fi
}

parse_npu_cores() {
  local raw="$1"
  local c0="NA" c1="NA" c2="NA"
  if [[ "$raw" =~ Core0:[[:space:]]*([0-9]+)% ]]; then c0="${BASH_REMATCH[1]}"; fi
  if [[ "$raw" =~ Core1:[[:space:]]*([0-9]+)% ]]; then c1="${BASH_REMATCH[1]}"; fi
  if [[ "$raw" =~ Core2:[[:space:]]*([0-9]+)% ]]; then c2="${BASH_REMATCH[1]}"; fi
  if [[ "$c0" == "NA" ]]; then
    local nums
    nums=$(echo "$raw" | grep -oE '[0-9]+%?' | head -n 3 | tr -d '%' || true)
    local a=()
    # shellcheck disable=SC2206
    a=($nums)
    [[ ${#a[@]} -ge 1 ]] && c0="${a[0]}"
    [[ ${#a[@]} -ge 2 ]] && c1="${a[1]}"
    [[ ${#a[@]} -ge 3 ]] && c2="${a[2]}"
  fi
  # 权限/缺失时保持 NA
  if [[ "$raw" == NPU_LOAD_* ]]; then
    echo "NA NA NA"
    return 0
  fi
  echo "$c0 $c1 $c2"
}

read_npu_freq_mhz() {
  local p hz
  for p in "${FREQ_CANDIDATES[@]}"; do
    if [[ -r "$p" ]]; then
      hz=$(cat "$p" 2>/dev/null || echo 0)
      if [[ "$hz" =~ ^[0-9]+$ ]] && (( hz > 0 )); then
        echo $(( hz / 1000000 ))
        return 0
      fi
    fi
  done
  echo "NA"
}

read_cpu_brief() {
  local ncores
  ncores=$(nproc 2>/dev/null || echo "NA")
  local a1 a2
  a1=$(grep '^cpu ' /proc/stat)
  sleep 0.15
  a2=$(grep '^cpu ' /proc/stat)
  local u1 n1 s1 i1 w1 u2 n2 s2 i2 w2
  # shellcheck disable=SC2086
  set -- $a1; u1=$2; n1=$3; s1=$4; i1=$5; w1=${6:-0}
  # shellcheck disable=SC2086
  set -- $a2; u2=$2; n2=$3; s2=$4; i2=$5; w2=${6:-0}
  local t1=$((u1+n1+s1+i1+w1))
  local t2=$((u2+n2+s2+i2+w2))
  local idle1=$((i1+w1)) idle2=$((i2+w2))
  local td=$((t2-t1)) id=$((idle2-idle1))
  local pct="NA"
  if (( td > 0 )); then
    pct=$(( (100 * (td - id)) / td ))
  fi
  echo "cpu_cores=${ncores} cpu_util_approx=${pct}%"
}

read_temp_brief() {
  local t any=0
  for t in /sys/class/thermal/thermal_zone*/temp; do
    [[ -r "$t" ]] || continue
    local v type_f type
    v=$(cat "$t" 2>/dev/null || echo "")
    type_f="$(dirname "$t")/type"
    type=$(cat "$type_f" 2>/dev/null || echo thermal)
    if [[ "$v" =~ ^[0-9]+$ ]]; then
      echo -n "${type}:$((v/1000))C "
      any=1
    fi
  done
  if (( any == 0 )); then
    echo "NA(thermal)"
  else
    echo
  fi
}

find_app_procs() {
  echo "# note: TTY=? means no controlling terminal (normal for background services)"
  ps -eo pid,pcpu,pmem,rss,tty,cmd --sort=-rss 2>/dev/null \
    | grep -E '[p]ython.*(app\.py|black-smoke|heiyan)|[r]knn' \
    | head -n 8 \
    || ps -eo pid,pcpu,pmem,rss,tty,cmd --sort=-rss 2>/dev/null \
      | grep -E '[p]ython' \
      | head -n 5 \
      || echo "(no python process matched)"
}

write_header() {
  {
    echo "############################################################"
    echo "# RK3588 HTTP 监视压测日志"
    echo "# started: $(date '+%Y-%m-%d %H:%M:%S')"
    echo "# host: $HOST"
    echo "# interval_sec: $INTERVAL"
    echo "# backend: $BACKEND_DIR"
    echo "# uname: $(uname -a 2>/dev/null || true)"
    echo "# nproc: $(nproc 2>/dev/null || true)"
    echo "# note: NPU=3 cores; maxInferConcurrent 默认 1~3（前端/系统配置可改）"
    echo "# note: NA=读不到；ps TTY「?」=无控制终端（正常），二者含义不同"
    echo "############################################################"
    echo
    echo "==== BOARD SNAPSHOT ===="
    echo "--- npu raw ---"
    read_npu_raw
    echo "--- cpu ---"
    read_cpu_brief
    lscpu 2>/dev/null | grep -E 'Model name|CPU\(s\)|Thread|Core|Socket|Architecture|CPU max MHz|BogoMIPS' || true
    echo "--- mem ---"
    free -h 2>/dev/null || true
    echo "--- temp(C) ---"
    read_temp_brief
    echo "--- api health ---"
    curl_get "$HOST/api/system/health"
    echo
    curl_get "$HOST/api/system/env"
    echo
    curl_get "$HOST/api/config/features"
    echo
    echo
  } | tee -a "$OUT"
}

sample_once() {
  local ts raw c0 c1 c2 freq avg
  ts=$(date '+%Y-%m-%d %H:%M:%S')
  raw=$(read_npu_raw)
  read -r c0 c1 c2 <<<"$(parse_npu_cores "$raw")"
  freq=$(read_npu_freq_mhz)
  avg="NA"
  if [[ "$c0" =~ ^[0-9]+$ && "$c1" =~ ^[0-9]+$ && "$c2" =~ ^[0-9]+$ ]]; then
    avg=$(( (c0 + c1 + c2) / 3 ))
  fi

  {
    echo "==== $ts ===="
    echo "timestamp, platform, npu_core0 [%], npu_core1 [%], npu_core2 [%], npu_avg [%], npu_freq_mhz, npu_raw"
    echo "$ts, RK3588, ${c0} %, ${c1} %, ${c2} %, ${avg} %, ${freq}, ${raw//$'\n'/ | }"
    echo "pid, pcpu, pmem, rss_kb, tty, cmd"
    find_app_procs
    echo "--- cpu/mem ---"
    uptime 2>/dev/null || true
    read_cpu_brief
    free -h 2>/dev/null || true
    echo "--- temp(C) ---"
    read_temp_brief
    echo "--- monitor_api ---"
    curl_get "$HOST/api/system/monitor"
    echo
    echo "--- queue ---"
    curl_get "$HOST/api/offline-queue/status"
    echo
    echo
    curl_get "$HOST/api/http-watch/status"
    echo
    echo
  } | tee -a "$OUT"
}

echo "日志文件: $OUT"
echo "采样间隔: ${INTERVAL}s   API: $HOST"
echo "先开本脚本，再在页面启动 HTTP 监视 01/02/03；Ctrl+C 结束"
echo "若 NPU 为 NA 或 PERMISSION_DENIED，请: sudo $0 $*"
echo "----------------------------------------"

write_header
trap 'echo; echo "# stopped: $(date "+%Y-%m-%d %H:%M:%S")" | tee -a "$OUT"; echo "已保存: $OUT"; exit 0' INT TERM

while true; do
  sample_once
  sleep "$INTERVAL"
done
