<div align="center">

<img src="frontend/public/favicon.svg" alt="OpenXiv Logo" width="56" height="56" />

# OpenXiv.

**A local-first, BYOK academic paper discovery, reading, translation, and synthesis workbench inspired by alphaXiv.**

[English](README.md) · [简体中文](README_ZH.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-D95F43.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12+-17181B.svg)](https://www.python.org/)
[![React 19](https://img.shields.io/badge/React-19-17181B.svg)](https://react.dev/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-17181B.svg)](https://fastapi.tiangolo.com/)

</div>

---

OpenXiv gives you an **alphaXiv-grade split reading workbench** running completely on your own machine—using **your own LLM APIs or local coding CLIs** (OpenAI-compatible APIs, DeepSeek, OpenRouter, Ollama, Claude Code CLI, Codex CLI, Gemini CLI, AGY CLI), **independent Analysis & Translation sessions with pluggable Skills**, a **visual nested-folder Library**, and **one-click export to Feishu Wiki, Word (`.docx`), PowerPoint (`.pptx`), and Markdown**.

<p align="center">
  <img src="docs/screenshots/explore-dark.png" alt="OpenXiv Explore Feed" width="100%" />
</p>

<p align="center">
  <img src="docs/screenshots/reader-dark.png" alt="OpenXiv Split Reader Workbench" width="49%" />
  <img src="docs/screenshots/library-dark.png" alt="OpenXiv Library Workspace" width="49%" />
</p>

---

## Key Features

- **Live Online Paper Discovery & Historical Search**
  - Browse **alphaXiv Trending** (`Hot / Likes / Views`, `7 Days / 30 Days / All time`) and **HuggingFace Daily Papers** (by **Day / Week / Month** history, sorted by Upvotes / Trending / Comments / GitHub Stars).
  - Full-history academic search powered by **OpenAlex** (with Semantic Scholar fallback), supporting citation/recency sorting, era filters, and direct open-access PDF ingestion—plus arXiv URL/ID paste and local PDF upload.
  - Disk-cached cover proxy & local PyMuPDF Page-1 cover generation for visual browsing.
- **alphaXiv-Grade Split Reader Workbench**
  - Resizable **Overview (`摘要`) / PDF (`论文`)** left pane with high-DPI PDF.js HTTP-206 range streaming, smart dark-paper toggle, and pane-scoped `⌘+ / ⌘- / ⌘0` & trackpad pinch zoom.
  - **Un-inverted Area Crop (`Alt + Drag`)**: Even in dark-paper mode, cropping figures, tables, or equations captures crisp original white-background high-DPI PNGs for vision Q&A, vision translation, or PPT slide clips.
  - **Dual Persistent Sessions (`分析` | `翻译`)**: Keep deep paper analysis (with clickable `[P.N]` page citations and `@paper` multi-paper context) completely separate from your persistent bilingual **Original ↔ Translation** comparison stream—each with its own independent model and Skill!
- **Pluggable Skills System (`skills/` + `skills.sh`)**
  - Ships with **10 curated `SKILL.md` skills** separated by role (`analysis`, `translation`, `archive`) and export format (`lark`, `pptx`, `docx`, `markdown`). Drop your own `SKILL.md` into `data/skills/<name>/SKILL.md` to extend or override built-ins automatically.
  - Includes a one-command companion installer (`scripts/install-skills.sh`) for top **`skills.sh`** skills (`pptx`, `docx`, `pdf`, Lark / Feishu).
- **Visual Nested-Folder Library (`文献库`)**
  - Collapsible tree sidebar supporting up to 4 levels of nested subfolders, fanned 3-cover folder previews, drag-and-drop paper organization, built-in **Read Later (`稍后读`)** queue, and separate **Reading History (`阅读足迹`)**.
- **Bring Your Own Model (BYOK) & Local CLIs**
  - **OpenAI-compatible HTTP APIs** with 1-click presets (`OpenAI`, `DeepSeek`, `OpenRouter`, `Ollama`) and separate role bindings for Translation, Analysis, and Archiving.
  - **Local CLI Drivers**: Zero-API-key support for `Claude Code CLI`, `Codex CLI`, `Gemini CLI`, and `AGY CLI` (configurable via `PATH` or `OPENXIV_*_CLI` env vars).
- **4-Format Independent Export Studio (`导出工作室`)**
  - Runs a dedicated, format-tailored AI pipeline for each output (weaving your reading Q&A & highlights directly into relevant sections—never tacking on a separate Q&A appendix—with paper title verbatim and clean math rendering):
    - **Lark / Feishu Wiki** (native DocxXML via `lark-cli` with **interleaved inline figures** inside matching sections, `<callout>`, `<latex>`, and dual `feishu.cn` / `larksuite.com` support)
    - **PowerPoint (`.pptx`)** (live-presentation 16:9 slide deck JSON → slide-by-slide visual preview + **paired figure-text layouts**, hero metric cards, native tables, crisp Unicode math, and oral speaker notes)
    - **Word (`.docx`)** (formatted research memo with **native editable Word OMML equations** and interleaved inline figures)
    - **Markdown (`.md` / `.zip`)** (KaTeX-clean Markdown ready for Obsidian / Typora / GitHub, plus `.zip` bundle with `assets/*.png`)

---

## Quick Start

### Option 1: One-Command Local Launch (Recommended)

**Prerequisites:** Python `>= 3.12`, [`uv`](https://docs.astral.sh/uv/), and Node.js `>= 20`.

```bash
git clone https://github.com/huangxuyao/OpenXiv.git
cd OpenXiv

# 1. Install backend & frontend dependencies
uv sync
(cd frontend && npm ci)

# 2. Build frontend & launch single-port OpenXiv
./scripts/start.sh
```

Open **http://127.0.0.1:8788** in your browser.

> **Development mode (with hot reload):** run `./scripts/dev.sh` (Frontend on `http://127.0.0.1:5178`, FastAPI on `http://127.0.0.1:8788`).

### Option 2: Docker Compose

```bash
git clone https://github.com/huangxuyao/OpenXiv.git
cd OpenXiv
docker compose up -d --build
```

Open **http://127.0.0.1:8788**. All local data (SQLite DB, settings, PDFs, cropped figures, custom skills) persists in `./data/`.

> Need an outbound proxy for arXiv / HuggingFace / OpenAI? Pass `HTTP_PROXY` and `HTTPS_PROXY` in your environment before launching.

---

## Configuring Models (BYOK & Local CLIs)

Click the **Settings (gear)** icon at the bottom-left of OpenXiv:

| Provider Type | Examples | Notes |
| --- | --- | --- |
| **OpenAI-Compatible API** | OpenAI, DeepSeek, OpenRouter, SiliconFlow, Ollama, vLLM | Built-in 1-click presets; loopback URLs (`localhost` / `127.0.0.1`) work without an API key. Enable **Vision** for multimodal models. |
| **Claude Code CLI** | `claude` | Uses your local authenticated Claude CLI (`OPENXIV_CLAUDE_CLI` optional override). |
| **Codex CLI** | `codex` | Uses local `codex exec` with read-only sandbox & `-i` vision crop support (`OPENXIV_CODEX_CLI`). |
| **Gemini CLI** | `gemini` | Uses local Gemini CLI (`OPENXIV_GEMINI_CLI`). |
| **AGY CLI** | `agy` | Uses local Antigravity CLI (`OPENXIV_AGY_CLI`). |

**Recommended Role Split:**
- **Translation Session:** Fast multimodal model (e.g., `deepseek-flash`, `gpt-4o-mini`, `gemini-2.5-flash`) for ~1.5s streaming & figure/formula vision translation.
- **Analysis & Archive:** Strong reasoning model (e.g., `gemini-4-neon-high`, `claude-sonnet`, `gpt-6.2-astra`, `deepseek-v4-pro`).

API keys are stored locally in `data/settings.json` with `0600` permissions (gitignored, masked in API responses).

---

## Pluggable Skills & `skills.sh` Companion Bundle

OpenXiv decouples **Analysis**, **Translation**, and **Archive/Export** prompts into clean, editable `SKILL.md` files under [`skills/`](skills/):

| Role | Built-in Skills | Purpose |
| --- | --- | --- |
| **Analysis** (`分析` / `摘要`) | `paper-deep-reading` · `academic-paper-review` · `concise-overview` | Deep author-reasoning walkthrough, peer-review critique, or 3-min quick brief |
| **Translation** (`翻译` Session) | `academic-translation-zh` · `bilingual-glossary` · `plain-explainer-zh` | Faithful LaTeX-preserving Chinese translation, bilingual glossary, or plain-language explainer |
| **Archive / Export** (`导出工作室`) | `feishu-concise-doc` · `group-meeting-pptx` · `word-research-memo` · `markdown-knowledge-note` | Native Lark/Feishu XML note, presentation `.pptx` deck, native-OMML `.docx` memo, or KaTeX-clean `.md`/`.zip` |

**Add your own Skill:** Drop a `SKILL.md` with YAML frontmatter (`name`, `label`, `role`, `description`) into `./data/skills/<your-skill>/SKILL.md` — it appears automatically in the Reader UI.

**Install companion [`skills.sh`](https://skills.sh) skills** (for Claude Code / Codex / Cursor / Antigravity office & Lark/Feishu workflows):

```bash
./scripts/install-skills.sh
# Installs official anthropics/skills (pptx, docx, pdf) via `npx skills@latest add`
```

**Optional Lark / Feishu Wiki Integration (supports both `feishu.cn` and `larksuite.com`):**
```bash
npm i -g @larksuite/cli
lark-cli config init --brand feishu   # or --brand lark for International Lark
lark-cli auth login
```
Then paste your target Lark or Feishu Wiki URL in **Settings → Lark / Feishu Wiki** and click **Verify**.

---

## Environment Variables

| Variable | Default | Description |
| --- | --- | --- |
| `HOST` / `PORT` | `127.0.0.1` / `8788` | Server bind host and port (`./scripts/start.sh`) |
| `OPENXIV_DATA_DIR` | `./data` | Local directory for SQLite DB, settings, PDFs, covers, and custom skills |
| `HTTP_PROXY` / `HTTPS_PROXY` | *(system)* | Proxy honored by arXiv / alphaXiv / HF / OpenAlex / LLM HTTP requests |
| `OPENXIV_LARK_CLI` | *(auto `PATH`)* | Optional custom path to `lark-cli` |
| `OPENXIV_CLAUDE_CLI` / `OPENXIV_CODEX_CLI` / `OPENXIV_GEMINI_CLI` / `OPENXIV_AGY_CLI` | *(auto `PATH`)* | Optional custom paths to local CLI engines |

---

## Disclaimer & License

- OpenXiv is an independent, local-first open-source research workbench. It is **not affiliated with or endorsed by alphaXiv, arXiv, HuggingFace, or Feishu/Lark**.
- Paper discovery feeds rely on publicly accessible endpoints from alphaXiv, HuggingFace Daily Papers, OpenAlex, Semantic Scholar, and arXiv for personal academic reading.
- Licensed under the [MIT License](LICENSE).
