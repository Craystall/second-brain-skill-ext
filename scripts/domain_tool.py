#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""主题域层落地工具 —— 判断轮第 9/10 节的确定性执行器。

职责边界（哪些是脚本做的，哪些必须 LLM 做）：

  脚本做（机械、可校验）：
    - audit    扫描域层现状：已有域、成员数、未挂域页面、成员清单不一致项
    - plan     生成计划模板（把"待判断的页面"列全，避免漏页）
    - apply    按计划落盘：建域页骨架、写成员页 domains、重写域页「## 成员」与「## Related」、
               镜像 sidecar（pages[].domains / source.domains / relations[]）
  必须 LLM 做（判断、不可机械化）：
    - 域的划分与命名
    - 每页归属哪个域（可多值）
    - 域页的「## 范围」「## 关键知识」正文

apply 只创建域页骨架，正文判断部分写入 STUB 标记；lint 会报 `domain_stub` 直到 LLM 填完。

用法：
    python scripts/domain_tool.py audit --wiki-dir <KB>/wiki
    python scripts/domain_tool.py plan  --wiki-dir <KB>/wiki --out plan.json
    python scripts/domain_tool.py apply --wiki-dir <KB>/wiki --plan plan.json --write
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from datetime import date, datetime
from pathlib import Path

from io_utils import write_text_lf

STUB = "<!-- STUB: 待判断轮撰写 -->"
DOMAIN_DIR = "domains"
CONTENT_DIRS = ("sources", "entities", "concepts", "analyses")
META_PAGES = {"index.md", "log.md", "overview.md", "conventions.md"}

FM_END = re.compile(r"^---\s*$", re.M)


# ---------- frontmatter 读写（纯文本操作，不依赖 YAML） ----------

def split_fm(text: str) -> tuple[str, str] | None:
    if not text.startswith("---"):
        return None
    m = re.search(r"\n---[ \t]*\n", text[3:])
    if not m:
        return None
    return text[3:3 + m.start()], text[3 + m.end():]


def get_fm_value(fm: str, key: str) -> str | None:
    m = re.search(rf"^{re.escape(key)}:\s*(.*)$", fm, re.M)
    return m.group(1).strip() if m else None


def get_fm_list(fm: str, key: str) -> list[str]:
    """读 `key: [a, b]` 或块列表。"""
    m = re.search(rf"^{re.escape(key)}:\s*\[([^\]]*)\]", fm, re.M)
    if m:
        return [s.strip().strip("'\"") for s in m.group(1).split(",") if s.strip()]
    m = re.search(rf"^{re.escape(key)}:\s*\n((?:[ \t]*-[ \t]*\S.*\n)+)", fm, re.M)
    if m:
        out = []
        for ln in m.group(1).splitlines():
            v = ln.split("-", 1)[1].strip().strip("'\"")
            if v:
                out.append(v)
        return out
    return []


def set_fm_list(fm: str, key: str, values: list[str], before: tuple[str, ...] = ("parent", "level")) -> str:
    """写入/替换一个列表字段（行内或块列表都吃得住）。

    注意：块列表形式下 `key:` 行之后紧跟若干 `- item` 行，只替换首行会留下孤儿条目，
    因此整块一起吞掉再写行内形式。
    """
    line = f"{key}: [" + ", ".join(values) + "]"
    block = re.compile(rf"^{re.escape(key)}:[^\n]*\n(?:[ \t]*-[^\n]*\n)*", re.M)
    if not values:
        # 空列表 = 清空归属，直接删字段（留 `domains: []` 会让 lint 与"未挂域"判断打架）
        return block.sub("", fm, count=1) if block.search(fm) else fm
    if block.search(fm):
        return block.sub(line + "\n", fm, count=1)
    for anchor in before:
        m = re.search(rf"^{re.escape(anchor)}:", fm, re.M)
        if m:
            return fm[:m.start()] + line + "\n" + fm[m.start():]
    return fm.rstrip("\n") + "\n" + line + "\n"


def set_fm_scalar(fm: str, key: str, value: str, before: tuple[str, ...] = ("level", "reviewed")) -> str:
    line = f"{key}: {value}"
    if re.search(rf"^{re.escape(key)}:", fm, re.M):
        return re.sub(rf"^{re.escape(key)}:.*$", line, fm, count=1, flags=re.M)
    for anchor in before:
        m = re.search(rf"^{re.escape(anchor)}:", fm, re.M)
        if m:
            return fm[:m.start()] + line + "\n" + fm[m.start():]
    return fm.rstrip("\n") + "\n" + line + "\n"


