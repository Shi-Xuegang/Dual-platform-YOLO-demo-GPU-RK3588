"""RK3588 系统资源监控模块

提供 CPU、内存、NPU、温度、磁盘、网络的实时采样与 HTTP 查询接口。
兼容非 RK3588 环境：当 NPU/温度相关节点不存在时返回 None 或默认值，
避免服务崩溃。
"""

import os
import re
import shutil
import time
import threading
from typing import Dict, List, Optional, Any

try:
    import psutil
except Exception:
    psutil = None  # type: ignore


class SystemMonitor:
    """后台定时采样系统资源，并提供最新快照。"""

    _instance = None
    _lock = threading.Lock()

    def __new__(cls, interval: float = 1.0):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance

    def __init__(self, interval: float = 1.0):
        if self._initialized:
            return
        self._initialized = True
        self.interval = max(0.5, interval)
        self._data: Dict[str, Any] = {
            "cpu_percent": 0.0,
            "cpu_per_core": [],
            "cpu_freq_mhz": 0.0,
            "memory_percent": 0.0,
            "memory_used_gb": 0.0,
            "memory_total_gb": 0.0,
            "npu_percent": None,
            "npu_cores": [],
            "npu_freq_mhz": None,
            "npu_status": "unknown",
            "temperature_c": None,
            "thermal_zones": [],
            "disk_percent": 0.0,
            "disk_used_gb": 0.0,
            "disk_total_gb": 0.0,
            "network_rx_kb_s": 0.0,
            "network_tx_kb_s": 0.0,
            "timestamp": time.time(),
        }
        self._data_lock = threading.Lock()
        self._last_net: Optional[Any] = None
        self._last_net_time: float = 0.0
        self._stop_event = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop_event.set()
        try:
            self._thread.join(timeout=2.0)
        except Exception:
            pass

    def _loop(self):
        """后台采样循环。"""
        while not self._stop_event.is_set():
            try:
                snapshot = self._sample()
                with self._data_lock:
                    self._data = snapshot
            except Exception as exc:
                print(f"[SystemMonitor] 采样异常: {exc}")
            self._stop_event.wait(self.interval)

    def _sample(self) -> Dict[str, Any]:
        now = time.time()
        snapshot = {
            "cpu_percent": self._cpu_percent(),
            "cpu_per_core": self._cpu_per_core(),
            "cpu_freq_mhz": self._cpu_freq(),
            "memory_percent": self._memory_percent(),
            "memory_used_gb": self._memory_used_gb(),
            "memory_total_gb": self._memory_total_gb(),
            "npu_percent": self._npu_percent(),
            "npu_cores": self._npu_cores_percent(),
            "npu_freq_mhz": self._npu_freq(),
            "npu_status": "unknown",
            "gpu_percent": None,
            "gpu_name": None,
            "gpu_mem_used_mb": None,
            "gpu_mem_total_mb": None,
            "gpu_temp_c": None,
            "platform": "unknown",
            "temperature_c": self._max_temperature(),
            "thermal_zones": self._thermal_zones(),
            "disk_percent": self._disk_percent(),
            "disk_used_gb": self._disk_used_gb(),
            "disk_total_gb": self._disk_total_gb(),
            "network_rx_kb_s": 0.0,
            "network_tx_kb_s": 0.0,
            "timestamp": now,
        }

        net_rates = self._network_rates(now)
        snapshot["network_rx_kb_s"] = net_rates["rx_kb_s"]
        snapshot["network_tx_kb_s"] = net_rates["tx_kb_s"]
        snapshot["npu_status"] = self._npu_status(
            snapshot.get("npu_percent"), snapshot.get("npu_freq_mhz")
        )
        gpu_info = self._gpu_info()
        snapshot.update(gpu_info)
        platform = self._resolve_platform(snapshot)
        snapshot["platform"] = platform
        if platform == "gpu" and snapshot.get("gpu_percent") is not None:
            snapshot["npu_status"] = "gpu"
        # GPU 温度写入总温度（更贴近算力芯片）
        if snapshot.get("gpu_temp_c") is not None:
            if snapshot.get("temperature_c") is None or platform == "gpu":
                snapshot["temperature_c"] = snapshot["gpu_temp_c"]
        return snapshot

    def get_snapshot(self) -> Dict[str, Any]:
        with self._data_lock:
            return dict(self._data)

    # === CPU ===
    def _cpu_percent(self) -> float:
        if psutil is None:
            return 0.0
        try:
            return psutil.cpu_percent(interval=None)
        except Exception:
            return 0.0

    def _cpu_per_core(self) -> List[float]:
        if psutil is None:
            return []
        try:
            return psutil.cpu_percent(interval=None, percpu=True)
        except Exception:
            return []

    def _cpu_freq(self) -> float:
        if psutil is None:
            return 0.0
        try:
            freq = psutil.cpu_freq()
            if freq and freq.current:
                return float(freq.current)
        except Exception:
            pass
        return 0.0

    # === Memory ===
    def _memory_percent(self) -> float:
        if psutil is None:
            return 0.0
        try:
            return psutil.virtual_memory().percent
        except Exception:
            return 0.0

    def _memory_used_gb(self) -> float:
        if psutil is None:
            return 0.0
        try:
            return round(psutil.virtual_memory().used / (1024 ** 3), 2)
        except Exception:
            return 0.0

    def _memory_total_gb(self) -> float:
        if psutil is None:
            return 0.0
        try:
            return round(psutil.virtual_memory().total / (1024 ** 3), 2)
        except Exception:
            return 0.0

    # === NPU (RK3588) ===
    def _npu_cores_percent(self) -> List[Optional[float]]:
        """返回 [Core0, Core1, Core2] 负载百分比；读不到则为空列表。"""
        debug_paths = [
            "/sys/kernel/debug/rknpu/load",
            "/sys/class/rknpu/rknpu/load",
        ]
        for path in debug_paths:
            try:
                if not os.path.exists(path):
                    continue
                with open(path, "r", encoding="utf-8") as f:
                    text = f.read()
                # "NPU load:  Core0: 12%, Core1: 0%, Core2: 3%,"
                cores = []
                for m in re.finditer(r"Core\s*(\d+)\s*:\s*([\d.]+)\s*%?", text, re.I):
                    cores.append((int(m.group(1)), float(m.group(2))))
                if cores:
                    cores.sort(key=lambda x: x[0])
                    return [round(v, 1) for _, v in cores]
                # "0, 0, 0" / "0% 0% 0%"
                values = []
                for part in text.replace(",", " ").split():
                    part = part.strip().rstrip("%")
                    try:
                        values.append(round(float(part), 1))
                    except ValueError:
                        continue
                if len(values) >= 3:
                    return values[:3]
            except Exception:
                continue
        return []

    def _npu_percent(self) -> Optional[float]:
        """读取 RKNPU 负载百分比。

        优先使用 debugfs 每核心负载（更准确），回退到 devfreq 聚合路径。
        1) debugfs 每核心负载（需 root）
           - /sys/kernel/debug/rknpu/load  -> "NPU load: Core0: 0%, Core1: 0%, Core2: 0%,"
           - /sys/class/rknpu/rknpu/load   -> "0, 0, 0" 或 "0% 0% 0%"
        2) devfreq 聚合负载（无需 root，但部分板子返回频率档位而非负载）
           - /sys/class/devfreq/fdab0000.npu/load
           - /sys/devices/platform/fdab0000.npu/devfreq/fdab0000.npu/load
        """
        per_core = self._npu_cores_percent()
        if per_core:
            try:
                return round(sum(per_core) / len(per_core), 1)
            except Exception:
                pass

        # 1) debugfs 每核心负载（需 root，更准确）
        debug_paths = [
            "/sys/kernel/debug/rknpu/load",
            "/sys/class/rknpu/rknpu/load",
        ]
        for path in debug_paths:
            try:
                if os.path.exists(path):
                    with open(path, "r", encoding="utf-8") as f:
                        text = f.read()
                    # 典型输出： "NPU load:  Core0: 0%, Core1: 0%, Core2: 0%,"
                    # 或 "0, 0, 0" 或 "0% 0% 0%"
                    values = []
                    for part in text.replace(",", " ").split():
                        part = part.strip().rstrip("%")
                        try:
                            values.append(float(part))
                        except ValueError:
                            continue
                    if values:
                        return round(sum(values) / len(values), 1)
            except Exception:
                continue

        # 2) devfreq 聚合负载（无需 root，部分板子可能返回频率档位）
        #    RK3588 典型输出： "100@1000000000Hz" （@后为频率Hz，@前为频率档位索引，非负载）
        #    部分板子也可能是纯数字 "85"（此时为真实负载百分比）
        devfreq_paths = [
            "/sys/class/devfreq/fdab0000.npu/load",
            "/sys/devices/platform/fdab0000.npu/devfreq/fdab0000.npu/load",
        ]
        for path in devfreq_paths:
            try:
                if os.path.exists(path):
                    with open(path, "r", encoding="utf-8") as f:
                        text = f.read().strip()
                    # 若含 "@" 且后面是频率Hz值，说明前面是频率档位索引而非负载，跳过
                    if "@" in text:
                        freq_part = text.split("@", 1)[1].strip().rstrip("Hz")
                        try:
                            freq_val = float(freq_part)
                            if freq_val > 1000:  # 频率值远大于100，确认为频率档位格式
                                continue
                        except ValueError:
                            pass
                        load_str = text.split("@", 1)[0].strip()
                    else:
                        load_str = text
                    val = float(load_str)
                    # 部分板子返回 0-1000 千分比，归一化到 0-100
                    if val > 100:
                        val = val / 10.0
                    if 0 <= val <= 100:
                        return round(val, 1)
            except Exception:
                continue
        return None

    def _npu_freq(self) -> Optional[float]:
        """读取 RKNPU 频率并统一转换为 MHz；过滤离谱值。"""
        paths = [
            ("/sys/class/devfreq/fdab0000.npu/cur_freq", 1_000_000),  # Hz -> MHz
            ("/sys/class/rknpu/rknpu/clk", 1_000_000),
            ("/sys/class/rknpu/rknpu/freq", 1_000_000),
            ("/sys/kernel/debug/rknpu/clk", 1_000_000),
        ]
        for path, divisor in paths:
            try:
                if not os.path.exists(path):
                    continue
                with open(path, "r", encoding="utf-8") as f:
                    raw = f.read().strip().split()[0]
                value = float(raw)
                if value <= 0:
                    continue
                # 已是 MHz（常见几百～1000）
                if 100 <= value <= 2000:
                    return round(value, 1)
                # Hz
                mhz = value / float(divisor)
                # 有的节点给 kHz
                if mhz > 5000:
                    mhz = value / 1000.0
                if 50 <= mhz <= 2000:
                    return round(mhz, 1)
            except Exception:
                continue
        return None

    def _npu_status(self, percent: Optional[float], freq: Optional[float]) -> str:
        """前端展示用：ok / idle / no_permission / unavailable。"""
        if percent is not None:
            return "ok" if percent > 1.0 else "idle"
        # 读不到负载：有频率节点多半是权限/debugfs，而非没装 NPU
        if freq is not None:
            return "no_permission"
        debug_paths = (
            "/sys/kernel/debug/rknpu/load",
            "/sys/class/rknpu/rknpu/load",
        )
        if any(os.path.exists(p) for p in debug_paths):
            return "no_permission"
        return "unavailable"

    def _gpu_info(self) -> Dict[str, Any]:
        """读取 NVIDIA GPU 利用率（nvidia-smi 为准）；失败再尝试 torch 显存。"""
        info = {
            "gpu_percent": None,
            "gpu_name": None,
            "gpu_mem_used_mb": None,
            "gpu_mem_total_mb": None,
            "gpu_temp_c": None,
        }
        try:
            import subprocess
            out = subprocess.check_output(
                [
                    "nvidia-smi",
                    "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                    "--format=csv,noheader,nounits",
                ],
                timeout=2,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            line = (out or "").strip().splitlines()[0]
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 4:
                info["gpu_name"] = parts[0]
                try:
                    info["gpu_percent"] = round(float(parts[1]), 1)
                except ValueError:
                    info["gpu_percent"] = None
                try:
                    info["gpu_mem_used_mb"] = round(float(parts[2]), 1)
                except ValueError:
                    pass
                try:
                    info["gpu_mem_total_mb"] = round(float(parts[3]), 1)
                except ValueError:
                    pass
                if len(parts) >= 5:
                    try:
                        info["gpu_temp_c"] = round(float(parts[4]), 1)
                    except ValueError:
                        pass
                return info
        except Exception:
            pass
        try:
            import torch
            if torch.cuda.is_available():
                info["gpu_name"] = torch.cuda.get_device_name(0)
                try:
                    free_b, total_b = torch.cuda.mem_get_info(0)
                    used_b = int(total_b) - int(free_b)
                    info["gpu_mem_used_mb"] = round(used_b / (1024 ** 2), 1)
                    info["gpu_mem_total_mb"] = round(int(total_b) / (1024 ** 2), 1)
                except Exception:
                    pass
        except Exception:
            pass
        return info

    def _resolve_platform(self, snap: Optional[Dict[str, Any]] = None) -> str:
        """gpu | rk3588 | unknown — 优先读配置平台，再按本轮采样结果。"""
        try:
            from services.platform_mode import get_platform
            plat = str(get_platform() or "").strip().lower()
            if plat in ("gpu", "rk3588"):
                return plat
        except Exception:
            pass
        snap = snap or {}
        if snap.get("gpu_name") or snap.get("gpu_percent") is not None:
            return "gpu"
        if snap.get("npu_freq_mhz") is not None or snap.get("npu_cores"):
            return "rk3588"
        return "unknown"

    # === Temperature ===
    def _max_temperature(self) -> Optional[float]:
        zones = self._thermal_zones()
        if not zones:
            return None
        try:
            return max((z["temp_c"] for z in zones if z["temp_c"] is not None), default=None)
        except Exception:
            return None

    def _thermal_zones(self) -> List[Dict[str, Any]]:
        """读取所有 thermal zone 温度，兼容 psutil 和 sysfs。"""
        zones: List[Dict[str, Any]] = []
        if psutil is not None:
            try:
                sensors = psutil.sensors_temperatures()
                for name, entries in sensors.items():
                    for entry in entries:
                        if entry.current is not None:
                            zones.append({
                                "label": entry.label or name,
                                "temp_c": round(float(entry.current), 1)
                            })
                if zones:
                    return zones
            except Exception:
                pass

        try:
            base = "/sys/class/thermal"
            if not os.path.isdir(base):
                return zones
            for name in sorted(os.listdir(base)):
                if not name.startswith("thermal_zone"):
                    continue
                zone_path = os.path.join(base, name)
                temp_path = os.path.join(zone_path, "temp")
                type_path = os.path.join(zone_path, "type")
                if not os.path.exists(temp_path):
                    continue
                try:
                    with open(temp_path, "r", encoding="utf-8") as f:
                        temp_raw = int(f.read().strip())
                    temp_c = temp_raw / 1000.0
                    label = name
                    if os.path.exists(type_path):
                        with open(type_path, "r", encoding="utf-8") as f:
                            label = f.read().strip() or name
                    zones.append({"label": label, "temp_c": round(temp_c, 1)})
                except Exception:
                    continue
        except Exception:
            pass
        return zones

    # === Disk ===
    def _disk_root(self) -> str:
        """返回平台相关的根目录：Windows 为当前盘符，Linux 为 /。"""
        return os.path.abspath(os.sep)

    def _disk_usage(self):
        """优先使用 psutil，在 Windows+高版本 Python 兼容性异常时回退到 shutil。"""
        root = self._disk_root()
        if psutil is not None:
            try:
                return psutil.disk_usage(root)
            except SystemError:
                pass
            except Exception:
                pass
        try:
            return shutil.disk_usage(root)
        except Exception:
            pass
        # 最后尝试系统根目录（Linux / 或 Windows 盘符）
        try:
            return shutil.disk_usage(os.sep if os.name != 'nt' else 'C:')
        except Exception:
            return None

    def _disk_percent(self) -> float:
        usage = self._disk_usage()
        if usage is None:
            return 0.0
        try:
            return round(usage.used / usage.total * 100, 1)
        except Exception:
            return 0.0

    def _disk_used_gb(self) -> float:
        usage = self._disk_usage()
        if usage is None:
            return 0.0
        try:
            return round(usage.used / (1024 ** 3), 2)
        except Exception:
            return 0.0

    def _disk_total_gb(self) -> float:
        usage = self._disk_usage()
        if usage is None:
            return 0.0
        try:
            return round(usage.total / (1024 ** 3), 2)
        except Exception:
            return 0.0

    # === Network ===
    def _network_rates(self, now: float) -> Dict[str, float]:
        if psutil is None:
            return {"rx_kb_s": 0.0, "tx_kb_s": 0.0}
        try:
            counters = psutil.net_io_counters()
            if counters is None:
                return {"rx_kb_s": 0.0, "tx_kb_s": 0.0}
            if self._last_net is None or now <= self._last_net_time:
                self._last_net = counters
                self._last_net_time = now
                return {"rx_kb_s": 0.0, "tx_kb_s": 0.0}

            delta = now - self._last_net_time
            rx_kb_s = (counters.bytes_recv - self._last_net.bytes_recv) / 1024.0 / delta
            tx_kb_s = (counters.bytes_sent - self._last_net.bytes_sent) / 1024.0 / delta
            self._last_net = counters
            self._last_net_time = now
            return {
                "rx_kb_s": round(max(0.0, rx_kb_s), 1),
                "tx_kb_s": round(max(0.0, tx_kb_s), 1),
            }
        except Exception:
            return {"rx_kb_s": 0.0, "tx_kb_s": 0.0}


# 全局单例，采样周期 1 秒
_system_monitor = SystemMonitor(interval=1.0)


def get_system_snapshot() -> Dict[str, Any]:
    return _system_monitor.get_snapshot()


def get_system_monitor_data() -> Dict[str, Any]:
    """供前端展示使用的聚合数据。"""
    snap = get_system_snapshot()
    platform = str(snap.get("platform") or "unknown")
    npu_status = snap.get("npu_status")
    if platform == "gpu" and snap.get("gpu_percent") is not None:
        npu_status = "gpu"
    elif platform == "rk3588":
        npu_status = _system_monitor._npu_status(
            snap.get("npu_percent"), snap.get("npu_freq_mhz")
        )
    return {
        "status": "ok",
        "data": {
            "platform": platform,
            "cpu": {
                "percent": round(snap.get("cpu_percent", 0.0), 1),
                "cores": snap.get("cpu_per_core", []),
                "freq_mhz": round(snap.get("cpu_freq_mhz", 0.0), 1),
            },
            "memory": {
                "percent": round(snap.get("memory_percent", 0.0), 1),
                "used_gb": snap.get("memory_used_gb", 0.0),
                "total_gb": snap.get("memory_total_gb", 0.0),
            },
            "npu": {
                "percent": snap.get("npu_percent") if platform != "gpu" else None,
                "cores": snap.get("npu_cores") or [],
                "freq_mhz": snap.get("npu_freq_mhz"),
                "status": npu_status,
            },
            "gpu": {
                "percent": snap.get("gpu_percent"),
                "name": snap.get("gpu_name"),
                "mem_used_mb": snap.get("gpu_mem_used_mb"),
                "mem_total_mb": snap.get("gpu_mem_total_mb"),
                "temp_c": snap.get("gpu_temp_c"),
            },
            "temperature": {
                "max_c": snap.get("temperature_c"),
                "zones": snap.get("thermal_zones", []),
            },
            "disk": {
                "percent": round(snap.get("disk_percent", 0.0), 1),
                "used_gb": snap.get("disk_used_gb", 0.0),
                "total_gb": snap.get("disk_total_gb", 0.0),
            },
            "network": {
                "rx_kb_s": snap.get("network_rx_kb_s", 0.0),
                "tx_kb_s": snap.get("network_tx_kb_s", 0.0),
            },
            "timestamp": snap.get("timestamp", time.time()),
        },
    }
