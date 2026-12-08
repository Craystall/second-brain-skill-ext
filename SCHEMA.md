# Second Brain Schema

本文件定义 wiki 页面的规范和约定。所有 workflow 执行时必须遵守。

> ⚖️ **本文件是唯一真相源**：类型枚举、边类型枚举、章节模板、字段定义只在这里维护。
> workflows / 脚本只**引用**本文件，不得复制枚举列表（复制即漂移：改一处漏一处）。

## 语言设置

每个知识库在 `/wiki init` 时设置语言，存储在 `registries.json` 中（`KB_LANG`）：
- **zh**: 用中文撰写所有 wiki 内容（专有名词保留英文原文，如 "Memex"、"Vannevar Bush"）
- **en**: Write all wiki content in English (keep proper nouns in their original language)

规则：
- 新 ingest 的素材按 `KB_LANG` 语言撰写 wiki 页面
- 已有页面不会自动翻译，可执行 `/wiki lint` 检测语言不一致的页面并批量翻译
- frontmatter 中的 title 字段跟随当前语言（但 tags 始终使用中文，确保一致性）
- 文件名始终使用小写英文+连字符，不受语言设置影响

## Frontmatter 规范

每个 wiki 页面必须包含 YAML frontmatter：

```yaml
---
title: Page Title
aliases: [中文别名]              # Obsidian 图谱显示用，language=zh 时填中文，language=en 时填英文
type: source | entity | concept | domain | analysis | overview | conventions | block | outline
created: 'YYYY-MM-DD'
updated: 'YYYY-MM-DD'
tags: [tag1, tag2]
sources: [source_filename1, source_filename2]  # 引用的原始素材
# 出处定位（可选但推荐）：标注本页内容在原始素材中的位置，便于回溯
source_loc:
  section: 所属章节 / 小节名（书籍、文章）
  page: 页码 / 页码区间（书籍、PDF、文章）
  timestamp: 时间区间（音视频，如 12:30–15:10）
  locator: 其他定位标记（段落、图号、表号、章节号等）
# 层级树字段（教材/手册类素材必填；归属不明确时留空，交判断轮候选确认）
parent: parent-page-id           # 父页面 id（章级概念页 / source 页 / 父域页）；顶层页面省略
path: 第二章/2.4 切削力与切削功率  # 从根到本页的层级路径，用 / 分隔；根页面留空
level: 2                         # 树深度：根=0，其子页=1，依此类推；level≥1 时 level == path 段数
children: [child-id-1]           # 由 graph_builder.py --backfill 回填，人工与 LLM 不要手写
# 主题域挂载（多值，可写多个域）
#   source 页：声明该素材覆盖哪些域 → builder 生成 covers 边
#   概念/实体页：声明本页归属哪些域 → builder 生成 belongs_to 边（一页可属多域，故不复用单值 parent）
domains: [domain-id-1, domain-id-2]  # 多素材聚合的入口，见「主题域（domain）」
# 显式关系边（强关系；正文 [[wikilink]] 只作弱关系兜底）
relations:
  - to: target-page-id
    type: references             # 边类型枚举见「关系边类型枚举」
    note: 关系说明
reviewed: 'YYYY-MM-DD'           # 可选：最近一次语义评审通过日期（lint 语义层维护）
---
```

**Frontmatter 只允许上述子集。** 日期字段必须加单引号（否则 PyYAML 会解析成 `date`，内置 fallback 会解析成 `str`）；禁止 `|` / `>` 块标量、布尔词作键（`no:` / `yes:` / `on:` / `off:` / `true:` / `false:`）、前导零数字（`010` 会被 YAML 1.1 当作八进制）。这些形态由 lint 的 `unsupported_frontmatter_syntax` 拦截。

### 出处定位字段

- `sources` 只定位到"哪个素材文件"；`source_loc` 进一步定位到"素材中的哪个位置"，使页面可独立回溯，不必每次靠摘要页导航翻找。
- 按素材类型填写对应子项，其余留空：
  - **书籍 / PDF / 文章**：填 `section` + `page`；若同时有印刷页码与电子文件页码，在 `locator` 注明换算关系（如 `PDF 页 = 印刷页 + 9`）。
  - **音视频**：填 `timestamp`（起止时间），必要时在 `locator` 注明段落 / 章节。
  - 也可使用等价扁平字段：`source_chapter`（章节）、`source_page`（页码）、`source_timestamp`（时间区间）、`source_locator`（其他标记）。
