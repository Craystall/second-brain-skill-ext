> 阶段文件：由 `workflows/ingest.md` 拆分；只读取当前阶段。

### 7. 表格：HTML 可视化

> 目标：教材中的每张表在页面中以 HTML `<table>` 呈现，保留表头、单位、合并单元格与表注；同时在 JSON `tables[]` 中逐行结构化，便于程序读取。

#### 7.1 转写规则

1. **保留表号与表名**：`<caption>` 写"表 2-1 常用刀具材料的特性"，并在下方标注出处章节/页码。
2. **表头与单位**：单位放在表头单元格内（如"硬度"）或单独一行；复合单位（HRC/HRA/HV）按教材原样标注，不要换算。
3. **合并单元格**：跨行用 `rowspan`，跨列用 `colspan`；原表的合并语义必须保留。
4. **逐行保真**：数值、牌号、文字描述照录；看不清的格子填"—（原文模糊）"，不要猜。
5. **表注/脚注**：放入 `<tfoot>` 或表格后的注释段落；区间、温度、工艺说明不丢。
6. 表格前后用一句话说明：这张表回答什么问题、如何选用。

#### 7.2 页面内 HTML 表格模板

```markdown
### 常用刀具材料的特性（表 2-1，p.27 / PDF p.36）

<figure class="data-table">
<table>
  <caption>表 2-1 常用刀具材料的特性</caption>
  <thead>
    <tr>
      <th scope="col">种类</th><th scope="col">牌号</th><th scope="col">硬度</th>
      <th scope="col">维持切削性能的最高温度 / ℃</th><th scope="col">抗弯强度 / GPa</th>
      <th scope="col">工艺性能</th><th scope="col">用途</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td>碳素工具钢</td><td>T8A、T10A、T12A</td>
      <td>63~65 HRC（81~83 HRA）</td><td>200~250</td><td>2.2</td>
      <td>可冷加热成形，工艺性能好，磨削性好，需热处理</td>
      <td>只用于手动刀具，如手动丝锥、板牙、铰刀、锉刀等</td>
    </tr>
    <tr>
      <td>硬质合金</td><td>钨钴类：YG3、YG6、YG8；钨钴钛类：YT5、YT15、YT30</td>
      <td>89~94 HRA</td><td>800~1000</td><td>0.9~2.45</td>
      <td>压制烧结后使用，不能冷热加工，多镶片使用，无需热处理</td>
      <td>车刀刀头大部分采用硬质合金；可镶刀片使用</td>
    </tr>
  </tbody>
</table>
</figure>
```

> Obsidian 与多数 Markdown 渲染器支持内联 HTML；如需样式，可在页面或知识库全局 CSS 中为 `.data-table table` 设置边框、表头底色等。

#### 7.3 表格 JSON Schema（`tables[]`）

```json
{
  "table_id": "cutting-tool-materials__table-2-1",
  "block_id": "cutting-tool-materials__table-2-1",
  "owner_page": "concepts/cutting-tool-materials.md",
  "caption": "表 2-1 常用刀具材料的特性",
  "headers": ["种类", "牌号", "硬度", "最高温度/℃", "抗弯强度/GPa", "工艺性能", "用途"],
  "units": { "硬度": "HRC/HRA", "最高温度": "℃", "抗弯强度": "GPa" },
  "rows": [
    ["碳素工具钢", "T8A、T10A、T12A", "63~65 HRC（81~83 HRA）", "200~250", "2.2", "…", "…"],
    ["硬质合金", "YG3、YG6、YG8；YT5、YT15、YT30", "89~94 HRA", "800~1000", "0.9~2.45", "…", "…"]
  ],
  "merged_cells": [ { "type": "rowspan", "row": 0, "col": 0, "span": 3 } ],
  "notes": [],
  "relations": [
    { "to": "cutting-tool-materials__carbide", "type": "references", "note": "表内硬质合金行对应硬质合金条目" }
  ],
  "source_loc": { "section": "第二章 第二节 刀具材料", "page": "p.27 / PDF p.36", "locator": "表 2-1" },
  "html": "<table>…</table>"
}
```
