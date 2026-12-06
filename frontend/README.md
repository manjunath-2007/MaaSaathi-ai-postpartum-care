# MaaSaathi frontend

The supplied React/Vite frontend is connected to the FastAPI service in `../backend/`. The original styling, assets, and component design are preserved.

To run, first follow the **root `../README.md`** for the local `.env`, real database and API startup. Then from `frontend/`:

```powershell
if (-not (Test-Path node_modules)) { npm ci }
npm run dev
```

Open `http://127.0.0.1:3000`. The Vite proxy forwards `/api` and `/ws` to FastAPI on port 8000.

Mothers sign in with Google OAuth and complete a first-time profile with their preferred name and age. Care-team members choose **Have Credentials** on the Join the Care Team page to open the work-email/password form; direct staff-workspace sign-in opens it as well. A signed-in mother sees neither worker entry links nor the care-team sign-in form. The backend enforces roles; the frontend never selects a role on a user's behalf.

In this workspace, `npm ls --depth=0`, `npm test` and `npm run build` have passed. Run `npm test` and `npm run build` after changing frontend code.
