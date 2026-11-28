# -*- coding: utf-8 -*-
"""Replace http_watch.py from _demote_orphaned_queued through EOF with line-scoped impl."""
from pathlib import Path

p = Path(__file__).with_name("http_watch.py")
text = p.read_text(encoding="utf-8")
marker = "\ndef _demote_orphaned_queued("
idx = text.find(marker)
if idx < 0:
    raise SystemExit("marker not found")

head = text[:idx]
tail = r'''
def _demote_orphaned_queued(line, state: Optional[Dict[str, Any]] = None) -> int:
    """监视启动时：把遗留 queued 降为 downloaded，只允许补入队一次，禁止每轮重入。"""
    ln = _normalize_watch_line(line)
    n = 0
    with _state_io_lock:
        disk = _load_state(ln)
        processed = disk.setdefault("processed", {})
        for _k, v in list(processed.items()):
            if not isinstance(v, dict):
                continue
            if str(v.get("status") or "") == "queued":
                v["status"] = "downloaded"
                n += 1
        if n:
            _save_state(ln, disk)
        _sync_state_view(state, disk)
    if n:
        blog(
            "http_watch",
            "recover.queued",
            "孤儿 queued 降为 downloaded",
            level="WARNING",
            count=n,
            line=ln,
        )
    return n


def _effective_since_ts(cfg: Dict[str, Any], state: Dict[str, Any]) -> float:
    since = _parse_since(cfg.get("sinceDatetime") or "")
    prog_raw = str(state.get("processedProgress") or "").strip()
    prog = 0.0
    if prog_raw:
        try:
            prog = _parse_since(prog_raw)
        except ValueError:
            prog = 0.0
    return max(since, prog)


def reset_processed_progress(
    since_datetime: Optional[str] = None,
    line: Any = None,
) -> Dict[str, Any]:
    """将已处理进度改回与起始时间一致，并清空已处理标记以便重新入队/预览。"""
    ln = _normalize_watch_line(line)
    cfg = load_config(ln)
    target = str(
        since_datetime if since_datetime is not None else cfg.get("sinceDatetime") or ""
    ).strip()
    if target:
        try:
            _parse_since(target)
        except ValueError:
            return {"ok": False, "message": f"起始时间无效: {target}"}
    with _state_io_lock:
        state = _load_state(ln)
        old_prog = str(state.get("processedProgress") or "")
        old_count = len(state.get("processed") or {})
        state["processedProgress"] = target
        state["processed"] = {}
        _save_state(ln, state)
    rt = _rt(ln)
    with rt.lock:
        rt.status["processedProgress"] = target
        rt.status["message"] = (
            f"已重置进度 → {target or '（空，仅按起始时间）'}，清除 {old_count} 条已处理标记"
        )
    blog(
        "http_watch",
        "progress.reset",
        "重置已处理进度",
        level="WARNING",
        count=old_count,
        status=target or "",
        oldProgress=old_prog,
        line=ln,
    )
    return {
        "ok": True,
        "message": "已处理进度已改回与起始时间一致",
        "processedProgress": target,
        "previousProgress": old_prog,
        "clearedProcessed": old_count,
        "sinceDatetime": str(cfg.get("sinceDatetime") or ""),
        "line": ln,
    }


def preview(
    cfg: Optional[Dict[str, Any]] = None,
    *,
    max_head: int = 80,
    line: Any = None,
) -> Dict[str, Any]:
    """预览待处理列表。"""
    ln = _normalize_watch_line(
        (cfg or {}).get("line") if cfg and cfg.get("line") not in (None, "") else line
    )
    cfg = cfg or load_config(ln)
    cfg = dict(cfg)
    cfg["line"] = ln
    listing = list_remote_videos(cfg, max_head=max_head)
    state = _load_state(ln)
    since_ts = _effective_since_ts(cfg, state)
    processed = state.get("processed") or {}
    videos = []
    for it in listing.get("videos") or []:
        mt = float(it.get("mtimeTs") or 0)
        if mt and mt < since_ts:
            continue
        key = it.get("key") or _item_key(it)
        _, rec = _lookup_processed(processed, key, it)
        st = str(rec.get("status") or "")
        it2 = dict(it)
        it2["processStatus"] = st or "pending"
        if st in ("done", "detect_failed"):
            continue
        videos.append(it2)
    try:
        preview_limit = int(
            cfg.get("previewLimit") if cfg.get("previewLimit") is not None else 500
        )
    except (TypeError, ValueError):
        preview_limit = 500
    if preview_limit <= 0:
        shown = videos
    else:
        shown = videos[: min(preview_limit, 5000)]
    return {
        "listUrl": listing.get("listUrl"),
        "remoteCount": listing.get("count"),
        "sinceEffective": _fmt_ts(since_ts),
        "processedProgress": state.get("processedProgress") or "",
        "pendingCount": len(videos),
        "previewLimit": preview_limit,
        "videos": shown,
        "line": ln,
    }


def _safe_local_name(remote_name: str, key: str) -> str:
    base = os.path.basename(remote_name) or "video.mp4"
    stem, ext = os.path.splitext(base)
    ext = ext or ".mp4"
    stem = re.sub(r"[^\w\u4e00-\u9fff\-\.\(\) ]+", "_", stem).strip("._ ") or "video"
    digest = hashlib.md5(key.encode("utf-8", errors="ignore")).hexdigest()[:8]
    return f"{stem}_{digest}{ext}"


def _download_to_uploads(url: str, local_name: str) -> str:
    os.makedirs(SAMPLE_VIDEO_DIR, exist_ok=True)
    final_path = os.path.join(SAMPLE_VIDEO_DIR, local_name)
    part_path = final_path + ".part"
    if os.path.isfile(part_path):
        try:
            os.remove(part_path)
        except OSError:
            pass
    req = urllib.request.Request(
        _encode_url(url),
        headers={"User-Agent": "HeiYan-HttpWatch/1.0"},
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=600.0) as resp, open(part_path, "wb") as f:
        while True:
            chunk = resp.read(1024 * 256)
            if not chunk:
                break
            f.write(chunk)
    time.sleep(0.2)
    if os.path.isfile(final_path):
        try:
            os.remove(final_path)
        except OSError:
            pass
    os.replace(part_path, final_path)
    return final_path


def _mark_processed(
    line,
    state: Optional[Dict[str, Any]],
    key: str,
    *,
    status: str,
    name: str,
    local_path: str = "",
    error: str = "",
    mtime_ts: float = 0.0,
) -> Dict[str, Any]:
    """原子更新一条 processed（先读盘再改再写）。"""
    ln = _normalize_watch_line(line)
    key = _canonical_url_key(key) or str(key or "").strip()
    record = {
        "status": status,
        "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "name": name,
        "localPath": local_path,
        "error": error,
        "mtimeTs": mtime_ts,
    }
    with _state_io_lock:
        disk = _load_state(ln)
        processed = disk.setdefault("processed", {})
        processed[key] = record
        _purge_processed_aliases(
            processed, key, name=name, when_status=status,
        )
        if status == "done" and mtime_ts > 0:
            cur = str(disk.get("processedProgress") or "")
            cur_ts = 0.0
            if cur:
                try:
                    cur_ts = _parse_since(cur)
                except ValueError:
                    cur_ts = 0.0
            if mtime_ts >= cur_ts:
                disk["processedProgress"] = _fmt_ts(mtime_ts)
        _save_state(ln, disk)
        _sync_state_view(state, disk)
    rt = _rt(ln)
    with rt.lock:
        rt.status["processedProgress"] = (state or disk).get("processedProgress") or ""
    return record


def _is_in_detect_pipeline(line, key: str, name: str) -> bool:
    """该文件是否仍在 inflight / 离线队列中。"""
    ln = _normalize_watch_line(line)
    rt = _rt(ln)
    key_c = _canonical_url_key(key) or key
    base = os.path.basename(str(name or "")).strip()
    with rt.lock:
        for k in list(rt.inflight):
            ck = _canonical_url_key(k) or k
            if k == key or ck == key_c:
                return True
    try:
        q = odq.get_status()
    except Exception:
        return False
    src_want = _watch_source(ln)
    cur_name = str(q.get("currentFile") or "")
    cur_src = str(q.get("currentSource") or "")
    if base and cur_name and (
        cur_name == base or cur_name == name or os.path.basename(cur_name) == base
    ):
        if odq._source_matches(cur_src, src_want) or odq._source_matches(cur_src, "http_watch"):
            # 同线或未标注线的旧任务
            if cur_src in ("", "http_watch") or cur_src == src_want:
                return True
    for item in q.get("queue") or []:
        js = str(item.get("source") or "")
        if not (js == src_want or js in ("http_watch", "")):
            continue
        n = str(item.get("name") or "")
        if base and (n == base or n == name or os.path.basename(n) == base):
            return True
    return False


def _looks_already_detected(name: str) -> bool:
    base = os.path.basename(str(name or "")).strip()
    if not base:
        return False
    stem = os.path.splitext(base)[0]
    if not stem:
        return False
    try:
        from config import OUTPUT_DIR

        root = OUTPUT_DIR
        if not os.path.isdir(root):
            return False
        candidates = {stem, stem.replace(" ", "_"), stem.replace(" ", "")}
        for d in os.listdir(root):
            if d in candidates or d.startswith(stem + "_") or d.startswith(stem + "/"):
                full = os.path.join(root, d)
                if os.path.isdir(full):
                    return True
    except Exception:
        pass
    return False


def _heal_orphan_queued(
    line,
    state: Optional[Dict[str, Any]],
    key: str,
    *,
    name: str,
    local_path: str = "",
    mtime_ts: float = 0.0,
) -> str:
    ln = _normalize_watch_line(line)
    rt = _rt(ln)
    if _looks_already_detected(name):
        _mark_processed(
            ln, state, key,
            status="done",
            name=name,
            local_path=local_path,
            mtime_ts=mtime_ts,
        )
        with rt.lock:
            rt.inflight.discard(key)
            rt.inflight.discard(_canonical_url_key(key) or key)
        blog(
            "http_watch",
            "heal.queued_done",
            "孤儿 queued 已有检测结果，标为完成",
            level="WARNING",
            video=name,
            key=key,
            line=ln,
        )
        return "done"
    _mark_processed(
        ln, state, key,
        status="downloaded",
        name=name,
        local_path=local_path,
        mtime_ts=mtime_ts,
    )
    with rt.lock:
        rt.inflight.discard(key)
        rt.inflight.discard(_canonical_url_key(key) or key)
    blog(
        "http_watch",
        "heal.queued_demote",
        "孤儿 queued 降为 downloaded，允许补检",
        level="WARNING",
        video=name,
        key=key,
        line=ln,
    )
    return "downloaded"


def _busy_upload_paths() -> Set[str]:
    busy: Set[str] = set()
    with task_lock:
        for t in task_states.values():
            if not isinstance(t, dict):
                continue
            if t.get("status") not in (
                "pending", "starting", "running", "detecting",
                "paused", "stopping", "finalizing",
            ):
                continue
            p = t.get("video_path") or ""
            if p:
                try:
                    busy.add(os.path.realpath(p))
                except OSError:
                    busy.add(p)
    for ln in WATCH_LINES:
        rt = _rt(ln)
        with rt.lock:
            cur = str(rt.status.get("currentDownload") or "")
        if cur:
            busy.add(os.path.realpath(cur) if os.path.exists(cur) else cur)
    return busy


def cleanup_uploads(
    retain_hours: int = 168,
    max_gb: float = 20.0,
) -> Dict[str, Any]:
    """删除 uploads 中超过保留时长的文件；超容量再删最旧。"""
    root = SAMPLE_VIDEO_DIR
    os.makedirs(root, exist_ok=True)
    now = time.time()
    retain_sec = max(1, int(retain_hours)) * 3600
    busy = _busy_upload_paths()
    files: List[Dict[str, Any]] = []
    removed: List[str] = []
    for name in os.listdir(root):
        if name.startswith("."):
            continue
        full = os.path.join(root, name)
        if not os.path.isfile(full):
            continue
        if full.endswith(".part"):
            try:
                st = os.stat(full)
            except OSError:
                continue
            if now - st.st_mtime > 7200:
                try:
                    real = os.path.realpath(full)
                    if real not in busy:
                        os.remove(full)
                        removed.append(name)
                except OSError:
                    pass
            continue
        try:
            st = os.stat(full)
            real = os.path.realpath(full)
        except OSError:
            continue
        files.append({
            "name": name,
            "path": full,
            "real": real,
            "mtime": st.st_mtime,
            "size": st.st_size,
        })

    for f in files:
        if f["real"] in busy:
            continue
        if now - float(f["mtime"]) >= retain_sec:
            try:
                os.remove(f["path"])
                removed.append(f["name"])
                f["gone"] = True
            except OSError:
                pass

    remain = [f for f in files if not f.get("gone") and os.path.isfile(f["path"])]
    total = sum(int(f["size"]) for f in remain)
    limit = max(1.0, float(max_gb)) * (1024 ** 3)
    if total > limit:
        remain.sort(key=lambda x: float(x["mtime"]))
        for f in remain:
            if total <= limit:
                break
            if f["real"] in busy:
                continue
            try:
                os.remove(f["path"])
                removed.append(f["name"])
                total -= int(f["size"])
            except OSError:
                pass

    remain_bytes = 0
    try:
        for name in os.listdir(root):
            full = os.path.join(root, name)
            if os.path.isfile(full):
                remain_bytes += int(os.path.getsize(full))
    except OSError:
        remain_bytes = total

    return {
        "removed": removed,
        "removedCount": len(removed),
        "remainBytes": remain_bytes,
    }


def _ensure_cleanup_thread() -> None:
    global _cleanup_thread
    with _cleanup_lock:
        if _cleanup_thread and _cleanup_thread.is_alive():
            return

        def _loop():
            while True:
                try:
                    # 清理策略取各线中最严（保留小时最小、容量最小）
                    cfgs = load_all_configs()
                    retain = min(int(c.get("retainHours") or 168) for c in cfgs.values())
                    max_gb = min(float(c.get("maxUploadsGb") or 20) for c in cfgs.values())
                    cleanup_uploads(retain, max_gb)
                except Exception as exc:
                    blog(
                        "http_watch",
                        "cleanup.uploads_fail",
                        "uploads 清理失败",
                        level="ERROR",
                        error=str(exc),
                    )
                try:
                    from services.evidence import cleanup_old_session_dirs
                    cleanup_old_session_dirs(base_dir=None, scan_prefixes=("",))
                except Exception as exc:
                    blog(
                        "http_watch",
                        "cleanup.outputs_fail",
                        "outputs 清理失败",
                        level="ERROR",
                        error=str(exc),
                    )
                for _ in range(180):
                    time.sleep(10)

        t = threading.Thread(target=_loop, daemon=True, name="http-watch-cleanup")
        _cleanup_thread = t
        t.start()


def _on_detect_finished(result: Dict[str, Any]) -> None:
    job = result.get("job") or {}
    meta = job.get("meta") or {}
    ln = _normalize_watch_line(
        meta.get("watchLine") or job.get("line") or meta.get("line")
    )
    rt = _rt(ln)
    key = str(meta.get("key") or "").strip()
    name = str(job.get("name") or meta.get("remoteName") or "")
    mtime_ts = float(meta.get("mtimeTs") or 0)
    local_path = str(job.get("path") or "")
    if not key:
        key = _item_key({
            "url": meta.get("url") or "",
            "name": name or meta.get("remoteName") or "",
        })
    key = _canonical_url_key(key) or key
    if not key:
        blog(
            "http_watch",
            "detect.no_key",
            "检测结束但无去重 key",
            level="ERROR",
            video=name,
            line=ln,
        )
        return
    src = _watch_source(ln)
    if result.get("ok"):
        _mark_processed(
            ln, None, key,
            status="done",
            name=name,
            local_path=local_path,
            mtime_ts=mtime_ts,
        )
        with rt.lock:
            rt.inflight.discard(key)
            rt.inflight.discard(_canonical_url_key(key) or key)
            rt.status["detectDone"] = int(rt.status.get("detectDone") or 0) + 1
            rt.status["message"] = f"检测完成: {name}"
        blog("http_watch", "detect.done", "检测完成", video=name, key=key, source=src, line=ln)
    else:
        err = str(result.get("error") or result.get("status") or "failed")
        _mark_processed(
            ln, None, key,
            status="detect_failed",
            name=name,
            local_path=local_path,
            error=err,
            mtime_ts=mtime_ts,
        )
        with rt.lock:
            rt.inflight.discard(key)
            rt.inflight.discard(_canonical_url_key(key) or key)
            rt.status["detectFailed"] = int(rt.status.get("detectFailed") or 0) + 1
        _push_error(ln, name, _humanize_error(err, action="detect"))
        blog(
            "http_watch",
            "detect.fail",
            "检测失败",
            level="ERROR",
            video=name,
            key=key,
            error=err,
            source=src,
            line=ln,
        )


def _watch_loop(line, cfg: Dict[str, Any]) -> None:
    ln = _normalize_watch_line(line)
    rt = _rt(ln)
    list_url = ""
    try:
        list_url = build_list_url(cfg)
    except Exception as exc:
        with rt.lock:
            rt.status["state"] = "idle"
            rt.status["message"] = str(exc)
            rt.thread = None
        return

    with rt.lock:
        rt.status["state"] = "running"
        rt.status["line"] = ln
        rt.status["listUrl"] = list_url
        rt.status["message"] = f"HTTP 监视运行中（{ln} 线）"
        rt.status["startedAt"] = time.strftime("%Y-%m-%d %H:%M:%S")
        rt.status["finishedAt"] = ""
        rt.status["downloaded"] = 0
        rt.status["enqueued"] = 0
        rt.status["detectDone"] = 0
        rt.status["detectFailed"] = 0
        rt.status["skipped"] = 0
        rt.status["errors"] = []

    try:
        _demote_orphaned_queued(ln)
    except Exception as exc:
        blog(
            "http_watch",
            "recover.fail",
            "启动恢复 queued 失败",
            level="ERROR",
            error=str(exc),
            line=ln,
        )

    _ensure_cleanup_thread()
    blog(
        "http_watch",
        "watch.start",
        "开始监视",
        url=list_url,
        status=str(cfg.get("sinceDatetime") or ""),
        line=ln,
    )

    try:
        while not rt.stop_flag.is_set():
            cfg = load_config(ln)
            interval = max(5, int(cfg.get("pollIntervalSec") or 15))
            try:
                _poll_once(ln, cfg)
            except Exception as exc:
                traceback.print_exc()
                nice = _humanize_error(exc, action="poll")
                with rt.lock:
                    rt.status["message"] = nice
                _push_error(ln, "", nice)
                blog(
                    "http_watch",
                    "poll.fail",
                    nice,
                    level="ERROR",
                    error=str(exc),
                    url=list_url,
                    line=ln,
                )
            with rt.lock:
                rt.status["lastPollAt"] = time.strftime("%Y-%m-%d %H:%M:%S")
            for _ in range(interval):
                if rt.stop_flag.is_set():
                    break
                time.sleep(1.0)
    finally:
        with rt.lock:
            rt.status["state"] = "idle"
            rt.status["currentDownload"] = ""
            rt.status["finishedAt"] = time.strftime("%Y-%m-%d %H:%M:%S")
            if rt.stop_flag.is_set():
                rt.status["message"] = f"监视已停止（{ln} 线）"
            elif not rt.status.get("message"):
                rt.status["message"] = f"监视结束（{ln} 线）"
            rt.thread = None
        blog("http_watch", "watch.stop", "监视结束", url=list_url, line=ln)


def _poll_once(line, cfg: Dict[str, Any]) -> None:
    ln = _normalize_watch_line(line)
    rt = _rt(ln)
    listing = list_remote_videos(cfg, max_head=40)
    state = _load_state(ln)
    since_ts = _effective_since_ts(cfg, state)
    processed = state.get("processed") or {}
    stable_wait = max(0, int(cfg.get("stableWaitSec") or 0))

    videos = listing.get("videos") or []
    poll_stats = {
        "found": len(videos),
        "skippedBeforeSince": 0,
        "skippedDone": 0,
        "skippedQueued": 0,
        "skippedInflight": 0,
        "downloaded": 0,
        "enqueued": 0,
        "downloadFailed": 0,
    }

    for it in videos:
        if rt.stop_flag.is_set():
            break
        with _state_io_lock:
            fresh = _load_state(ln)
            _sync_state_view(state, fresh)
            processed = state.get("processed") or {}
            since_ts = _effective_since_ts(cfg, state)

        mt = float(it.get("mtimeTs") or 0)
        if mt and mt < since_ts:
            with rt.lock:
                rt.status["skipped"] = int(rt.status.get("skipped") or 0) + 1
            poll_stats["skippedBeforeSince"] += 1
            continue
        key = it.get("key") or _item_key(it)
        if not key:
            continue
        found_key, rec = _lookup_processed(processed, key, it)
        st = str(rec.get("status") or "")
        if st in ("done", "detect_failed"):
            if found_key and found_key != key:
                _mark_processed(
                    ln, state, key,
                    status=st,
                    name=str(rec.get("name") or it.get("name") or ""),
                    local_path=str(rec.get("localPath") or ""),
                    error=str(rec.get("error") or ""),
                    mtime_ts=float(rec.get("mtimeTs") or mt or 0),
                )
                processed = state.get("processed") or {}
            poll_stats["skippedDone"] += 1
            continue

        with rt.lock:
            already_inflight = key in rt.inflight or (
                bool(found_key) and found_key in rt.inflight
            )
        if already_inflight:
            poll_stats["skippedInflight"] += 1
            continue

        local_path = str(rec.get("localPath") or "")
        name = str(it.get("name") or rec.get("name") or "video.mp4")
        if st == "queued":
            if _is_in_detect_pipeline(ln, key, name):
                poll_stats["skippedQueued"] += 1
                continue
            healed = _heal_orphan_queued(
                ln, state, key,
                name=name,
                local_path=local_path,
                mtime_ts=float(rec.get("mtimeTs") or mt or 0),
            )
            processed = state.get("processed") or {}
            if healed == "done":
                poll_stats["skippedDone"] += 1
                continue
            st = "downloaded"
            _, rec = _lookup_processed(processed, key, it)
            local_path = str(rec.get("localPath") or local_path)
        if st == "downloaded":
            if found_key and found_key != key and str(rec.get("status") or "") == "downloaded":
                _mark_processed(
                    ln, state, key,
                    status="downloaded",
                    name=name,
                    local_path=local_path,
                    mtime_ts=float(rec.get("mtimeTs") or mt or 0),
                )
                processed = state.get("processed") or {}
            if local_path and os.path.isfile(local_path):
                if _enqueue_local(ln, it, local_path, key, state):
                    poll_stats["enqueued"] += 1
                    processed = state.get("processed") or {}
                continue
            st = ""

        name = str(it.get("name") or "video.mp4")
        url = str(it.get("url") or "")
        if not url:
            continue

        if stable_wait:
            time.sleep(min(stable_wait, 10))

        local_name = _safe_local_name(name, key)
        with rt.lock:
            rt.status["currentDownload"] = name
            rt.status["message"] = f"下载中: {name}"
        try:
            t0 = time.perf_counter()
            local_path = _download_to_uploads(url, local_name)
            with rt.lock:
                rt.status["downloaded"] = int(rt.status.get("downloaded") or 0) + 1
                rt.status["currentDownload"] = ""
                rt.status["message"] = f"下载完成，正在入队: {name}"
            _mark_processed(
                ln, state, key,
                status="downloaded",
                name=name,
                local_path=local_path,
                mtime_ts=mt,
            )
            poll_stats["downloaded"] += 1
            blog(
                "http_watch",
                "download.ok",
                "下载完成",
                video=name,
                path=local_path,
                duration_ms=int((time.perf_counter() - t0) * 1000),
                time_source=str(it.get("timeSource") or ""),
                line=ln,
            )
            ok = _enqueue_local(ln, it, local_path, key, state)
            if ok:
                poll_stats["enqueued"] += 1
            else:
                with rt.lock:
                    rt.status["message"] = f"下载完成但入队失败，下轮重试: {name}"
        except Exception as exc:
            nice = _humanize_error(exc, action="download")
            with rt.lock:
                rt.status["currentDownload"] = ""
                rt.status["message"] = f"{nice}；下轮重试：{name}"
            _push_error(ln, name, nice)
            poll_stats["downloadFailed"] += 1
            blog(
                "http_watch",
                "download.fail",
                nice,
                level="ERROR",
                video=name,
                error=str(exc),
                line=ln,
            )
        finally:
            with rt.lock:
                if str(rt.status.get("currentDownload") or "") == name:
                    rt.status["currentDownload"] = ""
                msg = str(rt.status.get("message") or "")
                if msg.startswith("下载中:"):
                    rt.status["message"] = f"HTTP 监视运行中（{ln} 线）"

    with rt.lock:
        if not str(rt.status.get("currentDownload") or ""):
            msg = str(rt.status.get("message") or "")
            if (not msg) or msg.startswith("下载中:") or "正在启动" in msg:
                rt.status["message"] = f"HTTP 监视运行中，等待新文件（{ln} 线）"

    if (
        poll_stats["downloaded"]
        or poll_stats["enqueued"]
        or poll_stats["downloadFailed"]
        or poll_stats["found"] == 0
    ):
        blog(
            "http_watch",
            "poll.summary",
            "轮询摘要",
            count=poll_stats["found"],
            downloaded=poll_stats["downloaded"],
            enqueued=poll_stats["enqueued"],
            downloadFailed=poll_stats["downloadFailed"],
            skippedBeforeSince=poll_stats["skippedBeforeSince"],
            skippedDone=poll_stats["skippedDone"],
            skippedQueued=poll_stats["skippedQueued"],
            skippedInflight=poll_stats["skippedInflight"],
            line=ln,
        )


def _enqueue_local(
    line,
    it: Dict[str, Any],
    local_path: str,
    key: str,
    state: Dict[str, Any],
) -> bool:
    """入共用检测队列。成功返回 True。"""
    ln = _normalize_watch_line(line)
    rt = _rt(ln)
    src = _watch_source(ln)
    with _state_io_lock:
        fresh = _load_state(ln)
        _sync_state_view(state, fresh)
    _, rec = _lookup_processed(state.get("processed") or {}, key, it)
    st = str(rec.get("status") or "")
    if st in ("done", "detect_failed", "queued"):
        return True
    key = _canonical_url_key(key) or key
    with rt.lock:
        if key in rt.inflight:
            return True
        rt.inflight.add(key)
    name = str(it.get("name") or os.path.basename(local_path))
    plate = os.path.splitext(name)[0]
    mt = float(it.get("mtimeTs") or 0)
    try:
        odq.enqueue(
            source=src,
            path=local_path,
            name=name,
            plate=plate,
            line=ln,
            meta={
                "key": key,
                "url": it.get("url"),
                "remoteName": name,
                "mtimeTs": mt,
                "watchLine": ln,
            },
            on_finished=_on_detect_finished,
        )
    except Exception as exc:
        with rt.lock:
            rt.inflight.discard(key)
        _push_error(ln, name, _humanize_error(exc, action="enqueue"))
        blog(
            "http_watch",
            "enqueue.fail",
            "入队失败",
            level="ERROR",
            video=name,
            error=str(exc),
            line=ln,
        )
        return False
    _mark_processed(
        ln, state, key,
        status="queued",
        name=name,
        local_path=local_path,
        mtime_ts=mt,
    )
    with rt.lock:
        rt.status["enqueued"] = int(rt.status.get("enqueued") or 0) + 1
        rt.status["currentDownload"] = ""
        rt.status["message"] = f"已入队检测: {name}"
    blog(
        "http_watch",
        "enqueue.ok",
        "已入队检测",
        video=name,
        path=local_path,
        key=key,
        source=src,
        line=ln,
        time_source=str(it.get("timeSource") or ""),
    )
    return True


def start_watch(cfg_updates: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    updates = cfg_updates if isinstance(cfg_updates, dict) else {}
    ln = _normalize_watch_line(updates.get("line") if updates else None)
    rt = _rt(ln)
    with rt.lock:
        if rt.status.get("state") in ("running", "stopping") or (
            rt.thread and rt.thread.is_alive()
        ):
            return {
                "ok": False,
                "message": f"{ln} 线 HTTP 监视已在运行",
                "status": get_status(ln),
            }

    if updates:
        cfg = save_config(updates, line=ln)
    else:
        cfg = load_config(ln)

    try:
        preview(cfg, max_head=40, line=ln)
    except Exception as exc:
        return {
            "ok": False,
            "message": _humanize_error(exc, action="start"),
            "status": get_status(ln),
        }

    rt.stop_flag.clear()

    def _run():
        _watch_loop(ln, cfg)

    with rt.lock:
        rt.status["state"] = "running"
        rt.status["line"] = ln
        rt.status["message"] = f"正在启动 HTTP 监视（{ln} 线）…"
        t = threading.Thread(target=_run, daemon=True, name=f"http-watch-{ln}")
        rt.thread = t
        t.start()

    return {
        "ok": True,
        "message": f"已启动 {ln} 线 HTTP 监视",
        "status": get_status(ln),
        "line": ln,
    }


def stop_watch(
    *,
    clear_queue: bool = True,
    line: Any = None,
    all_lines: bool = False,
) -> Dict[str, Any]:
    """停止监视。line 指定单线；all_lines 或 line 空且 all_lines 时停全部。

    兼容旧调用 stop_watch()：若有任一运行中则停全部（顶栏场景）。
    """
    if all_lines or line in (None, "", "all", "*"):
        # 旧无参 stop：停全部运行中的线
        stopped = []
        any_active = False
        for ln in WATCH_LINES:
            rt = _rt(ln)
            with rt.lock:
                active = rt.status.get("state") in ("running", "stopping")
            if active:
                any_active = True
                with rt.lock:
                    rt.status["state"] = "stopping"
                    rt.status["message"] = f"正在停止监视（{ln} 线）…"
                rt.stop_flag.set()
                stopped.append(ln)
        if clear_queue:
            odq.request_stop(source="http_watch")
        if not any_active and not stopped:
            return {
                "ok": False,
                "message": "当前没有运行中的监视",
                "status": get_status(),
            }
        blog(
            "http_watch",
            "watch.stop_request",
            "已请求停止全部监视",
            clearQueue=clear_queue,
            lines=",".join(stopped),
        )
        return {
            "ok": True,
            "message": f"已请求停止监视（{','.join(stopped) or '无'}）",
            "status": get_status(),
            "stoppedLines": stopped,
        }

    ln = _normalize_watch_line(line)
    rt = _rt(ln)
    with rt.lock:
        if rt.status.get("state") not in ("running", "stopping"):
            return {
                "ok": False,
                "message": f"{ln} 线当前没有运行中的监视",
                "status": get_status(ln),
            }
        rt.status["state"] = "stopping"
        rt.status["message"] = f"正在停止监视（{ln} 线）…"
    rt.stop_flag.set()
    if clear_queue:
        odq.request_stop(source=_watch_source(ln))
    blog(
        "http_watch",
        "watch.stop_request",
        "已请求停止监视",
        clearQueue=clear_queue,
        line=ln,
    )
    return {
        "ok": True,
        "message": f"已请求停止 {ln} 线监视",
        "status": get_status(ln),
        "line": ln,
    }


def foreground_block_message(*, source: str = "") -> Optional[str]:
    if not is_watch_active() and not odq.is_queue_active():
        return None
    src = str(source or "").strip().lower()
    if src in ("exchange", "vehicle", "jc"):
        return None
    # 任一运行中的线允许打断则放行
    if is_watch_active():
        allow = False
        for ln in WATCH_LINES:
            if is_watch_active(ln) and bool(load_config(ln).get("allowForegroundInterrupt")):
                allow = True
                break
        if allow:
            return None
    if not is_watch_active():
        return None
    downs = current_downloads()
    detail = "HTTP 监视运行中"
    if downs:
        detail += f"（{', '.join(downs)}）"
    return (
        f"{detail}。请先停止监视，或在「HTTP目录监视」页开启「允许前台打断」。"
    )
'''

p.write_text(head + tail, encoding="utf-8")
print("tail replaced, bytes=", p.stat().st_size)
