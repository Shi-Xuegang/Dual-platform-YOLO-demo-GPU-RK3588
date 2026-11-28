"""本机业务库 heiyan_detect：受理 / 结果 / 影像路径。

只用 MySQL + 磁盘；不写 Redis。失败只打日志，不影响主流程。
"""
from __future__ import annotations

import json
import os
import threading
from typing import Any, Dict, List, Optional, Tuple

from config import BASE_DIR, conf_path

# RLock：避免 ensure_schema → migrate → get_setting → ensure_schema 自锁死锁
_lock = threading.RLock()
_initialized = False

_DEFAULT_MYSQL = {
    "enabled": True,
    "host": "127.0.0.1",
    "port": 3306,
    "user": "heiyan_app",
    "password": "",
    "database": "heiyan_detect",
    "charset": "utf8mb4",
}


def _load_mysql_config() -> Dict[str, Any]:
    """优先级：环境变量 > mysql_secret.json > exchange_config.json.mysql > 默认。

    密码不要写进代码默认值；现场用 scripts/create_heiyan_mysql_user.sql 建专用账号。
    """
    cfg = dict(_DEFAULT_MYSQL)
    path = conf_path("exchange_config.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        mysql = raw.get("mysql") if isinstance(raw, dict) else None
        if isinstance(mysql, dict):
            for k, v in mysql.items():
                if k == "password" and not str(v or "").strip():
                    continue
                cfg[k] = v
    except Exception:
        pass
    secret_path = conf_path("mysql_secret.json")
    try:
        if os.path.isfile(secret_path):
            with open(secret_path, "r", encoding="utf-8") as f:
                secret = json.load(f)
            if isinstance(secret, dict):
                cfg.update({k: secret[k] for k in secret if secret.get(k) not in (None, "")})
    except Exception as exc:
        print(f"[HeiyanDB] 读取 mysql_secret.json 失败: {exc}", flush=True)
    # 环境变量覆盖
    env_map = {
        "HEIYAN_MYSQL_HOST": "host",
        "HEIYAN_MYSQL_PORT": "port",
        "HEIYAN_MYSQL_USER": "user",
        "HEIYAN_MYSQL_PASSWORD": "password",
        "HEIYAN_MYSQL_DATABASE": "database",
    }
    for env_k, cfg_k in env_map.items():
        val = os.environ.get(env_k)
        if val is not None and str(val).strip() != "":
            cfg[cfg_k] = int(val) if cfg_k == "port" else val
    return cfg


def mysql_config_public() -> Dict[str, Any]:
    """供健康检查展示（已脱敏）。"""
    from services.secrets_util import mask_mapping
    return mask_mapping(_load_mysql_config())


def mysql_enabled() -> bool:
    cfg = _load_mysql_config()
    return bool(cfg.get("enabled", True))


def _connect(database: Optional[str] = None):
    import pymysql

    cfg = _load_mysql_config()
    return pymysql.connect(
        host=str(cfg.get("host") or "127.0.0.1"),
        port=int(cfg.get("port") or 3306),
        user=str(cfg.get("user") or "root"),
        password=str(cfg.get("password") or ""),
        database=database if database is not None else str(cfg.get("database") or "heiyan_detect"),
        charset=str(cfg.get("charset") or "utf8mb4"),
        autocommit=True,
        cursorclass=pymysql.cursors.DictCursor,
        connect_timeout=5,
        read_timeout=30,
        write_timeout=30,
    )


_SCHEMA_SQL = [
    """
    CREATE TABLE IF NOT EXISTS detect_session (
      id BIGINT AUTO_INCREMENT PRIMARY KEY,
      slbh VARCHAR(64) NOT NULL,
      hphm VARCHAR(32) NOT NULL DEFAULT '',
      hpzl VARCHAR(16) NOT NULL DEFAULT '',
      clsbdh VARCHAR(32) NOT NULL DEFAULT '',
      jcxbh VARCHAR(16) NOT NULL DEFAULT '',
      fxzt VARCHAR(8) NOT NULL DEFAULT '',
      fxfs VARCHAR(8) NOT NULL DEFAULT '',
      detect_mode VARCHAR(16) NOT NULL DEFAULT '',
      task_id VARCHAR(64) NOT NULL DEFAULT '',
      start_time VARCHAR(32) NOT NULL DEFAULT '',
      end_time VARCHAR(32) NOT NULL DEFAULT '',
      fxsj VARCHAR(32) NOT NULL DEFAULT '',
      push_status VARCHAR(16) NOT NULL DEFAULT '',
      push_message VARCHAR(512) NOT NULL DEFAULT '',
      result_status VARCHAR(16) NOT NULL DEFAULT '',
      result_message VARCHAR(512) NOT NULL DEFAULT '',
      media_status VARCHAR(16) NOT NULL DEFAULT '',
      media_message VARCHAR(512) NOT NULL DEFAULT '',
      payload_json LONGTEXT NULL,
      created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
      updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
      UNIQUE KEY uk_slbh (slbh),
      KEY idx_jcxbh_hphm (jcxbh, hphm),
      KEY idx_task_id (task_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS detect_result (
      id BIGINT AUTO_INCREMENT PRIMARY KEY,
      report_id BIGINT NOT NULL,
      slbh VARCHAR(64) NOT NULL DEFAULT '',
      task_id VARCHAR(64) NOT NULL DEFAULT '',
      jcxbh VARCHAR(16) NOT NULL DEFAULT '',
      vlpn VARCHAR(64) NOT NULL DEFAULT '',
      vlpn_color VARCHAR(32) NOT NULL DEFAULT '',
      detect_time VARCHAR(32) NOT NULL DEFAULT '',
      detect_method VARCHAR(16) NOT NULL DEFAULT '',
      ringelmann_level DECIMAL(8,2) NOT NULL DEFAULT 0,
      report_status VARCHAR(32) NOT NULL DEFAULT '',
      review_status VARCHAR(32) NOT NULL DEFAULT '',
      review_reason VARCHAR(512) NOT NULL DEFAULT '',
      hphm VARCHAR(32) NOT NULL DEFAULT '',
      hpys VARCHAR(32) NOT NULL DEFAULT '',
      clsbdh VARCHAR(32) NOT NULL DEFAULT '',
      jcsj VARCHAR(32) NOT NULL DEFAULT '',
      jcfs VARCHAR(32) NOT NULL DEFAULT '',
      jczbm VARCHAR(32) NOT NULL DEFAULT '',
      lmgdj VARCHAR(16) NOT NULL DEFAULT '',
      kpdzt VARCHAR(32) NOT NULL DEFAULT '',
      gxsxs VARCHAR(16) NOT NULL DEFAULT '',
      pfpd VARCHAR(16) NOT NULL DEFAULT '',
      pfjg1 VARCHAR(16) NOT NULL DEFAULT '',
      pfjg2 VARCHAR(16) NOT NULL DEFAULT '',
      pfjg3 VARCHAR(16) NOT NULL DEFAULT '',
      pjjg VARCHAR(16) NOT NULL DEFAULT '',
      pfxz VARCHAR(16) NOT NULL DEFAULT '',
      event_index INT NOT NULL DEFAULT 0,
      event_count INT NOT NULL DEFAULT 0,
      output_dir VARCHAR(512) NOT NULL DEFAULT '',
      clip_video_path VARCHAR(512) NOT NULL DEFAULT '',
      report_json LONGTEXT NULL,
      created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
      updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
      UNIQUE KEY uk_report_id (report_id),
      KEY idx_slbh (slbh),
      KEY idx_task_id (task_id),
      KEY idx_detect_time (detect_time),
      KEY idx_jcxbh (jcxbh)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS detect_media (
      id BIGINT AUTO_INCREMENT PRIMARY KEY,
      report_id BIGINT NOT NULL DEFAULT 0,
      slbh VARCHAR(64) NOT NULL DEFAULT '',
      media_type VARCHAR(32) NOT NULL DEFAULT '',
      file_path VARCHAR(1024) NOT NULL DEFAULT '',
      file_url VARCHAR(1024) NOT NULL DEFAULT '',
      file_size BIGINT NOT NULL DEFAULT 0,
      sort_no INT NOT NULL DEFAULT 0,
      created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
      KEY idx_report_id (report_id),
      KEY idx_slbh (slbh)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS heiyan_setting (
      cfg_key VARCHAR(64) NOT NULL,
      cfg_json LONGTEXT NOT NULL,
      updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
      PRIMARY KEY (cfg_key)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
]


def ensure_schema() -> bool:
    """创建库表（若不存在）。成功返回 True。"""
    global _initialized
    if not mysql_enabled():
        print("[HeiyanDB] mysql.enabled=false，跳过初始化", flush=True)
        return False
    cfg = _load_mysql_config()
    db_name = str(cfg.get("database") or "heiyan_detect")
    with _lock:
        if _initialized:
            return True
        try:
            try:
                conn = _connect(database=None)
                try:
                    with conn.cursor() as cur:
                        cur.execute(
                            f"CREATE DATABASE IF NOT EXISTS `{db_name}` "
                            "DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                        )
                finally:
                    conn.close()
            except Exception as create_exc:
                # 专用账号通常无建库权限，库已存在时直接连库即可
                print(f"[HeiyanDB] 跳过建库（可用已有库）: {create_exc}", flush=True)
            conn = _connect(database=db_name)
            try:
                with conn.cursor() as cur:
                    for sql in _SCHEMA_SQL:
                        cur.execute(sql)
                    # 兼容升级：推送重试计数
                    try:
                        cur.execute(
                            "ALTER TABLE detect_session "
                            "ADD COLUMN push_retry INT NOT NULL DEFAULT 0"
                        )
                    except Exception:
                        pass
                    # 兼容升级：结果/影像分状态回传
                    for col_sql in (
                        "ADD COLUMN result_status VARCHAR(16) NOT NULL DEFAULT ''",
                        "ADD COLUMN result_message VARCHAR(512) NOT NULL DEFAULT ''",
                        "ADD COLUMN media_status VARCHAR(16) NOT NULL DEFAULT ''",
                        "ADD COLUMN media_message VARCHAR(512) NOT NULL DEFAULT ''",
                    ):
                        try:
                            cur.execute(f"ALTER TABLE detect_session {col_sql}")
                        except Exception:
                            pass
                    # 兼容升级：媒体对外 URL
                    try:
                        cur.execute(
                            "ALTER TABLE detect_media "
                            "ADD COLUMN file_url VARCHAR(1024) NOT NULL DEFAULT ''"
                        )
                    except Exception:
                        pass
                    # 兼容升级：车牌栏可存批量视频文件名（含序号）
                    try:
                        cur.execute(
                            "ALTER TABLE detect_result "
                            "MODIFY COLUMN vlpn VARCHAR(64) NOT NULL DEFAULT ''"
                        )
                    except Exception:
                        pass
            finally:
                conn.close()
            _initialized = True
            print(f"[HeiyanDB] 已就绪 database={db_name} user={_load_mysql_config().get('user')}", flush=True)
        except Exception as exc:
            print(f"[HeiyanDB] 初始化失败: {exc}", flush=True)
            return False
    # 迁移必须在释放建表锁之后执行，否则 get_setting→ensure_schema 会死锁，端口永远起不来
    try:
        migrate_json_ledgers_once()
    except Exception as mig_exc:
        print(f"[HeiyanDB] JSON→MySQL 迁移跳过/失败: {mig_exc}", flush=True)
    return True


SETTING_EXCHANGE = "exchange"


def get_setting(cfg_key: str) -> Optional[Dict[str, Any]]:
    """读取 heiyan_setting 中的 JSON 对象。"""
    key = str(cfg_key or "").strip()
    if not key or not ensure_schema():
        return None
    try:
        conn = _connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT cfg_json FROM heiyan_setting WHERE cfg_key=%s LIMIT 1",
                    (key,),
                )
                row = cur.fetchone()
                if not row:
                    return None
                raw = row.get("cfg_json") or ""
                data = json.loads(raw) if raw else None
                return data if isinstance(data, dict) else None
        finally:
            conn.close()
    except Exception as exc:
        print(f"[HeiyanDB] get_setting({key}) 失败: {exc}", flush=True)
        return None


def set_setting(cfg_key: str, value: Dict[str, Any]) -> bool:
    """写入 heiyan_setting（整包 JSON）。"""
    key = str(cfg_key or "").strip()
    if not key or not isinstance(value, dict):
        return False
    if not ensure_schema():
        return False
    try:
        conn = _connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO heiyan_setting (cfg_key, cfg_json)
                    VALUES (%s, %s)
                    ON DUPLICATE KEY UPDATE cfg_json=VALUES(cfg_json)
                    """,
                    (key, _safe_json(value)),
                )
            return True
        finally:
            conn.close()
    except Exception as exc:
        print(f"[HeiyanDB] set_setting({key}) 失败: {exc}", flush=True)
        return False


def list_sessions_db(limit: int = 50) -> List[Dict[str, Any]]:
    """按更新时间倒序取会话（优先 payload_json 还原）。"""
    if not ensure_schema():
        return []
    try:
        limit = max(1, min(int(limit or 50), 500))
    except (TypeError, ValueError):
        limit = 50
    try:
        conn = _connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT slbh, hphm, hpzl, clsbdh, jcxbh, fxzt, fxfs, detect_mode,
                           task_id, start_time, end_time, fxsj, push_status, push_message,
                           result_status, result_message, media_status, media_message,
                           payload_json, updated_at
                    FROM detect_session
                    ORDER BY updated_at DESC
                    LIMIT %s
                    """,
                    (limit,),
                )
                return [_row_to_session(r) for r in (cur.fetchall() or [])]
        finally:
            conn.close()
    except Exception as exc:
        print(f"[HeiyanDB] list_sessions_db 失败: {exc}", flush=True)
        return []


def find_open_session_db(jcxbh: str, hphm: str) -> Optional[Dict[str, Any]]:
    """进行中会话：无 end_time 且 fxzt 为 0/1/2。"""
    if not ensure_schema():
        return None
    jcxbh = str(jcxbh or "").strip()
    hphm = str(hphm or "").strip()
    if not hphm:
        return None
    try:
        conn = _connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT slbh, hphm, hpzl, clsbdh, jcxbh, fxzt, fxfs, detect_mode,
                           task_id, start_time, end_time, fxsj, push_status, push_message,
                           result_status, result_message, media_status, media_message,
                           payload_json, updated_at
                    FROM detect_session
                    WHERE hphm=%s AND jcxbh=%s
                      AND (end_time IS NULL OR end_time='')
                      AND fxzt IN ('0','1','2')
                    ORDER BY start_time DESC
                    LIMIT 1
                    """,
                    (hphm, jcxbh),
                )
                row = cur.fetchone()
                return _row_to_session(row) if row else None
        finally:
            conn.close()
    except Exception as exc:
        print(f"[HeiyanDB] find_open_session_db 失败: {exc}", flush=True)
        return None


