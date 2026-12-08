#!/usr/bin/env python3
"""
frontmatter 解析共享模块。

优先使用 PyYAML；PyYAML 缺失时退回内置的极简 YAML 子集解析器，
保证 lint / graph_builder 在**零第三方依赖**环境下也能运行（发布门禁不能因缺库而失效）。

支持的子集（即 SCHEMA.md 允许出现在 frontmatter 里的全部形态）：
- `key: scalar`（含引号字符串、整数、浮点、true/false、null）
- `key: [a, b, c]` 行内列表
- `key:` + 缩进块（嵌套 dict）
- `key:` + 同级或缩进的 `- item` 块列表
- `- key: value` 列表项内 dict（含续行）

不支持：多行折叠/字面量标量（`|` `>`）、锚点引用、多文档。SCHEMA 明确禁止
`|` / `>` 块标量、布尔词作键（如 `no:`）和前导零数字；这些形态一旦出现，
lint 应按 `unsupported_frontmatter_syntax` 拦截，而不是靠两个解析后端各自猜。
若将来需要完整 YAML，安装 PyYAML 即可自动启用；内置解析器只承诺 SCHEMA 允许的子集。

测试：设置环境变量 FM_FORCE_FALLBACK=1 可强制走内置解析器，用于回归验证。
"""

from __future__ import annotations

import json
import os
import re
from datetime import date, datetime
from pathlib import Path

try:
    import yaml  # type: ignore
    YAML_AVAILABLE = True
except ImportError:  # pragma: no cover - 环境相关
    yaml = None  # type: ignore
    YAML_AVAILABLE = False

FORCE_FALLBACK = os.environ.get("FM_FORCE_FALLBACK", "") not in ("", "0", "false")

FM_RE = re.compile(r"^---\r?\n(.*?\r?\n)---\r?\n(.*)", re.DOTALL)


def backend() -> str:
    """当前使用的解析后端，供 CLI 自检输出。"""
    return "fallback" if (FORCE_FALLBACK or not YAML_AVAILABLE) else "pyyaml"


# ---------- 内置极简 YAML 子集解析 ----------

YAML_BOOL = {
    "true": True, "false": False,
    "yes": True, "no": False,
    "on": True, "off": False,
}


def _strip_inline_comment(raw: str) -> str:
    """去掉引号外的行尾注释；引号内的 # 保留。"""
    quote = None
    i = 0
    while i < len(raw):
        ch = raw[i]
        if quote:
            if quote == '"' and ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
        elif ch == "#" and (i == 0 or raw[i - 1].isspace()):
            return raw[:i].rstrip()
        i += 1
    return raw.rstrip()


def _unquote(raw: str) -> str:
    """还原简单引号字符串；双引号走 JSON 转义，单引号处理 ''。"""
    s = raw.strip()
    if len(s) < 2 or s[0] != s[-1] or s[0] not in "'\"":
        return s
    inner = s[1:-1]
    if s[0] == "'":
        return inner.replace("''", "'")
    try:
        return json.loads(s)
    except Exception:
        return inner


def _parse_key(raw: str):
    s = _strip_inline_comment(raw).strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "'\"":
        return _unquote(s)
    return s


def _parse_scalar(raw: str):
    s = _strip_inline_comment(raw).strip()
    if not s:
        return None
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "'\"":
        return _unquote(s)
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        return [] if not inner else [_parse_scalar(x) for x in _split_inline(inner)]
    if s.startswith("{") and s.endswith("}"):
        inner = s[1:-1].strip()
        out = {}
        for part in _split_inline(inner):
            k, sep, v = part.partition(":")
            if sep:
                out[_parse_key(k)] = _parse_scalar(v)
        return out
    low = s.lower()
    if low in ("null", "~"):
        return None
    if low in YAML_BOOL:
        return YAML_BOOL[low]
    if re.fullmatch(r"0[0-7]+", s):
        return int(s, 8)
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    if re.fullmatch(r"-?\d+\.\d+", s):
        return float(s)
    return s


def _split_inline(s: str) -> list[str]:
    """按逗号切分，忽略引号内的逗号。"""
    parts, buf, quote = [], [], ""
    for ch in s:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = ""
        elif ch in "'\"":
            quote = ch
            buf.append(ch)
        elif ch == ",":
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    if buf:
        parts.append("".join(buf))
    return [p for p in (x.strip() for x in parts) if p != ""]


