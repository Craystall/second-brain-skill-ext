# 合成示例知识库

这是一个完全合成的示例，用于生成 README 中的图谱截图；内容不来自任何教材或第三方文章。

目录：

- `wiki/sources/demo-source.md` — 示例素材页
- `wiki/concepts/*.md` — 四个示例概念页
- `wiki/domains/learning-methods.md` — 示例主题域

重建截图：

```bash
python scripts/graph_builder.py --wiki-dir examples/demo-kb/wiki --html
```

> 示例页为一次性演示，不作为真实知识库的质量基准。