def _row_to_session(row: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not row:
        return {}
    session: Dict[str, Any] = {
        "slbh": row.get("slbh") or "",
        "hphm": row.get("hphm") or "",
        "hpzl": row.get("hpzl") or "",
        "clsbdh": row.get("clsbdh") or "",
        "jcxbh": row.get("jcxbh") or "",
        "fxzt": row.get("fxzt") or "",
        "fxfs": row.get("fxfs") or "",
        "detect_mode": row.get("detect_mode") or "",
        "task_id": row.get("task_id") or "",
        "start_time": row.get("start_time") or "",
        "end_time": row.get("end_time") or "",
        "fxsj": row.get("fxsj") or "",
        "push_status": row.get("push_status") or "",
        "push_message": row.get("push_message") or "",
        "result_status": row.get("result_status") or "",
        "result_message": row.get("result_message") or "",
        "media_status": row.get("media_status") or "",
        "media_message": row.get("media_message") or "",
        "updated_at": str(row.get("updated_at") or ""),
    }
    raw = row.get("payload_json") or ""
    if raw:
        try:
            payload = json.loads(raw)
            if isinstance(payload, dict):
                for k, v in payload.items():
                    if k not in session or session.get(k) in (None, ""):
                        session[k] = v
                    elif k in (
                        "signal_start", "signal_end", "signal_extras", "last_result",
                        "task_ids", "nvr_ids", "nvr_clip_path", "video_path",
                    ):
                        session[k] = v
                # 列字段以表列为准覆盖
                for col in (
                    "slbh", "hphm", "hpzl", "clsbdh", "jcxbh", "fxzt", "fxfs",
                    "detect_mode", "task_id", "start_time", "end_time", "fxsj",
                    "push_status", "push_message", "result_status", "result_message",
                    "media_status", "media_message",
                ):
                    if row.get(col) not in (None, ""):
                        session[col] = row.get(col)
        except Exception:
            pass
    return session


def migrate_json_ledgers_once() -> None:
    """一次性把旧 JSON 台账导入 MySQL（已有数据则跳过对应项）。"""
    if not ensure_schema():
        return
    # 标记：避免重复扫大文件
    flag = get_setting("_migrated_json_v1")
    if isinstance(flag, dict) and flag.get("done"):
        return

    sessions_n = 0
    reports_n = 0
    exchange_seeded = False

    # 1) 对接配置：DB 无 exchange 时从文件灌入
    try:
        if get_setting(SETTING_EXCHANGE) is None:
            path = conf_path("exchange_config.json")
            if os.path.isfile(path):
                with open(path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, dict) and raw:
                    # 密码不进 setting
                    mysql = dict(raw.get("mysql") or {})
                    mysql.pop("password", None)
                    raw = dict(raw)
                    if mysql:
                        raw["mysql"] = mysql
                    if set_setting(SETTING_EXCHANGE, raw):
                        exchange_seeded = True
                        print("[HeiyanDB] 已迁移 exchange_config → heiyan_setting", flush=True)
                        # 磁盘文件瘦身为 MySQL 引导，避免继续当业务主配置
                        try:
                            from services.exchange_store import _write_bootstrap_file
                            mysql_boot = dict(raw.get("mysql") or {})
                            mysql_boot.pop("password", None)
                            _write_bootstrap_file(mysql_boot)
                        except Exception as slim_exc:
                            print(f"[HeiyanDB] 瘦身 exchange_config 跳过: {slim_exc}", flush=True)
    except Exception as exc:
        print(f"[HeiyanDB] 迁移 exchange_config 失败: {exc}", flush=True)

    # 2) 会话
    try:
        conn = _connect()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) AS c FROM detect_session")
                cnt = int((cur.fetchone() or {}).get("c") or 0)
        finally:
            conn.close()
        if cnt == 0:
            sess_path = os.path.join(BASE_DIR, "data", "exchange_sessions.json")
            if os.path.isfile(sess_path):
                with open(sess_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    for session in data.values():
                        if isinstance(session, dict) and session.get("slbh"):
                            upsert_session(session)
                            sessions_n += 1
                    print(f"[HeiyanDB] 已迁移会话 JSON → detect_session: {sessions_n}", flush=True)
    except Exception as exc:
        print(f"[HeiyanDB] 迁移会话失败: {exc}", flush=True)

    # 3) 上报
    try:
        conn = _connect()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) AS c FROM detect_result")
                cnt = int((cur.fetchone() or {}).get("c") or 0)
        finally:
            conn.close()
        if cnt == 0:
            rep_path = os.path.join(BASE_DIR, "data", "report_records.json")
            if os.path.isfile(rep_path):
                with open(rep_path, "r", encoding="utf-8") as f:
                    rows = json.load(f)
                if isinstance(rows, list):
                    for record in rows:
                        if isinstance(record, dict) and record.get("id") is not None:
                            upsert_report(record, slbh=str(record.get("slbh") or ""))
                            reports_n += 1
                    print(f"[HeiyanDB] 已迁移上报 JSON → detect_result: {reports_n}", flush=True)
    except Exception as exc:
        print(f"[HeiyanDB] 迁移上报失败: {exc}", flush=True)

    set_setting("_migrated_json_v1", {
        "done": True,
        "sessions": sessions_n,
        "reports": reports_n,
        "exchangeSeeded": exchange_seeded,
    })


