"""写路径脚本的最小功能回归：concept / content / domain / formula / block。"""
import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path

import fmparse

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


def _run(name, *args):
    env = dict(os.environ, PYTHONUTF8="1")
    return subprocess.run(
        [sys.executable, str(SCRIPTS / name), *map(str, args)],
        capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(ROOT),
    )


def _write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _concept_page() -> str:
    return """---
title: 示例概念
type: concept
created: '2026-01-01'
updated: '2026-01-01'
tags: [示例]
sources: [demo]
source_loc:
  section: 示例
  page: p.1
path: 示例
level: 1
---

# 示例概念

这是摘要段，必须保留。

## 出处定位

- 章节：示例

## 详细内容

这段应在 concept_tool apply 后被删掉。

## Related

CONTENT-BLOCKS:BEGIN

[[demo__fig1]]

CONTENT-BLOCKS:END
"""


def test_concept_tool_apply_rewrites_and_keeps_lf(tmp_path):
    wiki = tmp_path / "kb" / "wiki"
    page = wiki / "concepts" / "demo.md"
    _write(page, _concept_page())

    proc = _run("concept_tool.py", "apply", "--wiki-dir", wiki, "--write")

    assert proc.returncode == 0, proc.stderr
    text = page.read_text(encoding="utf-8")
    assert "这是摘要段" in text
    assert "详细内容" not in text
    assert "本页是概念摘要" in text
    assert b"\r\n" not in page.read_bytes()
    fm, _ = fmparse.parse_frontmatter(page)
    assert fm["updated"] == date.today().isoformat()


def test_content_layout_build_writes_figure_page(tmp_path):
    wiki = tmp_path / "kb" / "wiki"
    _write(wiki / "concepts" / "demo.md", _concept_page())
    _write(
        wiki / "exports" / "demo.json",
        json.dumps({
            "source": {"slug": "demo", "title": "示例", "raw_file": "raw/demo.pdf"},
            "figures": [{
                "figure_id": "demo__fig1", "no": "图1-1", "title": "示例结构",
                "kind": "structure", "owner_page": "demo",
                "source_loc": {"section": "示例", "page": "p.1"},
            }],
            "tables": [], "formulas": [], "atoms": [],
        }, ensure_ascii=False),
    )

    proc = _run("content_layout.py", "build", "--wiki-dir", wiki, "--source", "demo", "--write")

    assert proc.returncode == 0, proc.stderr
    block = wiki / "blocks" / "figures" / "demo__fig1.md"
    assert block.exists()
    text = block.read_text(encoding="utf-8")
    assert "created: '" in text
    assert b"\r\n" not in block.read_bytes()


def test_domain_tool_apply_writes_domain_and_member(tmp_path):
    wiki = tmp_path / "kb" / "wiki"
    _write(wiki / "concepts" / "demo.md", _concept_page())
    plan = tmp_path / "domain-plan.json"
    _write(
        plan,
        json.dumps({
            "domains": [{"id": "demo-domain", "title": "示例域", "aliases": [],
                         "tags": ["示例"], "scope": "示例范围"}],
            "assignments": {"demo": ["demo-domain"]},
            "source_domains": {},
        }, ensure_ascii=False),
    )

    proc = _run("domain_tool.py", "apply", "--wiki-dir", wiki, "--plan", plan, "--write")

    assert proc.returncode == 0, proc.stderr
    domain = wiki / "domains" / "demo-domain.md"
    assert domain.exists()
    assert b"\r\n" not in domain.read_bytes()
    fm, _ = fmparse.parse_frontmatter(domain)
    assert fm["created"] == date.today().isoformat()
    assert "[[demo]]" in domain.read_text(encoding="utf-8")


def test_formula_export_writes_script_and_registry(tmp_path):
    wiki = tmp_path / "kb" / "wiki"
    page = wiki / "blocks" / "formulas" / "demo__formula.md"
    _write(page, """---
title: 加法公式
type: block
created: '2026-01-01'
updated: '2026-01-01'
tags: [示例]
sources: [demo]
---

## 内容

### 加法公式（atom: formula）

**原式**：a + b
**出处**：示例

```python
def add(a: float, b: float) -> float:
    \"\"\"加法。

    :param a: 第一个参数
    :param b: 第二个参数
    \"\"\"
    return a + b
```
""")

    out = tmp_path / "tools"
    proc = _run("formula_export.py", "--wiki-dir", wiki, "--out", out)

    assert proc.returncode == 0, proc.stderr
    script = out / "add.py"
    assert script.exists()
    assert b"\r\n" not in script.read_bytes()
    assert (wiki / "exports" / "formula-scripts.json").exists()


def test_block_tool_find_and_related(tmp_path):
    wiki = tmp_path / "kb" / "wiki"
    _write(
        wiki / "exports" / "demo.json",
        json.dumps({
            "source": {"slug": "demo", "title": "示例", "raw_file": "raw/demo.pdf"},
            "figures": [{
                "figure_id": "demo__fig1", "no": "图1-1", "title": "示例结构",
                "kind": "structure", "owner_page": "demo",
                "source_loc": {"section": "示例", "page": "p.1"},
            }],
            "tables": [], "formulas": [], "atoms": [],
        }, ensure_ascii=False),
    )
    _write(
        wiki / "exports" / "graph.json",
        json.dumps({
            "nodes": [
                {"id": "demo__fig1", "type": "block", "title": "示例结构"},
                {"id": "demo__formula", "type": "block", "title": "加法公式"},
            ],
            "edges": [{"from": "demo__fig1", "to": "demo__formula", "type": "prerequisite"}],
        }, ensure_ascii=False),
    )

    find = _run("block_tool.py", "find", "--wiki-dir", wiki, "--form", "figure", "--json")
    assert find.returncode == 0, find.stderr
    assert json.loads(find.stdout)[0]["block_id"] == "demo__fig1"

    related = _run("block_tool.py", "related", "--wiki-dir", wiki,
                   "--block-id", "demo__fig1", "--json")
    assert related.returncode == 0, related.stderr
    assert json.loads(related.stdout)[0]["type"] == "prerequisite"


def test_content_layout_rejects_path_traversal_block_id(tmp_path):
    wiki = tmp_path / "kb" / "wiki"
    _write(wiki / "concepts" / "demo.md", _concept_page())
    _write(
        wiki / "exports" / "demo.json",
        json.dumps({
            "source": {"slug": "demo", "raw_file": "raw/demo.pdf"},
            "figures": [{
                "figure_id": "..\\..\\..\\pwn",
                "no": "图1",
                "title": "恶意 ID",
                "owner_page": "demo",
                "source_loc": {"page": "p.1"},
            }],
            "tables": [], "formulas": [], "atoms": [],
        }, ensure_ascii=False),
    )

    proc = _run("content_layout.py", "build", "--wiki-dir", wiki, "--source", "demo", "--write")

    assert proc.returncode == 2, proc.stderr
    assert "非法字符" in proc.stderr
    assert not (tmp_path / "kb" / "pwn.md").exists()
