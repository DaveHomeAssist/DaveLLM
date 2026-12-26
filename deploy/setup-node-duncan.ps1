# DaveLLM Node Setup, Duncan (RX 5700 XT, 80 GB RAM)
# Role: Large model quality node (CPU inference, 70B)
# Use PowerShell under the account that runs Ollama.
#
# NOTE: The RX 5700 XT (RDNA 1) has limited Ollama GPU support.
# With 80 GB RAM, CPU inference on a 70B Q4 model is reliable.
# Expect ~3-8 tokens/sec, slow but highest quality output.

Write-Host "=== DaveLLM Node Setup: Duncan (80GB RAM), Quality Node ===" -ForegroundColor Cyan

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

# Keep the Duncan CPU profile for installed nodes.
[System.Environment]::SetEnvironmentVariable("CUDA_VISIBLE_DEVICES", "", "User")
$env:CUDA_VISIBLE_DEVICES = ""

# Pull the large model (this will take a while, ~40 GB download)
Write-Host "Pulling llama3.1:70b (~40 GB)..." -ForegroundColor Yellow
Write-Host "This will take a while on first download. Go get coffee." -ForegroundColor DarkYellow
ollama pull llama3.1:70b
if ($LASTEXITCODE -ne 0) { throw "Ollama model pull failed." }

# Also pull a fast fallback
Write-Host "Pulling llama3.2:latest (3B fast fallback)..." -ForegroundColor Yellow
ollama pull llama3.2:latest
if ($LASTEXITCODE -ne 0) { throw "Ollama model pull failed." }

ollama list
if ($LASTEXITCODE -ne 0) { throw "Cannot list models on the local Ollama server." }
Write-Host "Ollama is local at http://127.0.0.1:11434. See deploy/README.md for SSH and DAVE_NODES." -ForegroundColor Green
