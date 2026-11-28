# -*- coding: utf-8 -*-
"""更新桌面《软件开案资料》：强化黑烟/车牌算法描述，硬件改为鑫翔命名。"""
from docx import Document

SRC = r"c:\Users\xx7x\Desktop\软件开案资料_已填写_v2.docx"
OUT = r"c:\Users\xx7x\Desktop\软件开案资料_已填写_v3.docx"


def set_cell(cell, text: str) -> None:
    if not cell.paragraphs:
        cell.text = text
        return
    for p in cell.paragraphs[1:]:
        p._element.getparent().remove(p._element)
    p0 = cell.paragraphs[0]
    if p0.runs:
        p0.runs[0].text = text
        for r in p0.runs[1:]:
            r.text = ""
    else:
        p0.add_run(text)


def main() -> None:
    d = Document(SRC)
    t0, t1, t2, t3 = d.tables[0], d.tables[1], d.tables[2], d.tables[3]

    intro = (
        "该软件部署于鑫翔边缘AI计算盒XX-AIBOX-3588（瑞芯微RK3588）。"
        "黑烟检测采用YOLO深度学习目标检测算法，经RKNN转换后由NPU加速推理，"
        "并结合林格曼黑度估计算法给出等级与证据；"
        "车牌识别采用OCR文字识别算法自动读取号牌与颜色，亦可人工补录。"
        "支持摄像头实时检测、离线视频检测及记录上报复核。"
    )
    set_cell(t0.rows[5].cells[1], "机动车黑烟尾气检测系统（简称：黑烟检测系统）")
    set_cell(t0.rows[5].cells[5], "V1.1")
    set_cell(t0.rows[6].cells[1], intro)

    set_cell(t1.rows[0].cells[2], "机动车黑烟尾气检测系统")
    funcs = [
        (2, "用户登录", "通过账号密码登录系统，保障系统访问安全，未授权用户无法进入操作界面。"),
        (3, "NVR摄像头配置", "配置网络摄像头或NVR的IP、端口、通道、账号密码等参数，支持真实读帧测试连接并保存多路设备。"),
        (4, "拉流与推理配置", "设置拉流帧率、黑烟YOLO/RKNN模型、置信度与NMS、推理帧率及绘制样式等算法相关参数并保存。"),
        (
            5,
            "摄像头实时检测",
            "黑烟路视频经YOLO目标检测算法（NPU/RKNN）实时推理，检出黑烟后结合林格曼黑度估计算法输出等级，"
            "并生成证据帧与典型片段；可同时开启另一路车牌摄像头。",
        ),
        (
            6,
            "视频离线检测",
            "上传本地视频后按相同YOLO黑烟检测与林格曼估计算法离线推理，支持暂停/继续，输出结果图、证据与典型片段。",
        ),
        (
            7,
            "车牌识别与关联",
            "车牌路画面经OCR文字识别算法自动识读号牌字符与颜色，支持识别框ROI限定；亦可人工录入，并将车牌关联至检测结果目录。",
        ),
        (8, "上报记录复核", "查询历史上报记录，查看多事件详情与证据，进行人工复核，支持试验归档导出与错误样本管理。"),
        (9, "系统运行监控", "在界面底部实时显示CPU、内存、NPU、温度、磁盘、网络及时钟等运行状态。"),
    ]
    for ri, name, desc in funcs:
        set_cell(t1.rows[ri].cells[1], name)
        set_cell(t1.rows[ri].cells[2], desc)

    hw_name = "服务器端（鑫翔边缘AI计算盒 XX-AIBOX-3588）"
    hw_cfg = (
        "品牌型号：鑫翔 XX-AIBOX-3588\n"
        "主控：Rockchip RK3588（4×A76+4×A55，最高约2.4GHz）\n"
        "NPU：约6TOPS，三核可调度（RKNN推理）\n"
        "内存：8GB\n"
        "存储：eMMC约64GB，支持TF扩展\n"
        "外形：约150×150×50mm，整机约1kg，DC 12V供电\n"
        "接口：POWER×1，DC×1，LED×2，RJ45千兆LAN×2，WIFI×1，HDMI×2，"
        "USB2.0×4，USB3.0×2，TF×1，RS232 COM×2，SPK×1，MIC×1，锁槽×1"
    )
    hw_sw = (
        "操作系统：Ubuntu 22.04 LTS（aarch64）\n"
        "相关软件：Python、Flask、OpenCV、FFmpeg、RKNN Runtime\n"
        "算法组件：YOLO黑烟检测（RKNN/NPU）、林格曼黑度估计、OCR车牌识别\n"
        "业务服务：机动车黑烟尾气检测系统（端口5000）"
    )
    cam_name = "采集端（网络摄像头/NVR）"
    cam_cfg = (
        "设备：RTSP网络摄像头（推荐黑烟、车牌各1路，须为不同物理设备）\n"
        "分辨率：1280×720及以上\n"
        "接口：以太网，RTSP端口554"
    )
    cam_sw = (
        "相关软件：摄像头/NVR厂商固件及RTSP服务\n"
        "网络：与服务器端同一局域网"
    )
    pc_name = "客户端（操作终端电脑）"
    pc_cfg = (
        "CPU：Intel Core i5及以上\n"
        "主频：2.0GHz及以上\n"
        "内存：8GB及以上\n"
        "硬盘：100GB及以上"
    )
    pc_sw = (
        "操作系统：Windows 10/11\n"
        "相关软件：Chrome / Microsoft Edge 浏览器\n"
        "访问方式：http://主机IP:5000（示例：http://192.168.40.57:5000）"
    )

    for t in (t2, t3):
        set_cell(t.rows[3].cells[1], hw_name)
        set_cell(t.rows[3].cells[2], hw_cfg)
        set_cell(t.rows[3].cells[3], hw_sw)
        set_cell(t.rows[4].cells[1], cam_name)
        set_cell(t.rows[4].cells[2], cam_cfg)
        set_cell(t.rows[4].cells[3], cam_sw)
        set_cell(t.rows[5].cells[1], pc_name)
        set_cell(t.rows[5].cells[2], pc_cfg)
        set_cell(t.rows[5].cells[3], pc_sw)

    d.save(OUT)
    print("OK", OUT)
    print("intro_chars", len(intro))


if __name__ == "__main__":
    main()