def _tokenize(text: str) -> list[tuple[int, str]]:
    lines = []
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        stripped = line.lstrip(" ")
        lines.append((len(line) - len(stripped), stripped.rstrip()))
    return lines


def _parse_block(lines: list[tuple[int, str]], i: int, indent: int):
    if i >= len(lines):
        return None, i
    if lines[i][1].startswith("- "):
        return _parse_list(lines, i, indent)
    return _parse_map(lines, i, indent)


def _parse_list(lines: list[tuple[int, str]], i: int, indent: int):
    items: list = []
    while i < len(lines):
        ind, content = lines[i]
        if ind != indent or not content.startswith("- "):
            break
        item = content[2:].strip()
        if ":" in item and not item.startswith(("http://", "https://", "'", '"')):
            # 列表项本身是 dict：首个键在本行，后续键在更深缩进
            key, _, val = item.partition(":")
            d: dict = {}
            if val.strip():
                d[_parse_key(key)] = _parse_scalar(val)
                i += 1
            else:
                i += 1
                if i < len(lines) and lines[i][0] > indent:
                    sub, i = _parse_block(lines, i, lines[i][0])
                    d[_parse_key(key)] = sub
            while i < len(lines) and lines[i][0] > indent and not lines[i][1].startswith("- "):
                k2, sep2, v2 = lines[i][1].partition(":")
                if not sep2:
                    i += 1
                    continue
                if v2.strip():
                    d[_parse_key(k2)] = _parse_scalar(v2)
                    i += 1
                else:
                    i += 1
                    if i < len(lines) and lines[i][0] > indent:
                        sub, i = _parse_block(lines, i, lines[i][0])
                        d[_parse_key(k2)] = sub
            items.append(d)
        else:
            items.append(_parse_scalar(item))
            i += 1
    return items, i


def _parse_map(lines: list[tuple[int, str]], i: int, indent: int):
    d: dict = {}
    while i < len(lines):
        ind, content = lines[i]
        if ind != indent:
            break
        if content.startswith("- "):
            break
        key, sep, val = content.partition(":")
        if not sep:
            i += 1
            continue
        key = _parse_key(key)
        if val.strip():
            d[key] = _parse_scalar(val)
            i += 1
            continue
        i += 1
        if i < len(lines):
            nind, ncontent = lines[i]
            # YAML 允许列表项与父键同缩进
            if nind > indent or (nind == indent and ncontent.startswith("- ")):
                sub, i = _parse_block(lines, i, nind)
                d[key] = sub
                continue
        d[key] = None
    return d, i


def _fallback_load(text: str) -> dict:
    lines = _tokenize(text)
    if not lines:
        return {}
    value, _ = _parse_block(lines, 0, lines[0][0])
    return value if isinstance(value, dict) else {}


def _normalize_values(value):
    """把 PyYAML 的 date/datetime 统一成 ISO 字符串，和 fallback 对齐。"""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _normalize_values(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_normalize_values(item) for item in value]
    return value


# ---------- 对外接口 ----------

def load_frontmatter_text(fm_text: str) -> dict | None:
    """解析 frontmatter 文本块；失败返回 None。

    PyYAML 解析成功但结果不是 dict（例如 `tags:[a,b]` 被当成标量）时，
    继续走 fallback，而不是直接判定“没有 frontmatter”。
    """
    if not FORCE_FALLBACK and YAML_AVAILABLE:
        try:
            data = yaml.safe_load(fm_text)  # type: ignore[union-attr]
            if isinstance(data, dict):
                return _normalize_values(data)
        except Exception:
            pass  # 落到内置解析器，避免因个别语法导致整页判定为"无 frontmatter"
    try:
        data = _fallback_load(fm_text)
        return _normalize_values(data) if data else None
    except Exception:
        return None


def split_frontmatter(text: str) -> tuple[str, str] | None:
    """切出 (frontmatter 文本, 正文)。"""
    m = FM_RE.match(text)
    if not m:
        return None
    return m.group(1), m.group(2)


def parse_frontmatter(filepath: Path) -> tuple[dict | None, str]:
    """返回 (frontmatter_dict, body)。解析失败返回 (None, 全文)。"""
    text = filepath.read_text(encoding="utf-8")
    parts = split_frontmatter(text)
    if not parts:
        return None, text
    fm_text, body = parts
    return load_frontmatter_text(fm_text), body
