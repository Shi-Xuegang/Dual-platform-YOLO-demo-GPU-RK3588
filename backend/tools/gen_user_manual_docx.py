# -*- coding: utf-8 -*-
"""生成《上海黑烟识别系统-使用说明书.docx》——标准产品使用说明书格式。"""
from __future__ import annotations

import os
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml.ns import qn
from docx.shared import Pt, Cm, RGBColor

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
OUT_PATH = os.path.join(ROOT, "上海黑烟识别系统-使用说明书.docx")


def set_run_font(run, size=11, bold=False, name="宋体", color=None):
    run.bold = bold
    run.font.size = Pt(size)
    run.font.name = name
    r = run._element.get_or_add_rPr()
    rFonts = r.get_or_add_rFonts()
    rFonts.set(qn("w:eastAsia"), name)
    if color is not None:
        run.font.color.rgb = color


def H(doc, text, level=1):
    p = doc.add_heading(text, level=level)
    for run in p.runs:
        set_run_font(run, size={1: 16, 2: 14, 3: 12}.get(level, 11), bold=True, name="黑体")
    return p


def P(doc, text, size=11, bold=False, center=False, after=6):
    p = doc.add_paragraph()
    if center:
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(text)
    set_run_font(run, size=size, bold=bold)
    p.paragraph_format.space_after = Pt(after)
    p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE
    return p


def bullets(doc, items):
    for it in items:
        p = doc.add_paragraph(style="List Bullet")
        set_run_font(p.add_run(it))
        p.paragraph_format.space_after = Pt(2)


def numbered(doc, items):
    for it in items:
        p = doc.add_paragraph(style="List Number")
        set_run_font(p.add_run(it))
        p.paragraph_format.space_after = Pt(2)


def table(doc, headers, rows):
    t = doc.add_table(rows=1 + len(rows), cols=len(headers))
    t.style = "Table Grid"
    for i, h in enumerate(headers):
        cell = t.rows[0].cells[i]
        cell.text = ""
        set_run_font(cell.paragraphs[0].add_run(h), bold=True, size=10)
    for ri, row in enumerate(rows):
        for ci, val in enumerate(row):
            cell = t.rows[ri + 1].cells[ci]
            cell.text = ""
            set_run_font(cell.paragraphs[0].add_run(str(val)), size=10)
    doc.add_paragraph()


def code(doc, text):
    p = doc.add_paragraph()
    set_run_font(p.add_run(text), size=9, name="Consolas")
    p.paragraph_format.left_indent = Cm(0.4)
    p.paragraph_format.space_after = Pt(8)


