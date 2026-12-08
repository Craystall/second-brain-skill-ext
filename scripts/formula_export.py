# -*- coding: utf-8 -*-
"""把 wiki 页面「计算公式」里的 Python 代码块导出为独立可执行脚本。

设计要点
--------
1. 输入：<wiki-dir>/**/*.md 中的 ```python 代码块，按 `### ` atom 切分；v1.5 起公式主要住在
   `blocks/formulas/<block_id>.md` 的 `## 内容`，旧概念页 `## 计算公式` 仍兼容；
2. 输出：每个 atom 一个 <func>.py，带 --func / --demo / --json 三种用法；
3. 契约：页面负责「公式写对」（符号表 + 函数 + 示例验算），本脚本只负责「搬出去」，
   不做任何改写与补全，保证脚本与页面同源；
4. 对账：写出 _index.json 与 <wiki-dir>/exports/formula-scripts.json，
   lint 的 formula_scripts 检查据此核对"页面里的公式是否都导出了"。

用法
----
    python formula_export.py --wiki-dir E:/wiki1/wiki
    python formula_export.py --wiki-dir E:/wiki1/wiki --out E:/wiki1/tools/formulas
    python formula_export.py --wiki-dir E:/wiki1/wiki --verify

--verify 会对每个导出脚本跑一次 --demo，非零退出即报错。
"""
from __future__ import annotations

import argparse
import ast
import json
import pathlib
import re
import subprocess
import sys

from io_utils import write_text_lf

SKIP_NAMES = {"index.md", "log.md", "conventions.md", "README.md"}
UNIT_RE = (
    r"(mm³|mm3|mm²|mm2|m/s|mm/s|mm/r|mm/齿|r/min|r/s|次/min|kW/\(mm³/s\)"
    r"|kW|N/mm²|N|mm|°|%|齿|kW·h|min|s|h|kg|g)"
)


# ---------------- 解析页面 ----------------

def split_atoms(text: str) -> list[tuple[str, str]]:
    """按 `### ` 切 atom；没有 atom 的页面整体作为一块。"""
    parts = re.split(r"(?m)^### ", text)
    if len(parts) <= 1:
        m = re.search(r"(?m)^#\s+(.+)$", text)
        return [((m.group(1).strip() if m else "page"), text)]
    out = []
    for p in parts[1:]:
        line, _, body = p.partition("\n")
        out.append((line.strip(), body))
    return out


def parse_symbol_table(body: str) -> dict[str, tuple[str, str, str]]:
    """读符号表：| 符号 | 含义 | 单位 | 角色(output/input) |。"""
    rows: dict[str, tuple[str, str, str]] = {}
    for line in body.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) < 4 or set(cells[0]) <= {"-"} or cells[0] in {"符号", "参数"}:
            continue
        rows[cells[0]] = (cells[1], cells[2], cells[3])
    return rows


def parse_args_doc(doc: str) -> dict[str, tuple[str, str | None, str | None]]:
    """从 docstring 的 Args: 段取 参数 → (说明, 符号, 单位)。"""
    m = re.search(r"Args:\s*(.*?)(?:\n\s*\n|Returns:|\Z)", doc, re.S)
    res: dict[str, tuple[str, str | None, str | None]] = {}
    if not m:
        return res
    for line in m.group(1).splitlines():
        mm = re.match(r"\s*(\w+)\s*:\s*(.+)", line)
        if not mm:
            continue
        name, sent = mm.group(1), mm.group(2).strip()
        sym = unit = None
        um = re.search(UNIT_RE, sent)
        if um:
            unit = um.group(1)
            sm = re.findall(r"[A-Za-z][A-Za-z0-9_]*", sent[: um.start()])
            if sm:
                sym = sm[-1]
        res[name] = (sent, sym, unit)
    return res


