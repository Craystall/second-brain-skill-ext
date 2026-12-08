> 阶段文件：由 `workflows/ingest.md` 拆分；只读取当前阶段。

### 11. 链接与建图

**双向链接规则**（页面级弱关系，维持 Obsidian 图谱连通）：
- 如果 A 的 Related 链接到 B，则 B 的 Related **必须**链接回 A
- 每个 entity/concept 页面的 Related **必须**包含到对应 source 摘要页的反向链接
- 新建页面后，扫描所有**已有页面**的内容，如果已有页面讨论了新页面的主题但没有链接，补充链接
- 页面正文首次提及其他 wiki 页面主题时使用 `[[wikilink]]`；Related 区块附简短关系说明

**强关系落字段**：血缘、归属、计算、对比等关系必须已在第 9 节落到 `parent` / `relations` 字段；wikilink 只是兜底，builder 会为无强边的引用对补 `wikilink` 边。

**运行图构建脚本**（`format=json` 或 `both` 时；纯脚本，不经 LLM）：

```
python <skill-dir>/scripts/graph_builder.py --wiki-dir <KB_WIKI> --html --backfill --atoms --blocks --json
```

- 产出 `wiki/exports/graph.json`（页面节点 + 原子节点 + 块节点 + 类型化边 + 层级树）与 `graph.html`（树大纲 + SVG 关系图）；`--backfill` 把派生的 `children` 回填到 frontmatter。
- **`--atoms` 必带**：否则 sidecar 里的原子关系会被折叠到所属页面，"哪个公式用到某参数"就无法沿图遍历，只能退化为全文搜索。原子节点不进树、不参与 SVG 布局，只服务边遍历。
- **`--blocks` 必带**（有图/表时）：图/表按块节点入图，回答"这张图和哪些公式互为前提""所有结构图在哪"。已拆块页的块由页面节点承载，未拆页的建虚拟节点（`file: null`）；同一 ID 同时是 atom 时**块节点优先**，不重复建点。
- 摘要中 `dangling` / `cycles` 非空表示存在断链归属或树环，**必须修复后重跑**（脚本此时非零退出）；摘要应显示 `block_nodes` 数量。
- 摘要里的 `edges_by_type` 用于自查：若 `wikilink` 占比 > 60%，说明显式类型化边太少（判断轮没做透），关系图退化成"目录树 + 正文双链"，应回到第 9 节补边。
- `format=md` 时跳过 sidecar 与图构建，但已有 graph.json 会因页面变更被 lint 标记 stale，提示用户跑 `/wiki graph`。

### 12. 验证与发布（机械门禁）

运行 `python <skill-dir>/scripts/lint.py --wiki-dir <KB_WIKI> --raw-dir <KB_RAW>`。**P0 问题阻断发布**：立即修复后重跑，直到通过才算 ingest 完成。