def _safe_json(data: Any) -> str:
    try:
        return json.dumps(data, ensure_ascii=False, default=str)
    except Exception:
        return "{}"


def upsert_session(session: Dict[str, Any]) -> None:
    if not session or not session.get("slbh"):
        return
    if not ensure_schema():
        return
    try:
        conn = _connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO detect_session (
                      slbh, hphm, hpzl, clsbdh, jcxbh, fxzt, fxfs, detect_mode,
                      task_id, start_time, end_time, fxsj, push_status, push_message,
                      result_status, result_message, media_status, media_message, payload_json
                    ) VALUES (
                      %(slbh)s, %(hphm)s, %(hpzl)s, %(clsbdh)s, %(jcxbh)s, %(fxzt)s, %(fxfs)s,
                      %(detect_mode)s, %(task_id)s, %(start_time)s, %(end_time)s, %(fxsj)s,
                      %(push_status)s, %(push_message)s,
                      %(result_status)s, %(result_message)s, %(media_status)s, %(media_message)s,
                      %(payload_json)s
                    )
                    ON DUPLICATE KEY UPDATE
                      hphm=VALUES(hphm), hpzl=VALUES(hpzl), clsbdh=VALUES(clsbdh),
                      jcxbh=VALUES(jcxbh), fxzt=VALUES(fxzt), fxfs=VALUES(fxfs),
                      detect_mode=VALUES(detect_mode), task_id=VALUES(task_id),
                      start_time=VALUES(start_time), end_time=VALUES(end_time),
                      fxsj=VALUES(fxsj), push_status=VALUES(push_status),
                      push_message=VALUES(push_message),
                      result_status=VALUES(result_status), result_message=VALUES(result_message),
                      media_status=VALUES(media_status), media_message=VALUES(media_message),
                      payload_json=VALUES(payload_json)
                    """,
                    {
                        "slbh": str(session.get("slbh") or ""),
                        "hphm": str(session.get("hphm") or ""),
                        "hpzl": str(session.get("hpzl") or ""),
                        "clsbdh": str(session.get("clsbdh") or ""),
                        "jcxbh": str(session.get("jcxbh") or ""),
                        "fxzt": str(session.get("fxzt") or ""),
                        "fxfs": str(session.get("fxfs") or ""),
                        "detect_mode": str(session.get("detect_mode") or session.get("video_source") or ""),
                        "task_id": str(session.get("task_id") or ""),
                        "start_time": str(session.get("start_time") or ""),
                        "end_time": str(session.get("end_time") or ""),
                        "fxsj": str(session.get("fxsj") or ""),
                        "push_status": str(session.get("push_status") or ""),
                        "push_message": str(session.get("push_message") or "")[:500],
                        "result_status": str(session.get("result_status") or "")[:16],
                        "result_message": str(session.get("result_message") or "")[:500],
                        "media_status": str(session.get("media_status") or "")[:16],
                        "media_message": str(session.get("media_message") or "")[:500],
                        "payload_json": _safe_json(session),
                    },
                )
        finally:
            conn.close()
    except Exception as exc:
        print(f"[HeiyanDB] upsert_session 失败: {exc}", flush=True)


def _a4_fields_from_report(record: Dict[str, Any]) -> Dict[str, str]:
    rd = record.get("reportData") if isinstance(record.get("reportData"), dict) else {}
    ed = rd.get("ED")
    if ed in (1, "1", "合格"):
        pfpd = "合格"
    elif ed in (0, "0", "不合格"):
        pfpd = "不合格"
    else:
        pfpd = ""
    return {
        "hphm": str(record.get("vlpn") or rd.get("VLPN") or ""),
        "hpys": str(record.get("vlpn_color") or ""),
        "clsbdh": str(rd.get("VIN") or ""),
        "jcsj": str(record.get("detectTime") or ""),
        "jcfs": "摄像头" if record.get("detectMethod") == "camera" else "视频检测",
        "jczbm": str(rd.get("StationCode") or ""),
        "lmgdj": str(record.get("ringelmannLevel") if record.get("ringelmannLevel") is not None else rd.get("RingelmannLevel") or ""),
        "kpdzt": str(record.get("readabilityLabel") or ""),
        "gxsxs": str(rd.get("Flow_K") if rd.get("Flow_K") is not None else ""),
        "pfpd": pfpd,
        "pfjg1": str(rd.get("ER1") if rd.get("ER1") is not None else ""),
        "pfjg2": str(rd.get("ER2") if rd.get("ER2") is not None else ""),
        "pfjg3": str(rd.get("ER3") if rd.get("ER3") is not None else ""),
        "pjjg": str(rd.get("ERA") if rd.get("ERA") is not None else ""),
        "pfxz": str(rd.get("EL") if rd.get("EL") is not None else ""),
    }


def upsert_report(record: Dict[str, Any], slbh: str = "") -> None:
    if not record or record.get("id") is None:
        return
    if not ensure_schema():
        return
    a4 = _a4_fields_from_report(record)
    slbh = str(slbh or record.get("slbh") or "").strip()
    report_id = int(record["id"])
    try:
        conn = _connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO detect_result (
                      report_id, slbh, task_id, jcxbh, vlpn, vlpn_color, detect_time,
                      detect_method, ringelmann_level, report_status, review_status, review_reason,
                      hphm, hpys, clsbdh, jcsj, jcfs, jczbm, lmgdj, kpdzt, gxsxs, pfpd,
                      pfjg1, pfjg2, pfjg3, pjjg, pfxz, event_index, event_count,
                      output_dir, clip_video_path, report_json
                    ) VALUES (
                      %(report_id)s, %(slbh)s, %(task_id)s, %(jcxbh)s, %(vlpn)s, %(vlpn_color)s,
                      %(detect_time)s, %(detect_method)s, %(ringelmann_level)s, %(report_status)s,
                      %(review_status)s, %(review_reason)s, %(hphm)s, %(hpys)s, %(clsbdh)s,
                      %(jcsj)s, %(jcfs)s, %(jczbm)s, %(lmgdj)s, %(kpdzt)s, %(gxsxs)s, %(pfpd)s,
                      %(pfjg1)s, %(pfjg2)s, %(pfjg3)s, %(pjjg)s, %(pfxz)s, %(event_index)s,
                      %(event_count)s, %(output_dir)s, %(clip_video_path)s, %(report_json)s
                    )
                    ON DUPLICATE KEY UPDATE
                      slbh=VALUES(slbh), task_id=VALUES(task_id), jcxbh=VALUES(jcxbh),
                      vlpn=VALUES(vlpn), vlpn_color=VALUES(vlpn_color), detect_time=VALUES(detect_time),
                      detect_method=VALUES(detect_method), ringelmann_level=VALUES(ringelmann_level),
                      report_status=VALUES(report_status), review_status=VALUES(review_status),
                      review_reason=VALUES(review_reason), hphm=VALUES(hphm), hpys=VALUES(hpys),
                      clsbdh=VALUES(clsbdh), jcsj=VALUES(jcsj), jcfs=VALUES(jcfs), jczbm=VALUES(jczbm),
                      lmgdj=VALUES(lmgdj), kpdzt=VALUES(kpdzt), gxsxs=VALUES(gxsxs), pfpd=VALUES(pfpd),
                      pfjg1=VALUES(pfjg1), pfjg2=VALUES(pfjg2), pfjg3=VALUES(pfjg3), pjjg=VALUES(pjjg),
                      pfxz=VALUES(pfxz), event_index=VALUES(event_index), event_count=VALUES(event_count),
                      output_dir=VALUES(output_dir), clip_video_path=VALUES(clip_video_path),
                      report_json=VALUES(report_json)
                    """,
                    {
                        "report_id": report_id,
                        "slbh": slbh,
                        "task_id": str(record.get("task_id") or ""),
                        "jcxbh": str(record.get("jcxbh") or ""),
                        "vlpn": str(record.get("vlpn") or ""),
                        "vlpn_color": str(record.get("vlpn_color") or ""),
                        "detect_time": str(record.get("detectTime") or ""),
                        "detect_method": str(record.get("detectMethod") or ""),
                        "ringelmann_level": float(record.get("ringelmannLevel") or 0),
                        "report_status": str(record.get("reportStatus") or ""),
                        "review_status": str(record.get("reviewStatus") or ""),
                        "review_reason": str(record.get("reviewReason") or "")[:500],
                        "event_index": int(record.get("eventIndex") or 0),
                        "event_count": int(record.get("eventCount") or 0),
                        "output_dir": str(record.get("outputDir") or ""),
                        "clip_video_path": str(record.get("clipVideoPath") or ""),
                        "report_json": _safe_json(record),
                        **a4,
                    },
                )
                cur.execute("DELETE FROM detect_media WHERE report_id=%s", (report_id,))
                media_rows = _collect_media(record, slbh, report_id)
                for item in media_rows:
                    cur.execute(
                        """
                        INSERT INTO detect_media (
                          report_id, slbh, media_type, file_path, file_url, file_size, sort_no
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            report_id,
                            slbh,
                            item["media_type"],
                            item["file_path"],
                            item.get("file_url") or "",
                            item["file_size"],
                            item["sort_no"],
                        ),
                    )
        finally:
            conn.close()
    except Exception as exc:
        print(f"[HeiyanDB] upsert_report 失败: {exc}", flush=True)


def media_public_url(
    report_id: int,
    file_path: str,
    output_dir: str = "",
    slbh: str = "",
) -> str:
    """本机磁盘路径 → 可访问 http 地址。

    有受理号时优先对外形态：/heiyan/media/{slbh}/{文件名}
    否则回退页面用：/api/report/file/{report_id}/相对路径
    """
    from config import SERVER_PORT, public_base_host
    from services.media_naming import heiyan_media_url

    path = str(file_path or "").strip()
    if not path:
        return ""
    base = f"http://{public_base_host()}:{int(SERVER_PORT)}"
    if path.startswith("http://") or path.startswith("https://"):
        return path
    if path.startswith("/heiyan/media/"):
        return f"{base}{path}"
    if path.startswith("/api/"):
        return f"{base}{path}"

    slbh = str(slbh or "").strip()
    if slbh:
        url = heiyan_media_url(slbh, os.path.basename(path))
        if url:
            return url

    out = str(output_dir or "").strip()
    if report_id and out and os.path.isdir(out):
        try:
            root = os.path.realpath(out)
            full = os.path.realpath(path)
            if full == root or full.startswith(root + os.sep):
                rel = os.path.relpath(full, root).replace("\\", "/")
                return f"{base}/api/report/file/{int(report_id)}/{rel}"
        except Exception:
            pass
    return ""


def _collect_media(record: Dict[str, Any], slbh: str, report_id: int) -> List[Dict[str, Any]]:
    """收集媒体；同路径只保留一条；主短片 type=clip，其余短片=event_clip。"""
    from services.media_naming import collect_mp4_in_dir

    rows: List[Dict[str, Any]] = []
    sort_no = 0
    seen: set = set()
    output_dir = str(record.get("outputDir") or record.get("sessionOutputDir") or "")
    slbh = str(slbh or record.get("slbh") or "").strip()

    def add(path: str, media_type: str):
        nonlocal sort_no
        path = str(path or "").strip()
        if not path or not os.path.isfile(path):
            return
        try:
            key = os.path.realpath(path)
        except OSError:
            key = path
        if key in seen:
            return
        seen.add(key)
        size = os.path.getsize(path)
        url = media_public_url(report_id, path, output_dir, slbh=slbh)
        rows.append({
            "media_type": media_type,
            "file_path": path,
            "file_url": url,
            "file_size": size,
            "sort_no": sort_no,
        })
        sort_no += 1

    # 短视频：先主 clip，再其余（add 内按 realpath 去重）
    primary = str(record.get("clipVideoPath") or "").strip()
    clip_candidates: List[str] = []
    if primary:
        clip_candidates.append(primary)
    for p in record.get("eventClips") or []:
        if isinstance(p, dict):
            p = p.get("path") or ""
        if isinstance(p, str) and p.strip():
            clip_candidates.append(p.strip())
    clip_candidates.extend(collect_mp4_in_dir(output_dir))

    clip_added = 0
    for p in clip_candidates:
        before = len(rows)
        add(p, "clip" if clip_added == 0 else "event_clip")
        if len(rows) > before:
            clip_added += 1

    if output_dir and os.path.isdir(output_dir):
        # 优先推送抽检图（img）；证据帧（ev）其次
        det_dir = os.path.join(output_dir, "detected_images")
        if os.path.isdir(det_dir):
            for name in sorted(os.listdir(det_dir)):
                if name.lower().endswith((".jpg", ".jpeg", ".png")):
                    add(os.path.join(det_dir, name), "frame")
        ev_dir = os.path.join(output_dir, "evidence_frames")
        if os.path.isdir(ev_dir):
            for name in sorted(os.listdir(ev_dir)):
                if name.lower().endswith((".jpg", ".jpeg", ".png")):
                    add(os.path.join(ev_dir, name), "frame")
    return rows


def list_media_paths(slbh: str = "", report_id: int = 0) -> List[str]:
    items = list_media_items(slbh=slbh, report_id=report_id)
    return [str(i.get("path") or "") for i in items if i.get("path")]


def list_media_items(slbh: str = "", report_id: int = 0) -> List[Dict[str, Any]]:
    """返回媒体列表：type / path / url / size。优先 MySQL，失败回退报表 JSON。"""
    rows: List[Dict[str, Any]] = []
    if ensure_schema():
        try:
            conn = _connect()
            try:
                with conn.cursor() as cur:
                    if report_id:
                        cur.execute(
                            "SELECT media_type, file_path, file_url, file_size, report_id, slbh "
                            "FROM detect_media WHERE report_id=%s ORDER BY sort_no ASC, id ASC",
                            (int(report_id),),
                        )
                    elif slbh:
                        cur.execute(
                            "SELECT media_type, file_path, file_url, file_size, report_id, slbh "
                            "FROM detect_media WHERE slbh=%s ORDER BY sort_no ASC, id ASC",
                            (str(slbh),),
                        )
                    else:
                        return []
                    for r in cur.fetchall() or []:
                        path = str(r.get("file_path") or "")
                        url = str(r.get("file_url") or "")
                        rid = int(r.get("report_id") or 0)
                        row_slbh = str(r.get("slbh") or slbh or "").strip()
                        if path and row_slbh:
                            url = media_public_url(rid, path, slbh=row_slbh)
                        elif not url and path and rid:
                            url = media_public_url(
                                rid,
                                path,
                                os.path.dirname(path) if path else "",
                            )
                        rows.append({
                            "type": str(r.get("media_type") or ""),
                            "path": path,
                            "url": url,
                            "size": int(r.get("file_size") or 0),
                        })
            finally:
                conn.close()
        except Exception as exc:
            print(f"[HeiyanDB] list_media_items 失败: {exc}", flush=True)
            rows = []
    if rows:
        return rows
    # MySQL 空：从本机上报 JSON 补一份（含 URL）
    if not slbh and not report_id:
        return []
    try:
        from services.report_store import _load_all, _lock as report_lock
        with report_lock:
            records = list(_load_all())
        matched = []
        for rec in records:
            if report_id and int(rec.get("id") or 0) == int(report_id):
                matched.append(rec)
            elif slbh and str(rec.get("slbh") or "") == str(slbh):
                matched.append(rec)
        for rec in matched:
            rid = int(rec.get("id") or 0)
            for item in _collect_media(rec, str(slbh or rec.get("slbh") or ""), rid):
                rows.append({
                    "type": item["media_type"],
                    "path": item["file_path"],
                    "url": item.get("file_url") or "",
                    "size": item.get("file_size") or 0,
                })
    except Exception as exc:
        print(f"[HeiyanDB] list_media_items JSON 回退失败: {exc}", flush=True)
    return rows


def fetch_session_by_slbh(slbh: str) -> Optional[Dict[str, Any]]:
    """从 MySQL 取会话（JSON 丢失时的兜底）。"""
    if not slbh or not ensure_schema():
        return None
    try:
        conn = _connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT slbh, hphm, hpzl, clsbdh, jcxbh, fxzt, fxfs, detect_mode,
                           task_id, start_time, end_time, fxsj, push_status, push_message,
                           result_status, result_message, media_status, media_message,
                           payload_json
                    FROM detect_session WHERE slbh=%s LIMIT 1
                    """,
                    (str(slbh),),
                )
                row = cur.fetchone()
                if not row:
                    return None
                data = {
                    "slbh": row.get("slbh") or slbh,
                    "hphm": row.get("hphm") or "",
                    "hpzl": row.get("hpzl") or "",
                    "clsbdh": row.get("clsbdh") or "",
                    "jcxbh": row.get("jcxbh") or "",
                    "fxzt": row.get("fxzt") or "",
                    "fxfs": row.get("fxfs") or "",
                    "detect_mode": row.get("detect_mode") or "",
                    "task_id": row.get("task_id") or "",
                    "start_time": row.get("start_time") or "",
                    "end_time": row.get("end_time") or "",
                    "fxsj": row.get("fxsj") or "",
                    "push_status": row.get("push_status") or "",
                    "push_message": row.get("push_message") or "",
                    "result_status": row.get("result_status") or "",
                    "result_message": row.get("result_message") or "",
                    "media_status": row.get("media_status") or "",
                    "media_message": row.get("media_message") or "",
                }
                raw = row.get("payload_json") or ""
                if raw:
                    try:
                        payload = json.loads(raw)
                        if isinstance(payload, dict):
                            for k, v in payload.items():
                                if k not in data or data.get(k) in ("", None):
                                    data[k] = v
                    except Exception:
                        pass
                return data
        finally:
            conn.close()
    except Exception as exc:
        print(f"[HeiyanDB] fetch_session_by_slbh 失败: {exc}", flush=True)
        return None


