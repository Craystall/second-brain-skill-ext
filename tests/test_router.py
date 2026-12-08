"""router.py 的四种 status 分支：ok / select / no_kb / error。"""
import json

import router


def _kb(root, name="演示库"):
    root.mkdir(parents=True, exist_ok=True)
    (root / "wiki").mkdir(exist_ok=True)
    (root / "raw").mkdir(exist_ok=True)
    return {"name": name, "path": str(root), "language": "zh", "created": "2026-01-01"}


def _registries(tmp_path, data, monkeypatch):
    path = tmp_path / "registries.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(router, "REGISTRIES_FILE", path)
    return path


def test_single_kb_returns_ok(tmp_path, monkeypatch):
    kb_root = tmp_path / "kb"
    _registries(tmp_path, {"default": "kb", "registries": {"kb": _kb(kb_root)}}, monkeypatch)

    result = router.route(["lint"])

    assert result["status"] == "ok"
    assert result["subcommand"] == "lint"
    assert result["kb"]["root"] == str(kb_root)
    assert result["kb"]["wiki"].endswith("wiki")
    assert result["schema"] == "SCHEMA.md"


def test_two_kbs_without_default_returns_select(tmp_path, monkeypatch):
    _registries(
        tmp_path,
        {
            "default": None,
            "registries": {
                "kb-a": _kb(tmp_path / "a", "库 A"),
                "kb-b": _kb(tmp_path / "b", "库 B"),
            },
        },
        monkeypatch,
    )

    result = router.route(["query", "测试问题"])

    assert result["status"] == "select"
    assert len(result["kb_list"]) == 2
    assert {item["id"] for item in result["kb_list"]} == {"kb-a", "kb-b"}


def test_missing_registries_returns_no_kb(tmp_path, monkeypatch):
    monkeypatch.setattr(router, "REGISTRIES_FILE", tmp_path / "not-exists.json")

    result = router.route(["ingest"])

    assert result["status"] == "no_kb"
    assert "init" in result["message"]


def test_missing_kb_path_returns_error(tmp_path, monkeypatch):
    _registries(
        tmp_path,
        {"default": "gone", "registries": {"gone": {"name": "已删除", "path": str(tmp_path / "gone"), "language": "zh"}}},
        monkeypatch,
    )

    result = router.route(["query", "任意问题"])

    assert result["status"] == "error"
    assert "不存在" in result["message"]


def test_clip_route_points_to_workflow(tmp_path, monkeypatch):
    kb_root = tmp_path / "kb"
    _registries(tmp_path, {"default": "kb", "registries": {"kb": _kb(kb_root)}}, monkeypatch)

    result = router.route(["clip", "https://mp.weixin.qq.com/s/demo"])

    assert result["status"] == "ok"
    assert result["workflow"] == "workflows/clip.md"
    assert result["schema"] is None
    assert result["args"] == "https://mp.weixin.qq.com/s/demo"


def test_invalid_registries_json_returns_error(tmp_path, monkeypatch):
    path = tmp_path / "registries.json"
    path.write_text("{not-json", encoding="utf-8")
    monkeypatch.setattr(router, "REGISTRIES_FILE", path)

    result = router.route(["lint"])

    assert result["status"] == "error"
    assert "registries.json" in result["message"]


def test_multiple_kbs_with_missing_default_path_returns_error(tmp_path, monkeypatch):
    _registries(
        tmp_path,
        {
            "default": "gone",
            "registries": {
                "gone": {"name": "已删除", "path": str(tmp_path / "gone"), "language": "zh"},
                "live": _kb(tmp_path / "live", "在用库"),
            },
        },
        monkeypatch,
    )

    result = router.route(["lint"])

    assert result["status"] == "error"
    assert "默认知识库路径不存在" in result["message"]