def parse_example(body: str) -> dict[str, float]:
    m = re.search(r"\*\*示例验算\*\*[：:]\s*(.+)", body)
    if not m:
        return {}
    vals: dict[str, float] = {}
    for sym, num in re.findall(r"([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(-?\d+(?:\.\d+)?)", m.group(1)):
        vals[sym] = float(num)
    return vals


def strip_demo(code: str) -> str:
    """删掉顶层演示语句（print/assert/独立调用），保留导入、函数与模块常量。"""
    tree = ast.parse(code)
    keep: set[int] = set()
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom, ast.FunctionDef,
                             ast.AsyncFunctionDef, ast.ClassDef, ast.Assign, ast.AnnAssign)):
            for i in range(node.lineno, (node.end_lineno or node.lineno) + 1):
                keep.add(i)
    lines = code.splitlines()
    return "\n".join(l for i, l in enumerate(lines, 1) if i in keep).strip("\n")


def literal_demo(tree: ast.Module, funcs: list[ast.FunctionDef]) -> dict[str, dict[str, float]]:
    """从原代码的示例调用里抓字面量实参，作为 --demo 的默认值。"""
    by_name = {f.name: f for f in funcs}
    got: dict[str, dict[str, float]] = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
            continue
        fobj = by_name.get(node.func.id)
        if not fobj:
            continue
        pnames = [a.arg for a in fobj.args.args]
        vals = []
        for a in node.args:
            if isinstance(a, ast.Constant) and isinstance(a.value, (int, float)):
                vals.append(float(a.value))
            else:
                vals = []
                break
        if vals and len(vals) >= len(pnames):
            got.setdefault(node.func.id, dict(zip(pnames, vals[: len(pnames)])))
    return got


# ---------------- 生成脚本 ----------------