def update_push_status(
    slbh: str,
    status: str,
    message: str = "",
    fxzt: str = "",
    *,
    result_status: Optional[str] = None,
    result_message: Optional[str] = None,
    media_status: Optional[str] = None,
    media_message: Optional[str] = None,
) -> None:
    """更新总览推送状态；分项传 None 表示不改，传字符串则写入（含空串）。"""
    if not slbh or not ensure_schema():
        return
    try:
        conn = _connect()
        try:
            with conn.cursor() as cur:
                sets = ["push_status=%s", "push_message=%s"]
                args: List[Any] = [status, (message or "")[:500]]
                if result_status is not None:
                    sets.append("result_status=%s")
                    args.append(str(result_status)[:16])
                if result_message is not None:
                    sets.append("result_message=%s")
                    args.append(str(result_message)[:500])
                if media_status is not None:
                    sets.append("media_status=%s")
                    args.append(str(media_status)[:16])
                if media_message is not None:
                    sets.append("media_message=%s")
                    args.append(str(media_message)[:500])
                if fxzt:
                    sets.append("fxzt=%s")
                    args.append(fxzt)
                args.append(slbh)
                cur.execute(
                    f"UPDATE detect_session SET {', '.join(sets)} WHERE slbh=%s",
                    args,
                )
        finally:
            conn.close()
    except Exception as exc:
        print(f"[HeiyanDB] update_push_status 失败: {exc}", flush=True)


