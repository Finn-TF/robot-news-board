param(
  [string]$RepoUrl = "https://github.com/Finn-TF/robot-news-board.git"
)
Write-Host "=== 机器人产业新闻看板 · 一键推送到 GitHub 并启用 30 分钟自动抓取 ===" -ForegroundColor Cyan
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
  Write-Error "未检测到 git，请先安装 Git。"
  exit 1
}
if (Get-Command gh -ErrorAction SilentlyContinue) {
  gh auth status 2>$null
  if ($LASTEXITCODE -ne 0) {
    Write-Host "当前未登录 GitHub，正在启动 gh auth login ..." -ForegroundColor Yellow
    gh auth login
  }
}
git remote remove origin 2>$null
git remote add origin $RepoUrl
git branch -M main
git push -u origin main --force-with-lease
if ($LASTEXITCODE -eq 0) {
  Write-Host "`n[成功] 已推送至 $RepoUrl ！" -ForegroundColor Green
  Write-Host "接下来请在 GitHub 仓库 Settings -> Pages 中确认 Source 为 GitHub Actions，" -ForegroundColor White
  Write-Host "每 30 分钟抓取 (fetch.yml) 与每日 9:00 日报海报 (daily.yml) 将自动运行。" -ForegroundColor White
} else {
  Write-Host "`n[提示] 推送失败，请确认已完成 GitHub 登录或检查仓库地址：$RepoUrl" -ForegroundColor Red
}
