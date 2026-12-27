$ErrorActionPreference = "Stop"

Set-Location "$PSScriptRoot\.."

if (-not $env:SERVER_HOST) {
    $env:SERVER_HOST = "127.0.0.1"
}

if (-not $env:SERVER_PORT) {
    $env:SERVER_PORT = "8080"
}

if (-not $env:AI_PROVIDER) {
    $env:AI_PROVIDER = "ollama"
}

if (-not $env:OLLAMA_BASE_URL) {
    $env:OLLAMA_BASE_URL = "http://localhost:11434"
}

if (-not $env:OLLAMA_MODEL) {
    $env:OLLAMA_MODEL = "mindbridge-qwen2.5-7b-ft:latest"
}

uvicorn app.main:app --host $env:SERVER_HOST --port $env:SERVER_PORT