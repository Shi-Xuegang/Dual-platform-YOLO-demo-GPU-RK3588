#!/usr/bin/env bash
# RK3588 NPU 三核实时监控（需在板子上以 root 或可访问 debugfs 的权限运行）
# 用法：
#   sudo bash tools/monitor_npu.sh
#   sudo bash tools/monitor_npu.sh -i 0.5          # 刷新间隔秒
#   sudo bash tools/monitor_npu.sh -l npu.log      # 同时写日志
#   sudo bash tools/monitor_npu.sh -o             # 只打一行摘要（适合管道）

set -euo pipefail

INTERVAL=0.5
LOG_FILE=""
ONE_LINE=0
LOAD_PATH="/sys/kernel/debug/rknpu/load"
FREQ_CANDIDATES=(
  "/sys/class/devfreq/fdab0000.npu/cur_freq"
  "/sys/class/devfreq/fde40000.npu/cur_freq"
  "/sys/devices/platform/fde40000.npu/devfreq/fde40000.npu/cur_freq"
)

usage() {
  sed -n '2,8p' "$0" | sed 's/^# //;s/^#//'
  exit 0
}

while getopts ":i:l:oh" opt; do
  case "$opt" in
    i) INTERVAL="$OPTARG" ;;
    l) LOG_FILE="$OPTARG" ;;
    o) ONE_LINE=1 ;;
    h) usage ;;
    *) usage ;;
  esac
done

need_root_hint() {
  echo "[!] 读不到 $LOAD_PATH"
  echo "    1) 确认在 RK3588 上，且已加载 rknpu 驱动：lsmod | grep rknpu"
  echo "    2) 挂载 debugfs：mount | grep debugfs || sudo mount -t debugfs none /sys/kernel/debug"
  echo "    3) 用 root：sudo bash $0"
  exit 1
}

read_load_raw() {
  if [[ -r "$LOAD_PATH" ]]; then
    cat "$LOAD_PATH" 2>/dev/null || true
  elif [[ -e "$LOAD_PATH" ]]; then
    # 文件存在但无读权限
    return 1
  else
    return 1
  fi
}

read_freq_mhz() {
  local p
  for p in "${FREQ_CANDIDATES[@]}"; do
    if [[ -r "$p" ]]; then
      local hz
      hz=$(cat "$p" 2>/dev/null || echo 0)
      if [[ "$hz" =~ ^[0-9]+$ ]] && (( hz > 0 )); then
        echo $(( hz / 1000000 ))
        return 0
      fi
    fi
  done
  echo "NA"
}

bar() {
  # $1 = 0-100
  local n=$1
  (( n < 0 )) && n=0
  (( n > 100 )) && n=100
  local filled=$(( n / 5 ))
  local empty=$(( 20 - filled ))
  local s=""
  local i
  for ((i=0; i<filled; i++)); do s+="#"; done
  for ((i=0; i<empty; i++)); do s+="-"; done
  printf "[%s] %3d%%" "$s" "$n"
}

parse_cores() {
  # 输入原始行，输出 "c0 c1 c2"
  local raw="$1"
  local c0=0 c1=0 c2=0
  if [[ "$raw" =~ Core0:[[:space:]]*([0-9]+)% ]]; then c0="${BASH_REMATCH[1]}"; fi
  if [[ "$raw" =~ Core1:[[:space:]]*([0-9]+)% ]]; then c1="${BASH_REMATCH[1]}"; fi
  if [[ "$raw" =~ Core2:[[:space:]]*([0-9]+)% ]]; then c2="${BASH_REMATCH[1]}"; fi
  echo "$c0 $c1 $c2"
}

RAW=$(read_load_raw || true)
if [[ -z "${RAW:-}" ]]; then
  need_root_hint
fi

echo "==== RK3588 NPU 监控 ===="
echo "源: $LOAD_PATH"
echo "间隔: ${INTERVAL}s   Ctrl+C 退出"
echo "提示: 检测运行时 NPU 才应跳动；空闲 0% 正常；频率 NA=读不到 cur_freq"
echo "加载模式优先 exchange_config.rknnLoadMode（single=分核并行 / auto=三核调度）"
echo "并行路上限: exchange_config.maxInferConcurrent（1~3，前端系统配置可改）"
echo "------------------------"

[[ -n "$LOG_FILE" ]] && echo "# ts core0 core1 core2 freq_mhz raw" >"$LOG_FILE"

while true; do
  RAW=$(read_load_raw || echo "")
  if [[ -z "$RAW" ]]; then
    echo "$(date '+%H:%M:%S') 读 load 失败（权限/驱动？）"
    sleep "$INTERVAL"
    continue
  fi
  read -r C0 C1 C2 <<<"$(parse_cores "$RAW")"
  FREQ=$(read_freq_mhz)
  TS=$(date '+%Y-%m-%d %H:%M:%S')
  AVG=$(( (C0 + C1 + C2) / 3 ))

  if [[ "$ONE_LINE" -eq 1 ]]; then
    LINE="$TS  C0=${C0}% C1=${C1}% C2=${C2}% avg=${AVG}% freq=${FREQ}MHz"
    echo "$LINE"
  else
    clear 2>/dev/null || true
    echo "==== RK3588 NPU  $(date '+%H:%M:%S') ===="
    echo "频率: ${FREQ} MHz"
    echo "原始: $RAW"
    echo
    printf "Core0 "; bar "$C0"; echo
    printf "Core1 "; bar "$C1"; echo
    printf "Core2 "; bar "$C2"; echo
    echo
    printf "平均 "; bar "$AVG"; echo
    echo
    echo "判读:"
    if (( C0==0 && C1==0 && C2==0 )); then
      echo "  三核全 0% → 当前无 NPU 推理，或任务卡在 CPU/解码/预处理"
    elif (( C0>0 && C1==0 && C2==0 )); then
      echo "  仅 Core0 忙 → 单路 single 绑核正常；三路并行时应分别看到 Core0/1/2"
    elif (( C0>0 && C1>0 && C2>0 )); then
      echo "  三核都有负载 → NPU 在被调用；若仍慢，瓶颈多半在解码/预处理/落盘而非 NPU"
    else
      echo "  部分核有负载 → 对照系统配置 rknnLoadMode / maxInferConcurrent"
    fi
  fi

  if [[ -n "$LOG_FILE" ]]; then
    echo "$TS $C0 $C1 $C2 $FREQ $RAW" >>"$LOG_FILE"
  fi
  sleep "$INTERVAL"
done
