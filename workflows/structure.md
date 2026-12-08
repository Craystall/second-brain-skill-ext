# Structure 工作流

把 PDF 的「章 → 节 → 页」骨架落成 sidecar 的 `structure`，并回答页级问题。结构是派生产物，可从 TOC 随时重建。

## 适用场景

- 新 PDF 收录前：先建结构，再逐节精读（结构先行，避免边读边猜章节边界）
- 已有 PDF 素材补结构层（lint 报 `structure_absent`）
- 用户问"第 41 页有什么""第 2.4 节覆盖哪些页"
- 结构导航页过期（章节调整、页码换算变更）

## 工作流程

### 1. 确认素材与页码约定

1. 读素材 sidecar，拿 `source.page_range`（印刷页 / PDF 页区间）与 `raw_file`。
2. 读 `<KB_WIKI>/conventions.md` 里的页码换算（如 `PDF 页 = 印刷页 + 9`）。
3. 区间必须是**整章整节**；只收录部分章节时，`print_range` 就是该部分的首尾页。

### 2. 取得 TOC

- 优先读 PDF 书签/目录页（`Read` 工具的 `pages` 参数读目录页），得到章、节的**起始印刷页**。
- 没有目录页或扫描版无文字层时，按页眉/章节标题逐页确认起始页。
- 生成模板：

```
python <skill-dir>/scripts/structure_extract.py init --out <KB_ROOT>/.state/toc-<slug>.json --slug <slug>
```

填 `chapters[].print_start` 与 `sections[].print_start`。**只填起始页**，结束页由脚本推导。
节标题与原书目录不一致时（"和/与"、简称），在该节加 `aliases`（如 `"aliases": ["切削热与切削温度"]`），供成员页匹配。

### 3. 构建结构

```
python <skill-dir>/scripts/structure_extract.py build \
  --wiki-dir <KB_WIKI> --source <slug> --toc <KB_ROOT>/.state/toc-<slug>.json --write
```

脚本做四件事：
1. 章/节区间推导：起始页 + 下一段起始页 − 1，末段收到 `print_range` 末尾；同时算 PDF 区间。
2. 逐页生成 `structure.pages[]`：归属章/节，`kind` / `forms` / `block_ids` 由 sidecar 现有块机械挂载。
3. 块挂载：按 `source_loc.page` 的 PDF 页码把 atom / formula / table / figure 挂到每个覆盖页；跨页块每页都登记。
4. 写 sidecar 前自动备份 `<slug>.json.bak-<时间戳>`，`schema_version` 升到 1.3。

### 4. 生成导航页与索引

```
python <skill-dir>/scripts/structure_extract.py build ... --outline --index
```

- 生成 `wiki/outline/<slug>-structure.md`（`type: outline`）：结构总表、章节明细（节 → 成员页）、块统计。
- `--index` 在 `index.md` 补 `## 结构（outline）` 条目（幂等）。
- 素材页 `## Related` 必须链接该导航页，否则 lint 报孤岛/反向链接缺失。

### 5. 校验

```
python <skill-dir>/scripts/structure_extract.py check --wiki-dir <KB_WIKI> [--source <slug>]
```

拦截：页序列缺页/重复、章/节区间空洞或重叠、页未归属、块未挂页、块页码越界、图号表号断号（P2）。
P0/P1 未清零不得发布；P2 逐项确认（断号可能原书缺号）。

### 6. 页级查询

```
python <skill-dir>/scripts/structure_extract.py page --wiki-dir <KB_WIKI> --source <slug> --page 41
```

输出：章/节、印刷页、页类型、块数量与分布，按公式 / 图 / 表 / 条目分组列出标题、ID、承载页、图号表号。
`--json` 供程序消费。

## 与其他步骤的衔接

- **ingest**：第 2 节"阅读素材"先跑本工作流的 1–3 步，再逐节精读；第 10 节聚合时生成 outline 页并更新 index。
- **blocks**：结构页的 `block_ids` 是块层的页级索引；四类物理目录物化见 `content_layout.py build`（B 层）。
- **graph**：结构不产生图节点；块节点由 `graph_builder.py --blocks` 生成。
- **lint**：`check_structure()` 直接调用本脚本的 `validate_structure()`，口径唯一。

## 注意事项

- **页不是写作单位**：不要为每页建 MD 页面；页信息只在 sidecar 的 `structure.pages[]` 与 `page` 查询里。
- **不要手填结束页**：区间由"起始页 + 下一段起始页"推导，手填必然漂移。
- **页码双记**：印刷页与 PDF 页同时保留；换算偏移写进 `coordinate`，不靠每次心算。
- **结构可重建**：TOC 变更后全量重跑，不要局部改 `pages[]`。
- **日志**：在 `wiki/log.md` 记 `## [YYYY-MM-DD] graph | 结构层重建 <slug>`（沿用 graph/update 操作名，避免新增枚举）。
