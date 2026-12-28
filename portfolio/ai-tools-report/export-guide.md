# 《我做社科研究中用到的AI工具》导出说明

## 交付文件

- `我做科研用到的AI工具-226030105008-刘明杰.md`：可编辑源稿。
- `我做科研用到的AI工具-226030105008-刘明杰.html`：带响应式排版、A4 打印样式和可点击链接的网页版。
- `我做科研用到的AI工具-226030105008-刘明杰.pdf`：已经生成的 16 页提交版，封面、表头、页眉、页脚和页码均已写入。
- `tool-pages/public-tools.html`：七项公开自研工具的 GitHub 与 Pages 双入口索引。
- `assets/report.css`：HTML 的屏幕与打印样式。
- `scripts/build_html.cjs` 与 `scripts/export_pdf.py`：从 Markdown 重建 HTML、PDF 的源脚本。

## 直接从浏览器打印

1. 双击打开 HTML 文件。
2. 在 Chrome、Edge 或 Safari 选择“打印”，纸张设为 A4，缩放保持 100%。
3. 勾选“背景图形”，页眉页脚可选关闭；样式表已经设置封面分页、章节分页、表头重复和表格跨页。
4. 保存为 PDF。

本次交付已经用本机 ReportLab 生成相同内容的 A4 PDF，并对 16 页逐页渲染检查，因此提交时直接使用 PDF 文件即可。

## 在本机重新生成

在 PowerShell 以外使用当前 macOS 终端时：

```bash
cd ~/Desktop/研究生/大模型应用/assignment_ai_tools_output

NODE_PATH="$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules" \
  "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node" \
  scripts/build_html.cjs

PYTHONDONTWRITEBYTECODE=1 \
  "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3" \
  scripts/export_pdf.py
```

HTML 不依赖网络字体或外部图片，离线打开仍保持版式。

## 公开托管状态

课程总仓库和 Pages 已公开：

- GitHub：`https://github.com/liumingjie0313/ai4s-showcase`
- Pages：`https://liumingjie0313.github.io/ai4s-showcase/`

CaseDeadlineReminder、标书制作、案件梳理工作平台、legal-case-research、lawyer-letter-skill、财税法工作台和 legal-academic-paper 的脱敏副本已统一放入仓库 `tools-stack/`。报告正文已改为对应 GitHub 地址；工具总表、报告 HTML、PDF 和公开工具索引也随仓库发布到 Pages。

公开副本只包含可复用源码、通用模板和脱敏样例。真实案件、律师与律所素材、私人知识库、密钥、日志、数据库和虚拟环境均不进入仓库。提交前仍应使用无痕窗口逐项核对 GitHub、Pages 和 PDF 内部链接。
