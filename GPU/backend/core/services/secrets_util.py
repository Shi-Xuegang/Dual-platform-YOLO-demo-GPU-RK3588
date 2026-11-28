"""敏感信息脱敏。"""
from __future__ import annotations

import re
from typing import Any


_PW_PATTERNS = [
    re.compile(r"(password\s*[=:]\s*)([^\s,&;\"']+)", re.I),
    re.compile(r"(pwd\s*[=:]\s*)([^\s,&;\"']+)", re.I),
    re.compile(r"(://[^:/@]+:)([^@/]+)(@)", re.I),
]


def mask_secret(text: Any) -> str:
    s = "" if text is None else str(text)
    if not s:
        return s
    out = s
    for pat in _PW_PATTERNS:
        if pat.groups == 3:
            out = pat.sub(r"\1***\3", out)
        else:
            out = pat.sub(r"\1***", out)
    return out


def mask_mapping(data: dict, keys=("password", "pwd", "pass", "token", "secret")) -> dict:
    out = dict(data or {})
    for k in list(out.keys()):
        if str(k).lower() in keys and out[k]:
            out[k] = "***"
    return out
