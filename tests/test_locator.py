"""无页码素材的定位降级：SCHEMA 允许「位置不可考」，但只对无页码素材开放。

这组测试锁住三件事，防止以后有人把例外改宽（放过有页码素材的偷懒）
或改窄（逼着无页码素材编造页码）：
1. is_unascertainable 只认显式标记；
2. pdf_span 对标记仍返回 None（不伪造页码区间）；
3. lint 端到端：无页码范围 → P2 提示；有页码范围 → 仍判 P1。
"""
import json
import subprocess
import sys
from pathlib import Path

import structure_extract as se

ROOT = Path(__file__).resolve().parents[1]
LINT = ROOT / "scripts" / "lint.py"

OWNER_PAGE = """---
title: 示例页
type: concept
created: '2026-01-01'
updated: '2026-01-01'
tags: [示例]
sources: [demo-source]
source_loc:
  section: 示例章
  page: {page}
---

# 示例页

## Related

（暂无）
"""

BLOCK_PAGE = """---
title: 示例图
type: block
block_id: demo__fig
block_form: figure
block_kind: structure
owner: demo
parent: demo
path: 示例页／示例图
level: 1
source_loc:
  section: 示例章
  page: {page}
---

# 示例图

## Related

- [[demo]]
"""

INDEX = """# 知识库索引

## 概念（concept）

- [示例页](concepts/demo.md) — 示例
"""


def _sidecar(page_range):
    return {
        "schema_version": "1.3",
        "ingest_meta": {"ingested_at": "2026-01-01", "kb_lang": "zh"},
        "source": {
            "slug": "demo-source",
            "title": "示例素材",
            "raw_file": "raw/demo.md",
            "page_range": page_range,
        },
        "pages": [{"id": "demo", "title": "示例页", "type": "concept",
                   "file": "concepts/demo.md", "level": 0, "path": ""}],
        "figures": [{
            "figure_id": "demo__fig",
            "title": "示例图",
            "owner_page": "demo",
            "source_loc": {"section": "示例章", "locator": "图 1", "page": "位置不可考（原文无页码）"},
        }],
    }


def _run_lint(tmp_path, page_range):
    wiki = tmp_path / "wiki"
    raw = tmp_path / "raw"
    (wiki / "concepts").mkdir(parents=True)
    (wiki / "blocks" / "figures").mkdir(parents=True)
    (wiki / "exports").mkdir(parents=True)
    raw.mkdir()
    (wiki / "concepts" / "demo.md").write_text(
        OWNER_PAGE.format(page="位置不可考（原文无页码）"), encoding="utf-8")
    (wiki / "blocks" / "figures" / "demo__fig.md").write_text(
        BLOCK_PAGE.format(page="位置不可考（原文无页码）"), encoding="utf-8")
    (wiki / "index.md").write_text(INDEX, encoding="utf-8")
    (wiki / "exports" / "demo-source.json").write_text(
        json.dumps(_sidecar(page_range), ensure_ascii=False), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(LINT), "--wiki-dir", str(wiki), "--raw-dir", str(raw), "--json"],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def _types(report):
    issues = report["issues"] if isinstance(report, dict) else report
    return [(i["level"], i["type"]) for i in issues]


def test_is_unascertainable_accepts_explicit_marks():
    for page in ("位置不可考（原文无页码）", "位置不可考", "无页码", "N/A", "no page number"):
        assert se.is_unascertainable({"page": page}) is True, page
    assert se.is_unascertainable({"page": "—", "locator": "位置不可考"}) is True


def test_is_unascertainable_rejects_real_pages():
    for loc in ({"page": "PDF p.41"}, {"page": "印刷 p.13 / PDF p.106"},
                {"page": ""}, {}, None, "PDF p.41"):
        assert se.is_unascertainable(loc) is False, loc


def test_pdf_span_does_not_fabricate():
    assert se.pdf_span({"page": "位置不可考（原文无页码）"}) is None
    assert se.pdf_span({"page": "PDF p.41"}) == (41, 41)


def test_lint_downgrades_when_source_has_no_pages(tmp_path):
    types = _types(_run_lint(tmp_path, {"print": "", "pdf": ""}))
    assert ("P1", "block_page_missing") not in types
    assert ("P2", "block_page_unascertainable") in types


def test_lint_still_fails_when_source_has_pages(tmp_path):
    types = _types(_run_lint(tmp_path, {"print": "p.1-20", "pdf": "p.5-24"}))
    assert ("P1", "block_page_missing") in types
    assert ("P2", "block_page_unascertainable") not in types