- 无法确定位置时（素材无页码 / 时间轴），在 `locator` 注明"位置不可考"，**不要编造**页码或时间戳。

## 文件命名

- 全部使用小写英文 + 连字符: `reinforcement-learning.md`, `openai.md`
- 素材摘要页与原始文件同名: `raw/paper-x.pdf` → `wiki/sources/paper-x.md`
- 域页放 `wiki/domains/`，子域可再建一层目录（`domains/<父域>/<子域>.md`），文件名用域名的英文 slug
- 避免过长文件名，保持在 50 字符以内

## 交叉引用

- 使用 Obsidian 双链语法: `[[page-name]]` 或 `[[page-name|显示文本]]`
- 每个页面底部设 `## Related` 区块，列出所有相关链接
- 新建页面时检查是否应添加到已有页面的 Related 区块
- 双链是**弱关系兜底**：血缘、归属、计算、对比等强关系必须落到 frontmatter 的 `parent` / `relations` 字段，供脚本直接读取，不依赖 LLM 反复解析正文

## 结构层（structure）

**章 → 节 → 页是导航骨架，页是抽取单位，不是写作单位。** PDF 素材必须在 sidecar 的 `structure` 字段落一份结构快照，回答"第 41 页有什么"，而不是生成 100 个页页面。

- **位置**：`wiki/exports/<source-slug>.json` 的 `structure` 字段（schema 1.3）。不单独建文件，保证"一份素材一份快照"。
- **页码双坐标**：所有区间同时记印刷页与 PDF 页，`coordinate.print_pdf_offset` 存换算偏移（如 `PDF = 印刷 + 9`）。
- **区间推导**：章/节只登记起始页，结束页 = 下一章/节起始页 − 1；末段收到 `range` 末尾。禁止手写结束页造成空洞或重叠。
- **页节点**：`{id: "pdf-p41", pdf, print, chapter, section, kind, forms, block_ids}`。`kind` 取 `text | figure | table | formula | mixed`；`forms` 是该页各形式块的数量；`block_ids` 指向统一块 ID 命名空间。
- **必守不变量**（`structure_extract.py check` 与 `lint.py` 同口径校验）：
  1. 页序列 == `range.pdf`，无缺页、无重复、无越界；
  2. 每页都归属到章与节；
  3. 章区间、节区间各自首尾相接且完整覆盖父区间；
  4. 每个块至少挂到一页；块页码必须落在素材区间内；
  5. 图号/表号按章连续，断号报 P2（可能漏抓，也可能原书缺号）。
- **重建**：`structure_extract.py build --toc ... --write`。TOC 可来自 PDF 书签，也可由 LLM 读目录页后填入模板；结构是派生产物，可随时重建。
- **导航页**：`wiki/outline/<source-slug>-structure.md`（`type: outline`，`parent` 指向 source 页）。只放结构总表、章节明细、块统计，**不逐页建页**。

## 主题域（domain）

**域是跨素材的主题聚合层**：素材会越收越多，同一主题（如"切削力"）会散落在多本书、多篇文章里。若只按素材章节建树，第二份素材进来就会长出第二棵树、同一主题出现两份页面、index 线性膨胀。域层解决这个问题。

域层与素材章节树**并存**，两者回答不同问题：树回答"这条知识出自哪本书哪一节"，域回答"它讲的是哪件事"。

