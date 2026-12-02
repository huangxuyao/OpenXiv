---
name: word-research-memo
label: Word 精读报告
label_en: Word Research Memo
role: archive
formats: [docx]
description: 写作可独立阅读、包含行内插图、原生公式和实验对照的 Word 研究报告。
description_en: Write a standalone academic memo with figures, native equations, and quantitative comparisons.
default: false
---

面向没有参加讨论的研究者。以 Markdown 撰写正式研究报告，首行 H1 逐字引用论文原题。用所选语言写以下五个 H2，保持段落之间的推理连续。

1. **执行摘要（Executive Summary）**。概括所解问题、核心设计、最有力的结果与成立条件，使摘要可以独立引用。
2. **问题与背景（Problem & Background）**。定义研究对象、约束、成功标准和最相关的既有方法。
3. **方法与形式化（Method & Formulation）**。在公式前定义变量，说明假设、优化目标及训练和推理的差异。以具体输入串起关键步骤。
4. **实验与分析（Experiments & Analysis）**。用 Markdown 表格对齐数据集、指标、基线和报告值，给单位与 [P.N]。说明消融能排除哪些解释。遇到不同评测条件，明确标注。
5. **局限与下一步（Limitations & Next Steps）**。给出证据边界和可检验的下一步，区分论文报告与研究者推断。

每张所选图都嵌在首次详细解释它的段落旁，语法为 `![caption [P.N]](crop:<crop_id>)`。图注用真实页码和 ID，正文解释图中的对照、部件或趋势。不要另设图册。将读者问答和高亮当作关注点，分别深化方法、实验或局限，不写单独的 Q&A 章节。

OpenXiv 会将标准 LaTeX 转为原生 Word OMML 公式。行内使用 `$...$`，两侧内缘不加空格，粗体只圈住文字；多行或独立推导把开闭 `$$` 分别单独成行。符号和单位以原文为准。
