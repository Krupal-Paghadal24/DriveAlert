# DriveAlert

Placement drive tracker for the MSc IT 202512 batch at DAU.

This repository currently contains **Prompt 1: Setup and database** — the FastAPI backend scaffold, React + Vite frontend scaffold, SQLAlchemy models, initial Alembic migration, `/health` endpoint, and tests.

## Stack

- **Backend**: Python, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL (Neon)
- **Frontend**: React, Vite (JavaScript)
- **Email & hosting (later prompts)**: Brevo HTTP API, GitHub Actions, Vercel, Render

## Project layout

```text
DriveAlert/
├── .env.example          # Environment variable placeholders
├── .gitignore            # Keeps .env, venv, node_modules, caches, and dist out of Git
├── backend/
│   ├── alembic.ini
│   ├── alembic/
│   │   ├── env.py
│   │   └── versions/0001_initial_schema.py
│   ├── app/
│   │   ├── config.py     # Strict env loading and validation
│   │   ├── db.py         # SQLAlchemy engine (pre-ping, timeout) and session helper
│   │   ├── main.py       # FastAPI app, safe error handler, GET /health
│   │   └── models.py     # All 5 tables with DB constraints and UTC timestamps
│   ├── requirements.txt
│   └── tests/
└── frontend/
    ├── index.html
    ├── package.json
    ├── vite.config.js
    └── src/
        ├── App.jsx       # Minimal setup check calling GET /health
        ├── index.css
        └── main.jsx
```

## Environment variables

Copy `.env.example` to `.env` and fill in your values. Never commit `.env`.

| Variable | Required on startup | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | Yes | PostgreSQL (Neon) connection URL |
| `SESSION_SECRET` | Yes | Secret used to sign session cookies (added in Prompt 2) |
| `STUDENT_EMAIL_REGEX` | Yes | Full-match regex for student emails (`^202512\d{3}@dau\.ac\.in$`) |
| `SPC_EMAILS` | Yes (may be empty) | Comma-separated exact SPC emails |
| `ADMIN_EMAILS` | Yes (may be empty) | Comma-separated exact admin emails |
| `BREVO_API_KEY` | No (needed in Prompt 2) | Brevo HTTP API key |
| `BREVO_SENDER_EMAIL` | No (needed in Prompt 2) | Verified sender email in Brevo |
| `CORS_ORIGINS` | No (default `http://localhost:5173`) | Comma-separated allowed origins |
| `DB_CONNECT_TIMEOUT_SECONDS` | No (default `10`) | PostgreSQL connection timeout |
| `DB_POOL_TIMEOUT_SECONDS` | No (default `10`) | Seconds to wait for a pooled connection |
| `DB_POOL_RECYCLE_SECONDS` | No (default `300`) | Recycle idle connections before Neon drops them |
| `VITE_API_URL` | No (default `http://localhost:8000`) | Backend URL used by the frontend |

If any required variable is missing or invalid (for example, a bad `STUDENT_EMAIL_REGEX`), the backend refuses to start and lists only the variable names — never secret values.

## Setup

### 1. Backend

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Run database migrations (with `DATABASE_URL` set in `.env` or your shell):

```powershell
alembic upgrade head
```

Start the API server:

```powershell
uvicorn app.main:app --reload
```

Check health: open `http://localhost:8000/health` (returns `200` when the database responds, or `503` if it is unreachable or timed out).

### 2. Frontend

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` to verify the frontend can reach `/health`.

### 3. Tests

```powershell
cd backend
.venv\Scripts\python.exe -m pytest -v
```

Tests run against isolated temporary/in-memory SQLite databases, so no live Neon database is needed to run them.

## Notes

- **UTC storage, IST display**: All timestamp columns use timezone-aware UTC (`DateTime(timezone=True)`). The frontend will format them in IST when displaying deadlines.
- **Neon free tier wake-up**: Neon pauses idle databases and may close stale connections. The engine uses `pool_pre_ping=True`, `pool_recycle`, `pool_timeout`, and PostgreSQL `connect_timeout` so stale connections are replaced and unreachable databases fail cleanly with HTTP `503` instead of hanging.
- **Email normalization**: Emails in `users` and `login_codes` are trimmed and lowercased both in SQLAlchemy and enforced by database `CHECK` constraints.
- **Data rules**: The database enforces CGPA `0–10`, percentages `0–100`, non-negative backlogs and attempts, `drives.version >= 1`, valid reminder statuses (`pending`, `sent`, `failed`), and unique constraints on `applications(user_id, drive_id)` and `reminders(user_id, drive_id, deadline_at)`.
