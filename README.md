# MaaSaathi AI
### AI-Powered Maternal and Postpartum Care Platform

MaaSaathi AI is a bilingual (English and Kannada) postpartum emotional-support, care-coordination, and maternal health companion platform built with **React + Vite + TypeScript** on the frontend and **FastAPI + SQLite + local Ollama LLM + Sarvam AI Speech** on the backend.

---

## 1. Project Overview

MaaSaathi AI supports postpartum mothers across both urban (smartphone/web) and rural (ASHA/health-worker-assisted, including no-phone) care pathways. It combines empathetic conversational check-ins, encrypted medical report storage with OCR and AI summaries, proactive emotional concern continuity, human safety escalation with direct healthcare worker calling, consent-based Family Support (husband portal), and role-based care-team coordination.

---

## 2. Problem Statement

Postpartum mothers—especially in rural and semi-urban settings—often face:
- Fragmented postpartum follow-up after hospital discharge.
- Language barriers when digital health tools lack native Kannada voice and text support.
- Lack of personal smartphones or email accounts, preventing access to standard patient portals.
- Unrecognized postpartum emotional distress and delayed human intervention.
- Unstructured sharing of medical records and care updates between mothers, ASHA/ANM workers, clinicians, and family members.

---

## 3. Proposed Solution

MaaSaathi AI provides a unified, consent-first platform that:
1. **Meets mothers where they are**: Supports self-service mother accounts (Google OAuth or email/password) and ASHA/health-worker-assisted enrolment for mothers without a personal phone.
2. **Communicates naturally in English and Kannada**: Provides browser-based voice and text conversations powered by a local Ollama LLM (`qwen2.5:3b` by default) and Sarvam AI STT/TTS.
3. **Maintains clinical safety boundaries**: Never fabricates diagnoses, never hides AI uncertainty, quarantines unscanned medical uploads via ClamAV (`clamd`), and routes urgent or requested support to human care teams and direct `tel:` dialer/emergency resources (`112`, Tele-MANAS `14416`).
4. **Protects privacy with cryptographic & consent controls**: Encrypts stored medical files, transcripts, and sensitive contact details with AES-GCM, enforces granular consent toggles, and requires explicit preview-and-approval before sharing any item with a verified husband account.

---

## 4. Key Features

### Implemented Features

- **Mother Dashboard & Care Space** (`/mother/home`, `/mother/talk`, `/mother/reports`, `/mother/support`, `/mother/feel-better`, `/mother/privacy`, `/mother/family-support`):
  - Mother registration and profile setup, language preference (`en` / `kn`), and granular consent management (`ai_support`, `report_storage`, `report_ai_processing`, `human_report_review`, `voice_call`, etc.).
  - Data export and account deletion request workflows.
  - Curated postpartum wellness videos and gentle self-care activities (`FeelBetterPage`) with C-section/early-postpartum medical clearance notices.
- **AI Companion & Continuity** (`backend/app/voice.py`):
  - Local Ollama-backed conversational companion with structured safety classification (`normal`, `urgent`, `human_requested`).
  - Longitudinal emotional concern memory and prior-session continuity across check-ins.
  - Incorporates verified medical facts and health-worker-uploaded reports into follow-up context.
- **Voice Interaction** (`frontend/src/features/voice.tsx`, `backend/app/main.py`):
  - Real-time browser microphone recording and audio playback via `/api/stt`, `/api/tts`, and `/api/voice/*` endpoints using Sarvam AI (`bulbul:v3` / `bulbul:v4-flash`), with text fallback when voice output is unavailable.
- **Kannada & English Support** (`frontend/src/i18n/index.tsx`, `backend/app/voice.py`):
  - Full bilingual UI toggle (`EN` / `ಕನ್ನಡ`), Kannada and English voice/text sessions, and bilingual OCR (`eng+kan` via Tesseract).
