# MaaSaathi Phone Runner
# Starts Ollama (on A: drive), FastAPI backend, and Cloudflare tunnel in separate windows.

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "                MaaSaathi Phone Runner                    " -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan

$backendDir = Join-Path $PSScriptRoot "backend"
$pythonExe = Join-Path $backendDir ".venv\Scripts\python.exe"

if (-not (Test-Path $pythonExe)) {
    Write-Warning "Virtual environment not found at $pythonExe. Using system python."
    $pythonExe = "python"
}

# 1. Ensure Ollama is running with models on A: drive
$ollamaRunning = $false
try {
    $res = Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -TimeoutSec 2 -ErrorAction SilentlyContinue
    if ($res) { $ollamaRunning = $true }
} catch {}

if (-not $ollamaRunning) {
    Write-Host "`n[1/3] Starting Ollama server with models on A:\ollama\models..." -ForegroundColor Green
    $ollamaExe = if (Test-Path "C:\Users\Manjunath\AppData\Local\Programs\Ollama\ollama.exe") {
        "C:\Users\Manjunath\AppData\Local\Programs\Ollama\ollama.exe"
    } else {
        "ollama"
    }
    Start-Process powershell -ArgumentList "-WindowStyle", "Hidden", "-Command", "`$env:OLLAMA_MODELS='A:\ollama\models'; & '$ollamaExe' serve"
    Start-Sleep -Seconds 3
} else {
    Write-Host "`n[1/3] Ollama is already active on port 11434." -ForegroundColor Green
}

# 2. Start Uvicorn in a new window
Write-Host "[2/3] Starting Uvicorn backend on http://127.0.0.1:8000..." -ForegroundColor Green
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$backendDir'; & '$pythonExe' -m uvicorn app.main:app --host 127.0.0.1 --port 8000"

# 3. Locate and start Cloudflare Tunnel in a new window
$cloudflared = if (Get-Command cloudflared -ErrorAction SilentlyContinue) {
    (Get-Command cloudflared).Source
} elseif (Test-Path "C:\Program Files (x86)\cloudflared\cloudflared.exe") {
    "C:\Program Files (x86)\cloudflared\cloudflared.exe"
} elseif (Test-Path "C:\Program Files\cloudflared\cloudflared.exe") {
    "C:\Program Files\cloudflared\cloudflared.exe"
} else {
    "cloudflared"
}

Write-Host "[3/3] Starting Cloudflare tunnel in a new window..." -ForegroundColor Green
Start-Process powershell -ArgumentList "-NoExit", "-Command", "& '$cloudflared' tunnel --url http://127.0.0.1:8000"


Write-Host "`n----------------------------------------------------------" -ForegroundColor Yellow
Write-Host "IMPORTANT REMINDER:" -ForegroundColor Yellow
Write-Host "- The quick tunnel URL changes every time you launch it." -ForegroundColor Yellow
Write-Host "- Look at the Cloudflare window for the 'https://*.trycloudflare.com' URL." -ForegroundColor Yellow
Write-Host "- If using Google OAuth, update backend/.env with the new URL:" -ForegroundColor Yellow
Write-Host "    FRONTEND_BASE_URL=<new tunnel url>" -ForegroundColor DarkYellow
Write-Host "    MAASAATHI_ALLOWED_ORIGINS=<new tunnel url>" -ForegroundColor DarkYellow
Write-Host "    GOOGLE_REDIRECT_URI=<new tunnel url>/api/auth/google/callback" -ForegroundColor DarkYellow
Write-Host "  and add the new GOOGLE_REDIRECT_URI in Google Cloud Console." -ForegroundColor DarkYellow
Write-Host "- To stop both processes later, run: .\stop-phone.ps1" -ForegroundColor Yellow
Write-Host "----------------------------------------------------------`n" -ForegroundColor Yellow