def build():
    doc = Document()
    sec = doc.sections[0]
    sec.top_margin = Cm(2.5)
    sec.bottom_margin = Cm(2.5)
    sec.left_margin = Cm(2.5)
    sec.right_margin = Cm(2.5)

    # ========== 封面 ==========
    for _ in range(2):
        doc.add_paragraph()
    P(doc, "机动车黑烟尾气检测系统", size=26, bold=True, center=True, after=12)
    P(doc, "使用说明书", size=22, bold=True, center=True, after=24)
    P(doc, "（RK3588 边缘部署版）", size=14, center=True, after=36)
    table(
        doc,
        ["项目", "内容"],
        [
            ["产品名称", "机动车黑烟尾气检测系统"],
            ["硬件平台", "RK3588 边缘计算主机"],
            ["文档版本", "V1.1"],
            ["编写日期", "2026-10-16"],
            ["适用对象", "现场操作员、运维人员、验收人员"],
        ],
    )
    P(doc, "使用前请仔细阅读本说明书，并妥善保管。", size=11, center=True, after=6)
    P(doc, "外形尺寸、重量、供电等以设备铭牌及装箱清单为准。", size=10, center=True, after=6)
    doc.add_page_break()

    # ========== 修订记录 ==========
    H(doc, "修订记录", 1)
    table(
        doc,
        ["版本", "日期", "说明"],
        [
            ["V1.0", "2026-09-24", "初版使用说明（操作向）"],
            ["V1.1", "2026-10-16", "按产品使用说明书标准格式重排；补充产品组成、外观接口、技术参数、软件功能；移除本地 USB 摄像头说明"],
        ],
    )
    doc.add_page_break()

    # ========== 目录 ==========
    H(doc, "目  录", 1)
    for line in [
        "1  安全注意事项",
        "2  产品概述",
        "3  产品组成与外观",
        "4  技术规格与性能参数",
        "5  软件功能说明",
        "6  安装与部署",
        "7  系统启停与登录",
        "8  操作使用说明",
        "9  检测结果与上报",
        "10 日常维护",
        "11 常见故障排除",
        "12 附录",
    ]:
        P(doc, line, after=3)
    doc.add_page_break()

    # ========== 1 安全 ==========
    H(doc, "1  安全注意事项", 1)
    H(doc, "1.1 使用环境", 2)
    bullets(
        doc,
        [
            "请在干燥、通风良好的环境中使用主机，避免淋水、凝露与剧烈震动。",
            "工作环境温度建议 0℃～40℃，相对湿度建议 10%～90%（无凝露）。",
            "请远离强磁场、强腐蚀性气体及易燃易爆场所。",
        ],
    )
    H(doc, "1.2 电气安全", 2)
    bullets(
        doc,
        [
            "请使用设备配套或铭牌标注规格的电源适配器/电源线，严禁随意更换规格。",
            "接线、插拔网线/摄像头前，建议先确认设备供电与接口状态，避免带电硬拔造成损坏。",
            "出现异味、冒烟、异常发热时，立即断电并联系维护人员。",
        ],
    )
    H(doc, "1.3 数据与操作安全", 2)
    bullets(
        doc,
        [
            "默认登录账号仅供联调测试，正式上线前请修改密码并做好权限管理。",
            "检测结果目录 outputs/ 有容量上限，重要证据请及时拷贝至外部存储。",
            "请勿在检测进行中强制断电或强杀进程，以免数据不完整。",
        ],
    )

    # ========== 2 概述 ==========
    H(doc, "2  产品概述", 1)
    H(doc, "2.1 产品用途", 2)
    P(
        doc,
        "本系统面向机动车尾气黑烟检测场景，部署于 RK3588 边缘计算主机，通过摄像头实时拉流或本地上传视频，"
        "完成黑烟目标检测、林格曼黑度等级估计、证据留存与上报台账管理，并支持人工复核。"
        "可用于检测站点、路段卡口等现场联调与演示；监管平台正式对接可按项目计划后续完善（当前支持 mock 上报）。",
    )
    H(doc, "2.2 适用依据（参考）", 2)
    bullets(
        doc,
        [
            "GB 3847—2018 相关可见烟度/林格曼判定思路（人工复核参考）",
            "HJ 1237—2021 柴油车排放检验相关证据与记录要求（参考）",
            "上海市机动车排气检测数据交换相关规范（平台对接按项目推进）",
        ],
    )
    H(doc, "2.3 工作原理简述", 2)
    numbered(
        doc,
        [
            "采集：黑烟摄像头经 RTSP 拉流（或上传视频文件）进入边缘主机。",
            "推理：主机 NPU 运行 RKNN 黑烟检测模型，输出目标框与置信度。",
            "判定：结合林格曼算法估计黑度等级，生成证据帧与检测短片。",
            "关联：可选车牌摄像头 OCR 或手动录入车牌，归并结果目录。",
            "上报：多事件一事一报写入本地台账，并可向监管平台上报（含 mock）。",
            "复核：操作员在「上报记录管理」中查看详情、切换事件段并人工复核。",
        ],
    )

    # ========== 3 外观 ==========
    H(doc, "3  产品组成与外观", 1)
    H(doc, "3.1 系统组成", 2)
    P(doc, "典型现场配置由以下部分组成（以项目到货清单为准）：")
    table(
        doc,
        ["序号", "名称", "说明"],
        [
            ["1", "边缘计算主机", "RK3588 平台，运行检测软件与 Web 服务"],
            ["2", "黑烟摄像头", "用于尾气黑烟画面采集，经 NVR/IPC 以 RTSP 接入"],
            ["3", "车牌摄像头（可选）", "用于车牌识别；须与黑烟摄像头为不同物理设备"],
            ["4", "网络交换机/网线", "主机、摄像头、操作电脑同网段互通"],
            ["5", "操作终端", "同一局域网内 Chrome/Edge 浏览器访问系统"],
            ["6", "电源与附件", "主机电源、摄像头供电、安装支架等"],
        ],
    )
    H(doc, "3.2 主机外观、接口与按键", 2)
    P(doc, "本机接口与按键数量如下（以实物丝印为准）：")
    table(
        doc,
        ["接口/按键", "数量", "用途说明"],
        [
            ["POWER", "1", "电源按键，用于开机/关机"],
            ["DC", "1", "直流电源输入，接入配套电源适配器"],
            ["LED 指示灯", "2", "电源、运行或网络等状态指示（以丝印为准）"],
            ["RJ45 千兆 LAN", "2", "有线局域网；浏览器访问、摄像头拉流优先使用有线口"],
            ["WIFI", "1", "无线网络；无有线时可用 Wi-Fi 访问系统"],
            ["HDMI", "2", "接显示器，可在本机查看画面（也可仅用局域网电脑远程访问）"],
            ["USB 2.0", "4", "U 盘拷贝结果、键盘鼠标等外设"],
            ["USB 3.0", "2", "高速外设或大文件拷贝"],
            ["TF", "1", "TF 卡扩展存储（检测结果仍建议定期备份）"],
            ["RS232 COM", "2", "串口通信（按项目需要对接外部设备）"],
            ["SPK", "1", "扬声器接口"],
            ["MIC", "1", "麦克风接口"],
            ["锁槽", "1", "防盗锁孔，便于机柜固定防盗"],
        ],
    )
    P(
        doc,
        "说明：本版本软件不使用板载 USB 摄像头拉流，黑烟/车牌均走网络摄像头（RTSP）。"
        "USB 口用于 U 盘与键鼠等外设。请勿遮挡散热孔。",
        size=10,
    )
    H(doc, "3.3 摄像头与安装位置（概要）", 2)
    bullets(
        doc,
        [
            "黑烟摄像头应能稳定观察车辆尾部排气区域，画面清晰、曝光合适。",
            "车牌摄像头应正对车牌区域；可在软件中拖动红色识别框限定 OCR 区域。",
            "推荐预览分辨率不低于 720p；现场示意可用更高分辨率（如 2K）做验收观感参考。",
            "同一物理摄像头不可同时作为黑烟流与车牌流。",
        ],
    )

    # ========== 4 技术规格 ==========
    H(doc, "4  技术规格与性能参数", 1)
    H(doc, "4.1 主机外形与电气（以铭牌为准）", 2)
    P(doc, "下列外形与电气参数请按到货设备铭牌、装箱单填写或核验：")
    table(
        doc,
        ["项目", "参数 / 填写栏"],
        [
            ["外形尺寸（长×宽×高）", "_______ mm × _______ mm × _______ mm（以铭牌/图纸为准）"],
            ["整机重量", "约 _______ kg（以铭牌为准）"],
            ["供电电压", "_______ V（以铭牌为准，常见为 12V DC 适配器供电）"],
            ["功耗（典型/峰值）", "_______ W / _______ W（以实测或厂家资料为准）"],
            ["工作温度", "建议 0℃～40℃（或按厂家环境指标）"],
            ["存储温度", "建议 -20℃～70℃（或按厂家环境指标）"],
            ["防护等级", "_______（如适用；以机箱规格为准）"],
        ],
    )
    H(doc, "4.2 计算平台性能参数（现场实机 2026-10-16）", 2)
    table(
        doc,
        ["项目", "参数"],
        [
            ["主控芯片", "Rockchip RK3588（设备树：Rockchip RK3588 EVB1 LP4 V10 Board F13）"],
            ["CPU", "八核（nproc=8；架构为 4×Cortex-A76 + 4×Cortex-A55）"],
            ["NPU", "芯片内置 NPU（峰值约 6 TOPS）；软件 RKNN_LOAD_MODE=auto，RKNN_CORE_COUNT=3（Core0/1/2 由驱动调度）"],
            ["内存（RAM）", "约 7.7 GiB（约 8GB，free -h 实测）"],
            ["存储", "eMMC 约 58.3 GB（系统盘 / 约 57G，实测已用约 29G）；可外接 U 盘等"],
            ["操作系统", "Ubuntu 22.04.5 LTS（内核 6.1.141，aarch64）"],
            ["网络", "2×RJ45 千兆 LAN + WIFI×1。现场实测有线口 eth1/eth2 当时未插线，经 Wi-Fi（wlan0）访问，地址示例 192.168.40.57；有线接入时优先使用千兆网口"],
        ],
    )
    H(doc, "4.3 检测与视频性能参数", 2)
    table(
        doc,
        ["项目", "参数"],
        [
            ["黑烟检测模型", "RKNN 格式（示例：smoke_yolo26n_1016_rk3588_FLOAT_640.rknn，以配置为准）"],
            ["模型输入尺寸", "640×640（letterbox）"],
            ["默认置信度 / NMS", "0.45 / 0.45（可在「拉流&推理」调整）"],
            ["目标推理帧率", "默认约 10 FPS（可配）"],
            ["目标拉流帧率", "默认约 25 FPS（可配，受码流与网络影响）"],
            ["视频接入", "RTSP（NVR/IPC）；离线 mp4 等上传检测"],
            ["车牌识别", "CPU 侧 OCR（RapidOCR 等）；支持手动录入"],
            ["林格曼等级", "数值展示保留一位小数；证据帧 + 事件短片"],
            ["Web 服务端口", "默认 5000"],
            ["访问方式", "http://<主机IP>:5000 ；本机可用 127.0.0.1:5000"],
        ],
    )
    H(doc, "4.4 算力分工", 2)
    table(
        doc,
        ["功能", "运行位置"],
        [
            ["黑烟 YOLO 推理", "NPU"],
            ["RTSP 解码 / 预览 JPEG / 画框 / 写盘", "CPU"],
            ["车牌 OCR", "CPU"],
            ["证据短片合成（FFmpeg/OpenCV）", "CPU"],
        ],
    )

    # ========== 5 软件功能 ==========
    H(doc, "5  软件功能说明", 1)
    H(doc, "5.1 功能一览", 2)
    table(
        doc,
        ["功能模块", "功能说明"],
        [
            ["视频测试", "上传本地视频离线检测；支持暂停/继续；生成结果与上报记录"],
            ["摄像头检测", "NVR/IPC RTSP 拉流实时检测；双摄像头（黑烟+车牌）协同；结果实时刷新"],
            ["拉流&推理", "配置拉流帧率、默认摄像头、RKNN 模型、置信度/NMS、推理帧率等"],
            ["NVR 摄像头配置", "配置 IP/端口/账号/通道/码流；真实读帧测试连接并保存"],
            ["上报记录管理", "任务合并列表、详情事件段切换、证据回看、人工复核、台账删除"],
            ["系统资源监控", "页面监控条 / 接口查看 CPU、内存、NPU 等"],
            ["车牌识别", "自动 OCR + 红色识别框 ROI；支持手动保存车牌并改名结果目录"],
            ["多事件上报", "一次检测多段黑烟事件并段后一事一报；峰值附近短片与证据帧"],
        ],
    )
    H(doc, "5.2 业务能力说明", 2)
    bullets(
        doc,
        [
            "实时检测：黑烟摄像头拉流后开始检测，页面展示最新结果、历史帧与林格曼证据。",
            "离线检测：视频测试上传文件后开始检测，处理逻辑与摄像头收尾流水线一致。",
            "事件段切换：同一任务多段事件可在详情中切换查看对应视频与证据。",
            "证据留存：证据帧、检测短片、会话目录落盘；列表删除台账默认不删磁盘文件。",
            "人工复核：对上报记录判定正确/错误并填写原因，可归入错误样本管理。",
        ],
    )
    H(doc, "5.3 不在本版本范围的能力", 2)
    bullets(
        doc,
        [
            "板载 USB 本地摄像头拉流（已移除，现场仅使用 RTSP）。",
            "监管平台正式协议对接（当前以 mock/可配置上报为主，按项目推进）。",
            "黑烟识别精度深度调优专项（可通过模型与阈值参数联调持续改进）。",
        ],
    )

    # ========== 6 安装部署 ==========
    H(doc, "6  安装与部署", 1)
    H(doc, "6.1 现场安装步骤（概要）", 2)
    numbered(
        doc,
        [
            "固定边缘主机，保证散热与网线、电源可靠连接。",
            "安装并调试黑烟/车牌摄像头姿态与焦距，网线接入同一局域网。",
            "确认主机已部署 backend 软件与 .rknn 模型，服务可启动。",
            "在操作电脑浏览器访问 http://<主机IP>:5000 完成登录与 NVR 配置测试。",
            "按「双摄像头标准流程」完成一次联调验证。",
        ],
    )
    H(doc, "6.2 软件部署单元", 2)
    P(doc, "上板部署 backend/ 目录（前端已构建进 backend/static/）：")
    code(
        doc,
        "backend/\n"
        "├── app.py / start.sh / install_service.sh\n"
        "├── config.py / yolo_config.json / nvr_config.json\n"
        "├── models/          # .rknn 模型\n"
        "├── static/          # 前端页面\n"
        "├── uploads/         # 上传视频\n"
        "├── outputs/         # 检测结果\n"
        "└── data/            # 台账等数据",
    )
    H(doc, "6.3 更新软件", 2)
    numbered(
        doc,
        [
            "覆盖 backend 变更文件（勿误覆盖 outputs/ 与已改站号配置）。",
            "前端有改动时：开发机执行 npm run build:prod，覆盖 backend/static/。",
            "sudo systemctl restart black-smoke",
            "浏览器 Ctrl+F5 强制刷新。",
        ],
    )

    # ========== 7 启停登录 ==========
    H(doc, "7  系统启停与登录", 1)
    H(doc, "7.1 服务启停", 2)
    P(doc, "推荐常驻服务（通电自启）：")
    code(doc, "cd ~/Desktop/backend   # 路径以实机为准\nsudo ./install_service.sh")
    P(doc, "常用命令：")
    code(
        doc,
        "sudo systemctl status black-smoke\n"
        "sudo systemctl restart black-smoke\n"
        "sudo journalctl -u black-smoke -f",
    )
    P(doc, "调试可用前台启动：./start.sh（关终端即停）。")
    H(doc, "7.2 登录", 2)
    table(
        doc,
        ["项目", "内容"],
        [
            ["访问地址", "http://<主机IP>:5000"],
            ["本机访问", "http://127.0.0.1:5000"],
            ["默认用户名", "admin"],
            ["默认密码", "xx7x@heiyan2026（测试用，上线请修改）"],
        ],
    )
    P(doc, "换网后在主机执行 hostname -I 查看当前 IP。")

    # ========== 8 操作 ==========
    H(doc, "8  操作使用说明", 1)
    H(doc, "8.1 推荐：双摄像头标准流程", 2)
    numbered(
        doc,
        [
            "确认服务已启动并完成登录。",
            "「NVR 摄像头配置」分别配置黑烟机、车牌机 →「测试连接」真实读帧成功 → 保存。",
            "「摄像头检测」选择黑烟摄像头 → 启动黑烟拉流 → 确认画面。",
            "选择另一台车牌摄像头 → 启动车牌拉流。",
            "开始检测；观察黑烟结果与车牌回填（亦可手动保存车牌）。",
            "结束检测 → 停止两侧拉流。",
            "需要时在「上报记录管理」查看详情并切换事件段。",
        ],
    )
    H(doc, "8.2 NVR 配置要点", 2)
    bullets(
        doc,
        [
            "RTSP 端口常见为 554（不是 Web 的 5000）。",
            "海康通道 2 主码流示例：rtsp://账号:密码@IP:554/Streaming/Channels/201",
            "「测试连接」须真实读到一帧才算成功。",
        ],
    )
    H(doc, "8.3 视频测试", 2)
    numbered(
        doc,
        [
            "进入「视频测试」→ 上传视频（经局域网传到主机，大文件可能较慢）。",
            "开始检测（此时创建 outputs 会话目录）。",
            "可暂停/继续；结束后查看结果与上报记录。",
        ],
    )
    P(
        doc,
        "若浏览器预览灰屏但开始检测仍能出结果：多为浏览器不支持该视频编码，主机仍可能正常解码推理。",
        size=10,
    )
    H(doc, "8.4 车牌识别", 2)
    bullets(
        doc,
        [
            "启动车牌拉流后自动 OCR；可拖动红色识别框限定区域。",
            "同时开黑烟拉流时预览优先黑烟，调框前请先停黑烟拉流。",
            "单摄像头无法与黑烟同时双开时，请手动录入车牌。",
        ],
    )
    H(doc, "8.5 单摄像头联调", 2)
    numbered(
        doc,
        [
            "先黑烟拉流检测 → 结束并停止拉流。",
            "再同 IP 启动车牌拉流做预览/识牌验证。",
            "不期望自动 OCR 与黑烟检测同时进行。",
        ],
    )

    # ========== 9 结果上报 ==========
    H(doc, "9  检测结果与上报", 1)
    H(doc, "9.1 结果目录", 2)
    code(
        doc,
        "视频：outputs/<视频名>/<YYYY-MM-DD_HHMMSS>/\n"
        "摄像头：outputs/摄像头_<IP>_通道<N>/<会话目录>/\n"
        "有车牌时可改名为：YYYY-MM-DD-车牌",
    )
    H(doc, "9.2 上报详情", 2)
    bullets(
        doc,
        [
            "列表按检测任务合并，显示共 N 段。",
            "详情顶部「事件段切换」可切换各段视频与证据。",
            "展示精简字段：车牌、时间、方式、林格曼、可判读、复核状态。",
            "删除台账默认不删除磁盘 outputs 文件（以界面提示为准）。",
        ],
    )

    # ========== 10 维护 ==========
    H(doc, "10  日常维护", 1)
    bullets(
        doc,
        [
            "每日/班前：确认服务 active、页面可登录、摄像头测试连接正常。",
            "定期检查 outputs 磁盘占用，及时备份重要证据。",
            "保持摄像头镜头清洁，避免雨雾遮挡与剧烈抖动。",
            "软件升级后执行 Ctrl+F5；异常时查看 journalctl / service.log。",
            "需要核对 NPU 时：开始检测后运行 sudo bash tools/monitor_npu.sh，并以日志 [RKNN] 确认绑核。",
        ],
    )

    # ========== 11 FAQ ==========
    H(doc, "11  常见故障排除", 1)
    table(
        doc,
        ["现象", "可能原因与处理"],
        [
            ["打不开页面", "检查服务是否启动、IP/端口、网段；前台 start.sh 关终端即停"],
            ["登录网络错误", "后端未通或端口不通；账号错误会单独提示"],
            ["测试连接成功但拉流失败", "核对通道/码流/账号；看板端 RTSP 日志"],
            ["车牌识别不出", "先启车牌拉流；调识别框；清晰度与版式；单机互斥时手动录入"],
            ["视频上传慢", "大文件经局域网传输，建议有线或直接拷到主机"],
            ["预览灰屏但能检出", "浏览器编码不支持，主机仍可推理"],
            ["仅 Core0 有 NPU 负载", "查日志是否 NPU_AUTO(0+1+2)；单路推理常见主要 Core0 跳动"],
            ["详情无图", "outputs 目录是否被清理；更新后强刷"],
            ["整站无响应", "查 OOM/进程是否存活，重启 black-smoke 服务"],
        ],
    )

    # ========== 12 附录 ==========
    H(doc, "12  附录", 1)
    H(doc, "12.1 路径速查", 2)
    table(
        doc,
        ["内容", "路径（示例）"],
        [
            ["服务目录", "~/Desktop/backend"],
            ["模型", "backend/models/*.rknn"],
            ["前端", "backend/static/"],
            ["上传", "backend/uploads/"],
            ["结果", "backend/outputs/"],
            ["运维速查", "backend/运维速查.txt"],
            ["NPU 监控", "backend/tools/monitor_npu.sh"],
        ],
    )
    H(doc, "12.2 相关文档", 2)
    table(
        doc,
        ["文档", "用途"],
        [
            ["上海黑烟识别系统-使用说明书.docx", "交付与现场操作"],
            ["系统使用说明.md", "与说明书同步的 Markdown 源"],
            ["backend/运维速查.txt", "命令级运维速查"],
            ["deploy/RK3588_Deploy_Manual.md", "部署细节"],
        ],
    )
    H(doc, "12.3 技术支持与声明", 2)
    P(
        doc,
        "如现场 IP、账号、默认模型、主机外形尺寸与本文示例不一致，以实机铭牌、装箱清单及运维速查为准。"
        "本说明书所述功能以当前交付软件版本为准；因项目迭代导致的界面或参数变更，以实测与变更记录为准。",
    )
    P(doc, "—— 全文完 ——", center=True, after=12)

    # 若文件被 Word 占用会失败，写到临时名再提示
    try:
        doc.save(OUT_PATH)
        print(f"OK: {OUT_PATH}")
    except PermissionError:
        alt = os.path.join(ROOT, "上海黑烟识别系统-使用说明书_新版.docx")
        doc.save(alt)
        print(f"原文件可能被占用，已另存: {alt}")
    return OUT_PATH


if __name__ == "__main__":
    build()
