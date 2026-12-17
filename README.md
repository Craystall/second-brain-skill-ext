# Second Brain Skill

**中文** | [English](README.en.md)

用 LLM 构建和维护的个人知识库。LLM 承担摘要、交叉引用、归档与一致性维护这些体力活，你负责选素材、提问、判断什么值得留下。

> **来源与归属**：本项目派生自 [ChavesLiu/second-brain-skill](https://github.com/ChavesLiu/second-brain-skill) v1.0（MIT License，上游版权归原作者），**不是上游官方仓库**。理念源头是 Andrej Karpathy 的 [LLM Wiki](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f)。
>
> 相对上游的增量：结构层（章 → 节 → 页，印刷页/PDF 页双坐标）、块页物理分类（文本 / 图 / 表 / 公式，一物一页）、主题域层、公式脚本库（可运行 Python + `--demo` 复现）、网络收录 `web_clip`、28 项 lint 门禁、53 个 pytest 与三平台 CI。上游 `workflows/` 的流程说明为沿用文本，已在文件头逐篇注明来源。

![知识图谱示例：合成示例知识库，6 个页面、17 条边](docs/demo-graph.png)

> 上图由 `scripts/graph_builder.py --html` 从 [`examples/demo-kb`](examples/demo-kb) 的合成示例生成，不含教材或第三方文章正文。

复现这张图和一次干净 lint：

```bash
python scripts/graph_builder.py --wiki-dir examples/demo-kb/wiki --html
python scripts/lint.py --wiki-dir examples/demo-kb/wiki --raw-dir examples/demo-kb/raw
```

30 秒验证结构层：

```bash
python scripts/structure_extract.py page --wiki-dir <kb>/wiki --source <slug> --page 41
# PDF p.41（印刷 p.32）｜ 第二章 金属切削原理与刀具 ｜ 2.4 切削力与切削功率
# 页类型: mixed ｜ 块 7（atom 4、figure 1、formula 2）
```

> 设计理念摘要与原始出处见 [IDEA.md](IDEA.md)

---

## 快速开始

### 1. 环境准备

- 安装 [Claude Code](https://claude.ai/code)（CLI 工具，也可用其他支持 Skills 的宿主）
- 安装 [Obsidian](https://obsidian.md/)（可选，用于浏览 wiki）
- Python 3.9+（脚本只依赖标准库，**无需 pip install**）
  - 可选：`pip install PyYAML` 让 frontmatter 解析更稳；不装也能跑（内置降级解析器）
- 可选：Windows 便携版 Python 抓 HTTPS 文章时建议 `pip install certifi`；也可用系统 CA、`--ca-file` 或 `--insecure`（仅可信来源）

### 1.5 安装 Skill 与注册知识库

把仓库放到宿主的 skills 目录，确保 `SKILL.md` 位于目录根：

| 宿主 | 建议位置 |
| --- | --- |
| Claude Code | `~/.claude/skills/wiki/` |
| 豆包办公 / Doubao | 该宿主的 `user_skills/wiki/`（如本机 `%LOCALAPPDATA%\\Doubao\\...\\user_skills\\wiki`） |
| 其他 Agent Skills 宿主 | 放到其文档约定的 skills 目录，保持目录名 `wiki` |

然后复制注册表模板并改成你自己的知识库路径：

```bash
cp registries.example.json registries.json
# 编辑 registries.json：name、path（绝对路径）、language
```

`registries.json` 已被 `.gitignore` 忽略；仓库里只保留模板，避免把本机路径推到公开仓库。

### 2. 初始化知识库

```
/wiki init
```

按提示输入知识库路径、名称和语言。支持多个知识库，多库时会自动询问操作哪个。

### 3. 可用命令

| 命令                 | 功能                                         |
| ------------------ | ------------------------------------------ |
| `/wiki init`       | 创建并注册新知识库                                  |
| `/wiki ingest`     | 收录新素材到知识库                                  |
| `/wiki clip <url>` | 抓取公众号 / 知乎 / CSDN / 网页公开文章为 `raw/*.md`，再走 ingest |
| `/wiki query <问题>` | 基于知识库回答问题                                  |
| `/wiki lint`       | 对知识库进行健康检查                                 |
| `/wiki graph`      | 重建层级树与关系图（graph.json / graph.html，含原子/块节点） |
| `/wiki structure`  | 章 → 节 → 页结构层：构建 / 校验 / 查某页有什么 / 出结构导航页     |
| `/wiki wipe`       | 重置/删除知识库内容                                 |
| `/wiki test`       | 运行人工验收清单（脚本回归测试见 `pytest`）                |

### 4. 收录你的第一份素材

```
1. 将素材文件（Markdown、PDF 等）放入知识库的 raw/ 目录
2. 在你的 AI 宿主（Claude Code / 豆包等）执行 `/wiki ingest`
3. LLM 自动阅读素材、创建摘要页、拆分实体和概念页、维护交叉引用
   （遇到矛盾或歧义时才会询问你）
```

### 5. 用 Obsidian 浏览

用 Obsidian 打开知识库目录，即可实时浏览 wiki 的图谱视图、反向链接和页面内容。

---

## 目录结构

Skill 安装在宿主约定的 skills 目录（Claude Code 默认 `~/.claude/skills/wiki/`，其他宿主见上节），知识库目录由用户通过 `/wiki init` 创建，可以有多个。

```
<skill-dir>/                  # Skill（全局安装；Claude Code 默认 ~/.claude/skills/wiki/）
├── SKILL.md                  #   主入口，路由子命令
├── SCHEMA.md                 #   Schema（LLM 页面规范）
├── README.md                 #   本文件
├── README.en.md              #   英文说明
├── IDEA.md                   #   设计理念摘要与原始出处
├── LICENSE                   #   MIT
├── CHANGELOG.md              #   版本记录
├── CONTRIBUTING.md           #   贡献指南
├── registries.example.json   #   知识库注册表模板（复制为 registries.json；后者不入库）
├── requirements-dev.txt      #   测试依赖（pytest / PyYAML / certifi）
├── pytest.ini                #   pytest 配置（testpaths / -ra）
├── tests/                    #   pytest 回归测试
├── examples/demo-kb/         #   合成示例知识库（README 演示图来源）
├── .github/workflows/ci.yml  #   三平台 × Python 3.9/3.13 CI
├── .gitignore                #   本机注册表、cookie、缓存等忽略规则
├── docs/                     #   Demo 截图
├── workflows/                #   各子命令的详细工作流
│   ├── extensions.md         #   可选扩展索引（clip / 公式脚本导出 / 块级检索）
│   └── ingest/               #   ingest 的分阶段文件（入口 ingest.md 只做索引与读取约定）
└── scripts/                  #   辅助脚本（lint / graph_builder / domain_tool / formula_export / structure_extract / content_layout / concept_tool / block_tool / web_clip / fmparse / router / io_utils）

~/my-kb/                      # 知识库实例（用户指定路径）
├── raw/                      #   原始素材（只读）
│   ├── assets/               #   图片和附件
│   └── *.md / *.pdf          #   素材文件
└── wiki/                     #   LLM 生成和维护的知识库
    ├── index.md              #   内容索引
    ├── log.md                #   操作日志
    ├── overview.md           #   总览页（知识树大纲）
    ├── sources/              #   素材摘要页（含章节导航树）
    ├── outline/              #   结构导航页（章 → 节 → 页，type: outline）
    ├── blocks/               #   内容块物理分类（一物一页，双向链接）
    │   ├── texts/            #     文本块
    │   ├── figures/          #     图块
    │   ├── tables/           #     表块
    │   └── formulas/         #     公式块
    ├── domains/              #   主题域页（跨素材的主题聚合层）
    ├── entities/             #   实体页
    ├── concepts/             #   概念页
    ├── analyses/             #   分析页
    ├── .state/               #   ingest 断点续跑状态（完成后自动清理）
    └── exports/              #   结构化产物
        ├── <source>.json     #   JSON sidecar（页面/原子/公式/表格/图示快照）
        ├── graph.json        #   全库层级树 + 类型化关系图（脚本生成）
        └── graph.html        #   树大纲 + SVG 关系图可视化
```

### 三层架构

| 层    | 位置                       | 谁写      | 谁读  | 说明                       |
| ---- | ------------------------ | ------- | --- | ------------------------ |
| 原始素材 | `<kb>/raw/`              | 你       | LLM | 不可变的信息源，LLM 只读不写         |
| 知识库  | `<kb>/wiki/`             | LLM     | 你   | LLM 完全拥有，你通过 Obsidian 浏览 |
| 规范   | `<skill-dir>/`           | 你 + LLM | LLM | Skill 代码、Schema、注册表      |

---

## 核心操作详解

### `/wiki clip` — 网络文章收录

把公众号、知乎、CSDN 或普通网页的公开文章抓成本地 Markdown：

```bash
python scripts/web_clip.py --raw-dir <kb>/raw --json <url>
```

- 公众号走 `#js_content`，知乎走 `.RichText`，CSDN 走 `#content_views`，通用网页按正文密度兜底；
- 正文图片下载到 `raw/assets/<slug>/`，Markdown 用相对路径引用；ingest 生成 source 页时改写为 `../../raw/assets/<slug>/...`，不要把 raw md 的 `assets/...` 原样照搬；
- 遇到登录、付费墙、验证页、纯图片正文、CSDN 预览截断，或平台 HTML 改版导致解析失败时，返回 `blocked`，不写半成品；改用 Web Clipper 或浏览器打印 PDF 放入 `raw/`；
- `--retries` / `--delay` 控制重试与多 URL 间隔；`--respect-robots` 默认开启，`--ignore-robots` 仅用于已获授权来源；`--insecure` 会关闭 HTTPS 校验，仅在可信来源使用并在结果中给出 warning；
- 脚本只写 `raw/`，确认后再执行 `/wiki ingest`。

### `/wiki ingest` — 收录素材

将新素材整合进知识库。**默认全自动执行**，仅在需要人工判断时才询问。一次收录可能触发 10-15 个页面的创建或更新。

**流程（编译流水线：提取 → 生成 → 归类 → 聚合 → 链接 → 验证）：**

1. **自检** — 依赖检查（无第三方依赖也能跑）+ 读 `wiki/.state/` 断点续跑
2. **发现与增量对账** — 扫描 `raw/` 找出未收录文件；已收录素材比对 `raw_sha256`，源变更只重生成受影响页面
3. **阅读素材（提取）** — 支持 Markdown、PDF、图片；按术语/参数/公式/表格/图号登记知识原子
4. **生成轮** — 只写源材料直接支撑的事实，创建 source/entity/concept 基础页与 atom；归属不明确的 parent、域归属、对比聚类、合并判断**留空出候选**。**批间串行、批内并行**（每批 5 页 spawn 子 Agent，上下文隔离防衰减）。仅矛盾、可能重复、>5 个新页面时询问用户
5. **结构化加工** — 公式转可运行 Python（符号表 + 函数 + 示例验算）；表格转 HTML `<table>`；图片按结构图/框图/分类图/数据图转 HTML/内联 SVG；同步写 JSON sidecar（schema 1.3）
6. **判断轮（归类）** — 基础页落盘后独立判断：**域划分与归属**、层级归属（parent/path/level）、页面级关系边（含 `prerequisite` / `applied_in`）、**原子级关系边（必做）**、聚类候选；明确者自动写入，不明确者经用户确认
7. **聚合高阶内容** — 主题域页（含成员清单）、source 页章节导航树、index.md、overview.md 知识树大纲、log.md（必须等基础页就绪）
8. **链接与建图** — 双向链接维护；`graph_builder.py --atoms` 确定性生成 `exports/graph.json` + `graph.html`（页面节点 + 原子节点 + 类型化边），回填 children
9. **验证与发布** — lint.py 机械门禁（结构/链接/公式/图/**覆盖率**/格式契约）+ sidecar 自检，P0 未清零阻断发布

**示例：**

```
> /wiki ingest                        # 自动收录所有新素材（Markdown + JSON 双写）
> /wiki ingest paper-attention.pdf    # 指定文件
> /wiki ingest paper.pdf format=json   # 仅产出 JSON sidecar；format=md 仅写 Markdown
```

### `/wiki query` — 查询知识库

基于 wiki 中已积累的知识回答问题，而非每次从零推导。

**流程（先树后图，渐进式披露）：**

1. **索引定位** — 读取 index.md 找到相关页面
2. **树下钻** — 范围模糊时经 overview 知识树大纲 / source 章节导航树定位章，再沿 parent/children 下钻到节级页面
3. **图扩展** — 关系类问题读 graph.json 沿类型化边遍历（计算依赖、引用面、对比对象），召回关键词未命中的强关联知识
4. **综合回答** — 带引用的结构化回答
5. **知识复利** — 有价值的回答可保存为 `wiki/analyses/` 下的新页面，并重跑建图保持图一致

**支持的回答格式：**

| 问题类型 | 输出格式            |
| ---- | --------------- |
| 事实查询 | 简短回答 + 引用       |
| 比较分析 | Markdown 表格     |
| 综合论述 | 结构化长文           |
| 时间线  | 按时间排列的列表        |
| 概览   | 层级列表            |
| 汇报分享 | Marp 幻灯片        |
| 数据分析 | matplotlib 图表   |
| 关系梳理 | Obsidian Canvas |

**示例：**

```
> /wiki query Memex 和现代知识管理工具有什么关系？
> /wiki query 对比一下 RAG 和 Wiki 模式的优劣
> 帮我整理一下目前知识库里关于 XX 的所有信息
```

### `/wiki lint` — 健康检查

定期检查 wiki 的健康状况，发现和修复问题。建议每收录 5-10 篇素材后运行一次。

**两层检查机制：**

1. **确定性脚本**（`python <skill-dir>/scripts/lint.py --wiki-dir <kb>/wiki --raw-dir <kb>/raw`）— 用代码检测结构性问题，结果 100% 可重复
2. **LLM 语义补充** — 检查脚本无法判断的内容质量问题

**检查项（按优先级）：**

| 级别  | 脚本检查（确定性）                                                                                            | LLM 补充（语义）                                     |
| --- | ---------------------------------------------------------------------------------------------------- | ---------------------------------------------- |
| P0  | 断链、raw wikilink 误用、Frontmatter 完整性、索引一致性、树环、图断边                                                      | —                                              |
| P1  | 双向链接缺失、孤岛页面、sources/出处定位缺失、parent 断链、非法边类型、图数量对账、源材料漂移（raw_sha256）、**原子关系为空**、**收录覆盖率缺口**、**多素材无域层** | 语言一致性、矛盾检测、缺失页面、陈旧信息、语义层评审（准确性/口径/归属/关系语义/证据链） |
| P2  | 树字段不全、level/path 不一致、图过期、评审过期、HTML 语义标签、**log/index 格式、章节顺序**                                        | 缺失交叉引用、标签不一致、可合并页面、知识缺口                        |

**输出**：结构化报告 + 发布结论（P0 未清零标注"阻断"），P0 建议立即修复，P1 逐项确认，P2 仅作建议；语义评审通过页写入 `reviewed` 日期，问题进入治理待办跨轮跟踪。建议每收录 5-10 份素材或每周巡检一次。

也可以单独运行脚本快速检查：

```bash
python <skill-dir>/scripts/lint.py --wiki-dir <kb>/wiki --raw-dir <kb>/raw          # 人类可读输出
python <skill-dir>/scripts/lint.py --wiki-dir <kb>/wiki --raw-dir <kb>/raw --json   # JSON 格式（供程序使用）
```

**示例：**

```
> /wiki lint
> 检查一下 wiki 有没有问题
```

### `/wiki graph` — 层级树与关系图

**深度用树，广度用图。** 树按知识结构组织（主题域 → 子域 → 主题页 → 子题页；未建域时退化为 source → 章 → 节），给检索一个可逐层下钻的确定入口；图以类型化边（belongs_to / covers / prerequisite / applied_in / references / computed_by / parallel / example_of / wikilink）保留跨章节、跨素材的关系网络。

```
> /wiki graph
> 重建一下关系图
> 看看知识库的层级树
```

- 运行 `scripts/graph_builder.py --wiki-dir <kb>/wiki --html --backfill --atoms`：纯脚本扫描 frontmatter 层级/关系字段 + 正文双链 + sidecar 关系，确定性生成 `exports/graph.json`（页面节点 + 原子节点 + 边 + 树）与 `exports/graph.html`（树大纲 + SVG 关系图），并把派生的 children 回填 frontmatter
- **`--atoms` 让图支持对象级遍历**：原子（公式、参数、定义）成为独立节点，可回答"哪个公式用到 $a_p$""这个定义被哪些例题引用"；不带该参数时原子折叠到所属页面，只有页面级粗视图
- 只存正向边（parent → belongs_to、domains → belongs_to/covers），反向包含由 children 派生；同一对页面只保留最强边。域页「## 成员」里的 wikilink 只作导航，不重复生边
- 报告树根、深度、枢纽知识点（入度 Top）、孤岛、断链归属与树环、**兜底边占比**（wikilink 占比过高说明类型化边太少）；异常经确认后修复重跑
- 存量旧页面缺层级字段时，LLM 推断归属**候选**，经用户确认后批量写入（判断轮性质）
- 图是派生产物：页面增删改后重跑即可，损坏无需恢复

### 域层工具（`scripts/domain_tool.py`）

域归属是判断，但**落盘是机械活**。`domains` 字段和域页 `## 成员` 是同一事实的两份拷贝，手写必然漂移，所以这两处一律由脚本写：

```bash
# 看现状：已有域、成员数、未挂域页面、成员清单不一致项
python scripts/domain_tool.py audit --wiki-dir <kb>/wiki

# 出计划模板（已挂域页面原样列出、待归属页面留空，避免漏页也避免误改老页面）
python scripts/domain_tool.py plan  --wiki-dir <kb>/wiki --out <kb>/.state/domain-plan.json

# 填好计划后落盘（不加 --write 只出报告，不写任何文件）
python scripts/domain_tool.py apply --wiki-dir <kb>/wiki --plan <kb>/.state/domain-plan.json --write
```

计划文件语义：`assignments` 里未出现的页面保持原样，显式空列表表示清空归属；`source_domains` 未出现则按成员页自动推导，显式空列表表示清空。增量场景只需写变动的页面。

- **脚本做**：建/更新域页 frontmatter 与 `## 成员`、`## Related`（兄弟域自动互相列全，避免 `missing_reverse_link`）、给成员页写多值 `domains`、镜像 sidecar（写前自动备份）
- **必须 LLM 做**：域怎么划、每页归哪个域、域页的 `## 范围` 与 `## 关键知识` 正文。脚本会留 `<!-- STUB: 待判断轮撰写 -->` 占位，lint 报 `domain_stub`（P1）直到填完
- **保守改写**：`## 成员` / `## Related` 保留已有人工描述与顺序，只增删条目；`sources` 只在集合变化时改写；所有改写统一按 LF 写回（已有 CRLF 页面会在改写时归一为 LF，仓库 `.gitattributes` 固定 `eol=lf`）
- **幂等**：同一计划重复 apply 不产生任何 diff

### 公式脚本库（`scripts/formula_export.py`）

公式的“源”是 `blocks/formulas/<block_id>.md` 的 `## 内容`（符号表 + 函数 + 示例验算），脚本库是派生产物。要把公式当工具用（单独算一个数），不必打开页面复制代码：

```bash
# 导出（默认落到 <kb>/tools/formulas，同时写 <kb>/wiki/exports/formula-scripts.json）
python scripts/formula_export.py --wiki-dir <kb>/wiki

# 导出并逐个跑 --demo 自检，任一失败即非零退出
python scripts/formula_export.py --wiki-dir <kb>/wiki --verify
```

- 一个公式 atom → 一个 `<函数名>.py`，`--demo` 复现教材例题、`--func` 切函数、`--json` 机读输出；
- 页面示例没覆盖的必填参数写进 `<kb>/wiki/formula-overrides.json`（`{函数名: {参数: 值}}`），导出时自动读取，导出报告会列出还缺哪些；
- 登记表让 lint 能做对账：`formula_scripts_absent`（P2，没导出）、`formula_script_out_of_sync`（P1，页面公式比脚本多）、`formula_script_missing`（P1，登记的脚本被删）；
- 脚本库**不手改**：改页面代码块或覆盖表，重跑即可（顶层演示语句会被剔除，函数与模块常量保留）。

### `/wiki test` — 人工验收清单

校验整个系统的完整性：目录结构、ingest 工作流、交叉引用、lint 逻辑；脚本回归测试请运行 `python -m pytest`。

```
> /wiki test
```

---

## 页面规范

### Frontmatter

每个 wiki 页面都有 YAML 元数据头，兼容 Obsidian Dataview 插件：

```yaml
---
title: 页面标题
aliases: [中文别名]              # Front Matter Title 插件显示用
type: source | entity | concept | domain | analysis
created: '2026-04-13'
updated: '2026-04-13'
tags: [标签1, 标签2]
sources: [引用的原始素材文件名]
source_loc:                      # 出处定位：章节 / 页码 / 时间戳（按素材类型填写）
  section: 所属章节 / 小节
  page: 页码 / 页码区间（书籍、PDF、文章）
  timestamp: 时间区间（音视频）
  locator: 图号 / 表号 / 段落等其他标记
parent: parent-page-id           # 层级树：父页面（指向章级页 / source 页；归属不明确时留空交判断轮）
path: 第二章/2.4 切削力与切削功率  # 层级路径（根页留空；level≥1 时段数 == level）
level: 2                         # 树深度（根=0）
domains: [domain-id-1, domain-id-2]  # 主题域归属（多值）：source 页=本素材覆盖哪些域，其他页=本页属哪些域
relations:                       # 显式强关系（类型化边，枚举见 SCHEMA）
  - to: target-page-id
    type: prerequisite           # 8 种显式类型见 SCHEMA「关系边类型枚举」
    note: 关系说明
reviewed: '2026-12-04'             # 可选：最近语义评审通过日期
---
```

### 交叉引用

使用 Obsidian 双链语法，确保图谱视图正常：

```markdown
[[page-name]]              # 基本链接
[[page-name|显示文本]]      # 别名链接
```

每个页面底部都有 `## Related` 区块，列出所有相关链接。LLM 负责维护双向引用的完整性。

### 命名规范

- 文件名：小写英文 + 连字符，如 `reinforcement-learning.md`
- 素材摘要页与原始文件同名：`raw/paper-x.pdf` → `wiki/sources/paper-x.md`

---

## 索引与日志

### index.md — 内容索引

wiki 的目录，按类别组织所有页面。LLM 回答查询时先读此文件定位相关页面。

```markdown
## Sources
- [素材标题](sources/filename.md) — 一句话摘要 (日期)

## Entities
- [实体名](entities/filename.md) — 一句话描述 [N 个素材引用]
```

### log.md — 操作日志

按时间倒序记录所有操作，格式统一可解析：

```markdown
## [2026-04-13] ingest | 文章标题
- Pages created: ...
- Pages updated: ...
```

用 grep 快速查看最近操作：

```bash
grep "^## \[" wiki/log.md | head -5
```

---

## Obsidian 配置建议

用 Obsidian 打开知识库目录后，建议做以下配置：

| 配置项     | 设置                                                                                       |
| ------- | ---------------------------------------------------------------------------------------- |
| 附件路径    | Settings → Files and links → Attachment folder → `raw/assets/`                           |
| 下载附件快捷键 | Settings → Hotkeys → "Download attachments" → `Ctrl+Shift+D`                             |
| 推荐插件    | Dataview（元数据查询）、Marp Slides（幻灯片）、Web Clipper（网页裁剪）、**Front Matter Title**（图谱/文件列表显示中文标题） |

**网页收录**优先用内置 `/wiki clip <url>`：公众号、知乎、CSDN 和普通网页会直接转成 `raw/*.md` 并下载图片。遇到登录、付费墙或验证页时，再用 **Web Clipper** 手工裁剪到 `raw/`，然后 `/wiki ingest`。

### Front Matter Title 插件配置

知识库目录可预置 Front Matter Title 插件配置（`.obsidian/plugins/obsidian-front-matter-title-plugin/data.json`），安装后即可生效。

**作用**：Obsidian 默认用文件名（英文）显示节点和文件列表。此插件读取每个页面 frontmatter 中的 `title` 字段，替换为中文标题显示。

**安装**：Settings → Community plugins → Browse → 搜索 "Front Matter Title" → Install → Enable

**已启用的替换区域**：

| 区域       | 效果                |
| -------- | ----------------- |
| Graph    | 图谱节点显示中文标题        |
| Explorer | 左侧文件列表显示中文标题      |
| Tab      | 标签页标题显示中文         |
| Search   | 搜索结果显示中文标题        |
| Suggest  | `[[` 链接建议弹窗显示中文标题 |

**原理**：插件的全局模板 `common.main` 设为 `"title"`，即读取 frontmatter 的 `title` 字段。每个 wiki 页面的 frontmatter 都包含 `title`，因此所有页面都会显示中文标题。如需自定义某个 feature 的模板，可在插件设置中为对应 feature 单独设置 `templates.main`（留空则使用全局模板）。

### 图谱视图配置

打开图谱视图后，建议在左上角搜索栏设置过滤条件，隐藏非知识页面：

```
-file:index -file:log -file:overview
```

其他推荐设置（点击图谱左上角齿轮图标）：

- **Show tags**: 开启，在图谱中显示标签节点
- **Show attachments**: 关闭
- **Show orphans**: 开启，方便发现孤岛页面

---

## Git 版本管理

知识库可以是一个 git 仓库，版本历史是知识演化的天然记录。

- LLM 不会自动 commit，由你决定何时保存版本
- 建议的 commit 时机：每次 ingest 后、lint 修复后
- Commit message 格式：`ingest: 收录 XXX`、`lint: 修复 N 处问题`

---

## 扩展：搜索工具

当前阶段（< 100 页面），index.md + Grep 足够高效。当 wiki 增长后，可集成搜索引擎：

- [qmd](https://github.com/tobi/qmd) — 本地 Markdown 搜索引擎，支持 BM25/向量混合搜索和 LLM 重排，提供 CLI 和 MCP server
- 或在 `<skill-dir>/scripts/` 下自行编写搜索脚本

---

## 开发与测试

运行时零第三方依赖；测试依赖单独放在 `requirements-dev.txt`。`web_clip.py` 在部分 Windows 便携 Python 上需要 `certifi`（或系统 CA / `--ca-file`）才能完成 HTTPS 抓取，这属于可选增强，不影响其他脚本。

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
```

CI 在 Ubuntu / Windows / macOS 三平台、Python 3.9 与 3.13 上跑全套测试（`.github/workflows/ci.yml`）；Ubuntu 的 Python 3.9 job 固定在 `ubuntu-22.04`，因为 `ubuntu-latest` 已不提供 3.9。覆盖：

- `router.py` 的 `ok / select / no_kb / error` 四种分支；
- `fmparse.py` 的 PyYAML 后端与无 PyYAML 降级后端；
- `lint.py` 对最小 fixture 库的 P0 检出与跨平台路径一致性；
- `web_clip.py` 的平台识别、正文抽取、图片下载与代码块/表格转换；
- `graph_builder.py` 最小 fixture 的 graph.json / graph.html 生成；
- 所有入口脚本的 `--help` 冒烟（保证导入与 CLI 参数不被改坏）。
- 独立的 zero-dependency job：不安装 PyYAML，并设置 `FM_FORCE_FALLBACK=1` 跑端到端 lint fixture，验证降级路径。

对真实知识库跑发布门禁：

```bash
python scripts/lint.py --wiki-dir <kb>/wiki --raw-dir <kb>/raw
```

贡献约定见 [CONTRIBUTING.md](CONTRIBUTING.md)。

---

## 适用场景

| 场景    | 说明                            |
| ----- | ----------------------------- |
| 研究    | 持续阅读论文/文章，逐步构建某领域的完整知识图谱      |
| 读书    | 按章节收录，自动构建角色、主题、情节线索的关联网络     |
| 个人成长  | 日记、文章、播客笔记，构建自我认知的结构化图景       |
| 竞品分析  | 持续跟踪竞品动态，自动维护对比分析             |
| 课程笔记  | 逐课收录，自动整理知识体系和概念关联            |
| 团队知识库 | 收录会议纪要、Slack 讨论、项目文档，LLM 自动维护 |

---

## 许可证

MIT，见 [LICENSE](LICENSE)。

本仓库基于 [ChavesLiu/second-brain-skill](https://github.com/ChavesLiu/second-brain-skill) v1.0（MIT License）改进；上游版权归原作者所有，本仓库保留 MIT 许可与原始版权声明。
