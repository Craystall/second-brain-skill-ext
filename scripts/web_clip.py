#!/usr/bin/env python3
"""网络文章收录脚本：微信公众号 / 知乎 / CSDN / 通用网页 → raw/*.md + raw/assets/<slug>/。

只做“公开可访问页面 → 本地 Markdown”的确定性转换，不绕过登录、付费墙或反爬验证。
遇到 403 / 验证页 / 找不到正文时，输出 blocked 状态并提示改用 Web Clipper 或浏览器打印 PDF。

用法:
    python web_clip.py --raw-dir <KB_RAW> https://mp.weixin.qq.com/s/xxxx
    python web_clip.py --raw-dir <KB_RAW> --platform zhihu https://zhuanlan.zhihu.com/p/xxxx
    python web_clip.py --raw-dir <KB_RAW> --dry-run --json https://blog.csdn.net/xxx/article/details/xxx

产物:
    raw/<slug>.md                 正文 + 来源元信息（可直接被 /wiki ingest 扫描）
    raw/assets/<slug>/img-00N.*   正文图片（Markdown 相对引用 assets/<slug>/...）
    raw/assets/<slug>/meta.json   抓取元数据（URL、标题、作者、时间、图片映射）
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from datetime import datetime
from html.parser import HTMLParser
from http.cookiejar import MozillaCookieJar
from pathlib import Path

from io_utils import write_text_lf

MAX_HTML_BYTES = 12 * 1024 * 1024
MAX_IMAGE_BYTES = 12 * 1024 * 1024

PLATFORM_LABELS = {
    "wechat": "微信公众号",
    "zhihu": "知乎",
    "csdn": "CSDN",
    "generic": "网页",
}

# 这些标记出现在正文尾部时，通常意味着只抓到了 CSDN 的预览/登录墙，而不是全文
TRUNCATION_MARKERS = ("阅读全文", "登录后复制", "登录后查看", "VIP专享", "开通VIP", "付费阅读")

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

SKIP_TEXT_TAGS = {"script", "style", "noscript", "template", "svg", "iframe", "canvas"}
VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
    "meta", "param", "source", "track", "wbr",
}
INLINE_TAGS = {
    "a", "strong", "b", "em", "i", "code", "span", "br", "img", "u", "s",
    "del", "sub", "sup", "mark", "small", "font", "abbr", "time",
}
BLOCK_TAGS = {
    "p", "div", "section", "article", "main", "h1", "h2", "h3", "h4", "h5",
    "h6", "ul", "ol", "li", "blockquote", "pre", "table", "figure",
    "figcaption", "hr", "header", "footer", "aside", "nav", "dl", "dt", "dd",
}


class ClipError(Exception):
    """可预期的抓取/解析错误。"""


# ---------- 轻量 DOM ----------

class Node:
    __slots__ = ("tag", "attrs", "children", "parent")

    def __init__(self, tag: str, attrs=None, parent=None):
        self.tag = tag
        self.attrs = dict(attrs or {})
        self.children = []
        self.parent = parent

    def get(self, key: str, default: str = "") -> str:
        value = self.attrs.get(key, default)
        return value if isinstance(value, str) else default

    def text(self) -> str:
        if self.tag in SKIP_TEXT_TAGS:
            return ""
        parts = []
        for child in self.children:
            if isinstance(child, str):
                parts.append(child)
            elif child.tag not in SKIP_TEXT_TAGS:
                parts.append(child.text())
        return "".join(parts)


class DomParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("document")
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = Node(tag.lower(), attrs, self.stack[-1])
        self.stack[-1].children.append(node)
        if tag.lower() not in VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        node = Node(tag.lower(), attrs, self.stack[-1])
        self.stack[-1].children.append(node)

    def handle_endtag(self, tag):
        tag = tag.lower()
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                self.stack = self.stack[:index]
                return

    def handle_data(self, data):
        if data:
            self.stack[-1].children.append(data)


def walk(node):
    yield node
    for child in node.children:
        if not isinstance(child, str):
            yield from walk(child)


def first_node(root, *, node_id=None, classes=None, tags=None):
    for node in walk(root):
        if node_id and node.get("id") == node_id:
            return node
        if classes:
            tokens = node.get("class").split()
            if any(name in tokens for name in classes):
                return node
        if tags and node.tag in tags:
            return node
    return None


def node_by_id(root, node_id):
    return first_node(root, node_id=node_id)


def node_by_class(root, classes):
    return first_node(root, classes=classes)


def clean_text(text: str) -> str:
    text = text.replace("\u200b", "").replace("\xa0", " ")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()


def text_length(node) -> int:
    return len(re.sub(r"\s+", "", node.text()))


def link_text_length(node) -> int:
    return sum(text_length(child) for child in walk(node) if child.tag == "a")


# ---------- 平台识别与正文定位 ----------

def detect_platform(url: str) -> str:
    host = urllib.parse.urlparse(url).netloc.lower()
    if "mp.weixin.qq.com" in host or "weixin.qq.com" in host:
        return "wechat"
    if "zhihu.com" in host:
        return "zhihu"
    if "csdn.net" in host:
        return "csdn"
    return "generic"


def select_content(root, platform: str):
    if platform == "wechat":
        for candidate in (
            node_by_id(root, "js_content"),
            node_by_class(root, ["rich_media_content"]),
        ):
            if candidate is not None and text_length(candidate) > 5:
                return candidate
    elif platform == "zhihu":
        for candidate in (
            node_by_class(root, ["RichText", "Post-RichText"]),
            node_by_class(root, ["RichContent-inner"]),
            node_by_class(root, ["QuestionRichText"]),
        ):
            if candidate is not None and text_length(candidate) > 5:
                return candidate
    elif platform == "csdn":
        for candidate in (
            node_by_id(root, "content_views"),
            node_by_class(root, ["htmledit_views"]),
            node_by_id(root, "article_content"),
            node_by_class(root, ["article_content"]),
        ):
            if candidate is not None and text_length(candidate) > 5:
                return candidate

    # 已知平台没有命中专用正文容器时，宁可判 blocked，也不把验证页/导航当正文
    if platform in ("wechat", "zhihu", "csdn"):
        return None

    # 通用兜底：按“正文密度”打分，避免选中导航/评论区
    best, best_score = None, 0
    for node in walk(root):
        if node.tag not in ("article", "main", "div", "section"):
            continue
        if any(parent.tag in ("nav", "aside", "footer", "header") for parent in ancestors(node)):
            continue
        text = text_length(node)
        if text < 200:
            continue
        marker = (node.get("class") + " " + node.get("id")).lower()
        bonus = 1200 if node.tag in ("article", "main") else 0
        if re.search(r"article|content|post|rich|markdown|detail|body", marker):
            bonus += 800
        score = text - 2 * link_text_length(node) + bonus
        if score > best_score:
            best, best_score = node, score
    if best is not None:
        return best

    body = first_node(root, tags={"body"})
    if body is not None and text_length(body) > 5:
        return body
    return None


def ancestors(node):
    current = node.parent
    while current is not None:
        yield current
        current = current.parent


def meta_map(root) -> dict:
    result = {}
    for node in walk(root):
        if node.tag != "meta":
            continue
        key = (node.get("property") or node.get("name") or "").lower()
        content = node.get("content")
        if key and content:
            result[key] = clean_text(content)
    return result


def select_title(root, meta: dict, platform: str) -> str:
    for key in ("og:title", "twitter:title"):
        if meta.get(key):
            return clean_title(meta[key], platform)
    selectors = {
        "wechat": (["activity-name"], None),
        "zhihu": (None, ["Post-Title", "QuestionHeader-title"]),
        "csdn": (["article-title"], ["title-article"]),
    }
    if platform in selectors:
        node_id, classes = selectors[platform]
        node = first_node(root, node_id=node_id[0] if node_id else None, classes=classes)
        if node is not None and clean_text(node.text()):
            return clean_title(node.text(), platform)
    title_node = first_node(root, tags={"title"})
    if title_node is not None:
        return clean_title(title_node.text(), platform)
    return ""


def clean_title(raw: str, platform: str) -> str:
    title = clean_text(raw)
    title = re.sub(r"\s*[-_|]\s*微信公众平台$", "", title)
    title = re.sub(r"\s*[-_]\s*知乎$", "", title)
    title = re.sub(r"_[^_]+-CSDN博客.*$", "", title)
    title = re.sub(r"\s*[-_]\s*CSDN.*$", "", title)
    return title.strip()


def select_author(root, meta: dict, platform: str) -> str:
    for key in ("author", "article:author", "og:article:author"):
        value = meta.get(key)
        if value and not value.startswith("http"):
            return clean_text(value)
    if platform == "wechat":
        node = node_by_id(root, "js_name")
    elif platform == "zhihu":
        node = node_by_class(root, ["AuthorInfo-name", "Post-Author"])
    elif platform == "csdn":
        node = node_by_class(root, ["profile-intro-name", "name"])
    else:
        node = node_by_class(root, ["author", "byline"])
    return clean_text(node.text()) if node is not None else ""


def select_date(root, meta: dict, platform: str) -> str:
    for key in ("article:published_time", "og:release_date", "publishdate", "date", "pubdate"):
        if meta.get(key):
            return clean_text(meta[key])
    if platform == "wechat":
        node = node_by_id(root, "publish_time")
    elif platform == "zhihu":
        node = node_by_class(root, ["ContentItem-time", "Post-Time"])
    elif platform == "csdn":
        node = node_by_class(root, ["time", "article-date"])
    else:
        node = node_by_class(root, ["date", "published", "post-date"])
    if node is None:
        return ""
    value = clean_text(node.text())
    return re.sub(r"^(发布于|发表于|更新于|于)\s*", "", value).strip()


# ---------- HTML → Markdown ----------

class MarkdownRenderer:
    def __init__(self, base_url: str):
        self.base_url = base_url
        self.images: list[str] = []

    def image_url(self, node) -> str:
        for key in ("data-src", "data-original", "data-actualsrc", "src"):
            raw = node.get(key).strip()
            if raw and not raw.startswith("data:"):
                if raw.startswith("//"):
                    raw = "https:" + raw
                resolved = urllib.parse.urljoin(self.base_url, raw)
                if resolved.startswith(("http://", "https://")):
                    return resolved
        return ""

    def inline(self, node) -> str:
        if isinstance(node, str):
            return node.replace("\u200b", "").replace("\xa0", " ")
        tag = node.tag
        if tag in SKIP_TEXT_TAGS:
            return ""
        if tag == "br":
            return "\n"
        if tag == "img":
            url = self.image_url(node)
            if not url:
                return ""
            if url not in self.images:
                self.images.append(url)
            alt = clean_text(node.get("alt")) or "配图"
            return f"![{alt}]({url})"
        if tag in ("strong", "b"):
            inner = self.inline_children(node)
            return f"**{inner}**" if inner.strip() else ""
        if tag in ("em", "i"):
            inner = self.inline_children(node)
            return f"*{inner}*" if inner.strip() else ""
        if tag == "code":
            text = node.text().replace("`", "\\`")
            return f"`{text}`" if text else ""
        if tag == "a":
            text = self.inline_children(node)
            href = node.get("href").strip()
            if not href or href.startswith("#") or href.lower().startswith(("javascript:", "data:", "vbscript:", "file:")):
                return text
            href = urllib.parse.urljoin(self.base_url, href)
            if not href.startswith(("http://", "https://", "mailto:")):
                return text
            return f"[{text}]({href})" if text.strip() else ""
        return self.inline_children(node)

    def inline_children(self, node) -> str:
        return "".join(self.inline(child) for child in node.children)

    @staticmethod
    def has_block_child(node) -> bool:
        return any(
            not isinstance(child, str) and child.tag in BLOCK_TAGS
            for child in node.children
        )

    def render(self, root) -> str:
        out: list[str] = []
        self.render_container(root, out)
        markdown = "\n\n".join(part.strip() for part in out if part and part.strip())
        markdown = re.sub(r"\n{3,}", "\n\n", markdown)
        return markdown.strip()

    def render_container(self, node, out: list[str], depth: int = 0):
        buffer: list[str] = []

        def flush():
            text = clean_text("".join(buffer))
            if text and (not out or out[-1].strip() != text):
                out.append(text)
            buffer.clear()

        for child in node.children:
            if isinstance(child, str):
                buffer.append(child)
                continue
            tag = child.tag
            if tag in SKIP_TEXT_TAGS:
                continue
            if tag in INLINE_TAGS:
                buffer.append(self.inline(child))
            elif tag in BLOCK_TAGS:
                flush()
                self.render_block(child, out, depth)
            else:
                if self.has_block_child(child):
                    flush()
                    self.render_container(child, out, depth)
                else:
                    buffer.append(self.inline(child))
        flush()

    def render_block(self, node, out: list[str], depth: int = 0):
        tag = node.tag
        if tag in ("header", "footer", "aside", "nav"):
            return
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            text = clean_text(self.inline_children(node))
            if text:
                out.append("#" * int(tag[1]) + " " + text)
            return
        if tag == "p":
            text = clean_text(self.inline_children(node))
            if text:
                out.append(text)
            return
        if tag in ("ul", "ol"):
            self.render_list(node, out, depth, ordered=tag == "ol")
            return
        if tag == "blockquote":
            inner: list[str] = []
            self.render_container(node, inner, depth)
            quoted = "\n".join("> " + line if line else ">" for line in "\n\n".join(inner).splitlines())
            if quoted.strip():
                out.append(quoted)
            return
        if tag == "pre":
            text = node.text().strip("\n")
            language = ""
            match = re.search(r"(?:language|lang)-([a-zA-Z0-9_+-]+)", node.get("class"))
            if match:
                language = match.group(1)
            if not language:
                for child in node.children:
                    if not isinstance(child, str) and child.tag == "code":
                        match = re.search(r"(?:language|lang)-([a-zA-Z0-9_+-]+)", child.get("class"))
                        if match:
                            language = match.group(1)
            fence = "```"
            while fence in text:
                fence += "`"
            out.append(f"{fence}{language}\n{text}\n{fence}")
            return
        if tag == "table":
            self.render_table(node, out)
            return
        if tag == "figure":
            image = first_node(node, tags={"img"})
            caption = first_node(node, tags={"figcaption"})
            if image is not None:
                out.append(self.inline(image))
            if caption is not None:
                text = clean_text(caption.text())
                if text:
                    out.append(f"*{text}*")
            return
        if tag == "hr":
            out.append("---")
            return
        if tag == "img":
            out.append(self.inline(node))
            return
        if self.has_block_child(node):
            self.render_container(node, out, depth)
        else:
            text = clean_text(self.inline_children(node))
            if text:
                out.append(text)

    def render_list(self, node, out: list[str], depth: int, ordered: bool):
        start = 1
        if ordered:
            try:
                start = int(node.get("start") or 1)
            except ValueError:
                start = 1
        index = start
        for item in node.children:
            if isinstance(item, str) or item.tag != "li":
                continue
            inline_parts, nested = [], []
            for child in item.children:
                if isinstance(child, str):
                    inline_parts.append(child)
                elif child.tag in ("ul", "ol"):
                    nested.append(child)
                elif child.tag in ("p", "div"):
                    inline_parts.append(self.inline_children(child))
                else:
                    inline_parts.append(self.inline(child))
            text = clean_text("".join(inline_parts))
            prefix = f"{index}. " if ordered else "- "
            out.append("  " * depth + prefix + text)
            for sub in nested:
                self.render_list(sub, out, depth + 1, ordered=sub.tag == "ol")
            index += 1

    def render_table(self, node, out: list[str]):
        rows = []
        for row in iter_table_rows(node):
            cells = [
                clean_text(self.inline_children(cell)).replace("|", "\\|").replace("\n", " ")
                for cell in row.children
                if not isinstance(cell, str) and cell.tag in ("td", "th")
            ]
            if cells:
                rows.append(cells)
        if not rows:
            return
        width = max(len(row) for row in rows)
        rows = [row + [""] * (width - len(row)) for row in rows]
        header = rows[0]
        lines = ["| " + " | ".join(header) + " |",
                 "| " + " | ".join("---" for _ in header) + " |"]
        for row in rows[1:]:
            lines.append("| " + " | ".join(row) + " |")
        out.append("\n".join(lines))


def iter_table_rows(table):
    for child in table.children:
        if isinstance(child, str):
            continue
        if child.tag == "tr":
            yield child
        elif child.tag in ("thead", "tbody", "tfoot"):
            for row in iter_table_rows(child):
                yield row


def extract_article(html: str, url: str, platform: str = "auto") -> dict:
    parser = DomParser()
    parser.feed(html)
    parser.close()
    if platform == "auto":
        platform = detect_platform(url)
    meta = meta_map(parser.root)
    title = select_title(parser.root, meta, platform)
    content = select_content(parser.root, platform)
    if content is None:
        return {
            "platform": platform,
            "title": title,
            "author": select_author(parser.root, meta, platform),
            "published": select_date(parser.root, meta, platform),
            "markdown": "",
            "images": [],
            "body_chars": 0,
        }
    renderer = MarkdownRenderer(url)
    markdown = renderer.render(content)
    return {
        "platform": platform,
        "title": title,
        "author": select_author(parser.root, meta, platform),
        "published": select_date(parser.root, meta, platform),
        "markdown": markdown,
        "images": renderer.images,
        "body_chars": len(re.sub(r"\s+", "", markdown)),
    }


# ---------- 抓取与保存 ----------

def load_platform_certs(context):
    """Windows 便携版 Python 常没有默认 CA 包；把系统 ROOT 证书导入上下文。"""
    if sys.platform != "win32" or not hasattr(ssl, "enum_certificates"):
        return
    try:
        pem = "".join(
            ssl.DER_cert_to_PEM_cert(cert)
            for cert, encoding, _trust in ssl.enum_certificates("ROOT")
            if encoding == "x509_asn"
        )
        if pem:
            context.load_verify_locations(cadata=pem)
    except Exception:
        pass
    try:
        import certifi
        context.load_verify_locations(cafile=certifi.where())
    except Exception:
        pass


def http_get(url: str, timeout: int, cookie_file: str | None, referer: str | None = None,
             insecure: bool = False, ca_file: str | None = None,
             retries: int = 2) -> tuple[bytes, str, str, str]:
    if not url.startswith(("http://", "https://")):
        raise ClipError("只支持 http/https 链接")
    headers = {
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6",
        "Accept-Encoding": "identity",
    }
    if referer:
        headers["Referer"] = referer
    request = urllib.request.Request(url, headers=headers)
    context = ssl.create_default_context()
    load_platform_certs(context)
    if ca_file:
        context.load_verify_locations(cafile=ca_file)
    if insecure:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    handlers = [urllib.request.HTTPSHandler(context=context)]
    if cookie_file:
        jar = MozillaCookieJar()
        try:
            jar.load(cookie_file, ignore_discard=True, ignore_expires=True)
        except Exception as exc:
            raise ClipError(f"读取 cookie 文件失败: {exc}") from exc
        handlers.append(urllib.request.HTTPCookieProcessor(jar))
    opener = urllib.request.build_opener(*handlers)

    response = None
    last_exc = None
    for attempt in range(max(1, retries + 1)):
        try:
            response = opener.open(request, timeout=timeout)
            break
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 500, 502, 503, 504) and attempt + 1 < max(1, retries + 1):
                last_exc = exc
                time.sleep(min(4.0, 1.0 + attempt))
                continue
            if exc.code in (401, 403, 412, 429):
                raise ClipError(
                    f"HTTP {exc.code}：站点要求登录或触发反爬验证，请改用 Web Clipper / 浏览器打印 PDF 后放入 raw/。"
                ) from exc
            raise ClipError(f"HTTP {exc.code}: {exc.reason}") from exc
        except urllib.error.URLError as exc:
            reason = str(exc.reason)
            if "CERTIFICATE_VERIFY_FAILED" in reason or "certificate verify failed" in reason:
                raise ClipError(
                    "HTTPS 证书校验失败：可 pip install certifi、安装系统 CA、加 --ca-file <pem>，"
                    "或在可信来源下临时加 --insecure。"
                ) from exc
            if attempt + 1 < max(1, retries + 1):
                last_exc = exc
                time.sleep(min(4.0, 1.0 + attempt))
                continue
            raise ClipError(f"网络错误: {exc.reason}") from exc

    if response is None:
        raise ClipError(f"网络错误: 重试后仍失败（{last_exc}）")

    with response:
        content_type = response.headers.get_content_type()
        charset = response.headers.get_content_charset() or ""
        data = response.read(MAX_HTML_BYTES + 1)
        if len(data) > MAX_HTML_BYTES:
            raise ClipError(f"页面超过 {MAX_HTML_BYTES // (1024 * 1024)} MB，已停止；请手动导出。")
        final_url = response.geturl()
    if not charset:
        match = re.search(rb'charset=["\']?([a-zA-Z0-9_-]+)', data[:2048])
        charset = match.group(1).decode("ascii", "ignore") if match else "utf-8"
    try:
        text = data.decode(charset, errors="replace")
    except LookupError:
        text = data.decode("utf-8", errors="replace")
    return data, text, final_url, content_type


def robots_allowed(url: str, timeout: int, cookie_file: str | None,
                   insecure: bool, ca_file: str | None, retries: int = 2) -> tuple[bool, str]:
    """读取 robots.txt；站点没有 robots 或读取失败时按允许处理，并返回提示。"""
    parsed = urllib.parse.urlparse(url)
    robots_url = urllib.parse.urlunparse((parsed.scheme, parsed.netloc, "/robots.txt", "", "", ""))
    try:
        _, text, _, _ = http_get(robots_url, timeout, cookie_file, insecure=insecure,
                                 ca_file=ca_file, retries=retries)
    except ClipError:
        return True, ""
    parser = urllib.robotparser.RobotFileParser()
    parser.parse(text.splitlines())
    if parser.can_fetch(UA, url):
        return True, ""
    return False, "robots.txt 不允许抓取该路径；已停止，请手动导出或确认站点授权。"


def make_slug(platform: str, title: str, url: str) -> str:
    base = re.sub(r"[^\w\u4e00-\u9fff]+", "-", title).strip("-")[:36]
    base = base or platform
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:6]
    return f"{platform}-{base}-{digest}"


def download_images(urls: list[str], raw_dir: Path, slug: str, referer: str,
                    timeout: int, max_images: int, cookie_file: str | None,
                    insecure: bool = False, ca_file: str | None = None,
                    retries: int = 2):
    mapping, warnings = {}, []
    asset_dir = raw_dir / "assets" / slug
    if not urls:
        return mapping, warnings
    asset_dir.mkdir(parents=True, exist_ok=True)
    for index, url in enumerate(urls[:max_images], start=1):
        try:
            if url.startswith("data:"):
                raise ClipError("data URI 图片暂不落盘")
            data, _, _, content_type = http_get(url, timeout, cookie_file, referer=referer,
                                                insecure=insecure, ca_file=ca_file,
                                                retries=retries)
            if not content_type.startswith("image/"):
                raise ClipError(f"不是图片: {content_type}")
            extension = image_extension(url, content_type)
            filename = f"img-{index:03d}.{extension}"
            (asset_dir / filename).write_bytes(data)
            mapping[url] = f"assets/{slug}/{filename}"
        except ClipError as exc:
            warnings.append(f"图片 {index} 下载失败: {exc}")
    if len(urls) > max_images:
        warnings.append(f"图片超过上限 {max_images}，其余保留远程 URL")
    return mapping, warnings


def image_extension(url: str, content_type: str) -> str:
    suffix = Path(urllib.parse.urlparse(url).path).suffix.lower().lstrip(".")
    if suffix in ("jpg", "jpeg", "png", "gif", "webp", "bmp", "tif", "tiff", "svg"):
        return "jpg" if suffix == "jpeg" else suffix
    subtype = content_type.split("/")[-1].split("+")[0].lower()
    if subtype in ("jpeg", "jpg"):
        return "jpg"
    if subtype in ("svg", "png", "gif", "webp", "bmp", "tiff"):
        return "svg" if subtype == "svg" else subtype
    return "jpg"


def save_article(raw_dir: Path, slug: str, url: str, final_url: str, article: dict,
                 image_map: dict, warnings: list[str], force: bool) -> dict:
    md_path = raw_dir / f"{slug}.md"
    if md_path.exists() and not force:
        return {
            "status": "exists",
            "url": url,
            "platform": article["platform"],
            "title": article["title"],
            "md_path": str(md_path),
            "message": f"{md_path} 已存在；如需覆盖请加 --force",
            "warnings": warnings,
        }

    for remote, local in image_map.items():
        article["markdown"] = article["markdown"].replace(remote, local)

    lines = [f"# {article['title'] or slug}", ""]
    lines.append(f"> 来源：{final_url}")
    meta_line = f"> 平台：{PLATFORM_LABELS.get(article['platform'], article['platform'])}"
    if article["author"]:
        meta_line += f" ｜ 作者：{article['author']}"
    if article["published"]:
        meta_line += f" ｜ 发布：{article['published']}"
    lines.append(meta_line)
    lines.append(f"> 抓取时间：{datetime.now().astimezone().isoformat(timespec='seconds')}")
    lines += ["", article["markdown"].strip(), ""]
    write_text_lf(md_path, "\n".join(lines))

    asset_dir = raw_dir / "assets" / slug
    asset_dir.mkdir(parents=True, exist_ok=True)
    meta = {
        "url": url,
        "final_url": final_url,
        "platform": article["platform"],
        "title": article["title"],
        "author": article["author"],
        "published": article["published"],
        "fetched_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "markdown": str(md_path),
        "images": [{"url": remote, "local": local} for remote, local in image_map.items()],
        "warnings": warnings,
    }
    write_text_lf(asset_dir / "meta.json", json.dumps(meta, ensure_ascii=False, indent=2))
    return {
        "status": "ok",
        "md_path": str(md_path),
        "raw_file": str(md_path.relative_to(raw_dir)),
        "title": article["title"],
        "platform": article["platform"],
        "body_chars": article["body_chars"],
        "images": len(image_map),
        "warnings": warnings,
        "next": "/wiki ingest",
    }


def looks_truncated(platform: str, markdown: str, body_chars: int) -> bool:
    """CSDN 的预览页常带“阅读全文/登录后复制”等尾巴；短正文命中时判为截断。"""
    if platform != "csdn" or body_chars >= 2500:
        return False
    tail = markdown[-700:]
    return any(marker in tail for marker in TRUNCATION_MARKERS)


def process_url(url: str, args) -> dict:
    platform = args.platform
    if platform == "auto":
        platform = detect_platform(url)
    warnings: list[str] = []
    if args.insecure:
        warnings.append("--insecure 已关闭 HTTPS 证书校验，仅应用于可信来源")
    if args.respect_robots:
        allowed, note = robots_allowed(url, args.timeout, args.cookie_file,
                                       args.insecure, args.ca_file, args.retries)
        if not allowed:
            return {"status": "blocked", "url": url, "platform": platform,
                    "message": note, "warnings": warnings,
                    "advice": "确认站点授权后再抓取，或改用 Web Clipper / 浏览器打印 PDF。"}
    else:
        warnings.append("--ignore-robots 已关闭 robots.txt 检查，请确认已获得站点授权")
    try:
        raw_bytes, html, final_url, content_type = http_get(
            url, args.timeout, args.cookie_file, insecure=args.insecure, ca_file=args.ca_file,
            retries=args.retries)
    except ClipError as exc:
        return {"status": "blocked", "url": url, "message": str(exc), "warnings": warnings,
                "advice": "在浏览器打开链接，用 Web Clipper 导出 Markdown，或打印为 PDF；保存到 raw/ 后执行 /wiki ingest。"}

    if content_type not in ("text/html", "application/xhtml+xml", "text/plain"):
        return {
            "status": "blocked",
            "url": url,
            "platform": platform,
            "message": f"返回类型不是网页: {content_type}（请手动导出为 PDF/Markdown）",
            "advice": "在浏览器打开链接，用 Web Clipper 导出 Markdown，或打印为 PDF；保存到 raw/ 后执行 /wiki ingest。",
            "warnings": warnings,
        }
    if args.platform == "auto":
        # 短链接可能先 302 到真实平台域名，按最终 URL 重新识别
        platform = detect_platform(final_url)
    article = extract_article(html, final_url, platform)
    article["platform"] = platform
    if not article["title"]:
        article["title"] = clean_title(Path(urllib.parse.urlparse(final_url).path).stem, platform) or "未命名文章"
    blocked_keywords = ("环境异常", "访问异常", "安全验证", "请登录", "验证码", "完成验证")
    if (not article["markdown"] or article["body_chars"] < 50
            or any(word in article["title"] for word in blocked_keywords)
            or any(word in article["markdown"][:200] for word in blocked_keywords)):
        return {
            "status": "blocked",
            "url": url,
            "platform": platform,
            "title": article["title"],
            "message": "未找到可读正文（可能需要登录、页面为验证页，或正文为纯图片）。",
            "advice": "在浏览器打开链接，用 Web Clipper 导出 Markdown，或打印为 PDF；保存到 raw/ 后执行 /wiki ingest。",
            "warnings": warnings,
        }

    if looks_truncated(platform, article["markdown"], article["body_chars"]):
        return {
            "status": "blocked",
            "url": url,
            "platform": platform,
            "title": article["title"],
            "message": "疑似只抓到 CSDN 预览/摘要（正文尾部出现“阅读全文”或登录提示），已停止写半成品。",
            "advice": "在浏览器登录并确认全文可见，用 Web Clipper 导出 Markdown，或打印为 PDF；保存到 raw/ 后执行 /wiki ingest。",
            "warnings": warnings,
        }

    slug = args.slug or make_slug(platform, article["title"], final_url)
    slug = re.sub(r"[^\w\u4e00-\u9fff-]", "-", slug).strip("-") or "article"
    md_path = Path(args.raw_dir) / f"{slug}.md"
    if not args.dry_run and not args.force and md_path.exists():
        return {
            "status": "exists",
            "url": url,
            "platform": platform,
            "title": article["title"],
            "md_path": str(md_path),
            "message": f"{md_path} 已存在；如需覆盖请加 --force",
            "warnings": warnings,
        }

    image_map = {}
    if not args.no_images and not args.dry_run:
        image_map, image_warnings = download_images(
            article["images"], Path(args.raw_dir), slug, final_url,
            args.timeout, args.max_images, args.cookie_file, args.insecure, args.ca_file,
            args.retries,
        )
        warnings += image_warnings

    if args.dry_run:
        return {
            "status": "dry_run",
            "url": url,
            "platform": platform,
            "title": article["title"],
            "author": article["author"],
            "published": article["published"],
            "body_chars": article["body_chars"],
            "images": len(article["images"]),
            "warnings": warnings,
        }

    return save_article(Path(args.raw_dir), slug, url, final_url, article, image_map, warnings, args.force)


def main():
    parser = argparse.ArgumentParser(description="网络文章收录：链接 → raw/*.md + raw/assets/<slug>/")
    parser.add_argument("urls", nargs="+", help="文章链接（支持公众号 / 知乎 / CSDN / 通用网页）")
    parser.add_argument("--raw-dir", required=True, help="知识库 raw 目录的绝对路径")
    parser.add_argument("--platform", choices=["auto", "wechat", "zhihu", "csdn", "generic"], default="auto")
    parser.add_argument("--slug", default=None, help="自定义文件名（仅单链接时可用）")
    parser.add_argument("--force", action="store_true", help="覆盖同名 Markdown")
    parser.add_argument("--no-images", action="store_true", help="不下载图片，保留远程 URL")
    parser.add_argument("--max-images", type=int, default=30, help="单篇最多下载图片数")
    parser.add_argument("--timeout", type=int, default=20, help="HTTP 超时秒数")
    parser.add_argument("--retries", type=int, default=2, help="429/5xx/网络错误的额外重试次数")
    parser.add_argument("--delay", type=float, default=1.0, help="多个 URL 之间的等待秒数")
    parser.add_argument("--respect-robots", dest="respect_robots", action="store_true",
                        default=True, help="抓取前检查 robots.txt（默认开启）")
    parser.add_argument("--ignore-robots", dest="respect_robots", action="store_false",
                        help="明确关闭 robots 检查（仅限已获授权的来源；会记 warning）")
    parser.add_argument("--cookie-file", default=None, help="可选：Netscape 格式 cookie 文件")
    parser.add_argument("--ca-file", default=None, help="可选：自定义 CA 证书 PEM 文件")
    parser.add_argument("--insecure", action="store_true", help="跳过 HTTPS 证书校验（仅在信任来源时使用）")
    parser.add_argument("--dry-run", action="store_true", help="只抓取解析，不写文件")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args()

    if args.slug and len(args.urls) > 1:
        parser.error("--slug 只能用于单链接")
    if args.max_images < 0:
        parser.error("--max-images 不能为负数")
    if args.retries < 0:
        parser.error("--retries 不能为负数")
    if args.delay < 0:
        parser.error("--delay 不能为负数")
    if not Path(args.raw_dir).is_dir():
        parser.error(f"raw 目录不存在: {args.raw_dir}")

    results = []
    for index, url in enumerate(args.urls):
        if index and args.delay > 0:
            time.sleep(args.delay)
        results.append(process_url(url, args))
    if args.json:
        print(json.dumps(results[0] if len(results) == 1 else results, ensure_ascii=False, indent=2))
    else:
        for result in results:
            if result["status"] == "ok":
                print(f"[ok] {result['title']} → {result['md_path']}（图片 {result['images']}）")
            elif result["status"] in ("exists", "dry_run"):
                print(f"[{result['status']}] {result.get('title', result['url'])}")
            else:
                print(f"[{result['status']}] {result['url']}: {result.get('message', '')}")
        if any(result["status"] == "ok" for result in results):
            print("下一步：/wiki ingest")

    if any(result["status"] == "blocked" for result in results):
        sys.exit(1)


if __name__ == "__main__":
    main()
