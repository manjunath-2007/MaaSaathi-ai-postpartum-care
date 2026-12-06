# MaaSaathi AI — Setup and Run Guide

## Prerequisites

- **OS**: Windows 10/11 (PowerShell)
- **Python**: 3.11+ (tested on Python 3.13.3 in `backend/.venv`)
- **Node.js**: 20+ (tested on Node 22.x + npm/npx)
- **Ollama**: Local Ollama binary with `qwen2.5:3b` pulled (`ollama pull qwen2.5:3b`)
- **Optional (for live report OCR & malware scanning)**:
  - ClamAV daemon (`clamd`) listening on `127.0.0.1:3310`
  - Tesseract OCR (`eng` and `kan` language packs) on `PATH`

## 1. Backend Setup

```powershell
cd backend
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Generate required secrets and place them in `backend/.env`:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
python -m app.manage generate-report-key
```

Configure `backend/.env` (never commit `.env` or expose keys):
- `APP_SESSION_SECRET=<generated_secret>`
- `MAASAATHI_REPORT_ENCRYPTION_KEY=<generated_32_byte_key>`
- `MAASAATHI_DB=maasaathi_real.db`
- `MAASAATHI_ENV=development`
- `MAASAATHI_DEMO_FEATURES=0`
- `OLLAMA_BASE_URL=http://127.0.0.1:11434`
- `OLLAMA_MODEL=qwen2.5:3b`
- `KANNADA_TTS_API_KEY=<your_sarvam_api_key>` (for live STT, TTS, and Kannada translation)
- `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI` (for live mother Google OAuth)

Create an initial admin account:

```powershell
python -m app.manage create-staff --email admin@example.org --role admin
```

## 2. Start Services

### Terminal 1: Local Ollama
```powershell
ollama serve
```
Verify `qwen2.5:3b` is available:
```powershell
ollama list
```

### Terminal 2: FastAPI Backend
```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```
Health check: `http://127.0.0.1:8000/api/health`

### Terminal 3: React / Vite Frontend
```powershell
cd frontend
npm ci
npm run dev
```
Open `http://127.0.0.1:3000`. Vite proxies `/api` and `/ws` to `127.0.0.1:8000`.

## 3. Running Verification Tests

### Backend Tests (run from `backend/`):
```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest tests -v --tb=short
```

### Frontend Tests, TypeScript Check, and Production Build:
```powershell
cd frontend
npx vitest run
npx tsc --noEmit
npm run build
```
