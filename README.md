# BidPilot AI

BidPilot AI is a desktop-first workspace for managing client companies and, in later milestones, GeM tender intelligence and guided bid preparation. The current implementation includes the **Milestone 1 foundation** and the **core Milestone 2 Company Intelligence Vault**. Users can upload supported company documents, review extracted text, record source-backed facts, and manage document verification, versions, expiry, and completeness. It does not connect to GeM or an AI provider; OCR and malware scanning are not implemented.

## Architecture

- `frontend/`: static-exportable Next.js, React, TypeScript, and Tailwind desktop UI.
- `src-tauri/`: Tauri desktop shell configuration.
- `backend/`: FastAPI service, SQLAlchemy models, Alembic migrations, and tests.
- PostgreSQL is the intended hosted database; SQLite is supported for local development and tests.
- Local document storage is for development only. Production requires configured private S3-compatible storage; no cloud bucket or credentials are provisioned by this repository.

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

Open the frontend at `http://localhost:3000`. The API listens at `http://localhost:8000`; its OpenAPI page is at `/docs`. Create an account in the UI, add a client company, then use Company Vault to upload supported files and review the extracted text and evidence.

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

Tender discovery and analysis, AI-based fact extraction, OCR, malware scanning, eligibility, document generation, approvals, local-agent communication, and bid participation are pending; see [IMPLEMENTATION_STATUS.md](./IMPLEMENTATION_STATUS.md) for the current boundaries.