def gen_atom(page_name: str, title: str, body: str,
             overrides: dict[str, dict[str, float]]) -> tuple[str | None, list[str]]:
    m = re.search(r"```python\n(.*?)```", body, re.S)
    if not m:
        return None, []
    code = m.group(1)
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        print(f"SKIP {page_name} / {title}: 代码块语法错误 {e}", file=sys.stderr)
        return None, []
    funcs = [n for n in tree.body if isinstance(n, ast.FunctionDef)]
    if not funcs:
        return None, []

    def grab(tag: str, default: str = "") -> str:
        mm = re.search(rf"\*\*{tag}\*\*[：:]\s*(.+)", body)
        return mm.group(1).strip() if mm else default

    clean_title = re.sub(r"（atom[：:]\s*formula）", "", title).strip()
    formula = grab("原式")
    source = grab("出处")
    example = grab("示例验算", "（无）")

    names = [f.name for f in funcs]
    ex_vals = parse_example(body)
    lit = literal_demo(tree, funcs)

    args_doc: dict[str, dict[str, tuple[str, str | None, str | None]]] = {}
    demo: dict[str, dict[str, float]] = {}
    int_params: dict[str, list[str]] = {}
    for f in funcs:
        d = parse_args_doc(ast.get_docstring(f) or "")
        for a in f.args.args:
            d.setdefault(a.arg, ("参数（见函数说明）", None, None))
        args_doc[f.name] = d
        dd: dict[str, float] = {}
        low = {k.lower(): v for k, v in ex_vals.items()}
        for p in f.args.args:
            meta = d.get(p.arg)
            if p.arg in ex_vals:
                dd[p.arg] = ex_vals[p.arg]
            elif meta and meta[1] and meta[1].lower() in low:
                dd[p.arg] = low[meta[1].lower()]
        dd.update(lit.get(f.name, {}))
        dd.update(overrides.get(f.name, {}))
        demo[f.name] = dd
        int_params[f.name] = [p.arg for p in f.args.args
                              if isinstance(p.annotation, ast.Name) and p.annotation.id == "int"]

    st = parse_symbol_table(body)
    outs = [s for s, (mn, u, role) in st.items() if role == "output"]
    out_unit = {names[i]: st[outs[i]][1] for i in range(min(len(names), len(outs)))}
    primary = names[0]

    usage = []
    for p in funcs[0].args.args:
        meta = args_doc[primary].get(p.arg)
        u = f"（{meta[2]}）" if meta and meta[2] else ""
        usage.append(f"--{p.arg.replace('_', '-')} <值>{u}")

    header = f'''#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""{clean_title}

原式：{formula}
出处：{source}

教材示例：{example}

用法
----
复现教材例题：
    python {primary}.py --demo
显式传参：
    python {primary}.py {' '.join(usage)}
查看参数含义与单位：
    python {primary}.py --help
"""

import argparse
import json
'''
    sanitized = {k: {kk: [x if x is not None else "" for x in vv] for kk, vv in v.items()}
                 for k, v in args_doc.items()}
    parts = [
        header,
        "\n", strip_demo(code), "\n\n",
        "FUNCS = {\n" + "\n".join(f"    {n!r}: {n}," for n in names) + "\n}\n",
        "OUT_LABEL = {\n" + "\n".join(f"    {n!r}: {n!r}," for n in names) + "\n}\n",
        "OUT_UNIT = " + repr(out_unit) + "\n",
        "INT_PARAMS = " + repr(int_params) + "\n",
        "ARGS_DOC = " + json.dumps(sanitized, ensure_ascii=False, indent=1) + "\n",
        "DEMO = " + json.dumps(demo, ensure_ascii=False, indent=1) + "\n",
        f"DEFAULT_FUNC = {primary!r}\n",
    ]
    cli = f'''

def build_parser():
    ap = argparse.ArgumentParser(
        description={clean_title!r},
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--func", choices=list(FUNCS), default=DEFAULT_FUNC,
                    help="选择函数（本文件含 %d 个）" % len(FUNCS))
    ap.add_argument("--demo", action="store_true", help="用教材示例数值填充未给定的参数")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出")
    seen = set()
    for _fname, params in ARGS_DOC.items():
        for pname, meta in params.items():
            if pname in seen:
                continue
            seen.add(pname)
            unit = (" [" + meta[2] + "]") if meta[2] else ""
            ap.add_argument("--" + pname.replace("_", "-"), dest=pname, type=float,
                            default=None, help=meta[0] + unit)
    return ap


def main(argv=None):
    import inspect
    args = build_parser().parse_args(argv)
    fname = args.func
    fn = FUNCS[fname]
    kwargs = {{}}
    for pname, param in inspect.signature(fn).parameters.items():
        val = getattr(args, pname, None)
        if val is None:
            val = DEMO.get(fname, {{}}).get(pname)
        if val is None:
            if param.default is not inspect._empty:
                continue
            raise SystemExit("缺少参数 --" + pname.replace("_", "-") + "（可加 --demo 复现教材例题）")
        if pname in INT_PARAMS.get(fname, []):
            val = int(round(val))
        kwargs[pname] = val
    result = fn(**kwargs)
    if args.json:
        print(json.dumps({{"function": fname, "inputs": kwargs, "result": result}},
                         ensure_ascii=False, indent=2, default=str))
    elif isinstance(result, dict):
        print(fname, json.dumps(result, ensure_ascii=False, default=str))
    else:
        unit = OUT_UNIT.get(fname, "")
        print("%s = %.6g %s" % (fname, result, unit))


if __name__ == "__main__":
    main()
'''
    return "".join(parts) + cli, missing_params(funcs, demo)


def missing_params(funcs: list[ast.FunctionDef],
                   demo: dict[str, dict[str, float]]) -> list[str]:
    """列出既无示例值、又无默认值的必填参数（--demo 会因此失败）。"""
    out = []
    for f in funcs:
        n_default = len(f.args.defaults)
        required = [a.arg for a in f.args.args[: len(f.args.args) - n_default]]
        for p in required:
            if p not in demo.get(f.name, {}):
                out.append(f"{f.name}.{p}")
    return out


# ---------------- 主流程 ----------------

