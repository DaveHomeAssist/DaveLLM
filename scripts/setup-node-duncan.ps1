# DaveLLM Node Setup, Duncan Workstation (RX 5700 XT, 80 GB RAM)
# Role: Large model via CPU inference (70B quality node)
# Use PowerShell under the account that runs Ollama.
#
# NOTE: Duncan uses CPU inference (80 GB RAM) because RX 5700 XT (RDNA 1)
# has limited llama.cpp GPU support. Ollama will automatically use CPU
# when the model doesn't fit in VRAM. With 80 GB RAM, a 70B Q4 model
# (~40 GB) loads comfortably.

Write-Host "=== DaveLLM Node Setup: Duncan (80 GB RAM, CPU Inference) ===" -ForegroundColor Cyan

$ErrorActionPreference = "Stop"

# Set both scopes before an installer can start Ollama.
$env:OLLAMA_HOST = "127.0.0.1:11434"
[System.Environment]::SetEnvironmentVariable("OLLAMA_HOST", $env:OLLAMA_HOST, "User")

if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
    Write-Host "Installing Ollama..." -ForegroundColor Yellow
    winget install Ollama.Ollama --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) { throw "Ollama installation failed." }
    Write-Host "Start Ollama and rerun setup in a new PowerShell window. See deploy/README.md."
    return
}

# A running server keeps its old binding until its owner restarts it.
$listeners = @(Get-NetTCPConnection -State Listen | Where-Object { $_.LocalPort -eq 11434 })
if ($listeners.Count -ne 1 -or $listeners[0].LocalAddress -ne "127.0.0.1") {
    throw "Expected only 127.0.0.1:11434. Start or restart Ollama and rerun setup. See deploy/README.md."
}

# Pull the assigned model (large, this will take a while)
Write-Host "Pulling llama3.1:70b-instruct-q4_K_M (quality model, ~40 GB)..." -ForegroundColor Yellow
Write-Host "This will take 15-30 minutes depending on your connection." -ForegroundColor Yellow
ollama pull llama3.1:70b-instruct-q4_K_M
if ($LASTEXITCODE -ne 0) { throw "Ollama model pull failed." }

ollama list
if ($LASTEXITCODE -ne 0) { throw "Cannot list models on the local Ollama server." }
Write-Host "Ollama is local at http://127.0.0.1:11434. See deploy/README.md for SSH and DAVE_NODES." -ForegroundColor Green
Write-Host "`nNOTE: First inference will be slow (~30s load time for 70B model)." -ForegroundColor Yellow