- **目录**：`wiki/domains/<domain-id>.md`（域数量少时扁平，本库 5 个域即扁平），`type: domain`；域多到需要分组时才建一层父目录 `domains/<父域>/<子域>.md`。文件名用域名的英文 slug。
- **树形**：域自身也可成树（`根域 level 0 → 子域 level 1`），域的 `parent` 指向父域，`path` 为自身标题（根域留空），`level == path 段数`。**域不是页面树的节点**：概念页的 `parent` 仍指向素材章级页，不指向域。
- **成员挂载（多值）**：概念/实体页用 `domains: [id, ...]` 声明归属，**一个页面可同时属于多个域**。这是域层必须用独立字段而非复用 `parent` 的原因——`parent` 单值，表达不了"刀具磨损同时属于切削机理、切削用量、刀具技术"。
- **成员清单双向一致**：域页正文 `## 成员` 必须与各页 `domains` 声明一致（多了报 `domain_member_undeclared`，少了报 `domain_member_missing`，均 P2）。成员用 `[[wikilink]]` 列是为了 Obsidian 可点，builder 会跳过这批 wikilink，语义边只保留成员页 → 域的 `belongs_to`，避免同一对关系存两条冗余边。
- **素材挂载**：source 页用 `domains: [id]` 声明覆盖的域，builder 生成 `covers` 边（素材 → 域）。source 页**仍是素材树的根**（章节树保留），域层是并列的第二棵树，两棵树通过 `covers` / `belongs_to` 相连。
- **何时必须建域**：素材 ≥ 2 份，或同一主题跨素材出现。单素材场景**可建可不建**——若页面数 ≥ 20 或主题跨度大于章节划分，建议建（本库即单素材建 5 域：章节按"方法/原理/装备"三分，而检索常按"刀具/参数/机理"提问，两套切分不重合）。
- **域归属是判断项**：域划分、页面归属哪个域，属主观判断，**生成轮留空**，由判断轮出候选 + 用户确认后写入（见 ingest 工作流第 9 节）。
- **域的划分粒度**：4–6 个为宜。少于 4 个退化成章节目录，多于 8 个成员页太薄、聚合价值消失。判据是"能否用一句话说清这个域回答什么问题"——说不清就是粒度不对。

## 层级树与关系图

**深度用树，广度用图**：树给出可逐层下钻的确定入口（渐进式披露），图保留跨章节、跨素材的关系网络。

### 层级树（深度）

- 树按**知识结构**组织，不按素材目录组织：`根域（level 0）→ 子域（level 1）→ 主题页（level 2）→ 子题页`。未建域时退化为 `source 页（level 0）→ 章级页（level 1）→ 节级页（level 2）`；atom 挂在所属页面内，不单独占树节点。
- 每个非根页面在 frontmatter 声明 `parent`（唯一父页面 id）、`path`（层级路径）、`level`（深度）。**只写正向指针**：`children` 由 `graph_builder.py` 从 `parent` 反推，`--backfill` 时回填，避免双向手写造成不一致。
- **level 语义**：`level` = 树深度 = 除根页外的路径段数。根页 `level: 0`、`path` 留空；其子页 `level: 1`、`path` 为 1 段（如 `第二章` 或 `切削原理`）。
- 归属明确的（素材章节结构清晰）直接填写；归属不明确的生成轮留空，交判断轮出候选、经确认后写入。
- 禁止环（A 的祖先是 A 自身）；`level` 必须等于父页面 `level + 1`。

### 关系边类型枚举（广度）

| type | 语义 | 方向 | 来源 |
|------|------|------|------|
| `belongs_to` | 层级归属 / 主题域归属 | 子页 → 父页；成员页 → 域 | frontmatter `parent`（builder 自动生成）/ `domains` |
| `covers` | 素材覆盖的主题域 | source 页 → 域 | frontmatter `domains`（builder 自动生成） |
| `prerequisite` | 先修：学 A 之前需先掌握 B | 后学页/原子 → 先修页/原子 | frontmatter `relations` / `atoms[].relations` |
| `applied_in` | 应用：公式/原理用于某例题、工艺或机理分析 | 被用页/原子 → 应用页/原子 | frontmatter `relations` / `atoms[].relations` |
| `uses` | 使用：公式/方法用到某参数或另一公式的结果 | 公式/方法 → 参数/被引公式 | frontmatter `relations` / `atoms[].relations` |
| `references` | 参见 / 引用（泛引用） | 引用页 → 被引页 | frontmatter `relations` |
| `computed_by` | 由某公式 / 方法计算或导出 | 概念/参数 → 公式所在页/公式原子 | frontmatter `relations` / `atoms[].relations` |
| `parallel` | 并列对比（同类可对比对象） | 对比双方（单向记录即可） | frontmatter `relations` |
| `example_of` | 实例 → 概念 | 实例页 → 概念页 | frontmatter `relations` |
| `wikilink` | 弱关系兜底 | 引用页 → 被引页 | builder 扫描正文 `[[...]]`，仅当同向无更强边时生成 |

