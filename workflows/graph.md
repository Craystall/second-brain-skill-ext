# Graph 工作流

重建知识库的层级树与关系图（`exports/graph.json` + `graph.html`），输出结构报告。图是派生产物，本工作流不改页面正文（`--backfill` 仅回填 frontmatter 的 `children` 字段）。

> 📌 **路径约定**: 本文档中的 `wiki/` 指当前知识库的绝对路径，由 SKILL.md 路由时确定（`KB_WIKI`）。

## 适用场景

- ingest / query / wipe 之后图缺失或过期（lint 报 `graph_missing` / `graph_stale` / `graph_count_mismatch`）
- 用户想浏览"深度树 + 广度图"（层级大纲、关系可视化）
- 存量旧页面补齐层级字段后重建
- 规范升级后批量校验树环、断链归属、非法边类型
- 需要对象级检索（"哪个公式用到某参数"）→ 用 `--atoms` 建原子节点

## 工作流程

### 1. 运行构建脚本

```
python <skill-dir>/scripts/graph_builder.py --wiki-dir <KB_WIKI> --html --backfill --atoms --json
```

脚本确定性执行（不经 LLM）：扫描 frontmatter `parent` / `domains` / `relations` + 正文 `[[wikilink]]` + sidecar `relations[]`，推导层级树（children/path/level），按优先级去重建边（parent/domains > frontmatter > sidecar > wikilink），产出 graph.json 与 graph.html。

**关于 `--atoms`**：

- 带 `--atoms`：sidecar 里的 atom 变成 `scope: atom` 的节点，原子级关系保留原端点 → "哪些公式用到 $a_p$""这个定义被哪些例题引用"可沿图遍历。
- 不带：atom 端点折叠为所属页面，只有页面级粗视图。
- 原子节点**不进 children、不作 roots、不参与 SVG 布局**，只进 nodes/edges 与边清单，所以不会污染层级树。

### 2. 解读摘要并报告

读取脚本 JSON 摘要，向用户输出结构报告：

```markdown
## 关系图报告 (YYYY-MM-DD)

- 页面节点 N ｜ 原子节点 K ｜ 边 M（belongs_to X / covers C / references Y / prerequisite P / applied_in A / computed_by Z / parallel Q / example_of E / wikilink W）
- 树根: <域 / source 列表> ｜ 最大深度 D ｜ 孤岛页面 O
- 枢纽知识点（入度 Top5）: <页面 + 入度>
- 兜底边占比: W/M（> 60% 说明类型化边太少，应回判断轮补边）
- ⚠️ 异常: dangling（断链归属/关系）/ cycles（树环）/ warnings（level 不一致、非法边类型等）
- 产物: exports/graph.json ｜ exports/graph.html
```

`dangling` / `cycles` 非空时脚本非零退出：逐项列出并给出修复建议（改 parent、删非法关系、补目标页面），经用户确认后修复页面并**重跑脚本**。

### 3. 存量页面层级补全（可选，判断轮性质）

若大量页面缺 `parent/path/level`（树很浅、根下平铺）：

1. LLM 读取 source 页章节结构与各页面 `source_loc.section`，**推断归属候选**（不直接写入）
2. 用 AskUserQuestion 展示候选清单，请用户确认
3. 确认后批量写入 `parent/path/level`，重跑第 1 步

这是判断轮工作：推断只出候选，落盘必经确认。

### 4. 记录日志

在 `wiki/log.md` 顶部追加：

```markdown
## [YYYY-MM-DD] graph | 关系图重建
- 节点 N / 边 M / 深度 D；异常 X 项（处理结果）
- 产物: exports/graph.json, exports/graph.html
```

## 注意事项

- 图构建纯脚本、可重复、可全量重建；不要手写或手改 graph.json
- `--backfill` 只增删 frontmatter 的 `children` 行，不动其他字段与正文
- graph.json / graph.html 不进 index.md，不作为 Obsidian 图谱节点
- 本工作流不删除页面；发现孤岛/断链只报告并建议，修复走 ingest 局部重生成或 lint