- **ASHA / Health Worker Portal** (`/worker`, `/worker/dashboard`, `/worker/enrol`):
  - Assisted mother registration with or without a personal phone (`personal_phone`, `shared_phone`, `contact_person`, `none`).
  - Dedicated per-mother workspace with tabs for **Overview & Follow-ups**, **Recovery Timeline** (visible only to assigned health workers/care team), and **Medical Reports** (unlimited worker uploads with automatic text extraction reflecting in mother follow-ups).
  - Direct `tel:` call button for mothers with phone numbers and assisted home-visit voice sessions with explicit in-person identity and consent confirmation.
  - 6-month follow-up scheduling (`standard`, `daily`, `every_2_days`, `every_3_days`, `weekly`, `biweekly`, `monthly`).
- **JoinCare / Care Team & Admin Portals** (`/care-team/apply`, `/care-team`, `/care-team/case/:id`, `/admin/staff`, `/staff/accept`, `/staff/status`):
  - Staff application workflow, admin approval/invitation links, role-based access control (`health_worker`, `clinician`, `lactation_professional`, `care_coordinator`, `admin`, `auditor`), case queue, worker-patient assignment/revocation, and audit log viewing.
- **Recovery Tracking** (`backend/app/timeline.py`):
  - Chronological timeline aggregating pregnancy/delivery episodes, uploaded/verified reports, clinically reviewed medical facts, scheduled/completed follow-ups, emotional concerns, and human handoffs with explicit provenance labels (`mother_reported`, `extracted_unreviewed`, `reviewed_medical_record`, `human_confirmed_action`). Displayed in the assigned health worker's workspace.
- **Human Handoff & Direct Healthcare Worker Coordination** (`backend/app/main.py`, `backend/app/staff.py`):
  - Configurable primary designated healthcare contact, AI-triggered handoff case creation, direct `tel:` dialer on mobile / copyable number on desktop, unanswered-call fallback tracking, Tele-MANAS (`14416`), and emergency (`112`) prominence.
- **Consent-Based Family Support (Husband Integration)** (`/mother/family-support`, `/family-support/accept`, `/family-support`, `backend/app/family_support.py`):
  - Optional husband contact registration, invitation-based account linking, granular item selection with AI-assisted summary preview/edit, explicit sharing authorization, expiration, and immediate backend-enforced revocation.

### Optional / Discontinued / Planned Items

- **Automated Outbound PSTN Calling (Exotel)**: Discontinued/disabled by default in favor of browser-based check-ins and direct `tel:` calling. Hooks remain in `backend/app/telephony.py` and `backend/app/telephony_media.py` and remain inactive unless `EXOTEL_*` credentials are explicitly configured.
- **External Email / SMS Delivery**: Staff invitations and family invitations generate secure one-time links in-app; no external SMTP/SMS gateway is enabled by default.
- **Clinical Validation**: Local LLM output, OCR extraction, and scheduling cadences have not undergone formal clinical trials or regulatory certification.

---

## 5. How MaaSaathi Works

1. **Onboarding**: A mother signs in with Google or email/password (or an ASHA/health worker registers her via Assisted Enrolment with verbal/in-person consent).
2. **Consent & Privacy**: Consent preferences are stored per category and checked before AI processing, report storage, or sharing.
3. **Check-ins & Voice/Text Support**: Mothers (or health workers during assisted visits) talk or type in English or Kannada. Speech is transcribed via `/api/stt`, processed by the local Ollama LLM with longitudinal memory, and optionally spoken back via `/api/tts`.
4. **Medical Reports**: Uploaded PDFs/JPGs/PNGs are scanned by ClamAV (`clamd`), encrypted at rest with AES-GCM (`report_storage/*.enc`), OCR-extracted via PyMuPDF + Tesseract (`eng+kan`), and summarized locally by Ollama.
5. **Escalation & Care Continuity**: Urgent concerns or human-support requests open cases in `/care-team`, surface in the assigned worker's queue, and update the patient's Recovery Timeline.

---

## 6. System Architecture