- 前 9 种为**显式类型**，可手写进 frontmatter / sidecar；`wikilink` 仅由 builder 生成。
- **`uses` 与 `computed_by` 是互逆的一对**：`a_c 由公式算出` = 参数 `computed_by` 公式；`公式用到 a_p` = 公式 `uses` 参数。这样"哪些公式用到 $a_p$"只需查 $a_p$ 的 `uses` 入边。
- `contains`（父含子）不落边，由 `nodes[].children` 派生，避免双向存储的一致性负担。
- 同一 `(from, to)` 只保留一条最强边，优先级：`parent` / `domains` > frontmatter `relations` > sidecar `relations` > 正文 wikilink。
- **语义不要压平**：先修关系写 `prerequisite`，不要一律写 `references`；`references` 只用于"提到/参见"这类无更强语义的关联。

### graph.json 规范

- 路径：`wiki/exports/graph.json`，由 `python <skill-dir>/scripts/graph_builder.py --wiki-dir <KB_WIKI>` 确定性生成（纯脚本，不经 LLM）；`--html` 同时导出 `wiki/exports/graph.html`（层级树大纲 + SVG 关系图）；`--backfill` 回填 `children` 字段；`--atoms` 纳入原子节点。
- **两种节点粒度**：
  - `scope: "page"`（默认）：页面级节点，构成层级树。
  - `scope: "atom"`（`--atoms` 时）：原子级节点（`type: atom`、`kind` 取 atom 类型、`owner` 指向所属页面）。**不进 children、不作 roots、不参与 SVG 布局**，只让"哪个公式用到哪个参数""这个定义被哪些例题引用"这类对象级查询能沿图遍历，而不是退化为全文搜索。
  - `scope: "block"`（`--blocks` 时）：图/表块节点（`type: block`、`form`、`kind`、`owner`）。已拆块页的块由页面节点承载（`scope: page`），未拆页的建虚拟节点（`file: null`）；同样不进树、不画 SVG，只供"这张图与哪些公式互为前提"沿边遍历。
  - 不加 `--atoms` / `--blocks` 时，sidecar 里的 atom / block 端点折叠为所属页面（页面级粗视图）。
  - **域节点**是页面节点（`type: "domain"`），无 `parent` 时成为独立树根，与 source 根并列。`graph.html` 的树大纲中域节点下挂"显示用"的成员清单（来自各页 `domains`，不是 `children`）；SVG 中域层单独排在最后一列，避免 level-2 页面指向 level-0 域的长线横穿全图。
- 顶层结构：

```json
{
  "schema_version": "1.2",
  "built_at": "YYYY-MM-DD",
  "stats": { "nodes": 0, "atom_nodes": 0, "domains": 0, "edges": 0, "edges_by_type": {}, "roots": 0, "max_depth": 0, "orphans": 0 },
  "roots": ["source-slug"],
  "nodes": [
    { "id": "page-id", "scope": "page", "file": "concepts/page-id.md", "title": "页面标题", "type": "concept",
      "parent": "chapter-page-id", "children": [], "domains": ["cutting-mechanics"], "path": "第二章/2.4 …", "level": 2,
      "in_degree": 0, "out_degree": 0 },
    { "id": "cutting-force__resultant", "scope": "atom", "kind": "formula", "type": "atom",
      "owner": "cutting-force", "file": null, "title": "切削合力", "level": 2,
      "in_degree": 0, "out_degree": 0 }
  ],
  "edges": [
    { "from": "a", "to": "b", "type": "references", "origin": "frontmatter", "note": "关系说明" }
  ]
}
```

