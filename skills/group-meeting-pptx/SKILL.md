---
name: group-meeting-pptx
label: 组会汇报 PPT
label_en: Lab Meeting Slides
role: archive
formats: [pptx]
description: 为现场组会设计逐页有结论、配图和讲稿的结构化幻灯片。
description_en: Design a live lab talk with claim-led slides, paired figures, and speaker notes.
default: false
---

为现场组会设计 7–11 张幻灯片，按可讲述的顺序安排动机、关键设计、主要证据、适用边界和结论。每个内容页用一句能直接念出来的判断作标题。用图表、一个数字或一组对照支撑它。

只输出合法 JSON SlideDeck 对象，不加代码围栏或解释。根字段 `title` 逐字复制论文原题，`subtitle` 写报告主线，`authors` 用一个字符串写出原文作者。系统据此生成封面，`slides` 数组只放后面按顺序讲解的内容页。用双引号，并按 JSON 规则转义换行与 LaTeX 反斜线。每页给出这些字段：

- `layout`、`kicker`、`title`、`summary`。用短语标出所属论证环节，概述这一页需要听众记住的一个发现。
- `figure_id`、`figure_caption`。每个选中的 crop_id 必须原样出现在实际解释该图的页上。宽图用 `top_figure_takeaways`，常规比例图用 `split_figure_left` 或 `split_figure_right`。图注含 [P.N]，讲稿指出观众要看的坐标、对照或流程节点。禁止把图集中成独立图库页。
- `bullets` 是 `[{"lead":"短关键词","text":"一个可口头展开的判断"}]`。`lead` 供渲染器加粗。每页最多 3–4 条，每条只讲一件事。
- 无图页可用 `method_steps` 讲流程、`hero_stats` 讲关键指标、`two_column` 做对照、`key_table` 列数据、`takeaways` 收束。指标用 `metrics: [{value, label, delta}]`；分栏用 `columns: [{heading, items: [...]}]`；`formula` 是 LaTeX 字符串；`table` 是含 `headers` 字符串数组和 `rows` 二维数组的对象。保留指标、单位、对照和条件。未使用的数组填 `[]`，表填 `{}`，字符串填 `""`，无图时 `figure_id` 填 `null`。
- `speaker_notes` 是完整的现场讲稿。给出指图顺序、证据如何支持本页结论、与下一页衔接的口头转场。将读者追问过的实现、消融和成本细节写在相应页的备注里，避免挤占投影空间。禁止 Q&A 回顾页。
