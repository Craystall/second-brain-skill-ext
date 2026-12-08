#!/usr/bin/env python3
"""
Second Brain 确定性健康检查脚本。
用代码检测结构性问题，输出 JSON 供 /wiki lint 使用。

用法:
    python lint.py --wiki-dir /path/to/kb/wiki --raw-dir /path/to/kb/raw
    python lint.py --wiki-dir /path/to/kb/wiki --raw-dir /path/to/kb/raw --json
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
import json
from pathlib import Path
from collections import defaultdict

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fmparse  # noqa: E402  共享 frontmatter 解析（PyYAML 缺失时自动降级，门禁不因缺库失效）
import structure_extract as se  # noqa: E402  结构层校验单一实现，避免 lint 与提取脚本口径漂移

REQUIRED_FRONTMATTER = {"title", "type", "created", "updated", "tags"}
VALID_TYPES = {"source", "entity", "concept", "analysis", "domain", "overview", "conventions", "block", "outline"}
SPECIAL_PAGES = {"index.md", "log.md"}
CONTENT_DIRS = ("sources/", "entities/", "concepts/", "analyses/", "domains/", "outline/", "blocks/")

# 关系边类型（唯一真相见 SCHEMA.md「关系边类型枚举」；wikilink 仅由 graph_builder 生成）
EXPLICIT_RELATION_TYPES = {
    "belongs_to", "references", "computed_by", "parallel",
    "example_of", "prerequisite", "applied_in", "covers", "uses",
}
GRAPH_EDGE_TYPES = EXPLICIT_RELATION_TYPES | {"wikilink"}

# 页面固定章节顺序（与 SCHEMA.md「页面章节模板」一致）
SECTION_ORDER = {
    "source": ["来源信息", "核心内容", "章节导航树", "知识原子索引", "关键要点", "引用与数据", "结构化产物", "Related"],
    "entity": ["基本信息", "关键贡献", "出处定位", "Related"],
    "concept": ["出处定位", "Related"],
    "domain": ["范围", "成员", "关键知识", "出处定位", "Related"],
    "analysis": ["问题", "结论", "论证过程", "来源", "Related"],
    "block": ["块信息", "内容", "关联", "出处定位", "Related"],
    "outline": ["结构总表", "章节明细", "块统计", "Related"],
}
LOG_LINE_RE = re.compile(r"^## \[(\d{4}-\d{2}-\d{2})\] (init|ingest|query|lint|update|wipe|graph|review)\s*\|\s*\S")

# 由命令行参数设置
WIKI_DIR: Path
RAW_DIR: Path

# ---------- helpers ----------

def parse_frontmatter(filepath: Path) -> tuple[dict | None, str]:
    """返回 (frontmatter_dict, body_text)。解析失败返回 (None, full_text)。"""
    return fmparse.parse_frontmatter(filepath)


def extract_wikilinks(text: str) -> list[str]:
    """提取所有 [[target]] 或 [[target|alias]] 中的 target。"""
    return re.findall(r"\[\[([^\]|]+)(?:\|[^\]]+)?\]\]", text)


def resolve_wikilink(target: str) -> Path | None:
    """将 wikilink target 解析为 wiki/ 下的文件路径。"""
    for subdir in ["sources", "entities", "concepts", "analyses", "domains",
                   "outline", "blocks/texts", "blocks/figures", "blocks/tables",
                   "blocks/formulas", ""]:
        candidate = WIKI_DIR / subdir / f"{target}.md" if subdir else WIKI_DIR / f"{target}.md"
        if candidate.exists():
            return candidate
    return None


def get_wiki_pages() -> list[Path]:
    """获取所有 wiki 页面（排除 index/log、隐藏目录如 .trash/.obsidian、exports 目录）。"""
    pages = []
    for f in WIKI_DIR.rglob("*.md"):
        rel_parts = f.relative_to(WIKI_DIR).parts
        if any(p.startswith(".") or p == "exports" for p in rel_parts[:-1]):
            continue
        if f.name not in SPECIAL_PAGES:
            pages.append(f)
    return sorted(pages)


def page_id(filepath: Path) -> str:
    """从文件路径提取 wikilink 可用的 ID（如 concepts/memex.md → memex）。"""
    return filepath.stem


MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\(\s*(?:<([^>]+)>|([^)\s]+))")


def _local_image_target(page: Path, target: str) -> Path | None:
    """解析 Markdown 本地图片路径；远程/数据 URI 返回 None。"""
    target = target.strip().strip("\"'")
    if not target or target.startswith(("http://", "https://", "data:", "mailto:", "#")):
        return None
    if "://" in target:
        return None
    target = target.split("#", 1)[0].replace("\\", "/")
    candidates = [page.parent / target, WIKI_DIR.parent / target, WIKI_DIR / target]
    if target.startswith("assets/"):
        candidates.append(RAW_DIR / target)
    if target.startswith("/"):
        candidates.append(WIKI_DIR.parent / target.lstrip("/"))
    for candidate in candidates:
        if candidate.exists() and candidate.is_file():
            return candidate
    return candidates[0]


def check_duplicate_page_ids(pages: list[Path]) -> list[dict]:
    """P0: 页面 ID 必须全局唯一；同名 stem 会让 wikilink 与 page_map 静默覆盖。"""
    groups = defaultdict(list)
    for page in pages:
        groups[page_id(page)].append(page.relative_to(WIKI_DIR).as_posix())
    issues = []
    for pid, files in sorted(groups.items()):
        if len(files) > 1:
            issues.append({
                "level": "P0",
                "type": "duplicate_page_id",
                "file": files[0],
                "detail": f"页面 ID 重复: {pid} → {', '.join(files)}；wikilink 与 graph 会互相覆盖",
            })
    return issues


def check_image_assets(pages: list[Path]) -> list[dict]:
    """P1: wiki 页面引用的本地图片必须存在；远程图片不检查。"""
    issues = []
    for page in pages:
        text = page.read_text(encoding="utf-8")
        for match in MD_IMAGE_RE.finditer(text):
            target = match.group(1) or match.group(2) or ""
            resolved = _local_image_target(page, target)
            if resolved is None or resolved.exists():
                continue
            issues.append({
                "level": "P1",
                "type": "missing_image_asset",
                "file": page.relative_to(WIKI_DIR).as_posix(),
                "detail": f"图片不存在: {target}（解析为 {resolved}）",
            })
    return issues


# ---------- checks ----------

def check_broken_links(pages: list[Path]) -> list[dict]:
    """P0: 检查断链 — [[link]] 指向不存在的 wiki 页面。"""
    issues = []
    all_ids = {p.stem for p in pages}

    for page in pages:
        _, body = parse_frontmatter(page)
        full_text = page.read_text(encoding="utf-8")
        links = extract_wikilinks(full_text)
        for target in links:
            if target.startswith("raw/"):
                continue
            if target not in all_ids:
                issues.append({
                    "level": "P0",
                    "type": "broken_link",
                    "file": page.relative_to(WIKI_DIR).as_posix(),
                    "detail": f"[[{target}]] 指向不存在的页面",
                })
    return issues


def check_raw_wikilinks(pages: list[Path]) -> list[dict]:
    """P0: 检查 [[raw/...]] wikilinks — 应使用普通 Markdown 链接。"""
    issues = []
    for page in pages:
        text = page.read_text(encoding="utf-8")
        matches = re.findall(r"\[\[(raw/[^\]|]+)(?:\|[^\]]+)?\]\]", text)
        for m in matches:
            issues.append({
                "level": "P0",
                "type": "raw_wikilink",
                "file": page.relative_to(WIKI_DIR).as_posix(),
                "detail": f"[[{m}]] 应改为普通 Markdown 链接，避免图谱虚影节点",
            })
    return issues


def check_frontmatter(pages: list[Path]) -> list[dict]:
    """P0: 检查 frontmatter 完整性。"""
    issues = []
    for page in pages:
        fm, _ = parse_frontmatter(page)
        rel = page.relative_to(WIKI_DIR).as_posix()
        if fm is None:
            issues.append({
                "level": "P0",
                "type": "no_frontmatter",
                "file": rel,
                "detail": "缺少 YAML frontmatter",
            })
            continue
        missing = REQUIRED_FRONTMATTER - set(fm.keys())
        if missing:
            issues.append({
                "level": "P0",
                "type": "incomplete_frontmatter",
                "file": rel,
                "detail": f"缺少字段: {', '.join(sorted(missing))}",
            })
        if fm.get("type") and fm["type"] not in VALID_TYPES:
            issues.append({
                "level": "P1",
                "type": "invalid_type",
                "file": rel,
                "detail": f"type '{fm['type']}' 不在合法值 {VALID_TYPES} 中",
            })
    return issues


def check_unsupported_frontmatter_syntax(pages: list[Path]) -> list[dict]:
    """P1: SCHEMA 禁止的 YAML 形态（块标量、布尔词作键、前导零数字）。"""
    issues = []
    bool_key = re.compile(r"^(?:no|yes|on|off|true|false)\s*:", re.IGNORECASE)
    block_scalar = re.compile(r":\s*[|>][-+]?\s*(?:#.*)?$")
    leading_zero = re.compile(r":\s*0[0-7]+\s*(?:#.*)?$")
    for page in pages:
        text = page.read_text(encoding="utf-8")
        parts = fmparse.split_frontmatter(text)
        if not parts:
            continue
        fm_text, _ = parts
        rel = page.relative_to(WIKI_DIR).as_posix()
        for lineno, line in enumerate(fm_text.splitlines(), 1):
            stripped = line.lstrip()
            reason = ""
            if block_scalar.search(line):
                reason = "块标量 | / > 不在 SCHEMA 允许的子集内"
            elif bool_key.match(stripped):
                reason = "布尔词作键会被 YAML 1.1 解析成 true/false，必须禁止"
            elif leading_zero.search(line):
                reason = "前导零数字会被 YAML 1.1 当作八进制，必须禁止"
            if reason:
                issues.append({
                    "level": "P1",
                    "type": "unsupported_frontmatter_syntax",
                    "file": rel,
                    "detail": f"第 {lineno} 行：{reason}；请改用普通标量或加引号",
                })
    return issues


def check_index_consistency(pages: list[Path]) -> list[dict]:
    """P0: 检查 index.md 与实际文件的一致性。"""
    issues = []
    index_path = WIKI_DIR / "index.md"
    if not index_path.exists():
        issues.append({
            "level": "P0",
            "type": "missing_index",
            "file": "index.md",
            "detail": "index.md 不存在",
        })
        return issues

    index_text = index_path.read_text(encoding="utf-8")
    index_refs = set(re.findall(r"\]\(([^)]+\.md)\)", index_text))

    content_pages = set()
    for page in pages:
        rel = page.relative_to(WIKI_DIR).as_posix()
        if rel in ("overview.md",):
            continue
        if rel.startswith("blocks/"):
            continue  # 块页由四类目录 + block_tool find 编目，不塞进根 index
        if any(rel.startswith(d) for d in CONTENT_DIRS):
            content_pages.add(rel)

    for ref in index_refs:
        full_path = WIKI_DIR / ref
        if not full_path.exists() and ref != "overview.md":
            issues.append({
                "level": "P0",
                "type": "index_dangling",
                "file": "index.md",
                "detail": f"索引引用 {ref} 但文件不存在",
            })

    for rel in content_pages:
        if rel not in index_refs:
            issues.append({
                "level": "P0",
                "type": "index_missing",
                "file": "index.md",
                "detail": f"文件 {rel} 存在但未在索引中列出",
            })

    return issues


def check_bidirectional_links(pages: list[Path]) -> list[dict]:
    """P1: 检查双向链接 — 如果 A 的 Related 链接到 B，B 的 Related 也应链接到 A。"""
    issues = []
    related_links = {}
    page_map = {p.stem: p for p in pages}

    for page in pages:
        text = page.read_text(encoding="utf-8")
        pid = page.stem
        related_match = re.search(r"## Related\n(.*?)(?:\n## |\Z)", text, re.DOTALL)
        if not related_match:
            continue
        related_section = related_match.group(1)
        targets = extract_wikilinks(related_section)
        related_links[pid] = set(targets)

    checked = set()
    for pid, targets in related_links.items():
        for target in targets:
            pair = tuple(sorted([pid, target]))
            if pair in checked:
                continue
            checked.add(pair)

            if target in related_links and pid not in related_links[target]:
                if target in page_map:
                    issues.append({
                        "level": "P1",
                        "type": "missing_reverse_link",
                        "file": page_map[target].relative_to(WIKI_DIR).as_posix(),
                        "detail": f"Related 区块缺少到 [[{pid}]] 的反向链接（{pid} 已链接到此页）",
                    })

    return issues


def check_orphan_pages(pages: list[Path]) -> list[dict]:
    """P1: 检查孤岛页面 — 无任何入站引用（正文 wikilink / 显式 relations / parent / domains）。"""
    issues = []
    incoming = defaultdict(set)

    for page in pages:
        text = page.read_text(encoding="utf-8")
        pid = page.stem
        links = extract_wikilinks(text)
        for target in links:
            incoming[target].add(pid)
        # 显式关系边与层级归属同样是"入站引用"，否则只靠 relations 相连的页面会被误判为孤岛
        fm, _ = parse_frontmatter(page)
        if fm:
            if fm.get("parent"):
                incoming[str(fm["parent"])].add(pid)
            for r in (fm.get("relations") or []):
                if isinstance(r, dict) and r.get("to"):
                    incoming[str(r["to"])].add(pid)
            for d in (fm.get("domains") or []):
                if isinstance(d, str):
                    incoming[d].add(pid)

    for special in ("index.md", "overview.md"):
        sp = WIKI_DIR / special
        if sp.exists():
            for target in extract_wikilinks(sp.read_text(encoding="utf-8")):
                incoming[target].add(f"__{special}__")

    for page in pages:
        pid = page.stem
        rel = page.relative_to(WIKI_DIR).as_posix()
        if rel == "overview.md":
            continue
        real_incoming = {s for s in incoming.get(pid, set()) if not s.startswith("__")}
        if not real_incoming:
            issues.append({
                "level": "P1",
                "type": "orphan_page",
                "file": rel,
                "detail": f"孤岛页面，没有其他 wiki 页面链接到此",
            })

    return issues


def check_sources_field(pages: list[Path]) -> list[dict]:
    """P1: 检查 entity/concept 页面是否有 sources 字段。"""
    issues = []
    for page in pages:
        fm, _ = parse_frontmatter(page)
        if fm is None:
            continue
        ptype = fm.get("type", "")
        if ptype in ("entity", "concept") and not fm.get("sources"):
            issues.append({
                "level": "P1",
                "type": "missing_sources",
                "file": page.relative_to(WIKI_DIR).as_posix(),
                "detail": f"type={ptype} 但缺少 sources 字段（应标注引用的原始素材）",
            })
    return issues


LOCATOR_KEYS = {
    "source_loc", "source_chapter", "source_page", "source_timestamp",
    "source_locator", "source_print_page", "source_pdf_page",
}


def check_locator_field(pages: list[Path]) -> list[dict]:
    """P1: 检查 entity/concept 页面是否有出处定位字段（章节/页码/时间戳）。"""
    issues = []
    for page in pages:
        fm, _ = parse_frontmatter(page)
        if fm is None:
            continue
        ptype = fm.get("type", "")
        if ptype in ("entity", "concept") and not any(k in fm for k in LOCATOR_KEYS):
            issues.append({
                "level": "P1",
                "type": "missing_locator",
                "file": page.relative_to(WIKI_DIR).as_posix(),
                "detail": f"type={ptype} 但缺少出处定位字段（source_loc 或 source_chapter/source_page 等）",
            })
    return issues


# ---------- main ----------


# ---------- ingest sidecar / atom / markup checks ----------

SIDECAR_REQUIRED = {
    "schema_version", "ingest_meta", "source", "pages",
    "atoms", "formulas", "tables", "figures", "relations",
}


def check_json_sidecars() -> list[dict]:
    """P0/P1: 校验 wiki/exports/*.json sidecar 结构、页面引用与公式代码可编译。"""
    issues = []
    exports_dir = WIKI_DIR / "exports"
    if not exports_dir.exists():
        return issues
    for jf in sorted(exports_dir.glob("*.json")):
        if jf.name in {"graph.json", "formula-scripts.json"}:
            continue  # 关系图由 check_graph 校验；脚本登记表由 check_formula_scripts 校验，均非素材 sidecar
        rel = jf.relative_to(WIKI_DIR).as_posix()
        try:
            data = json.loads(jf.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            issues.append({"level": "P0", "type": "invalid_sidecar_json", "file": rel, "detail": f"JSON 解析失败: {e}"})
            continue
        if not isinstance(data, dict):
            issues.append({"level": "P0", "type": "invalid_sidecar_json", "file": rel, "detail": "sidecar 顶层不是对象"})
            continue
        missing = SIDECAR_REQUIRED - set(data.keys())
        if missing:
            issues.append({"level": "P1", "type": "sidecar_missing_keys", "file": rel, "detail": f"缺少字段: {', '.join(sorted(missing))}"})
        for page in data.get("pages", []):
            fpath = page.get("file")
            if not fpath:
                continue
            if not (WIKI_DIR / fpath).exists():
                issues.append({"level": "P1", "type": "sidecar_dangling_page", "file": rel, "detail": f"pages[].file 指向不存在的页面: {fpath}"})
        for formula in data.get("formulas", []):
            code = (formula.get("python") or {}).get("code", "")
            fid = formula.get("formula_id", "?")
            if not code.strip():
                issues.append({"level": "P1", "type": "formula_missing_code", "file": rel, "detail": f"公式 {fid} 缺少 python.code"})
                continue
            try:
                compile(code, f"<{fid}>", "exec")
            except SyntaxError as e:
                issues.append({"level": "P1", "type": "formula_code_syntax", "file": rel, "detail": f"公式 {fid} Python 代码语法错误: {e}"})
        # relations[].type 边类型枚举（1.0 旧 sidecar 缺 type 降级为 P2）
        for r in data.get("relations", []):
            if not isinstance(r, dict):
                issues.append({"level": "P1", "type": "sidecar_invalid_relation", "file": rel, "detail": f"relations 项不是对象: {r}"})
                continue
            rtype = r.get("type")
            if rtype is None:
                issues.append({"level": "P2", "type": "sidecar_relation_without_type", "file": rel,
                               "detail": f"关系 {r.get('from')}→{r.get('to')} 缺少 type（schema 1.1 要求边类型枚举）"})
            elif rtype not in EXPLICIT_RELATION_TYPES:
                issues.append({"level": "P1", "type": "sidecar_invalid_relation_type", "file": rel,
                               "detail": f"关系边类型 '{rtype}' 不在枚举 {sorted(EXPLICIT_RELATION_TYPES)} 中"})
        # 源材料腐化检测：ingest_meta.raw_sha256 与当前 raw 文件哈希对账
        meta = data.get("ingest_meta") or {}
        raw_file = meta.get("raw_file")
        expected_sha = meta.get("raw_sha256")
        if raw_file:
            raw_path = (WIKI_DIR.parent / raw_file).resolve()
            if not raw_path.exists():
                issues.append({"level": "P1", "type": "sidecar_raw_missing", "file": rel,
                               "detail": f"ingest_meta.raw_file 指向的原始素材不存在: {raw_file}"})
            elif expected_sha:
                actual = hashlib.sha256(raw_path.read_bytes()).hexdigest()
                if actual.lower() != str(expected_sha).lower():
                    issues.append({"level": "P1", "type": "source_drift", "file": rel,
                                   "detail": f"原始素材已变更（sha256 不一致），sidecar 与页面可能腐化，建议增量重收录: {raw_file}"})
    return issues


def check_formula_python_blocks(pages: list[Path]) -> list[dict]:
    """P1: 公式块页（以及旧版含「计算公式」小节的概念页）应给出可运行 Python 代码块。"""
    issues = []
    for page in pages:
        text = page.read_text(encoding="utf-8")
        rel = page.relative_to(WIKI_DIR).as_posix()
        if rel.startswith("blocks/formulas/") and "```python" not in text:
            issues.append({
                "level": "P1",
                "type": "formula_block_without_python",
                "file": rel,
                "detail": "公式块页缺少 ```python 可运行实现",
            })
        if "## 计算公式" in text and "```python" not in text:
            issues.append({
                "level": "P1",
                "type": "formula_without_python",
                "file": rel,
                "detail": "页面含计算公式小节但缺少 ```python 代码块",
            })
    return issues


def _formula_atom_count(text: str) -> int:
    """页面里"带 ```python 的 atom"数量，与 formula_export 的导出口径一致。"""
    py_atoms = len(re.findall(r"(?m)^### [^\n]*\n(?:(?!\n### )[\s\S])*?```python", text))
    head = re.split(r"(?m)^### ", text, maxsplit=1)[0]
    if "```python" in head and py_atoms:
        pass
    return py_atoms if py_atoms else (1 if "```python" in text else 0)


def check_formula_scripts(pages: list[Path]) -> list[dict]:
    """P1: 页面公式块与导出脚本库对账（exports/formula-scripts.json 由 formula_export.py 写入）。"""
    issues = []
    registry = WIKI_DIR / "exports" / "formula-scripts.json"
    formula_pages = [p for p in pages
                     if "```python" in p.read_text(encoding="utf-8")
                     and not p.relative_to(WIKI_DIR).as_posix().startswith("blocks/")]
    if not formula_pages:
        return issues
    if not registry.exists():
        issues.append({
            "level": "P2",
            "type": "formula_scripts_absent",
            "file": "exports/formula-scripts.json",
            "detail": f"{len(formula_pages)} 个页面含公式代码块但尚未导出脚本库，跑 scripts/formula_export.py 生成",
        })
        return issues
    try:
        data = json.loads(registry.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        issues.append({"level": "P1", "type": "formula_scripts_broken",
                       "file": "exports/formula-scripts.json", "detail": f"登记表不是合法 JSON: {e}"})
        return issues

    scripts_dir = Path(data.get("scripts_dir", ""))
    by_page: dict[str, int] = defaultdict(int)
    for item in data.get("scripts", []):
        by_page[item.get("page", "")] += 1
        fpath = scripts_dir / item.get("file", "")
        if scripts_dir and not fpath.exists():
            issues.append({"level": "P1", "type": "formula_script_missing", "file": item.get("page", ""),
                           "detail": f"登记表指向的脚本不存在: {item.get('file')}（脚本库可能被移动或删除了）"})

    for page in formula_pages:
        rel = page.relative_to(WIKI_DIR).as_posix()
        expect = _formula_atom_count(page.read_text(encoding="utf-8"))
        got = by_page.get(rel, 0)
        if expect > got:
            issues.append({
                "level": "P1",
                "type": "formula_script_out_of_sync",
                "file": rel,
                "detail": f"页面有 {expect} 个公式 atom，脚本库只登记 {got} 个；重新跑 formula_export.py",
            })
    return issues


def check_html_markup(pages: list[Path]) -> list[dict]:
    """P2: HTML 表格 / 图示 / SVG 语义完整性。"""
    issues = []
    for page in pages:
        text = page.read_text(encoding="utf-8")
        rel = page.relative_to(WIKI_DIR).as_posix()
        if "<table" in text and "<caption" not in text:
            issues.append({"level": "P2", "type": "table_without_caption", "file": rel, "detail": "HTML <table> 缺少 <caption>（表号 + 表名 + 出处）"})
        if "<figure" in text and "<figcaption" not in text:
            issues.append({"level": "P2", "type": "figure_without_caption", "file": rel, "detail": "HTML <figure> 缺少 <figcaption>（图号 + 图名 + 出处）"})
        for tag in re.findall(r"<svg\b[^>]*>", text):
            if "aria-label" not in tag:
                issues.append({"level": "P2", "type": "svg_without_label", "file": rel, "detail": "内联 SVG 缺少 aria-label 说明"})
                break
    return issues


# ---------- 层级树 / 关系图 checks ----------

def check_tree_fields(pages: list[Path]) -> list[dict]:
    """P0/P1/P2: frontmatter 层级树字段与显式关系边合法性。"""
    issues = []
    all_ids = {p.stem for p in pages}
    fm_by_id: dict[str, dict] = {}
    for page in pages:
        fm, _ = parse_frontmatter(page)
        if fm:
            fm_by_id[page.stem] = fm

    for page in pages:
        fm = fm_by_id.get(page.stem)
        if not fm:
            continue
        rel = page.relative_to(WIKI_DIR).as_posix()
        pid = page.stem
        parent = fm.get("parent")
        if parent:
            if parent not in all_ids:
                issues.append({"level": "P1", "type": "tree_parent_missing", "file": rel,
                               "detail": f"parent '{parent}' 指向不存在的页面"})
            elif parent == pid:
                issues.append({"level": "P0", "type": "tree_cycle", "file": rel, "detail": "parent 指向自身"})
            else:
                missing = [k for k in ("path", "level") if k not in fm]
                if missing:
                    issues.append({"level": "P2", "type": "tree_fields_incomplete", "file": rel,
                                   "detail": f"有 parent 但缺少 {', '.join(missing)} 字段"})
                pfm = fm_by_id.get(parent, {})
                lv, plv = fm.get("level"), pfm.get("level")
                if isinstance(lv, int) and isinstance(plv, int) and lv != plv + 1:
                    issues.append({"level": "P2", "type": "tree_level_mismatch", "file": rel,
                                   "detail": f"level={lv} 应为父页面 level+1={plv + 1}"})
                # 沿 parent 链检测环
                seen, cur = {pid}, parent
                while cur in fm_by_id:
                    if cur in seen:
                        issues.append({"level": "P0", "type": "tree_cycle", "file": rel,
                                       "detail": f"parent 链存在环: {' → '.join(list(seen))}"})
                        break
                    seen.add(cur)
                    cur = fm_by_id[cur].get("parent")

        rels = fm.get("relations")
        if rels is None:
            continue
        if not isinstance(rels, list):
            issues.append({"level": "P1", "type": "invalid_relations", "file": rel, "detail": "relations 字段不是列表"})
            continue
        for r in rels:
            if not isinstance(r, dict) or not r.get("to"):
                issues.append({"level": "P1", "type": "invalid_relation", "file": rel, "detail": f"关系项缺 to: {r}"})
                continue
            target = str(r["to"])
            if target not in all_ids:
                issues.append({"level": "P1", "type": "relation_target_missing", "file": rel,
                               "detail": f"relations.to '{target}' 指向不存在的页面"})
            rtype = r.get("type")
            if rtype is None:
                issues.append({"level": "P2", "type": "relation_without_type", "file": rel,
                               "detail": f"关系 {pid}→{target} 缺少 type（应使用边类型枚举）"})
            elif rtype not in EXPLICIT_RELATION_TYPES:
                issues.append({"level": "P1", "type": "invalid_relation_type", "file": rel,
                               "detail": f"边类型 '{rtype}' 不在枚举 {sorted(EXPLICIT_RELATION_TYPES)} 中"})
    return issues


def check_graph(pages: list[Path]) -> list[dict]:
    """P0/P1/P2: graph.json 存在性、结构、边白名单、端点、数量对账与时效。"""
    issues = []
    content_pages = [p for p in pages
                     if p.relative_to(WIKI_DIR).as_posix().startswith(CONTENT_DIRS)]
    graph_path = WIKI_DIR / "exports" / "graph.json"
    if not graph_path.exists():
        if content_pages:
            issues.append({"level": "P1", "type": "graph_missing", "file": "exports/graph.json",
                           "detail": "关系图未构建，运行 scripts/graph_builder.py --wiki-dir <KB_WIKI> --html"})
        return issues
    try:
        graph = json.loads(graph_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        issues.append({"level": "P0", "type": "invalid_graph_json", "file": "exports/graph.json",
                       "detail": f"JSON 解析失败: {e}（图是派生产物，可直接重跑 graph_builder.py）"})
        return issues
    if not isinstance(graph, dict):
        issues.append({"level": "P0", "type": "invalid_graph_json", "file": "exports/graph.json", "detail": "顶层不是对象"})
        return issues
    missing = {"schema_version", "nodes", "edges"} - set(graph.keys())
    if missing:
        issues.append({"level": "P1", "type": "graph_missing_keys", "file": "exports/graph.json",
                       "detail": f"缺少字段: {', '.join(sorted(missing))}"})
    nodes = graph.get("nodes", [])
    edges = graph.get("edges", [])
    node_ids = {n.get("id") for n in nodes if isinstance(n, dict)}
    for n in nodes:
        if isinstance(n, dict) and n.get("file") and not (WIKI_DIR / n["file"]).exists():
            issues.append({"level": "P1", "type": "graph_dangling_node", "file": "exports/graph.json",
                           "detail": f"节点 {n.get('id')} 的 file 不存在: {n['file']}（重跑 graph_builder.py）"})
        if isinstance(n, dict) and n.get("scope") == "block" and n.get("owner") not in node_ids:
            issues.append({"level": "P1", "type": "graph_block_owner_missing", "file": "exports/graph.json",
                           "detail": f"块节点 {n.get('id')} 的 owner={n.get('owner')!r} 不在节点集中"})
    for e in edges:
        if not isinstance(e, dict):
            issues.append({"level": "P1", "type": "graph_invalid_edge", "file": "exports/graph.json", "detail": f"边不是对象: {e}"})
            continue
        etype = e.get("type")
        if etype not in GRAPH_EDGE_TYPES:
            issues.append({"level": "P1", "type": "graph_invalid_edge_type", "file": "exports/graph.json",
                           "detail": f"边 {e.get('from')}→{e.get('to')} 类型 '{etype}' 不在白名单"})
        if e.get("from") not in node_ids or e.get("to") not in node_ids:
            issues.append({"level": "P0", "type": "graph_dangling_edge", "file": "exports/graph.json",
                           "detail": f"边端点不在节点集中: {e.get('from')}→{e.get('to')}"})
    page_ids = {p.stem for p in content_pages}
    # 原子节点（scope=atom）与虚拟块节点（scope=block）不参与页面级数量对账
    page_node_ids = {n.get("id") for n in nodes
                     if isinstance(n, dict) and n.get("scope") not in ("atom", "block")}
    if page_ids != page_node_ids:
        missing_n = sorted(page_ids - page_node_ids)
        extra_n = sorted(page_node_ids - page_ids)
        issues.append({"level": "P1", "type": "graph_count_mismatch", "file": "exports/graph.json",
                       "detail": f"图与页面数量对账不一致：图中缺失 {len(missing_n)} 页 {missing_n[:5]}，多余 {len(extra_n)} 页 {extra_n[:5]}（重跑 graph_builder.py）"})
    if content_pages:
        newest = max(p.stat().st_mtime for p in content_pages)
        if graph_path.stat().st_mtime < newest:
            issues.append({"level": "P2", "type": "graph_stale", "file": "exports/graph.json",
                           "detail": "graph.json 早于最新页面修改时间，建议重跑 graph_builder.py"})
    return issues


def check_review_status(pages: list[Path]) -> list[dict]:
    """P2: 语义评审时效 — reviewed 日期早于 updated 视为待复审。"""
    issues = []
    for page in pages:
        fm, _ = parse_frontmatter(page)
        if not fm:
            continue
        reviewed, updated = fm.get("reviewed"), fm.get("updated")
        if reviewed and updated and str(reviewed) < str(updated):
            issues.append({"level": "P2", "type": "review_outdated", "file": page.relative_to(WIKI_DIR).as_posix(),
                           "detail": f"reviewed={reviewed} 早于 updated={updated}，内容变更后未复审"})
    return issues


# ---------- 原子关系 / 覆盖率 / 格式契约 checks ----------

def check_atom_relations() -> list[dict]:
    """P1/P2: 原子级关系是否落地 — 判断轮应给 atom 出边（SCHEMA「知识原子规范」）。"""
    issues = []
    exports = WIKI_DIR / "exports"
    if not exports.exists():
        return issues
    for jf in sorted(exports.glob("*.json")):
        if jf.name == "graph.json":
            continue
        try:
            data = json.loads(jf.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        atoms = [a for a in data.get("atoms", []) if isinstance(a, dict)]
        if not atoms:
            continue
        with_rel = sum(1 for a in atoms if a.get("relations"))
        ratio = with_rel / len(atoms)
        rel = jf.relative_to(WIKI_DIR).as_posix()
        if with_rel == 0:
            issues.append({"level": "P1", "type": "atom_relations_empty", "file": rel,
                           "detail": f"{len(atoms)} 个原子全部没有 relations，原子级关系图未落地（判断轮需为 atom 出边，见 SCHEMA「判断轮」）"})
        elif ratio < 0.5:
            issues.append({"level": "P2", "type": "atom_relations_sparse", "file": rel,
                           "detail": f"仅 {with_rel}/{len(atoms)}（{ratio:.0%}）个原子带 relations，覆盖率偏低"})
    return issues


def check_coverage() -> list[dict]:
    """P1: 收录覆盖率对账 — sidecar 记录的公式/表格/图示数量 vs 页面实际承载数量。"""
    issues = []
    exports = WIKI_DIR / "exports"
    if not exports.exists():
        return issues
    for jf in sorted(exports.glob("*.json")):
        if jf.name == "graph.json":
            continue
        try:
            data = json.loads(jf.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        page_files = [pg.get("file") for pg in data.get("pages", []) if pg.get("file")]
        texts = []
        for f in page_files:
            p = WIKI_DIR / f
            if p.exists():
                texts.append(p.read_text(encoding="utf-8"))
        if not texts:
            continue
        blob = "\n".join(texts)
        rel = jf.relative_to(WIKI_DIR).as_posix()
        pairs = [
            ("公式", len(data.get("formulas", [])), len(re.findall(r"```python", blob)), "python 代码块"),
            ("表格", len(data.get("tables", [])), len(re.findall(r"<table\b", blob)), "HTML <table>"),
            ("图示", len(data.get("figures", [])), len(re.findall(r"<figure\b", blob)), "HTML <figure>"),
        ]
        for label, recorded, actual, carrier in pairs:
            if recorded and actual < recorded:
                issues.append({"level": "P1", "type": "coverage_gap", "file": rel,
                               "detail": f"sidecar 记录 {recorded} 个{label}，页面仅承载 {actual} 个{carrier}，可能漏收录"})
    return issues


def _iter_sidecars():
    """遍历素材 sidecar（跳过派生产物 graph.json / formula-scripts.json）。"""
    exports = WIKI_DIR / "exports"
    if not exports.exists():
        return
    for jf in sorted(exports.glob("*.json")):
        if jf.name in {"graph.json", "formula-scripts.json"}:
            continue
        try:
            data = json.loads(jf.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        if isinstance(data, dict):
            yield jf, data


def check_structure() -> list[dict]:
    """P1/P2: 结构层（章 → 节 → 页）完整性与页覆盖率对账。

    校验实现复用 structure_extract.validate_structure，保证 lint 与提取脚本
    同一口径（页序列无缺页/重复、章/节区间连续、块全部挂页、图号表号连续）。
    """
    issues = []
    for jf, data in _iter_sidecars():
        rel = jf.relative_to(WIKI_DIR).as_posix()
        structure = data.get("structure")
        if not structure:
            raw = str((data.get("source") or {}).get("raw_file") or "")
            if raw.lower().endswith(".pdf"):
                issues.append({"level": "P1", "type": "structure_absent", "file": rel,
                               "detail": "PDF 素材缺 structure 层，跑 scripts/structure_extract.py build --write"})
            continue
        for i in se.validate_structure(data, structure):
            i["file"] = rel
            issues.append(i)
    return issues


def check_block_registry(pages: list[Path]) -> list[dict]:
    """P1/P2: 内容块登记与块页一致性（form/owner/source_loc/块页归属）。"""
    issues = []
    all_ids: dict[str, str] = {}
    for jf, data in _iter_sidecars():
        rel = jf.relative_to(WIKI_DIR).as_posix()
        # 素材是否声明了页码范围：为空即「素材无页码」，此时才允许「位置不可考」降级
        _pr = (data.get("source") or {}).get("page_range") or {}
        no_pages = not str(_pr.get("pdf") or "").strip() and not str(_pr.get("print") or "").strip()
        for form, coll, key in (("figure", "figures", "figure_id"),
                                ("table", "tables", "table_id"),
                                ("formula", "formulas", "formula_id")):
            for b in data.get(coll, []):
                bid = b.get(key)
                if not bid:
                    continue
                all_ids[bid] = form
        # 物理分类后文本原子也各自成页；已被图/表/公式占用的 ID 不重复登记
        for a in data.get("atoms", []):
            aid = a.get("atom_id")
            if aid and aid not in all_ids:
                all_ids[aid] = "text"
        # owner 可显式写 owner_page，也可由 chunk id 前缀（<owner>__<slug>）推导；
        # 公式由 atom_id 前缀或页面字段归属，故只对图/表强制要求。
        untyped = 0
        unlocated = 0
        for form, coll in (("figure", "figures"), ("table", "tables")):
            for b in data.get(coll, []):
                bid = b.get("figure_id") or b.get("table_id")
                owner = b.get("owner_page") or b.get("owner")
                if not owner and bid and "__" in bid:
                    owner = bid.split("__", 1)[0]
                if not owner:
                    issues.append({"level": "P1", "type": "block_owner_missing", "file": rel,
                                   "detail": "%s %s 缺 owner_page，未挂到承载页" % (form, bid)})
                span = se.pdf_span(b.get("source_loc") or {})
                if not span:
                    # 素材本身无页码时，SCHEMA 允许「位置不可考」而不编造页码：
                    # 这种降级是合规的，只汇总为 P2 提示；素材有页码却写「不可考」
                    # 仍判 P1，不给偷懒留后门。
                    if no_pages and se.is_unascertainable(b.get("source_loc") or {}):
                        unlocated += 1
                    else:
                        issues.append({"level": "P1", "type": "block_page_missing", "file": rel,
                                       "detail": "%s %s 的 source_loc 缺 PDF 页码" % (form, bid)})
                rels = b.get("relations")
                if isinstance(rels, list):
                    untyped += sum(1 for r in rels if isinstance(r, str))
                    for r in rels:
                        if isinstance(r, dict):
                            if not r.get("to"):
                                issues.append({"level": "P1", "type": "block_relation_invalid", "file": rel,
                                               "detail": "%s %s 的关系项缺 to: %r" % (form, bid, r)})
                            elif r.get("type") and r["type"] not in EXPLICIT_RELATION_TYPES:
                                issues.append({"level": "P1", "type": "block_relation_invalid", "file": rel,
                                               "detail": "%s %s 边类型 '%s' 不在枚举中" % (form, bid, r["type"])})
        if untyped:
            issues.append({"level": "P2", "type": "block_relations_untyped", "file": rel,
                           "detail": "%d 条块关系仍是自由文本（schema 1.3 要求 {to,type,note}，无法入图）" % untyped})
        if unlocated:
            issues.append({"level": "P2", "type": "block_page_unascertainable", "file": rel,
                           "detail": "%d 个图/表标注「位置不可考」（素材无页码范围），无法做页级定位" % unlocated})

    # 块页一致性：blocks/<form>/<block_id>.md
    page_ids = {p.stem for p in pages}
    for page in pages:
        rel = page.relative_to(WIKI_DIR).as_posix()
        if not rel.startswith("blocks/"):
            continue
        fm, _ = parse_frontmatter(page)
        if not fm:
            issues.append({"level": "P0", "type": "block_page_frontmatter", "file": rel,
                           "detail": "块页 frontmatter 解析失败"})
            continue
        if fm.get("type") != "block":
            issues.append({"level": "P1", "type": "block_page_type", "file": rel,
                           "detail": "blocks/ 下页面 type 应为 block，实际为 %r" % fm.get("type")})
        bid, owner = fm.get("block_id"), fm.get("owner")
        if not bid:
            issues.append({"level": "P1", "type": "block_page_id_missing", "file": rel, "detail": "缺 block_id"})
        elif bid not in all_ids:
            issues.append({"level": "P1", "type": "block_page_unknown_block", "file": rel,
                           "detail": "block_id %s 不在任何 sidecar 的块登记中" % bid})
        if not owner:
            issues.append({"level": "P1", "type": "block_page_owner_missing", "file": rel, "detail": "缺 owner"})
        elif owner not in page_ids:
            issues.append({"level": "P1", "type": "block_page_owner_missing", "file": rel,
                           "detail": "owner %s 不是本库页面" % owner})
        elif fm.get("parent") != owner:
            issues.append({"level": "P2", "type": "block_page_parent", "file": rel,
                           "detail": "parent 应为承载页 %s，实际 %r" % (owner, fm.get("parent"))})
        if not any(k in fm for k in LOCATOR_KEYS):
            issues.append({"level": "P1", "type": "block_page_locator_missing", "file": rel,
                           "detail": "块页缺出处定位字段"})
    return issues


def check_log_format() -> list[dict]:
    """P2: log.md 条目格式 — `## [YYYY-MM-DD] <operation> | <title>`，保证 grep 可解析。"""
    issues = []
    log_path = WIKI_DIR / "log.md"
    if not log_path.exists():
        issues.append({"level": "P2", "type": "missing_log", "file": "log.md", "detail": "log.md 不存在"})
        return issues
    for line in log_path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("## "):
            continue
        if not LOG_LINE_RE.match(line.strip()):
            issues.append({"level": "P2", "type": "log_format", "file": "log.md",
                           "detail": f"条目格式不合规（应为 `## [YYYY-MM-DD] <op> | <title>`）: {line.strip()[:60]}"})
    return issues


def check_index_format(pages: list[Path]) -> list[dict]:
    """P2: index.md 条目格式 — `- [标题](path.md) — 一句话摘要`。"""
    issues = []
    index_path = WIKI_DIR / "index.md"
    if not index_path.exists():
        return issues
    has_section = False
    for line in index_path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s.startswith("## "):
            has_section = True
        if not s.startswith("- ["):
            continue
        if not re.search(r"\]\([^)]+\.md\)", s):
            issues.append({"level": "P2", "type": "index_entry_format", "file": "index.md",
                           "detail": f"条目缺少 .md 相对链接: {s[:60]}"})
        elif not re.search(r"\]\([^)]+\.md\)\s*[—-]\s*\S", s):
            issues.append({"level": "P2", "type": "index_entry_format", "file": "index.md",
                           "detail": f"条目缺少「— 摘要」描述: {s[:60]}"})
    if not has_section:
        issues.append({"level": "P2", "type": "index_no_section", "file": "index.md",
                       "detail": "index.md 未按类别分节（缺少 `## <类别>` 标题）"})
    return issues


def check_path_format(pages: list[Path]) -> list[dict]:
    """P2: 层级路径格式 — 用 / 分隔、无首尾斜杠、段数与 level 一致。"""
    issues = []
    for page in pages:
        fm, _ = parse_frontmatter(page)
        if not fm:
            continue
        path, level = fm.get("path"), fm.get("level")
        if not path:
            continue
        rel = page.relative_to(WIKI_DIR).as_posix()
        text = str(path)
        if text.startswith("/") or text.endswith("/") or "//" in text:
            issues.append({"level": "P2", "type": "path_format", "file": rel,
                           "detail": f"path 首尾不应有斜杠且不得出现空段: {text}"})
            continue
        segs = [s for s in text.split("/") if s.strip()]
        if isinstance(level, int):
            # 根页面（level 0）path 可留空或只写自身标题；其余 level 即路径深度
            ok = (len(segs) in (0, 1)) if level == 0 else (len(segs) == level)
            if not ok:
                issues.append({"level": "P2", "type": "path_level_mismatch", "file": rel,
                               "detail": f"path 有 {len(segs)} 段但 level={level}（level≥1 时应相等；level=0 时应为空或 1 段）"})
    return issues


def check_section_order(pages: list[Path]) -> list[dict]:
    """P2: 页面固定章节顺序（SCHEMA「页面章节模板」：可省略，不可乱序、不可自造同义章节名）。"""
    issues = []
    for page in pages:
        fm, body = parse_frontmatter(page)
        if not fm:
            continue
        ptype = fm.get("type")
        allowed = SECTION_ORDER.get(ptype)
        if not allowed:
            continue
        rel = page.relative_to(WIKI_DIR).as_posix()
        heads = [h.strip() for h in re.findall(r"^## (.+)$", body, re.M)]
        known = [h for h in heads if h in allowed]
        idx = [allowed.index(h) for h in known]
        if idx != sorted(idx):
            issues.append({"level": "P2", "type": "section_order", "file": rel,
                           "detail": f"章节顺序不符合 {ptype} 模板（期望 {' → '.join(allowed)}），实际 {known}"})
        unknown = [h for h in heads if h not in allowed]
        if unknown:
            issues.append({"level": "P2", "type": "section_unknown", "file": rel,
                           "detail": f"出现模板外章节名 {unknown}（应并入固定章节，不得自造同义章节）"})
    return issues


def check_domain_layer(pages: list[Path]) -> list[dict]:
    """P1/P2: 主题域层存在性与完整性 — 多素材无域层会导致检索碎片化。

    校验四件事：
    1. 域页存在性（素材 ≥ 2 且无域页 → P1）
    2. 域页自身合规（type=domain、有「## 成员」）
    3. 页面 `domains` 引用有效（指向真实存在的域页）
    4. 域页「## 成员」清单与页面 `domains` 声明**双向一致**（这是最容易漂移的一处）
    """
    issues = []
    domain_pages = [p for p in pages if p.relative_to(WIKI_DIR).as_posix().startswith("domains/")]
    source_pages = [p for p in pages if p.relative_to(WIKI_DIR).as_posix().startswith("sources/")]
    if not domain_pages:
        if len(source_pages) >= 2:
            issues.append({"level": "P1", "type": "domain_layer_missing", "file": "domains/",
                           "detail": f"已有 {len(source_pages)} 份素材但无主题域页面，跨素材主题无法聚合、检索只能逐素材下钻（见 SCHEMA「主题域」）"})
        return issues

    domain_ids = {p.stem for p in domain_pages}
    declared: dict[str, set[str]] = defaultdict(set)   # domain_id -> 声明归属的页面 id
    fm_all: dict[str, dict] = {}

    for page in pages:
        fm, _ = parse_frontmatter(page)
        if not fm:
            continue
        fm_all[page.stem] = fm
        rel = page.relative_to(WIKI_DIR).as_posix()
        doms = fm.get("domains")
        if doms is None:
            continue
        if not isinstance(doms, list):
            issues.append({"level": "P1", "type": "domains_not_list", "file": rel,
                           "detail": f"domains 应为列表（一页可属多个域），实际为 {type(doms).__name__}"})
            continue
        for d in doms:
            if not isinstance(d, str) or not d:
                issues.append({"level": "P1", "type": "domains_bad_item", "file": rel,
                               "detail": f"domains 含非字符串项: {d!r}"})
                continue
            if d not in domain_ids:
                issues.append({"level": "P1", "type": "domains_dangling", "file": rel,
                               "detail": f"domains 引用了不存在的域页 '{d}'（domains/ 下无此页）"})
                continue
            # source 页的 domains 表达"素材覆盖哪些域"（covers 边），不是域成员
            if fm.get("type") != "source":
                declared[d].add(page.stem)

    # 概念 / 实体页在域层已建立时应有归属（域层就是为了让主题可聚合）
    # 例外：被其他页当作 parent 的层级导航页（章/节目录页）不强制挂域
    has_children = {str(fm.get("parent")) for fm in fm_all.values() if fm.get("parent")}
    if len(source_pages) >= 2 or len(domain_pages) >= 3:
        for page in pages:
            fm = fm_all.get(page.stem)
            if not fm or fm.get("type") not in ("concept", "entity"):
                continue
            if fm.get("domains") or page.stem in has_children:
                continue
            issues.append({"level": "P2", "type": "page_without_domain",
                           "file": page.relative_to(WIKI_DIR).as_posix(),
                           "detail": "已建域层但此页未挂任何域，检索时只能靠逐页下钻找到（导航页可忽略）"})

    for page in domain_pages:
        fm, body = parse_frontmatter(page)
        if not fm:
            continue
        rel = page.relative_to(WIKI_DIR).as_posix()
        did = page.stem
        if fm.get("type") != "domain":
            issues.append({"level": "P1", "type": "domain_type_mismatch", "file": rel,
                           "detail": f"位于 domains/ 但 type={fm.get('type')}（应为 domain）"})
        m = re.search(r"^## 成员\s*\n(.*?)(?:\n## |\Z)", body, re.M | re.S)
        if not m:
            issues.append({"level": "P2", "type": "domain_no_members", "file": rel,
                           "detail": "域页面缺少「## 成员」小节（应列出挂载的页面 id，供检索聚合）"})
            continue
        listed = set(extract_wikilinks(m.group(1))) | set(re.findall(r"`([a-z0-9][a-z0-9-]+)`", m.group(1)))
        listed &= set(fm_all)  # 只比对真实存在的页面 id
        only_in_list = sorted(listed - declared.get(did, set()))
        only_in_fm = sorted(declared.get(did, set()) - listed)
        if only_in_list:
            issues.append({"level": "P2", "type": "domain_member_undeclared", "file": rel,
                           "detail": f"「## 成员」列了但该页未声明 domains: [{did}]: {', '.join(only_in_list)}"})
        if only_in_fm:
            issues.append({"level": "P2", "type": "domain_member_missing", "file": rel,
                           "detail": f"该页已声明 domains: [{did}] 但未列入「## 成员」: {', '.join(only_in_fm)}"})
    return issues


def check_domain_stub(pages: list[Path]) -> list[dict]:
    """P1: 域页骨架未填完 —— domain_tool.py 建页时会写 STUB 标记，判断轮必须替换掉。

    脚本能机械生成 frontmatter / 成员 / Related，但「范围」「关键知识」是判断内容，
    必须由 LLM 写。留着 STUB 说明这一步没做完，检索会命中空壳页。
    """
    issues = []
    for page in pages:
        if not page.relative_to(WIKI_DIR).as_posix().startswith("domains/"):
            continue
        text = page.read_text(encoding="utf-8")
        if "STUB" not in text:
            continue
        rel = page.relative_to(WIKI_DIR).as_posix()
        fm, body = parse_frontmatter(page)
        # 定位 STUB 所在章节，便于直接跳过去补
        heads = re.findall(r"^## (.+)$", body, re.M)
        hit = []
        for m in re.finditer(r"^## (.+)$", body, re.M):
            seg = body[m.end():]
            nxt = re.search(r"^## ", seg, re.M)
            seg = seg[: nxt.start()] if nxt else seg
            if "STUB" in seg:
                hit.append(m.group(1).strip())
        issues.append({"level": "P1", "type": "domain_stub", "file": rel,
                       "detail": f"域页仍含 STUB 占位（章节：{'、'.join(hit) or '未知'}），判断轮内容未撰写，检索会命中空壳页"})
    return issues


def run_all_checks() -> list[dict]:
    pages = get_wiki_pages()
    issues = []
    issues += check_duplicate_page_ids(pages)
    issues += check_image_assets(pages)
    issues += check_broken_links(pages)
    issues += check_raw_wikilinks(pages)
    issues += check_frontmatter(pages)
    issues += check_unsupported_frontmatter_syntax(pages)
    issues += check_index_consistency(pages)
    issues += check_bidirectional_links(pages)
    issues += check_orphan_pages(pages)
    issues += check_sources_field(pages)
    issues += check_locator_field(pages)
    issues += check_json_sidecars()
    issues += check_formula_python_blocks(pages)
    issues += check_formula_scripts(pages)
    issues += check_html_markup(pages)
    issues += check_tree_fields(pages)
    issues += check_graph(pages)
    issues += check_review_status(pages)
    issues += check_atom_relations()
    issues += check_coverage()
    issues += check_structure()
    issues += check_block_registry(pages)
    issues += check_log_format()
    issues += check_index_format(pages)
    issues += check_path_format(pages)
    issues += check_section_order(pages)
    issues += check_domain_layer(pages)
    issues += check_domain_stub(pages)
    level_order = {"P0": 0, "P1": 1, "P2": 2}
    issues.sort(key=lambda x: (level_order.get(x["level"], 9), x["file"]))
    return issues


def main():
    parser = argparse.ArgumentParser(description="Second Brain 健康检查")
    parser.add_argument("--wiki-dir", required=True, help="wiki 目录的绝对路径")
    parser.add_argument("--raw-dir", required=True, help="raw 目录的绝对路径")
    parser.add_argument("--json", action="store_true", dest="output_json", help="输出 JSON 格式")
    args = parser.parse_args()

    global WIKI_DIR, RAW_DIR
    WIKI_DIR = Path(args.wiki_dir).resolve()
    RAW_DIR = Path(args.raw_dir).resolve()

    if not WIKI_DIR.exists():
        print(f"错误: wiki 目录不存在: {WIKI_DIR}", file=sys.stderr)
        sys.exit(2)

    issues = run_all_checks()

    if args.output_json:
        print(json.dumps(issues, ensure_ascii=False, indent=2))
        return

    pages = get_wiki_pages()
    p0 = [i for i in issues if i["level"] == "P0"]
    p1 = [i for i in issues if i["level"] == "P1"]
    p2 = [i for i in issues if i["level"] == "P2"]

    print(f"Wiki 健康检查 — {WIKI_DIR}")
    print(f"共 {len(pages)} 个页面 ｜ frontmatter 解析: {fmparse.backend()}\n")

    if not issues:
        print("✅ 未发现问题！")
        return

    if p0:
        print(f"🔴 P0 — 需要修复 ({len(p0)})")
        for i in p0:
            print(f"  [{i['type']}] {i['file']}: {i['detail']}")
        print()

    if p1:
        print(f"🟡 P1 — 建议改进 ({len(p1)})")
        for i in p1:
            print(f"  [{i['type']}] {i['file']}: {i['detail']}")
        print()

    if p2:
        print(f"🟢 P2 — 可选优化 ({len(p2)})")
        for i in p2:
            print(f"  [{i['type']}] {i['file']}: {i['detail']}")
        print()

    print(f"总计: {len(p0)} P0 / {len(p1)} P1 / {len(p2)} P2")

    if p0:
        sys.exit(1)


if __name__ == "__main__":
    main()
