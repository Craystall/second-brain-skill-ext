#!/usr/bin/env python3
"""
Second Brain 内容块检索与关系查询（确定性，不经 LLM）。

块页的生成、审计、双向链接由 content_layout.py 统一负责；本工具只保留两个
无法由静态目录替代的只读能力：

  find     按形式 / 类型 / 页码 / 承载页检索块（回答「所有结构图在哪」）
  related  沿 graph.json 查块节点的类型化关系（回答「这张图和哪些公式互为前提」）

用法:
    python block_tool.py find  --wiki-dir <kb>/wiki [--source <slug>] [--form figure] [--kind structure] [--page 41] [--owner <page>]
    python block_tool.py related --wiki-dir <kb>/wiki --block-id <block_id> [--type prerequisite] [--json]

设计原则:
- sidecar 是块登记的唯一真相源；块页是 content_layout.py 的派生产物。
- 本工具不写任何文件，不做拆分计划，不维护链接，避免与 content_layout.py 形成第二套逻辑。
"""
from __future__ import annotations


import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import structure_extract as se  # noqa: E402  复用块收集与页码解析


FORM_DIR = {"text": "blocks/texts", "atom": "blocks/texts", "figure": "blocks/figures",
            "table": "blocks/tables", "formula": "blocks/formulas"}


def iter_sidecars(wiki_dir):
    exports = wiki_dir / "exports"
    if not exports.exists():
        return
    for jf in sorted(exports.glob("*.json")):
        if jf.name in {"graph.json", "formula-scripts.json"}:
            continue
        try:
            data = json.loads(jf.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        if isinstance(data, dict) and data.get("source"):
            yield jf, data


def cmd_find(args):
    wiki_dir = Path(args.wiki_dir).resolve()
    rows = []
    for jf, data in iter_sidecars(wiki_dir):
        if args.source and jf.stem != args.source:
            continue
        blocks, _ = se.collect_blocks(data)
        for bid, b in blocks.items():
            if args.form:
                allowed = {"text", "atom"} if args.form == "text" else {args.form}
                if b["form"] not in allowed:
                    continue
            if args.kind and b.get("kind") != args.kind:
                continue
            if args.owner and b["owner"] != args.owner:
                continue
            span = se.pdf_span(b["loc"])
            if args.page and (not span or not (span[0] <= args.page <= span[1])):
                continue
            rows.append({
                "block_id": bid, "form": b["form"], "kind": b.get("kind", ""),
                "no": b.get("no", ""), "title": b["title"], "owner": b["owner"],
                "page": (b["loc"] or {}).get("page", ""),
                "locator": (b["loc"] or {}).get("locator", ""),
                "has_block_page": (wiki_dir / FORM_DIR.get(b["form"], "") / (bid + ".md")).exists()
                if b["form"] in FORM_DIR else False,
            })
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return
    print("命中 %d 个块" % len(rows))
    for r in rows:
        print("- [%s] %s ｜ %s ｜ 承载页 %s ｜ %s%s" % (
            r["form"], r["no"] or r["title"], r["block_id"], r["owner"], r["page"],
            " ｜ 块页" if r["has_block_page"] else ""))


def cmd_related(args):
    """沿 graph.json 查一个块节点的类型化关系。"""
    wiki_dir = Path(args.wiki_dir).resolve()
    graph_path = wiki_dir / "exports" / "graph.json"
    if not graph_path.exists():
        print("未找到 graph.json：先跑 graph_builder.py --html", file=sys.stderr)
        return 2
    g = json.loads(graph_path.read_text(encoding="utf-8"))
    nodes = {n["id"]: n for n in g.get("nodes", [])}
    target = args.block_id
    if target not in nodes:
        print("graph 中没有节点: %s（块页应已作为页面节点入图；检查 block_id 或重建 graph.json）" % target,
              file=sys.stderr)
        return 1
    rows = []
    for e in g.get("edges", []):
        if target not in (e.get("from"), e.get("to")):
            continue
        if args.type and e.get("type") != args.type:
            continue
        outgoing = e["from"] == target
        other = e["to"] if outgoing else e["from"]
        n = nodes.get(other, {})
        rows.append({
            "direction": "out" if outgoing else "in",
            "type": e.get("type"),
            "other": other,
            "other_type": n.get("type", ""),
            "other_kind": n.get("kind", ""),
            "other_title": n.get("title", ""),
            "note": e.get("note", ""),
        })
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return
    print("%s ｜ %s" % (target, nodes[target].get("title", "")))
    print("关系 %d 条%s" % (len(rows), "（type=%s）" % args.type if args.type else ""))
    for r in rows:
        arrow = "→" if r["direction"] == "out" else "←"
        print("- %s %s ｜ %s ｜ %s%s%s" % (
            arrow, r["type"], r["other"],
            r["other_title"] or "",
            " [%s/%s]" % (r["other_type"], r["other_kind"]) if r["other_kind"] else "",
            " ｜ " + r["note"] if r["note"] else ""))


def main():
    parser = argparse.ArgumentParser(description="Second Brain 内容块检索与关系查询")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("find", help="检索块")
    p.add_argument("--wiki-dir", required=True)
    p.add_argument("--source", default="")
    p.add_argument("--form", default="")
    p.add_argument("--kind", default="")
    p.add_argument("--page", type=int, default=0)
    p.add_argument("--owner", default="")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_find)

    p = sub.add_parser("related", help="查块的类型化关系")
    p.add_argument("--wiki-dir", required=True)
    p.add_argument("--block-id", required=True)
    p.add_argument("--type", default="")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_related)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
