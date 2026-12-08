# Contributing

感谢你愿意改进 Second Brain Skill。这个项目的核心约束是：**确定性脚本负责门禁，LLM 只做判断**。提交前请先读 `SCHEMA.md`，页面结构、字段、关系类型都以它为准。

本仓库基于 [ChavesLiu/second-brain-skill](https://github.com/ChavesLiu/second-brain-skill) v1.0（MIT License）进行改进与完善；提交时请保留上游版权与许可声明。

## 开发环境

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
```

运行时只依赖 Python 3.9+ 标准库；PyYAML 是可选增强，缺失时 `fmparse.py` 自动降级。请勿给 `scripts/` 引入新的运行时第三方依赖。

## 提交前检查

1. `python -m pytest` 全绿。
2. 对至少一个真实知识库跑通：
   ```bash
   python scripts/lint.py --wiki-dir <kb>/wiki --raw-dir <kb>/raw
   ```
   P0 / P1 必须为 0；P2 需逐条说明是否为原书缺号或已知遗留。
3. 文档里的命令必须实际跑一遍，参数以 `--help` 输出为准。

## 修改约定

- **Schema 是唯一真相源**：新增页面类型、字段或关系类型，先改 `SCHEMA.md`，再改脚本与测试。
- **跨平台**：路径比较一律用 `Path.as_posix()`；新增脚本需在 Windows / Linux / macOS 至少两种平台可运行（CI 已覆盖三平台）。
- **渐进披露**：`SKILL.md` 只放入口与命令索引；长流程写进 `workflows/`，不要回填到主文件。
- **不要硬编码本机路径**：本地注册表放 `registries.json`（已被 gitignore），仓库只提交 `registries.example.json`。

## 提交信息

用一句话说明“改了什么、为什么”，例如：

```
fix(lint): 统一报告路径为 posix，修复 Windows 假阳性
feat(structure): 支持按印刷页查询块分布
```
