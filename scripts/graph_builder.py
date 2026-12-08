#!/usr/bin/env python3
"""
Second Brain 关系图构建脚本（确定性，不经 LLM）。

扫描 wiki 页面 frontmatter 层级/关系字段、正文 [[wikilink]] 与 exports/*.json sidecar
关系边，生成 wiki/exports/graph.json（页面级节点 + 类型化边 + 层级树），可选导出
graph.html（层级树大纲 + SVG 关系图）。

用法:
    python graph_builder.py --wiki-dir /path/to/kb/wiki
    python graph_builder.py --wiki-dir ... --html       # 同时导出 graph.html 可视化
    python graph_builder.py --wiki-dir ... --backfill   # 回填 children 字段到 frontmatter
    python graph_builder.py --wiki-dir ... --atoms      # 额外纳入 atom 级节点（对象级关系可遍历）
    python graph_builder.py --wiki-dir ... --json       # 输出构建摘要 JSON

设计原则（见 SCHEMA.md「层级树与关系图」）:
- 只存正向边: parent → belongs_to；反向包含由 nodes[].children 派生，不落 contains 边。
- 同一 (from, to) 只保留一条最强边: parent > frontmatter relations > sidecar relations > wikilink。
- 图为单 JSON 文件，无图数据库依赖。默认页面级；`--atoms` 时同时纳入 atom 节点
  （scope=atom），使「哪些公式用到某参数」这类对象级查询可沿图遍历，而不是退化为全文搜索。
- 树只由页面节点构成：atom 节点不进 children、不作 roots、不参与 SVG 布局，仅供边遍历。
- 图是派生产物，可随时全量重建；指向不存在页面的边被丢弃并记入摘要 dangling。
"""

from __future__ import annotations

import argparse
import html as html_mod
import json
import re
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fmparse  # noqa: E402  共享 frontmatter 解析（PyYAML 缺失时自动降级）

from io_utils import write_text_lf  # noqa: E402

SPECIAL_PAGES = {"index.md", "log.md", "overview.md", "conventions.md"}
META_TARGETS = {Path(p).stem for p in SPECIAL_PAGES}
EXPLICIT_RELATION_TYPES = {
    "belongs_to", "references", "computed_by", "parallel",
    "example_of", "prerequisite", "applied_in", "covers", "uses",
}
EDGE_TYPES = EXPLICIT_RELATION_TYPES | {"wikilink"}
ORIGIN_PRIORITY = {"parent": 0, "frontmatter": 1, "sidecar": 2, "wikilink": 3}


# ---------- 读取 ----------

def parse_frontmatter(filepath: Path) -> tuple[dict | None, str]:
    return fmparse.parse_frontmatter(filepath)


def iter_pages(wiki_dir: Path) -> list[Path]:
    pages = []
    for f in wiki_dir.rglob("*.md"):
        rel_parts = f.relative_to(wiki_dir).parts
        if any(p.startswith(".") or p == "exports" for p in rel_parts[:-1]):
            continue
        if f.name in SPECIAL_PAGES:
            continue
        pages.append(f)
    return sorted(pages)


def extract_wikilinks(text: str) -> list[str]:
    return re.findall(r"\[\[([^\]|]+)(?:\|[^\]]+)?\]\]", text)


