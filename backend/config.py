"""黑烟检测系统配置"""
import os
import re
import sys
import json
import glob

# 确定基础目录（多种策略确保在不同运行方式下都能正确解析）
def _resolve_base_dir():
    """确定项目根目录（backend目录）"""
    # 策略1: 使用当前文件所在目录
    file_dir = os.path.dirname(os.path.realpath(__file__))
    
    # 策略2: 使用sys.argv[0]（如果是直接运行脚本）
    if sys.argv and len(sys.argv) > 0:
        exe_dir = os.path.dirname(os.path.realpath(sys.argv[0]))
        # 如果sys.argv[0]指向的路径包含config.py或app.py，使用其所在目录
        if os.path.isfile(os.path.join(exe_dir, 'config.py')) or \
           os.path.isfile(os.path.join(exe_dir, 'app.py')):
            return exe_dir
    
    # 策略3: 检查文件目录是否包含app.py和config.py
    if os.path.isfile(os.path.join(file_dir, 'app.py')):
        return file_dir
    
    # 策略4: 使用当前工作目录
    cwd = os.getcwd()
    if os.path.isfile(os.path.join(cwd, 'app.py')) or \
       os.path.isfile(os.path.join(cwd, 'config.py')):
        return cwd
    
    # 兜底: 返回文件所在目录
    return file_dir

BASE_DIR = _resolve_base_dir()

# 业务包在 core/，配置在 conf/；保证 from services / from engines 仍可用
_CORE_DIR = os.path.join(BASE_DIR, "core")
_CONF_DIR = os.path.join(BASE_DIR, "conf")
for _p in (_CORE_DIR, BASE_DIR, _CONF_DIR):
    if _p and _p not in sys.path:
        sys.path.insert(0, _p)

CONF_DIR = _CONF_DIR
CORE_DIR = _CORE_DIR


def conf_path(filename: str) -> str:
    """配置文件路径：优先 conf/，兼容旧版根目录散落文件。"""
    name = str(filename or "").lstrip("/\\")
    preferred = os.path.join(CONF_DIR, name)
    legacy = os.path.join(BASE_DIR, name)
    if os.path.isfile(preferred) or not os.path.isfile(legacy):
        return preferred
    return legacy


# uploads/ 仅存放对接/联调用的样例视频，页面上传不再写入此处
SAMPLE_VIDEO_DIR = os.path.join(BASE_DIR, 'uploads')
# 页面「上传视频」临时落盘目录，检测收尾后删除原片
WORK_UPLOAD_DIR = os.path.join(BASE_DIR, 'work_uploads')
# 服务器选片收件箱：U 盘文件可拷到此处，或把 U 盘挂载路径写进 conf/server_media.json
INBOX_DIR = os.path.join(BASE_DIR, 'inbox')
# 兼容旧代码中的 UPLOAD_DIR 名称：指向临时上传目录
UPLOAD_DIR = WORK_UPLOAD_DIR
OUTPUT_DIR = os.path.join(BASE_DIR, 'outputs')

# 推荐部署路径（提示用；运行仍以 BASE_DIR 为准）。可按平台环境变量覆盖。
DEPLOY_ROOT = os.environ.get("HEIYAN_DEPLOY_ROOT", "/home/xx7x/server")
DEPLOY_BACKEND_DIR = os.path.join(DEPLOY_ROOT, "backend")
# 局域网提示 IP：优先环境变量；未设置则启动时按网卡探测，不再写死 GPU 机 192.168.40.160。
# 服务监听始终为 0.0.0.0:SERVER_PORT（见 app / start.sh）。
_SERVER_LAN_IP_ENV = (os.environ.get("HEIYAN_LAN_IP") or "").strip()
SERVER_LAN_IP = _SERVER_LAN_IP_ENV or "0.0.0.0"
# 现场唯一业务端口（五位，避开 80/5000）；可用 HEIYAN_SERVER_PORT 或 PORT 覆盖
SERVER_PORT = int(os.environ.get("HEIYAN_SERVER_PORT") or os.environ.get("PORT") or 18080)

# 配置文件路径（用于持久化保存YOLO配置）
CONFIG_FILE = conf_path('yolo_config.json')

# 模型目录 - 相对于系统根目录的models文件夹
# 优先使用环境变量指定的路径，否则使用默认相对路径
MODEL_DIR = os.environ.get('MODEL_DIR', os.path.join(BASE_DIR, 'models'))

# 确保目录存在（不再创建历史遗留的 outputs/frames、outputs/results）
# SAMPLE_VIDEO_DIR 不强制创建，由现场按需放入样例视频
for d in [WORK_UPLOAD_DIR, INBOX_DIR, OUTPUT_DIR, MODEL_DIR]:
    os.makedirs(d, exist_ok=True)


_VIDEO_EXTS = {".mp4", ".avi", ".mov", ".mkv", ".ts", ".flv", ".wmv", ".m4v"}


def _dir_has_entries(path: str) -> bool:
    """目录下是否有可见条目（忽略丢失的权限错误）。"""
    try:
        for name in os.listdir(path):
            if name in (".", ".."):
                continue
            return True
    except OSError:
        return False
    return False