- `stats.nodes` 只计页面节点，`stats.atom_nodes` 计原子节点；lint 的"图与页面数量对账"只对账 `scope: page`。
- `nodes[].level` / `path` 以 builder 从 `parent` 链推导的为准；frontmatter 声明值与推导值不一致时由 lint 提示修正。
- `graph.json` / `graph.html` 不纳入 `index.md` 页面清单，不作为 Obsidian 图谱节点。
- 图是派生产物：页面增删改后重跑 builder 即可全量重建（开销 O(页面数+边数)），损坏时可直接重建，无需恢复。

## 内容规范

- 按 `KB_LANG` 设置撰写 wiki 内容（zh=中文，en=English）。专有名词保留原文
- 优先陈述事实，标注信息来源
- 当新素材与已有内容矛盾时，明确标注 `> ⚠️ 矛盾：...` 并说明两边的说法
- 保持页面聚焦，一个页面一个主题
- entity / concept 页面在 `## Related` 之前设 `## 出处定位`（书籍类可称"教材出处"）小节，把 frontmatter 中的章节、页码 / 时间戳以可读形式列出，便于翻素材核对

### 生成与判断分离

ingest 分两轮，把"写事实"和"做判断"解耦（详见 ingest 工作流）：

1. **生成轮**：只写源材料直接支撑的内容；需要推断的字段（不明确的 `parent` 归属、**域归属**、`parallel` 对比聚类、页面合并 / 独立成页升级、`prerequisite` 先修关系）**强制留空**，记入候选清单，不做主观推断。
2. **判断轮**：基础页全部落盘后独立执行，基于已写入内容输出四类判断——**域归属与域树**、**页面级关系边**（含 `prerequisite` / `applied_in`）、**原子级关系边**（每个 atom 的 `relations`）、**聚类与升级**。明确的直接写入；不明确的经用户确认后写入。
3. **原子级关系不得为空**：判断轮必须为 atom 输出 `relations`（至少 `belongs_to` 所属页面 + 与其他 atom/页面的语义边）。`atoms[].relations` 全空 = 判断轮未执行，lint 报 `atom_relations_empty`。
4. **两道门禁**：机械门禁（lint.py 结构 / 链接 / 公式 / 图 / 覆盖率检查）不通过则阻断发布；人工门禁（域归属、合并、大规模收录）由用户确认。
5. **证据链**：每条写入的知识必须能沿 `sources` + `source_loc`（sidecar 中到 `source_loc` / `raw_sha256`）回查到原始素材；教材结论与 LLM 补充知识分开标注。

### 页面章节模板

每种页面类型的正文章节按固定顺序组织（无内容的章节可省略，但不得打乱顺序、不得自造同义章节名）：

| type | 固定章节顺序 |
|------|-------------|
| source | 来源信息 → 核心内容 → 章节导航树 → 知识原子索引 → 关键要点 → 引用与数据 → 结构化产物 → Related |
| domain | 范围 → 成员 → 关键知识 → 出处定位 → Related |
| entity | 概述段 → 基本信息 → 关键贡献 / 特征 → 出处定位 → Related |
| concept | 概述段 → 出处定位 → Related（Related 内含按形式分组的内容块链接） |
| analysis | 问题 → 结论 → 论证过程 → 来源 → Related |
| block | 块信息 → 内容 → 关联 → 出处定位 → Related |
| outline | 结构总表 → 章节明细 → 块统计 → Related |

- 章节名照抄上表，**不得自造同义章节名**；lint 校验顺序与章节名白名单。
- 概念页正文只写摘要；定义、公式、图示、表格等明细一律落块页，不重复写入概念页。
- 高阶聚合内容（章节导航树、index、overview 知识树大纲）必须等基础页全部落盘后再生成 / 更新。

### 知识原子（Atom）规范

教材/手册类素材按**原子条目**组织知识，但原子不写进概念页正文：

