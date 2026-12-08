#!/usr/bin/env python3
"""
Second Brain 结构层提取脚本（确定性，不经 LLM）。

把 PDF 的「章 → 节 → 页」骨架从目录/TOC 落成 sidecar 的 structure 字段，并把
sidecar 里已有的原子/公式/表/图按 source_loc 的 PDF 页码机械挂到每一页上，
回答「第 41 页有什么」。

只依赖 Python 3.9+ 标准库。PDF 书签解析为可选能力：装了 pypdf/PyMuPDF 才读，
否则用 agents 读目录页产出的 TOC JSON（本脚本 init 可生成模板）。

用法:
    python structure_extract.py init  --out <kb>/.state/toc.json [--slug ...]
    python structure_extract.py build --wiki-dir <kb>/wiki --source <slug> --toc <toc.json> [--write] [--outline] [--index]
    python structure_extract.py check --wiki-dir <kb>/wiki [--source <slug>] [--json]
    python structure_extract.py page  --wiki-dir <kb>/wiki --source <slug> --page 41 [--json]

设计原则（见 SCHEMA.md「结构层（structure）」）:
- 章/节页码范围由「起始页 + 下一章/节起始页」推导，最后一段收到素材页区间末尾；
- 页是抽取单位不是写作单位：pages[] 由脚本机械生成，LLM 只填 kind / 补漏块；
- 块按 source_loc 的 PDF 页码挂载，跨页块在每个覆盖页都登记，不丢上下文；
- 结构是派生产物，可从 TOC 随时重建；写 sidecar 前自动备份。
"""
from __future__ import annotations


from __future__ import print_function

import argparse
import json
import re
import shutil
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from io_utils import write_text_lf

# ---------- 页码解析 ----------

RANGE_SEP = r"[–—\-~～]"
PDF_RE = re.compile(r"PDF\s*p?\.?\s*(\d+)\s*(?:%s\s*(\d+))?" % RANGE_SEP)
PRINT_RE = re.compile(r"印刷\s*p?\.?\s*(\d+)\s*(?:%s\s*(\d+))?" % RANGE_SEP)
BARE_P_RE = re.compile(r"p?\.\s*(\d+)\s*(?:%s\s*(\d+))?" % RANGE_SEP)

# 素材 slug 会参与 exports/<slug>.json 路径；只允许一段安全 slug。
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def parse_range_str(value):
    """'4–97' / '13-106' → (4, 97)；无法解析返回 None。"""
    if value is None:
        return None
    if isinstance(value, (list, tuple)) and len(value) == 2:
        try:
            a = int(value[0])
            b = int(value[1]) if value[1] not in (None, "") else a
            return (a, b) if a <= b else (b, a)
        except (TypeError, ValueError):
            return None
    m = re.search(r"(\d+)\s*%s\s*(\d+)?" % RANGE_SEP, str(value))
    if not m:
        return None
    a = int(m.group(1))
    b = int(m.group(2) or a)
    return (a, b) if a <= b else (b, a)


def parse_loc(loc):
    """从 source_loc 解析 (pdf_start, pdf_end, print_start, print_end)，缺项为 None。"""
    if not isinstance(loc, dict):
        return None, None, None, None
    text = str(loc.get("page") or "")
    pdf = parse_range_str(PDF_RE.search(text).groups()) if PDF_RE.search(text) else None
    pr = parse_range_str(PRINT_RE.search(text).groups()) if PRINT_RE.search(text) else None
    if pdf is None:
        m = BARE_P_RE.search(text)
        if m:
            pdf = parse_range_str(m.groups())
    return (pdf[0] if pdf else None, pdf[1] if pdf else None,
            pr[0] if pr else None, pr[1] if pr else None)


def pdf_span(loc):
    a, b, _, _ = parse_loc(loc)
    return (a, b) if a is not None else None


# 素材本身没有页码（网页长文 / 时间轴 / 口述稿）时，SCHEMA 允许在 locator 注明
# 「位置不可考」，禁止编造页码。这些标记集中定义在此，供 lint 与结构层共用，
# 避免两处各写一套口径而漂移。
UNKNOWN_POS_MARKS = ("位置不可考", "不可考", "无页码", "no page", "n/a")


def is_unascertainable(loc):
    """source_loc 是否显式声明「位置不可考」（素材无页码时的合法降级，见 SCHEMA）。"""
    if not isinstance(loc, dict):
        return False
    blob = " ".join(str(loc.get(k) or "") for k in ("page", "locator")).lower()
    return any(m.lower() in blob for m in UNKNOWN_POS_MARKS)


# ---------- 数据读取 ----------

