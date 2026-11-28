"""FFmpeg 二进制调用工具 - RK3588 使用 libx264 软编码。"""
import os
import shutil
import subprocess
from functools import lru_cache


class FFmpegError(RuntimeError):
    """FFmpeg 不可用或执行失败。"""


@lru_cache(maxsize=1)
def get_ffmpeg_binary():
    """获取可执行的 ffmpeg 二进制路径。"""
    configured = os.environ.get("FFMPEG_BINARY", "").strip()
    candidates = [configured, "ffmpeg"] if configured else ["ffmpeg"]

    for candidate in candidates:
        resolved = shutil.which(candidate)
        if resolved:
            return resolved

    raise FFmpegError(
        "未找到 ffmpeg 二进制程序，请安装 ffmpeg 并加入 PATH，"
        "或通过 FFMPEG_BINARY 指定可执行文件路径"
    )


def _run_ffmpeg(cmd, timeout=300):
    """执行 FFmpeg 命令，自动处理 Windows GBK 编码问题。

    使用 bytes 模式读取输出，避免 GBK 解码失败。
    """
    ffmpeg_binary = get_ffmpeg_binary()
    if cmd[0] == 'ffmpeg':
        cmd[0] = ffmpeg_binary

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        )
    except OSError as exc:
        raise FFmpegError(f"ffmpeg 启动失败: {exc}") from exc

    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        raise FFmpegError(f"ffmpeg 执行超时（{timeout} 秒）")

    stdout_str = stdout.decode('utf-8', errors='replace') if stdout else ""
    stderr_str = stderr.decode('utf-8', errors='replace') if stderr else ""

    return proc.returncode, stdout_str, stderr_str


def check_ffmpeg_available():
    """启动时检查 ffmpeg 是否可以正常执行。"""
    ffmpeg_binary = get_ffmpeg_binary()
    returncode, stdout, stderr = _run_ffmpeg([ffmpeg_binary, "-version"], timeout=10)

    if returncode != 0:
        detail = (stderr or stdout or "无错误输出").strip()[:500]
        raise FFmpegError(
            f"ffmpeg -version 执行失败，返回码 {returncode}: {detail}"
        )
    return ffmpeg_binary


def get_h264_encoder_params(crf=23):
    """返回 H.264 libx264 编码器名称和参数列表

    Returns:
        (encoder_name, extra_params) 元组
    """
    return ("libx264", ["-preset", "fast", "-crf", str(crf)])


def create_ffmpeg_video_writer(output_path, fps, frame_size, crf=23):
    """创建通过 stdin 写入 raw BGR24 帧的 FFmpeg 子进程（libx264）。

    Returns:
        subprocess.Popen 实例
    """
    encoder, encoder_params = get_h264_encoder_params(crf)
    w, h = int(frame_size[0]), int(frame_size[1])
    fps_int = int(fps) if fps else 25
    ffmpeg_bin = get_ffmpeg_binary()

    cmd = [
        ffmpeg_bin, '-y',
        '-f', 'rawvideo', '-vcodec', 'rawvideo',
        '-pix_fmt', 'bgr24', '-s', f'{w}x{h}', '-r', str(fps_int),
        '-i', '-',
        '-c:v', encoder,
        *encoder_params,
        '-pix_fmt', 'yuv420p',
        output_path
    ]

    creationflags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags
    )
    print(f"[FFmpeg] 视频写入器: {encoder} (libx264)")
    return proc


def reencode_h264(input_path, output_path, crf=23, timeout=300):
    """使用 ffmpeg 将视频重新编码为浏览器兼容的 H.264 (libx264)。"""
    encoder, encoder_params = get_h264_encoder_params(crf)

    command = [
        "ffmpeg", "-y", "-i", input_path,
        "-c:v", encoder,
        *encoder_params,
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        "-an",
        output_path
    ]

    print(f"[FFmpeg] 重新编码: {encoder} (libx264)")

    returncode, stdout, stderr = _run_ffmpeg(command, timeout=timeout)

    if returncode != 0:
        detail = (stderr or stdout or "无错误输出").strip()[-1000:]
        raise FFmpegError(
            f"ffmpeg 重新编码失败，返回码 {returncode}: {detail}"
        )
    if not os.path.isfile(output_path) or os.path.getsize(output_path) <= 0:
        raise FFmpegError(f"ffmpeg 未生成有效输出文件: {output_path}")

    return output_path
