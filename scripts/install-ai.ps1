# Installs Ollama (runs AI models locally on the GPU) and downloads Margin's model.
# Everything stays on this PC. Run:  powershell -ExecutionPolicy Bypass -File scripts\install-ai.ps1
param(
    [string]$Model = "qwen3.5:9b",
    [string]$Fallback = "qwen3:8b"
)
$ErrorActionPreference = "Continue"

$exe = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"
if (-not (Test-Path $exe)) {
    Write-Host "Installing Ollama..."
    winget install -e --id Ollama.Ollama --silent --accept-package-agreements --accept-source-agreements --disable-interactivity
}
if (-not (Test-Path $exe)) { Write-Host "Ollama install failed."; exit 1 }

# Make sure the Ollama server is running (it also starts by itself at login).
function Test-Ollama { try { Invoke-RestMethod http://127.0.0.1:11434/api/version -TimeoutSec 2 | Out-Null; $true } catch { $false } }
if (-not (Test-Ollama)) {
    Write-Host "Starting Ollama..."
    Start-Process -FilePath $exe -ArgumentList "serve" -WindowStyle Hidden
    for ($i = 0; $i -lt 30 -and -not (Test-Ollama); $i++) { Start-Sleep 1 }
}
Write-Host ("Ollama version: " + (Invoke-RestMethod http://127.0.0.1:11434/api/version).version)

Write-Host "Downloading model $Model (several GB, one time)..."
& $exe pull $Model
if ($LASTEXITCODE -ne 0) {
    Write-Host "Could not get $Model, trying $Fallback..."
    & $exe pull $Fallback
    if ($LASTEXITCODE -ne 0) { Write-Host "Model download failed."; exit 1 }
    $Model = $Fallback
}

Write-Host "Smoke test on the GPU..."
$body = @{ model = $Model; prompt = "Reply with the single word: ready"; stream = $false; think = $false; keep_alive = "1m" } | ConvertTo-Json
$r = Invoke-RestMethod -Method Post http://127.0.0.1:11434/api/generate -Body $body -ContentType "application/json" -TimeoutSec 300
Write-Host ("Model says: " + $r.response.Trim())
& $exe ps
Write-Host "MODEL_READY=$Model"
