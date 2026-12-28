# DaveLLM Node Setup, MSI Katana #2 (RTX 4060)
# Role: Vision / multimodal model
# Use PowerShell under the account that runs Ollama.

Write-Host "=== DaveLLM Node Setup: Katana 2 (RTX 4060), Vision ===" -ForegroundColor Cyan

$ErrorActionPreference = "Stop"

# Set both scopes before an installer can start Ollama.
$env:OLLAMA_HOST = "127.0.0.1:11434"
[System.Environment]::SetEnvironmentVariable("OLLAMA_HOST", $env:OLLAMA_HOST, "User")

if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
    Write-Host "Installing Ollama..." -ForegroundColor Yellow
    $installer = Join-Path $env:TEMP ("OllamaSetup-" + [guid]::NewGuid() + ".exe")
    Invoke-WebRequest -Uri "https://ollama.com/download/OllamaSetup.exe" -OutFile $installer
    $setup = Start-Process -FilePath $installer -Wait -PassThru
    if ($setup.ExitCode -ne 0) { throw "Ollama installation failed." }
    Write-Host "Start Ollama and rerun setup in a new PowerShell window. See deploy/README.md."
    return
}

# A running server keeps its old binding until its owner restarts it.
$listeners = @(Get-NetTCPConnection -State Listen | Where-Object { $_.LocalPort -eq 11434 })
if ($listeners.Count -ne 1 -or $listeners[0].LocalAddress -ne "127.0.0.1") {
    throw "Expected only 127.0.0.1:11434. Start or restart Ollama and rerun setup. See deploy/README.md."
}

# Pull vision models
Write-Host "Pulling llava:13b (vision/multimodal)..." -ForegroundColor Yellow
ollama pull llava:13b
if ($LASTEXITCODE -ne 0) { throw "Ollama model pull failed." }

Write-Host "Pulling llava:7b (fast vision fallback)..." -ForegroundColor Yellow
ollama pull llava:7b
if ($LASTEXITCODE -ne 0) { throw "Ollama model pull failed." }

ollama list
if ($LASTEXITCODE -ne 0) { throw "Cannot list models on the local Ollama server." }
Write-Host "Ollama is local at http://127.0.0.1:11434. See deploy/README.md for SSH and DAVE_NODES." -ForegroundColor Green
