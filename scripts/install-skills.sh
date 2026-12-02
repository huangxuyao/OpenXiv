#!/usr/bin/env bash
set -euo pipefail

# OpenXiv Companion Skills Installer (via skills.sh)
# Installs recommended office & Feishu/Lark companion skills for coding agents
# (Claude Code, Codex, Cursor, Antigravity, etc.) alongside OpenXiv's built-in skills/.

if ! command -v npx >/dev/null 2>&1; then
  echo "Error: npx (Node.js >= 20) is required to install skills from skills.sh." >&2
  exit 1
fi

echo "==> Installing Anthropic official document skills (pptx, docx, pdf) from skills.sh..."
npx skills@latest add anthropics/skills --skill pptx docx pdf

echo ""
echo "==> Optional official Feishu / Lark document and wiki skills from skills.sh:"
echo "    npx skills@latest add larksuite/cli --skill lark-shared lark-doc lark-wiki"
echo "    npx @larksuite/cli@latest install"
echo "    Configure the brand for your account, then sign in:"
echo "      Feishu: lark-cli config init --brand feishu"
echo "      Lark:   lark-cli config init --brand lark"
echo "    lark-cli auth login"
echo ""
echo "==> Tip: Drop any custom SKILL.md (role: analysis | translation | archive) into ./data/skills/<name>/SKILL.md"
echo "    OpenXiv will automatically detect and show it in the Reader UI!"