def iter_pages(wiki_dir: pathlib.Path):
    for p in sorted(wiki_dir.rglob("*.md")):
        rel = p.relative_to(wiki_dir)
        if p.name in SKIP_NAMES:
            continue
        if rel.parts and rel.parts[0] in {"exports", ".trash", "trash"}:
            continue
        yield p


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="把 wiki 公式代码块导出为独立可执行脚本")
    ap.add_argument("--wiki-dir", required=True, help="wiki 目录（含 concepts/ 的那一层）")
    ap.add_argument("--out", default=None, help="输出目录，默认 <wiki 上级>/tools/formulas")
    ap.add_argument("--overrides", default=None,
                    help="可选：JSON 文件 {函数名: {参数: 值}}，补 --demo 默认值；"
                         "默认自动读取 <wiki-dir>/formula-overrides.json")
    ap.add_argument("--verify", action="store_true", help="导出后逐个跑 --demo 自检")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    wiki_dir = pathlib.Path(args.wiki_dir).expanduser().resolve()
    if not wiki_dir.is_dir():
        print(f"wiki 目录不存在: {wiki_dir}", file=sys.stderr)
        return 2
    out = pathlib.Path(args.out).expanduser().resolve() if args.out else wiki_dir.parent / "tools" / "formulas"
    out.mkdir(parents=True, exist_ok=True)

    overrides: dict[str, dict[str, float]] = {}
    kb_overrides = wiki_dir / "formula-overrides.json"
    if kb_overrides.exists():
        overrides.update(json.loads(kb_overrides.read_text(encoding="utf-8")))
    if args.overrides:
        overrides.update(json.loads(pathlib.Path(args.overrides).read_text(encoding="utf-8")))

    index, used, missing_all = [], set(), {}
    for page in iter_pages(wiki_dir):
        text = page.read_text(encoding="utf-8")
        for title, body in split_atoms(text):
            if "```python" not in body:
                continue
            src, missing = gen_atom(page.name, title, body, overrides)
            if not src:
                continue
            primary = re.search(r"def (\w+)\(", src).group(1)
            fname = primary if primary not in used else f"{page.stem.split('-')[0]}_{primary}"
            used.add(fname)
            path = out / f"{fname}.py"
            write_text_lf(path, src)
            rel_page = str(page.relative_to(wiki_dir))
            index.append({
                "file": path.name,
                "page": rel_page,
                "title": re.sub(r"（atom[：:]\s*formula）", "", title).strip(),
                "functions": list(dict.fromkeys(re.findall(r"^    '([\w]+)': ", src, re.M))),
            })
            if missing:
                missing_all[path.name] = missing
            if not args.quiet:
                print("wrote", path.name)

    write_text_lf(out / "_index.json", json.dumps(index, ensure_ascii=False, indent=1))
    registry = {"scripts_dir": str(out), "count": len(index), "scripts": index}
    reg_path = wiki_dir / "exports" / "formula-scripts.json"
    reg_path.parent.mkdir(parents=True, exist_ok=True)
    write_text_lf(reg_path, json.dumps(registry, ensure_ascii=False, indent=1))
    print(f"导出 {len(index)} 个脚本 -> {out}")
    print(f"登记表 -> {reg_path}")
    if missing_all:
        print("以下参数既无示例值也无默认值，--demo 会失败（可写入 <wiki-dir>/formula-overrides.json）：")
        for f, items in missing_all.items():
            print(f"  {f}: {', '.join(items)}")

    bad = 0
    if args.verify:
        for item in index:
            f = out / item["file"]
            r = subprocess.run([sys.executable, str(f), "--demo"],
                               capture_output=True, text=True)
            if r.returncode != 0:
                bad += 1
                print(f"FAIL {item['file']}: {(r.stderr or r.stdout).strip().splitlines()[-1:]}")
        print(f"自检完成：{len(index) - bad} 通过 / {bad} 失败")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
