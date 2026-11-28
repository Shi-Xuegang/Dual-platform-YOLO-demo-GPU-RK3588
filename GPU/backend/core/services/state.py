"""共享运行时状态。"""
import threading

from config import load_saved_config, load_nvr_configs, DEFAULT_MODEL, CONFIG_FILE

task_states = {}
task_lock = threading.Lock()
TASK_STOP_TIMEOUT = 30

camera_streams = {}
camera_stream_lock = threading.Lock()

config_ws_clients = []
config_ws_lock = threading.Lock()

_saved = load_saved_config()
if _saved and isinstance(_saved, dict):
    yolo_config = _saved
    print(f"[配置] 从 {CONFIG_FILE} 加载已保存的配置")
else:
    yolo_config = dict(DEFAULT_MODEL)
    print(f"[配置] 使用默认配置（可通过前端配置页面修改并保存）")

nvr_configs = load_nvr_configs()
print(f"[配置] 加载已保存的NVR配置: {len(nvr_configs)} 个设备")
try:
    from services.line_store import ensure_profiles
    ensure_profiles()
    print("[配置] 检测线 01/02/03 配置已就绪")
except Exception as exc:
    print(f"[配置] 检测线配置初始化失败: {exc}")
