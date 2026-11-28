#!/usr/bin/env bash
# U 盘插入后自动挂载到 /mnt/usb*（UTF-8）
# 用法：
#   bash conf/automount_usb.sh              # 扫描并挂载所有未挂载可移动分区
#   bash conf/automount_usb.sh /dev/sdc1    # 挂载指定分区
set -euo pipefail

DEV="${1:-}"
MNT_BASE="/mnt/usb"

_mount_one() {
  local src="$1"
  local fstype
  fstype=$(lsblk -no FSTYPE "$src" | head -1 | tr -d '[:space:]')
  local cur
  cur=$(lsblk -no MOUNTPOINT "$src" | head -1 | tr -d '[:space:]')
  if [[ -n "$cur" ]]; then
    echo "已挂载: $src -> $cur"
    return 0
  fi
  [[ -z "$fstype" ]] && fstype="vfat"
  local label
  label=$(lsblk -no LABEL "$src" | head -1 | tr -d '[:space:]')
  local name
  name=$(basename "$src")
  # 有卷标则挂到 /mnt/usb_卷标，避免多出一个空的「U盘·usb」
  local lab="${label:-$name}"
  lab=$(echo "$lab" | tr -c 'A-Za-z0-9._-' '_')
  local mnt="/mnt/usb_${lab}"
  if [[ -z "$label" ]] && ! mountpoint -q "$MNT_BASE" 2>/dev/null; then
    mnt="$MNT_BASE"
  fi
  mkdir -p "$mnt"
  local opts
  case "$fstype" in
    vfat|msdos|umsdos) opts="iocharset=utf8,codepage=936,errors=continue" ;;
    exfat) opts="iocharset=utf8" ;;
    ntfs|ntfs3) opts="iocharset=utf8" ;;
    *) opts="iocharset=utf8,codepage=936" ;;
  esac
  echo "挂载 $src ($fstype) -> $mnt"
  if [[ "$fstype" == "fuseblk" ]]; then
    mount -o "utf8,locale=zh_CN.UTF-8" "$src" "$mnt"
  else
    mount -t "$fstype" -o "$opts" "$src" "$mnt"
  fi
  ls -1 "$mnt" | head -n 10 || true
}

if [[ -n "$DEV" ]]; then
  _mount_one "$DEV"
  exit 0
fi

# 扫描：RM=1 且未挂载的分区
mapfile -t PARTS < <(lsblk -pn -o NAME,TYPE,RM,FSTYPE,MOUNTPOINT | awk '
  $2=="part" && $3=="1" && $4!="" && $5=="" { print $1 }
')
if [[ ${#PARTS[@]} -eq 0 ]]; then
  echo "没有待挂载的可移动分区"
  exit 0
fi
for p in "${PARTS[@]}"; do
  _mount_one "$p" || echo "失败: $p"
done