# ---------- 页面读取 ----------

class Page:
    __slots__ = ("path", "id", "fm", "body", "type", "domains", "sources", "title")

    def __init__(self, path: Path, wiki: Path):
        self.path = path
        self.id = path.stem
        raw = path.read_bytes().decode("utf-8")
        text = raw.replace("\r\n", "\n")
        sp = split_fm(text)
        if sp is None:
            self.fm, self.body = "", text
        else:
            self.fm, self.body = sp
        self.type = (get_fm_value(self.fm, "type") or "").strip("'\"") or "concept"
        self.title = (get_fm_value(self.fm, "title") or self.id).strip("'\"")
        self.domains = get_fm_list(self.fm, "domains")
        self.sources = get_fm_list(self.fm, "sources")

    def write(self) -> None:
        body = self.body if self.body.startswith("\n") else "\n" + self.body
        text = "---" + self.fm.rstrip("\n") + "\n---" + body
        write_text_lf(self.path, text)


def load_pages(wiki: Path) -> list[Page]:
    pages = []
    for d in CONTENT_DIRS + (DOMAIN_DIR,):
        base = wiki / d
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*.md")):
            pages.append(Page(p, wiki))
    return pages


# ---------- audit ----------

def cmd_audit(wiki: Path) -> dict:
    pages = load_pages(wiki)
    dom_pages = [p for p in pages if p.path.relative_to(wiki).as_posix().startswith(DOMAIN_DIR + "/")]
    dom_ids = {p.id for p in dom_pages}
    declared: dict[str, set[str]] = {d: set() for d in dom_ids}
    for p in pages:
        if p.type == "source":
            continue
        for d in p.domains:
            if d in declared:
                declared[d].add(p.id)

    members: dict[str, list[str]] = {}
    mismatches = []
    for dp in dom_pages:
        m = re.search(r"^## 成员\s*\n(.*?)(?:\n## |\Z)", dp.body, re.M | re.S)
        listed = set()
        if m:
            listed = set(re.findall(r"\[\[([^\]|#]+)", m.group(1)))
        listed &= {p.id for p in pages}
        if listed != declared[dp.id]:
            mismatches.append({
                "domain": dp.id,
                "only_in_list": sorted(listed - declared[dp.id]),
                "only_in_fm": sorted(declared[dp.id] - listed),
            })

    # 被其他页当作 parent 的层级导航页（章/节目录页）不强制挂域，与 lint 口径一致
    nav = {str(get_fm_value(p.fm, "parent") or "").strip("'\"") for p in pages}
    no_domain = [p.id for p in pages
                 if p.type in ("concept", "entity") and not p.domains and p.id not in nav]
    nav_only = [p.id for p in pages
                if p.type in ("concept", "entity") and not p.domains and p.id in nav]
    dangling = [{"page": p.id, "domains": [d for d in p.domains if d not in dom_ids]}
                for p in pages if any(d not in dom_ids for d in p.domains)]

    return {
        "wiki_dir": str(wiki),
        "pages": len(pages),
        "domains": [{"id": dp.id, "title": dp.title, "members": len(declared[dp.id]),
                     "sources": sorted({s for p in pages if p.id in declared[dp.id] for s in p.sources})}
                    for dp in dom_pages],
        "concept_pages": sum(1 for p in pages if p.type in ("concept", "entity")),
        "pages_without_domain": no_domain,
        "nav_pages_without_domain": nav_only,
        "member_mismatch": mismatches,
        "dangling_domains": dangling,
        "assignments": {p.id: p.domains for p in pages if p.domains},
        "source_pages": {p.id: p.domains for p in pages if p.type == "source"},
        "sources_without_domain": [p.id for p in pages if p.type == "source" and not p.domains],
    }


# ---------- plan ----------

