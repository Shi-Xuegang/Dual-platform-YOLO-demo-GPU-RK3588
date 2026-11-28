"""一期试验元数据：算法版本/参数快照 + 证据文件哈希 + meta.json。"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime
from typing import Any, Dict, List, Optional

from config import BASE_DIR, conf_path, find_model
from services.state import yolo_config

# 进程内缓存：同一模型文件（path+size+mtime）不重复算 SHA256
_MODEL_SHA_CACHE: Dict[str, str] = {}


def _sha256_file(path: str, chunk: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            buf = f.read(chunk)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest()


def _cached_model_sha256(path: str, size: int, mtime: float) -> str:
    key = f"{os.path.realpath(path)}|{size}|{int(mtime)}"
    hit = _MODEL_SHA_CACHE.get(key)
    if hit:
        return hit
    digest = _sha256_file(path)
    _MODEL_SHA_CACHE.clear()
    _MODEL_SHA_CACHE[key] = digest
    return digest


def build_algorithm_snapshot(model_path: str = "") -> Dict[str, Any]:
    """从当前 yolo_config + 模型文件生成可落盘快照。"""
    cfg = dict(yolo_config or {})
    model_file = str(cfg.get("model_file") or "")
    resolved = model_path or find_model(model_file) or ""
    model_meta = {
        "model_file": model_file,
        "model_path": resolved,
        "exists": bool(resolved and os.path.isfile(resolved)),
        "size_bytes": 0,
        "mtime": "",
        "sha256": "",
    }
    if model_meta["exists"]:
        try:
            st = os.stat(resolved)
            model_meta["size_bytes"] = int(st.st_size)
            model_meta["mtime"] = datetime.fromtimestamp(st.st_mtime).strftime(
                "%Y-%m-%d %H:%M:%S"
            )
            # 模型文件可能较大：仅对 ≤80MB 算哈希；同文件缓存避免每次收尾重算
            if st.st_size <= 80 * 1024 * 1024:
                model_meta["sha256"] = _cached_model_sha256(
                    resolved, int(st.st_size), float(st.st_mtime)
                )
        except Exception as exc:
            model_meta["error"] = str(exc)

    draw = cfg.get("draw_config") if isinstance(cfg.get("draw_config"), dict) else {}
    return {
        "capturedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "platform": "gpu",
        "model": model_meta,
        "params": {
            "confidence": cfg.get("confidence"),
            "nms_thresh": cfg.get("nms_thresh"),
            "fps": cfg.get("fps"),
            "stream_fps": cfg.get("stream_fps"),
            "input_size": cfg.get("input_size"),
            "label_name": draw.get("label_name"),
        },
        "config_file": conf_path("yolo_config.json"),
    }


def collect_evidence_hashes(
    output_dir: str,
    clip_video_path: str = "",
    evidence_frames: Optional[List[Dict]] = None,
) -> List[Dict[str, Any]]:
    """对关键证据算 SHA256：证据 JPG + 主短片（不再扫目录内全部 mp4/抽检图）。"""
    items: List[Dict[str, Any]] = []
    seen = set()

    def _add(path: str, role: str):
        if not path or not os.path.isfile(path):
            return
        real = os.path.realpath(path)
        if real in seen:
            return
        seen.add(real)
        try:
            rel = (
                os.path.relpath(path, output_dir).replace("\\", "/")
                if output_dir and os.path.isdir(output_dir)
                else os.path.basename(path)
            )
        except ValueError:
            rel = os.path.basename(path)
        try:
            digest = _sha256_file(path)
            size = os.path.getsize(path)
        except Exception as exc:
            items.append({
                "role": role,
                "path": path,
                "relPath": rel,
                "sha256": "",
                "size": 0,
                "error": str(exc),
            })
            return
        items.append({
            "role": role,
            "path": path,
            "relPath": rel,
            "sha256": digest,
            "size": int(size),
        })

    if evidence_frames:
        for ef in evidence_frames:
            _add(ef.get("save_path") or "", "evidence_frame")

    if output_dir and os.path.isdir(output_dir):
        ev_dir = os.path.join(output_dir, "evidence_frames")
        if os.path.isdir(ev_dir):
            for name in sorted(os.listdir(ev_dir)):
                if name.lower().endswith((".jpg", ".jpeg", ".png")):
                    _add(os.path.join(ev_dir, name), "evidence_frame")
        _add(os.path.join(output_dir, "detection_results.json"), "detection_results")

    # 仅主短片，避免对多段 clip 整文件反复哈希拖慢收尾
    if clip_video_path:
        _add(clip_video_path, "evidence_clip")
    elif output_dir and os.path.isdir(output_dir):
        for name in ("黑烟典型片段.mp4", "evidence_clip.mp4", "clip.mp4"):
            p = os.path.join(output_dir, name)
            if os.path.isfile(p):
                _add(p, "evidence_clip")
                break
        else:
            try:
                from services.media_naming import collect_mp4_in_dir
                mp4s = collect_mp4_in_dir(output_dir) or []
                if mp4s:
                    _add(mp4s[0], "evidence_clip")
            except Exception:
                pass

    return items


def write_trial_meta(
    output_dir: str,
    *,
    task_id: str = "",
    detect_method: str = "",
    readability: Optional[Dict[str, Any]] = None,
    algorithm_snapshot: Optional[Dict[str, Any]] = None,
    evidence_hashes: Optional[List[Dict[str, Any]]] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """写入 output_dir/meta.json，返回完整 meta 字典。"""
    meta = {
        "schema": "black_smoke_trial_meta_v1",
        "task_id": task_id,
        "detect_method": detect_method,
        "createdAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "readability": readability or {},
        "algorithmSnapshot": algorithm_snapshot or {},
        "evidenceHashes": evidence_hashes or [],
    }
    if extra:
        meta["extra"] = extra
    if output_dir:
        try:
            os.makedirs(output_dir, exist_ok=True)
            path = os.path.join(output_dir, "meta.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(meta, f, ensure_ascii=False, indent=2)
            # 再给 meta 自身补哈希（写完后回填）
            try:
                meta_hash = _sha256_file(path)
                meta["metaSha256"] = meta_hash
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(meta, f, ensure_ascii=False, indent=2)
            except Exception:
                pass
        except Exception as exc:
            print(f"[TrialMeta] 写入 meta.json 失败: {exc}")
    return meta


def build_export_bundle_files(record: Dict[str, Any]) -> List[tuple]:
    """返回 [(abs_path, zip_arcname), ...] 供导出 ZIP。"""
    files = []
    output_dir = record.get("outputDir") or ""
    rid = record.get("id")
    prefix = f"report_{rid}"

    # 记录本体
    # （由调用方 writestr report.json）

    if output_dir and os.path.isdir(output_dir):
        for name in ("meta.json", "detection_results.json"):
            p = os.path.join(output_dir, name)
            if os.path.isfile(p):
                files.append((p, f"{prefix}/{name}"))
        try:
            from services.media_naming import collect_mp4_in_dir

            for p in collect_mp4_in_dir(output_dir):
                files.append((p, f"{prefix}/{os.path.basename(p)}"))
        except Exception:
            p = os.path.join(output_dir, "黑烟典型片段.mp4")
            if os.path.isfile(p):
                files.append((p, f"{prefix}/黑烟典型片段.mp4"))
        for sub in ("evidence_frames", "detected_images"):
            sub_dir = os.path.join(output_dir, sub)
            if os.path.isdir(sub_dir):
                for name in sorted(os.listdir(sub_dir)):
                    if name.lower().endswith((".jpg", ".jpeg", ".png")):
                        files.append((os.path.join(sub_dir, name), f"{prefix}/{sub}/{name}"))
        # 证据视频：若哈希列表里有相对路径
        for item in record.get("evidenceHashes") or []:
            rel = item.get("relPath") or ""
            if not rel or rel in ("meta.json", "detection_results.json"):
                continue
            if rel.startswith("evidence_frames/") or rel.startswith("detected_images/"):
                continue
            if rel.lower().endswith(".mp4"):
                continue
            p = os.path.join(output_dir, rel.replace("/", os.sep))
            if os.path.isfile(p):
                files.append((p, f"{prefix}/{rel}"))

    clip = record.get("clipVideoPath") or ""
    if clip and os.path.isfile(clip):
        files.append((clip, f"{prefix}/clips/{os.path.basename(clip)}"))

    return files
