> 阶段文件：由 `workflows/ingest.md` 拆分；只读取当前阶段。

### 8. 图片：HTML / SVG 结构化可视化

> 目标：每张图都先被"读懂"再落库——结构图拆出零件清单，流程图拆出节点与流向，分类图拆出类别，数据图抽出数据点；然后用 HTML（必要时内联 SVG）在页面中重建可视化，原图号与出处必须保留。

#### 8.1 图片分类与处理方式

| 图类 | 识别特征 | 处理方式 |
|------|---------|---------|
| `structure` 结构示意图 | 刀具/夹具/部件剖面图，带①②③零件编号 | HTML `<figure>`：图名 + 编号零件清单（`<ol>`）+ 装配/配合关系描述；能保存原图则附 Markdown 图片引用 |
| `blockflow` 原理/框图 | 方框 + 箭头的测量系统、传动系统 | HTML 节点列表 + 箭头关系文字；必要时用内联 SVG 画方框与流向 |
| `classification` 分类对比图 | 多子图 a/b/c、并列类别（如切屑类型） | HTML 网格卡片，每个子图一栏：名称 + 特征 + 对应 atom 链接 |
| `data-chart` 数据曲线图/柱状图 | 坐标轴、刻度、数据柱/曲线 | 先抽取数据点到 HTML 表格，再用内联 SVG 重绘柱状/折线图；数值不可考时只保留定性趋势并注明"图中数值不可考" |

#### 8.2 转写规则

1. **图号照录**：`图 2-35`、子图 `a) / b) / c)` 原样记录。
2. **零件编号一一对应**：图下注释"1—上轧辊 2—主动轧辊…"必须编号完整地进入清单，不得遗漏。
3. **数据保真**：数据图只抄读坐标轴上可辨识的刻度与柱高；读不出精确值时给区间或定性描述，禁止编造数值。
4. **关系可叙述**：箭头方向、输入输出、配合面、受力方向用文字写清。
5. **原图引用**：图片已保存到 `raw/assets/` 时，在 HTML 块内保留 `![描述](../../raw/assets/xxx.png)`；否则仅用 HTML 块承载结构化描述。

#### 8.3 页面内图示模板

**结构示意图（structure）**：

```markdown
### 切削合力与分力（图 2-35，p.32 / PDF p.41）

<figure class="figure-structure">
  <figcaption>图 2-35 切削合力和分力</figcaption>
  <ol>
    <li><b>F_r</b>：作用在刀具上的合力（国标 F）</li>
    <li><b>F_z</b>：主切削力（国标 F_c），沿主运动方向</li>
    <li><b>F_x</b>：进给抗力（国标 F_f），沿进给方向</li>
    <li><b>F_y</b>：背向力（国标 F_p），垂直于进给与主运动方向</li>
  </ol>
  <p>合力按三个相互垂直的方向分解；F_y 方向无位移，不消耗切削功率。</p>
</figure>
```

**数据柱状图（data-chart，内联 SVG 示例）**：

```markdown
### 不同刀具材料铣削刀具寿命对比（图 2-49，p.51 / PDF p.60）

<figure class="figure-chart">
  <figcaption>图 2-49 用不同镀膜刀具材料铣削合金钢和铸铁时的刀具寿命（VB=0.2 / 0.3 mm）</figcaption>
  <table>
    <thead><tr><th>工件材料</th><th>刀具材料</th><th>切削速度 v_c /(m/min)</th><th>进给量 f /mm</th><th>刀具寿命 /min</th></tr></thead>
    <tbody>
      <tr><td>40CrMnMo7</td><td>P25 未镀膜</td><td>300</td><td>0.5</td><td>≈400</td></tr>
      <tr><td>40CrMnMo7</td><td>K05 氧化陶瓷</td><td>800</td><td>0.15</td><td>≈330</td></tr>
    </tbody>
  </table>
  <svg viewBox="0 0 520 220" role="img" aria-label="刀具寿命柱状图">
    <!-- 按上表数据绘制柱形；纵轴刀具寿命 min，横轴刀具材料 -->
  </svg>
</figure>
```

#### 8.4 图片 JSON Schema（`figures[]`）

