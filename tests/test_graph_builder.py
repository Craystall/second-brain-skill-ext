"""graph_builder 最小快门：页面 → graph.json + graph.html。"""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "graph_builder.py"

PAGE = """---
title: 示例概念
type: concept
created: '2026-01-01'
updated: '2026-01-01'
tags: [示例]
sources: [demo]
source_loc:
  section: 示例
  page: p.1
---
# 示例概念

## 出处定位

- 示例

## Related

（暂无）
"""


def test_graph_builder_writes_graph(tmp_path):
    wiki = tmp_path / "wiki"
    (wiki / "concepts").mkdir(parents=True)
    (wiki / "concepts" / "demo.md").write_text(PAGE, encoding="utf-8")
    env = dict(os.environ, PYTHONUTF8="1")

    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--wiki-dir", str(wiki), "--html", "--json"],
        capture_output=True, text=True, encoding="utf-8", env=env,
    )

    assert proc.returncode == 0, proc.stderr
    summary = json.loads(proc.stdout)
    assert summary["stats"]["nodes"] == 1
    assert (wiki / "exports" / "graph.json").exists()
    assert (wiki / "exports" / "graph.html").exists()
    assert b"\r\n" not in (wiki / "exports" / "graph.json").read_bytes()
    assert b"\r\n" not in (wiki / "exports" / "graph.html").read_bytes()
