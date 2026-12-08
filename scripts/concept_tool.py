#!/usr/bin/env python3
"""
Second Brain 概念页摘要化（确定性，不经 LLM）。

v1.5 的物理分类把定义、公式、图示、表格全部落到 blocks/ 下的独立块页；
concept 页只保留：

    # 标题
    概述段（概念是什么、解决什么问题）
    一句指向内容块的说明
    ## 出处定位
    ## Related（含 content_layout 生成的四类块链接）

详细内容一律在块页，concept 不再重复一份。

用法:
    python concept_tool.py plan  --wiki-dir <kb>/wiki [--only <slug>]
    python concept_tool.py apply --wiki-dir <kb>/wiki [--only <slug>] [--write]
    python concept_tool.py audit --wiki-dir <kb>/wiki [--only <slug>] [--json]
"""
from __future__ import annotations


import argparse
import json
import re
import shutil
import sys
from datetime import date
from pathlib import Path

from io_utils import write_text_lf

NOTE = "> 本页是概念摘要；详细定义、公式、图示与表格见下方「内容块（按形式）」链接。"
FORBIDDEN = {"定义", "符号与参数", "计算公式", "影响因素", "分类与对比", "图示"}
ALLOWED = {"出处定位", "Related"}


def split_doc(text):
    m = re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL)
    if not m:
        raise ValueError("frontmatter 解析失败")
    return m.group(1), text[m.end():]


def section(body, name):
    """取一个 H2 区块（含标题），到下一个 H2 为止。"""
    m = re.search(r"^## %s\s*$" % re.escape(name), body, re.MULTILINE)
    if not m:
        return ""
    tail = body[m.end():]
    nxt = re.search(r"^## ", tail, re.MULTILINE)
    end = m.end() + nxt.start() if nxt else len(body)
    return body[m.start():end].rstrip()


def simplify(text):
    fm, body = split_doc(text)
    h1 = re.search(r"^# .+$", body, re.MULTILINE)
    if not h1:
        raise ValueError("缺 H1")
    first_h2 = re.search(r"^## .+$", body[h1.end():], re.MULTILINE)
    if not first_h2:
        raise ValueError("缺 H2 区块")
    lead_start = h1.end()
    lead_end = h1.end() + first_h2.start()
    lead = body[lead_start:lead_end].replace(NOTE, "").strip()
    if not lead:
        raise ValueError("概述段为空")

    source = section(body, "出处定位")
    related = section(body, "Related")
    if not source:
        raise ValueError("缺「出处定位」")
    if not related:
        raise ValueError("缺「Related」")
    if "CONTENT-BLOCKS:BEGIN" not in related:
        raise ValueError("Related 缺内容块标记")

    fm = re.sub(r"^updated:.*$", "updated: '%s'" % date.today().isoformat(), fm,
                count=1, flags=re.MULTILINE)
    new_body = "\n\n".join([h1.group(0), lead, NOTE, source, related]) + "\n"
    return "---\n" + fm + "\n---\n" + new_body, body


def concept_pages(wiki_dir, only):
    root = wiki_dir / "concepts"
    if not root.exists():
        raise SystemExit("concepts/ 不存在: %s" % root)
    for p in sorted(root.glob("*.md")):
        if only and p.stem != only:
            continue
        yield p


def cmd_plan(args):
    wiki_dir = Path(args.wiki_dir).resolve()
    rows = []
    for p in concept_pages(wiki_dir, args.only):
        text = p.read_text(encoding="utf-8")
        try:
            new, body = simplify(text)
        except ValueError as e:
            rows.append({"concept": p.stem, "error": str(e)})
            continue
        old_h2 = re.findall(r"^## (.+)$", body, re.MULTILINE)
        removed = [h for h in old_h2 if h not in ALLOWED]
        rows.append({
            "concept": p.stem,
            "old_lines": len(text.splitlines()),
            "new_lines": len(new.splitlines()),
            "removed": removed,
            "blocks": len(re.findall(r"\[\[([^\]]+)\]\]", section(body, "Related"))),
        })
    for r in rows:
        if r.get("error"):
            print("[ERR] %s: %s" % (r["concept"], r["error"]))
        else:
            print("%-36s %4d → %3d 行 ｜ 删除 %d 节 ｜ 块链接 %d" % (
                r["concept"], r["old_lines"], r["new_lines"], len(r["removed"]), r["blocks"]))
    bad = [r for r in rows if r.get("error")]
    print("\n概念页 %d 个，可简化 %d 个，异常 %d 个。" % (len(rows), len(rows) - len(bad), len(bad)))
    return 1 if bad else 0


def cmd_apply(args):
    wiki_dir = Path(args.wiki_dir).resolve()
    pages = list(concept_pages(wiki_dir, args.only))
    if not args.write:
        print("dry-run：未写任何文件。加 --write 执行。")
        for p in pages:
            try:
                new, _ = simplify(p.read_text(encoding="utf-8"))
                print("  将简化 %s（%d 行）" % (p.name, len(new.splitlines())))
            except ValueError as e:
                print("  [跳过] %s: %s" % (p.name, e))
        return 0

    stamp = date.today().strftime("%Y%m%d-%H%M%S")
    backup = wiki_dir.parent / ".state" / ("concept-backup-" + stamp)
    backup.mkdir(parents=True, exist_ok=True)
    written = 0
    for p in pages:
        try:
            new, _ = simplify(p.read_text(encoding="utf-8"))
        except ValueError as e:
            print("跳过 %s: %s" % (p.name, e))
            continue
        shutil.copy2(p, backup / p.name)
        write_text_lf(p, new)
        written += 1
    print("已简化 %d 个概念页；备份：%s" % (written, backup))
    return 0


def cmd_audit(args):
    wiki_dir = Path(args.wiki_dir).resolve()
    problems = []
    for p in concept_pages(wiki_dir, args.only):
        text = p.read_text(encoding="utf-8")
        fm, body = split_doc(text)
        h2 = re.findall(r"^## (.+)$", body, re.MULTILINE)
        bad = [h for h in h2 if h in FORBIDDEN]
        if bad:
            problems.append({"concept": p.stem, "type": "detailed_sections", "sections": bad})
        if NOTE not in body:
            problems.append({"concept": p.stem, "type": "missing_summary_note"})
        if "## 出处定位" not in body:
            problems.append({"concept": p.stem, "type": "missing_source"})
        if "CONTENT-BLOCKS:BEGIN" not in body:
            problems.append({"concept": p.stem, "type": "missing_block_links"})
    if args.json:
        print(json.dumps({"checked": sum(1 for _ in concept_pages(wiki_dir, args.only)),
                          "problems": problems}, ensure_ascii=False, indent=2))
    else:
        n = sum(1 for _ in concept_pages(wiki_dir, args.only))
        print("概念页审计：%d 页，问题 %d 个" % (n, len(problems)))
        for p in problems:
            print("  - %s: %s %s" % (p["concept"], p["type"], p.get("sections", "")))
    return 1 if problems else 0


def main():
    parser = argparse.ArgumentParser(description="Second Brain 概念页摘要化")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, fn, help_text in (("plan", cmd_plan, "预览简化结果"),
                                ("apply", cmd_apply, "写回概念页"),
                                ("audit", cmd_audit, "校验概念页是否只保留摘要")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--wiki-dir", required=True)
        p.add_argument("--only", default="")
        if name == "apply":
            p.add_argument("--write", action="store_true")
        if name == "audit":
            p.add_argument("--json", action="store_true")
        p.set_defaults(func=fn)
    args = parser.parse_args()
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
