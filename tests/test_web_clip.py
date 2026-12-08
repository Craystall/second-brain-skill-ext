"""web_clip 的平台识别、正文定位、Markdown 转换与本地保存（不访问真实网络）。"""
import json
from types import SimpleNamespace

import web_clip

WECHAT_HTML = """<!doctype html><html><head>
<meta property="og:title" content="夹具设计入门">
<meta name="author" content="制造小课">
<meta property="article:published_time" content="2025-11-20 08:30">
</head><body>
<h1 id="activity-name">夹具设计入门</h1>
<div id="js_content">
  <p>第一段：定位与夹紧是两件事。</p>
  <p><strong>重点</strong>：夹紧不能破坏定位。</p>
  <p><img data-src="https://mmbiz.qpic.cn/demo/fig1.jpg" alt="定位示意"></p>
  <section><h2>六点定位</h2><p>用六个支承点限制六个自由度。</p></section>
</div>
<footer>版权所有，未经授权禁止转载</footer>
</body></html>"""

ZHIHU_HTML = """<html><head>
<meta property="og:title" content="如何理解工艺系统刚度？ - 知乎">
</head><body>
<h1 class="Post-Title">如何理解工艺系统刚度？</h1>
<div class="Post-RichText">
  <p>刚度是力与变形的比值。</p>
  <p><img data-original="https://pic1.zhimg.com/demo/stiffness.png" alt="刚度曲线"></p>
</div>
<div class="CommentList">评论区不应进入正文</div>
</body></html>"""

CSDN_HTML = """<html><head>
<meta property="og:title" content="Python 读取 CSV_某人的博客-CSDN博客">
<meta name="author" content="某人的博客">
</head><body>
<h1 class="title-article">Python 读取 CSV</h1>
<div id="article_content" class="article_content">
  <p>用标准库读取 CSV。</p>
  <pre class="language-python"><code>import csv
with open("a.csv") as f:
    rows = list(csv.reader(f))</code></pre>
  <table><tbody>
    <tr><th>参数</th><th>含义</th></tr>
    <tr><td>delimiter</td><td>分隔符</td></tr>
  </tbody></table>
  <p><img data-src="https://img-blog.csdnimg.cn/demo/chart.png" alt="示意图"></p>
</div>
</body></html>"""


def test_detect_platform_by_host():
    assert web_clip.detect_platform("https://mp.weixin.qq.com/s/abc") == "wechat"
    assert web_clip.detect_platform("https://zhuanlan.zhihu.com/p/123") == "zhihu"
    assert web_clip.detect_platform("https://blog.csdn.net/a/article/details/1") == "csdn"
    assert web_clip.detect_platform("https://example.com/post") == "generic"


def test_wechat_content_and_image():
    article = web_clip.extract_article(WECHAT_HTML, "https://mp.weixin.qq.com/s/abc", "wechat")
    assert article["title"] == "夹具设计入门"
    assert article["author"] == "制造小课"
    assert "定位与夹紧" in article["markdown"]
    assert "版权所有" not in article["markdown"]
    assert article["images"] == ["https://mmbiz.qpic.cn/demo/fig1.jpg"]
    assert "**重点**" in article["markdown"]


def test_zhihu_prefers_rich_text_not_comments():
    article = web_clip.extract_article(ZHIHU_HTML, "https://zhuanlan.zhihu.com/p/123", "zhihu")
    assert article["title"] == "如何理解工艺系统刚度？"
    assert "刚度是力与变形的比值" in article["markdown"]
    assert "评论区" not in article["markdown"]
    assert "https://pic1.zhimg.com/demo/stiffness.png" in article["images"]


def test_csdn_code_block_table_and_image():
    article = web_clip.extract_article(CSDN_HTML, "https://blog.csdn.net/a/article/details/1", "csdn")
    assert article["title"] == "Python 读取 CSV"
    assert "```python" in article["markdown"]
    assert "| 参数 | 含义 |" in article["markdown"]
    assert "https://img-blog.csdnimg.cn/demo/chart.png" in article["images"]


def test_generic_article_fallback():
    html = """<html><body><nav>导航</nav><article><h1>标题</h1>
    <p>这是一段足够长的正文，用来让通用正文打分器选中 article 节点，而不是外围容器。</p>
    <p>第二段继续补充内容，保证文本长度超过筛选阈值，测试才能稳定通过。</p>
    </article><footer>页脚</footer></body></html>"""
    article = web_clip.extract_article(html, "https://example.com/post", "generic")
    assert "足够长的正文" in article["markdown"]
    assert "导航" not in article["markdown"]
    assert "页脚" not in article["markdown"]


def test_make_slug_keeps_chinese_and_hash():
    slug = web_clip.make_slug("wechat", "夹具设计入门 / 第二讲", "https://mp.weixin.qq.com/s/abc")
    assert slug.startswith("wechat-")
    assert "夹具设计入门" in slug
    assert "/" not in slug


def test_known_platform_missing_container_is_blocked():
    # 公众号返回“环境异常”验证页时，不能把导航/提示文字当正文
    html = "<html><body><div class='weui-msg'><p>环境异常，完成验证后即可继续访问。</p></div></body></html>"
    article = web_clip.extract_article(html, "https://mp.weixin.qq.com/s/abc", "wechat")
    assert article["body_chars"] == 0
    assert article["markdown"] == ""


