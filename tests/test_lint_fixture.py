"""端到端 lint：最小 fixture 库必须检出 P0，且输出路径跨平台统一为 /。"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINT = ROOT / "scripts" / "lint.py"

PAGE = """---
title: 示例页
type: concept
created: '2026-01-01'
updated: '2026-01-01'
tags: [示例]
sources: [demo-source]
source_loc:
  section: 示例章
  page: 印刷 p.1 / PDF p.10
---

# 示例页

## 出处定位

- 章节：示例章

## Related

（暂无）
"""

INDEX = """# 知识库索引

## 概念（concept）

（暂无）
"""


def _build_fixture(tmp_path):
    wiki = tmp_path / "wiki"
    raw = tmp_path / "raw"
    (wiki / "concepts").mkdir(parents=True)
    raw.mkdir()
    (wiki / "concepts" / "demo.md").write_text(PAGE, encoding="utf-8")
    (wiki / "index.md").write_text(INDEX, encoding="utf-8")
    return wiki, raw


def _run_lint(wiki, raw):
    proc = subprocess.run(
        [sys.executable, str(LINT), "--wiki-dir", str(wiki), "--raw-dir", str(raw), "--json"],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_minimal_fixture_reports_p0_index_missing(tmp_path):
    wiki, raw = _build_fixture(tmp_path)
    issues = _run_lint(wiki, raw)

    assert any(i["level"] == "P0" and i["type"] == "index_missing" for i in issues)
    target = next(i for i in issues if i["type"] == "index_missing")
    assert "concepts/demo.md" in target["detail"]


def test_lint_file_paths_use_forward_slashes(tmp_path):
    """Windows 输出反斜杠、Linux 输出斜杠会造成链接比对假阳性，这里锁死 /。"""
    wiki, raw = _build_fixture(tmp_path)
    issues = _run_lint(wiki, raw)

    assert issues
    for issue in issues:
        assert "\\" not in issue["file"], issue


def test_duplicate_page_id_is_p0(tmp_path):
    wiki, raw = _build_fixture(tmp_path)
    (wiki / "entities").mkdir(parents=True)
    (wiki / "entities" / "demo.md").write_text(PAGE, encoding="utf-8")

    issues = _run_lint(wiki, raw)

    assert any(i["level"] == "P0" and i["type"] == "duplicate_page_id" for i in issues)


def test_missing_image_asset_is_p1(tmp_path):
    wiki, raw = _build_fixture(tmp_path)
    page = wiki / "concepts" / "demo.md"
    page.write_text(PAGE + "\n![图](../../raw/assets/missing.png)\n", encoding="utf-8")

    issues = _run_lint(wiki, raw)

    assert any(i["level"] == "P1" and i["type"] == "missing_image_asset" for i in issues)


def test_forbidden_frontmatter_syntax_is_p1(tmp_path):
    wiki, raw = _build_fixture(tmp_path)
    page = wiki / "concepts" / "demo.md"
    bad = PAGE.replace(
        "tags: [示例]",
        "tags: [示例]\ndescription: |\n  第一行\n  第二行\nno: 1",
    )
    page.write_text(bad, encoding="utf-8")

    issues = _run_lint(wiki, raw)

    forbidden = [i for i in issues if i["type"] == "unsupported_frontmatter_syntax"]
    assert len(forbidden) >= 2
    assert all(i["level"] == "P1" for i in forbidden)
