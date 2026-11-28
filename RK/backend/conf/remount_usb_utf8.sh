#!/usr/bin/env bash
# 将已挂载的 U 盘按 UTF-8 重新挂载，修复中文文件夹显示为 ??
# 用法（在 GPU 服务器 backend 目录）：
#   bash conf/remount_usb_utf8.sh
#   bash conf/remount_usb_utf8.sh /dev/sdb1 /mnt/usb
set -euo pipefail

DEV="${1:-}"
MNT="${2:-/mnt/usb}"

if [[ -z "$DEV" ]]; then
  # 自动：找已挂到 /mnt /media /run/media 的 sd* 分区
  mapfile -t CANDS < <(lsblk -pn -o NAME,TYPE,FSTYPE,MOUNTPOINT | awk '
    $2=="part" && $4!="" && ($4 ~ /^\/mnt\// || $4 ~ /^\/media\// || $4 ~ /^\/run\/media\//) {
      print $1 "|" $3 "|" $4
    }')
  if [[ ${#CANDS[@]} -eq 0 ]]; then
    echo "未发现已挂载 U 盘。请先："
    echo "  lsblk"
    echo "  sudo mkdir -p /mnt/usb"
    echo "  sudo mount -t vfat -o iocharset=utf8,codepage=936 /dev/sdb1 /mnt/usb"
    exit 1
  fi
else
  FSTYPE=$(lsblk -no FSTYPE "$DEV" | head -1 | tr -d '[:space:]')
  CUR=$(lsblk -no MOUNTPOINT "$DEV" | head -1 | tr -d '[:space:]')
  CANDS=("${DEV}|${FSTYPE}|${CUR:-$MNT}")
fi

for row in "${CANDS[@]}"; do
  IFS='|' read -r src fstype mnt <<< "$row"
  [[ -z "$src" || -z "$mnt" ]] && continue
  fstype="${fstype:-vfat}"
  case "$fstype" in
    vfat|msdos|umsdos) OPTS="iocharset=utf8,codepage=936,errors=continue" ;;
    exfat) OPTS="iocharset=utf8" ;;
    ntfs|ntfs3) OPTS="iocharset=utf8" ;;
    *) OPTS="iocharset=utf8,codepage=936" ;;
  esac
  echo "==> $src ($fstype) @ $mnt"
  echo "    umount + mount -o $OPTS"
  sudo umount "$mnt" || true
  if [[ "$fstype" == "fuseblk" ]]; then
    sudo mount -o "utf8,locale=zh_CN.UTF-8" "$src" "$mnt"
  else
    sudo mount -t "$fstype" -o "$OPTS" "$src" "$mnt"
  fi
  echo "    OK. 示例："
  ls -1 "$mnt" | head -n 15 || true
done

echo
echo "完成后回到页面点「刷新」。"
