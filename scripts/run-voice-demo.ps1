$ErrorActionPreference = "Stop"

Set-Location "$PSScriptRoot\.."

$py = "D:\Work\Miniconda3\envs\mindbridge\python.exe"
$uvicorn = "D:\Work\Miniconda3\envs\mindbridge\Scripts\uvicorn.exe"

# 自动检测 MySQL (13306/3306) 是否已启动；未启动时自动回退到本地 SQLite 零依赖一键体验！
$mysql13306 = (Test-NetConnection -ComputerName 127.0.0.1 -Port 13306 -WarningAction SilentlyContinue).TcpTestSucceeded
$mysql3306  = (Test-NetConnection -ComputerName 127.0.0.1 -Port 3306  -WarningAction SilentlyContinue).TcpTestSucceeded
if (-not $mysql13306 -and -not $mysql3306) {
    New-Item -ItemType Directory -Force -Path "data" | Out-Null
    $env:DATABASE_URL = "sqlite:///./data/mindbridge_local.db"
    $env:REDIS_SOCKET_TIMEOUT_SECONDS = "0.1"
    Write-Host "[聆心AI] 未检测到本地 MySQL，已自动切换至零依赖本地库 sqlite:///./data/mindbridge_local.db" -ForegroundColor Yellow
}

# 自动检测 Ollama (11434) 是否在线；未启动时自动切换为 mock 策略链路，随时可体验全双工 Edge-TTS 真人语音与打断！
$ollamaUp = (Test-NetConnection -ComputerName 127.0.0.1 -Port 11434 -WarningAction SilentlyContinue).TcpTestSucceeded
if (-not $ollamaUp -and -not $env:OPENAI_API_KEY) {
    $env:AI_PROVIDER = "mock"
    $env:KNOWLEDGE_VECTOR_ENABLED = "false"
    Write-Host "[聆心AI] 未检测到本地 Ollama，已自动切换 AI_PROVIDER=mock（全双工 Edge-TTS 真人女声合成与打断完全可用！）" -ForegroundColor Cyan
}

Write-Host "[聆心AI] 正在启动全双工语音心理陪伴服务 -> http://127.0.0.1:8080 (账号: student / student123)" -ForegroundColor Green
if (Test-Path $uvicorn) {
    & $uvicorn app.main:app --host 127.0.0.1 --port 8080
} else {
    & $py -m uvicorn app.main:app --host 127.0.0.1 --port 8080
}
