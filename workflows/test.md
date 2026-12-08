# Test 工作流

人工验收知识库的三个核心工作流（ingest、query、lint），验证架构完整性。脚本级回归测试请运行 `python -m pytest`，本文件不是自动化测试套件。

> 📌 **路径约定**: 本文档中的 `raw/`、`wiki/` 均指当前知识库的绝对路径，由 SKILL.md 路由时确定（`KB_RAW`、`KB_WIKI`）。测试前需先通过知识库选择或 `/wiki init` 确定目标知识库。

## 测试流程

### Test 1: 架构完整性检查

验证目录结构和核心文件是否存在：

```
检查项:
- [ ] raw/ 目录存在
- [ ] raw/assets/ 目录存在
- [ ] wiki/ 目录存在
- [ ] wiki/sources/ 目录存在
- [ ] wiki/domains/ 目录存在
- [ ] wiki/entities/ 目录存在
- [ ] wiki/concepts/ 目录存在
- [ ] wiki/analyses/ 目录存在
- [ ] wiki/exports/ 目录存在（收录时自动创建，用于 JSON sidecar）
- [ ] wiki/index.md 存在且包含正确的分类标题（含 ## Domains）
- [ ] wiki/log.md 存在且包含初始记录
- [ ] wiki/overview.md 存在且包含 frontmatter
- [ ] <skill-dir>/SCHEMA.md 存在且包含 schema 定义
- [ ] <skill-dir>/SKILL.md 存在
- [ ] <skill-dir>/.gitattributes 存在且声明 `eol=lf`（避免 Windows 写入 CRLF）
- [ ] <skill-dir>/workflows/ingest.md 存在（入口索引）
- [ ] <skill-dir>/workflows/ingest/ 目录存在且包含 9 个阶段文件（01-output ~ 09-link-verify）
- [ ] <skill-dir>/workflows/query.md 存在
- [ ] <skill-dir>/workflows/lint.md 存在
- [ ] <skill-dir>/workflows/wipe.md 存在
- [ ] <skill-dir>/workflows/graph.md 存在
- [ ] <skill-dir>/workflows/clip.md 存在
- [ ] <skill-dir>/scripts/lint.py 存在
- [ ] <skill-dir>/scripts/graph_builder.py 存在
- [ ] <skill-dir>/scripts/fmparse.py 存在（无 PyYAML 时的降级解析）
- [ ] <skill-dir>/scripts/io_utils.py 存在（统一 LF 写入，避免 Windows CRLF）
- [ ] <skill-dir>/scripts/web_clip.py 存在（公众号/知乎/CSDN/通用网页收录）
- [ ] <skill-dir>/scripts/structure_extract.py 存在
- [ ] <skill-dir>/scripts/content_layout.py 存在
- [ ] <skill-dir>/scripts/formula_export.py 存在
- [ ] <skill-dir>/scripts/concept_tool.py 存在
- [ ] <skill-dir>/scripts/block_tool.py 存在
- [ ] <skill-dir>/scripts/domain_tool.py 存在（`audit` / `plan` / `apply` 三个子命令）
- [ ] 零依赖自检：`python <skill-dir>/scripts/lint.py --help` 能正常输出（不需要 pip install）
- [ ] `python <skill-dir>/scripts/domain_tool.py audit --wiki-dir <KB_WIKI>` 能正常输出 JSON
```

使用 Glob 和 Read 工具逐项验证，报告结果。

### Test 2: Ingest 工作流测试

1. 检查 `raw/` 下是否有测试素材 `raw/test-sample.md`
2. 如果不存在，创建一个测试素材：
   ```markdown
   # Vannevar Bush 与 Memex 的构想

   1945年，Vannevar Bush 在《As We May Think》文章中提出了 Memex 的概念...
   （包含实体：Vannevar Bush、Memex；概念：关联记忆、知识管理）
   ```
