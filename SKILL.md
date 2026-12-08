---
name: wiki
version: v1.5.2
author: ChavesLiu, Crystal
description: |
  知识库管理工具。收录素材、查询知识、结构层/页码查询、文本/图/表/公式四目录检索、健康检查、重置删除。
  TRIGGER when: 用户提到「收录」「加到知识库」「ingest」，或给出公众号/知乎/CSDN/网页文章链接要求收录，或提出知识库中可能有答案的问题（如「XX 是什么」「对比 XX 和 YY」「整理 XX 的信息」），或要求「检查知识库」「lint」，或要求「清空」「删除」「重置」知识库内容，或问「第 41 页有什么」「2.4 节覆盖哪些页」「所有结构图在哪」「公式/表格/图放在哪」，或给出对知识库操作方式的反馈/偏好。
  DO NOT TRIGGER when: 问题与知识库无关（纯代码任务、文件操作、通用对话），或用户明确说不需要查知识库。
user-invocable: true
---

# Second Brain Skill

知识库的统一管理入口。支持命令式调用（`/wiki <cmd>`）和自然语言触发。

> 本技能基于 [ChavesLiu/second-brain-skill](https://github.com/ChavesLiu/second-brain-skill) v1.0（MIT License）进行改进与完善；上游版权归原作者所有。

## 自然语言路由

当 skill 被自然语言触发（非 `/wiki` 命令格式）时，先判断意图再映射子命令：

| 用户意图 | 映射子命令 | 示例 |
|---------|-----------|------|
| 收录/添加素材 | `ingest` | "收录这篇文章"、"把 raw 里的新文件加到知识库" |
| 收录网络文章链接 | `clip` | "把这个公众号链接收进知识库"、"抓一下这篇知乎/CSDN" |
| 提问/查询/对比/整理 | `query` | "Memex 是什么"、"对比 RAG 和 Wiki 模式"、"整理一下 XX 的信息" |
| 反馈/偏好/纠正 | `query`（走反馈分支） | "回答要标注来源"、"你上次说错了" |
| 检查/审计 | `lint` | "检查下知识库有没有问题" |
| 建图/重建关系图/看层级树 | `graph` | "重建关系图"、"看下知识树"、"图谱过期了" |
| 结构层/页码/某页有什么 | `structure` | "第 41 页有什么"、"重建章节结构"、"2.4 节覆盖哪些页" |
| 删除/清空/重置 | `wipe` | "删掉 XX 相关的页面"、"重置知识库" |
| 初始化 | `init` | "创建一个新的知识库" |

确定子命令后，将用户原始输入作为 `args`，进入下方执行步骤。

> 交互约定：若宿主没有 `AskUserQuestion`，用普通文本列出选项并等待用户回复，不要跳过确认步骤；`workflows/` 中提到 `AskUserQuestion` 的地方均按此兜底。

## 附加脚本：公式脚本库

`blocks/formulas/` 的公式块页里每个公式都带一份可运行 Python（符号表 + 函数 + 示例验算）。收录收尾时用 `scripts/formula_export.py` 把它们**扇出成独立脚本**，作为编译产物交付：

```
python <skill-dir>/scripts/formula_export.py --wiki-dir <KB_WIKI> [--out <目录>] [--verify]
```

- 一个公式 atom → 一个 `<函数名>.py`，支持 `--demo`（复现教材例题）/ `--func`（多函数切换）/ `--json`（机读）；
- 默认输出 `<KB_ROOT>/tools/formulas`，登记表写 `<KB_WIKI>/exports/formula-scripts.json`；
- 示例值覆盖不到的必填参数，写在 `<KB_WIKI>/formula-overrides.json`，导出时自动读取；
- lint 的 `formula_scripts` 检查负责「页面有公式、脚本库没导出」的对账；脚本库可随时重建，**不要手改**。

## 附加脚本：网络文章收录（clip）

`scripts/web_clip.py` 把微信公众号、知乎、CSDN 或普通网页的公开文章抓成本地 Markdown，落到 `raw/`，再走正常 `ingest`：

```
python <skill-dir>/scripts/web_clip.py --raw-dir <KB_RAW> --json <url>
```

- 产物：`raw/<slug>.md` + `raw/assets/<slug>/img-00N.*` + `meta.json`；正文图片改为本地相对路径引用。
- 已知平台走专用正文容器（`#js_content` / `.RichText` / `#content_views`），通用网页按正文密度兜底。
- 遇到登录、付费墙、验证页、纯图片正文、CSDN 预览截断时返回 `blocked`，不写半成品；按 `workflows/clip.md` 改为 Web Clipper / 打印 PDF 后放入 `raw/`。
- 不绕过反爬；`--cookie-file` 供用户提供自己的登录态，`--retries` / `--delay` 控制重试与间隔，`--respect-robots` 默认开启、`--ignore-robots` 仅用于已获授权来源；`--ca-file` / `--insecure` 处理证书异常（后者仅可信来源，结果会带 warning）。
- 脚本只写 `raw/`，不改 `wiki/`；收录完成后由用户确认再执行 `/wiki ingest`。ingest 写 source 页时把 `assets/<slug>/...` 改写为 `../../raw/assets/<slug>/...`。

## 附加脚本：结构层与内容块

- **结构层**：`scripts/structure_extract.py`（TOC → `structure.chapters/sections/pages`，页覆盖率对账；`page --source <slug> --page 41` 回答"第 41 页有什么"）。见 `workflows/structure.md`。
- **内容块（物理分类）**：`scripts/content_layout.py`（`plan` 统计四类块并检测大小写冲突，`build` 把文本/图/表/公式分别物化到 `blocks/texts|figures|tables|formulas/`，`audit` 校验块页与双向链接）。
- **概念页摘要**：`scripts/concept_tool.py`（`plan/apply/audit` 把 `concepts/*.md` 压回“概述段 + 出处定位 + Related”，详细定义/公式/图示/表格只留在块页；`audit` 命中明细章节即报错）。
- **块检索与关系**：`scripts/block_tool.py`（只读；`find --form figure --kind structure` 回答"所有结构图在哪"，`related --block-id ...` 沿图回答"这张图和哪些公式互为前提"）。

细节见 `workflows/ingest.md` §6.4。

## 执行步骤

### 0. 依赖自检（首次执行或脚本报错时）

脚本只依赖 Python 3.9+ 标准库，**不需要 pip 安装任何包**：`scripts/fmparse.py` 在 PyYAML 缺失时自动降级为内置解析器（装了 PyYAML 会更稳，但不强制）。例外：`web_clip.py` 在部分 Windows 便携 Python 上抓 HTTPS 需要 `certifi` 或系统 CA（可用 `pip install certifi` / `--ca-file` / `--insecure` 兜底）。若脚本报 `ModuleNotFoundError` 或解析异常，先跑一次自检确认环境：

```
python <skill-dir>/scripts/lint.py --help
```

能打印 usage 即环境正常。**不要因为缺 PyYAML 就跳过 lint**——lint 是发布门禁，跳过等于放弃质量约束。

### 1. 运行路由脚本

运行 `python <skill-dir>/scripts/router.py <子命令> [参数]` 获取路由结果（JSON）。

`<skill-dir>` 为本文件所在目录的绝对路径。对于自然语言触发，先按上表映射出子命令再调用。

### 2. 根据路由结果执行

根据 JSON 中的 `status` 字段分支：

#### `status: "ok"` — 正常执行

```
路由结果字段:
  subcommand  — 子命令名
  args        — 子命令参数
  workflow    — 工作流文件路径（相对于 skill 目录）
  schema      — SCHEMA.md 路径（需要时非 null）
  kb          — 知识库信息（id, name, root, wiki, raw, exports, graph, lang）
  format      — 输出格式（md | json | both，主要用于 ingest，默认 both）
  skill_dir   — skill 目录绝对路径
  multiple_kbs — 是否有多个知识库（可选）
  kb_list     — 知识库列表（可选，multiple_kbs 时出现）
```

执行顺序：
1. 如果 `schema` 非 null → 读取 `<skill_dir>/<schema>` 了解页面规范（**它是类型/边类型/章节模板的唯一真相源，workflow 里不再重复枚举**）
2. 如果 `<kb.wiki>/conventions.md` 存在 → 读取，作为本次操作的额外约束（用户对该知识库的操作偏好）
3. 读取 `<skill_dir>/<workflow>` 获取工作流
4. 用 `kb` 中的路径（`root`、`wiki`、`raw`）和语言（`lang`）替换 workflow 中的 `KB_ROOT`、`KB_WIKI`、`KB_RAW`、`KB_LANG`
5. 按工作流执行，`args` 作为子命令参数传入，遵守 conventions.md 中的约定
6. 如果 `multiple_kbs` 为 true，先告知用户当前使用的是哪个知识库（kb.name），提示可在 registries.json 中修改 default

#### `status: "select"` — 需要用户选择知识库

用 AskUserQuestion 展示 `kb_list` 让用户选择，然后用选中的知识库信息继续执行。选择后更新 `registries.json` 的 `default` 字段。

#### `status: "no_kb"` — 无知识库

输出: `⚠️ {message}`

#### `status: "error"` — 错误

输出错误信息。

#### `subcommand: "help"` — 帮助

直接输出：

```
Second Brain — LLM 驱动的知识库管理工具

命令:
  /wiki init                  创建并注册一个新的知识库
  /wiki ingest [文件名] [format=md|json|both]  收录 raw/ 中的新素材（不指定则收录全部，默认 Markdown + JSON 双写）
  /wiki clip <url>            抓取公众号/知乎/CSDN/网页公开文章 → raw/*.md（再执行 ingest）
  /wiki query <问题>          基于知识库回答问题
  /wiki lint                  知识库健康检查（发布门禁，P0 阻断）
  /wiki graph                 重建层级树与关系图（exports/graph.json + graph.html，含原子/块节点）
  /wiki structure             章 → 节 → 页结构层：构建 / 校验 / 查某页有什么 / 出结构导航页
  内容块物理分类               python scripts/content_layout.py build --wiki-dir <KB_WIKI> --write
  /wiki wipe [子命令]         重置/删除（all | <关键词> | trash | restore | empty-trash）
  /wiki test                  人工验收清单（脚本回归测试用 pytest）
  /wiki help                  显示本帮助

首次使用请先运行 /wiki init
```
