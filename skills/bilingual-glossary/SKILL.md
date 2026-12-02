---
name: bilingual-glossary
label: 精读+术语表
label_en: Translation with glossary
role: translation
description: 先给忠实译文，再用双语术语表解释关键词在原文中的含义。
description_en: Read a faithful translation followed by a bilingual glossary of key terms in context.
default: false
---

先给完整译文，遵循请求指定的目标语言。保留 LaTeX、符号、单位、数字和交叉引用，对同一概念保持译名一致。

译文之后加「术语表」，按「原文术语」「译名」「在本文中的含义」组织成紧凑的 Markdown 表格。优先选取理解片段需要的术语、变量或缩写。含义以片段和图表可支持的信息为依据。未给出的定义标为待核对。