def test_csdn_prefers_content_views_over_outer_wrapper():
    html = """<html><body><div id="article_content">
    <div class="article-info-box">目录与工具栏</div>
    <div id="content_views"><p>真正的正文段落，长度足够通过筛选。</p></div>
    </div></body></html>"""
    article = web_clip.extract_article(html, "https://blog.csdn.net/a/article/details/1", "csdn")
    assert "真正的正文段落" in article["markdown"]
    assert "目录与工具栏" not in article["markdown"]


def test_save_article_writes_md_and_meta(tmp_path):
    article = web_clip.extract_article(WECHAT_HTML, "https://mp.weixin.qq.com/s/abc", "wechat")
    result = web_clip.save_article(
        tmp_path, "wechat-demo", "https://mp.weixin.qq.com/s/abc",
        "https://mp.weixin.qq.com/s/abc", article, {}, [], False,
    )

    assert result["status"] == "ok"
    md = (tmp_path / "wechat-demo.md").read_text(encoding="utf-8")
    assert md.startswith("# 夹具设计入门")
    assert "![定位示意](assets/wechat-demo/img-001.jpg)" not in md  # 图片未下载时保留远程 URL
    meta = json.loads((tmp_path / "assets" / "wechat-demo" / "meta.json").read_text(encoding="utf-8"))
    assert meta["platform"] == "wechat"
    assert meta["title"] == "夹具设计入门"


def test_save_article_refuses_existing_without_force(tmp_path):
    target = tmp_path / "demo.md"
    target.write_text("旧内容", encoding="utf-8")
    article = web_clip.extract_article(WECHAT_HTML, "https://mp.weixin.qq.com/s/abc", "wechat")

    result = web_clip.save_article(
        tmp_path, "demo", "https://mp.weixin.qq.com/s/abc",
        "https://mp.weixin.qq.com/s/abc", article, {}, [], False,
    )

    assert result["status"] == "exists"
    assert target.read_text(encoding="utf-8") == "旧内容"


def test_process_url_existing_md_does_not_download_images(tmp_path, monkeypatch):
    html = """<html><body><article><h1>示例文章</h1>
    <p>这是一段足够长的正文，用来确认 process_url 在已有同名文件时会提前返回。</p>
    <p>第二段继续补充内容，保证通用正文抽取可以通过长度阈值。</p>
    <img data-src="https://example.com/cover.png" alt="封面">
    </article></body></html>"""
    (tmp_path / "demo.md").write_text("old", encoding="utf-8")
    monkeypatch.setattr(web_clip, "http_get", lambda *a, **k: (b"", html, "https://example.com/post", "text/html"))
    monkeypatch.setattr(web_clip, "download_images", lambda *a, **k: (_ for _ in ()).throw(AssertionError("不应下载")))
    args = SimpleNamespace(
        platform="generic", timeout=20, cookie_file=None, insecure=False, ca_file=None,
        retries=2, respect_robots=False, no_images=False, max_images=30,
        dry_run=False, force=False, slug="demo", raw_dir=str(tmp_path),
    )

    result = web_clip.process_url("https://example.com/post", args)

    assert result["status"] == "exists"
    assert result["md_path"].endswith("demo.md")


def test_process_url_respect_robots_blocks(tmp_path, monkeypatch):
    def fake_get(url, *args, **kwargs):
        if url.endswith("/robots.txt"):
            return b"", "User-agent: *\nDisallow: /post", url, "text/plain"
        raise AssertionError("robots 拒绝后不应抓正文")

    monkeypatch.setattr(web_clip, "http_get", fake_get)
    args = SimpleNamespace(
        platform="generic", timeout=20, cookie_file=None, insecure=False, ca_file=None,
        retries=2, respect_robots=True, no_images=True, max_images=30,
        dry_run=False, force=False, slug="demo", raw_dir=str(tmp_path),
    )

    result = web_clip.process_url("https://example.com/post", args)

    assert result["status"] == "blocked"
    assert "robots" in result["message"]


def test_process_url_blocks_csdn_preview(tmp_path, monkeypatch):
    html = """<html><body><div id="content_views"><h1 class="title-article">预览</h1>
    <p>这是一段足够长但实际只有预览的正文，用来让正文长度超过最短阈值，同时尾部仍然保留阅读全文提示。</p><p>阅读全文</p></div></body></html>"""
    monkeypatch.setattr(web_clip, "http_get", lambda *a, **k: (b"", html, "https://blog.csdn.net/a/article/details/1", "text/html"))
    args = SimpleNamespace(
        platform="csdn", timeout=20, cookie_file=None, insecure=False, ca_file=None,
        retries=2, respect_robots=False, no_images=True, max_images=30,
        dry_run=False, force=False, slug="demo", raw_dir=str(tmp_path),
    )

    result = web_clip.process_url("https://blog.csdn.net/a/article/details/1", args)

    assert result["status"] == "blocked"
    assert "预览" in result["message"]
