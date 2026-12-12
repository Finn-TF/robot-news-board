#!/usr/bin/env bash
set -e
REPO_URL="${1:-https://github.com/Finn-TF/robot-news-board.git}"
echo "=== 机器人产业新闻看板 · 一键推送到 GitHub ==="
if command -v gh >/dev/null 2>&1; then
  if ! gh auth status >/dev/null 2>&1; then
    echo "当前未登录 GitHub，正在启动 gh auth login ..."
    gh auth login
  fi
fi
git remote remove origin 2>/dev/null || true
git remote add origin "$REPO_URL"
git branch -M main
git push -u origin main --force-with-lease
echo "✅ 推送成功！请到 GitHub 仓库 Settings -> Pages 确认 Source 为 GitHub Actions。"