3. 执行 ingest 流程（调用 /wiki ingest test-sample.md 的逻辑）
4. 验证：
   - [ ] `wiki/sources/test-sample.md` 已创建
   - [ ] 文件包含正确的 frontmatter（实体/概念页带出处定位字段，无页码时注明"位置不可考"）
   - [ ] `wiki/index.md` 已更新，包含新条目
   - [ ] `wiki/log.md` 已更新，包含 ingest 记录
   - [ ] `wiki/overview.md` 的 source_count 已更新
   - [ ] `wiki/exports/<source-slug>.json` sidecar 已生成（format=both/json），顶层字段（pages/atoms/formulas/tables/figures/relations）完整，schema_version=1.3 且记录 raw_sha256
   - [ ] 公式块页含 ```python 可运行代码块；对比数据以 HTML `<table>` 呈现；图示以 `<figure>`/内联 SVG 呈现
   - [ ] 归属明确的页面带 parent/path/level；显式关系带枚举 type；生成轮未写入无据推断
   - [ ] **判断轮产出**：`atoms[].relations` 非空（每个 atom 至少 belongs_to）；域划分候选经确认后落盘为 `domains/*.md`
   - [ ] `wiki/exports/graph.json` + `graph.html` 已由 graph_builder.py `--atoms` 生成，页面节点数与页面数对账一致、原子节点数 = atoms 数

### Test 3: Query 工作流测试

1. 执行查询："Memex 是什么？"
2. 验证：
   - [ ] 回答引用了 wiki 中的相关页面
   - [ ] 回答包含 `[[` 格式的页面引用
   - [ ] 回答基于知识库内容而非 LLM 自身知识

### Test 4: Lint 工作流测试

1. 执行 lint 检查
2. 验证：
   - [ ] 生成了结构化报告
   - [ ] 报告包含统计数据
   - [ ] 报告按优先级分类
   - [ ] 检测到测试产生的任何问题（如缺失的交叉引用）
   - [ ] sidecar JSON 可解析，公式 Python 代码可编译，HTML 表格/图示标签完整
   - [ ] 树/图检查生效：parent 断链、树环、非法边类型、graph 数量对账、source_drift 能被检出

### Test 5: Graph 工作流测试

1. 运行 `python <skill-dir>/scripts/graph_builder.py --wiki-dir <KB_WIKI> --html --backfill --atoms --json`
2. 验证：
   - [ ] graph.json 顶层含 schema_version/stats/roots/nodes/edges，stats 含 nodes / atom_nodes
   - [ ] 层级树：roots 指向域或 source 页，children 与 parent 互逆，level 逐层 +1
   - [ ] 边类型全部在白名单（belongs_to/covers/prerequisite/applied_in/references/computed_by/parallel/example_of/wikilink）
   - [ ] 原子节点 scope=atom 且不进 children、不作 roots；带 --atoms 时原子端点保留为 atom 节点
   - [ ] children 已回填 frontmatter；graph.html 含树大纲与 SVG
   - [ ] 篡改测试：向 graph.json 加入端点不存在的边后重跑 lint，能检出 graph_dangling_edge

### Test 6: Clip 工作流测试

1. 运行 `python <skill-dir>/scripts/web_clip.py --raw-dir <KB_RAW> --dry-run --json https://example.com`
2. 验证：
   - [ ] `status=dry_run`，标题为 `Example Domain`，且不落盘
   - [ ] `--json` 输出含 `platform/title/body_chars/warnings`
   - [ ] 对登录/付费/验证页（如无 cookie 的知乎）返回 `blocked`，不写半成品
   - [ ] 已知平台正文容器缺失时返回 `blocked`，不把验证页当正文
3. 正式抓取一个公开文章后，检查 `raw/<slug>.md` 与 `raw/assets/<slug>/meta.json`，再执行 ingest 验证图片路径改写。

### Test 7: 清理

测试完成后询问用户是否保留测试数据：
- 保留：测试素材留在 wiki 中作为示例
- 清理：删除测试产生的所有文件，恢复 index.md 和 log.md

## 结果汇总

```
========================================
  Wiki 人工验收报告
========================================
  架构完整性:    ✅/❌ (N/M 通过)
  Ingest 工作流: ✅/❌ (N/M 通过)
  Query 工作流:  ✅/❌ (N/M 通过)
  Lint 工作流:   ✅/❌ (N/M 通过)
  Graph 工作流:  ✅/❌ (N/M 通过)
  Clip 工作流:   ✅/❌ (N/M 通过)
========================================
  总计: N/M 通过
========================================
```
