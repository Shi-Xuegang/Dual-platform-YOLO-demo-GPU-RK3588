#!/usr/bin/env bash
# RK3588 · 生成可读的 NPU 测试报告（写入 logs/npu_test_report.txt）
#
# 用法（在 backend 目录）：
#   chmod +x tools/gen_npu_test_report.sh
#   sudo ./tools/gen_npu_test_report.sh              # 建议 sudo，才能读 NPU load
#   ./tools/gen_npu_test_report.sh -s 30 -i 0.5      # 采样 30 秒，间隔 0.5s
#   ./tools/gen_npu_test_report.sh -o logs/my.txt
#
# 说明：
#   - ps/top 的 TTY 列若为「?」，表示进程无控制终端（后台服务正常），不是缺数据。
#   - 温度统一换算为摄氏度；不再输出毫摄氏度裸数。
#   - 请先保持检测/HTTP 监视在跑，再采样，否则 NPU 多为 0%。

set -euo pipefail

SAMPLE_SEC=60
INTERVAL=0.5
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
  sed -n '2,16p' "$0" | sed 's/^# //;s/^#//'
  exit 0
}

while getopts ":s:i:H:o:h" opt; do
  case "$opt" in
    s) SAMPLE_SEC="$OPTARG" ;;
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
[[ -z "$OUT" ]] && OUT="$LOG_DIR/npu_test_report.txt"

read_npu_raw() {
  if [[ -r "$NPU_LOAD" ]]; then
    cat "$NPU_LOAD" 2>/dev/null || true
  elif [[ -e "$NPU_LOAD" ]]; then
    echo "NPU_LOAD_PERMISSION_DENIED（请 sudo 运行本脚本）"
  else
    echo "NPU_LOAD_MISSING（$NPU_LOAD 不存在，检查 rknpu/debugfs）"
  fi
}

