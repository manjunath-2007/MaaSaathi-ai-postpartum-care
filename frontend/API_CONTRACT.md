# Frontend ↔ backend API contract

Source of truth: `src/integrations/api/services.ts`, `../backend/app/main.py`, `../backend/app/auth.py`, `../backend/app/reports.py`, `../backend/app/staff.py`.

All protected routes use an HttpOnly session cookie, a session-bound CSRF token for changing requests, and backend permission enforcement.

## Authentication

- GET `/api/auth/google/start`, GET `/api/auth/google/callback` — Google OAuth for mothers only.
- POST `/api/auth/staff/login` — approved staff account with database-backed password.
- GET `/api/auth/me`, POST `/api/auth/logout`, POST `/api/auth/sessions/revoke-all`.
- Staff invitations/applications and admin approvals are in `app/staff.py`.

## Mother and conversation

- GET `/api/health`, GET `/api/capabilities` (authenticated).
- GET/POST `/api/mothers/profile`; GET/POST `/api/mothers/consents`.
- GET `/api/recovery/timeline`; GET/POST `/api/calls/schedule` (stores an agreed check-in record; no automatic outbound call).
- POST `/api/sessions`, POST `/api/turn`, GET `/api/sessions/{id}/messages`; multipart POST `/api/stt`; POST `/api/tts`.
- GET `/api/mothers/export`, GET `/api/mothers/data-requests`, POST/DELETE `/api/mothers/deletion-request`.

## Reports and cases

- GET/POST `/api/reports`, POST `/api/reports/{id}/rescan`, POST `/api/reports/{id}/process`, GET `/api/reports/{id}/summary`.
- POST `/api/reports/{id}/review-request`, report sharing revocation, download authorization/content.
- GET `/api/cases`, GET `/api/cases/{id}`, PATCH `/api/cases/{id}`, GET `/api/cases/{id}/audit`.
- GET `/api/cases/assignable-staff`, POST `/api/cases/{id}/assign`.
- GET `/api/cases/{id}/reports`, case report download/review routes.
- WebSocket `/ws/cases` — change notifications only; case data fetched over authenticated HTTP.

A non-200 provider response is surfaced as an error. No hard-coded patient data, model responses, or successful call delivery substitutes are provided.
