"""开机自启服务管理 — 将 app.py 注册为系统/用户级守护进程。

Linux: systemd（用户级免 root，系统级需 root）
Windows: 任务计划程序（开机登录后启动）

由 app.py 在首次启动时自动尝试注册用户级 systemd 服务；
也可手动执行: python app.py --install-boot
"""
from __future__ import annotations

import os
import sys
import subprocess
import shutil
from typing import Optional

from config import BASE_DIR, CONF_DIR

if CONF_DIR not in sys.path:
    sys.path.insert(0, CONF_DIR)
from logging_config import get_logger

logger = get_logger("boot_service")

SERVICE_NAME = "black-smoke"
_ENV_FLAG = "BLACK_SMOKE_SERVICE"


def is_running_as_service() -> bool:
    return os.environ.get(_ENV_FLAG) == "1"


def _python_exe() -> str:
    return os.path.realpath(sys.executable)


def _app_py() -> str:
    return os.path.join(BASE_DIR, "app.py")


def _linux_user_unit_path() -> str:
    return os.path.expanduser(f"~/.config/systemd/user/{SERVICE_NAME}.service")


def _linux_system_unit_path() -> str:
    return f"/etc/systemd/system/{SERVICE_NAME}.service"


def _build_linux_unit(python_exe: str, app_py: str, workdir: str, host: str, port: int) -> str:
    # 只等本地磁盘，不等 network-online：断网通电也能起服务，localhost 可访问
    log_dir = os.path.join(workdir, "logs")
    return f"""[Unit]
Description=上海机动车黑烟检测系统 (GPU)
After=local-fs.target
Wants=local-fs.target

[Service]
Type=simple
WorkingDirectory={workdir}
Environment=PYTHONUNBUFFERED=1
Environment={_ENV_FLAG}=1
Environment=MODEL_DIR={workdir}/models
Environment=OPENCV_FFMPEG_LOGLEVEL=8
Environment=OPENCV_LOG_LEVEL=ERROR
ExecStartPre=/bin/mkdir -p {log_dir}
ExecStart={python_exe} {app_py} --host {host} --port {port} --no-boot-install
Restart=always
RestartSec=5
StandardOutput=append:{log_dir}/app.log
StandardError=append:{log_dir}/app.log

[Install]
WantedBy=default.target
"""


def _run(cmd: list[str], *, check: bool = True) -> subprocess.CompletedProcess:
    logger.debug("执行: %s", " ".join(cmd))
    return subprocess.run(cmd, check=check, capture_output=True, text=True)


def _has_systemd() -> bool:
    return shutil.which("systemctl") is not None


def is_boot_service_installed() -> bool:
    if sys.platform.startswith("linux") and _has_systemd():
        if os.path.isfile(_linux_system_unit_path()):
            return True
        if os.path.isfile(_linux_user_unit_path()):
            return True
    if sys.platform == "win32":
        r = _run(
            ["schtasks", "/Query", "/TN", SERVICE_NAME],
            check=False,
        )
        return r.returncode == 0
    return False


def install_linux_user_service(host: str, port: int, *, start_now: bool = False) -> None:
    if not _has_systemd():
        raise RuntimeError("未找到 systemctl，无法注册开机自启")

    unit_path = _linux_user_unit_path()
    os.makedirs(os.path.dirname(unit_path), exist_ok=True)
    content = _build_linux_unit(_python_exe(), _app_py(), BASE_DIR, host, port)
    with open(unit_path, "w", encoding="utf-8") as f:
        f.write(content)

    _run(["systemctl", "--user", "daemon-reload"])
    _run(["systemctl", "--user", "enable", SERVICE_NAME])
    # 允许用户未登录时服务仍运行（断电重启后自动拉起）
    user = os.environ.get("USER") or os.environ.get("LOGNAME", "")
    if user:
        _run(["loginctl", "enable-linger", user], check=False)

    # 仅 --install-boot 时主动启动；普通 python app.py 由当前进程占用端口
    if start_now and not is_running_as_service():
        r = _run(["systemctl", "--user", "start", SERVICE_NAME], check=False)
        if r.returncode != 0 and "already" not in (r.stderr or "").lower():
            logger.debug("systemctl start: %s", r.stderr)

    logger.info("已注册 Linux 用户级开机自启: %s", unit_path)
    logger.info("断电重启后将自动运行；查看状态: systemctl --user status %s", SERVICE_NAME)


