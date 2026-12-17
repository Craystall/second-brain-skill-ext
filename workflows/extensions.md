# 可选扩展索引

以下能力**不在核心链路上**：只在用户明确要求、或对应意图命中 `SKILL.md` 路由表时才读取各自 workflow；未启用不影响核心能力（`init` / `ingest` / `query` / `lint` / `graph` / `structure` / `wipe` / `test`）。

| 扩展 | 入口 | 何时用 |
|---|---|---|
| 网络文章收录 `clip` | `workflows/clip.md` | 用户给出公众号 / 知乎 / CSDN / 网页链接要求收录（`scripts/web_clip.py`） |
| 公式脚本导出 | `workflows/ingest/05-formula.md` | 用户要求把公式块页交付为可运行 Python 脚本（`scripts/formula_export.py`） |
| 块级检索 | `workflows/ingest/07-figure.md` §8.5 | 问「所有结构图在哪」「这张图和哪些公式互为前提」（`scripts/block_tool.py`，只读） |

> 结构层（`workflows/structure.md`）与内容块物化（`scripts/content_layout.py` / `scripts/concept_tool.py`）**不是可选项**：PDF 素材的 `ingest` 先建章 → 节 → 页骨架，块页由 `content_layout.py` 落盘，`09-link-verify.md` 把两者列为硬红线。