def update_report_fields(report_id: int, fields: Dict[str, Any]) -> None:
    """同步复核等字段到 MySQL（双写）。"""
    if not report_id or not ensure_schema():
        return
    mapping = {
        "reviewStatus": "review_status",
        "reviewReason": "review_reason",
        "reportStatus": "report_status",
        "vlpn": "vlpn",
        "vlpn_color": "vlpn_color",
        "jcxbh": "jcxbh",
    }
    sets = []
    args: List[Any] = []
    for src, col in mapping.items():
        if src in fields:
            sets.append(f"{col}=%s")
            args.append(fields[src])
    if "report_json" in fields:
        sets.append("report_json=%s")
        args.append(fields["report_json"] if isinstance(fields["report_json"], str) else _safe_json(fields["report_json"]))
    if not sets:
        return
    args.append(int(report_id))
    try:
        conn = _connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    f"UPDATE detect_result SET {', '.join(sets)} WHERE report_id=%s",
                    args,
                )
        finally:
            conn.close()
    except Exception as exc:
        print(f"[HeiyanDB] update_report_fields 失败: {exc}", flush=True)


def delete_reports(report_ids: List[int]) -> None:
    ids = [int(x) for x in report_ids if x is not None]
    if not ids or not ensure_schema():
        return
    try:
        conn = _connect()
        try:
            with conn.cursor() as cur:
                placeholders = ",".join(["%s"] * len(ids))
                cur.execute(f"DELETE FROM detect_media WHERE report_id IN ({placeholders})", ids)
                cur.execute(f"DELETE FROM detect_result WHERE report_id IN ({placeholders})", ids)
        finally:
            conn.close()
    except Exception as exc:
        print(f"[HeiyanDB] delete_reports 失败: {exc}", flush=True)


