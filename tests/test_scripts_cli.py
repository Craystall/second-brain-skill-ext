"""所有入口脚本的 CLI 冒烟测试：至少保证 help / 路由入口可运行。"""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"

HELP_SCRIPTS = [
    "lint.py",
    "graph_builder.py",
    "structure_extract.py",
    "content_layout.py",
    "formula_export.py",
    "domain_tool.py",
    "concept_tool.py",
    "block_tool.py",
    "web_clip.py",
]


def _run(*args):
    env = dict(os.environ, PYTHONUTF8="1")
    return subprocess.run(
        [sys.executable, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=str(ROOT),
    )


def test_all_script_help_interfaces():
    for name in HELP_SCRIPTS:
        proc = _run(str(SCRIPTS / name), "--help")
        assert proc.returncode == 0, f"{name}: {proc.stderr}"
        assert "usage:" in proc.stdout, f"{name}: {proc.stdout[:200]}"


def test_router_without_args_returns_help_json():
    proc = _run(str(SCRIPTS / "router.py"))
    assert proc.returncode == 0, proc.stderr

    result = json.loads(proc.stdout)
    assert result["status"] == "ok"
    assert result["subcommand"] == "help"


def test_router_unknown_subcommand_exits_2():
    proc = _run(str(SCRIPTS / "router.py"), "nonsense")
    assert proc.returncode == 2, proc.stderr

    result = json.loads(proc.stdout)
    assert result["status"] == "error"


def test_structure_extract_rejects_unsafe_source(tmp_path):
    proc = _run(str(SCRIPTS / "structure_extract.py"), "check",
                "--wiki-dir", str(tmp_path), "--source", "../../escape")
    assert proc.returncode == 2
    assert "安全 slug" in proc.stderr


def test_web_clip_robots_is_on_by_default():
    proc = _run(str(SCRIPTS / "web_clip.py"), "--help")
    assert proc.returncode == 0, proc.stderr
    assert "抓取前检查 robots.txt（默认开启）" in proc.stdout
    assert "--ignore-robots" in proc.stdout
