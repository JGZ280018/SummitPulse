$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$Cloudflared = Join-Path $Root "scripts\cloudflared.exe"
if (-not (Test-Path $Cloudflared)) {
    Write-Host "首次运行：正在下载 Cloudflare Tunnel 免费公网穿透客户端..." -ForegroundColor Cyan
    Invoke-WebRequest -Uri "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe" -OutFile $Cloudflared
}

Write-Host "正在后台启动本地 SummitPulse 服务 (端口 8088)..." -ForegroundColor Green
$PythonExe = Join-Path $Root ".venv\Scripts\python.exe"
$ServerProc = Start-Process -FilePath $PythonExe -ArgumentList "-m uvicorn app.main:app --host 0.0.0.0 --port 8088" -WorkingDirectory $Root -PassThru -WindowStyle Minimized

Start-Sleep -Seconds 2
Write-Host "正在开启公网 HTTPS 隧道（生成后手机 4G/5G 户外可直接打开 trycloudflare.com 链接）..." -ForegroundColor Yellow
try {
    & $Cloudflared tunnel --url http://localhost:8088
} finally {
    if ($ServerProc -and -not $ServerProc.HasExited) {
        Stop-Process -Id $ServerProc.Id -Force
    }
}