```json
{
  "figure_id": "cutting-force__fig-2-35",
  "block_id": "cutting-force__fig-2-35",
  "owner_page": "concepts/cutting-force.md",
  "no": "图 2-35",
  "title": "切削合力和分力",
  "kind": "structure",
  "subfigures": [],
  "parts": [
    { "no": "F_r", "name": "切削合力", "note": "作用在刀具上的合力" },
    { "no": "F_z", "name": "主切削力", "note": "沿主运动方向" }
  ],
  "data": { "axes": [], "points": [] },
  "relations": [
    { "to": "cutting-force__resultant", "type": "references", "note": "合力分解为三个相互垂直的分力" },
    { "to": "cutting-force__pc", "type": "prerequisite", "note": "分力是计算切削功率的前提" }
  ],
  "source_image": "raw/assets/fig-2-35.png",
  "source_loc": { "section": "第二章 第四节", "page": "p.32 / PDF p.41", "locator": "图 2-35" },
  "html": "<figure class=\"figure-structure\">…</figure>"
}
```

- `owner_page` 可由生成轮显式填写，也可由 `<owner>__<slug>` 前缀推导；`block_id` 不再单独回填，块 ID 就是 `figure_id` / `table_id` / `formula_id` / `atom_id`。
- `relations` 用 `{to, type, note}`；旧库的自由文本数组仍可读，lint 报 `block_relations_untyped`（P2）。

### 8.5 内容块物化：文本 / 图 / 表 / 公式四目录（B 层）

四类内容按**形式**物理分目录，一物一页；链接靠双向 Related，不靠目录相邻。

1. **出计划**（只统计，不写文件）：
   `python <skill-dir>/scripts/content_layout.py plan --wiki-dir <KB_WIKI> --source <slug>`
   输出四类块数量与目标目录；同时检测**块 ID 大小写冲突**（Windows/macOS 会互相覆盖），有冲突先改 ID。
2. **物化落盘**：
   `python <skill-dir>/scripts/content_layout.py build --wiki-dir <KB_WIKI> --source <slug> --write`
   - `blocks/texts/<block_id>.md`：文字原子，`## 内容` 放定义/正文/符号/条件。
   - `blocks/figures/<block_id>.md`：图，`## 内容` 放 HTML/SVG 结构化描述。
   - `blocks/tables/<block_id>.md`：表，`## 内容` 放 HTML 表格。
   - `blocks/formulas/<block_id>.md`：公式，`## 内容` 放 LaTeX、符号表与 Python 实现。
   - 写前自动备份 `blocks/` 与被改写的承载页到 `.state/content-backup-<时间戳>/`。
3. **双向链接**（脚本已同时写两端）：
   - 块页 `## Related` → `[[承载页]]`。
   - 承载页 `## Related` 内 `### 内容块（按形式）` → 四组块页链接。
   - 块↔块类型化边（`graph.json` 中的 `applied_in / prerequisite / uses / references / parallel` 等）在两端各写一条，方向用「关联 / 反向关联」标注。
4. **对账与检索**：
   - `content_layout.py audit --wiki-dir <KB_WIKI>`：应有块数 vs 四目录实有页、frontmatter、双向链接，必须全绿。
   - `concept_tool.py audit --wiki-dir <KB_WIKI>`：概念页不得再出现 `## 定义` / `## 计算公式` / `## 图示` 等明细章节，必须全绿。
   - `block_tool.py find --wiki-dir <KB_WIKI> --form figure --kind structure`：回答"所有结构图在哪"。
   - `block_tool.py related --wiki-dir <KB_WIKI> --block-id <block_id> [--type prerequisite]`：沿 `graph.json` 查块节点进出边，回答"这张图和哪些公式互为前提"；需先跑第 11 节的 `--blocks` 建图。
5. **索引**：块页不塞进根 `index.md`（333 条会淹没主题页），由四类目录 + `find` 编目；根 index 只保留主题入口。

**硬规则**
- 块页是 sidecar 的派生产物，`content_layout.py build` 可重建，**不手改**；改了会被 audit 判不一致。
- 图/表 `relations` 必须写成 `{to, type, note}`，类型取「关系边类型枚举」；自由文本 lint 报 `block_relations_untyped`（P2）且无法入图。
- 同一 ID 同时登记为 atom 与 figure/table 时，**块形式优先**：只生成一条块页，不建重复 atom 节点。
- 标题里的 `/` 在 `path` 中替换为 `／`，否则路径层级会虚增、lint 报 `path_level_mismatch`。
- 块页生成/审计只有 `content_layout.py` 一条链路；`block_tool.py` 只读检索与关系查询，不再承担拆分、登记、补链接。