def cmd_plan(wiki: Path, out: Path) -> dict:
    a = cmd_audit(wiki)
    sources = a.get("source_pages") or {}
    # 已有归属的页面也列进模板（放在前面、原样保留），否则判断轮只看到"待归属"，
    # 想调整一个老页面的域归属时得手工补 id，漏改就会和域页成员清单打架。
    # source 页的域覆盖走 source_domains，不混进 assignments。
    assignments: dict[str, list[str]] = {pid: list(doms) for pid, doms in (a.get("assignments") or {}).items()
                                         if pid not in sources}
    for pid in a["pages_without_domain"]:
        assignments.setdefault(pid, [])
    plan = {
        "_comment": ("判断轮填写：domains 里补 title/aliases/tags/scope；"
                     "assignments 给页面填域 id 列表（未列出的页保持原样，空列表 = 清空归属）；"
                     "source_domains 填素材覆盖的域（未列出 = 按成员页自动推导，空列表 = 清空）"),
        "domains": [{"id": d["id"], "title": d["title"], "aliases": [], "tags": [],
                     "scope": STUB, "_existing": True} for d in a["domains"]],
        "assignments": dict(sorted(assignments.items())),
        "source_domains": sources,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    write_text_lf(out, json.dumps(plan, ensure_ascii=False, indent=2))
    return {
        "plan": str(out),
        "页面总数": len(assignments),
        "已挂域": sum(1 for v in assignments.values() if v),
        "待归属页面": len(a["pages_without_domain"]),
        "素材": len(sources),
        "已有域": len(plan["domains"]),
    }


# ---------- apply ----------

def render_domain_body(title: str, scope: str, members: list[tuple[str, str]],
                       sources: list[str], loc: dict, siblings: list[tuple[str, str]]) -> str:
    mem_lines = "\n".join(f"- [[{mid}]] — {mtitle}" for mid, mtitle in members) or "（暂无成员）"
    rel_lines = "\n".join(f"- [[{sid}]] — {stitle}" for sid, stitle in siblings) or "（暂无兄弟域）"
    src_txt = "、".join(f"`{s}`" for s in sources) or "（暂无）"
    return f"""
# {title}

## 范围

{scope}

## 成员

{mem_lines}

## 关键知识

{STUB}

## 出处定位

- 素材：{src_txt}
- 位置：{loc.get('section') or '—'}（{loc.get('page') or '—'}）

## Related

{rel_lines}
"""


def rewrite_section(body: str, name: str, new_content: str) -> str:
    """替换 `## name` 到下一个 `## ` 之间的内容；不存在则追加到末尾。"""
    pat = re.compile(rf"^## {re.escape(name)}[ \t]*\n(.*?)(?=\n## |\Z)", re.M | re.S)
    block = new_content.strip("\n")
    if pat.search(body):
        return pat.sub(lambda m: f"## {name}\n\n{block}\n", body, count=1)
    return body.rstrip("\n") + f"\n\n## {name}\n\n{block}\n"


def parse_members(body: str, section: str = "成员") -> dict[str, str]:
    """读现有 `## <section>` 条目 → {page_id: 原描述}，用于保留人工写的说明文字。"""
    m = re.search(rf"^## {re.escape(section)}[ \t]*\n(.*?)(?=\n## |\Z)", body, re.M | re.S)
    if not m:
        return {}
    out: dict[str, str] = {}
    for line in m.group(1).splitlines():
        mm = re.match(r"\s*-\s*\[\[([^\]|#]+)\]\](?:\s*[—–-]\s*(.*))?$", line)
        if mm:
            out[mm.group(1).strip()] = (mm.group(2) or "").strip()
    return out


def merge_link_list(body: str, section: str, items: list[tuple[str, str]]) -> str:
    """按 items 重排 `## <section>`：保留原有描述与顺序，新增项补默认描述。"""
    old = parse_members(body, section)
    want = dict(items)
    ordered = [k for k in old if k in want] + [k for k in sorted(want) if k not in old]
    lines = [f"- [[{k}]] — {old.get(k) or want[k]}" for k in ordered]
    return rewrite_section(body, section, "\n".join(lines) or f"（暂无{section}）")


def cmd_apply(wiki: Path, plan_path: Path, write: bool) -> dict:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    pages = load_pages(wiki)
    by_id = {p.id: p for p in pages}
    today = date.today().isoformat()
    report = {"created": [], "updated_pages": [], "rewritten_members": [],
              "source_domains": {}, "errors": [], "warnings": []}

    # --- 1) 域定义校验 ---
    dom_specs = {d["id"]: d for d in plan.get("domains", [])}
    for did in dom_specs:
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", did):
            report["errors"].append(f"域 id '{did}' 不是合法 slug（小写字母/数字/连字符）")

    # --- 2) 归属校验 ---
    # 约定：plan.assignments 里**未出现**的页面保持原样；**显式空列表**表示清空归属。
    # 这样 plan 既能增量改（只写变动的页），也能表达"这页不该属于任何域"。
    assignments: dict[str, list[str]] = {}
    for pid, doms in (plan.get("assignments") or {}).items():
        if pid not in by_id:
            report["errors"].append(f"assignments 引用了不存在的页面 '{pid}'")
            continue
        doms = list(doms or [])
        if not doms:
            assignments[pid] = []
            continue
        bad = [d for d in doms if d not in dom_specs and not (wiki / DOMAIN_DIR / f"{d}.md").exists()]
        if bad:
            report["errors"].append(f"页面 '{pid}' 归属了未定义的域 {bad}（需先在 domains 里声明或已存在域页）")
            continue
        if by_id[pid].type == "source":
            report["warnings"].append(f"'{pid}' 是 source 页，域覆盖请写在 source_domains 里，已忽略")
            continue
        assignments[pid] = list(dict.fromkeys(doms))

    if report["errors"]:
        return report

    # --- 3) 建域页 / 更新域页 ---
    dom_ids = list(dom_specs) + [d for d in
                                 (p.id for p in pages if p.path.relative_to(wiki).as_posix().startswith(DOMAIN_DIR + "/"))
                                 if d not in dom_specs]
    titles = {d: (dom_specs.get(d, {}).get("title") or (by_id[d].title if d in by_id else d)) for d in dom_ids}

    for did in dom_ids:
        spec = dom_specs.get(did, {})
        dpath = wiki / DOMAIN_DIR / f"{did}.md"
        members_of = sorted(pid for pid, ds in
                            {**{p.id: p.domains for p in pages}, **assignments}.items()
                            if did in ds and by_id.get(pid) and by_id[pid].type != "source")
        member_titles = [(m, by_id[m].title if m in by_id else m) for m in members_of]
        siblings = [(s, titles.get(s, s)) for s in dom_ids if s != did]
        srcs = sorted({s for m in members_of for s in (by_id[m].sources if m in by_id else [])})
        loc = spec.get("source_loc") or {}

        if not dpath.exists():
            fm = (
                f"title: {spec.get('title') or did}\n"
                f"aliases:\n" + "".join(f"- {a}\n" for a in (spec.get("aliases") or [])) +
                f"type: domain\n"
                f"created: '{today}'\n"
                f"updated: '{today}'\n"
                f"tags:\n" + "".join(f"- {t}\n" for t in (spec.get("tags") or ["主题域"])) +
                f"sources:\n" + ("".join(f"- {s}\n" for s in srcs) or "- \n") +
                f"source_loc:\n"
                f"  section: '{loc.get('section') or ''}'\n"
                f"  page: '{loc.get('page') or ''}'\n"
                f"  locator: '{loc.get('locator') or ''}'\n"
                f"level: 0\n"
                f"reviewed: '{today}'\n"
            )
            body = render_domain_body(spec.get("title") or did, spec.get("scope") or STUB,
                                      member_titles, srcs, loc, siblings)
            dpath.parent.mkdir(parents=True, exist_ok=True)
            write_text_lf(dpath, "---\n" + fm + "---\n" + body)
            report["created"].append(did)
            continue

        # 已存在：只同步机械可推导的部分（成员集合 / Related / sources），正文判断部分不动
        page = Page(dpath, wiki)
        body = page.body
        # 成员：保留人工写的描述与原有顺序，新增成员按 id 追加到末尾
        new_body = merge_link_list(body, "成员", member_titles)
        new_body = merge_link_list(new_body, "Related", siblings)
        # sources 只在集合变化时改写，避免无谓的块列表→行内列表格式漂移
        if srcs and sorted(page.sources) != sorted(srcs):
            page.fm = set_fm_list(page.fm, "sources", srcs)
        changed = (new_body != body) or (sorted(page.sources) != sorted(srcs))
        page.body = new_body
        if changed and write:
            page.fm = set_fm_scalar(page.fm, "updated", f"'{today}'")
            page.write()
        if changed:
            report["rewritten_members"].append(did)

    # --- 4) 写成员页 domains ---
    for pid, doms in assignments.items():
        page = by_id[pid]
        if page.domains == doms:
            continue
        page.fm = set_fm_list(page.fm, "domains", doms)
        page.fm = set_fm_scalar(page.fm, "updated", f"'{today}'")
        if write:
            page.write()
        report["updated_pages"].append(pid)
    # --- 5) source 页覆盖域（未列出 = 按成员页推导；显式空列表 = 清空）---
    explicit = plan.get("source_domains") or {}
    for sp in (p for p in pages if p.type == "source"):
        if sp.id in explicit:
            doms = list(explicit[sp.id] or [])
        else:
            doms = [d for d in dom_ids
                    if any(sp.id in (by_id[m].sources if m in by_id else [])
                           for m in {pid for pid, ds in {**{p2.id: p2.domains for p2 in pages}, **assignments}.items()
                                     if d in ds and pid in by_id})]
        if sp.domains != doms:
            sp.fm = set_fm_list(sp.fm, "domains", doms)
            if write:
                sp.write()
            report["source_domains"][sp.id] = doms

    # --- 6) sidecar 镜像 ---
    if write:
        report["sidecar"] = mirror_sidecar(wiki)
    return report


def mirror_sidecar(wiki: Path) -> dict:
    """把 MD 的 domains 镜像进 exports/*.json（与 sync_sidecar_domains 同逻辑）。"""
    out = {}
    for sc in (wiki / "exports").glob("*.json"):
        if sc.name == "graph.json":
            continue
        try:
            data = json.loads(sc.read_text(encoding="utf-8"))
        except Exception:
            continue
        if "pages" not in data:
            continue
        dom_ids = {p.stem for p in (wiki / DOMAIN_DIR).glob("*.md")}
        if not dom_ids:
            continue
        backup = wiki.parent / ".backup" / f"{sc.stem}.{datetime.now():%Y%m%d-%H%M%S}.json"
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(sc, backup)

        for pg in data["pages"]:
            md = wiki / pg.get("file", "")
            if not md.exists():
                continue
            page = Page(md, wiki)
            pg["domains"] = [d for d in page.domains if d in dom_ids]
        srcs = [p for p in data["pages"] if p.get("type") == "source"]
        if srcs:
            data.setdefault("source", {})["domains"] = srcs[0]["domains"]

        data["relations"] = [r for r in data.get("relations", [])
                             if not (r.get("type") in ("belongs_to", "covers") and str(r.get("to")) in dom_ids)]
        added = 0
        for pg in data["pages"]:
            for d in pg.get("domains", []):
                if pg.get("type") == "source":
                    data["relations"].append({"from": pg["id"], "to": d, "type": "covers",
                                              "relation": "素材覆盖的主题域"})
                else:
                    data["relations"].append({"from": pg["id"], "to": d, "type": "belongs_to",
                                              "relation": "主题域归属（跨素材主题聚合）"})
                added += 1
        data["schema_version"] = "1.3"
        text = json.dumps(data, ensure_ascii=False, indent=2)
        write_text_lf(sc, text)
        out[sc.name] = {"relations": len(data["relations"]), "domain_edges": added, "backup": str(backup)}
    return out


# ---------- main ----------

def main() -> int:
    ap = argparse.ArgumentParser(description="主题域层落地工具")
    ap.add_argument("cmd", choices=["audit", "plan", "apply"])
    ap.add_argument("--wiki-dir", required=True, help="wiki 目录的绝对路径")
    ap.add_argument("--plan", help="apply 用：计划 JSON 路径")
    ap.add_argument("--out", help="plan 用：输出路径")
    ap.add_argument("--write", action="store_true", help="apply 用：真正写盘（缺省仅预览）")
    args = ap.parse_args()

    wiki = Path(args.wiki_dir)
    if not wiki.is_dir():
        print(f"wiki 目录不存在: {wiki}", file=sys.stderr)
        return 2

    if args.cmd == "audit":
        print(json.dumps(cmd_audit(wiki), ensure_ascii=False, indent=2))
    elif args.cmd == "plan":
        out = Path(args.out or (wiki / ".state" / "domain-plan.json"))
        out.parent.mkdir(parents=True, exist_ok=True)
        print(json.dumps(cmd_plan(wiki, out), ensure_ascii=False, indent=2))
    else:
        if not args.plan:
            print("apply 需要 --plan", file=sys.stderr)
            return 2
        r = cmd_apply(wiki, Path(args.plan), args.write)
        r["_write"] = args.write
        print(json.dumps(r, ensure_ascii=False, indent=2))
        if r.get("errors"):
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
