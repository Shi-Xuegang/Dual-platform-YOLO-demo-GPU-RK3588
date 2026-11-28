"""报告管理路由"""
import os
import io
import json
import time
import zipfile
from flask import request, jsonify, send_file

from config import OUTPUT_DIR
from services.report_store import (
    get_reports, get_report_detail, update_review,
    get_error_samples, delete_report, delete_reports, get_report_count,
    resolve_report_media_path, _load_all, _save_all, _lock as report_lock
)
from services.smoke_events import build_download_zip_name


def register_report_routes(app):
    """注册报告管理相关路由"""

    @app.route("/api/report/list", methods=["GET"])
    def api_report_list():
        """分页查询上报记录"""
        try:
            page = int(request.args.get("page", 1))
            page_size = int(request.args.get("page_size", 10))
            date_start = request.args.get("date_start", "")
            date_end = request.args.get("date_end", "")
            vlpn = request.args.get("vlpn", "")
            detect_method = request.args.get("detect_method", "")
            review_status = request.args.get("review_status", "")
            report_status = request.args.get("report_status", "")
            push_status = request.args.get("push_status", "")
            jcxbh = request.args.get("jcxbh", "")

            result = get_reports(
                page=page, page_size=page_size,
                date_start=date_start, date_end=date_end,
                vlpn=vlpn, detect_method=detect_method,
                review_status=review_status, report_status=report_status,
                jcxbh=jcxbh, push_status=push_status,
            )
            return jsonify({"status": "ok", "data": result})
        except Exception as exc:
            return jsonify({"status": "error", "message": f"查询失败: {exc}"}), 500


    @app.route("/api/report/detail/<int:report_id>", methods=["GET"])
    def api_report_detail(report_id):
        """获取单条上报记录详情"""
        record = get_report_detail(report_id)
        if not record:
            return jsonify({"status": "error", "message": "记录不存在"}), 404
        return jsonify({"status": "ok", "data": record})


    @app.route("/api/report/file/<int:report_id>/<path:relpath>", methods=["GET"])
    def api_report_file(report_id, relpath):
        """按上报记录持久目录提供图片/视频（不依赖内存 task_states）。"""
        full = resolve_report_media_path(report_id, relpath)
        if not full:
            return jsonify({"status": "error", "message": "文件不存在"}), 404
        try:
            return send_file(full, conditional=True)
        except Exception as exc:
            return jsonify({"status": "error", "message": str(exc)}), 500


    @app.route("/api/report/review/<int:report_id>", methods=["POST"])
    def api_report_review(report_id):
        """人工复核"""
        data = request.get_json(silent=True) or {}
        action = data.get("action", "")
        reason = data.get("reason", "")

        if action not in ("correct", "incorrect"):
            return jsonify({"status": "error", "message": "无效的复核结果"}), 400

        record = update_review(report_id, action, reason)
        if not record:
            return jsonify({"status": "error", "message": "记录不存在"}), 404

        return jsonify({"status": "ok", "data": record})


    @app.route("/api/report/delete/<int:report_id>", methods=["DELETE"])
    def api_report_delete(report_id):
        """删除上报记录（仅去台账，不删磁盘）"""
        if delete_report(report_id):
            return jsonify({"status": "ok", "message": "删除成功"})
        return jsonify({"status": "error", "message": "记录不存在"}), 404


    @app.route("/api/report/delete-batch", methods=["POST"])
    def api_report_delete_batch():
        """批量删除上报记录（仅去台账，不删磁盘）"""
        data = request.get_json(silent=True) or {}
        raw_ids = data.get("ids") or []
        ids = []
        for item in raw_ids:
            try:
                ids.append(int(item))
            except (TypeError, ValueError):
                continue
        if not ids:
            return jsonify({"status": "error", "message": "请选择要删除的记录"}), 400
        deleted = delete_reports(ids)
        return jsonify({
            "status": "ok",
            "message": f"已删除 {deleted} 条",
            "data": {"deleted": deleted, "requested": len(ids)}
        })


    @app.route("/api/report/download-pack/<int:report_id>", methods=["GET"])
    def api_report_download_pack(report_id):
        """按任务打包下载：同 task_id 全部事件 → ZIP（日期_车牌_六位时间.zip）。"""
        record = get_report_detail(report_id)
        if not record:
            return jsonify({"status": "error", "message": "记录不存在"}), 404

        task_id = str(record.get("task_id") or "").strip()
        with report_lock:
            all_recs = _load_all()
        if task_id:
            siblings = [r for r in all_recs if str(r.get("task_id") or "") == task_id]
            siblings.sort(key=lambda x: int(x.get("eventIndex") or 0))
        else:
            siblings = [record]

        session_dir = (
            record.get("sessionOutputDir")
            or record.get("outputDir")
            or ""
        )
        zip_name = build_download_zip_name(record, session_dir)

        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
            summary = {
                "task_id": task_id,
                "vlpn": record.get("vlpn"),
                "detectTime": record.get("detectTime"),
                "detectMethod": record.get("detectMethod"),
                "eventCount": len(siblings),
                "reportIds": [r.get("id") for r in siblings],
            }
            zf.writestr(
                "summary.json",
                json.dumps(summary, ensure_ascii=False, indent=2),
            )
            for i, sib in enumerate(siblings):
                detail = get_report_detail(int(sib["id"])) or sib
                folder = f"event_{int(detail.get('eventIndex') or (i + 1)):02d}"
                zf.writestr(
                    f"{folder}/report.json",
                    json.dumps(detail, ensure_ascii=False, indent=2),
                )
                out_dir = detail.get("outputDir") or ""
                if out_dir and os.path.isdir(out_dir):
                    for root, _dirs, files in os.walk(out_dir):
                        for fname in files:
                            full = os.path.join(root, fname)
                            rel = os.path.relpath(full, out_dir).replace("\\", "/")
                            try:
                                zf.write(full, f"{folder}/{rel}")
                            except Exception:
                                pass

        zip_buffer.seek(0)
        return send_file(
            zip_buffer,
            mimetype="application/zip",
            as_attachment=True,
            download_name=zip_name,
        )


    @app.route("/api/report/export/<int:report_id>", methods=["GET"])
    def api_report_export(report_id):
        """导出试验归档（板端无需解压）。

        format=json（默认）：下载单个 UTF-8 JSON，可用记事本/浏览器直接打开。
        format=html：在浏览器中直接查看摘要（含证据图链接），不下载 ZIP。
        """
        record = get_report_detail(report_id)
        if not record:
            return jsonify({"status": "error", "message": "记录不存在"}), 404

        fmt = (request.args.get("format") or "json").strip().lower()
        summary = {
            "id": record.get("id"),
            "task_id": record.get("task_id"),
            "detectTime": record.get("detectTime"),
            "detectMethod": record.get("detectMethod"),
            "vlpn": record.get("vlpn"),
            "vlpn_color": record.get("vlpn_color"),
            "ringelmannLevel": record.get("ringelmannLevel"),
            "readabilityStatus": record.get("readabilityStatus"),
            "readabilityLabel": record.get("readabilityLabel"),
            "readability": record.get("readability"),
            "algorithmSnapshot": record.get("algorithmSnapshot"),
            "evidenceHashes": record.get("evidenceHashes"),
            "outputDir": record.get("outputDir"),
            "smokeFrameCount": record.get("smokeFrameCount"),
            "totalFrames": record.get("totalFrames"),
        }

        # 同步落盘一份，方便 SSH/文件管理器直接看（无需解压）
        output_dir = record.get("outputDir") or ""
        if output_dir and os.path.isdir(output_dir):
            try:
                export_path = os.path.join(output_dir, "trial_export.json")
                with open(export_path, "w", encoding="utf-8") as f:
                    json.dump(
                        {"summary": summary, "report": record},
                        f,
                        ensure_ascii=False,
                        indent=2,
                    )
                summary["exportFileOnDisk"] = export_path
            except Exception as exc:
                print(f"[ReportExport] 写入 trial_export.json 失败: {exc}")

        if fmt == "html":
            model = (summary.get("algorithmSnapshot") or {}).get("model") or {}
            params = (summary.get("algorithmSnapshot") or {}).get("params") or {}
            hashes = summary.get("evidenceHashes") or []
            hash_rows = "".join(
                f"<tr><td>{h.get('role','')}</td><td>{h.get('relPath','')}</td>"
                f"<td style='font-family:monospace;font-size:12px;word-break:break-all'>"
                f"{h.get('sha256','')}</td></tr>"
                for h in hashes
            ) or "<tr><td colspan='3'>无</td></tr>"
            ev_imgs = ""
            for clip in (record.get("evidenceClips") or [])[:12]:
                url = clip.get("imageUrl") or ""
                if url:
                    ev_imgs += (
                        f"<div style='display:inline-block;margin:8px'>"
                        f"<img src='{url}' style='max-width:280px;max-height:200px;"
                        f"border:1px solid #ddd'/></div>"
                    )
            rb_status = summary.get("readabilityStatus") or ""
            rb_notice = ""
            if rb_status == "unreadable":
                rb_notice = (
                    '<div class="notice notice-error">'
                    "画面质量不足，不得将本次结果当作「未检出疑似黑烟」放过，须人工复核或重检。"
                    "</div>"
                )
            elif rb_status == "limited":
                rb_notice = (
                    '<div class="notice notice-warn">'
                    "画面质量受限，识别结果仅供参考，建议结合人工判读。"
                    "</div>"
                )
            report_data = record.get("reportData") or {}
            station_code = report_data.get("StationCode") or record.get("stationCode") or "-"
            station_name = report_data.get("StationName") or record.get("stationName") or "-"
            html = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"/>