def fetch_all_reports() -> List[Dict[str, Any]]:
    """读取 MySQL 中的完整上报 JSON 列表。"""
    if not ensure_schema():
        return []
    try:
        conn = _connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT report_id, report_json, jcxbh, detect_time FROM detect_result "
                    "ORDER BY detect_time DESC, report_id DESC"
                )
                out: List[Dict[str, Any]] = []
                for row in cur.fetchall():
                    raw = row.get("report_json") or ""
                    try:
                        item = json.loads(raw) if raw else {}
                    except Exception:
                        item = {}
                    if not isinstance(item, dict):
                        item = {}
                    if not item:
                        item = {
                            "id": row.get("report_id"),
                            "jcxbh": row.get("jcxbh") or "",
                            "detectTime": row.get("detect_time") or "",
                        }
                    item.setdefault("id", row.get("report_id"))
                    if row.get("jcxbh") and not item.get("jcxbh"):
                        item["jcxbh"] = row.get("jcxbh")
                    out.append(item)
                return out
        finally:
            conn.close()
    except Exception as exc:
        print(f"[HeiyanDB] fetch_all_reports 失败: {exc}", flush=True)
        return []


def fetch_reports_list_light(
    *,
    date_start: str = "",
    date_end: str = "",
    vlpn: str = "",
    detect_method: str = "",
    review_status: str = "",
    report_status: str = "",
    jcxbh: str = "",
    push_status: str = "",
    limit: int = 5000,
) -> List[Dict[str, Any]]:
    """列表专用：按条件过滤，只取标量列 + JSON 轻字段，不解析整包 report_json。

    避免每次刷新把全部 LONGTEXT 拉进 Python。limit 防止无日期时一次过大。
    """
    if not ensure_schema():
        return []
    where: List[str] = []
    args: List[Any] = []
    ds = str(date_start or "").strip()
    de = str(date_end or "").strip()
    if ds:
        where.append("detect_time >= %s")
        args.append(ds if len(ds) > 10 else f"{ds} 00:00:00")
    if de:
        where.append("detect_time <= %s")
        args.append(de if len(de) > 10 else f"{de} 23:59:59")
    if vlpn:
        where.append("vlpn LIKE %s")
        args.append(f"%{str(vlpn).strip()}%")
    if detect_method:
        where.append("detect_method = %s")
        args.append(str(detect_method).strip())
    if review_status:
        where.append("review_status = %s")
        args.append(str(review_status).strip())
    if report_status and report_status != "pending":
        where.append("report_status = %s")
        args.append(str(report_status).strip())
    if jcxbh:
        want = str(jcxbh).strip()
        if want in ("1", "2", "3"):
            want = want.zfill(2)
        where.append("jcxbh = %s")
        args.append(want)
    if push_status:
        where.append(
            "LOWER(IFNULL(JSON_UNQUOTE(JSON_EXTRACT(report_json, '$.pushStatus')), '')) = %s"
        )
        args.append(str(push_status).strip().lower())

    sql = (
        "SELECT report_id, slbh, task_id, jcxbh, vlpn, vlpn_color, detect_time, detect_method, "
        "ringelmann_level, report_status, review_status, event_index, event_count, kpdzt, "
        "JSON_UNQUOTE(JSON_EXTRACT(report_json, '$.startTime')) AS start_time, "
        "JSON_UNQUOTE(JSON_EXTRACT(report_json, '$.endTime')) AS end_time, "
        "JSON_UNQUOTE(JSON_EXTRACT(report_json, '$.pushStatus')) AS push_status, "
        "JSON_UNQUOTE(JSON_EXTRACT(report_json, '$.pushMessage')) AS push_message, "
        "JSON_UNQUOTE(JSON_EXTRACT(report_json, '$.readabilityStatus')) AS readability_status, "
        "JSON_UNQUOTE(JSON_EXTRACT(report_json, '$.smokeChannel')) AS smoke_channel, "
        "JSON_UNQUOTE(JSON_EXTRACT(report_json, '$.channelLabel')) AS channel_label, "
        "JSON_UNQUOTE(JSON_EXTRACT(report_json, '$.nvrId')) AS nvr_id "
        "FROM detect_result"
    )
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY detect_time DESC, report_id DESC LIMIT %s"
    args.append(max(1, min(int(limit or 5000), 20000)))

    try:
        conn = _connect()
        try:
            with conn.cursor() as cur:
                cur.execute(sql, args)
                rows = cur.fetchall() or []
        finally:
            conn.close()
    except Exception as exc:
        # 旧 MySQL 无 JSON 函数时回退：条件过滤后仍读 JSON（比全表好）
        print(f"[HeiyanDB] fetch_reports_list_light JSON 查询失败，回退: {exc}", flush=True)
        return _fetch_reports_list_light_fallback(
            date_start=ds,
            date_end=de,
            vlpn=vlpn,
            detect_method=detect_method,
            review_status=review_status,
            report_status=report_status,
            jcxbh=jcxbh,
            push_status=push_status,
            limit=limit,
        )

    out: List[Dict[str, Any]] = []
    for row in rows:
        label = str(row.get("kpdzt") or "").strip()
        status = str(row.get("readability_status") or "").strip()
        if not status and label:
            status = {
                "可判读": "readable",
                "受限": "limited",
                "不可判读": "unreadable",
            }.get(label, "")
        if not label and status:
            label = {
                "readable": "可判读",
                "limited": "受限",
                "unreadable": "不可判读",
            }.get(status, status)
        smoke_ch = row.get("smoke_channel")
        try:
            smoke_ch_i = int(smoke_ch) if smoke_ch not in (None, "", "null") else 0
        except (TypeError, ValueError):
            smoke_ch_i = 0
        item: Dict[str, Any] = {
            "id": row.get("report_id"),
            "slbh": str(row.get("slbh") or ""),
            "task_id": str(row.get("task_id") or ""),
            "jcxbh": str(row.get("jcxbh") or ""),
            "vlpn": str(row.get("vlpn") or ""),
            "vlpn_color": str(row.get("vlpn_color") or ""),
            "detectTime": str(row.get("detect_time") or ""),
            "startTime": str(row.get("start_time") or "").replace("null", ""),
            "endTime": str(row.get("end_time") or "").replace("null", ""),
            "detectMethod": str(row.get("detect_method") or ""),
            "ringelmannLevel": float(row.get("ringelmann_level") or 0),
            "reportStatus": str(row.get("report_status") or ""),
            "reviewStatus": str(row.get("review_status") or ""),
            "eventIndex": int(row.get("event_index") or 0),
            "eventCount": int(row.get("event_count") or 0),
            "pushStatus": str(row.get("push_status") or "").replace("null", ""),
            "pushMessage": str(row.get("push_message") or "").replace("null", ""),
            "readabilityLabel": label,
            "readabilityStatus": status,
            "reportData": {},
        }
        if smoke_ch_i > 0:
            item["smokeChannel"] = smoke_ch_i
        ch_label = str(row.get("channel_label") or "").replace("null", "").strip()
        if ch_label:
            item["channelLabel"] = ch_label
        nvr_raw = row.get("nvr_id")
        if nvr_raw not in (None, "", "null"):
            item["nvrId"] = nvr_raw
        out.append(item)
    return out


