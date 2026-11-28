"""视频写入器 - OpenCV 优先，回退 FFmpeg libx264。"""
import cv2

from utils.ffmpeg_utils import create_ffmpeg_video_writer


class FFmpegVideoWriter:
    """FFmpeg 子进程视频写入器，使用 libx264 编码。"""

    def __init__(self, output_path, fps, frame_size):
        self.output_path = output_path
        self.fps = int(fps) if fps else 25
        self.frame_size = (int(frame_size[0]), int(frame_size[1]))
        w, h = self.frame_size
        self.proc = create_ffmpeg_video_writer(output_path, self.fps, (w, h))

    def isOpened(self):
        return self.proc and self.proc.poll() is None

    def write(self, frame):
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.stdin.write(frame.tobytes())
            except Exception:
                pass

    def release(self):
        if not self.proc:
            return
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=5)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass
        self.proc = None


def create_video_writer(output_path, fps, frame_size):
    """创建视频写入器：优先 cv2.VideoWriter，不可用时回退 FFmpeg libx264。"""
    for codec in ['mp4v', 'avc1', 'X264']:
        try:
            fourcc = cv2.VideoWriter_fourcc(*codec)
            writer = cv2.VideoWriter(output_path, fourcc, int(fps), frame_size)
            if writer.isOpened():
                return writer
            writer.release()
        except Exception:
            continue
    return FFmpegVideoWriter(output_path, fps, frame_size)


# 兼容旧名称
_create_video_writer = create_video_writer
