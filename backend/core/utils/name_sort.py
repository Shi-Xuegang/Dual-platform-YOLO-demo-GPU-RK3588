"""文件名自然序：括号前名称升序，括号内序号按数字升序。

支持英文半角 () 与中文全角 （）。
例：..._7_1 (3).mp4 排在 ..._7_1 (21).mp4 之前；
无括号的 ..._7_1.mp4 视为同组第 0/1 个，排在 (2) 之前。

注意：不要把 IP_通道 里的尾缀 `_1` 当成序号。
"""
from __future__ import annotations

import os
import re
from typing import Any, Tuple

# 仅匹配末尾「可选空白 + 半角/全角括号 + 数字」
# 半角: (12)   全角: （12）
_TRAILING_PAREN_RE = re.compile(
    r"^(?P<prefix>.*?)(?P<sp>\s*)(?P<open>[\(（])(?P<num>\d+)(?P<close>[\)）])\s*$",
    re.UNICODE,
)


def natural_video_sort_key(name: str) -> Tuple[Any, ...]:
    """返回可比较元组：前缀小写 → 括号序号 → 全名小写兜底。"""
    raw = str(name or "").strip()
    stem = os.path.splitext(raw)[0]
    m = _TRAILING_PAREN_RE.match(stem)
    if m:
        prefix = (m.group("prefix") or "").rstrip().lower()
        num = int(m.group("num"))
        return (prefix, num, raw.lower())
    # 无括号：与「xxx (2)」同组时排在数字序号之前（Windows 副本命名习惯）
    return (stem.lower(), 0, raw.lower())