def _fetch_reports_list_light_fallback(
    *,
    date_start: str = "",
    date_end: str = "",
    vlpn: str = "",
    detect_method: str = "",
    review_status: str = "",
    report_status: str = "",
    jcxbh: str = "",
    push_status: str = "",
    limit: int = 5000,
) -> List[Dict[str, Any]]:
    """无 JSON_* 时：先按列过滤再解析 report_json（仍避免无条件全表）。"""
    where: List[str] = []
    args: List[Any] = []
    if date_start:
        where.append("detect_time >= %s")
        args.append(date_start if len(date_start) > 10 else f"{date_start} 00:00:00")
    if date_end:
        where.append("detect_time <= %s")
        args.append(date_end if len(date_end) > 10 else f"{date_end} 23:59:59")
    if vlpn:
        where.append("vlpn LIKE %s")
        args.append(f"%{str(vlpn).strip()}%")
    if detect_method:
        where.append("detect_method = %s")
        args.append(str(detect_method).strip())
    if review_status:
        where.append("review_status = %s")
        args.append(str(review_status).strip())
    if report_status and report_status != "pending":
        where.append("report_status = %s")
        args.append(str(report_status).strip())
    if jcxbh:
        want = str(jcxbh).strip()
        if want in ("1", "2", "3"):
            want = want.zfill(2)
        where.append("jcxbh = %s")
        args.append(want)
    sql = "SELECT report_id, report_json, jcxbh, detect_time FROM detect_result"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY detect_time DESC, report_id DESC LIMIT %s"
    args.append(max(1, min(int(limit or 5000), 20000)))
    try:
        conn = _connect()
        try:
            with conn.cursor() as cur:
                cur.execute(sql, args)
                rows = cur.fetchall() or []
        finally:
            conn.close()
    except Exception as exc:
        print(f"[HeiyanDB] list_light fallback 失败: {exc}", flush=True)
        return []

    want_push = str(push_status or "").strip().lower()
    out: List[Dict[str, Any]] = []
    for row in rows:
        raw = row.get("report_json") or ""
        try:
            item = json.loads(raw) if raw else {}
        except Exception:
            item = {}
        if not isinstance(item, dict):
            item = {}
        item.setdefault("id", row.get("report_id"))
        if row.get("jcxbh") and not item.get("jcxbh"):
            item["jcxbh"] = row.get("jcxbh")
        if not item.get("detectTime"):
            item["detectTime"] = row.get("detect_time") or ""
        # 列表不需要重媒体字段
        for heavy in (
            "smokeClips", "evidenceClips", "eventClips", "evidenceHashes",
            "algorithmSnapshot", "readability",
        ):
            item.pop(heavy, None)
        if want_push and str(item.get("pushStatus") or "").strip().lower() != want_push:
            continue
        out.append(item)
    return out


def _parse_report_row(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    raw = row.get("report_json") or ""
    try:
        data = json.loads(raw) if raw else None
    except Exception:
        data = None
    if not isinstance(data, dict):
        data = {}
    if not data and row.get("report_id") is None:
        return None
    data.setdefault("id", row.get("report_id"))
    if row.get("jcxbh") and not data.get("jcxbh"):
        data["jcxbh"] = row.get("jcxbh")
    if row.get("task_id") and not data.get("task_id"):
        data["task_id"] = row.get("task_id")
    if row.get("slbh") and not data.get("slbh"):
        data["slbh"] = row.get("slbh")
    return data


def fetch_report(report_id: int) -> Optional[Dict[str, Any]]:
    if not report_id or not ensure_schema():
        return None
    try:
        conn = _connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT report_id, slbh, task_id, jcxbh, report_json "
                    "FROM detect_result WHERE report_id=%s LIMIT 1",
                    (int(report_id),),
                )
                row = cur.fetchone()
                if not row:
                    return None
                return _parse_report_row(row)
        finally:
            conn.close()
    except Exception as exc:
        print(f"[HeiyanDB] fetch_report 失败: {exc}", flush=True)
        return None


