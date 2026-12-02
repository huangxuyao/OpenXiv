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
npx skills@latest add anthropics/skills --skill pptx --skill docx --skill pdf

echo ""
echo "==> Optional: Install Feishu / Lark CLI & skills for one-click Feishu Wiki archiving:"
echo "    npm i -g @larksuite/cli && lark-cli auth login"
echo "    npx skills@latest add open.feishu.cn"
echo ""
echo "==> Tip: Drop any custom SKILL.md (role: analysis | translation | archive) into ./data/skills/<name>/SKILL.md"
echo "    OpenXiv will automatically detect and show it in the Reader UI!"
