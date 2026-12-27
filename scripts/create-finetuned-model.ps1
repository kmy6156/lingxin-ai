Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

# Project root: parent directory of the scripts directory.
$RootDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path

# Read configuration from environment variables, with defaults matching the Bash script.
$ModelName = if ($env:FINETUNED_MODEL_NAME) {
    $env:FINETUNED_MODEL_NAME
} else {
    "mindbridge-qwen2.5-7b-ft:latest"
}

$ModelDir = if ($env:FINETUNED_MODEL_DIR) {
    $env:FINETUNED_MODEL_DIR
} else {
    Join-Path $RootDir "models\mindbridge-qwen2.5-7b-ft"
}

$GgufFile = if ($env:FINETUNED_MODEL_FILE) {
    $env:FINETUNED_MODEL_FILE
} else {
    "mindbridge-qwen2.5-7b-ft-q4_k_m.gguf"
}

$UpstreamGguf = if ($env:UPSTREAM_GGUF) {
    $env:UPSTREAM_GGUF
} else {
    ""
}

# Resolve Ollama executable.
$OllamaBin = $null

if ($env:OLLAMA_BIN) {
    $ConfiguredOllama = Get-Command $env:OLLAMA_BIN -ErrorAction SilentlyContinue

    if ($ConfiguredOllama) {
        $OllamaBin = $ConfiguredOllama.Source
    } elseif (Test-Path -LiteralPath $env:OLLAMA_BIN -PathType Leaf) {
        $OllamaBin = (Resolve-Path -LiteralPath $env:OLLAMA_BIN).Path
    }
} else {
    $DefaultOllama = Get-Command "ollama" -ErrorAction SilentlyContinue

    if ($DefaultOllama) {
        $OllamaBin = $DefaultOllama.Source
    }
}

if (-not $OllamaBin) {
    Write-Error @"
Cannot find Ollama.
Install Ollama or set OLLAMA_BIN to the ollama executable path.
Example:
  `$env:OLLAMA_BIN = "C:\Users\<username>\AppData\Local\Programs\Ollama\ollama.exe"
"@
    exit 1
}

# Ensure model directory exists.
New-Item -ItemType Directory -Path $ModelDir -Force | Out-Null

$ModelPath = Join-Path $ModelDir $GgufFile

if (-not (Test-Path -LiteralPath $ModelPath -PathType Leaf)) {
    if (
        -not [string]::IsNullOrWhiteSpace($UpstreamGguf) -and
        (Test-Path -LiteralPath $UpstreamGguf -PathType Leaf)
    ) {
        Write-Host "Linking GGUF from upstream MindBridge project..."

        try {
            New-Item `
                -ItemType SymbolicLink `
                -Path $ModelPath `
                -Target (Resolve-Path -LiteralPath $UpstreamGguf).Path `
                -ErrorAction Stop | Out-Null
        } catch {
            Write-Warning "Could not create a symbolic link. Copying the GGUF file instead."
            Copy-Item -LiteralPath $UpstreamGguf -Destination $ModelPath -Force
        }
    } else {
        Write-Host "Missing GGUF model file:"
        Write-Host "  $ModelPath"
        Write-Host ""
        Write-Host "Put the model file there, or set UPSTREAM_GGUF to an existing GGUF path."
        exit 1
    }
}

$ModelFilePath = Join-Path $ModelDir "Modelfile"

if (-not (Test-Path -LiteralPath $ModelFilePath -PathType Leaf)) {
    Write-Host "Missing Ollama Modelfile:"
    Write-Host "  $ModelFilePath"
    exit 1
}

# Register/create the model in Ollama.
& $OllamaBin create $ModelName -f $ModelFilePath

if ($LASTEXITCODE -ne 0) {
    Write-Error "Ollama failed to create model '$ModelName'. Exit code: $LASTEXITCODE"
    exit $LASTEXITCODE
}

Write-Host "Created $ModelName"
Write-Host 'Run MindBridge Python with: $env:AI_PROVIDER = "ollama"; .\scripts\run-dev.ps1'
