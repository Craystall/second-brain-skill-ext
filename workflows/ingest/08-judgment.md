> 阶段文件：由 `workflows/ingest.md` 拆分；只读取当前阶段。

### 9. 判断轮：域划分、归属、关系边（归类）

基础页（source/entity/concept）全部落盘后，**独立执行一轮判断**，只基于已写入的内容，不重新引入未落盘的推断。五件事按序做：

1. **域划分（主题域候选）**：先跑 `python <skill-dir>/scripts/domain_tool.py audit --wiki-dir <KB_WIKI>` 拿域层现状（已有域、成员数、未挂域页面、成员清单不一致项），再读本批页面主题，判断
   - 已有域能否容纳本批页面（能 → 复用，不新建）；
   - 是否需要新域（同主题页面 ≥ 3 个、或跨素材出现同一主题）；
   - 是否需要父子域（域下成员 > 10 或明显可再分层）。
   产出 `[{domain_id, title, aliases, tags, scope, members[]}]` 候选清单。**域划分必须经用户确认**（场景 D），不得自行决定。

2. **层级归属 + 域归属（两件事，不要混）**：为生成轮留空 `parent` / `domains` 的页面确定归属。
   - **层级归属（`parent`，单值）**：记录"出自哪本书哪一节"。已有域也**不改变** `parent` —— `parent` 仍指向章级概念页，保持素材树完整。
   - **域归属（`domains`，多值）**：记录"讲的是哪件事"。一页可属多个域（如「刀具磨损与刀具寿命」同属切削机理、切削用量、刀具技术）。域划分与归属都属主观判断，需经用户确认。
   - 归属唯一的直接写入；有多个可能的进候选清单。
   - `parent` 用 Edit 手写：`level` = 父页 `level + 1`，`path` = 父页 `path` + 自身标题（根页 `level: 0`、`path` 留空），详见 SCHEMA「层级树」。
   - **`domains` 不要手写**，写进计划文件后由脚本落盘（下一步），避免与域页成员清单脱钩。

3. **页面级关系边定型**：把候选清单中的关系逐条定类型（枚举见 SCHEMA「关系边类型枚举」），写入 frontmatter `relations` 与 sidecar `relations[].type`。
   - 先修关系写 `prerequisite`（A 依赖 B 的掌握），不要压成 `references`；
   - 公式/原理被例题、工艺引用写 `applied_in`；
   - 只有"提到/参见"才用 `references`。

4. **原子级关系边（必做，不得跳过）**：为每个 atom 产出 `relations`：
   - 至少一条 `belongs_to` 指向所属页面；
   - 语义边按实际关系取 `computed_by`（公式依赖某参数）/ `applied_in`（公式被某例题用）/ `prerequisite` / `parallel` / `example_of` / `references`；
   - 写入 sidecar `atoms[].relations`，并同步汇入顶层 `relations[]`（端点用 atom_id）；
   - 校验口径：`atoms[].relations` 覆盖率应接近 100%，全空即视为本轮未执行（lint 报 `atom_relations_empty`）。

5. **聚类与升级候选**：页面合并、atom 独立成页升级、跨章对比页（analysis）建议，只出候选不直接执行。

6. **人工门禁**：候选清单非空时用 AskUserQuestion 一次性确认（场景 D），确认结果写回；用户未确认的候选写入 `wiki/.state/<slug>.json` 的 `pending_judgement` 与 log.md 待办，不落盘。

> 域页本身在第 10 节创建（聚合阶段）：域页的「## 成员」必须与各页 `domains` 双向一致，顺序是"判断轮定域 → 聚合阶段建域页 → 写页面 `domains` → 校验成员清单对账"。注意域页**不是**页面 `parent` 的目标，写 `domains` 不会触发 `tree_parent_missing`。

**场景 D：域划分 / 归属 / 聚类候选确认**
```json
{
  "questions": [{
    "question": "以下判断需要确认：\n\n· 主题域划分: 新建「切削原理」域，成员 [[cutting-force]] [[cutting-heat-temperature]] [[tool-wear-life]]\n· 「XX」归属候选: [[chapter-a]] 或 [[domain-b]]\n· 「YY」与 [[zz]] 建议合并 / 建议独立成页\n\n如何处理？",
    "header": "归属与聚类",
    "multiSelect": false,
    "options": [
      {"label": "按候选建议执行", "description": "采纳列出的域划分、归属与聚类建议"},
      {"label": "逐项讨论", "description": "对每个候选单独确认"},
      {"label": "全部搁置", "description": "候选记入 log.md 待办，本次不写入"}
    ]
  }]
}
```

