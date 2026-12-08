#!/usr/bin/env python3
"""
Second Brain 物理分类布局（v1.4）。

把文本 / 图 / 表 / 公式分别落到四个目录，一物一页，并维护双向链接：

    wiki/blocks/texts/<block_id>.md
    wiki/blocks/figures/<block_id>.md
    wiki/blocks/tables/<block_id>.md
    wiki/blocks/formulas/<block_id>.md

设计要点：
- sidecar 仍是真相源；本工具只做「物化」：把每条块登记渲染成独立 Markdown 页。
- 每个块页 Related 链接回承载页；承载页 Related 反向列出它全部块页（按形式分组）。
- 块与块之间的类型化边（来自 graph.json）在两端都写链接，满足“相互链接”。
- 不改写正文语义，不猜测关系；缺字段的块跳过并报告。

用法:
    python content_layout.py plan  --wiki-dir <kb>/wiki [--source <slug>]
    python content_layout.py build --wiki-dir <kb>/wiki [--source <slug>] [--write]
    python content_layout.py audit --wiki-dir <kb>/wiki [--source <slug>] [--json]
"""
from __future__ import annotations


import argparse
import html
import json
import re
import shutil
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fmparse  # noqa: E402

from io_utils import write_text_lf  # noqa: E402

FORM_DIR = {
    "text": "blocks/texts",
    "figure": "blocks/figures",
    "table": "blocks/tables",
    "formula": "blocks/formulas",
}
FORM_LABEL = {"text": "文本", "figure": "图", "table": "表", "formula": "公式"}

# 块 ID 会直接参与文件名；只允许单段 slug，禁止 /、\、..、盘符和空白。
BLOCK_ID_RE = re.compile(r"^[A-Za-z0-9_\-\u4e00-\u9fff]+(?:[.][A-Za-z0-9_\-\u4e00-\u9fff]+)*$")


def invalid_block_ids(items) -> list[str]:
    """返回会逃出 wiki/blocks/<form>/ 的块 ID。"""
    bad = []
    for bid in items:
        if not BLOCK_ID_RE.fullmatch(bid) or bid in (".", ".."):
            bad.append(bid)
    return bad
TAGS = {"text": "文本", "figure": "图", "table": "表", "formula": "公式"}
MARK_BEGIN = "<!-- CONTENT-BLOCKS:BEGIN -->"
MARK_END = "<!-- CONTENT-BLOCKS:END -->"


def q(value):
    """YAML 双引号字符串（JSON 转义在 YAML 中合法）。"""
    return json.dumps("" if value is None else str(value), ensure_ascii=False)


