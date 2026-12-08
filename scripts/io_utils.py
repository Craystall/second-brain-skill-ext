#!/usr/bin/env python3
"""文件写入共享工具。

所有脚本写知识库/导出文件时统一走这里：显式 newline="\n"，避免 Windows
把 LF 改写成 CRLF；同时兼容 Python 3.9（Path.write_text 的 newline 参数
到 3.10 才支持）。
"""
from __future__ import annotations

from pathlib import Path


def write_text_lf(path: Path, text: str, encoding: str = "utf-8") -> None:
    """以 LF 换行写入文本，并按需创建父目录。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding=encoding, newline="\n") as fh:
        fh.write(text)