- **概念页只保留摘要**：`# 标题` + 2–4 句概述段 + `## 出处定位` + `## Related`；不得再出现 `## 定义` / `## 计算公式` / `## 图示` 等详细章节。
- **原子落到块页**：一个可独立理解的术语、参数、公式、分类分支、影响因素、失效形式、工艺要点各为一个 atom / block；文本原子落 `blocks/texts/`，公式落 `blocks/formulas/`，表落 `blocks/tables/`，图落 `blocks/figures/`，一物一页。
- **原子归属**：`atoms[].page` / `figures[].owner_page` / `tables[].owner_page` / `formulas[].owner_page` 指向承载概念页；详细正文只存在块页，概念页通过 `## Related` 的 `### 内容块（按形式）` 链接过去。
- atom 类型取值：`definition`、`classification`、`parameter`、`formula`、`factor`、`method`、`principle`、`requirement`、`defect`、`comparison`、`example`（定义见 ingest 工作流 3.1 节）。
- 每个 atom 同步登记到 JSON sidecar 的 `atoms[]`；`atom_id` 与块页 `block_id` 使用同一命名空间。
- **每个 atom 必须带 `relations`**（判断轮产出）：至少一条 `belongs_to` 指向所属页面，其余按语义取 `prerequisite` / `applied_in` / `computed_by` / `parallel` / `example_of` / `references`。`atoms[].relations` 全空说明判断轮未执行，lint 报 `atom_relations_empty`（P1）。
- atom 级关系会汇入 sidecar 顶层 `relations[]`，`graph_builder.py --atoms` 据此生成原子节点与原子边，使"哪些公式用到某参数"可沿图遍历。

### 内容块（block）

**块 = 图 / 表 / 公式 / 文字原子。** 四类内容在 sidecar 里各有一张登记表（`figures[]` / `tables[]` / `formulas[]` / `atoms[]`），块层只是给它们一个统一 ID 与归属，不新建一套内容。

- **统一 ID 命名空间**：`block_ids` 可放 `figure_id` / `table_id` / `formula_id` / `atom_id`。同一 ID 同时出现在 atoms 与 figures 时，**块形式按 figure/table/formula 优先**，atom 只兜底纯文字条目。
- **登记字段**（schema 1.3）：`owner_page`（承载页 id，可由 `<owner>__<slug>` 前缀推导）、`source_loc.page`（PDF 页码，跨页块记区间）为块层必填；`block_id` 不再要求单独回填，块 ID 就是 `figure_id` / `table_id` / `formula_id` / `atom_id`。
  - **无页码素材的例外**：当 `source.page_range` 的 `pdf` 与 `print` 均为空（网页长文、时间轴、口述稿），`source_loc.page` 写「位置不可考」即为合规填写，`section` + `locator` 承担定位职责，lint 汇总为 `block_page_unascertainable`（P2），不阻塞发布。素材**有**页码却写「不可考」仍判 `block_page_missing`（P1）—— 该例外只对无页码素材开放，不得用于跳过页码标注。
- **块级关系类型化**：figures/tables 的 `relations` 从自由文本升级为 `{to, type, note}` 列表，边类型复用「关系边类型枚举」。自由文本仍可读，但 lint 报 `block_relations_untyped`（P2），且无法入图。
- **物理分类（v1.4 默认）**：文本 / 图 / 表 / 公式分别落四个目录，一物一页：
  - `wiki/blocks/texts/<block_id>.md`
  - `wiki/blocks/figures/<block_id>.md`
  - `wiki/blocks/tables/<block_id>.md`
  - `wiki/blocks/formulas/<block_id>.md`
- **块页 frontmatter**：`type: block`，必带 `block_id / block_form / block_kind / owner / source_loc`，`parent` 指向承载页，`path` = 承载页 path + 标题（标题里的 `/` 替换成 `／`，避免层级虚增），`level` = 承载页 level + 1。
- **双向链接**：每个块页 `## Related` 链接回 `[[owner]]`；承载页 `## Related` 用 `### 内容块（按形式）` 分四组反向列出它的全部块页。块与块之间的类型化边（来自 `graph.json`）在两端都写链接，保证"相互链接"。
- **大小写冲突**：Windows/macOS 文件系统默认不区分大小写，`Ac-formula` 与 `ac-formula` 会互相覆盖。块 ID 必须全局唯一（忽略大小写）；`content_layout.py` 在建页前检测并拒绝落盘。
- **块页是派生产物**：由 `content_layout.py build` 从 sidecar 生成，**不手改**；`content_layout.py audit` 校验四类目录、块页归属与双向链接；`block_tool.py find/related` 负责检索与沿图查关系；概念页摘要化由 `concept_tool.py plan/apply/audit` 维护。
- **概念页不承载明细**：`concepts/*.md` 只保留概述段 + 出处定位 + Related；任何定义/公式/图示/表格正文必须落块页，`concept_tool.py audit` 命中 `## 定义` 等章节即报错。
- **图的块节点**：全部块页存在时，页面节点即块节点（`type: block`），不再建虚拟节点；`graph_builder.py --blocks` 仍保留对未物化块的虚拟节点兼容。

