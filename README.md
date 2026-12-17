# BidPilot AI

BidPilot is a company-isolated bid-preparation workspace that connects tender intake, source extraction, requirement review, verified Company Vault evidence, deterministic eligibility, document preparation, approvals, and guided participation. It supports human-reviewed DOCX annexure population, PDF form/coordinate editing, tender readiness checks, exact-selection ZIP packaging, and an explicitly authorized local-agent final submission path. It does not decide legal eligibility, and no live GeM submission compatibility has been verified.

## What is implemented

- Tenant-scoped companies, Company Vault, tenders, tender documents, requirement records, products, eligibility reports, generated documents, approvals, participation, and a local browser agent.
- Local PDF/DOCX/XLSX extraction. Optional local Tesseract OCR and ClamAV scanning are controlled by operator configuration.
- Optional Gemini tender analysis with schema validation, evidence-quote checking, token accounting, a per-company monthly token budget, and per-request user consent for external processing. **Gemini is the only AI provider; AI is off by default.**
- DOCX field/template analysis across paragraphs, split runs, tables, headers, and footers; semantic mapping, explicit field evidence, declaration confirmation, safe removal of sample values, and formatting-preserving replacements.
- PDF interactive field filling and coordinate-based text placement, rendered page preview and position selection, output validation, and explicitly authorized PNG signature overlays. A PNG is a visual overlay, not a cryptographic or legally valid digital signature.
- A standalone, company-authorized PDF merger with per-file page counts, page previews, drag-and-drop ordering, page ranges, page rotation, output preview/download, duplicate detection, and merge auditing. Source files are not retained; the shared merge service is available to backend workflows, but Gemini orchestration does not invoke it yet.
- Bid readiness checks aggregate source-traceable mandatory requirements, extraction state, configured current company evidence, saved eligibility, and independently approved bid documents. ZIP creation verifies selected company evidence and approved documents and contains exactly the declared file selection.
- The local agent can inspect a confirmed GeM page, fill explicitly mapped fields from current human-verified Vault facts, and select an independently approved DOCX for an exact upload field. Actions stop on conflicts, unsupported fields, or security challenges; upload results distinguish file selection from a portal-visible success notice.

## Important boundaries

- Tender intake is user-controlled; there is no live GeM import or portal API integration.
- AI is not enabled automatically. Operators must explicitly configure and approve Gemini use; each request also needs user consent. Read [COST_CONTROL.md](./COST_CONTROL.md) and [ENVIRONMENT_SETUP.md](./ENVIRONMENT_SETUP.md).
- Readiness is decision support. Requirement source matching is evidence traceability, not legal interpretation or a determination of eligibility.
- DOCX/PDF output and ZIP packages still require human visual review. Mandatory annexures must be identified and selected by a user; the application does not infer a complete legal submission list from the portal.
- PDF merging requires a human to confirm the selected files belong in one package. The merger does not determine document relationships; source signatures do not validate the new file, and interactive form fields may no longer be editable.
- Users handle login challenges and any DSC/PIN/token interaction. BidPilot can execute a final GeM action only after one explicit authorization bound to the company, tender, inspected submit control, and exact bid-package SHA-256. No live GeM compatibility or submission has been verified. Never treat a visual signature image as a valid digital signature.
- Development defaults do not provision paid services or cloud infrastructure. Production requires operator-managed private S3-compatible storage, PostgreSQL, HTTPS, SMTP, ClamAV, and OCR.

## Architecture

- `frontend/`: Next.js, React, TypeScript, and Tailwind UI; statically exportable for desktop packaging.
- `src-tauri/`: Tauri desktop shell.
- `backend/`: FastAPI service, SQLAlchemy models, Alembic migrations, and tests.
- SQLite is supported locally; PostgreSQL is the hosted target. Private local storage is for development/tests; production requires configured private S3-compatible storage.

See [ARCHITECTURE.md](./ARCHITECTURE.md) for workflow boundaries and data flow.

## Prerequisites

- Node.js 20.9+ and npm.
- Python 3.11+.
- PostgreSQL for shared/production deployment (optional locally).
- Tesseract and language data only when local OCR is enabled.
- ClamAV only when malware scanning is enabled.
- Rust, WebView2, and Windows C++ build prerequisites for a packaged Tauri build.

## Installation

1. Copy `backend/.env.example` to `backend/.env`. Replace `SECRET_KEY` with a unique random value of at least 32 characters. Keep secrets out of Git.
2. Install backend dependencies and migrate from `backend/`:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   alembic upgrade head
   ```

3. Copy `frontend/.env.example` to `frontend/.env.local`, configure `NEXT_PUBLIC_API_BASE_URL` if needed, and install frontend dependencies from `frontend/`:

   ```powershell
   npm install
   ```

See [ENVIRONMENT_SETUP.md](./ENVIRONMENT_SETUP.md) for all settings and optional integration activation.

## Local development

Start the API from `backend/`:

```powershell
uvicorn app.main:app --reload
```

Start the UI from `frontend/`:

```powershell
npm run dev
```

Open `http://localhost:3000`; the API listens at `http://localhost:8000` and OpenAPI docs are at `/docs`. Create an account and company, then use Company Vault, Tender Intelligence, Product Catalogue, Eligibility Reports, Documents & Approvals, PDF Tools → Merge PDFs, Local Agent, and Guided Participation.

## Optional Gemini analysis

An operator must review provider privacy/retention terms and cost, set a server-side `GEMINI_API_KEY`, set `AI_ENABLED=true`, and configure a positive `AI_MONTHLY_TOKEN_LIMIT`. Users must separately confirm external processing for each request. The operator can first use the explicit-consent `gemini-smoke-test` endpoint, which sends a fixed prompt without tools and validates a fixed response. No key belongs in frontend environment variables. Gemini is the only provider; no Bedrock or automatic fallback is configured. The currently checked runtime is disabled with a zero token budget, so no live request was made.

## Local browser agent

The agent connects outbound to BidPilot using a revocable device token entered at launch; the agent does not persist that token. Short-lived, single-use transfer tokens protect approved fact/document transfers and the final submission preflight. The agent stores a persistent Chromium profile and screenshots locally. It reads visible page text, non-secret field values, declarations for review only, form metadata, notices, and tables; it can fill exact-label fields from current human-verified Vault facts or upload an approved tender-associated DOCX. Existing values are not overwritten. Only `.docx` uploads are currently supported. The final review screen downloads the package and binds authorization to its SHA-256, company, tender, fresh inspected page, and exact allowlisted submit control. After authorization, the local agent can execute that control and reports `SUBMITTED_AND_VERIFIED`, `SUBMISSION_ATTEMPTED_UNVERIFIED`, `SUBMISSION_FAILED`, `WAITING_FOR_USER_AUTHENTICATION`, or `WAITING_FOR_DSC_ACTION`. Ambiguous attempts are not retried blindly. Upload notices and submission text are portal-visible evidence, not live-GeM verification. CAPTCHA/OTP/MFA and DSC/PIN/token steps stay with the user. This implementation has mock/API verification only; it is not live-GeM-verified and lacks portal-specific adapters and full multi-step recovery.

## Testing and status

See [TESTING.md](./TESTING.md) for commands, coverage, verification levels, and known limitations. See [IMPLEMENTATION_STATUS.md](./IMPLEMENTATION_STATUS.md) for current implementation and real-integration status.