def sidecar_path(wiki_dir, slug):
    p = wiki_dir / "exports" / (slug + ".json")
    if not p.exists():
        raise SystemExit("sidecar 不存在: %s" % p)
    return p


def load_sidecar(p):
    return json.loads(p.read_text(encoding="utf-8"))


def dump_sidecar(p, data):
    write_text_lf(p, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def source_ranges(data):
    """素材自身页区间：优先 source.page_range，退回 structure.range。"""
    src = data.get("source") or {}
    pr = parse_range_str((src.get("page_range") or {}).get("print"))
    pdf = parse_range_str((src.get("page_range") or {}).get("pdf"))
    return pr, pdf


# ---------- 块收集 ----------

def collect_blocks(data):
    """把 atoms/formulas/tables/figures 统一成块，按 id 去重（formula 优先）。"""
    formula_ids = {f.get("formula_id") for f in data.get("formulas", []) if f.get("formula_id")}
    figure_ids = {f.get("figure_id") for f in data.get("figures", []) if f.get("figure_id")}
    table_ids = {t.get("table_id") for t in data.get("tables", []) if t.get("table_id")}
    atom_ids = {a.get("atom_id") for a in data.get("atoms", []) if a.get("atom_id")}

    blocks = {}
    duplicates = []

    def owner_of(entry):
        explicit = entry.get("owner_page") or entry.get("owner")
        if explicit:
            return Path(str(explicit)).stem
        for key in ("atom_id", "figure_id", "table_id", "formula_id"):
            bid = entry.get(key)
            if bid and "__" in bid:
                return bid.split("__", 1)[0]
        page = entry.get("page")
        if page:
            return Path(str(page)).stem
        return ""

    def add(bid, form, entry):
        if not bid:
            return
        if bid in blocks:
            duplicates.append(bid)
            return
        blocks[bid] = {
            "id": bid,
            "form": form,
            "title": entry.get("title") or entry.get("name") or entry.get("caption") or bid,
            "owner": owner_of(entry),
            "loc": entry.get("source_loc") or {},
            "kind": entry.get("kind") or "",
            "no": entry.get("no") or "",
        }

    for f in data.get("figures", []):
        add(f.get("figure_id"), "figure", f)
    for t in data.get("tables", []):
        add(t.get("table_id"), "table", t)
    for f in data.get("formulas", []):
        add(f.get("formula_id"), "formula", f)
    for a in data.get("atoms", []):
        aid = a.get("atom_id")
        # 同一 id 可能同时登记为 atom 与 figure/table：上面三者优先，atom 只兜底纯文字条目
        if aid in formula_ids or aid in figure_ids or aid in table_ids:
            continue
        add(aid, "atom", a)
    return blocks, {"atom": len(atom_ids), "formula": len(formula_ids),
                    "table": len(table_ids), "figure": len(figure_ids),
                    "duplicates": len(duplicates)}


# ---------- TOC → structure ----------

def normalize_title(s):
    return re.sub(r"[\s　、，,。·（）()：:；;“”\"'\-—–]", "", str(s or ""))


def expand_range(start, end, offset):
    return [start + offset, end + offset]


def chapter_ids(toc):
    chapters = toc.get("chapters") or []
    out = []
    for i, ch in enumerate(chapters, 1):
        out.append(ch.get("id") or "ch%d" % i)
    return out


def build_structure(toc, data):
    """由 TOC + sidecar 生成 structure 对象。"""
    offset = int(toc.get("print_offset", 9))
    pr, pdf = source_ranges(data)
    if pr is None:
        pr = parse_range_str(toc.get("print_range"))
    if pr is None:
        raise SystemExit("TOC 缺 print_range，且 sidecar source.page_range 无法解析")
    if pdf is None:
        pdf = (pr[0] + offset, pr[1] + offset)
    if toc.get("pdf_range"):
        pdf = parse_range_str(toc["pdf_range"]) or pdf

    chapters_in = toc.get("chapters") or []
    if not chapters_in:
        raise SystemExit("TOC 缺 chapters")

    errs = []
    errors = []
    for ch in chapters_in:
        if not ch.get("title"):
            errs.append("章缺 title: %r" % ch)
        if ch.get("print_start") is None:
            errs.append("章 %s 缺 print_start" % ch.get("title"))
    if errs:
        raise SystemExit("TOC 非法:\n- " + "\n- ".join(errs))

    cids = chapter_ids(toc)
    chapters = []
    sections = []
    for ci, ch in enumerate(chapters_in):
        cid = cids[ci]
        start = int(ch["print_start"])
        end = int(chapters_in[ci + 1]["print_start"]) - 1 if ci + 1 < len(chapters_in) else pr[1]
        if end < start:
            errors.append("章 %s 页码范围非法: %d–%d" % (ch.get("title"), start, end))
        chapters.append({
            "id": cid,
            "no": ch.get("no") or "",
            "title": ch.get("title"),
            "order": ci + 1,
            "page_id": ch.get("page_id") or "",
            "print_range": [start, end],
            "pdf_range": [start + offset, end + offset],
            "page_count": end - start + 1,
        })
        secs_in = ch.get("sections") or []
        for si, sec in enumerate(secs_in):
            sstart = int(sec["print_start"])
            send = int(secs_in[si + 1]["print_start"]) - 1 if si + 1 < len(secs_in) else end
            if send < sstart:
                errors.append("节 %s 页码范围非法: %d–%d" % (sec.get("title"), sstart, send))
            sections.append({
                "id": sec.get("id") or "sec-%d-%d" % (ci + 1, si + 1),
                "chapter": cid,
                "no": sec.get("no") or "",
                "title": sec.get("title"),
                "aliases": list(sec.get("aliases") or []),
                "order": si + 1,
                "page_id": sec.get("page_id") or "",
                "print_range": [sstart, send],
                "pdf_range": [sstart + offset, send + offset],
                "page_count": send - sstart + 1,
            })

    # 页码范围连续性校验（章/节都必须是首尾相接、无空洞无重叠）
    for i, ch in enumerate(chapters):
        want = chapters[i - 1]["print_range"][1] + 1 if i else pr[0]
        if ch["print_range"][0] != want:
            errors.append("章 %s 起点 %d，应为 %d（章间空洞或重叠）" % (ch["title"], ch["print_range"][0], want))
    last = chapters[-1]["print_range"][1] if chapters else pr[0] - 1
    if last != pr[1]:
        errors.append("末章结束页 %d，素材页区间结束 %d（未覆盖全区间）" % (last, pr[1]))

    for ch in chapters:
        secs = [s for s in sections if s["chapter"] == ch["id"]]
        for i, s in enumerate(secs):
            want = ch["print_range"][0] if i == 0 else secs[i - 1]["print_range"][1] + 1
            if s["print_range"][0] != want:
                errors.append("节 %s 起点 %d，应为 %d（节间空洞或重叠）" % (s["title"], s["print_range"][0], want))
        if secs and secs[-1]["print_range"][1] != ch["print_range"][1]:
            errors.append("章 %s 末节结束页 %d，章结束页 %d" % (ch["title"], secs[-1]["print_range"][1], ch["print_range"][1]))

    ch_by_pdf = []
    for ch in chapters:
        ch_by_pdf.append((ch["pdf_range"][0], ch["pdf_range"][1], ch))
    sec_by_pdf = [(s["pdf_range"][0], s["pdf_range"][1], s) for s in sections]

    blocks, counts = collect_blocks(data)
    page_blocks = defaultdict(list)
    unplaced = []
    for bid, b in blocks.items():
        span = pdf_span(b["loc"])
        if not span:
            unplaced.append({"block_id": bid, "reason": "source_loc 无 PDF 页码"})
            continue
        a, b_end = span
        if b_end < pdf[0] or a > pdf[1]:
            unplaced.append({"block_id": bid, "reason": "页码 %d–%d 不在素材页区间" % (a, b_end)})
            continue
        for pg in range(max(a, pdf[0]), min(b_end, pdf[1]) + 1):
            page_blocks[pg].append(bid)

    pages = []
    for pg in range(pdf[0], pdf[1] + 1):
        ch = next((c for c in chapters if c["pdf_range"][0] <= pg <= c["pdf_range"][1]), None)
        sec = next((s for s in sections if s["pdf_range"][0] <= pg <= s["pdf_range"][1]), None)
        ids = sorted(set(page_blocks.get(pg, [])))
        forms = Counter(blocks[i]["form"] for i in ids if i in blocks)
        kind = "text"
        if len(forms) > 1:
            kind = "mixed"
        elif len(forms) == 1 and "atom" not in forms:
            kind = next(iter(forms))
        pages.append({
            "id": "pdf-p%d" % pg,
            "pdf": pg,
            "print": pg - offset,
            "chapter": ch["id"] if ch else "",
            "section": sec["id"] if sec else "",
            "kind": kind,
            "forms": dict(sorted(forms.items())),
            "block_ids": ids,
        })

    by_form = Counter(b["form"] for b in blocks.values())
    with_blocks = sum(1 for p in pages if p["block_ids"])
    assigned = sum(1 for p in pages if p["chapter"] and p["section"])
    structure = {
        "coordinate": {
            "print_pdf_offset": offset,
            "note": toc.get("note") or "PDF 页 = 印刷页 + %d" % offset,
        },
        "range": {"print": list(pr), "pdf": list(pdf)},
        "page_count": pdf[1] - pdf[0] + 1,
        "chapters": chapters,
        "sections": sections,
        "pages": pages,
        "stats": {
            "chapters": len(chapters),
            "sections": len(sections),
            "pages": len(pages),
            "pages_with_blocks": with_blocks,
            "block_coverage": round(with_blocks / len(pages), 4) if pages else 0,
            "page_assignment_coverage": round(assigned / len(pages), 4) if pages else 0,
            "blocks": len(blocks),
            "blocks_by_form": dict(sorted(by_form.items())),
            "unplaced_blocks": len(unplaced),
        },
        "unplaced_blocks": unplaced,
    }
    return structure, errors, blocks


# ---------- 校验 ----------

def validate_structure(data, structure):
    issues = []
    if not structure:
        return [{"level": "P1", "type": "structure_absent", "detail": "sidecar 缺 structure 字段"}]
    pr, pdf = source_ranges(data)
    srange = structure.get("range") or {}
    spr = parse_range_str(srange.get("print"))
    spdf = parse_range_str(srange.get("pdf"))
    if pr and spr and pr != spr:
        issues.append({"level": "P1", "type": "structure_range_mismatch",
                       "detail": "structure.range.print %s 与 source.page_range.print %s 不一致" % (spr, pr)})
    if pdf and spdf and pdf != spdf:
        issues.append({"level": "P1", "type": "structure_range_mismatch",
                       "detail": "structure.range.pdf %s 与 source.page_range.pdf %s 不一致" % (spdf, pdf)})
    if not spdf:
        issues.append({"level": "P1", "type": "structure_range_missing", "detail": "structure.range.pdf 缺失或非法"})
        return issues

    offset = (structure.get("coordinate") or {}).get("print_pdf_offset", 0)
    chapters = structure.get("chapters") or []
    sections = structure.get("sections") or []
    pages = structure.get("pages") or []

    if not chapters:
        issues.append({"level": "P1", "type": "structure_chapters_empty", "detail": "structure.chapters 为空"})
    if not sections:
        issues.append({"level": "P1", "type": "structure_sections_empty", "detail": "structure.sections 为空"})

    cids = [c.get("id") for c in chapters]
    if len(set(cids)) != len(cids):
        issues.append({"level": "P1", "type": "structure_chapter_duplicate", "detail": "章 id 重复: %s" % cids})
    sids = [s.get("id") for s in sections]
    if len(set(sids)) != len(sids):
        issues.append({"level": "P1", "type": "structure_section_duplicate", "detail": "节 id 重复: %s" % sids})

    # 章区间连续且覆盖 range
    for i, ch in enumerate(chapters):
        want = chapters[i - 1]["pdf_range"][1] + 1 if i else spdf[0]
        if ch.get("pdf_range", [None, None])[0] != want:
            issues.append({"level": "P1", "type": "structure_chapter_gap",
                           "detail": "章 %s PDF 起点 %s，应为 %s" % (ch.get("title"), ch.get("pdf_range"), want)})
        if i + 1 < len(chapters) and ch["pdf_range"][1] + 1 != chapters[i + 1]["pdf_range"][0]:
            issues.append({"level": "P1", "type": "structure_chapter_overlap",
                           "detail": "章 %s 与下一章区间不连续" % ch.get("title")})
    if chapters and chapters[-1].get("pdf_range", [None, spdf[1] - 1])[1] != spdf[1]:
        issues.append({"level": "P1", "type": "structure_chapter_gap",
                       "detail": "末章结束页 %s，素材结束页 %s" % (chapters[-1].get("pdf_range"), spdf[1])})

    # 节区间在章内连续
    for ch in chapters:
        secs = [s for s in sections if s.get("chapter") == ch.get("id")]
        if not secs:
            issues.append({"level": "P2", "type": "structure_section_missing",
                           "detail": "章 %s 下无节" % ch.get("title")})
            continue
        for i, s in enumerate(secs):
            want = ch["pdf_range"][0] if i == 0 else secs[i - 1]["pdf_range"][1] + 1
            if s.get("pdf_range", [None, None])[0] != want:
                issues.append({"level": "P1", "type": "structure_section_gap",
                               "detail": "节 %s PDF 起点 %s，应为 %s" % (s.get("title"), s.get("pdf_range"), want)})
        if secs[-1].get("pdf_range", [None, None])[1] != ch["pdf_range"][1]:
            issues.append({"level": "P1", "type": "structure_section_gap",
                           "detail": "章 %s 末节结束 %s，章结束 %s" % (ch.get("title"), secs[-1].get("pdf_range"), ch["pdf_range"])})

    # 页覆盖
    expected = list(range(spdf[0], spdf[1] + 1))
    got = sorted(p.get("pdf") for p in pages if isinstance(p.get("pdf"), int))
    if got != expected:
        missing = sorted(set(expected) - set(got))
        extra = sorted(set(got) - set(expected))
        dup = [x for x, c in Counter(got).items() if c > 1]
        issues.append({"level": "P1", "type": "structure_page_uncovered",
                       "detail": "页序列与 range 不一致：缺 %s，多 %s，重复 %s" % (missing[:8], extra[:8], dup[:8])})
    for p in pages:
        if not p.get("chapter") or not p.get("section"):
            issues.append({"level": "P1", "type": "structure_page_unassigned",
                           "detail": "PDF p.%s 未归属章/节" % p.get("pdf")})
        if p.get("print") is not None and isinstance(p.get("pdf"), int) and p["print"] != p["pdf"] - offset:
            issues.append({"level": "P2", "type": "structure_page_offset",
                           "detail": "PDF p.%s 的 print=%s，与偏移 %s 不符" % (p.get("pdf"), p.get("print"), offset)})

    # 块挂载对账
    known = collect_blocks(data)[0]
    referenced = set()
    for p in pages:
        for bid in p.get("block_ids") or []:
            referenced.add(bid)
            if bid not in known:
                issues.append({"level": "P1", "type": "structure_block_missing",
                               "detail": "页 %s 引用了不存在的块 %s" % (p.get("id"), bid)})
    for bid, b in known.items():
        span = pdf_span(b["loc"])
        if not span:
            issues.append({"level": "P1", "type": "block_page_missing",
                           "detail": "块 %s 缺 source_loc PDF 页码" % bid})
        elif bid not in referenced:
            issues.append({"level": "P1", "type": "block_unplaced",
                           "detail": "块 %s 的页码 %s 未挂到任何页" % (bid, span)})

    # 图号/表号连续性（教材编号连续，断号=漏抓）
    for form, prefix in (("figure", "图"), ("table", "表")):
        nums = defaultdict(set)
        for b in known.values():
            if b["form"] != form:
                continue
            no = str(b.get("no") or b.get("title") or "")
            m = re.search(r"%s\s*(\d+)\s*[-–—]\s*(\d+)" % prefix, no)
            if m:
                nums[int(m.group(1))].add(int(m.group(2)))
        for chapter, ns in sorted(nums.items()):
            full = set(range(1, max(ns) + 1))
            gap = sorted(full - ns)
            if gap:
                issues.append({"level": "P2", "type": "%s_number_gap" % form,
                               "detail": "第 %d 章的%s编号缺 %s（可能漏抓，也可能原书缺号）" % (chapter, prefix, gap[:12])})
    return issues


# ---------- outline 页 ----------

def match_pages(data, structure):
    """把 wiki 页面按 path/source_loc.section 匹配到节与章。"""
    by_section = defaultdict(list)
    by_chapter = defaultdict(list)
    for page in data.get("pages", []):
        if str(page.get("type") or "") == "source":
            continue  # 素材页覆盖多章，不参与单章/节归属
        path = str(page.get("path") or "")
        loc_sec = str((page.get("source_loc") or {}).get("section") or "")
        joined = normalize_title(path + " " + loc_sec)
        # 章页优先：path 与「第X章 标题」完全一致时不再参与节匹配
        # （否则「第一章 机械加工方法」会被第一节/第二节的标题误吸走）
        for ch in structure["chapters"]:
            want = normalize_title(str(ch.get("no") or "") + str(ch.get("title") or ""))
            if path and normalize_title(path) in (want, normalize_title(ch.get("title") or "")):
                by_chapter[ch["id"]].append(page)
                break
        else:
            best = None
            best_len = 0
            for sec in structure["sections"]:
                names = [sec["title"]] + list(sec.get("aliases") or [])
                for name in names:
                    nt = normalize_title(name)
                    if nt and nt in joined and len(nt) > best_len:
                        best, best_len = sec, len(nt)
            if best:
                by_section[best["id"]].append(page)
                continue
            for ch in structure["chapters"]:
                nt = normalize_title(ch["title"])
                if nt and nt in joined:
                    by_chapter[ch["id"]].append(page)
                    break
    return by_section, by_chapter


def render_outline(data, structure):
    slug = (data.get("source") or {}).get("slug") or "source"
    title = (data.get("source") or {}).get("title") or slug
    by_section, by_chapter = match_pages(data, structure)
    blocks = collect_blocks(data)[0]
    stats = structure.get("stats") or {}
    today = datetime.now().strftime("%Y-%m-%d")

    lines = []
    lines.append("---")
    lines.append("title: 全书结构导航：%s" % title)
    lines.append("aliases: [结构导航, 全书结构]")
    lines.append("type: outline")
    lines.append("created: '%s'" % today)
    lines.append("updated: '%s'" % today)
    lines.append("tags: [结构导航, 目录]")
    lines.append("sources: [%s]" % Path(str((data.get("source") or {}).get("raw_file") or "")).name)
    lines.append("parent: %s" % slug)
    lines.append("path: 结构导航")
    lines.append("level: 1")
    lines.append("---")
    lines.append("")
    lines.append("# 全书结构导航：%s" % title)
    lines.append("")
    lines.append("> 由 `structure_extract.py` 从 TOC 确定性生成。章 → 节 → 页为导航层；页是抽取单位，不单独成页。")
    lines.append("")
    lines.append("## 结构总表")
    lines.append("")
    lines.append("| 章 | 节 | 印刷页 | PDF 页 | 页数 | 成员页 | 块数 |")
    lines.append("|----|----|--------|--------|------|--------|------|")
    for ch in structure["chapters"]:
        ch_pages = [p for p in structure["pages"] if p["chapter"] == ch["id"]]
        nblocks = sum(len(p["block_ids"]) for p in ch_pages)
        nmembers = sum(len(by_section.get(s["id"], [])) for s in structure["sections"] if s["chapter"] == ch["id"])
        lines.append("| **%s %s** | — | %d–%d | %d–%d | %d | %d | %d |" % (
            ch["no"], ch["title"], ch["print_range"][0], ch["print_range"][1],
            ch["pdf_range"][0], ch["pdf_range"][1], ch["page_count"], nmembers, nblocks))
        for sec in structure["sections"]:
            if sec["chapter"] != ch["id"]:
                continue
            sec_pages = [p for p in structure["pages"] if p["section"] == sec["id"]]
            lines.append("| %s | %s %s | %d–%d | %d–%d | %d | %d | %d |" % (
                ch["no"], sec["no"], sec["title"], sec["print_range"][0], sec["print_range"][1],
                sec["pdf_range"][0], sec["pdf_range"][1], sec["page_count"],
                len(by_section.get(sec["id"], [])), sum(len(p["block_ids"]) for p in sec_pages)))
    lines.append("")
    lines.append("## 章节明细")
    lines.append("")
    for ch in structure["chapters"]:
        lines.append("### %s %s（印刷 p.%d–%d ｜ PDF p.%d–%d）" % (
            ch["no"], ch["title"], ch["print_range"][0], ch["print_range"][1],
            ch["pdf_range"][0], ch["pdf_range"][1]))
        lines.append("")
        for sec in structure["sections"]:
            if sec["chapter"] != ch["id"]:
                continue
            members = by_section.get(sec["id"], [])
            links = "、".join("[[%s]]" % m["id"] for m in members) or "（暂无成员页）"
            nblocks = sum(len(p["block_ids"]) for p in structure["pages"] if p["section"] == sec["id"])
            lines.append("- **%s %s**（印刷 p.%d–%d ｜ PDF p.%d–%d，%d 块）→ %s" % (
                sec["no"], sec["title"], sec["print_range"][0], sec["print_range"][1],
                sec["pdf_range"][0], sec["pdf_range"][1], nblocks, links))
        lines.append("")
    lines.append("## 块统计")
    lines.append("")
    by_form = stats.get("blocks_by_form") or {}
    form_names = {"atom": "原子", "formula": "公式", "table": "表", "figure": "图"}
    parts = ["%s %d" % (form_names.get(k, k), v) for k, v in by_form.items()]
    lines.append("- 全区间 %d 页（PDF p.%d–%d），章/节归属 %.0f%%，有块页 %.0f%%；已登记 %s。" % (
        stats.get("pages", 0), structure["range"]["pdf"][0], structure["range"]["pdf"][1],
        100 * stats.get("page_assignment_coverage", 0), 100 * stats.get("block_coverage", 0),
        " ｜ ".join(parts)))
    top = sorted(structure["pages"], key=lambda p: len(p["block_ids"]), reverse=True)[:5]
    top_txt = "；".join("PDF p.%d（%d 块）" % (p["pdf"], len(p["block_ids"])) for p in top)
    lines.append("- 块密度最高：%s。" % top_txt)
    lines.append("")
    lines.append("## Related")
    lines.append("")
    lines.append("- [[%s]]" % slug)
    lines.append("- [[overview]]")
    lines.append("")
    return "\n".join(lines)


def update_index(wiki_dir, entry_line, page_rel, heading="## 结构（outline）"):
    index_path = wiki_dir / "index.md"
    if not index_path.exists():
        return False
    text = index_path.read_text(encoding="utf-8")
    if page_rel in text:
        return False
    if heading not in text:
        block = "\n%s\n\n%s\n" % (heading, entry_line)
        anchor = "## 主题域（domain）"
        if anchor in text:
            text = text.replace(anchor, block.strip("\n") + "\n\n" + anchor, 1)
        else:
            anchor2 = "## 分析（analysis）"
            if anchor2 in text:
                text = text.replace(anchor2, block.strip("\n") + "\n\n" + anchor2, 1)
            else:
                text = text.rstrip() + "\n" + block
    else:
        pos = text.index(heading) + len(heading)
        nxt = text.find("\n## ", pos)
        insert_at = pos if nxt == -1 else pos
        text = text[:insert_at] + "\n\n" + entry_line + text[insert_at:]
    write_text_lf(index_path, text)
    return True


# ---------- CLI ----------

def cmd_init(args):
    template = {
        "source": args.slug or "<source-slug>",
        "print_offset": args.print_offset,
        "print_range": [4, 97],
        "note": "PDF 页 = 印刷页 + %d" % args.print_offset,
        "chapters": [
            {"no": "第一章", "title": "<章标题>", "page_id": "<章页 id>", "print_start": 4,
             "sections": [
                 {"no": "1.1", "title": "<节标题>", "page_id": "<节页 id>", "print_start": 4},
                 {"no": "1.2", "title": "<节标题>", "page_id": "<节页 id>", "print_start": 5},
             ]},
            {"no": "第二章", "title": "<章标题>", "page_id": "<章页 id>", "print_start": 14,
             "sections": []},
        ],
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    write_text_lf(out, json.dumps(template, ensure_ascii=False, indent=2) + "\n")
    print("已生成 TOC 模板: %s" % out)
    print("填好 chapters[].print_start / sections[].print_start 后执行 build。")


def cmd_build(args):
    wiki_dir = Path(args.wiki_dir).resolve()
    sp = sidecar_path(wiki_dir, args.source)
    data = load_sidecar(sp)
    toc = json.loads(Path(args.toc).read_text(encoding="utf-8"))
    if toc.get("source") and toc["source"] != args.source:
        print("警告: TOC.source=%s 与 --source=%s 不一致" % (toc["source"], args.source))
    structure, errors, blocks = build_structure(toc, data)
    if errors:
        print("TOC 语义错误（未写入）:", file=sys.stderr)
        for e in errors:
            print("  - " + e, file=sys.stderr)
        sys.exit(1)

    stats = structure["stats"]
    print("结构层构建完成: %d 章 / %d 节 / %d 页 / %d 块（归属 %.0f%%，有块页 %.0f%%）" % (
        stats["chapters"], stats["sections"], stats["pages"], stats["blocks"],
        100 * stats["page_assignment_coverage"], 100 * stats["block_coverage"]))
    print("块分布: %s" % stats["blocks_by_form"])
    if structure["unplaced_blocks"]:
        print("未挂页块: %d（见 reports）" % len(structure["unplaced_blocks"]))
        for u in structure["unplaced_blocks"][:5]:
            print("  - %s: %s" % (u["block_id"], u["reason"]))

    if args.write:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = sp.with_name(sp.name + ".bak-" + stamp)
        shutil.copy2(sp, backup)
        data["schema_version"] = "1.3"
        data["structure"] = structure
        dump_sidecar(sp, data)
        print("已写入 sidecar（备份 %s）" % backup.name)

    if args.outline:
        md = render_outline(data, structure)
        out_dir = wiki_dir / "outline"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / (args.source + "-structure.md")
        write_text_lf(out_path, md)
        print("已生成结构导航页: %s" % out_path)
        if args.index:
            entry = "- [全书结构导航：%s](outline/%s-structure.md) — 章 → 节 → 页结构总表、成员页与块统计。" % (
                (data.get("source") or {}).get("title") or args.source, args.source)
            changed = update_index(wiki_dir, entry, "outline/%s-structure.md" % args.source)
            print("index.md %s" % ("已更新" if changed else "已存在条目，未改动"))


def cmd_check(args):
    wiki_dir = Path(args.wiki_dir).resolve()
    slugs = [args.source] if args.source else [
        p.stem for p in sorted((wiki_dir / "exports").glob("*.json"))
        if p.name not in ("graph.json", "formula-scripts.json")
    ]
    all_issues = []
    for slug in slugs:
        try:
            data = load_sidecar(sidecar_path(wiki_dir, slug))
        except SystemExit:
            continue
        structure = data.get("structure")
        if not structure:
            raw = str((data.get("source") or {}).get("raw_file") or "")
            if raw.lower().endswith(".pdf"):
                all_issues.append({"level": "P1", "type": "structure_absent", "file": slug,
                                   "detail": "PDF 素材缺 structure 层（跑 structure_extract.py build --write）"})
            continue
        for i in validate_structure(data, structure):
            i["file"] = slug
            all_issues.append(i)
    if args.json:
        print(json.dumps(all_issues, ensure_ascii=False, indent=2))
    else:
        if not all_issues:
            print("✅ 结构层校验通过")
        for i in all_issues:
            print("[%s] %s: %s" % (i["level"], i["type"], i["detail"]))
    if any(i["level"] in ("P0", "P1") for i in all_issues):
        sys.exit(1)


def cmd_page(args):
    wiki_dir = Path(args.wiki_dir).resolve()
    data = load_sidecar(sidecar_path(wiki_dir, args.source))
    structure = data.get("structure")
    if not structure:
        raise SystemExit("sidecar 缺 structure，请先 build --write")
    page = next((p for p in structure["pages"] if p["pdf"] == args.page), None)
    if not page:
        raise SystemExit("PDF p.%d 不在结构区间 %s 内" % (args.page, structure["range"]["pdf"]))
    ch = next((c for c in structure["chapters"] if c["id"] == page["chapter"]), {})
    sec = next((s for s in structure["sections"] if s["id"] == page["section"]), {})
    blocks = collect_blocks(data)[0]
    items = []
    for bid in page["block_ids"]:
        b = blocks.get(bid)
        if not b:
            continue
        items.append({"id": bid, "form": b["form"], "title": b["title"], "owner": b["owner"],
                      "locator": (b["loc"] or {}).get("locator", ""), "kind": b["kind"]})
    forms = Counter(i["form"] for i in items)
    result = {
        "pdf_page": page["pdf"], "print_page": page["print"],
        "chapter": "%s %s" % (ch.get("no", ""), ch.get("title", "")),
        "section": "%s %s" % (sec.get("no", ""), sec.get("title", "")),
        "kind": page["kind"], "block_count": len(items), "forms": dict(sorted(forms.items())),
        "blocks": sorted(items, key=lambda x: ("formula", "figure", "table", "atom").index(x["form"])),
    }
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    print("PDF p.%d（印刷 p.%d）｜ %s ｜ %s" % (result["pdf_page"], result["print_page"], result["chapter"], result["section"]))
    print("页类型: %s ｜ 块 %d（%s）" % (result["kind"], result["block_count"],
                                     "、".join("%s %d" % (k, v) for k, v in result["forms"].items()) or "无"))
    for form, label in (("formula", "公式"), ("figure", "图"), ("table", "表"), ("atom", "条目")):
        group = [i for i in result["blocks"] if i["form"] == form]
        if not group:
            continue
        print("\n%s（%d）:" % (label, len(group)))
        for i in group:
            print("  - %s ｜ %s ｜ 承载页 %s%s" % (
                i["title"], i["id"], i["owner"],
                (" ｜ " + i["locator"]) if i["locator"] else ""))


def main():
    parser = argparse.ArgumentParser(description="Second Brain 结构层提取")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="生成 TOC JSON 模板")
    p_init.add_argument("--out", required=True)
    p_init.add_argument("--slug", default="")
    p_init.add_argument("--print-offset", type=int, default=9)
    p_init.set_defaults(func=cmd_init)

    p_build = sub.add_parser("build", help="由 TOC 构建 structure 并写入 sidecar")
    p_build.add_argument("--wiki-dir", required=True)
    p_build.add_argument("--source", required=True)
    p_build.add_argument("--toc", required=True)
    p_build.add_argument("--write", action="store_true")
    p_build.add_argument("--outline", action="store_true")
    p_build.add_argument("--index", action="store_true")
    p_build.set_defaults(func=cmd_build)

    p_check = sub.add_parser("check", help="结构层校验")
    p_check.add_argument("--wiki-dir", required=True)
    p_check.add_argument("--source", default="")
    p_check.add_argument("--json", action="store_true")
    p_check.set_defaults(func=cmd_check)

    p_page = sub.add_parser("page", help="查询某 PDF 页有什么")
    p_page.add_argument("--wiki-dir", required=True)
    p_page.add_argument("--source", required=True)
    p_page.add_argument("--page", type=int, required=True)
    p_page.add_argument("--json", action="store_true")
    p_page.set_defaults(func=cmd_page)

    args = parser.parse_args()
    for name in ("source", "slug"):
        value = getattr(args, name, "")
        if value and not SLUG_RE.fullmatch(value):
            parser.error(f"--{name} 必须是单段安全 slug（小写字母/数字/连字符）")
    args.func(args)


if __name__ == "__main__":
    main()