JSON sidecar 自检（`format=json` 或 `both` 时）：
- JSON 可被 `json.load` 解析，`schema_version` 为 1.3（1.2 兼容），`ingest_meta.raw_sha256` 已记录；
- PDF 素材的 `structure` 必须存在且 `stats.page_assignment_coverage = 1.0`（`structure_extract.py check` 全绿）；
- 每个 `pages[].file` 指向的 `.md` 页面存在（`format=both` 时）；`pages[].parent/path/level` 与页面 frontmatter 一致；
- `formulas[]` 中的 Python 代码块可独立运行，示例输出与代码注释一致；
- `tables[]` 的 `rows` 列数与 `headers` 长度一致（含合并单元格时在 `merged_cells` 说明）；
- `relations[].type` 全部在边类型枚举内；
- **块登记**：`figures[] / tables[] / formulas[]` 的 `owner_page` 已填或可由 ID 前缀推导；四类块页分别在 `blocks/texts|figures|tables|formulas/<block_id>.md` 存在且 `content_layout.py audit` 通过。
- **`atoms[].relations` 覆盖率**：应为 100%（每个 atom 至少 `belongs_to`）；为 0 说明判断轮没执行，不得宣布收录完成；
- **覆盖率对账**：`len(formulas)` / `len(tables)` / `len(figures)` 不得大于页面里实际的 ```` ```python ```` 块 / `<table>` / `<figure>` 数量（lint 的 `coverage_gap` 覆盖此项，此处做一次人工确认）。

图完整性自检：graph.json 页面节点数与内容页面数对账一致（原子节点不计入）；边端点均存在；无树环（lint 的 graph/tree 检查项覆盖）。

完成后输出收录摘要：
```
✅ 收录完成《素材标题》
   新建: domains/xx.md, entities/yy.md, concepts/zz.md
   更新: concepts/aa.md
   原子条目: K 个（其中带 relations: K 个）；公式: F 个（均可计算）；表格: T 个；图示: G 个
   主题域: 新增 N 个域，归属 M 个页面（已确认 A / 搁置 B）
   结构层: 章节 C / 节 S / 页 P（覆盖率 100%）；块: 图 G / 表 T / 公式 F / 条目 A
   块页: 四类物理目录（文本 194 / 图 108 / 表 10 / 公式 21，共 333），双向链接
   层级树: 深度 D 层；关系图: 页面节点 N / 原子节点 K / 块节点 X / 边 M
             （belongs_to X, references Y, prerequisite Z, applied_in W, wikilink V，兜底边占比 P%）
   JSON: exports/<source-slug>.json（schema 1.3）；图: exports/graph.json + graph.html
   判断轮候选: C 项（已确认 A / 搁置 B，搁置项见 log.md 待办）
   覆盖率: 公式 F/F、表格 T/T、图示 G/G（无缺口）
   lint: 通过（发布）
```

## 注意事项

- **语言**: 使用 `KB_LANG` 设置（zh 或 en），所有新创建的 wiki 页面按该语言撰写。专有名词保留原文。无论素材本身是什么语言，wiki 页面统一用目标语言；JSON 中的 `meaning`、`note`、`relation` 等文本字段同样使用目标语言。
- **aliases**: 每个页面的 frontmatter 都要填写 `aliases` 字段。language=zh 时填中文别名，language=en 时填英文别名。这是 Obsidian Front Matter Title 插件显示标题的依据。atom 的别名记入 JSON `aliases`。
- 原始素材（`raw/` 下的文件）只读不改
- 如果素材包含图片引用，记录图片路径以便后续单独查看
- 保持摘要客观中立，区分事实与观点；教材结论与 LLM 自身补充知识要分开标注
- 当新素材与已有内容矛盾时，使用 `> ⚠️ 矛盾` 标记
- **公式可计算性红线**：没有 Python 实现的标量公式，不得在 JSON `formulas[]` 中标记为已收录；概念性、定性关系（如"硬度越高耐磨性越好"）不算公式，记入 `factors`。
- **表格图片保真红线**：读不出的数值/零件编号标注"不可考"，不得编造；HTML 可视化块必须保留图号/表号与出处。
- **生成轮无推断红线**：归属不明确的 `parent` 留空交判断轮，不得猜测；`parallel` 聚类、页面合并只出候选，经确认才落盘。
- **边类型红线**：frontmatter / sidecar 显式关系必须使用 SCHEMA「关系边类型枚举」中的显式类型（该表为唯一真相源，此处不重复列举）；`wikilink` 边只能由 graph_builder 生成。
- **原子关系红线**：`atoms[].relations` 全空 = 判断轮未执行，不得宣布收录完成；每个 atom 至少一条 `belongs_to`。
- **结构层红线**：PDF 素材不得跳过 `structure` 直接写页面；页不是页面的替代品，禁止"一页一页"建 MD。`structure_absent` / `structure_page_uncovered` 属 P1，必须清零。
- **块层红线**：文本/图/表/公式必须分别落 `blocks/texts|figures|tables|formulas/`，一物一页；块页由 `content_layout.py build` 生成，不手改；块 ID 不得只差大小写；`owner_page` 缺失或 `content_layout.py audit` 不一致不得建图。
- **域层红线**：域划分必须经用户确认才落盘；`domains` 字段与域页 `## 成员` **不得手写**，一律走 `domain_tool.py apply`；apply 后 `domain_stub` 必须清零（域页正文判断内容是 LLM 的活，脚本只给骨架）；**不得改成员页的 `parent`**。
- **发布门禁红线**：lint P0 未清零不得宣布收录完成；图构建摘要出现 `cycles` / `dangling` 必须修复重跑。