def install_linux_system_service(host: str, port: int, *, start_now: bool = False) -> None:
    if not hasattr(os, "geteuid") or os.geteuid() != 0:
        raise PermissionError("系统级服务需要 root 权限，请使用: sudo python app.py --install-boot-system")

    unit_path = _linux_system_unit_path()
    content = _build_linux_unit(_python_exe(), _app_py(), BASE_DIR, host, port)
    # 系统级 WantedBy
    content = content.replace("WantedBy=default.target", "WantedBy=multi-user.target")
    with open(unit_path, "w", encoding="utf-8") as f:
        f.write(content)

    _run(["systemctl", "daemon-reload"])
    _run(["systemctl", "enable", SERVICE_NAME])
    if start_now and not is_running_as_service():
        _run(["systemctl", "start", SERVICE_NAME], check=False)

    logger.info("已注册 Linux 系统级开机自启: %s", unit_path)


def install_windows_service(host: str, port: int) -> None:
    python_exe = _python_exe()
    app_py = _app_py()
    tr = f'"{python_exe}" "{app_py}" --host {host} --port {port} --no-boot-install'
    r = _run([
        "schtasks", "/Create",
        "/TN", SERVICE_NAME,
        "/TR", tr,
        "/SC", "ONSTART",
        "/RL", "HIGHEST",
        "/F",
    ], check=False)
    if r.returncode != 0:
        raise RuntimeError(f"注册 Windows 开机任务失败: {r.stderr or r.stdout}")
    logger.info("已注册 Windows 开机自启任务: %s", SERVICE_NAME)


def uninstall_boot_service() -> None:
    if sys.platform.startswith("linux") and _has_systemd():
        user_unit = _linux_user_unit_path()
        if os.path.isfile(user_unit):
            _run(["systemctl", "--user", "disable", "--now", SERVICE_NAME], check=False)
            os.remove(user_unit)
            _run(["systemctl", "--user", "daemon-reload"], check=False)
            logger.info("已移除用户级开机自启")
        if os.path.isfile(_linux_system_unit_path()):
            if not hasattr(os, "geteuid") or os.geteuid() != 0:
                raise PermissionError("移除系统级服务需要 root: sudo python app.py --uninstall-boot")
            _run(["systemctl", "disable", "--now", SERVICE_NAME], check=False)
            os.remove(_linux_system_unit_path())
            _run(["systemctl", "daemon-reload"], check=False)
            logger.info("已移除系统级开机自启")
    elif sys.platform == "win32":
        _run(["schtasks", "/Delete", "/TN", SERVICE_NAME, "/F"], check=False)
        logger.info("已移除 Windows 开机自启任务")


def ensure_boot_service(host: str, port: int, *, system: bool = False) -> bool:
    """幂等注册开机自启。已安装或由服务进程启动时跳过。

    Returns:
        True 表示本次新注册或已存在；False 表示当前平台不支持或注册失败。
    """
    if is_running_as_service():
        return True
    if is_boot_service_installed():
        return True

    try:
        if sys.platform.startswith("linux"):
            if system or (hasattr(os, "geteuid") and os.geteuid() == 0):
                install_linux_system_service(host, port, start_now=False)
            else:
                install_linux_user_service(host, port, start_now=False)
            return True
        if sys.platform == "win32":
            install_windows_service(host, port)
            return True
    except Exception as exc:
        logger.warning("开机自启注册失败（可稍后执行 python app.py --install-boot）: %s", exc)
        return False
    return False


def install_boot_service(host: str, port: int, *, system: bool = False) -> None:
    """强制（重新）安装开机自启服务。"""
    uninstall_boot_service()
    if sys.platform.startswith("linux"):
        if system:
            install_linux_system_service(host, port, start_now=True)
        else:
            install_linux_user_service(host, port, start_now=True)
    elif sys.platform == "win32":
        install_windows_service(host, port)
    else:
        raise RuntimeError(f"不支持的平台: {sys.platform}")
