# DaveLLM node setup for a Windows computer that runs Ollama.
# Use PowerShell under the account that runs Ollama, and name the models to download:
#
#   .\deploy\setup-node.ps1 -Models "llama3.2:latest", "llama3.1:8b"
#
# -WinGet installs Ollama through WinGet instead of the installer from ollama.com.
param(
    [Parameter(Mandatory = $true)][ValidateNotNullOrEmpty()][string[]]$Models,
    [switch]$WinGet
)

$ErrorActionPreference = "Stop"
Write-Host "=== DaveLLM node setup ===" -ForegroundColor Cyan

# Set both scopes before an installer can start Ollama.
$env:OLLAMA_HOST = "127.0.0.1:11434"
[System.Environment]::SetEnvironmentVariable("OLLAMA_HOST", $env:OLLAMA_HOST, "User")

if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
    Write-Host "Installing Ollama..." -ForegroundColor Yellow
    if ($WinGet) {
        winget install Ollama.Ollama --accept-package-agreements --accept-source-agreements
        if ($LASTEXITCODE -ne 0) { throw "Ollama installation failed." }
    } else {
        $installer = Join-Path $env:TEMP ("OllamaSetup-" + [guid]::NewGuid() + ".exe")
        Invoke-WebRequest -Uri "https://ollama.com/download/OllamaSetup.exe" -OutFile $installer
        $setup = Start-Process -FilePath $installer -Wait -PassThru
        if ($setup.ExitCode -ne 0) { throw "Ollama installation failed." }
    }
    Write-Host "Start Ollama and rerun setup in a new PowerShell window. See deploy/README.md."
    return
}

# A running server keeps its old binding until its owner restarts it.
$listeners = @(Get-NetTCPConnection -State Listen | Where-Object { $_.LocalPort -eq 11434 })
if ($listeners.Count -ne 1 -or $listeners[0].LocalAddress -ne "127.0.0.1") {
    throw "Expected only 127.0.0.1:11434. Start or restart Ollama and rerun setup. See deploy/README.md."
}

foreach ($model in $Models) {
    Write-Host "Pulling $model..." -ForegroundColor Yellow
    ollama pull $model
    if ($LASTEXITCODE -ne 0) { throw "Ollama model pull failed: $model" }
}

ollama list
if ($LASTEXITCODE -ne 0) { throw "Cannot list models on the local Ollama server." }
Write-Host "Ollama is local at http://127.0.0.1:11434. See deploy/README.md for SSH and DAVE_NODES." -ForegroundColor Green