def _discover_usb_mount_roots():
    """自动发现已挂载的可移动盘（不必手填路径）。

    1) 扫 /media、/run/media、/mnt（必须是真实挂载点）
    2) 再读 /proc/mounts：识别 /dev/sd*、vfat/exfat/ntfs 等挂载点
    3) 去掉空的占位挂载（如残留 /mnt/usb），同一设备只保留一项
    """
    found = []
    seen = set()
    # 同一块设备只保留一个挂载点：src -> index in found
    by_src = {}

    def _add(path, label, src=""):
        try:
            real = os.path.realpath(path)
        except OSError:
            return
        if not os.path.isdir(real) or real in seen:
            return
        # 必须是挂载点，避免空目录冒充 U 盘
        if not os.path.ismount(real):
            return
        if real in ("/", "/media", "/mnt", "/run", "/run/media", "/boot", "/boot/efi"):
            return
        # 只收可移动挂载常见位置，避免把系统盘扫进来
        if not (
            real.startswith("/media/")
            or real.startswith("/run/media/")
            or real.startswith("/mnt/")
        ):
            return
        # 展示名用设备号（如 sdd1），避免 U 盘卷标泄露个人信息
        public_label = _usb_public_label(src, real, len(found) + 1)

        # 同一块盘已挂过：优先保留「有卷标/有内容」的路径
        if src and src in by_src:
            old = found[by_src[src]]
            old_base = os.path.basename(old["path"]).lower()
            new_base = os.path.basename(real).lower()
            old_empty = not _dir_has_entries(old["path"])
            new_empty = not _dir_has_entries(real)
            prefer_new = False
            if old_empty and not new_empty:
                prefer_new = True
            elif old_base in ("usb", "usb_") and new_base not in ("usb", "usb_"):
                prefer_new = True
            elif old_base.startswith("usb_") is False and new_base.startswith("usb_"):
                # /mnt/usb vs /mnt/usb_卷标 → 保留带卷名的挂载点（展示仍脱敏）
                if old_base == "usb" and new_base.startswith("usb_"):
                    prefer_new = True
            if prefer_new:
                seen.discard(old["path"])
                found[by_src[src]] = {
                    "id": old["id"],
                    "label": public_label,
                    "path": real,
                    "displayPath": _usb_display_path(real),
                    "_src": src,
                }
                seen.add(real)
            return

        seen.add(real)
        # id 优先用设备名，避免卷标姓名进入配置 id
        id_seed = os.path.basename(src) if src else f"disk{len(found) + 1}"
        rid = "usb_" + re.sub(r"[^a-zA-Z0-9]+", "_", id_seed).strip("_").lower()
        if not rid or rid == "usb_":
            rid = f"usb_{len(found) + 1}"
        base_id = rid
        n = 2
        while any(x["id"] == rid for x in found):
            rid = f"{base_id}_{n}"
            n += 1
        item = {
            "id": rid,
            "label": public_label,
            "path": real,
            "displayPath": _usb_display_path(real),
            "_src": src or "",
        }
        if src:
            by_src[src] = len(found)
        found.append(item)

    # /media/user/VOL 与 /run/media/user/VOL
    for base in ("/media", "/run/media"):
        if not os.path.isdir(base):
            continue
        try:
            level1 = os.listdir(base)
        except OSError:
            continue
        for name1 in level1:
            p1 = os.path.join(base, name1)
            if not os.path.isdir(p1) or not os.path.ismount(p1):
                # 有的发行版卷在 /media/user/VOL，父目录不是挂载点
                if not os.path.isdir(p1):
                    continue
            try:
                level2 = os.listdir(p1)
            except OSError:
                continue
            if os.path.ismount(p1) and any(
                os.path.isfile(os.path.join(p1, f))
                and os.path.splitext(f)[1].lower() in _VIDEO_EXTS
                for f in level2
            ):
                _add(p1, name1)
            for name2 in level2:
                p2 = os.path.join(p1, name2)
                if os.path.isdir(p2) and os.path.ismount(p2):
                    _add(p2, name2)

    if os.path.isdir("/mnt"):
        try:
            for name in os.listdir("/mnt"):
                p = os.path.join("/mnt", name)
                if os.path.isdir(p) and os.path.ismount(p):
                    _add(p, name)
        except OSError:
            pass

    # /proc/mounts：已挂载的 U 盘/移动盘（最可靠，带设备号便于去重）
    removable_fs = {
        "vfat", "exfat", "ntfs", "ntfs3", "fuseblk", "fuse.exfat",
        "msdos", "umsdos", "udf",
    }
    try:
        with open("/proc/mounts", "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                parts = line.split()
                if len(parts) < 3:
                    continue
                src, mnt, fstype = parts[0], parts[1], parts[2]
                # 还原八进制转义（空格等）
                try:
                    mnt = bytes(mnt, "utf-8").decode("unicode_escape")
                except Exception:
                    pass
                under_media = (
                    mnt.startswith("/media/")
                    or mnt.startswith("/run/media/")
                    or mnt.startswith("/mnt/")
                )
                looks_usb = (
                    src.startswith("/dev/sd")
                    or src.startswith("/dev/mmc")
                    or fstype in removable_fs
                )
                if under_media and looks_usb:
                    _add(mnt, os.path.basename(mnt.rstrip("/")) or mnt, src=src)
    except OSError:
        pass

    # 再清一次：空的通用名 /mnt/usb，若已有带卷名的 U 盘则丢弃
    labeled = [
        x for x in found
        if os.path.basename(x["path"]).lower() not in ("usb",)
        and _dir_has_entries(x["path"])
    ]
    if labeled:
        found = [
            x for x in found
            if not (
                os.path.basename(x["path"]).lower() == "usb"
                and not _dir_has_entries(x["path"])
            )
        ]
        # 若 /mnt/usb 与某个 usb_* 是同一设备，已在 by_src 处理；
        # 若仍残留空 usb，上面已滤掉

    # 去掉内部字段
    out = []
    for x in found:
        out.append({
            "id": x["id"],
            "label": x["label"],
            "path": x["path"],
            "displayPath": x.get("displayPath") or _usb_display_path(x["path"]),
        })
    return out


def _usb_public_label(src: str, mnt: str, index: int) -> str:
    """U 盘下拉展示名：用 /dev/sdX1，不用卷标（卷标常含姓名）。"""
    src = str(src or "").strip()
    if src.startswith("/dev/"):
        return f"U盘·{os.path.basename(src)}"
    return f"U盘·磁盘{max(1, int(index))}"


def _usb_display_path(mnt: str) -> str:
    """前端展示用路径：隐藏 /mnt/usb_个人卷标。"""
    raw = str(mnt or "").replace("\\", "/")
    # /mnt/usb_SXG → /mnt/usb_***
    raw = re.sub(r"(/mnt/usb_)[^/]+", r"\1***", raw, flags=re.IGNORECASE)
    # /media/user/VOL → /media/***/***
    raw = re.sub(r"^(/media/)[^/]+/", r"\1***/", raw)
    raw = re.sub(r"^(/run/media/)[^/]+/", r"\1***/", raw)
    return raw


def _parse_proc_mounts():
    """解析 /proc/mounts，还原挂载点转义。返回 [{src,mnt,fstype,opts}, ...]。"""
    rows = []
    try:
        with open("/proc/mounts", "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                parts = line.split()
                if len(parts) < 4:
                    continue
                src, mnt, fstype, opts = parts[0], parts[1], parts[2], parts[3]
                try:
                    mnt = bytes(mnt, "utf-8").decode("unicode_escape")
                except Exception:
                    pass
                rows.append({
                    "src": src,
                    "mnt": mnt,
                    "fstype": fstype,
                    "opts": opts,
                })
    except OSError:
        pass
    return rows


def _mount_has_utf8(fstype: str, opts: str) -> bool:
    """判断挂载选项是否已带 UTF-8 / 中文码页（避免中文文件名变 ??）。"""
    o = (opts or "").lower()
    ft = (fstype or "").lower()
    if "iocharset=utf8" in o or "iocharset=utf-8" in o:
        return True
    if "utf8" in o or "utf-8" in o:
        return True
    if "nls=utf8" in o or "nls=utf-8" in o:
        return True
    # ntfs3 默认多为 utf8；fuseblk(ntfs-3g) 看 utf8/locale
    if ft in ("ntfs3",) and "nls=" not in o:
        return True
    return False


def _usb_mount_rows():
    """可移动盘挂载行（/media /run/media /mnt + sd*/可移动文件系统）。"""
    removable_fs = {
        "vfat", "exfat", "ntfs", "ntfs3", "fuseblk", "fuse.exfat",
        "msdos", "umsdos", "udf",
    }
    out = []
    for row in _parse_proc_mounts():
        mnt = row["mnt"]
        under = (
            mnt.startswith("/media/")
            or mnt.startswith("/run/media/")
            or mnt.startswith("/mnt/")
        )
        if not under:
            continue
        src, fstype = row["src"], row["fstype"]
        looks = (
            src.startswith("/dev/sd")
            or src.startswith("/dev/mmc")
            or fstype in removable_fs
        )
        if looks:
            out.append(row)
    return out


def _utf8_mount_opts(fstype: str) -> str:
    """按文件系统给出带中文支持的挂载选项。"""
    ft = (fstype or "").lower()
    # codepage=936：Windows 中文 FAT 短名/部分卷；iocharset=utf8：长文件名 UTF-16→UTF-8
    if ft in ("vfat", "msdos", "umsdos"):
        return "iocharset=utf8,codepage=936,errors=continue"
    if ft in ("exfat", "fuse.exfat"):
        return "iocharset=utf8"
    if ft in ("ntfs", "ntfs3"):
        return "iocharset=utf8"
    if ft == "fuseblk":
        # ntfs-3g
        return "utf8,locale=zh_CN.UTF-8"
    return "iocharset=utf8"


def _is_system_disk_name(name: str) -> bool:
    """粗判系统盘名（如含挂载 / 或 /home 的磁盘），禁止自动挂载。"""
    import subprocess

    name = (name or "").strip()
    if not name:
        return True
    try:
        out = subprocess.check_output(
            ["lsblk", "-n", "-o", "MOUNTPOINT", f"/dev/{name}"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
    except Exception:
        return False
    for line in out.splitlines():
        mp = (line or "").strip()
        if mp in ("/", "/boot", "/boot/efi", "/home") or mp.startswith("/home/"):
            return True
    return False


def _list_unmounted_removable_parts():
    """列出已插入但未挂载的可移动分区（供自动挂载）。"""
    import subprocess
    import json as _json

    removable_fs = {
        "vfat", "exfat", "ntfs", "ntfs3", "fuseblk", "fuse.exfat",
        "msdos", "umsdos", "udf",
    }
    try:
        raw = subprocess.check_output(
            ["lsblk", "-J", "-o", "NAME,TYPE,RM,FSTYPE,LABEL,MOUNTPOINT,PKNAME"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=8,
        )
        data = _json.loads(raw or "{}")
    except Exception:
        return []

    # 先标出「系统盘」：其任一分区挂在 / /home /boot
    system_disks = set()

    def _walk(nodes, parent_disk=""):
        for n in nodes or []:
            name = str(n.get("name") or "")
            typ = str(n.get("type") or "")
            disk = parent_disk
            if typ == "disk":
                disk = name
                if _is_system_disk_name(name):
                    system_disks.add(name)
            children = n.get("children") or []
            if children:
                _walk(children, disk or name)

    _walk(data.get("blockdevices") or [])

    found = []

    def _collect(nodes, parent_disk="", parent_rm=0):
        for n in nodes or []:
            name = str(n.get("name") or "")
            typ = str(n.get("type") or "")
            rm = int(n.get("rm") or 0) or int(parent_rm or 0)
            disk = parent_disk
            if typ == "disk":
                disk = name
            fstype = str(n.get("fstype") or "").lower().strip()
            mnt = str(n.get("mountpoint") or "").strip()
            label = str(n.get("label") or "").strip()
            if typ == "part" and not mnt and fstype in removable_fs:
                # 跳过系统盘；可移动盘(RM=1)或非系统盘上的 FAT/exFAT/NTFS
                if disk and disk in system_disks:
                    pass
                elif rm == 1 or (
                    disk
                    and disk not in system_disks
                    and (name.startswith("sd") or name.startswith("mmc"))
                ):
                    found.append({
                        "dev": f"/dev/{name}",
                        "name": name,
                        "fstype": fstype,
                        "label": label,
                        "disk": disk,
                    })
            children = n.get("children") or []
            if children:
                _collect(children, disk or name, rm)

    _collect(data.get("blockdevices") or [])
    return found


def _run_privileged(cmd):
    """优先直接执行；失败再用 sudo -n（现场常见免密）。"""
    import subprocess

    try:
        subprocess.check_output(cmd, stderr=subprocess.STDOUT, timeout=30)
        return True, ""
    except subprocess.CalledProcessError as exc:
        err = (exc.output or b"").decode("utf-8", errors="ignore")[:200]
        if cmd and cmd[0] != "sudo":
            try:
                subprocess.check_output(
                    ["sudo", "-n"] + list(cmd),
                    stderr=subprocess.STDOUT,
                    timeout=30,
                )
                return True, ""
            except subprocess.CalledProcessError as exc2:
                err = (exc2.output or b"").decode("utf-8", errors="ignore")[:200]
                return False, err or str(exc2)
            except Exception as exc2:
                return False, str(exc2)
        return False, err or str(exc)
    except Exception as exc:
        return False, str(exc)


def automount_usb_devices():
    """把已插入但未挂载的 U 盘分区挂到 /mnt/usb*（UTF-8），实现点「刷新」即可用。

    无桌面服务器默认不会自动挂载；本函数在列举盘符前调用。
    返回 {ok, mounted: [...], message}。
    """
    parts = _list_unmounted_removable_parts()
    if not parts:
        return {"ok": True, "mounted": [], "message": "没有待挂载的 U 盘分区"}

    mounted = []
    errors = []
    used_mnt = set()
    for row in _usb_mount_rows():
        used_mnt.add(os.path.realpath(row["mnt"]))

    for p in parts:
        dev, fstype, label, name = p["dev"], p["fstype"], p["label"], p["name"]
        # 挂载点：有卷标则用 /mnt/usb_卷标（避免多出一个空的「U盘·usb」）
        safe_lab = re.sub(r"[^a-zA-Z0-9\u4e00-\u9fff_-]+", "_", label or name).strip("_") or name
        candidates = [f"/mnt/usb_{safe_lab}", f"/mnt/usb_{name}"]
        if not label:
            candidates.insert(0, "/mnt/usb")
        elif "/mnt/usb" not in used_mnt and not os.path.ismount("/mnt/usb"):
            # 无占用时也可挂到通用名，但卷标路径优先
            candidates.append("/mnt/usb")

        mnt = None
        for c in candidates:
            real = os.path.realpath(c)
            if real in used_mnt:
                continue
            if os.path.ismount(c):
                continue
            mnt = c
            break
        if not mnt:
            errors.append(f"{dev}: 无可用挂载点")
            continue

        ok_mk, err_mk = _run_privileged(["mkdir", "-p", mnt])
        if not ok_mk:
            # mkdir 通常不需要特权
            try:
                os.makedirs(mnt, exist_ok=True)
            except OSError as exc:
                errors.append(f"{dev}: 创建 {mnt} 失败: {err_mk or exc}")
                continue

        opts = _utf8_mount_opts(fstype)
        if fstype == "fuseblk":
            cmd = ["mount", "-o", opts, dev, mnt]
        else:
            cmd = ["mount", "-t", fstype, "-o", opts, dev, mnt]
        ok, err = _run_privileged(cmd)
        if ok and os.path.ismount(mnt):
            used_mnt.add(os.path.realpath(mnt))
            mounted.append({"dev": dev, "mnt": mnt, "fstype": fstype, "label": label})
            print(f"[USB] 已自动挂载 {dev} ({fstype}) -> {mnt}", flush=True)
        else:
            errors.append(f"{dev} -> {mnt}: {err or '挂载失败'}")

    if mounted:
        msg = f"已自动挂载 {len(mounted)} 个 U 盘分区"
    elif errors:
        msg = "自动挂载失败（需 root 或免密 sudo）: " + errors[0]
    else:
        msg = "无需挂载"
    return {"ok": bool(mounted) or not errors, "mounted": mounted, "errors": errors, "message": msg}


def remount_usb_utf8(mount_point: str = ""):
    """将已挂载 U 盘按 UTF-8 重新挂载，修复中文名显示为 ??。

    需要本机可免密 sudo（现场常见）。成功返回 {ok, message, ...}。
    """
    import subprocess

    # 先尝试挂上未挂载的盘，再修字符集
    try:
        automount_usb_devices()
    except Exception:
        pass

    targets = _usb_mount_rows()
    if mount_point:
        mp = os.path.realpath(mount_point)
        targets = [t for t in targets if os.path.realpath(t["mnt"]) == mp]
    if not targets:
        return {
            "ok": False,
            "message": "未找到可重挂的 U 盘。请先：sudo mkdir -p /mnt/usb && sudo mount …",
        }

    results = []
    for t in targets:
        src, mnt, fstype, opts = t["src"], t["mnt"], t["fstype"], t["opts"]
        if _mount_has_utf8(fstype, opts):
            results.append({
                "src": src,
                "mnt": mnt,
                "fstype": fstype,
                "skipped": True,
                "message": "已带 UTF-8 选项，跳过",
            })
            continue
        new_opts = _utf8_mount_opts(fstype)
        # umount + mount 比 remount 更可靠（部分内核 remount 改不了 iocharset）
        cmds = [
            ["sudo", "-n", "umount", mnt],
            ["sudo", "-n", "mount", "-t", fstype, "-o", new_opts, src, mnt],
        ]
        # fuseblk / ntfs-3g 用 mount 不带 -t 往往更稳
        if fstype == "fuseblk":
            cmds[1] = ["sudo", "-n", "mount", "-o", new_opts, src, mnt]
        err = ""
        try:
            for cmd in cmds:
                subprocess.check_output(cmd, stderr=subprocess.STDOUT, timeout=30)
            results.append({
                "src": src,
                "mnt": mnt,
                "fstype": fstype,
                "opts": new_opts,
                "ok": True,
                "message": "已按 UTF-8 重新挂载",
            })
        except subprocess.CalledProcessError as exc:
            err = (exc.output or b"").decode("utf-8", errors="ignore")[:300]
            results.append({
                "src": src,
                "mnt": mnt,
                "fstype": fstype,
                "ok": False,
                "message": f"重挂失败（需免密 sudo）: {err or exc}",
            })
        except Exception as exc:
            results.append({
                "src": src,
                "mnt": mnt,
                "fstype": fstype,
                "ok": False,
                "message": str(exc),
            })

    ok_any = any(r.get("ok") for r in results)
    fail = [r for r in results if r.get("ok") is False]
    if ok_any:
        msg = "已重新挂载，请点「刷新」查看中文文件夹名。"
    elif all(r.get("skipped") for r in results):
        msg = "挂载已带 UTF-8。若仍乱码，请拔插 U 盘后用脚本重新挂载。"
    else:
        msg = (
            "自动重挂失败。请在 GPU 服务器执行：\n"
            "  bash conf/remount_usb_utf8.sh\n"
            "或手动（以 lsblk 设备名为准）：\n"
            "  sudo umount /mnt/usb\n"
            "  sudo mount -t vfat -o iocharset=utf8,codepage=936 /dev/sdb1 /mnt/usb"
        )
        if fail:
            msg += "\n" + fail[0].get("message", "")
    return {"ok": ok_any, "message": msg, "results": results}


def diagnose_usb_mounts():
    """现场排查：U 盘是否被系统识别/挂载（给接口返回提示用）。"""
    auto = {"mounted": [], "message": "", "errors": []}
    try:
        auto = automount_usb_devices() or auto
    except Exception as exc:
        auto = {"mounted": [], "message": str(exc), "errors": [str(exc)]}

    block_devs = []
    try:
        # lsblk 简表
        import subprocess
        out = subprocess.check_output(
            ["lsblk", "-o", "NAME,SIZE,TYPE,MOUNTPOINT,FSTYPE,LABEL", "-n"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        for line in out.splitlines():
            line = line.strip()
            if not line:
                continue
            # 只要 disk/part
            if " disk" in f" {line} " or line.split()[0:1]:
                block_devs.append(line)
    except Exception:
        block_devs = []

    mounts = []
    charset_issues = []
    for row in _usb_mount_rows():
        src, mnt, fstype, opts = row["src"], row["mnt"], row["fstype"], row["opts"]
        mounts.append(f"{src} -> {mnt} ({fstype})")
        if not _mount_has_utf8(fstype, opts):
            charset_issues.append({
                "src": src,
                "mnt": mnt,
                "fstype": fstype,
                "opts": opts,
            })

    discovered = _discover_usb_mount_roots()
    hint = ""
    if auto.get("mounted"):
        hint = auto.get("message") or "已自动挂载 U 盘，请查看盘符列表。"
    elif not discovered:
        hint = (
            "未发现已挂载的 U 盘。请确认已插入 GPU 服务器，然后点「刷新」"
            "（系统会尝试自动挂载）。若仍失败，检查服务是否以 root 运行，"
            "或配置免密 sudo；也可把视频拷到 backend/inbox/ 后选「收件箱」。"
        )
        if auto.get("errors"):
            hint += " 自动挂载报错: " + str(auto["errors"][0])
    elif charset_issues:
        m = charset_issues[0]["mnt"]
        hint = (
            f"U 盘已挂载，但未带 UTF-8（常见于裸 mount），中文文件夹会显示为 ??。"
            f"请点「修复中文名」或在服务器执行：bash conf/remount_usb_utf8.sh "
            f"（或 sudo umount {m} 后按 iocharset=utf8,codepage=936 再挂）。"
        )
    return {
        "discovered": [{"id": d["id"], "label": d["label"], "path": d["path"]} for d in discovered],
        "lsblk": block_devs[:40],
        "mounts": mounts[:40],
        "charsetIssues": charset_issues,
        "automount": auto,
        "hint": hint,
    }


def decode_fs_name(name):
    """尽量把挂载层误读的文件名还原为可读中文（对已变成 ?? 的无法恢复）。"""
    if not isinstance(name, str) or not name:
        return name
    # 已是正常中文
    if any("\u4e00" <= c <= "\u9fff" for c in name):
        return name
    # 字面 ?? 无法恢复
    if name.count("?") >= 2 and not any(ord(c) > 127 for c in name if c != "?"):
        return name
    candidates = []
    for enc in ("gb18030", "gbk", "cp936"):
        try:
            fixed = name.encode("latin-1").decode(enc)
            if fixed != name:
                candidates.append(fixed)
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
        try:
            raw = name.encode("utf-8", "surrogateescape")
            fixed = raw.decode(enc)
            if fixed != name:
                candidates.append(fixed)
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    if not candidates:
        return name
    # 优先含汉字的还原结果
    for c in candidates:
        if any("\u4e00" <= ch <= "\u9fff" for ch in c):
            return c
    return candidates[0]


def names_look_garbled(names):
    """启发式：大量 ?? 或极少中文，提示挂载字符集问题。"""
    sample = [n for n in (names or []) if n and not str(n).startswith(".")]
    if not sample:
        return False
    qmark = sum(1 for n in sample if str(n).count("?") >= 2)
    cjk = sum(1 for n in sample if any("\u4e00" <= c <= "\u9fff" for c in str(n)))
    return qmark >= 2 and cjk == 0


def get_server_video_roots():
    """服务器选片允许浏览的根目录列表（越权路径一律拒绝）。

    默认：work_uploads / inbox / uploads + 自动发现的 U 盘挂载点。
    也可在 conf/server_media.json 手工追加 path。
    """
    # 点「刷新」时顺带把已插入未挂载的 U 盘挂上（无桌面服务器即插即用）
    try:
        automount_usb_devices()
    except Exception as exc:
        print(f"[USB] 自动挂载跳过: {exc}", flush=True)

    roots = [
        {"id": "work", "label": "临时上传(work_uploads)", "path": WORK_UPLOAD_DIR},
        {"id": "inbox", "label": "收件箱(inbox)", "path": INBOX_DIR},
        {"id": "sample", "label": "样例视频(uploads)", "path": SAMPLE_VIDEO_DIR},
    ]
    # 自动发现 U 盘（插上即可出现在下拉框）
    for usb in _discover_usb_mount_roots():
        roots.append(usb)

    try:
        media_cfg = conf_path("server_media.json")
        if media_cfg and os.path.isfile(media_cfg):
            with open(media_cfg, "r", encoding="utf-8") as f:
                data = json.load(f) or {}
            for item in data.get("roots") or []:
                rid = str(item.get("id") or "").strip()
                path = str(item.get("path") or "").strip()
                label = str(item.get("label") or rid or path).strip()
                if not rid or not path:
                    continue
                # 占位路径未挂载则跳过，避免空 USB 项
                if not os.path.isdir(path):
                    continue
                if any(r["id"] == rid for r in roots):
                    for r in roots:
                        if r["id"] == rid:
                            r["path"] = path
                            r["label"] = label or r["label"]
                            break
                else:
                    roots.append({"id": rid, "label": label, "path": path})
    except Exception as exc:
        print(f"[Config] 读取 server_media.json 失败: {exc}", flush=True)
    # 仅保留真实存在的目录；inbox/work 可先创建
    out = []
    seen_path = set()
    for r in roots:
        p = os.path.abspath(r["path"])
        if r["id"] in ("work", "inbox"):
            try:
                os.makedirs(p, exist_ok=True)
            except OSError:
                pass
        if not os.path.isdir(p):
            continue
        try:
            real = os.path.realpath(p)
        except OSError:
            continue
        if real in seen_path:
            continue
        seen_path.add(real)
        item = {"id": r["id"], "label": r["label"], "path": p}
        if r.get("displayPath"):
            item["displayPath"] = r["displayPath"]
        elif str(r.get("id") or "").startswith("usb"):
            item["displayPath"] = _usb_display_path(p)
        out.append(item)
    return out


def is_allowed_server_video_path(file_path: str) -> bool:
    """校验文件是否落在允许的服务器选片根目录内。"""
    if not file_path:
        return False
    try:
        real = os.path.realpath(file_path)
    except OSError:
        return False
    if not os.path.isfile(real):
        return False
    ext = os.path.splitext(real)[1].lower()
    if ext not in _VIDEO_EXTS:
        return False
    for root in get_server_video_roots():
        root_real = os.path.realpath(root["path"])
        try:
            if os.path.commonpath([root_real, real]) == root_real and real != root_real:
                return True
        except ValueError:
            continue
    return False

def _remove_empty_legacy_output_dirs():
    """启动时清掉空的 frames/results，避免每次都看到两个空文件夹。"""
    for name in ("frames", "results"):
        path = os.path.join(OUTPUT_DIR, name)
        if not os.path.isdir(path):
            continue
        try:
            if not os.listdir(path):
                os.rmdir(path)
        except OSError:
            pass

_remove_empty_legacy_output_dirs()


def find_model(model_filename):
    """在MODEL_DIR目录下查找指定的RKNN模型文件

    支持的查找顺序：
    1. 直接使用model_filename作为绝对路径
    2. 在BASE_DIR下查找model_filename
    3. 在MODEL_DIR下直接查找
    4. 在MODEL_DIR下递归查找同名文件
    5. 在BASE_DIR下递归查找（兜底）
    6. 上级目录的models文件夹查找

    Args:
        model_filename: 模型文件名，如 'yolov8s_black_smoke.rknn'

    Returns:
        str: 找到的完整模型路径，找不到则返回None
    """
    if not model_filename:
        return None

    # 1. 检查是否已经是绝对路径且存在
    if os.path.isabs(model_filename) and os.path.exists(model_filename):
        return os.path.abspath(model_filename)

    # 2. 检查是否是相对路径且文件存在
    direct_path = os.path.join(BASE_DIR, model_filename)
    if os.path.exists(direct_path):
        return os.path.abspath(direct_path)

    # 3. 在MODEL_DIR下直接查找
    direct_model_path = os.path.join(MODEL_DIR, model_filename)
    if os.path.exists(direct_model_path):
        return os.path.abspath(direct_model_path)

    # 4. 在MODEL_DIR下递归查找同名文件
    name_lower = model_filename.lower()
    if os.path.isdir(MODEL_DIR):
        for root, dirs, files in os.walk(MODEL_DIR):
            for f in files:
                if f.lower() == name_lower:
                    return os.path.abspath(os.path.join(root, f))

    # 5. 在BASE_DIR下递归查找（兜底）
    for root, dirs, files in os.walk(BASE_DIR):
        for f in files:
            if f.lower() == name_lower:
                return os.path.abspath(os.path.join(root, f))

    # 6. 上级目录的models文件夹查找
    parent_dir = os.path.dirname(BASE_DIR)
    parent_model_dir = os.path.join(parent_dir, 'models')
    if os.path.isdir(parent_model_dir):
        for root, dirs, files in os.walk(parent_model_dir):
            for f in files:
                if f.lower() == name_lower:
                    return os.path.abspath(os.path.join(root, f))

    # 7. 容错：按当前平台后缀找任意模型
    if os.path.isdir(MODEL_DIR):
        for ext in model_extensions():
            for root, dirs, files in os.walk(MODEL_DIR):
                for f in files:
                    if f.lower().endswith(ext):
                        return os.path.abspath(os.path.join(root, f))

    return None


def list_lan_ipv4():
    """当前网卡上的局域网 IPv4（不含 127.0.0.1）。断网或未插线时可能为空。"""
    ips = []
    try:
        import sys
        import socket
        if sys.platform.startswith("win"):
            host = socket.gethostname()
            for info in socket.getaddrinfo(host, None, socket.AF_INET):
                ip = info[4][0]
                if ip.startswith("127.") or ip.startswith("169.254."):
                    continue
                if ip not in ips:
                    ips.append(ip)
        else:
            import subprocess
            out = subprocess.check_output(
                ["hostname", "-I"], timeout=2, text=True, stderr=subprocess.DEVNULL
            )
            for ip in out.split():
                if "." not in ip or ":" in ip:
                    continue
                if ip.startswith("127.") or ip.startswith("169.254."):
                    continue
                if ip not in ips:
                    ips.append(ip)
    except Exception:
        pass
    return ips


def preferred_lan_ip() -> str:
    """局域网 IP：环境变量 > 网卡探测 > 0.0.0.0（仅表示未探测到；监听仍为 0.0.0.0）。"""
    if _SERVER_LAN_IP_ENV:
        return _SERVER_LAN_IP_ENV
    lan = list_lan_ipv4()
    if lan:
        return lan[0]
    return "0.0.0.0"


def public_base_host() -> str:
    """拼对外 URL 用的主机名：优先真实局域网 IP，避免出现 http://0.0.0.0:端口。"""
    ip = preferred_lan_ip()
    if ip and ip not in ("0.0.0.0", ""):
        return ip
    return "127.0.0.1"


def format_access_urls(port):
    """访问入口文案：本机始终可用；局域网地址按实际网卡列出（监听 0.0.0.0:port）。"""
    lines = [
        f"  监听地址:       0.0.0.0:{port}（本机+局域网均可访问）",
        f"  本机(断网可用): http://127.0.0.1:{port}",
        f"                 http://localhost:{port}",
    ]
    lan = list_lan_ipv4()
    prefer = preferred_lan_ip()
    if lan:
        # 把首选 IP 放前面，其余网卡随后
        ordered = []
        if prefer in lan:
            ordered.append(prefer)
        for ip in lan:
            if ip not in ordered:
                ordered.append(ip)
        for i, ip in enumerate(ordered):
            prefix = "  局域网:         " if i == 0 else "                 "
            lines.append(f"{prefix}http://{ip}:{port}")
    else:
        lines.append(
            f"  局域网: 当前未探测到网卡地址；请用本机 IP 访问（监听 0.0.0.0:{port}）"
        )
    return "\n".join(lines)


def list_available_models():
    """列出 MODEL_DIR 下可用的 YOLO 模型（按当前平台后缀过滤）。"""
    models = []
    search_dirs = []
    exts = tuple(model_extensions())

    if os.path.isdir(MODEL_DIR):
        search_dirs.append(MODEL_DIR)

    fallback = os.path.join(BASE_DIR, 'models')
    if fallback not in search_dirs and os.path.isdir(fallback):
        search_dirs.append(fallback)

    parent_model_dir = os.path.join(os.path.dirname(BASE_DIR), 'models')
    if os.path.isdir(parent_model_dir) and parent_model_dir not in search_dirs:
        search_dirs.append(parent_model_dir)

    for search_dir in search_dirs:
        for root, dirs, files in os.walk(search_dir):
            for f in files:
                lower = f.lower()
                if lower.endswith(exts):
                    models.append(f)

    return sorted(list(set(models)))


def load_saved_config():
    """从配置文件加载已保存的YOLO配置

    Returns:
        dict: 配置数据，如果文件不存在或损坏则返回None
    """
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return data
        except (json.JSONDecodeError, IOError):
            pass
    return None


def save_config_to_file(config_data):
    """保存YOLO配置到配置文件

    Args:
        config_data: 配置字典
    """
    try:
        with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
            json.dump(config_data, f, indent=2, ensure_ascii=False)
        return True
    except IOError:
        return False


# NVR 配置文件路径
NVR_CONFIG_FILE = conf_path('nvr_config.json')

# 默认 NVR 配置列表
DEFAULT_NVR_CONFIGS = []


def load_nvr_configs():
    """从配置文件加载已保存的NVR配置列表"""
    if os.path.exists(NVR_CONFIG_FILE):
        try:
            with open(NVR_CONFIG_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return data if isinstance(data, list) else []
        except (json.JSONDecodeError, IOError):
            pass
    return []


def save_nvr_configs(configs):
    """保存NVR配置列表到配置文件"""
    try:
        with open(NVR_CONFIG_FILE, 'w', encoding='utf-8') as f:
            json.dump(configs, f, indent=2, ensure_ascii=False)
        return True
    except IOError:
        return False


def platform_defaults(platform: str) -> dict:
    """按平台返回 yolo / exchange / compute 默认片段。"""
    platform = (platform or "").strip().lower()
    if platform == "rk3588":
        return {
            "yolo": {
                "model_file": "smoke_yolo26n_1016_rk3588_FLOAT_640.rknn",
                "confidence": 0.45,
                "fps": 10,
                "stream_fps": 25,
                "input_size": 640,
                "nms_thresh": 0.45,
                "gallery_min_interval_sec": 0.5,
                "gallery_soft_max": 150,
            },
            "exchange": {
                "maxInferConcurrent": 3,
                "maxInferConcurrentMax": 6,
                "rknnLoadMode": "single",
                "videoDetectTimeoutSec": 1200,
                "videoJobWaitSec": 1800,
            },
            "mysql": {
                "host": "127.0.0.1",
                "port": 3306,
                "user": "root",
                "database": "rk_detect",
            },
            "compute": {
                "GPU_DEPLOYMENT": False,
                "PREFER_GPU_CODEC": False,
                "RKNN_CORE_COUNT": 3,
                "RKNN_LOAD_MODE": "single",
                "RKNN_ROLE_CORES": {
                    "smoke_camera": [0],
                    "smoke_video": [1],
                    "default": [0],
                    "pool_0": [0],
                    "pool_1": [1],
                    "pool_2": [2],
                },
                "CV2_NUM_THREADS": 2,
                "CPU_BLAS_THREADS": 2,
                "DETECT_CPU_COUNT": 2,
            },
        }
    # 默认按 GPU
    return {
        "yolo": {
            "model_file": "smoke_yolo26n_1016.pt",
            "confidence": 0.45,
            "fps": 10,
            "stream_fps": 25,
            "input_size": 640,
            "nms_thresh": 0.45,
        },
        "exchange": {
            "maxInferConcurrent": 3,
            "maxInferConcurrentMax": 6,
        },
        "mysql": {
            "host": "192.168.40.160",
            "port": 3306,
            "user": "heiyan_app",
            "database": "heiyan_detect",
        },
        "compute": {
            "GPU_DEPLOYMENT": True,
            "PREFER_GPU_CODEC": True,
            "RKNN_CORE_COUNT": 0,
            "RKNN_LOAD_MODE": "gpu",
            "RKNN_ROLE_CORES": {
                "smoke_camera": [],
                "smoke_video": [],
                "default": [],
            },
            "CV2_NUM_THREADS": 4,
            "CPU_BLAS_THREADS": 4,
            "DETECT_CPU_COUNT": 0,
        },
    }


def _current_platform_name() -> str:
    try:
        from services.platform_mode import get_platform

        return get_platform() or ""
    except Exception:
        return ""


def model_extensions(platform: str | None = None) -> tuple:
    """按平台返回模型后缀。

    - 已选 rk3588：仅 .rknn
    - 已选 gpu：.pt / .onnx / .engine
    - 未选平台：启动扫描列出全部，避免 RK 板上只显示 .pt
    """
    if platform is None:
        p = (_current_platform_name() or "").strip().lower()
    else:
        p = (platform or "").strip().lower()
    if p == "rk3588":
        return (".rknn",)
    if p == "gpu":
        return (".pt", ".onnx", ".engine")
    return (".pt", ".onnx", ".engine", ".rknn")


def get_runtime_compute_settings(platform: str | None = None) -> dict:
    """随平台返回算力相关设置（供 affinity / env 使用）。"""
    p = (platform or _current_platform_name() or "gpu").strip().lower()
    if p not in ("gpu", "rk3588"):
        p = "gpu"
    return dict(platform_defaults(p).get("compute") or {})


def _apply_compute_module_attrs(settings: dict) -> None:
    """把 compute 设置同步到本模块属性，兼容 `from config import RKNN_LOAD_MODE`。"""
    global GPU_DEPLOYMENT, PREFER_GPU_CODEC, RKNN_CORE_COUNT, RKNN_LOAD_MODE
    global RKNN_ROLE_CORES, CV2_NUM_THREADS, CPU_BLAS_THREADS, DETECT_CPU_COUNT
    GPU_DEPLOYMENT = bool(settings.get("GPU_DEPLOYMENT", True))
    PREFER_GPU_CODEC = bool(settings.get("PREFER_GPU_CODEC", True))
    RKNN_CORE_COUNT = int(settings.get("RKNN_CORE_COUNT") or 0)
    RKNN_LOAD_MODE = str(settings.get("RKNN_LOAD_MODE") or "gpu")
    RKNN_ROLE_CORES = dict(settings.get("RKNN_ROLE_CORES") or {})
    CV2_NUM_THREADS = int(settings.get("CV2_NUM_THREADS") or 4)
    CPU_BLAS_THREADS = int(settings.get("CPU_BLAS_THREADS") or 4)
    DETECT_CPU_COUNT = int(settings.get("DETECT_CPU_COUNT") or 0)


def refresh_platform_compute_attrs() -> dict:
    settings = get_runtime_compute_settings()
    _apply_compute_module_attrs(settings)
    return settings


# 默认模型配置（未选平台时按 GPU；选平台后 apply_platform_defaults 会改 yolo_config.json）
DEFAULT_MODEL = {
    'model_file': 'smoke_yolo26n_1016.pt',
    'confidence': 0.45,
    'fps': 10,              # 推理帧率（帧/秒）
    'stream_fps': 25,       # 目标拉流帧率（帧/秒）
    'default_nvr_id': None,      # 黑烟摄像头 1（主）
    'default_nvr_id_2': None,    # 黑烟摄像头 2（副，同线并行）
    # [PLATE_DISABLED] 车牌识别已停用；字段保留便于以后恢复
    'default_plate_nvr_id': None,
    'input_size': 640,
    'nms_thresh': 0.45,
    'draw_config': {
        'box_color': '#FF0000',
        'label_name': '黑烟',
        'label_text_color': '#FFFFFF',
        'label_bg_color': '#FF0000',
        'box_line_width': 2
    }
}

# 模块级算力属性：启动时按已配置平台刷新；切换平台后也会刷新
GPU_DEPLOYMENT = True
PREFER_GPU_CODEC = True
RKNN_CORE_COUNT = 0
RKNN_LOAD_MODE = "gpu"
RKNN_ROLE_CORES = {
    "smoke_camera": [],
    "smoke_video": [],
    "default": [],
}
CV2_NUM_THREADS = 4
CPU_BLAS_THREADS = 4
DETECT_CPU_COUNT = 0
RKNN_INPUT_SIZE = 640
try:
    refresh_platform_compute_attrs()
except Exception:
    pass

# 林格曼配置
RINGELMANN_SAMPLE_SIZE = 20
RINGELMANN_MODE = 2
RINGELMANN_FPS = 25
# A: 五点聚合 — top2_mean=最高两点平均(推荐) | trim_mean=去掉最高后平均 | median | max
RINGELMANN_AGGREGATE = "top2_mean"
# B: 局部背景相对法与绝对灰度混合（纯相对会把浓烟压成1级，已改为 hybrid）
RINGELMANN_USE_LOCAL_BG = True
RINGELMANN_BG_EXPAND_RATIO = 0.35
# B2: 过暗均匀 ROI 视为车底/地面阴影，不参与等级（避免虚高）
# 条件：采样灰 < SHADOW_GRAY_MAX 且标准差 < SHADOW_STD_MAX 且局部背景 < SHADOW_BG_MAX
RINGELMANN_SHADOW_GRAY_MAX = 55.0
RINGELMANN_SHADOW_STD_MAX = 15.0
RINGELMANN_SHADOW_BG_MAX = 145.0
# 背景偏暗时，过暗采样点的绝对法等级上限（相对法仍可贡献）
RINGELMANN_DARK_ABS_CAP = 2.8
# 五点中至少这么多样本有效才出等级，避免车底暗点只剩 1 点仍被 top2 抬高
RINGELMANN_MIN_VALID_SAMPLES = 2
# C: 任务最终等级用正样本分位数，避免单帧尖峰拉满；样本不足时用中位数
RINGELMANN_STABLE_PERCENTILE = 85
RINGELMANN_STABLE_MIN_FRAMES = 3
# 实时保留的证据候选张数（收尾时按「高置信+排气口邻域」优选）
RINGELMANN_EVIDENCE_CANDIDATES = 8
# 证据优选权重：置信度 / 排气口邻域亲和 / 贴近稳定等级
EVIDENCE_SCORE_W_CONF = 0.50
EVIDENCE_SCORE_W_ZONE = 0.35
EVIDENCE_SCORE_W_LEVEL = 0.15

# 检测结果日期时间子目录保留天数（摄像头 / 视频测试共用）
RESULT_SESSION_RETAIN_DAYS = 7  # 与 uploads 一致：结果保留约 7×24 小时
CAMERA_RESULT_RETAIN_DAYS = RESULT_SESSION_RETAIN_DAYS  # 兼容旧引用

# outputs 磁盘配额：超过后按「目录个数」删除最久远的比例
OUTPUTS_MAX_SIZE_MB = 5120  # 5GB
OUTPUTS_CLEANUP_RATIO = 0.8  # 删除最旧 80% 的会话目录
OUTPUTS_QUOTA_CHECK_INTERVAL_SEC = 60  # 容量巡检最短间隔，避免频繁扫盘

# 车牌 OCR：未命中时的轮询间隔（秒）——加大以降低 CPU
PLATE_OCR_INTERVAL_SEC = 2.5
# 车检远距离：模糊判定（Laplacian 方差低于此视为模糊，宁可不识）
PLATE_OCR_BLUR_VAR_MIN = 35.0
# 模糊时等待多久再重试（秒）；界面提示「车牌模糊」
PLATE_OCR_BLUR_RETRY_SEC = 3.0
# 识别成功后冷却多久再启动下一轮识别（秒）
PLATE_OCR_RESTART_SEC = 8.0
# RapidOCR 单条文本最低置信度
PLATE_OCR_MIN_SCORE = 0.50
# 连续相同结果确认次数（1=更快）
PLATE_OCR_CONFIRM_HITS = 1
# 多尺度放大（越少越省 CPU）
PLATE_OCR_SCALES = (1.0, 2.0)
# OCR 输入最长边（像素），越小越省 CPU
PLATE_OCR_MAX_SIDE = 640
# RapidOCR / ONNX 推理线程数（1～2，过大易把 CPU 打满）
PLATE_OCR_ORT_THREADS = 1
# 画面几乎无变化时跳过本轮 OCR（灰度均值绝对差阈值；0=关闭）
PLATE_OCR_MOTION_MAD_MIN = 2.5

# 视频输出配置
TARGET_WIDTH = 1280
TARGET_HEIGHT = 720


# ============================================================
# 模型配置文件自动查找与加载
# ============================================================
def find_model_config(model_path):
    """根据 .rknn 模型路径查找同名的 JSON 配置文件

    查找规则：将 .rknn 后缀替换为 .json，在以下目录中搜索：
      1. 模型文件所在目录
      2. MODEL_DIR
      3. BASE_DIR
      4. 上级目录的 models/ 文件夹

    Args:
        model_path: .rknn 模型文件路径（绝对路径或文件名）

    Returns:
        str: 配置文件完整路径，找不到返回 None
    """
    if not model_path:
        return None

    stem = os.path.splitext(os.path.basename(model_path))[0]
    config_name = stem + '.json'

    search_paths = []

    # 1. 模型文件同目录
    model_dir = os.path.dirname(model_path)
    if model_dir:
        search_paths.append(os.path.join(model_dir, config_name))

    # 2. MODEL_DIR
    search_paths.append(os.path.join(MODEL_DIR, config_name))

    # 3. BASE_DIR
    search_paths.append(os.path.join(BASE_DIR, config_name))
    search_paths.append(os.path.join(CONF_DIR, config_name))

    # 4. 上级目录的 models 文件夹
    parent_model_dir = os.path.join(os.path.dirname(BASE_DIR), 'models')
    search_paths.append(os.path.join(parent_model_dir, config_name))

    for path in search_paths:
        if os.path.isfile(path) and os.path.getsize(path) > 0:
            return os.path.abspath(path)

    return None


def load_model_config(model_path):
    """加载模型对应的 JSON 配置文件

    自动查找与 .rknn 同名的 .json 配置文件并解析。
    配置文件由 RKNN 模型转换脚本生成，包含类别名、输入尺寸、输出格式等信息。

    Args:
        model_path: .rknn 模型文件路径

    Returns:
        dict: 配置字典，找不到返回 None
    """
    config_file = find_model_config(model_path)
    if not config_file:
        return None

    try:
        with open(config_file, 'r', encoding='utf-8-sig') as f:
            cfg = json.load(f)
    except (json.JSONDecodeError, IOError) as e:
        print(f"[Config] 模型配置文件解析失败: {config_file}: {e}")
        return None

    # 兼容性字段补齐
    cfg.setdefault('version', 'yolov8')
    cfg.setdefault('imgsz', 640)
    cfg.setdefault('platform', 'rk3588')
    cfg.setdefault('conf_thresh', 0.25)
    cfg.setdefault('nms_thresh', 0.45)
    cfg.setdefault('max_det', 300)
    cfg.setdefault('input_layout', 'nchw')
    cfg.setdefault('color_space', 'rgb')
    cfg.setdefault('normalize', [0.0, 1.0 / 255.0])
    cfg.setdefault('output_format', 'auto')

    # 处理 class_names：兼容 list 和 dict 两种格式
    class_names = cfg.get('class_names', {})
    if isinstance(class_names, list):
        class_names = {i: n for i, n in enumerate(class_names)}
    cfg['class_names'] = {int(k): str(v) for k, v in class_names.items()}
    cfg.setdefault('num_classes', len(cfg['class_names']) or 80)

    cfg['_config_file'] = config_file
    return cfg