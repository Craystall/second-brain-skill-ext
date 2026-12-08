# `/wiki clip` — 网络文章收录

把微信公众号、知乎、CSDN 或普通网页的**公开文章**抓取为本地 Markdown，放进知识库 `raw/`，再由 `/wiki ingest` 正常蒸馏。

脚本只做“链接 → 本地文件”的确定性转换，不绕过登录、付费墙、验证码或反爬限制；抓不到就明确报 `blocked`，交回人工导出。

## 1. 参数

```
/wiki clip <url> [更多 url...]
```

可选（自然语言里说明即可，由 LLM 映射为脚本参数）：

| 参数 | 用途 |
| --- | --- |
| `--platform auto\|wechat\|zhihu\|csdn\|generic` | 默认 `auto`，按域名识别 |
| `--slug <name>` | 自定义文件名（单链接时可用） |
| `--force` | 覆盖同名 Markdown |
| `--no-images` | 不下载图片，保留远程 URL |
| `--max-images N` | 单篇图片上限，默认 30 |
| `--cookie-file <path>` | 需要登录态时提供 Netscape 格式 cookie |
| `--retries N` | 429/5xx/网络错误的额外重试次数，默认 2 |
| `--delay S` | 多个 URL 之间的等待秒数，默认 1 |
| `--respect-robots` | 抓取前检查 robots.txt（默认开启） |
| `--ignore-robots` | 明确关闭 robots 检查；仅限已获授权的来源，结果会带 warning |
| `--ca-file <pem>` / `--insecure` | HTTPS 证书异常时的兜底；`--insecure` 仅用于可信来源，结果会带 warning |
| `--dry-run --json` | 只解析不落盘，先确认标题与正文长度 |

> `--cookie-file` 里是登录态：请放在仓库外，不要提交到 GitHub。`.gitignore` 只兜底常见命名，不能替代你自己的保密检查。

## 2. 执行

```bash
python <skill-dir>/scripts/web_clip.py \
  --raw-dir <KB_RAW> \
  --json \
  <url>
```

脚本会：

1. 按域名识别平台（公众号 / 知乎 / CSDN / 通用）；
2. 抓取 HTML，按平台正文容器抽取标题、作者、发布时间、正文；
3. 正文转 Markdown：标题层级、列表、引用、代码块、表格、图片；
4. 图片下载到 `raw/assets/<slug>/img-00N.*`，Markdown 用相对路径 `assets/<slug>/...` 引用；
5. 写入 `raw/<slug>.md`，并在 `raw/assets/<slug>/meta.json` 记录 URL、标题、作者、时间、图片映射；
6. 输出 JSON：`status / title / platform / md_path / images / warnings / next`。

成功后**不要**直接开始写 wiki 页面；先按 `/wiki ingest` 的正常流程读取 `raw/<slug>.md`，由 ingest 决定 source 页、概念页和知识原子。

> **图片路径**：raw md 里的图片是 `assets/<slug>/...`（相对 raw/）。ingest 写 source 页时必须改写成 `../../raw/assets/<slug>/...`，不要把 raw md 的 `assets/...` 原样照搬，否则页面会坏图。
>
> **HTTPS**：部分 Windows 便携 Python 没有默认 CA，可 `pip install certifi`，或用 `--ca-file` / `--insecure`；后者只用于可信来源。

## 3. 失败处理

`status=blocked` 时，脚本不会写半成品。按提示改为人工导出：

1. 浏览器打开链接；
2. 用 Web Clipper 导出 Markdown，或“打印为 PDF”；
3. 保存到 `raw/`（图片放 `raw/assets/`）；
4. 再执行 `/wiki ingest`。

常见原因：

- 公众号文章被删除、仅粉丝可见、或触发“环境异常”验证；
- 知乎回答需要登录 / 盐选内容；
- CSDN 文章付费、仅 VIP 可见、返回验证页，或只返回带“阅读全文”的预览；
- 页面正文主要是图片（脚本只抓文字和图片文件，不做 OCR）。

## 4. 平台差异

| 平台 | 正文容器 | 图片懒加载属性 | 备注 |
| --- | --- | --- | --- |
| 微信公众号 | `#js_content` | `data-src` | 只支持公开文章；图片域名需要 Referer，脚本已带 |
| 知乎 | `.RichText` / `.RichContent-inner` | `data-original` | 回答页与专栏页都覆盖；登录内容会 blocked |
| CSDN | `#content_views` / `.htmledit_views` | `data-src` | 部分文章只返回摘要，需人工确认正文完整 |
| 通用网页 | `<article>` / `<main>` / 正文密度最高容器 | `src` / `data-src` | 导航、页脚、评论不进入正文 |

## 5. 完成后检查

- `raw/<slug>.md` 标题、作者、发布时间是否合理；
- 正文是否完整（尤其 CSDN 的“阅读更多”截断）；
- `raw/assets/<slug>/` 图片数量与正文引用是否对得上；
- 有疑问时先 `--dry-run --json`，不要直接覆盖已有文件。

确认后再执行 `/wiki ingest`；ingest 会按素材页规范补 `raw_file`、`source_loc` 和知识原子。
