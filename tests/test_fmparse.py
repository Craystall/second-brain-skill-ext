"""fmparse 的两条解析路径：PyYAML 后端与内置降级后端。"""
import pytest

import fmparse

FM_TEXT = """title: 示例页
type: concept
created: '2026-01-01'
updated: '2026-01-01'
tags: [示例, 测试]
aliases:
- 别名一
- 别名二
source_loc:
  section: 第一章
  page: 印刷 p.1 / PDF p.10
domains: [demo-domain]
level: 2
"""

EXPECTED = {
    "title": "示例页",
    "type": "concept",
    "created": "2026-01-01",
    "updated": "2026-01-01",
    "tags": ["示例", "测试"],
    "aliases": ["别名一", "别名二"],
    "source_loc": {"section": "第一章", "page": "印刷 p.1 / PDF p.10"},
    "domains": ["demo-domain"],
    "level": 2,
}


def test_fallback_backend_parses_schema_subset():
    data = fmparse._fallback_load(FM_TEXT)
    assert data == EXPECTED


def test_force_fallback_even_when_pyyaml_installed(monkeypatch):
    """模拟未安装 PyYAML：门禁不能在缺库时失效。"""
    monkeypatch.setattr(fmparse, "FORCE_FALLBACK", True)
    data = fmparse.load_frontmatter_text(FM_TEXT)
    assert data == EXPECTED
    assert fmparse.backend() == "fallback"


def test_pyyaml_backend_when_available(monkeypatch):
    if not fmparse.YAML_AVAILABLE:
        pytest.skip("当前环境未安装 PyYAML，降级路径已由其他用例覆盖")
    monkeypatch.setattr(fmparse, "FORCE_FALLBACK", False)
    data = fmparse.load_frontmatter_text(FM_TEXT)
    assert data == EXPECTED
    assert fmparse.backend() == "pyyaml"


def test_split_frontmatter_returns_body():
    text = "---\n" + FM_TEXT + "---\n\n# 标题\n\n正文\n"
    parts = fmparse.split_frontmatter(text)
    assert parts is not None
    fm_text, body = parts
    assert fm_text.strip() == FM_TEXT.strip()
    assert body.strip() == "# 标题\n\n正文"


def test_non_dict_pyyaml_result_falls_back():
    # PyYAML 会把这种写法解析成标量字符串而不是 mapping；不能因此判成“无 frontmatter”
    assert fmparse.load_frontmatter_text("tags:[a,b]") == {"tags": ["a", "b"]}


def test_pyyaml_and_fallback_normalize_dates_to_strings():
    fm = "created: 2026-12-08\nupdated: '2026-12-08'\n"
    assert fmparse.load_frontmatter_text(fm) == {"created": "2026-12-08", "updated": "2026-12-08"}


@pytest.mark.parametrize(
    "fm, expected",
    [
        ("reviewed: no", {"reviewed": False}),
        ("reviewed: yes", {"reviewed": True}),
        ("a: 010", {"a": 8}),
        ('"my key": 1', {"my key": 1}),
        ('"a\\"b": 1', {'a"b': 1}),
        ("a: 1  # comment", {"a": 1}),
    ],
)
def test_fallback_matches_pyyaml_on_schema_edges(fm, expected):
    assert fmparse.load_frontmatter_text(fm) == expected
    assert fmparse._fallback_load(fm) == expected