parse_npu_cores() {
  local raw="$1"
  local c0="NA" c1="NA" c2="NA"
  if [[ "$raw" =~ Core0:[[:space:]]*([0-9]+)% ]]; then c0="${BASH_REMATCH[1]}"; fi
  if [[ "$raw" =~ Core1:[[:space:]]*([0-9]+)% ]]; then c1="${BASH_REMATCH[1]}"; fi
  if [[ "$raw" =~ Core2:[[:space:]]*([0-9]+)% ]]; then c2="${BASH_REMATCH[1]}"; fi
  if [[ "$c0" == "NA" ]]; then
    local nums a=()
    nums=$(echo "$raw" | grep -oE '[0-9]+%?' | head -n 3 | tr -d '%' || true)
    # shellcheck disable=SC2206
    a=($nums)
    [[ ${#a[@]} -ge 1 ]] && c0="${a[0]}"
    [[ ${#a[@]} -ge 2 ]] && c1="${a[1]}"
    [[ ${#a[@]} -ge 3 ]] && c2="${a[2]}"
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

read_temp_c() {
  local t v type_f type
  local any=0
  for t in /sys/class/thermal/thermal_zone*/temp; do
    [[ -r "$t" ]] || continue
    v=$(cat "$t" 2>/dev/null || echo "")
    type_f="$(dirname "$t")/type"
    type=$(cat "$type_f" 2>/dev/null || echo thermal)
    if [[ "$v" =~ ^[0-9]+$ ]]; then
      printf "%s=%sC " "$type" "$((v / 1000))"
      any=1
    fi
  done
  if (( any == 0 )); then
    echo "NA（无法读取 thermal_zone）"
  else
    echo
  fi
}

{
  echo "===== NPU测试报告 $(date '+%Y-%m-%d %H:%M:%S') ====="
  echo
  echo "说明："
  echo "  - 本报告由 tools/gen_npu_test_report.sh 生成（可读温度/NPU/并发）。"
  echo "  - ps/top 中 TTY 列的「?」= 无控制终端（后台进程正常），不是缺测。"
  echo "  - NPU/频率读不到时写 NA，并附原因；不要与 TTY「?」混淆。"
  echo "  - 黑烟推理在 NPU；解码/OCR/编码在 CPU。top 看不到 NPU 属正常。"
  echo

  echo "===== 1) 运行配置 / API ====="
  echo "--- /api/system/env ---"
  curl -sS --max-time 3 "$HOST/api/system/env" 2>/dev/null || echo "curl_failed"
  echo
  echo "--- /api/system/health ---"
  curl -sS --max-time 3 "$HOST/api/system/health" 2>/dev/null || echo "curl_failed"
  echo
  echo "--- /api/config/features ---"
  curl -sS --max-time 3 "$HOST/api/config/features" 2>/dev/null || echo "curl_failed"
  echo
  echo

  echo "===== 2) 配置快照(本地) ====="
  if [[ -f "$BACKEND_DIR/config.py" ]]; then
    grep -E '^RKNN_CORE_COUNT|^RKNN_LOAD_MODE|^RKNN_ROLE_CORES|^CV2_NUM_THREADS|^DETECT_CPU_COUNT' \
      "$BACKEND_DIR/config.py" 2>/dev/null || true
  fi
  if [[ -f "$BACKEND_DIR/conf/exchange_config.json" ]]; then
    echo "--- exchange_config 关键字段 ---"
    grep -E 'maxInferConcurrent|rknnLoadMode|detectEnabled|videoDetectTimeoutSec' \
      "$BACKEND_DIR/conf/exchange_config.json" 2>/dev/null || true
  fi
  echo

  echo "===== 3) 系统快照(测前) ====="
  echo "-- free --"
  free -h 2>/dev/null || true
  echo "-- 温度(℃) --"
  read_temp_c
  echo "-- NPU load 原始 --"
  read_npu_raw
  echo "-- NPU 频率 --"
  echo "$(read_npu_freq_mhz) MHz（NA=读不到 cur_freq）"
  echo "-- 业务相关进程(前 10，TTY「?」属正常) --"
  echo "USER PID %CPU %MEM RSS(KB) TTY STAT CMD"
  ps -eo user,pid,pcpu,pmem,rss,tty,stat,cmd --sort=-pcpu 2>/dev/null \
    | grep -E '[p]ython|rknn|app\.py' | head -n 10 \
    || echo "(无匹配进程)"
  echo

  echo "===== 4) NPU 三核采样(约 ${SAMPLE_SEC}s, 每 ${INTERVAL}s) 请保持检测在跑 ====="
  echo "# ts core0(%) core1(%) core2(%) freq_mhz raw"
  TMP_SAMPLE="$(mktemp)"
  END_TS=$(( $(date +%s) + SAMPLE_SEC ))
  while (( $(date +%s) < END_TS )); do
    raw=$(read_npu_raw)
    read -r c0 c1 c2 <<<"$(parse_npu_cores "$raw")"
    freq=$(read_npu_freq_mhz)
    ts=$(date '+%Y-%m-%d %H:%M:%S')
    line="$ts $c0 $c1 $c2 $freq ${raw//$'\n'/ | }"
    echo "$line"
    echo "$line" >>"$TMP_SAMPLE"
    sleep "$INTERVAL"
  done

  echo
  echo "-- NPU采样摘要 --"
  total=$(wc -l <"$TMP_SAMPLE" | tr -d ' ')
  echo "采样行数: $total"
  echo "---- 前10行 ----"
  head -n 10 "$TMP_SAMPLE" || true
  echo "---- 后10行 ----"
  tail -n 10 "$TMP_SAMPLE" || true

  # 粗算平均（仅数字）
  awk '
    BEGIN{n=0;s0=0;s1=0;s2=0}
    $2 ~ /^[0-9]+$/ && $3 ~ /^[0-9]+$/ && $4 ~ /^[0-9]+$/ {
      s0+=$2; s1+=$3; s2+=$4; n++
    }
    END{
      if(n>0)
        printf "平均占用: Core0=%.1f%% Core1=%.1f%% Core2=%.1f%% (有效样本 %d)\n", s0/n, s1/n, s2/n, n
      else
        print "平均占用: NA（无有效数字样本；若全是 NA 请 sudo 或检查驱动）"
    }
  ' "$TMP_SAMPLE"
  rm -f "$TMP_SAMPLE"
  echo

  echo "===== 5) 系统快照(测后) ====="
  echo "-- free --"
  free -h 2>/dev/null || true
  echo "-- 温度(℃) --"
  read_temp_c
  echo "-- 磁盘 --"
  df -h / 2>/dev/null || true
  if [[ -d "$BACKEND_DIR/outputs" ]]; then
    du -sh "$BACKEND_DIR/outputs" 2>/dev/null || true
  fi
  echo

  echo "===== 6) 服务日志摘录([RKNN]/[Engine]/[InferPool]) ====="
  SVC_LOG="$LOG_DIR/service.log"
  if [[ -f "$SVC_LOG" ]]; then
    # 去掉历史 NHWC 刷屏行，只留有用摘要
    grep -E '\[RKNN\]|\[Engine\]|\[InferPool\]|\[Detection\]' "$SVC_LOG" 2>/dev/null \
      | grep -v 'need NHWC data format' \
      | grep -v 'data format and data buffer will be changed' \
      | tail -n 80 \
      || echo "(无匹配日志行)"
  else
    echo "(无 $SVC_LOG)"
  fi
  echo

  echo "===== 7) 手工补两行(浏览器) ====="
  echo "页面显示推理FPS: ________"
  echo "预览是否出现黑烟框: 有 / 无"
  echo
  echo "===== 报告结束 $(date '+%Y-%m-%d %H:%M:%S') ====="
} | tee "$OUT"

echo
echo "已写入: $OUT"
echo "若 NPU 为 NA/PERMISSION_DENIED：sudo $0 $*"
