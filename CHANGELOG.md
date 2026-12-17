# Changelog

本仓库基于 [ChavesLiu/second-brain-skill](https://github.com/ChavesLiu/second-brain-skill) v1.0（MIT License）进行改进与完善，以下记录本仓库的后续变更。日期格式 `YYYY-MM-DD`。

## [1.5.3] - 2026-12-17

### Changed
- `SKILL.md`：description 补「重建关系图 / 看知识树」触发词并压缩措辞；三段「附加脚本」内联说明收束为索引，细节改由 workflow 按需读取。
- `SKILL.md`：新增「输入与产出」表（9 个子命令的「用户提供 → 拿回什么」）与「范围边界」（做什么 / 不做什么）。
- `workflows/extensions.md`：新增可选扩展索引（`clip` / 公式脚本导出 / 块级检索）；注明结构层与内容块物化属于 `ingest` 核心链路，不是可选项。`SKILL.md` 只留一行指针。
- `README.md` / `README.en.md`：目录树补 `workflows/extensions.md`。
- `SKILL.md`：版本号 `v1.5.2` → `v1.5.3`。

## [1.5.2] - 2026-12-08

### Changed
- `README.md` / `README.en.md`：首屏补「来源与归属 / Provenance」段落，写明派生关系、非官方仓库、理念源头与相对上游的增量；同时改写与原文措辞过近的导语。
- `workflows/init.md` / `workflows/wipe.md`：文件头补上游来源注记，避免单独打开这两个文件时看不到出处。
- `LICENSE`：在保留上游版权行的前提下补 `Modifications Copyright (c) 2026 Crystal`。
- `SKILL.md`：`author` 改为 `ChavesLiu, Crystal`，版本号 `v1.5.1` → `v1.5.2`。

## [1.5.1] - 2026-12-08

### Added
- `io_utils.write_text_lf()`：所有脚本统一用 LF 写入，避免 Windows 把知识库文件改写成 CRLF。
- `.gitattributes`：声明 `* text=auto eol=lf`。
- CI 增加 `test-fallback` job：不安装 PyYAML，并用 `FM_FORCE_FALLBACK=1` 跑全套测试。
- 写路径功能回归：`concept_tool` / `content_layout` / `domain_tool` / `formula_export` / `block_tool`，以及 graph_builder 的 LF 断言。
- `pytest.ini`：显式声明 `testpaths = tests` 与 `-ra`，替代没有项目元数据的 `pyproject.toml`。
- `examples/demo-kb/`：合成示例知识库与 lint 干净样本，README 演示图不再使用真实教材知识库截图。

### Changed
- `web_clip.py`：robots 检查改为默认开启；`--ignore-robots` 才可显式关闭，并在结果中记 warning。
- `content_layout.py`：`plan` / `build` 拒绝含路径分隔符或 `..` 的 `block_id`；`audit` 记为 `invalid_block_id`，不再访问越界路径。
- `structure_extract.py`：`--source` / `--slug` 只接受单段安全 slug，`../../escape` 直接 argparse 退出 2。
- `IDEA.md`：改为中文设计摘要 + 原始出处链接，不再整篇转载第三方 gist。
- README 的目录树、演示图说明、测试数与 LF/robots 文案同步到当前实现。
- 发布树清理：删除本地 `registries.json`、`.backup-20261208/`、`.pytest_cache/`、未使用的 `scripts/requirements.txt` 与示例 `exports/` 生成物；相关文档补上“基于 ChavesLiu/second-brain-skill v1.0（MIT License）改进”的归属说明。
- `fmparse` 的 PyYAML 后端把 `date` / `datetime` 统一归一化成 ISO 字符串，与 fallback 对齐。
- `fmparse` 在 PyYAML 解析结果不是 dict 时继续走 fallback，不再直接判定“无 frontmatter”。
- fallback 补上 YAML 1.1 布尔值、前导零八进制、引号键/转义与行尾注释处理；块标量、布尔键、前导零数字改为 SCHEMA 禁止并由 lint 拦截。
- 所有写文件的脚本改用 `write_text_lf()`；日期模板统一加单引号。
- `domain_tool` 改写已有页面时也统一为 LF（取代 v1.2.2 的“保留原行尾”行为；`.gitattributes` 固定 `eol=lf`）。
- `router.py` 顶层 `status:error` 退出码改为 2。
- `graph_builder --atoms` 帮助文本改为“atom 已物化为页面时不新增节点”。

### Fixed
- `content_layout.py` 路径穿越：恶意 `block_id` 不再能把文件写出 `wiki/blocks/`。
- `structure_extract.py` 的 `--source` / `--slug` 可被 `../` 穿越，已加安全 slug 校验。
- 示例图曾来自真实教材知识库，存在版权与隐私风险；已替换为合成示例。
- 862 页真实库中 788 页、1577 个日期字段的 PyYAML/fallback 类型分叉；现在日期统一为字符串。
- `tags:[a,b]` 在装 PyYAML 时被误判为无 frontmatter 的假 P0。
- 文档/SCHEMA 中日期示例未加引号、`schema_version` 漂移。
- `block_tool` / `concept_tool` / `content_layout` / `domain_tool` / `formula_export` 缺少写路径回归测试。

## [1.5.0] - 2026-12-08

### Added
- 结构层脚本：章 → 节 → 页索引、页级查询与覆盖率对账（`structure_extract.py`）。
- 内容块物理分类：文本 / 图 / 表 / 公式四类块页与双向链接校验（`content_layout.py`）。
- 公式脚本库：公式块导出为可运行 Python，支持 `--demo` / `--func` / `--json`（`formula_export.py`）。
- 主题域层与域页审计（`domain_tool.py`）、块级检索（`block_tool.py`）。
- 网络文章收录：公众号 / 知乎 / CSDN / 通用网页 → `raw/*.md` + 本地图片（`web_clip.py`，`/wiki clip`）。
- 测试与 CI：pytest 覆盖 router、fmparse、lint 最小 fixture、web_clip 保存、graph_builder 快门与全脚本 CLI；GitHub Actions 三平台矩阵。
- `LICENSE`（MIT）、`.gitignore`、`registries.example.json`、`CONTRIBUTING.md`。
- ingest 工作流拆分为入口索引 + `workflows/ingest/` 阶段文件，降低单次上下文占用。

### Changed
- `lint.py` 报告路径统一使用 `/`，修复 Windows/Linux 输出不一致。
- `lint.py`、`graph_builder.py` 增加 `from __future__ import annotations`，恢复 Python 3.9 兼容。
- `SKILL.md` 结构层示例补上必填参数 `--source <slug>`。
- `web_clip.py` 增加 `--retries` / `--delay` / `--respect-robots`，`--insecure` 结果带 warning；CSDN 预览截断改为 blocked。
- `router.py` 增加 registries 解析错误、默认库路径、工作流存在性校验，并统一用 `Path` 拼 KB 路径。
- `lint.py` 增加重复页面 ID（P0）与本地图片资产存在性（P1）检查。

### Fixed
- 文档与脚本参数不一致：`page --page 41` 实际需要 `--source`。
- `web_clip.py` 在 Python 3.9 上保存文章时 `Path.write_text(newline=...)` 抛 TypeError；改用 `open(..., newline="\n")`。
- `web_clip.py` 在已有同名 Markdown 时先下载图片才返回 exists，产生无用资产；改为提前返回。
- `/wiki test` 文档误称自动化测试；统一改为人工验收清单，并补 clip 检查项。