归属明确、无候选时本阶段静默完成，不打断用户（但**原子级关系边仍必须写**，它不属于"待确认候选"，属必做项）。

### 10. 聚合高阶内容（依赖第 9 节完成）

高阶内容是**多对一聚合**，必须等基础页与判断轮全部就绪后生成：

1. **主题域页（最先做，脚本 + 判断分工）**

   机械部分交给脚本，判断部分自己写。**不要手写 `domains` 字段或 `## 成员` 清单** —— 这两处是同一事实的两份拷贝，手写必然漂移。

   ```bash
   # ① 出计划模板（已挂域的页面原样列出、待归属页面留空，避免漏页也避免误改老页面）
   python <skill-dir>/scripts/domain_tool.py plan --wiki-dir <KB_WIKI> --out <KB>/.state/domain-plan.json

   # ② 编辑计划文件：domains[] 补 title/aliases/tags/scope；assignments{} 给每页填域 id 列表
   #    source 页覆盖域默认按成员页推导，需要特例才写 source_domains

   # ③ 落盘（不加 --write 只预览：只出报告，一个字节都不写）
   python <skill-dir>/scripts/domain_tool.py apply --wiki-dir <KB_WIKI> --plan <KB>/.state/domain-plan.json --write
   ```

   **计划文件的三种语义**（写错会静默改错数据，务必看清）：
   - `assignments` 里**未出现**的页面 → 保持原样，不动
   - `assignments` 里**显式空列表** `[]` → 清空该页归属（删掉 `domains` 字段）
   - `source_domains` 里**未出现**的素材 → 按成员页自动推导；**显式空列表** → 清空

   所以增量场景只写变动的页面即可，不需要把全库重列一遍。

   脚本做的事（确定性，可校验）：
   - 建/更新 `wiki/domains/<domain-id>.md`（frontmatter、`## 成员`、`## Related` 兄弟域、`sources`、sidecar 镜像）
   - 给成员页写 `domains: [...]`（多值），**不动 `parent`**
   - `## 成员` 与 `## Related` 保留已有人工描述与顺序，只增删条目
   - 同步 `exports/*.json`：`pages[].domains`、`source.domains`、`relations[]` 的 `belongs_to` / `covers`（写前自动备份）

   必须自己做（判断，不可机械化）：
   - 域的划分、命名、`scope` 一句话
   - 每页归属哪个域（可多值）
   - 域页的 `## 关键知识` 正文 —— 脚本留 `<!-- STUB: 待判断轮撰写 -->` 占位，**必须替换掉**，否则 lint 报 `domain_stub`（P1）
   - 域页的 `## 范围` 也属判断内容（计划里 `scope` 填了会自动带上）

2. **source 页挂域**：`domains` 由脚本按成员页推导并写入（builder 据此生成 `covers` 边）；正文「章节导航树」仍按素材目录组织，作为"这本书怎么讲"的入口。
3. **source 页「章节导航树」**：按素材目录组织嵌套列表，每个节点 `[[链接]]` 到对应概念页；这是"深度树"的人类可读入口。若已建域，导航树下方加一行"本素材覆盖域：[[domain-a]]、[[domain-b]]"。
4. **`wiki/index.md`**：对应分类下添加新条目（`## 主题域` 在 `## 素材` 之后），条目格式严格为 `- [标题](相对路径.md) — 一句话摘要`。
5. **`wiki/overview.md`**：更新统计数据（页面数、域数、atom 数、公式数、表格数、图片数）与近期活动；「知识图谱摘要」改为**知识树大纲**（域 → 子域 → 主题页）+ 跨域关系简评。
6. **`wiki/log.md`**：顶部（`# Wiki Log` 标题之后）追加操作记录，**条目格式必须是 `## [YYYY-MM-DD] ingest | <标题>`**；内容含：新建/更新页面清单、atom/公式/表格/图片数量、域划分与归属确认结果、判断轮候选及确认结果（未确认候选列为待办）。
7. **域层收口**：`domain_tool.py apply` 之后跑 lint，`domain_member_missing` / `domain_member_undeclared` / `domain_stub` / `domains_dangling` 必须全部清零。这四项是域层最容易漂移的地方，且都是机械可查的。
8. `wiki/exports/` 下的 JSON / HTML 文件不加入 index.md 的页面清单。