```mermaid
flowchart LR
    U[Mother / Health Worker / Care Team / Husband Browser] -->|HTTPS / Vite Proxy| FE[React + Vite SPA]
    FE -->|/api & /ws| BE[FastAPI Backend]
    BE --> DB[(SQLite: maasaathi_real.db)]
    BE --> ENC[(Encrypted Report Storage: AES-GCM)]
    BE -->|Local Loopback| OLL[Ollama LLM: qwen2.5:3b]
    BE -->|TCP 3310| CLAM[ClamAV clamd]
    BE -->|Subprocess| OCR[PyMuPDF + Tesseract eng+kan]
    BE -->|HTTPS| SARVAM[Sarvam AI STT / TTS]
    BE -->|OAuth 2.0| GOOGLE[Google OAuth]
```

---

## 7. Technology Stack

- **Frontend**: React, TypeScript, Vite (`vite` 8.x), `framer-motion`, `lucide-react`, `ogl`, Vitest
- **Backend**: Python 3.11+ (tested on 3.13.3), FastAPI, Uvicorn, Pydantic, `httpx`, `cryptography`, `PyJWT`, `argon2-cffi`, `PyMuPDF`, `Pillow`, `pytesseract`, `pytest`
- **Database**: SQLite (WAL mode) with AES-GCM encryption for sealed fields and report blobs
- **AI & Speech**: Local Ollama (`qwen2.5:3b`), Sarvam AI (`bulbul:v3`, `bulbul:v4-flash`, Saaras/Saarika STT)
- **Security & Scanning**: ClamAV (`clamd` via `zINSTREAM` on `127.0.0.1:3310`), Argon2id password hashing, HttpOnly signed session cookies, CSRF tokens

---

## 8. Frontend Architecture

Located in `frontend/src/`:
- `App.tsx`: Client-side router and `AuthProvider` gating routes via `lib/access.ts`.
- `components/`: Shared layout shells (`Shells.tsx`), `Brand.tsx`, `AuthContext.tsx`, `ModeBadge.tsx`, `IntroExperience.tsx`, `CallOrb.tsx`, `ui.tsx`.
- `features/`:
  - `public.tsx`: Landing page, How It Works, Mother Register, Sign In, Care Team Application.
  - `mother.tsx` & `connected-mother.tsx`: Mother Home, Feel Better, Support & 6-month scheduling, ASHA worker selection.
  - `voice.tsx`: Browser voice/text companion, microphone capture, TTS playback, urgent handoff & `tel:` dialer UI.
  - `reports.tsx` & `case-reports.tsx`: Encrypted report upload, OCR/AI summary trigger, sharing, and staff review.
  - `connected-portals.tsx` & `portals.tsx`: Health Worker Workspace (assigned mothers, dedicated Recovery Timeline, unlimited report upload, assisted voice visit, check-in completion), Care Team Queue, and Case Detail.
  - `family-support.tsx`: Mother-controlled husband sharing and authenticated Husband Support Portal.
  - `admin.tsx` & `staff-status.tsx`: Staff approvals, invitations, and audit logs.
  - `privacy.tsx`: Granular consent management, data export, and account deletion.
- `integrations/api/`: `client.ts` (CSRF-aware fetch wrapper), `services.ts`, `contracts.ts`.
- `i18n/index.tsx`: English and Kannada localization context.

---

## 9. Backend Architecture

