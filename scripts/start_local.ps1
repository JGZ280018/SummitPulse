$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$PythonExe = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    Write-Host "正在初始化虚拟环境..." -ForegroundColor Cyan
    python -m venv ".venv"
    & $PythonExe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
}

$LanIp = (Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -ne $null }).IPv4Address.IPAddress | Where-Object { $_ -notmatch "^169\." } | Select-Object -First 1
Write-Host "======================================================" -ForegroundColor Green
Write-Host "  SummitPulse · 雪峰脉搏 已启动！" -ForegroundColor Green
Write-Host "  💻 电脑本地访问: http://localhost:8088" -ForegroundColor Cyan
if ($LanIp) {
    Write-Host "  📱 手机局域网访问: http://$($LanIp):8088" -ForegroundColor Yellow
}
Write-Host "======================================================" -ForegroundColor Green

& $PythonExe -m uvicorn app.main:app --host 0.0.0.0 --port 8088