def load_sidecars(wiki_dir: Path) -> tuple[dict, list, list, list, list]:
    """返回 (atom_id→page_id 映射, sidecar 关系边, 解析失败文件, 原子元信息, 块元信息)。"""
    atom_map: dict[str, str] = {}
    relations: list[dict] = []
    bad: list[str] = []
    atoms: list[dict] = []
    blocks: list[dict] = []
    exports = wiki_dir / "exports"
    if not exports.exists():
        return atom_map, relations, bad, atoms, blocks
    for jf in sorted(exports.glob("*.json")):
        if jf.name in {"graph.json", "formula-scripts.json"}:
            continue
        try:
            data = json.loads(jf.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            bad.append(jf.name)
            continue
        if not isinstance(data, dict):
            bad.append(jf.name)
            continue
        for atom in data.get("atoms", []):
            if not isinstance(atom, dict):
                continue
            aid = atom.get("atom_id")
            page = atom.get("page", "")
            if aid and page:
                atom_map[aid] = Path(page).stem
                atoms.append({
                    "id": aid,
                    "title": atom.get("title") or aid,
                    "kind": atom.get("kind") or "atom",
                    "owner": Path(page).stem,
                })
        for form, coll, key in (("figure", "figures", "figure_id"),
                                ("table", "tables", "table_id")):
            for item in data.get(coll, []):
                bid = item.get(key)
                owner = item.get("owner_page") or item.get("owner")
                if not owner and bid and "__" in bid:
                    owner = bid.split("__", 1)[0]
                if not bid or not owner:
                    continue
                no = str(item.get("no") or "")
                title = item.get("title") or item.get("caption") or bid
                blocks.append({
                    "id": bid,
                    "form": form,
                    "kind": item.get("kind") or "",
                    "title": (no + " " + title).strip() if no else title,
                    "owner": owner,
                    "relations": [r for r in (item.get("relations") or []) if isinstance(r, dict)],
                })
        for rel in data.get("relations", []):
            if isinstance(rel, dict) and rel.get("from") and rel.get("to"):
                relations.append(rel)
    return atom_map, relations, bad, atoms, blocks


# ---------- 建树建图 ----------

def build(wiki_dir: Path, with_atoms: bool = False, with_blocks: bool = False) -> dict:
    pages = iter_pages(wiki_dir)
    nodes: dict[str, dict] = {}
    fm_map: dict[str, dict] = {}
    body_map: dict[str, str] = {}
    warnings: list[dict] = []

    for p in pages:
        pid = p.stem
        fm, body = parse_frontmatter(p)
        fm = fm or {}
        fm_map[pid] = fm
        body_map[pid] = p.read_text(encoding="utf-8")
        nodes[pid] = {
            "id": pid,
            "scope": "page",
            "file": str(p.relative_to(wiki_dir)).replace("\\", "/"),
            "title": fm.get("title", pid),
            "type": fm.get("type", "concept"),
            "parent": fm.get("parent") or None,
            "children": [],
            "domains": [d for d in (fm.get("domains") or []) if isinstance(d, str) and d],
            "path": fm.get("path") or "",
            "level": 0,
            "in_degree": 0,
            "out_degree": 0,
        }

    # ---- 树推导：children / roots / depth / path ----
    for pid, node in nodes.items():
        parent = node["parent"]
        if parent and parent not in nodes:
            warnings.append({"type": "dangling_parent", "id": pid, "detail": f"parent '{parent}' 不存在"})
            node["parent"] = None

    for pid, node in nodes.items():
        if node["parent"]:
            nodes[node["parent"]]["children"].append(pid)
    for node in nodes.values():
        node["children"].sort()

    cycles: list[list[str]] = []

    def chain(pid: str) -> list[str]:
        """返回从根到 pid 的 id 链；检测到环时记录并截断。"""
        seq, seen = [], set()
        cur = pid
        while cur and cur in nodes:
            if cur in seen:
                cyc = seq[seq.index(cur):] + [cur]
                if cyc not in cycles:
                    cycles.append(cyc)
                return seq
            seen.add(cur)
            seq.append(cur)
            cur = nodes[cur]["parent"]
        seq.reverse()
        return seq

    for pid, node in nodes.items():
        c = chain(pid)
        node["level"] = max(len(c) - 1, 0)
        if not node["path"]:
            node["path"] = "/".join(str(nodes[i]["title"]) for i in c)
        fm_level = fm_map[pid].get("level")
        if isinstance(fm_level, int) and fm_level != node["level"]:
            warnings.append({"type": "level_mismatch", "id": pid,
                             "detail": f"frontmatter level={fm_level}，树推导 level={node['level']}"})

    roots = sorted((pid for pid, n in nodes.items()
                    if not n["parent"] and n.get("scope") == "page"),
                   key=lambda x: (nodes[x]["type"] != "source", x))

    # ---- sidecar 读取（原子节点 + 原子级关系 + 块） ----
    atom_map, sidecar_rels, bad_sidecars, atom_infos, block_infos = load_sidecars(wiki_dir)
    for name in bad_sidecars:
        warnings.append({"type": "bad_sidecar", "id": name, "detail": "sidecar JSON 解析失败，已跳过"})

    page_node_count = len(nodes)
    atom_node_count = 0
    # figure/table 的 id 若同时登记为 atom，块节点优先，避免同一对象被建成 atom 又建成 block
    block_ids = {b["id"] for b in block_infos}
    if with_atoms:
        for info in atom_infos:
            aid, owner = info["id"], info["owner"]
            if aid in nodes or aid in block_ids or owner not in nodes:
                continue  # id 与页面/块冲突，或归属页面不在本库
            owner_node = nodes[owner]
            nodes[aid] = {
                "id": aid,
                "scope": "atom",
                "kind": info["kind"],
                "file": None,
                "title": info["title"],
                "type": "atom",
                "parent": None,
                "children": [],
                "path": owner_node["path"],
                "level": owner_node["level"],
                "owner": owner,
                "in_degree": 0,
                "out_degree": 0,
            }
            atom_node_count += 1

    block_node_count = 0
    if with_blocks:
        for info in block_infos:
            bid, owner = info["id"], info["owner"]
            if bid in nodes:
                # 块页已存在：页面节点即块节点，只补 form/owner 元信息
                nodes[bid]["block_form"] = info["form"]
                nodes[bid]["owner"] = owner
                continue
            if owner not in nodes:
                warnings.append({"type": "block_owner_missing", "id": bid,
                                 "detail": f"承载页 '{owner}' 不在本库，块节点未纳入"})
                continue
            owner_node = nodes[owner]
            nodes[bid] = {
                "id": bid,
                "scope": "block",
                "kind": info["kind"],
                "form": info["form"],
                "file": None,
                "title": info["title"],
                "type": "block",
                "parent": None,
                "children": [],
                "path": owner_node["path"],
                "level": owner_node["level"],
                "owner": owner,
                "in_degree": 0,
                "out_degree": 0,
            }
            block_node_count += 1

    # ---- 边收集（去重保最强） ----
    edges: dict[tuple[str, str], dict] = {}
    dangling: list[dict] = []

    def add_edge(src: str, dst: str, etype: str, origin: str, note: str = "") -> None:
        if src == dst:
            return
        if src not in nodes or dst not in nodes:
            dangling.append({"from": src, "to": dst, "type": etype, "origin": origin})
            return
        key = (src, dst)
        old = edges.get(key)
        if old is None or ORIGIN_PRIORITY[origin] < ORIGIN_PRIORITY[old["origin"]]:
            edges[key] = {"from": src, "to": dst, "type": etype, "origin": origin, "note": note}

    # 1) parent → belongs_to
    for pid, node in nodes.items():
        if node["parent"]:
            add_edge(pid, node["parent"], "belongs_to", "parent", "层级归属")

    # 2) frontmatter relations + 主题域挂载
    #    source 页的 domains = 素材覆盖哪些域 → covers
    #    其他页的 domains = 该页归属哪些域 → belongs_to（多值，故不能靠单值 parent 表达）
    domain_members: dict[str, set[str]] = defaultdict(set)
    for pid, fm in fm_map.items():
        ptype = str(fm.get("type") or "concept")
        for dom in (fm.get("domains") or []):
            if not (isinstance(dom, str) and dom):
                continue
            domain_members[dom].add(pid)
            if ptype == "source":
                add_edge(pid, dom, "covers", "frontmatter", "素材覆盖的主题域")
            else:
                add_edge(pid, dom, "belongs_to", "frontmatter", "主题域归属")
        rels = fm.get("relations") or []
        if not isinstance(rels, list):
            warnings.append({"type": "invalid_relations", "id": pid, "detail": "relations 不是列表"})
            continue
        for rel in rels:
            if not isinstance(rel, dict) or not rel.get("to"):
                warnings.append({"type": "invalid_relation", "id": pid, "detail": f"关系项缺 to: {rel}"})
                continue
            etype = rel.get("type") or "references"
            if etype not in EXPLICIT_RELATION_TYPES:
                warnings.append({"type": "invalid_relation_type", "id": pid,
                                 "detail": f"边类型 '{etype}' 不在枚举中，按 references 处理"})
                etype = "references"
            add_edge(pid, str(rel["to"]), etype, "frontmatter", str(rel.get("note", "")))

    # 2b) 块节点：块 → 承载页归属边 + 块级类型化关系（figures/tables.relations 的 dict 项）
    if with_blocks:
        for info in block_infos:
            bid, owner = info["id"], info["owner"]
            if bid not in nodes:
                continue
            if owner in nodes:
                add_edge(bid, owner, "belongs_to", "sidecar", "块归属承载页")
            for rel in info.get("relations") or []:
                target = str(rel.get("to") or "")
                if not target:
                    continue
                resolved = target if target in nodes else atom_map.get(target)
                if not resolved or resolved not in nodes:
                    warnings.append({"type": "block_relation_dangling", "id": bid,
                                     "detail": f"块关系目标 '{target}' 不在图中"})
                    continue
                etype = rel.get("type") or "references"
                if etype not in EXPLICIT_RELATION_TYPES:
                    warnings.append({"type": "block_relation_type", "id": bid,
                                     "detail": f"边类型 '{etype}' 不在枚举中，按 references 处理"})
                    etype = "references"
                add_edge(bid, resolved, etype, "sidecar", str(rel.get("note", "")))

    # 3) sidecar relations（未纳入 atom 节点时，原子端点折叠为所属页面）
    def to_page(endpoint: str) -> str:
        return endpoint if endpoint in nodes else atom_map.get(endpoint, endpoint)

    for rel in sidecar_rels:
        etype = rel.get("type") or "references"
        if etype not in EXPLICIT_RELATION_TYPES:
            etype = "references"
        add_edge(to_page(str(rel["from"])), to_page(str(rel["to"])), etype, "sidecar",
                 str(rel.get("relation", "")))

    # 4) 正文 wikilink 兜底（同向已有更强边则跳过；元页面不作图节点）
    #    域页的「## 成员」用 wikilink 列成员是为了 Obsidian 可点，语义边已由成员页的
    #    domains → belongs_to 表达（反方向），故此处跳过，避免同一对关系存两条冗余边。
    for pid, text in body_map.items():
        is_domain = str(fm_map.get(pid, {}).get("type") or "") == "domain"
        for target in extract_wikilinks(text):
            if target.startswith("raw/") or target in META_TARGETS:
                continue
            if is_domain and target in domain_members.get(pid, ()):
                continue
            add_edge(pid, target, "wikilink", "wikilink", "")

    edge_list = sorted(edges.values(), key=lambda e: (e["from"], e["to"]))
    for e in edge_list:
        nodes[e["from"]]["out_degree"] += 1
        nodes[e["to"]]["in_degree"] += 1

    orphans = sorted(pid for pid, n in nodes.items()
                     if n["in_degree"] == 0 and n.get("scope") not in ("atom", "block"))
    by_type: dict[str, int] = defaultdict(int)
    for e in edge_list:
        by_type[e["type"]] += 1
    domain_ids = [pid for pid, n in nodes.items() if n.get("type") == "domain"]

    graph = {
        "schema_version": "1.2",
        "built_at": date.today().isoformat(),
        "stats": {
            "nodes": page_node_count,
            "atom_nodes": atom_node_count,
            "block_nodes": block_node_count,
            "domains": len(domain_ids),
            "edges": len(edge_list),
            "edges_by_type": dict(sorted(by_type.items())),
            "roots": len(roots),
            "max_depth": max((n["level"] for n in nodes.values() if n.get("scope") == "page"), default=0),
            "orphans": len(orphans),
        },
        "roots": roots,
        "nodes": [nodes[pid] for pid in sorted(nodes)],
        "edges": edge_list,
    }
    summary = {
        "stats": graph["stats"],
        "roots": roots,
        "orphans": orphans,
        "dangling": dangling,
        "cycles": cycles,
        "warnings": warnings,
    }
    return {"graph": graph, "summary": summary, "nodes": nodes}


# ---------- children 回填 ----------

def backfill_children(wiki_dir: Path, nodes: dict) -> int:
    changed = 0
    for pid, node in nodes.items():
        if node.get("scope") == "atom" or not node.get("file"):
            continue  # 原子节点无独立文件，不进树
        p = wiki_dir / node["file"]
        text = p.read_text(encoding="utf-8")
        m = re.match(r"^---\n(.*?\n)---\n", text, re.DOTALL)
        if not m:
            continue
        fm_text = m.group(1)
        want = f"children: [{', '.join(node['children'])}]" if node["children"] else None
        existing = re.search(r"^children:.*$", fm_text, re.M)
        if want is None:
            if not existing:
                continue
            new_fm = re.sub(r"^children:.*\n?", "", fm_text, flags=re.M)
        elif existing:
            if existing.group(0).strip() == want:
                continue
            new_fm = fm_text[:existing.start()] + want + fm_text[existing.end():]
        else:
            new_fm = fm_text + want + "\n"
        write_text_lf(p, text[:m.start(1)] + new_fm + text[m.end(1):])
        changed += 1
    return changed


# ---------- HTML 导出 ----------

TYPE_COLORS = {"source": "#8b5cf6", "domain": "#e11d48", "entity": "#0ea5e9",
               "concept": "#10b981", "analysis": "#f59e0b", "block": "#475569",
               "outline": "#0d9488"}
EDGE_COLORS = {"belongs_to": "#94a3b8", "references": "#10b981", "computed_by": "#f59e0b",
               "parallel": "#0ea5e9", "example_of": "#a855f7", "prerequisite": "#e11d48",
               "applied_in": "#0891b2", "covers": "#be123c", "uses": "#7c3aed",
               "wikilink": "#cbd5e1"}


def esc(s) -> str:
    return html_mod.escape(str(s), quote=True)


def render_html(graph: dict) -> str:
    all_nodes = {n["id"]: n for n in graph["nodes"]}
    # 树与 SVG 只画页面节点；atom / 虚拟块节点仅在边清单中出现
    nodes = {pid: n for pid, n in all_nodes.items() if n.get("scope") not in ("atom", "block")}
    edges = graph["edges"]

    # 树大纲
    # 域页在树中显示其成员（成员的真实归属由 domains 字段表达，不是 children），
    # 否则域节点会渲染成空节点，看不出聚合了什么。
    members_of: dict[str, list[str]] = defaultdict(list)
    for n in nodes.values():
        for dom in (n.get("domains") or []):
            if isinstance(dom, str) and dom:
                members_of[dom].append(n["id"])

    def tree_li(pid: str) -> str:
        n = nodes[pid]
        kids = "".join(tree_li(c) for c in n["children"] if c in nodes)
        if n["type"] == "domain" and pid in members_of:
            extra = "".join(tree_li(m) for m in sorted(members_of[pid]) if m in nodes)
            kids += extra
        sub = f"<ul>{kids}</ul>" if kids else ""
        return f'<li><span class="tt" style="border-color:{TYPE_COLORS.get(n["type"], "#64748b")}">{esc(n["title"])}</span> <code>{esc(pid)}</code>{sub}</li>'

    tree_html = "".join(tree_li(r) for r in graph["roots"] if r in nodes)
    loose = [pid for pid, n in nodes.items() if not n["parent"] and pid not in graph["roots"]]
    if loose:
        tree_html += "".join(tree_li(p) for p in loose)

    # SVG：按层级分列布局；域层单独排在最后一列，避免 level-2 页面指向 level-0 域的长线横穿整图
    levels: dict[int, list[str]] = defaultdict(list)
    page_max_lv = max((n["level"] for n in nodes.values() if n["type"] != "domain"), default=0)
    for pid, n in nodes.items():
        lv = n["level"] if n["type"] != "domain" else page_max_lv + 1
        levels[lv].append(pid)
    for lv in levels:
        levels[lv].sort(key=lambda x: (nodes[x]["path"], x))
    max_rows = max((len(v) for v in levels.values()), default=1)
    col_w, row_h, nw, nh = 250, 46, 200, 30
    width = col_w * (max(levels.keys(), default=0) + 1) + 60
    height = row_h * max_rows + 60
    pos = {}
    for lv, ids in levels.items():
        for i, pid in enumerate(ids):
            pos[pid] = (30 + lv * col_w, 30 + i * row_h)

    svg_edges = []
    for e in edges:
        if e["from"] not in pos or e["to"] not in pos:
            continue  # 原子节点的边不画进页面级 SVG，仅列在边清单中
        x1, y1 = pos[e["from"]]
        x2, y2 = pos[e["to"]]
        color = EDGE_COLORS.get(e["type"], "#64748b")
        dash = ' stroke-dasharray="4 3"' if e["type"] in ("belongs_to", "wikilink") else ""
        svg_edges.append(
            f'<line x1="{x1 + nw / 2}" y1="{y1 + nh / 2}" x2="{x2 + nw / 2}" y2="{y2 + nh / 2}" '
            f'stroke="{color}" stroke-width="1.2"{dash} marker-end="url(#arr)" opacity="0.65">'
            f'<title>{esc(e["from"])} —{esc(e["type"])}→ {esc(e["to"])}</title></line>')
    svg_nodes = []
    for pid, (x, y) in pos.items():
        n = nodes[pid]
        color = TYPE_COLORS.get(n["type"], "#64748b")
        label = str(n["title"])
        short = label if len(label) <= 13 else label[:12] + "…"
        svg_nodes.append(
            f'<g><rect x="{x}" y="{y}" width="{nw}" height="{nh}" rx="6" fill="white" '
            f'stroke="{color}" stroke-width="1.6"><title>{esc(label)}（{esc(pid)}，level {n["level"]}，入度 {n["in_degree"]}）</title></rect>'
            f'<text x="{x + 8}" y="{y + 20}" font-size="12" fill="#0f172a">{esc(short)}</text></g>')

    legend = " ".join(
        f'<span style="color:{c}">● {esc(t)}</span>' for t, c in EDGE_COLORS.items())
    rows = "".join(
        f'<tr><td>{esc(e["from"])}</td><td>{esc(e["type"])}</td><td>{esc(e["to"])}</td>'
        f'<td>{esc(e["origin"])}</td><td>{esc(e["note"])}</td></tr>' for e in edges)
    stats = graph["stats"]
    return f"""<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<title>Wiki 层级树与关系图</title>
<style>
body {{ font-family: "Microsoft YaHei", system-ui, sans-serif; margin: 24px; color: #0f172a; }}
h1 {{ font-size: 20px; }} h2 {{ font-size: 16px; margin-top: 28px; }}
ul {{ line-height: 1.9; }} code {{ background: #f1f5f9; padding: 1px 5px; border-radius: 4px; font-size: 11px; }}
.tt {{ border-left: 4px solid; padding-left: 6px; }}
table {{ border-collapse: collapse; font-size: 12px; }}
td, th {{ border: 1px solid #e2e8f0; padding: 4px 8px; }}
.meta {{ color: #64748b; font-size: 12px; }}
.scroll {{ overflow-x: auto; border: 1px solid #e2e8f0; border-radius: 8px; }}
</style>
</head>
<body>
<h1>Wiki 层级树与关系图</h1>
<p class="meta">构建日期 {esc(graph["built_at"])} ｜ 页面节点 {stats["nodes"]} ｜ 原子节点 {stats.get("atom_nodes", 0)} ｜ 块节点 {stats.get("block_nodes", 0)} ｜ 主题域 {stats.get("domains", 0)} ｜ 边 {stats["edges"]} ｜ 树根 {stats["roots"]} ｜ 最大深度 {stats["max_depth"]} ｜ 孤岛 {stats["orphans"]}</p>
<h2>一、层级树（深度：域 → 章 → 节 → 子题）</h2>
<ul>{tree_html}</ul>
<h2>二、关系图（广度：按树深度分列，虚线为归属/弱引用）</h2>
<p>{legend}</p>
<div class="scroll">
<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img" aria-label="wiki 页面关系图">
<defs><marker id="arr" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto">
<path d="M0,0 L7,3 L0,6 Z" fill="#64748b"/></marker></defs>
{''.join(svg_edges)}
{''.join(svg_nodes)}
</svg>
</div>
<h2>三、关系边清单</h2>
<table><thead><tr><th>from</th><th>type</th><th>to</th><th>origin</th><th>note</th></tr></thead>
<tbody>{rows}</tbody></table>
</body>
</html>
"""


# ---------- main ----------

def main():
    parser = argparse.ArgumentParser(description="Second Brain 关系图构建")
    parser.add_argument("--wiki-dir", required=True, help="wiki 目录的绝对路径")
    parser.add_argument("--out", help="graph.json 输出路径（默认 <wiki>/exports/graph.json）")
    parser.add_argument("--html", action="store_true", help="同时导出 graph.html 可视化")
    parser.add_argument("--backfill", action="store_true", help="回填 children 字段到页面 frontmatter")
    parser.add_argument("--atoms", action="store_true", help="纳入 atom 级节点（对象级关系可遍历；atom 已物化为页面时不新增节点）")
    parser.add_argument("--blocks", action="store_true", help="纳入 figure/table 块节点（块页优先，未拆页的建虚拟节点）")
    parser.add_argument("--json", action="store_true", dest="output_json", help="输出构建摘要 JSON")
    args = parser.parse_args()

    wiki_dir = Path(args.wiki_dir).resolve()
    if not wiki_dir.exists():
        print(f"错误: wiki 目录不存在: {wiki_dir}", file=sys.stderr)
        sys.exit(2)

    result = build(wiki_dir, with_atoms=args.atoms, with_blocks=args.blocks)
    graph, summary, nodes = result["graph"], result["summary"], result["nodes"]

    # 回填先于图落盘，保证 graph.json 的 mtime 不早于被回填页面
    if args.backfill:
        summary["backfilled_pages"] = backfill_children(wiki_dir, nodes)

    out = Path(args.out).resolve() if args.out else wiki_dir / "exports" / "graph.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    write_text_lf(out, json.dumps(graph, ensure_ascii=False, indent=2) + "\n")
    summary["graph_file"] = str(out)

    if args.html:
        html_path = out.with_name("graph.html")
        write_text_lf(html_path, render_html(graph))
        summary["html_file"] = str(html_path)

    exit_code = 1 if (summary["cycles"] or summary["dangling"]) else 0

    if args.output_json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        sys.exit(exit_code)

    s = summary["stats"]
    print(f"关系图构建完成 — {wiki_dir}")
    print(f"  页面节点 {s['nodes']} ｜ 原子节点 {s.get('atom_nodes', 0)} ｜ 块节点 {s.get('block_nodes', 0)} ｜ 边 {s['edges']} {s['edges_by_type']}")
    print(f"  树根 {s['roots']} ｜ 最大深度 {s['max_depth']} ｜ 孤岛 {s['orphans']} ｜ 主题域 {s.get('domains', 0)}")
    print(f"  graph.json → {out}")
    if args.html:
        print(f"  graph.html → {summary['html_file']}")
    if args.backfill:
        print(f"  children 回填: {summary['backfilled_pages']} 个页面")
    for key in ("dangling", "cycles", "warnings"):
        items = summary[key]
        if items:
            print(f"  ⚠️ {key}: {len(items)} 项")
            for it in items[:10]:
                print(f"    {it}")
    if summary["cycles"] or summary["dangling"]:
        sys.exit(1)


if __name__ == "__main__":
    main()