Located in `backend/app/`:
- `main.py`: FastAPI entrypoint, session/OAuth routes, mother profile, consents, 6-month scheduling, browser check-ins, STT/TTS proxies, WebSocket notifications, SPA static serving.
- `core.py`: SQLite connection/WAL setup, schema initialization, Argon2id hashing, AES-GCM `seal`/`unseal`, session/CSRF helpers, audit logging, RBAC permissions.
- `auth.py`: Mother signup/login, Google OAuth flow, staff credential login, rate limiting.
- `voice.py`: Ollama chat orchestration, bilingual system prompts, longitudinal memory & worker-report retrieval, safety classification, human handoff creation.
- `reports.py`: ClamAV `zINSTREAM` malware scanning, encrypted file storage, PyMuPDF + Tesseract OCR, Ollama factual summarization, worker report upload (`/api/worker/patients/{patient_id}/reports`).
- `staff.py`: Assisted patient registration, worker-patient assignment/revocation, assisted voice sessions, worker timeline (`/api/worker/patients/{patient_id}/timeline`), 6-month worker scheduling, case management.
- `timeline.py`: Unified patient-indexed chronological Recovery Timeline builder with provenance labels.
- `family_support.py`: Husband contact registration, invitation linking, granular approved shares, immediate revocation.
- `scheduler.py`, `telephony.py`, `telephony_media.py`: Check-in scheduler and optional/disabled Exotel PSTN adapters.
- `manage.py` & `seed_dev_staff.py`: CLI management (`generate-report-key`, `create-staff`) and development staff seeding utilities.

---

## 10. AI Integration

- **Local LLM (Ollama)**: Connects to `OLLAMA_BASE_URL` (default `http://127.0.0.1:11434`, model configured via `OLLAMA_MODEL`) for postpartum conversational responses, emotional concern extraction, and medical report summarization.
- **Guardrails**: Report excerpts are bounded and tagged as untrusted input; AI summaries carry `AI_GENERATED_NOT_A_DIAGNOSIS` disclaimers and require professional review before clinical reliance.

---

## 11. Voice Interaction

- **Speech-to-Text (`/api/stt`)**: Accepts browser audio blobs and forwards them to Sarvam AI (`KANNADA_TTS_BASE_URL` / `KANNADA_TTS_API_KEY`).
- **Text-to-Speech (`/api/tts`)**: Synthesizes English (`KANNADA_TTS_EN_SPEAKER`) and Kannada (`KANNADA_TTS_KN_SPEAKER`, `KANNADA_TTS_KN_MODEL`) replies via Sarvam AI.
- **Graceful Degradation**: If Sarvam AI is unconfigured or returns an error, the UI displays a clear notice (`Voice output unavailable. You can still read the answer.`) and preserves full text interaction.

---

## 12. Multilingual Support

- **UI Localization**: Instant toggle between English (`en`) and Kannada (`kn`) across public pages, mother portal, worker portal, and family support pages.
- **Voice & Text**: Session language (`en-IN` / `kn-IN`) steers LLM responses, greetings, and TTS/STT language codes.
- **OCR**: Tesseract runs with `lang='eng+kan'` for both English and Kannada medical documents.

---

## 13. Database Architecture

SQLite (`MAASAATHI_DB`, e.g., `maasaathi_real.db`) initialized automatically by `backend/app/core.py`. Key tables include:
- **Identity & Auth**: `users`, `staff_accounts`, `staff_invitations`, `staff_applications`, `mother_password_credentials`, `mother_profiles`
- **Patients & Care Continuity**: `patients`, `pregnancy_episodes`, `patient_worker_assignments`, `sessions`, `messages`, `emotional_concerns`
- **Reports & Clinical Facts**: `reports`, `report_extractions`, `report_summaries`, `report_shares`, `medical_facts`
- **Scheduling & Handoff**: `scheduled_checkins`, `cases`, `case_notes`, `call_records`
- **Family Support & Wellness**: `husband_contacts`, `husband_invitations`, `husband_shares`, `husband_share_audit`, `wellness_videos`
- **Governance**: `consents`, `data_requests`, `audit_logs`

---

## 14. Authentication and Security

- **Mothers**: Google OAuth 2.0 or email/password (Argon2id), HttpOnly session cookies, CSRF header validation.
- **Staff**: Database-backed Argon2id password authentication with role-based permissions (`health_worker`, `clinician`, `lactation_professional`, `care_coordinator`, `admin`, `auditor`).
- **Husband / Family Support**: Invitation-token account linking with immediate backend session/share revocation.
- **Encryption at Rest**: AES-GCM (`MAASAATHI_REPORT_ENCRYPTION_KEY`) seals uploaded report files, OCR extractions, transcripts, and sensitive contact fields.
- **Malware Gate**: Every uploaded file is scanned by ClamAV `clamd`; if `clamd` is unreachable or detects malware, the file stays `QUARANTINED` and cannot be opened, shared, or OCR-processed.

