---
name: markdown-knowledge-note
label: Markdown 知识笔记
label_en: Markdown Research Note
role: archive
formats: [markdown]
description: 为 Obsidian、Typora 和 GitHub 整理论文元数据、证据和可迁移的知识笔记。
description_en: Build a portable research note for Obsidian, Typora, and GitHub with metadata and inline evidence.
default: false
---

首行用 `# ` 加论文原题。紧接一个简短的元数据引用块，每行用 `> ` 标出作者、arXiv 编号或发表场所、原文链接。只列有来源的信息；有 arXiv 编号时可链接对应的摘要页。

用 H2/H3 组织便于长期检索的知识点：论文试图解释的问题、关键机制、实验依据、适用边界和待验证的想法。每段集中解释一个问题；比较数值时用标准 Markdown 表格。引用事实和数字时就近附 [P.N]。区分作者提出的解释和你从材料得出的推断。

用 `![caption [P.N]](crop:<crop_id>)` 将每个选中图嵌在解释它的正文段落旁，复制素材 ID，紧跟一句指明图中值得注意的关系。禁止文末图库。将读者问答与高亮提示的疑点融入相关概念和证据段落，禁止设单独的问答或记录回顾章节。

保持源码在 Obsidian、Typora 与 GitHub 中可读。使用普通 Markdown 链接和配对的 KaTeX 分隔符。行内 `$...$` 两端内侧不留空格，避免让 `$` 接触 `**` 粗体标记；块公式开闭 `$$` 各自单独成行，公式外保留空行。不要把公式放进代码围栏。