def fetch_reports_by_task_id(task_id: str) -> List[Dict[str, Any]]:
    """同 task 的全部事件上报（详情 sibling 用），避免拉全库。"""
    tid = str(task_id or "").strip()
    if not tid or not ensure_schema():
        return []
    try:
        conn = _connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT report_id, slbh, task_id, jcxbh, report_json "
                    "FROM detect_result WHERE task_id=%s "
                    "ORDER BY event_index ASC, report_id ASC",
                    (tid,),
                )
                out: List[Dict[str, Any]] = []
                for row in cur.fetchall() or []:
                    item = _parse_report_row(row)
                    if item:
                        out.append(item)
                return out
        finally:
            conn.close()
    except Exception as exc:
        print(f"[HeiyanDB] fetch_reports_by_task_id 失败: {exc}", flush=True)
        return []


def fetch_reports_by_slbh(slbh: str) -> List[Dict[str, Any]]:
    """同受理号下全部上报（详情多通道用）。"""
    key = str(slbh or "").strip()
    if not key or not ensure_schema():
        return []
    try:
        conn = _connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT report_id, slbh, task_id, jcxbh, report_json "
                    "FROM detect_result WHERE slbh=%s "
                    "ORDER BY event_index ASC, report_id ASC",
                    (key,),
                )
                out: List[Dict[str, Any]] = []
                for row in cur.fetchall() or []:
                    item = _parse_report_row(row)
                    if item:
                        out.append(item)
                return out
        finally:
            conn.close()
    except Exception as exc:
        print(f"[HeiyanDB] fetch_reports_by_slbh 失败: {exc}", flush=True)
        return []


def get_result_a4_by_slbh(slbh: str) -> Optional[Dict[str, Any]]:
    """按受理号取最近一条结果，组装 A4 字段。"""
    if not slbh or not ensure_schema():
        return None
    try:
        conn = _connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT hphm, hpys, clsbdh, jcsj, jcfs, jczbm, lmgdj, kpdzt,
                           gxsxs, pfpd, pfjg1, pfjg2, pfjg3, pjjg, pfxz, slbh, report_id
                    FROM detect_result
                    WHERE slbh=%s
                    ORDER BY event_index ASC, report_id DESC
                    LIMIT 1
                    """,
                    (str(slbh),),
                )
                row = cur.fetchone()
                if not row:
                    return None
                return {
                    "HPHM": row.get("hphm") or "",
                    "HPYS": row.get("hpys") or "",
                    "CLSBDH": row.get("clsbdh") or "",
                    "JCSJ": row.get("jcsj") or "",
                    "JCFS": row.get("jcfs") or "",
                    "JCZBM": row.get("jczbm") or "",
                    "LMGDJ": str(row.get("lmgdj") or ""),
                    "KPDZT": row.get("kpdzt") or "",
                    "GXSXS": str(row.get("gxsxs") or ""),
                    "PFPD": row.get("pfpd") or "",
                    "PFJG1": str(row.get("pfjg1") or ""),
                    "PFJG2": str(row.get("pfjg2") or ""),
                    "PFJG3": str(row.get("pfjg3") or ""),
                    "PJJG": str(row.get("pjjg") or ""),
                    "PFXZ": str(row.get("pfxz") or ""),
                    "SLBH": row.get("slbh") or slbh,
                    "_report_id": row.get("report_id"),
                }
        finally:
            conn.close()
    except Exception as exc:
        print(f"[HeiyanDB] get_result_a4_by_slbh 失败: {exc}", flush=True)
        return None


def list_sessions_for_push(
    push_status: str = "",
    limit: int = 50,
    *,
    need_retry: bool = False,
) -> List[Dict[str, Any]]:
    if not ensure_schema():
        return []
    try:
        conn = _connect()
        try:
            with conn.cursor() as cur:
                sql = (
                    "SELECT slbh, hphm, jcxbh, fxzt, task_id, push_status, push_message, "
                    "result_status, result_message, media_status, media_message, "
                    "push_retry, start_time, end_time, updated_at FROM detect_session"
                )
                args: List[Any] = []
                if need_retry:
                    sql += (
                        " WHERE push_status IN ('failed','partial') "
                        "OR result_status='failed' OR media_status='failed'"
                    )
                elif push_status:
                    sql += " WHERE push_status=%s"
                    args.append(push_status)
                sql += " ORDER BY updated_at DESC LIMIT %s"
                args.append(int(limit))
                cur.execute(sql, args)
                return list(cur.fetchall() or [])
        finally:
            conn.close()
    except Exception as exc:
        print(f"[HeiyanDB] list_sessions_for_push 失败: {exc}", flush=True)
        return []


def bump_push_retry(slbh: str) -> int:
    if not slbh or not ensure_schema():
        return 0
    try:
        conn = _connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE detect_session SET push_retry=IFNULL(push_retry,0)+1 WHERE slbh=%s",
                    (str(slbh),),
                )
                cur.execute(
                    "SELECT push_retry FROM detect_session WHERE slbh=%s LIMIT 1",
                    (str(slbh),),
                )
                row = cur.fetchone() or {}
                return int(row.get("push_retry") or 0)
        finally:
            conn.close()
    except Exception as exc:
        print(f"[HeiyanDB] bump_push_retry 失败: {exc}", flush=True)
        return 0


def get_session_push_meta(slbh: str) -> Dict[str, Any]:
    if not slbh or not ensure_schema():
        return {}
    try:
        conn = _connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT push_status, push_message, push_retry, fxzt, "
                    "result_status, result_message, media_status, media_message "
                    "FROM detect_session WHERE slbh=%s LIMIT 1",
                    (str(slbh),),
                )
                return dict(cur.fetchone() or {})
        finally:
            conn.close()
    except Exception:
        return {}


def reconcile_summary() -> Dict[str, Any]:
    """JSON 与 MySQL 条数对账。"""
    from services.report_store import _load_all, _lock as report_lock
    from services.exchange_store import list_sessions as list_json_sessions

    with report_lock:
        json_reports = list(_load_all())
    json_sessions = list_json_sessions(limit=500)
    mysql_reports = 0
    mysql_sessions = 0
    mysql_media = 0
    if ensure_schema():
        try:
            conn = _connect()
            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT COUNT(*) AS c FROM detect_result")
                    mysql_reports = int((cur.fetchone() or {}).get("c") or 0)
                    cur.execute("SELECT COUNT(*) AS c FROM detect_session")
                    mysql_sessions = int((cur.fetchone() or {}).get("c") or 0)
                    cur.execute("SELECT COUNT(*) AS c FROM detect_media")
                    mysql_media = int((cur.fetchone() or {}).get("c") or 0)
            finally:
                conn.close()
        except Exception as exc:
            return {"ok": False, "message": str(exc)}
    return {
        "ok": True,
        "jsonReports": len(json_reports),
        "mysqlReports": mysql_reports,
        "jsonSessions": len(json_sessions),
        "mysqlSessions": mysql_sessions,
        "mysqlMedia": mysql_media,
        "reportDelta": len(json_reports) - mysql_reports,
        "sessionDelta": len(json_sessions) - mysql_sessions,
    }


def ping_mysql() -> Dict[str, Any]:
    if not mysql_enabled():
        return {"ok": False, "message": "mysql.enabled=false"}
    try:
        conn = _connect()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 AS ok")
                cur.fetchone()
            return {"ok": True, "config": mysql_config_public()}
        finally:
            conn.close()
    except Exception as exc:
        return {"ok": False, "message": str(exc), "config": mysql_config_public()}