def load_sidecar(wiki_dir: Path, source: str):
    exports = wiki_dir / "exports"
    for jf in sorted(exports.glob("*.json")):
        if jf.name in ("graph.json", "formula-scripts.json"):
            continue
        try:
            data = json.loads(jf.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        if not isinstance(data, dict) or "atoms" not in data:
            continue
        slug = (data.get("source") or {}).get("slug") or jf.stem
        if source and slug != source and jf.stem != source:
            continue
        return slug, data
    return None, None


def owner_of_atom(atom):
    page = atom.get("page") or ""
    if page.endswith(".md"):
        page = page[:-3]
    return Path(page).name if page else (atom.get("atom_id") or "").split("__", 1)[0]


def build_items(data):
    figures = {f.get("figure_id"): f for f in data.get("figures", []) if f.get("figure_id")}
    tables = {t.get("table_id"): t for t in data.get("tables", []) if t.get("table_id")}
    formulas = {f.get("formula_id"): f for f in data.get("formulas", []) if f.get("formula_id")}
    reserved = set(figures) | set(tables) | set(formulas)

    items = {}
    for bid, f in figures.items():
        items[bid] = {
            "id": bid, "form": "figure", "kind": f.get("kind") or "figure",
            "title": ("%s %s" % (f.get("no", ""), f.get("title", ""))).strip() or bid,
            "owner": f.get("owner_page") or bid.split("__", 1)[0],
            "loc": f.get("source_loc") or {}, "raw": f,
            "no": f.get("no", ""), "aliases": [f.get("no", ""), f.get("title", "")],
        }
    for bid, t in tables.items():
        items[bid] = {
            "id": bid, "form": "table", "kind": "table",
            "title": t.get("caption") or bid,
            "owner": t.get("owner_page") or bid.split("__", 1)[0],
            "loc": t.get("source_loc") or {}, "raw": t,
            "no": (t.get("caption") or "").split(" ")[0] if t.get("caption") else "",
            "aliases": [t.get("caption", "")],
        }
    for bid, f in formulas.items():
        items[bid] = {
            "id": bid, "form": "formula", "kind": "formula",
            "title": f.get("name") or bid,
            "owner": f.get("owner_page") or bid.split("__", 1)[0],
            "loc": f.get("source_loc") or {}, "raw": f,
            "no": "", "aliases": [f.get("name", "")],
        }
    for atom in data.get("atoms", []):
        aid = atom.get("atom_id")
        if not aid or aid in reserved:
            continue
        items[aid] = {
            "id": aid, "form": "text", "kind": atom.get("kind") or "definition",
            "title": atom.get("title") or aid,
            "owner": owner_of_atom(atom),
            "loc": atom.get("source_loc") or {}, "raw": atom,
            "no": "", "aliases": [atom.get("title", "")],
        }
    return items


def block_edges(wiki_dir: Path, items):
    """从 graph.json 取块↔块类型化边；两端都写，保证双向。"""
    path = wiki_dir / "exports" / "graph.json"
    rels = defaultdict(list)
    if not path.exists():
        return rels
    try:
        graph = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return rels
    seen = set()
    for e in graph.get("edges", []):
        a, b, t = e.get("from"), e.get("to"), e.get("type")
        if a not in items or b not in items or a == b:
            continue
        key = tuple(sorted([a, b])) + (t, e.get("note", ""))
        if key in seen:
            continue
        seen.add(key)
        rels[a].append({"other": b, "type": t, "note": e.get("note", ""), "dir": "out"})
        rels[b].append({"other": a, "type": t, "note": e.get("note", ""), "dir": "in"})
    return rels


def case_collisions(items):
    """Windows/macOS 默认大小写不敏感：同一 ID 只差大小写会互相覆盖。"""
    groups = defaultdict(list)
    for bid in items:
        groups[bid.lower()].append(bid)
    return {k: v for k, v in groups.items() if len(v) > 1}


def render_table(t):
    if t.get("html"):
        return t["html"]
    headers = t.get("headers") or []
    rows = t.get("rows") or []
    if not headers and not rows:
        return "（未抽取表格结构）"
    out = ["<table>"]
    if headers:
        out.append("<thead><tr>" + "".join("<th>%s</th>" % html.escape(str(h)) for h in headers) + "</tr></thead>")
    out.append("<tbody>")
    for row in rows:
        out.append("<tr>" + "".join("<td>%s</td>" % html.escape(str(c)) for c in row) + "</tr>")
    out.append("</tbody></table>")
    return "\n".join(out)


def render_formula(f):
    lines = []
    if f.get("latex"):
        lines += ["\\[", f["latex"], "\\]", ""]
    if f.get("scope"):
        lines += ["**适用范围**：%s" % f["scope"], ""]
    symbols = f.get("symbols") or []
    if symbols:
        lines += ["**符号与单位**", "", "| 符号 | 含义 | 单位 | 角色 |", "|---|---|---|---|"]
        for s in symbols:
            lines.append("| %s | %s | %s | %s |" % (
                s.get("symbol", ""), s.get("meaning", ""), s.get("unit", ""), s.get("role", "")))
        lines.append("")
    code = (f.get("python") or {}).get("code")
    if code:
        lines += ["**可计算实现**", "", "```python", code.rstrip(), "```"]
    return "\n".join(lines).strip()


def render_text(atom):
    lines = []
    if atom.get("definition"):
        lines += ["> %s" % atom["definition"].strip(), ""]
    if atom.get("body"):
        lines += [atom["body"].strip(), ""]
    for key, label in (("symbols", "符号"), ("conditions", "适用条件"), ("factors", "影响因素")):
        vals = atom.get(key) or []
        if vals:
            lines.append("**%s**" % label)
            for v in vals:
                if isinstance(v, dict):
                    text = v.get("meaning") or v.get("name") or json.dumps(v, ensure_ascii=False)
                else:
                    text = str(v)
                lines.append("- %s" % text)
            lines.append("")
    return "\n".join(lines).strip() or "（正文未抽取）"


def render_content(item):
    raw, form = item["raw"], item["form"]
    if form == "figure":
        return raw.get("html") or "（未抽取图示结构）"
    if form == "table":
        return render_table(raw)
    if form == "formula":
        return render_formula(raw)
    return render_text(raw)


def render_assoc(item):
    raw, form = item["raw"], item["form"]
    lines = []
    if form in ("figure", "table"):
        for rel in raw.get("relations") or []:
            if isinstance(rel, dict):
                tgt = rel.get("to")
                note = rel.get("note") or rel.get("relation") or ""
                t = rel.get("type") or "references"
                if tgt:
                    lines.append("- [[%s]] — %s%s" % (tgt, t, ("：" + note) if note else ""))
                elif note:
                    lines.append("- %s" % note)
            elif rel:
                lines.append("- %s" % rel)
    elif form == "text":
        for rel in raw.get("relations") or []:
            tgt = rel.get("target") or rel.get("to")
            t = rel.get("type") or "references"
            note = rel.get("relation") or rel.get("note") or ""
            if tgt:
                lines.append("- [[%s]] — %s%s" % (tgt, t, ("：" + note) if note else ""))
    return "\n".join(lines) or "（暂无类型化关联）"


def render_page(item, rels):
    form, raw, loc = item["form"], item["raw"], item["loc"]
    label = FORM_LABEL[form]
    title = item["title"]
    owner = item["owner"]
    source = (raw.get("_source_file") or "")
    aliases = [a for a in item.get("aliases") or [] if a]
    tags = ["块", TAGS[form], item["kind"]]
    owner_path = item.get("_owner_path") or ""
    owner_level = item.get("_owner_level")
    path_title = title.replace("/", "／")  # 标题里的斜杠不能变成路径层级
    page_path = ("%s/%s" % (owner_path, path_title)) if owner_path else ("%s/%s" % (loc.get("section") or owner, path_title))
    level = (owner_level + 1) if isinstance(owner_level, int) else len(page_path.split("/"))

    fm = [
        "---",
        "title: %s" % q(title),
        "aliases: %s" % json.dumps(aliases, ensure_ascii=False),
        "type: block",
        "block_id: %s" % q(item["id"]),
        "block_form: %s" % form,
        "block_kind: %s" % q(item["kind"]),
        "owner: %s" % q(owner),
        "created: '%s'" % date.today().isoformat(),
        "updated: '%s'" % date.today().isoformat(),
        "tags: %s" % json.dumps(tags, ensure_ascii=False),
        "sources: %s" % json.dumps([source] if source else [], ensure_ascii=False),
        "source_loc:",
        "  section: %s" % q(loc.get("section", "")),
        "  page: %s" % q(loc.get("page", "")),
        "  locator: %s" % q(loc.get("locator", "")),
        "parent: %s" % q(owner),
        "path: %s" % q(page_path),
        "level: %d" % level,
        "---",
        "",
    ]

    body = [
        "# %s" % title,
        "",
        "## 块信息",
        "",
        "- 形式：%s（%s）" % (label, item["kind"]),
    ]
    if item.get("no"):
        body.append("- 编号：%s" % item["no"])
    body += [
        "- 块 ID：`%s`" % item["id"],
        "- 承载页：[[%s]]" % owner,
        "",
        "## 内容",
        "",
        render_content(item),
        "",
        "## 关联",
        "",
        render_assoc(item),
        "",
        "## 出处定位",
        "",
        "- 章节：%s" % (loc.get("section") or "—"),
        "- 页码：%s" % (loc.get("page") or "—"),
        "- 位置：%s" % (loc.get("locator") or "—"),
        "",
        "## Related",
        "",
        "- [[%s]] — 承载页" % owner,
    ]
    for r in rels:
        arrow = "关联" if r["dir"] == "out" else "反向关联"
        note = ("；" + r["note"]) if r.get("note") else ""
        body.append("- [[%s]] — %s（%s）%s" % (r["other"], arrow, r["type"], note))
    body.append("")
    return "\n".join(fm + body)


def owner_blocks(items):
    by_owner = defaultdict(lambda: defaultdict(list))
    for item in items.values():
        by_owner[item["owner"]][item["form"]].append(item)
    return by_owner


def update_owner_page(path: Path, blocks):
    """在 ## Related 内插入/替换块链接区，保留其他 Related 行。"""
    text = path.read_text(encoding="utf-8")
    m = re.search(r"## Related\n(.*?)(?=\n## |\Z)", text, re.DOTALL)
    if m:
        before, section, after = text[:m.start()], m.group(1), text[m.end():]
    else:
        before, section, after = text.rstrip() + "\n\n## Related\n", "\n", ""

    section = re.sub(re.escape(MARK_BEGIN) + r".*?" + re.escape(MARK_END) + r"\n?", "", section, flags=re.DOTALL)
    # 删掉旧块链接，避免与新区重复
    ids = {b["id"] for group in blocks.values() for b in group}
    section = "\n".join(line for line in section.splitlines()
                        if not any("[[%s]]" % bid in line for bid in ids)).strip("\n")

    lines = [MARK_BEGIN, "### 内容块（按形式）"]
    for form in ("text", "figure", "table", "formula"):
        group = sorted(blocks.get(form, []), key=lambda b: b["title"])
        if not group:
            continue
        lines += ["", "#### %s（%d）" % (FORM_LABEL[form], len(group))]
        for b in group:
            lines.append("- [[%s]] — %s" % (b["id"], b["title"]))
    lines.append(MARK_END)

    new_section = "\n" + "\n".join(lines) + "\n"
    if section.strip():
        new_section += "\n" + section.strip() + "\n"
    write_text_lf(path, before + "## Related\n" + new_section + after)


def page_map(wiki_dir: Path):
    pages = {}
    for p in wiki_dir.rglob("*.md"):
        rel = p.relative_to(wiki_dir).as_posix()
        if rel.startswith("blocks/") or rel.split("/")[0] in ("exports", "index.md", "log.md"):
            continue
        pages.setdefault(p.stem, p)
    return pages


def cmd_plan(args):
    wiki_dir = Path(args.wiki_dir).resolve()
    slug, data = load_sidecar(wiki_dir, args.source)
    if not data:
        print("未找到 sidecar", file=sys.stderr)
        return 2
    items = build_items(data)
    bad_ids = invalid_block_ids(items)
    if bad_ids:
        print("块 ID 含路径分隔符/非法字符，拒绝落盘：%s" % " / ".join(bad_ids[:10]),
              file=sys.stderr)
        return 2
    collisions = case_collisions(items)
    if collisions:
        print("块 ID 大小写冲突（Windows/macOS 会互相覆盖），先改 ID 再建页：", file=sys.stderr)
        for low, ids in collisions.items():
            print("  - %s" % " / ".join(ids), file=sys.stderr)
        return 2
    pages = page_map(wiki_dir)
    counts = defaultdict(int)
    missing_owner = []
    for item in items.values():
        counts[item["form"]] += 1
        if item["owner"] not in pages:
            missing_owner.append((item["id"], item["owner"]))
    print("物理分类计划 — %s" % slug)
    print("  总块 %d" % len(items))
    for form in ("text", "figure", "table", "formula"):
        print("  %s %-3d → wiki/%s/" % (FORM_LABEL[form], counts[form], FORM_DIR[form]))
    if missing_owner:
        print("  承载页缺失 %d 个（这些块不会生成页）：" % len(missing_owner))
        for bid, owner in missing_owner[:10]:
            print("    - %s → %s" % (bid, owner))
    else:
        print("  承载页齐全")
    return 0


def cmd_build(args):
    wiki_dir = Path(args.wiki_dir).resolve()
    slug, data = load_sidecar(wiki_dir, args.source)
    if not data:
        print("未找到 sidecar", file=sys.stderr)
        return 2
    items = build_items(data)
    bad_ids = invalid_block_ids(items)
    if bad_ids:
        print("块 ID 含路径分隔符/非法字符，拒绝落盘：%s" % " / ".join(bad_ids[:10]),
              file=sys.stderr)
        return 2
    collisions = case_collisions(items)
    if collisions:
        print("块 ID 大小写冲突，拒绝落盘：", file=sys.stderr)
        for low, ids in collisions.items():
            print("  - %s" % " / ".join(ids), file=sys.stderr)
        return 2
    source_file = Path((data.get("source") or {}).get("raw_file") or "").name
    for item in items.values():
        item["raw"]["_source_file"] = source_file
    pages = page_map(wiki_dir)
    items = {bid: it for bid, it in items.items() if it["owner"] in pages}
    for it in items.values():
        fm, _ = fmparse.parse_frontmatter(pages[it["owner"]])
        if fm:
            it["_owner_path"] = fm.get("path") or ""
            it["_owner_level"] = fm.get("level")
    rels = block_edges(wiki_dir, items)
    counts = defaultdict(int)
    for it in items.values():
        counts[it["form"]] += 1

    print("物理分类构建 — %s" % slug)
    print("  块 %d（文本 %d / 图 %d / 表 %d / 公式 %d）" % (
        len(items), counts["text"], counts["figure"], counts["table"], counts["formula"]))
    if not args.write:
        print("  dry-run：加 --write 才落盘")
        return 0

    stamp = date.today().strftime("%Y%m%d-%H%M%S")
    backup = wiki_dir.parent / ".state" / ("content-backup-" + stamp)
    backup.mkdir(parents=True, exist_ok=True)
    old_blocks = wiki_dir / "blocks"
    if old_blocks.exists():
        shutil.copytree(old_blocks, backup / "blocks", dirs_exist_ok=True)
    for owner in {it["owner"] for it in items.values()}:
        if owner in pages:
            shutil.copy2(pages[owner], backup / pages[owner].name)

    for form, rel_dir in FORM_DIR.items():
        (wiki_dir / rel_dir).mkdir(parents=True, exist_ok=True)
    for bid, it in items.items():
        path = wiki_dir / FORM_DIR[it["form"]] / (bid.replace("/", "-") + ".md")
        write_text_lf(path, render_page(it, rels.get(bid, [])))

    by_owner = owner_blocks(items)
    for owner, blocks in by_owner.items():
        update_owner_page(pages[owner], blocks)

    print("  已写入 %d 个块页；承载页 %d 个已反向链接" % (len(items), len(by_owner)))
    print("  备份：%s" % backup)
    return 0


def cmd_audit(args):
    wiki_dir = Path(args.wiki_dir).resolve()
    slug, data = load_sidecar(wiki_dir, args.source)
    if not data:
        print("未找到 sidecar", file=sys.stderr)
        return 2
    items = build_items(data)
    problems = []
    bad_ids = invalid_block_ids(items)
    bad_set = set(bad_ids)
    for bid in bad_ids:
        problems.append({"type": "invalid_block_id", "block_id": bid})
    for low, ids in case_collisions(items).items():
        problems.append({"type": "case_collision", "ids": ids})
    counts = defaultdict(int)
    for bid, it in items.items():
        if bid in bad_set:
            continue
        path = wiki_dir / FORM_DIR[it["form"]] / (bid.replace("/", "-") + ".md")
        if not path.exists():
            problems.append({"type": "missing_page", "block_id": bid, "path": str(path)})
            continue
        counts[it["form"]] += 1
        text = path.read_text(encoding="utf-8")
        if "block_id: %s" % q(bid) not in text and "block_id: %s" % bid not in text:
            problems.append({"type": "bad_frontmatter", "block_id": bid})
        if "[[%s]]" % it["owner"] not in text:
            problems.append({"type": "missing_owner_link", "block_id": bid})
        owner_page = page_map(wiki_dir).get(it["owner"])
        if owner_page and "[[%s]]" % bid not in owner_page.read_text(encoding="utf-8"):
            problems.append({"type": "missing_backlink", "block_id": bid, "owner": it["owner"]})
    if args.json:
        print(json.dumps({"counts": counts, "problems": problems}, ensure_ascii=False, indent=2))
    else:
        print("物理分类审计 — %s" % slug)
        print("  应有 %d / 实有 %d（文本 %d / 图 %d / 表 %d / 公式 %d）" % (
            len(items), sum(counts.values()), counts["text"], counts["figure"],
            counts["table"], counts["formula"]))
        if problems:
            print("  问题 %d：" % len(problems))
            for p in problems[:20]:
                print("    - %s %s" % (p["type"], p.get("block_id", "")))
        else:
            print("  ✅ 四类目录、块页与双向链接一致")
    return 1 if problems else 0


def main():
    parser = argparse.ArgumentParser(description="Second Brain 物理分类布局")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, fn, help_text in (("plan", cmd_plan, "出物理分类计划"),
                                ("build", cmd_build, "生成四类块页并维护双向链接"),
                                ("audit", cmd_audit, "审计块页与双向链接")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--wiki-dir", required=True)
        p.add_argument("--source", default="")
        if name == "build":
            p.add_argument("--write", action="store_true")
        if name == "audit":
            p.add_argument("--json", action="store_true")
        p.set_defaults(func=fn)
    args = parser.parse_args()
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
