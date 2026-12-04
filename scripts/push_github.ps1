param(
    [string]$RepoUrl = "https://github.com/JGZ280018/SummitPulse.git"
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

git remote remove origin 2>$null
git remote add origin $RepoUrl
Write-Host "正在推送代码至 $RepoUrl ..." -ForegroundColor Cyan
git push -u origin main
Write-Host "✅ 推送成功！请打开仓库的 Actions / Releases 页面下载自动打包生成的 SummitPulse-Android.apk 与 SummitPulse-Windows.exe" -ForegroundColor Green
