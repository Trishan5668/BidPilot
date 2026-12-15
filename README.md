# BidPilot AI

BidPilot AI is a desktop-first workspace for managing client companies and, in later milestones, GeM tender intelligence and guided bid preparation. The current implementation is **Milestone 1: foundation**. It provides account authentication, company management, a real-data dashboard, a FastAPI service, and a persistent relational data model. It does not yet connect to GeM, an AI provider, object storage, or a local browser agent.

## Architecture

- `frontend/`: static-exportable Next.js, React, TypeScript, and Tailwind desktop UI.
- `src-tauri/`: Tauri desktop shell configuration.
- `backend/`: FastAPI service, SQLAlchemy models, Alembic migrations, and tests.
- PostgreSQL is the intended hosted database; SQLite is supported for local development and tests.

See [ARCHITECTURE.md](./ARCHITECTURE.md) for boundaries and security decisions.

## Prerequisites

- Node.js 20.9 or newer and npm.
- Python 3.11 or newer.
- For a packaged Tauri desktop build: Rust and the Windows WebView2 / Visual Studio C++ build prerequisites documented by Tauri.
- PostgreSQL for shared or production deployments (optional for local development).

## Installation

1. Copy `backend/.env.example` to `backend/.env` and set a unique `SECRET_KEY` (at least 32 characters). Do not commit `.env`.
2. Install backend dependencies and migrate the database:

   ```powershell
   cd backend
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   alembic upgrade head
   ```

3. Install frontend dependencies:

   ```powershell
   cd ..\frontend
   npm install
   ```

## Local development

Start the backend from `backend/`:

```powershell
uvicorn app.main:app --reload
```

Start the frontend in a second terminal from `frontend/`:

```powershell
npm run dev
```

Open the frontend at `http://localhost:3000`. The API listens at `http://localhost:8000`; its OpenAPI page is at `/docs`. Create an account in the UI and add a client company to see live dashboard counts.

## Running the local agent

The local computer agent is **not implemented** in this milestone. No GeM sign-in, portal session, browser automation, CAPTCHA/OTP handling, or bid submission is performed.

## Desktop build

After installing Rust, the Windows SDK, and the platform build prerequisites, open a Visual Studio 2022 Developer PowerShell/Command Prompt, then from `frontend/` run:

```powershell
npm run tauri:build
```

The desktop app calls the configured remote API. For local desktop development, configure its API URL and the backend CORS origin for the Tauri webview origin. Never place backend or AI-provider secrets in frontend variables.

## Testing

See [TESTING.md](./TESTING.md) for commands and current coverage. The backend tests use an isolated SQLite database; the frontend production build type-checks and statically exports the UI.

## Current scope

Milestone 1 is the only implemented milestone. Tender discovery and analysis, document upload/storage, AI integrations, eligibility, document generation, approvals, audit UI, local-agent communication, and bid participation are explicitly pending; see [IMPLEMENTATION_STATUS.md](./IMPLEMENTATION_STATUS.md).