### 公式与 Python 代码块规范

- 每个公式块页（`blocks/formulas/`）的 `## 内容` 必须给出可运行的 Python 实现（仅依赖标准库 `math`/`statistics` 等），不得只留 LaTeX 或文字描述。
- 公式块结构：原式（LaTeX 或文字表达式 + 公式号/图号/页码）→ 符号表（符号、含义、单位、取值/区间）→ ` ```python ` 函数（类型注解、docstring、输入校验）→ 示例验算（输入 + 期望输出）→ 适用条件。
- 教材给出区间系数时，函数返回 `(下限, 上限)` 元组，或提供参数并在 docstring 标注合法区间；单位换算显式写进代码并注释依据。
- 定性关系（如"硬度越高耐磨性越好"）不算公式，记入影响因素，不进 `formulas[]`。

### 表格 HTML 规范

- 教材/手册中的表格在页面内用内联 HTML `<table>` 呈现，保留表头、单位、合并单元格（`rowspan`/`colspan`）与表注；`<caption>` 写表号 + 表名 + 出处。
- 数值、牌号、文字照录；看不清的格子填"—（原文模糊）"，不得猜测。
- 同一张表同步结构化到 JSON sidecar 的 `tables[]`：`headers`、`rows`、`units`、`merged_cells`、`notes`、`html`。

### 图示 HTML / SVG 规范

- 图片先分类再落库：`structure`（结构示意图）、`blockflow`（原理/框图）、`classification`（分类对比图）、`data-chart`（数据曲线/柱状图）。
- 结构图：`<figure class="figure-structure">` + `<figcaption>`（图号 + 图名 + 出处）+ 编号零件清单 `<ol>`；框图/分类图用 HTML 节点列表或网格卡片；数据图先抽数据表，再用内联 SVG 重绘。
- 图下编号零件、子图 a/b/c 必须一一登记；数据图读不出精确值时给区间或定性趋势，并注明"图中数值不可考"，禁止编造。
- 原图保存到 `raw/assets/` 后用 Markdown 图片语法引用；无法保存时仅用 HTML 块承载结构化描述。
- 图示同步登记到 JSON sidecar 的 `figures[]`。

### JSON sidecar 规范

- 每次 ingest 在 `wiki/exports/<source-slug>.json` 生成一份结构化快照，顶层字段：`schema_version`、`ingest_meta`、`source`、`structure`、`pages`、`atoms`、`formulas`、`tables`、`figures`、`relations`（字段细节见 ingest 工作流"JSON 顶层结构"及各小节 Schema）。
- `schema_version` 当前为 `1.3`：相对 1.2 新增 `structure`（章 → 节 → 页结构层，含 `pages[].block_ids` 与覆盖率统计）、`figures/tables/formulas[].owner_page` 与 `block_id`（统一块命名空间）、`figures/tables[].relations` 升级为 `{to,type,note}` 类型化边。1.2 / 1.1 / 1.0 旧 sidecar 仍可读：缺 `structure` 的 PDF 素材报 `structure_absent`（P1，按新规范需补），缺块字段的降级提示。
- `relations[]` 每条为 `{ "from", "to", "type", "relation" }`：`type` 取边类型枚举（不含 `wikilink`），`relation` 为中文关系说明；端点可为页面 id / atom_id / block_id。
- `structure.pages[]` 的 `block_ids` 是页级检索入口；页节点不建 MD 页面，避免页面数爆炸。
- `wiki/exports/` 与 `wiki/blocks/` 的块页都属于派生产物；`exports/` 不纳入 `index.md`，块页需要列入 `## 块（block）`。
- sidecar 中的 `file` 路径相对 `wiki/`；公式 `python.code` 必须可编译，示例输入输出与页面代码块一致。

