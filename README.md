# BidPilot AI

BidPilot AI is a desktop-first workspace for managing client companies, company evidence, tender intelligence, bid-document drafts, and human-led participation. The implementation covers the **Milestone 1 foundation** through **Milestone 7 Guided Participation**. Users can manage products with linked company evidence, configure deterministic tender requirement rules, compare current reviewed evidence, generate source-grounded DOCX drafts, request independent approvals, and coordinate human-controlled bid preparation. Tender intake remains manual; the app does not connect to an AI provider or perform portal actions. OCR and malware scanning are not implemented.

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

Open the frontend at `http://localhost:3000`. The API listens at `http://localhost:8000`; its OpenAPI page is at `/docs`. Create an account in the UI, add a client company, then use Company Team, Company Vault, Tender Intelligence, Product Catalogue, Eligibility Reports, Documents & Approvals, Local Agent, and Guided Participation.

## Running the local agent

The optional local agent can connect outbound over WSS and open an HTTPS `gem.gov.in` source URL only after a person confirms locally. From `backend/`, run `python -m app.local_agent` in the configured Python environment, then enter the service WebSocket URL and one-time device token. The agent does not read page content, use portal credentials or cookies, fill forms, handle CAPTCHA/OTP, or submit bids. Never treat its narrow source-opening action as a live GeM integration.

## Desktop build

After installing Rust, the Windows SDK, and the platform build prerequisites, open a Visual Studio 2022 Developer PowerShell/Command Prompt, then from `frontend/` run:

```powershell
npm run tauri:build
```

The desktop app calls the configured remote API. For local desktop development, configure its API URL and the backend CORS origin for the Tauri webview origin. Never place backend or AI-provider secrets in frontend variables.

## Testing

See [TESTING.md](./TESTING.md) for commands and current coverage. The backend tests use an isolated SQLite database; the frontend production build type-checks and statically exports the UI.

## Current scope

Live GeM import, AI-based analysis, OCR, and malware scanning are not implemented. Document approval and participation readiness are internal workflow checkpoints, not legal determinations; final portal entry, declarations, payment, submission, and confirmation remain human actions. See [IMPLEMENTATION_STATUS.md](./IMPLEMENTATION_STATUS.md) for current boundaries and deployment requirements.