<title>试验归档 #{report_id}</title>
<style>
body{{font-family:Microsoft YaHei,sans-serif;margin:24px;color:#303133;background:#f5f7fa}}
.card{{background:#fff;padding:16px 20px;border-radius:8px;margin-bottom:16px;box-shadow:0 1px 4px rgba(0,0,0,.08)}}
h1{{font-size:20px;margin:0 0 12px}} h2{{font-size:16px;margin:0 0 10px;border-left:3px solid #409eff;padding-left:8px}}
table{{border-collapse:collapse;width:100%}} td,th{{border:1px solid #ebeef5;padding:8px;text-align:left;font-size:13px}}
th{{background:#fafafa}} .muted{{color:#909399;font-size:12px}}
a.btn{{display:inline-block;margin-right:12px;padding:8px 14px;background:#409eff;color:#fff;text-decoration:none;border-radius:4px}}
.notice{{padding:12px 14px;border-radius:6px;margin-bottom:16px;font-size:14px;line-height:1.6}}
.notice-error{{background:#fef0f0;border:1px solid #fbc4c4;color:#c45656}}
.notice-warn{{background:#fdf6ec;border:1px solid #f5dab1;color:#b88230}}
</style></head><body>
<div class="card">
  <h1>试验归档 #{report_id}</h1>
  <p class="muted">板端可直接在浏览器查看，无需解压 ZIP。JSON 亦可下载后用记事本打开。</p>
  <a class="btn" href="/api/report/export/{report_id}?format=json">下载 JSON</a>
</div>
{rb_notice}
<div class="card"><h2>基本信息</h2>
<table>
<tr><th>检测时间</th><td>{summary.get('detectTime') or '-'}</td>
<th>检测方式</th><td>{'视频测试' if summary.get('detectMethod')=='video' else '摄像头检测'}</td></tr>
<tr><th>车牌号</th><td>{summary.get('vlpn') or '（空）'}</td>
<th>车牌颜色</th><td>{summary.get('vlpn_color') or '-'}</td></tr>
<tr><th>林格曼等级</th><td>{summary.get('ringelmannLevel')}</td>
<th>可判读</th><td>{summary.get('readabilityLabel') or summary.get('readabilityStatus') or '-'}</td></tr>
<tr><th>站点编码</th><td>{station_code}</td>
<th>站名</th><td>{station_name}</td></tr>
<tr><th>结果目录</th><td colspan="3" style="word-break:break-all">{summary.get('outputDir') or '-'}</td></tr>
<tr><th>磁盘归档文件</th><td colspan="3" style="word-break:break-all">{summary.get('exportFileOnDisk') or '-'}</td></tr>
</table></div>
<div class="card"><h2>算法版本</h2>
<table>
<tr><th>模型文件</th><td>{model.get('model_file') or '-'}</td></tr>
<tr><th>模型哈希</th><td style="font-family:monospace;font-size:12px;word-break:break-all">{model.get('sha256') or '（未计算）'}</td></tr>
<tr><th>置信度</th><td>{params.get('confidence')}</td></tr>
<tr><th>NMS</th><td>{params.get('nms_thresh')}</td></tr>
<tr><th>推理帧率</th><td>{params.get('fps')}</td></tr>
</table></div>
<div class="card"><h2>证据文件哈希</h2>
<table><tr><th>类型</th><th>相对路径</th><th>SHA256</th></tr>{hash_rows}</table></div>
<div class="card"><h2>证据帧预览</h2>{ev_imgs or '<p class="muted">无证据帧</p>'}</div>
</body></html>"""
            return html, 200, {"Content-Type": "text/html; charset=utf-8"}

        # 默认：单个 JSON 文件下载
        payload = {
            "schema": "black_smoke_trial_export_v1",
            "exportedAt": time.strftime("%Y-%m-%d %H:%M:%S"),
            "summary": summary,
            "report": record,
        }
        buf = io.BytesIO(
            json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        )
        buf.seek(0)
        return send_file(
            buf,
            mimetype="application/json; charset=utf-8",
            as_attachment=True,
            download_name=f"trial_report_{report_id}.json",
        )


    @app.route("/api/report/error-samples", methods=["GET"])
    def api_error_samples():
        """获取复核样本库。

        Query:
          review_status=incorrect|correct（默认 incorrect）
        """
        review_status = (request.args.get("review_status") or "incorrect").strip()
        if review_status not in ("incorrect", "correct"):
            return jsonify({"status": "error", "message": "review_status 仅支持 incorrect/correct"}), 400
        samples = get_error_samples(review_status)
        return jsonify({"status": "ok", "data": samples, "review_status": review_status})


    @app.route("/api/report/error-samples/download", methods=["POST"])
    def api_error_samples_download():
        """批量下载错误/正确复核样本（ZIP）"""
        data = request.get_json(silent=True) or {}
        ids = data.get("ids", [])
        review_status = (data.get("review_status") or "").strip()

        if not ids:
            return jsonify({"status": "error", "message": "未选择样本"}), 400

        with report_lock:
            records = _load_all()

        id_set = set(ids)
        samples = [r for r in records if r["id"] in id_set]
        if review_status in ("incorrect", "correct"):
            samples = [r for r in samples if r.get("reviewStatus") == review_status]
        if not samples:
            return jsonify({"status": "error", "message": "未找到匹配的样本"}), 404

        # 生成 ZIP 文件
        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
            for sample in samples:
                # 添加样本信息 JSON
                info = {
                    "id": sample["id"],
                    "vlpn": sample.get("vlpn", ""),
                    "detectTime": sample.get("detectTime", ""),
                    "ringelmannLevel": sample.get("ringelmannLevel", 0),
                    "reviewReason": sample.get("reviewReason", "")
                }
                zf.writestr(f"sample_{sample['id']}/info.json", json.dumps(info, ensure_ascii=False, indent=2))

                # 添加检测图片
                smoke_clips = sample.get("smokeClips", [])
                for clip in smoke_clips:
                    img_url = clip.get("imageUrl", "")
                    if img_url:
                        # 从 URL 中提取文件路径
                        if "/api/detection/result-image/" in img_url:
                            parts = img_url.split("/api/detection/result-image/")
                            if len(parts) > 1:
                                task_id_part, file_path = parts[1].split("/", 1)
                                full_path = os.path.join(OUTPUT_DIR, task_id_part, file_path)
                                if os.path.exists(full_path):
                                    zf.write(full_path, f"sample_{sample['id']}/images/{os.path.basename(full_path)}")
                        elif "/api/camera/evidence/" in img_url:
                            parts = img_url.split("/api/camera/evidence/")
                            if len(parts) > 1:
                                task_id_part, filename = parts[1].split("/", 1)
                                full_path = os.path.join(OUTPUT_DIR, task_id_part, "evidence_frames", filename)
                                if os.path.exists(full_path):
                                    zf.write(full_path, f"sample_{sample['id']}/images/{filename}")

        zip_buffer.seek(0)
        return send_file(
            zip_buffer,
            mimetype="application/zip",
            as_attachment=True,
            download_name=f"error_samples_{int(time.time())}.zip"
        )


    @app.route("/api/report/count", methods=["GET"])
    def api_report_count():
        """获取上报记录总数"""
        count = get_report_count()
        return jsonify({"status": "ok", "count": count})


    @app.route("/api/report/submit", methods=["POST"])
    def submit_report():
        """手动触发上报（模拟上报成功）。

        兼容前端两种入参：
          - report_id：直接定位记录
          - task_id / report_data.taskId：取该任务最新一条上报记录
        """
        data = request.get_json(silent=True) or {}
        report_id = data.get("report_id")
        task_id = (data.get("task_id") or "").strip()
        report_data = data.get("report_data") or {}
        if not task_id:
            task_id = str(
                report_data.get("taskId")
                or report_data.get("task_id")
                or ""
            ).strip()

        with report_lock:
            records = _load_all()
            target = None
            if report_id is not None and report_id != "":
                try:
                    rid = int(report_id)
                except (TypeError, ValueError):
                    rid = report_id
                for r in records:
                    if r.get("id") == rid or str(r.get("id")) == str(report_id):
                        target = r
                        break
            elif task_id:
                # 同 task 多条时取检测时间最新的一条作为主写回目标
                candidates = [
                    r for r in records
                    if str(r.get("task_id") or "") == task_id
                ]
                if candidates:
                    target = max(
                        candidates,
                        key=lambda x: str(x.get("detectTime") or ""),
                    )
            else:
                return jsonify({
                    "status": "error",
                    "message": "缺少 report_id 或 task_id",
                }), 400

            if not target:
                return jsonify({"status": "error", "message": "记录不存在"}), 404

            # 把人工确认表单写回 reportData（车牌/排放结果等）
            rd = target.setdefault("reportData", {})
            if isinstance(report_data, dict):
                for key in (
                    "InspectionNum", "StationCode", "StationName", "LineName",
                    "VLPN", "VLPNColor", "VIN",
                    "ER1", "ER2", "ER3", "ERA", "EL", "ED",
                    "RingelmannLevel", "Flow_K",
                    "CheckTime", "DetectStartTime", "DetectEndTime",
                ):
                    if key in report_data and report_data.get(key) not in (None, ""):
                        rd[key] = report_data.get(key)
            vlpn = (rd.get("VLPN") or report_data.get("vlpn") or "").strip()
            vlpn_color = (rd.get("VLPNColor") or report_data.get("vlpn_color") or "").strip()
            if vlpn:
                target["vlpn"] = vlpn
            if vlpn_color:
                target["vlpn_color"] = vlpn_color
            if rd.get("RingelmannLevel") is not None:
                try:
                    target["ringelmannLevel"] = float(rd.get("RingelmannLevel"))
                except (TypeError, ValueError):
                    pass
            if rd.get("CheckTime") or rd.get("DetectEndTime"):
                target["detectTime"] = rd.get("CheckTime") or rd.get("DetectEndTime")

            target["reportStatus"] = "success"

            # 同 task 多事件：车牌写回全部兄弟记录，避免列表合并行仍显示空车牌
            tid = str(target.get("task_id") or task_id or "").strip()
            touched = [target]
            if tid and vlpn:
                for r in records:
                    if str(r.get("task_id") or "").strip() != tid:
                        continue
                    r["vlpn"] = vlpn
                    if vlpn_color:
                        r["vlpn_color"] = vlpn_color
                    sibling_rd = r.setdefault("reportData", {})
                    if isinstance(sibling_rd, dict):
                        sibling_rd["VLPN"] = vlpn
                        if vlpn_color:
                            sibling_rd["VLPNColor"] = vlpn_color
                    if r is not target:
                        touched.append(r)

            _save_all(records)

        # 列表合并以 MySQL 为准：必须同步，否则确认上报后车牌号仍为空
        try:
            from services.heiyan_db import upsert_report
            for r in touched:
                upsert_report(r, slbh=str(r.get("slbh") or ""))
        except Exception as sync_exc:
            print(f"[Report] 确认上报后同步 MySQL 失败: {sync_exc}", flush=True)

        return jsonify({
            "status": "ok",
            "message": "上报成功",
            "report_id": target.get("id"),
        })