### 增量编译与腐化检测

- **增量对账**：再次 ingest 时按差异只重跑受影响阶段，覆盖三类场景——新材料入库（只为新对象生成页面）、源材料变更（`raw_sha256` 与 sidecar 记录不一致 → 重读并重生成对应页面）、结构性修复（lint 不合规页面局部重生成）。
- **下游影响传播**：素材变更不只影响"它自己生成的页面"。重生成后必须沿图找下游并刷新：① 引用这些页面的 `relations` 反向边；② 受影响页面所属**域页**的 `## 成员` 与统计；③ `index.md` / `overview.md`；④ 图与 lint 全量重跑。判断方式：读 `graph.json` 从变更页出发沿 `belongs_to` / `covers` / `references` 向下游遍历。
- **断点续跑**：ingest 的批次进度写入 `wiki/.state/<source-slug>.json`（已完成批次、已完成页面 id、待办判断项）。中断后重跑时读该文件跳过已完成项，避免整本重做；完成后删除该文件。
- **图全量重建**：任何页面增删改后重跑 `graph_builder.py`（开销小，总是全量），保证 graph.json 与页面一致。
- **腐化标记**：lint 确定性检查 `raw_sha256` 漂移（P1）；语义层评审结论写入页面 `reviewed` 日期，`reviewed` 早于 `updated` 视为待复审（P2）。
- **持续巡检**：健康检查规则同时作为定期 Lint 规则集（建议每收录 5-10 份素材或每周跑一次），不通过项进入治理待办，由对应阶段增量重生成。

## 索引格式

`wiki/index.md` 按类别组织：

```markdown
## Sources
## Sources
- [素材标题](sources/filename.md) — 一句话摘要 (YYYY-MM-DD)

## Domains
- [域名称](domains/filename.md) — 一句话范围说明 [N 个成员页]

## Entities
- [实体名](entities/filename.md) — 一句话描述 [N 个素材引用]

## Concepts
- [概念名](concepts/filename.md) — 一句话描述

## Analyses
- [分析标题](analyses/filename.md) — 一句话摘要 (YYYY-MM-DD)
```

- 条目格式固定为 `- [标题](相对路径.md) — 一句话摘要`（em dash 分隔），lint 校验，保证可被脚本解析。
- `wiki/exports/*.json` 为结构化 sidecar，不列入 index.md 的页面清单。

## 日志格式

`wiki/log.md` 按时间倒序：

```markdown
## [YYYY-MM-DD] <operation> | <title>
- 具体操作描述
- 影响的页面列表
```

operation 取值: `ingest`, `query`, `lint`, `update`, `init`, `wipe`, `graph`, `review`

- 前缀必须严格是 `## [YYYY-MM-DD] <op> | <title>`：这样 `grep "^## \[" log.md | tail -5` 才能取到最近 5 条。lint 校验该格式（`log_format`），写法不符即报 P2。

## 矛盾处理与权威等级

**先定权威等级，再决定是否问用户**。同级冲突才需要用户裁决，跨级冲突直接按等级处理并留痕：

| 等级 | 来源 | 处理 |
|------|------|------|
| 1（最高） | 原始素材正文（教材原文、标准原文、DDL/代码） | 以此为准 |
| 2 | 素材中的注释、图表、附录、他人讲义 | 低于原文；冲突时保留原文并标注 |
| 3（最低） | LLM 自身补充知识 | 必须单独标注「LLM 补充」，不得混入素材事实 |

同级冲突（两个素材说法不一致）时：

1. **不删除旧信息** — 保留两方观点
2. **标注矛盾** — 在相关段落使用 `> ⚠️ 矛盾：...` callout
3. **注明来源** — 分别标注两方信息的出处素材
4. **更新时间** — 标注各自信息的日期，便于判断时效性
5. **留给用户判断** — 涉及核心论点时提醒用户，并在 log.md 记待办
