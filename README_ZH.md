<div align="center">

<img src="frontend/public/favicon.svg" alt="OpenXiv Logo" width="56" height="56" />

# OpenXiv.

**本地优先、自带模型（BYOK & 本机 CLI）的开源论文探索、精读、对照翻译与知识归档工作台。**

[English](README.md) · [简体中文](README_ZH.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-D95F43.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12+-17181B.svg)](https://www.python.org/)
[![React 19](https://img.shields.io/badge/React-19-17181B.svg)](https://react.dev/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-17181B.svg)](https://fastapi.tiangolo.com/)

</div>

---

**OpenXiv** 为你提供一套 **对标 alphaXiv 审美与交互的本地开源科研工作台**——摆脱封闭订阅限制，自由接入**任意自己的大模型 API 或本机 CLI**（OpenAI 兼容 API、DeepSeek、OpenRouter、本地 Ollama、Claude Code CLI、Codex CLI、Gemini CLI、AGY CLI），拥有**相互独立的「分析」与「翻译」双持久化 Session + 可插拔 Skills 体系**、**支持多级子文件夹与拖拽归类的视觉文献库**，以及**一键归档/导出至飞书知识库、Word（`.docx`）、PPT（`.pptx`）与 Markdown**。

<p align="center">
  <img src="docs/screenshots/explore-zh-dark.png" alt="OpenXiv 论文探索首页" width="100%" />
</p>

<p align="center">
  <img src="docs/screenshots/reader-dark.png" alt="OpenXiv 双栏精读工作台" width="49%" />
  <img src="docs/screenshots/library-dark.png" alt="OpenXiv 独立文献库工作区" width="49%" />
</p>

---

## 核心特性

- **联网热门发现 & 全量历史论文检索**
  - 内置 **alphaXiv 热门榜**（`Hot / Likes / Views`，`7 Days / 30 Days / All time`）与 **HuggingFace Daily Papers**（支持**按天 / 按周 / 按月**回看历史榜单，按点赞、热门、评论、GitHub Stars 排序）。
  - 接入 **OpenAlex + Semantic Scholar** 历史搜索引擎，支持引用数/最新发表排序、年份区间筛选及开放获取 PDF 直开，同时支持粘贴 arXiv 链接/ID 与本地 PDF 上传。
  - 带本地磁盘缓存的封面图代理 + 本地 PDF 首页封面渲染，告别纯文字列表。
- **alphaXiv 级极简双栏精读工作台**
  - 左栏支持 **`[摘要 | 论文]`** 切换、PDF.js HTTP 206 分片流式优先渲染首页、智能暗色纸张反色、以及聚焦论文区后的 **`⌘+ / ⌘- / ⌘0` 与触控板双指捏合缩放**。
  - **原色高清框选（`Alt + 拖拽`）**：即使开启暗色纸张，框选架构图、表格、公式时底层一律抓取未反色的原始白底高清 PNG，用于视觉识图翻译、公式讲解或收藏为 PPT 素材。
  - **右侧独立双 Session（`分析` | `翻译`）**：深度分析对话（支持可点击跳转的 `[P.N]` 页码引用与 `@其他论文` 多文对照）与持久化「原文 ↔ 译文」对照流完全分离，各自独立选模型、各自独立选 Skill，互不干扰。
- **可插拔 Skills 体系（`skills/` + `skills.sh`）**
  - 内置 **10 套精心打磨的 `SKILL.md`**，按 **分析 / 翻译 / 归档（按 4 种导出格式独立路由）** 彻底解耦；只需把自定义 `SKILL.md` 放到 `data/skills/<名称>/SKILL.md` 即可自动热加载进界面。
  - 附带 `scripts/install-skills.sh`，一键从 [`skills.sh`](https://skills.sh) 补齐 Anthropic 官方 `pptx` / `docx` / `pdf` 及飞书 / Lark 配套 Agent Skills。
- **视觉化多级「文献库」工作区**
  - 220px 可折叠树形侧栏，支持最多 **4 级嵌套子文件夹**、父文件夹自动汇总子文件夹数量与 **3 张扇形堆叠封面预览**、直接拖拽论文至文件夹/子文件夹归类；清晰区分 **`稍后读`**、**`最近收藏`** 与 **`阅读足迹`**。
- **自由接入 API 与本机 CLI**
  - 设置页内置 8 套一键模板：**OpenAI、DeepSeek、OpenRouter、本地 Ollama、Claude CLI、Codex CLI、Gemini CLI、AGY CLI**。
  - API Key 仅存本地 `data/settings.json`（`0600` 权限，已加入 `.gitignore`，接口返回自动脱敏）。
- **4 路独立推理「导出工作室」**
  - 面向不同载体分别执行专属 AI 推理与渲染工具链，直接以**论文原标题**命名，并将你在阅读中的提问重点自然融入对应正文与讲稿（不硬凑「疑点与问答」尾巴板块），全链路修复公式渲染：
    - **飞书 / Lark 知识库**（同时支持 `feishu.cn` 与 `larksuite.com`；原生 DocxXML + `<img path="@./..."/>` **图文交替内联插图** + 原生 `<callout>` / `<latex>` 公式）
    - **组会演示 PPT（`.pptx`）**（面向口头讲述的结构化幻灯片 JSON → 弹窗内**逐页图文联动卡片预览** → 根据图宽高比自动匹配顶图三卡/左右分栏、大数字指标卡、原生表格、讲者备注）
    - **Word 精读报告（`.docx`）**（**原生可编辑 Word OMML 公式** + 章节内联高清插图 + 规范学术排版）
    - **Markdown 笔记（`.md` / `.zip`）**（严格校准的 KaTeX 公式语法，无缝导入 Obsidian / Typora / GitHub，支持打包含 `assets/*.png` 的 `.zip`）

---

## 快速开始

### 方式一：单端口一键本地启动（推荐）

**环境要求：** Python `>= 3.12`、[`uv`](https://docs.astral.sh/uv/)、Node.js `>= 20`。

```bash
git clone https://github.com/huangxuyao/OpenXiv.git
cd OpenXiv

# 1. 安装后端与前端依赖
uv sync
(cd frontend && npm ci)

# 2. 构建前端并启动单端口 OpenXiv
./scripts/start.sh
```

浏览器打开 **http://127.0.0.1:8788** 即可使用。

> **开发热重载模式**：运行 `./scripts/dev.sh`（前端 `http://127.0.0.1:5178`，后端 `http://127.0.0.1:8788`）。

### 方式二：Docker Compose 一键部署

```bash
git clone https://github.com/huangxuyao/OpenXiv.git
cd OpenXiv
docker compose up -d --build
```

打开 **http://127.0.0.1:8788**。所有本地数据（SQLite 数据库、配置、PDF、截图、自定义 Skills）均持久化挂载在 `./data/` 目录。

> 如需通过代理访问 arXiv / HuggingFace / OpenAI，启动前在环境中设置 `HTTP_PROXY` / `HTTPS_PROXY` 即可自动生效。

---

## 模型配置（BYOK 与本机 CLI）

打开左下角 **设置（齿轮图标）**，即可一键添加服务商并按角色分配默认模型：

- **推荐分工**：
  - **翻译 Session**：选快且支持视觉的模型（如 `deepseek-flash`、`gpt-4o-mini`、`gemini-2.5-flash`），1~2 秒流式出译文且直接支持框选图/公式识图翻译；
  - **深度分析 & 归档导出**：选强推理模型（如 `gemini-4-neon-high`、`claude-sonnet`、`gpt-6.2-astra`、`deepseek-v4-pro`）。
- **本地模型与 CLI**：
  - `localhost` / `127.0.0.1` 的 Ollama / vLLM 端点免填 API Key；
  - 已在本机登录 `claude`、`codex`、`gemini`、`agy` CLI 的用户可直接零 Key 调用，支持用 `OPENXIV_CLAUDE_CLI` / `OPENXIV_CODEX_CLI` / `OPENXIV_GEMINI_CLI` / `OPENXIV_AGY_CLI` 指定自定义二进制路径。

---

## 内置 Skills 与 `skills.sh` 生态

OpenXiv 将 **分析**、**翻译**、**归档导出** 三类能力拆分为独立的 [`SKILL.md`](skills/) 文件，可在阅读器中随时独立切换：

| 类别 | 内置技能 | 适用场景 |
| --- | --- | --- |
| **分析技能**（`分析` / `摘要`） | `深度精读` · `审稿评审` · `3分钟速览` | 重建作者思路/手推直觉/脆弱假设、审稿人批判评估、或快速扫榜速览 |
| **翻译技能**（`翻译` Session） | `学术中译` · `精读+术语表` · `通俗直译` | 保真保留 LaTeX 公式中译、附带专业术语对照表、或白话拆解长难句 |
| **归档技能**（`导出工作室`） | `飞书 / Lark 论文精读` · `组会汇报 PPT` · `Word 精读报告` · `Markdown 知识笔记` | 4 路独立推理：图文交替飞书/Lark 文档、口述图文联动 PPT、原生 OMML Word、纯净 KaTeX Markdown |

- **自定义技能**：按 `skills/*/SKILL.md` 的 YAML frontmatter 格式（`name` / `label` / `role` / `description`），把自己的文件放入 `./data/skills/<名称>/SKILL.md` 即可在界面直接使用。
- **一键安装 `skills.sh` 配套办公/飞书技能**（供 Claude Code / Codex / Cursor / Antigravity 等编程 Agent 协作）：

```bash
./scripts/install-skills.sh
```

- **飞书 / Lark 知识库一键归档（可选，同时支持国内飞书与国际版 Lark）**：
```bash
npm i -g @larksuite/cli
lark-cli config init --brand feishu   # 国际版 Lark 请使用 --brand lark
lark-cli auth login
```
登录后在 **设置 → 飞书 / Lark 知识库** 中粘贴目标 Wiki 链接（`feishu.cn` 或 `larksuite.com`）并点「验证」，即可在阅读器右上角一键发布图文交替原生云文档。

---

## 免责声明与开源协议

- OpenXiv 为独立的本地开源科研阅读工作台，与 alphaXiv、arXiv、HuggingFace 及飞书官方均无从属关系。
- 发现与检索功能调用上述平台的公开接口，仅供个人学术阅读与研究使用。
- 本项目基于 [MIT License](LICENSE) 开源。