---

## 15. Installation Instructions

See [SETUP_AND_RUN.md](./SETUP_AND_RUN.md) for the complete step-by-step setup. Summary:

1. **Prerequisites**: Python 3.11+, Node.js 20+, local Ollama (`ollama pull qwen2.5:3b`), ClamAV (`clamd` on `127.0.0.1:3310`), and Tesseract OCR (`eng` + `kan`).
2. **Backend Setup**:
   ```powershell
   cd backend
   py -3 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements.txt
   Copy-Item .env.example .env
   ```
3. **Frontend Setup**:
   ```powershell
   cd frontend
   npm ci
   ```

---

## 16. Environment Configuration

- Copy [backend/.env.example](./backend/.env.example) to `backend/.env` (never commit `.env`).
- Generate required secrets:
  ```powershell
  python -c "import secrets; print(secrets.token_urlsafe(48))"
  python -m app.manage generate-report-key
  ```
- Set `APP_SESSION_SECRET`, `MAASAATHI_REPORT_ENCRYPTION_KEY`, `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `KANNADA_TTS_API_KEY`, and Google OAuth credentials (`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`).
- Optional frontend overrides live in [frontend/.env.example](./frontend/.env.example).

---

## 17. Running Frontend

```powershell
cd frontend
npm run dev
```
Runs Vite on `http://127.0.0.1:3000` (proxies `/api` and `/ws` to `http://127.0.0.1:8000`). To build for production (`frontend/dist/`, which FastAPI also serves at `/`):
```powershell
npm run build
```

---

## 18. Running Backend

Start Ollama (`ollama serve`) and ClamAV (`clamd`), then in `backend/`:
```powershell
.\.venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```
Health check: `http://127.0.0.1:8000/api/health`.

---

## 19. Testing

- **Frontend tests, typecheck, and build** (from `frontend/`):
  ```powershell
  npx vitest run
  npx tsc --noEmit
  npm run build
  ```
- **Backend tests** (from `backend/`):
  ```powershell
  .\.venv\Scripts\python.exe -m pytest tests -v --tb=short
  ```

---

## 20. Project Structure

```text
MaaSaathi-ai-postpartum-care/
├── backend/
│   ├── app/                  # FastAPI routers, auth, AI, OCR, timeline, family support
│   ├── tests/                # Pytest integration and security regression suites
│   ├── .env.example          # Backend environment template (placeholders only)
│   └── requirements.txt      # Python dependencies
├── frontend/
│   ├── public/               # Favicon, logo, static public assets
│   ├── src/                  # React + TypeScript application source
│   ├── .env.example          # Frontend environment template
│   ├── index.html
│   ├── package.json
│   └── vite.config.ts
├── .gitignore
├── README.md
├── SETUP_AND_RUN.md
├── start-phone.ps1
└── stop-phone.ps1
```

---

## 21. Future Enhancements

- Native offline-first mobile app / PWA caching for low-connectivity ASHA field visits.
- Clinical validation study and formal Kannada linguistic review of postpartum prompts.
- Production email/SMS notification provider integration for staff and family invitations.
- Automated ClamAV signature refresh (`freshclam`) service packaging for deployment environments.

---

## 22. Disclaimer

MaaSaathi AI is an educational/hackathon and care-coordination software platform. **It is not a certified medical device and does not provide medical diagnosis, clinical treatment, or emergency dispatch.** AI-generated summaries and responses may contain errors and must never replace qualified medical or mental health professionals. In an emergency in India, call **112**, or contact **Tele-MANAS at 14416** for mental health support.
