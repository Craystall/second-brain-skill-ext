# Lint 工作流

对知识库进行健康检查，发现问题并提供修复建议。

> 📌 **路径约定**: 本文档中的 `raw/`、`wiki/` 均指当前知识库的绝对路径，由 SKILL.md 路由时确定（`KB_RAW`、`KB_WIKI`）。`KB_LANG` 为当前知识库的语言设置。

## 工作流程

### 1. 运行确定性检查脚本

**首先**运行 `python <skill-dir>/scripts/lint.py --wiki-dir <KB_WIKI> --raw-dir <KB_RAW> --json`，获取脚本检测到的结构性问题。脚本覆盖以下确定性检查：

- 断链（`[[link]]` 指向不存在的页面）
- `[[raw/...]]` wikilink 误用（应用普通 Markdown 链接）
- Frontmatter 完整性（必填字段、type 合法性，含 `domain`）
- Frontmatter 禁止语法（块标量 `|` / `>`、布尔词作键、前导零数字；`unsupported_frontmatter_syntax`，P1）
- index.md 与实际文件一致性
- 双向链接完整性（A→B 则 B→A）
- 孤岛页面（入站引用含正文 wikilink、显式 relations、parent、domains）
- entity/concept 页面缺少 sources 字段
- entity/concept 页面缺少出处定位字段（章节 / 页码 / 时间戳）
- `wiki/exports/*.json` sidecar 可解析、顶层字段完整、`pages[].file` 引用存在、公式 `python.code` 可编译
- sidecar `relations[].type` 在边类型枚举内（1.0 旧格式缺 type 降级 P2）
- **源材料腐化对账**：`ingest_meta.raw_sha256` 与当前 raw 文件哈希一致（不一致报 `source_drift`，建议增量重收录）
- **原子关系覆盖率**：`atoms[].relations` 全空报 `atom_relations_empty`（P1，说明判断轮没执行）；低于 50% 报 `atom_relations_sparse`（P2）
- **收录覆盖率对账**：sidecar 的 `formulas/tables/figures` 数量不得大于页面实际 ```` ```python ```` / `<table>` / `<figure>` 数量（报 `coverage_gap`，P1，可能漏收录）
- `blocks/formulas/*.md` 的 `## 内容` 具备 python 可运行实现；旧版含「计算公式」小节的概念页也须有 python 代码块
- **公式脚本库对账**（`formula_export.py` 落盘后必须全绿）：未导出报 `formula_scripts_absent`（P2）；页面公式 atom 多于登记数报 `formula_script_out_of_sync`（P1）；登记表指向的脚本文件不存在报 `formula_script_missing`（P1）
- HTML `<table>` 带 `<caption>`、`<figure>` 带 `<figcaption>`、内联 `<svg>` 带 `aria-label`
- **层级树**：parent 指向存在、无树环、parent/path/level 配套、level=父 level+1、path 无首尾斜杠且段数与 level 一致、frontmatter relations 类型合法且目标存在
- **关系图对账**：graph.json 可解析、边类型白名单、边端点存在、页面节点与页面数量一致（原子节点不计入）、图不早于最新页面（stale）
- **主题域层**（`domain_tool.py` 落盘后必须全绿）：
  - `domain_layer_missing`（P1）— 已有 ≥2 份素材但无域页，检索会碎片化
  - `domain_type_mismatch`（P1）— `domains/` 下的页面 `type` 不是 `domain`
  - `domains_dangling` / `domains_not_list` / `domains_bad_item`（P1）— 页面 `domains` 引用了不存在的域，或不是字符串列表
  - `domain_member_missing` / `domain_member_undeclared`（P2）— 域页 `## 成员` 与各页 `domains` 声明**双向不一致**（同一事实两处手写，必然漂移）
  - `domain_stub`（P1）— 域页仍有 `<!-- STUB: 待判断轮撰写 -->`，说明脚本建了骨架但判断轮正文没写，检索会命中空壳页
  - `page_without_domain`（P2）— 已建域层但概念/实体页未挂域（被当 `parent` 的导航页豁免）
- **格式契约**：log.md 条目必须匹配 `## [YYYY-MM-DD] <op> | <title>`（保证 grep 可解析）、index.md 条目必须为 `- [标题](path.md) — 摘要`、页面章节顺序与章节名符合 SCHEMA 模板
- **评审时效**：`reviewed` 日期早于 `updated` 报待复审

将脚本输出作为 P0/P1 问题的基础，**不要重复检查脚本已覆盖的项目**。

### 2. LLM 补充检查（语义层评审）

在脚本结果基础上，用 LLM 能力补充**脚本无法检测的**语义问题。语义层评审按页面逐页过一遍四项清单，结论可度量：

| 评审项 | 判断内容 |
|--------|---------|
| 描述准确性 | 页面陈述与 `sources`/`source_loc` 指向的原始素材是否一致（抽查回源核对） |
| 口径一致性 | 同一术语/符号/公式在不同页面的定义、单位、系数是否一致 |
| 归属合理性 | 域划分是否成立、页面 parent 是否指向正确的域/章、章节路径是否符合知识结构 |
| 关系语义 | relations 边类型是否用对（先修写成 `references` 就是语义压平）、atom 关系是否漏建 |
| 证据链完整性 | 关键结论能否沿 sources + source_loc 回查；LLM 补充内容是否单独标注 |

- 页面 ≤ 30 时全量评审；更多时优先评审：新收录页面、`reviewed` 缺失或早于 `updated` 的页面（脚本已报 `review_outdated`）、被引用最多的枢纽页面（graph.json 入度 Top）
- 评审通过的页面在 frontmatter 写入/更新 `reviewed: 'YYYY-MM-DD'`；不通过的列入治理待办，不直接改内容（修复走确认流程）

#### P1 - 质量（LLM 补充）
- **语言一致性**: 使用 `KB_LANG` 设置，检查每个页面的主体内容是否使用了目标语言。列出不一致的页面，提供批量翻译选项（用户确认后逐页翻译，保留 frontmatter 和 [[链接]] 不变）
- **矛盾检测**: 扫描所有 `> ⚠️ 矛盾` 标记，汇总当前已知矛盾；同时检查不同页面间是否有未标记的互相矛盾的陈述
- **缺失页面**: 被 3 次以上 `[[引用]]` 但没有独立页面的概念/实体
- **陈旧信息**: updated 日期超过 30 天且有更新素材引用同一主题的页面
- **空白区块**: 页面中有 `_待补充_` 或空的章节

#### P2 - 建议（LLM 补充）
- **缺失交叉引用**: 内容相关但没有互相链接的页面
- **标签不一致**: 同一概念使用了不同的标签名
- **可合并页面**: 内容高度重叠的页面
- **新页面建议**: 基于现有内容，建议创建的新概念/实体页
- **数据空白与知识扩展**（使用 WebSearch 工具）:
  1. 识别知识库中明显的信息缺口（如被多个页面引用但缺乏深度的主题）
  2. 使用 **WebSearch** 工具搜索相关领域的最新进展、关键论文、权威资源
  3. 输出建议列表，每条包含：缺口描述、搜索到的推荐来源（标题+链接）、建议的收录优先级
  4. 格式示例：
     ```
     🔍 知识扩展建议（基于 web search）:
     - [[memex]] 页面提到了 Ted Nelson 的超文本但无详细内容
       → 推荐: "Ted Nelson and the Xanadu Project" (https://...)
       → 优先级: 中
     - [[manufacturing-ai]] 缺少 2026 年最新进展
       → 推荐: "State of AI in Manufacturing 2026" (https://...)
       → 优先级: 高
     ```

### 3. 生成报告

输出结构化的检查报告：

```markdown
## Wiki 健康检查报告 (YYYY-MM-DD)

### 📊 统计
- 总页面数: N
- 素材摘要: N
- 实体页面: N
- 概念页面: N
- 分析页面: N
- 关系图: N 节点 / M 边 / 深度 D（graph.json 状态: 最新/过期/缺失）

### 🔴 P0 - 需要修复
- [ ] 问题描述 → 修复方案

### 🟡 P1 - 建议改进
- [ ] 问题描述 → 改进方案

### 🟢 P2 - 可选优化
- [ ] 建议描述

### 🧭 语义层评审
- 本轮评审 X 页：通过 Y（已写 reviewed），待治理 Z
- 治理待办: [ ] 页面 — 问题 — 建议处理方式（含上轮遗留）

### 🚦 发布结论
- 可发布 / 阻断（P0 未清零时明确标注"阻断"，列出阻断项）
```

### 4. 执行修复

向用户展示报告后：
- P0 问题建议立即修复，请求用户确认
- P1 问题逐项确认
- P2 问题仅作建议

用户确认后执行修复，并更新 `wiki/log.md`。

## 注意事项

- Lint 操作不会删除任何页面，只会建议合并或更新
- 如果问题数量很多，分批展示，避免信息过载
- 每次 lint 后在 log.md 记录检查结果摘要
- **持续巡检**：同一套规则既用于构建后门禁，也作为定期巡检——建议每收录 5-10 份素材或每周跑一次；`source_drift` / `review_outdated` / `graph_stale` 是腐化信号，进入治理待办后由 ingest 增量重生成或 `/wiki graph` 重建处理
- 治理待办跨轮跟踪：上轮未解决项在本轮报告中保留并标注"遗留"
