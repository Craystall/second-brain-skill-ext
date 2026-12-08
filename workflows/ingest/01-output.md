> 阶段文件：由 `workflows/ingest.md` 拆分；只读取当前阶段。

## 输出格式（Markdown + JSON 双写）

### 格式参数

`ingest` 的剩余参数中可带格式选项，未指定时默认 `both`：

| 参数 | 含义 | 产物 |
|------|------|------|
| `format=md` | 仅写 Markdown 页面 | `wiki/**/*.md` |
| `format=json` | 仅写 JSON 结构化产物 | `wiki/exports/<source-slug>.json` |
| `format=both`（默认） | 双写 | Markdown 页面 + JSON sidecar |

参数写法示例：`/wiki ingest chapter2.pdf format=both`；文件名与格式参数顺序不限。

### Markdown 产物

- 素材摘要页：`wiki/sources/<source-slug>.md`
- 实体页：`wiki/entities/<page-id>.md`
- 概念页：`wiki/concepts/<page-id>.md`

### JSON sidecar 产物

- 路径：`wiki/exports/<source-slug>.json`（目录不存在时创建）
- 内容：本次收录全部页面、原子条目、公式、表格、图片、关系边的结构化快照，供检索、二次加工、程序消费使用。
- JSON 与 Markdown 页面一一对应：页面字段 `file` 指向 `.md`；公式/表格/图片节点通过 `atom_id` / `figure_id` / `table_id` 与页面内小节互引。
- JSON 文件**不纳入** `index.md` 的 wiki 页面清单，也不作为 Obsidian 图谱节点。

### 关系图产物（format=json 或 both 时）

- `wiki/exports/graph.json`：全库页面级节点 + 类型化边 + 层级树，由 `scripts/graph_builder.py` 确定性生成（见第 11 节），**不由 LLM 手写**。
- `wiki/exports/graph.html`：层级树大纲 + SVG 关系图可视化（builder `--html` 导出）。
- 两者均为派生产物，不进 index.md，可随时全量重建。

### JSON 顶层结构（schema_version: 1.3）

```json
{
  "schema_version": "1.3",
  "ingest_meta": {
    "ingested_at": "YYYY-MM-DD",
    "kb_lang": "zh",
    "format": "both",
    "raw_file": "raw/xxx.pdf",
    "raw_sha256": "原始文件 SHA-256（增量对账与腐化检测用）"
  },
  "source": {
    "slug": "source-slug",
    "title": "素材标题",
    "authors": [],
    "publisher": "",
    "raw_file": "raw/xxx.pdf",
    "section_range": "章节 / 范围",
    "page_range": { "print": "", "pdf": "" },
    "domains": ["domain-id"]
  },
  "structure": {
    "coordinate": { "print_pdf_offset": 9, "note": "PDF 页 = 印刷页 + 9" },
    "range": { "print": [4, 97], "pdf": [13, 106] },
    "chapters": [ { "id": "ch2", "no": "第二章", "title": "…", "print_range": [14, 54], "pdf_range": [23, 63] } ],
    "sections": [ { "id": "sec-2-4", "chapter": "ch2", "no": "2.4", "title": "…", "print_range": [32, 35], "pdf_range": [41, 44] } ],
    "pages": [ { "id": "pdf-p41", "pdf": 41, "print": 32, "chapter": "ch2", "section": "sec-2-4",
                 "kind": "mixed", "forms": { "atom": 4, "figure": 1, "formula": 2 },
                 "block_ids": ["cutting-force__pc", "cutting-force__fig-2-35"] } ],
    "stats": { "pages": 94, "page_assignment_coverage": 1.0, "block_coverage": 0.98, "blocks": 333 }
  },
  "pages": [
    {
      "id": "page-id",
      "title": "页面标题",
      "aliases": [],
      "type": "source | entity | concept | domain",
      "file": "concepts/page-id.md",
      "tags": [],
      "summary": "一句话摘要",
      "parent": "parent-page-id 或 null",
      "domain": "domain-id 或 null",
      "path": "第二章/2.4 切削力与切削功率",
      "level": 2,
      "source_loc": { "section": "", "page": "", "locator": "" }
    }
  ],
  "atoms": [],
  "formulas": [],
  "tables": [],
  "figures": [],
  "relations": [
    { "from": "page-id-or-atom-id", "to": "page-id-or-atom-id",
      "type": "references", "relation": "关系说明" }
  ]
}
```

- `relations[].type` 取 SCHEMA「关系边类型枚举」中的**显式类型**（不含 `wikilink`，`wikilink` 仅由 builder 生成）。枚举只在 SCHEMA 维护，此处不复制。
- `atoms[].relations` **必填**（判断轮产出，见第 9 节）；`atoms[].relations` 与顶层 `relations[]` 保持同源，不要只写一处。
- `raw_sha256` 用 `hashlib.sha256(raw 文件字节).hexdigest()` 计算；lint 据此检测源材料漂移。
- `structure` 由 `scripts/structure_extract.py build --write` 生成，不由 LLM 手写：章/节只登记起始页，页节点机械生成，块按 `source_loc` 的 PDF 页码挂载。详见 `workflows/structure.md`。
- 1.2 旧 sidecar 仍可读：缺 `structure` 的 PDF 素材报 `structure_absent`（P1），缺块字段的降级提示。
