# Implementation status

Last updated: 2026-12-16

## Repository assessment

- The repository was a clean starter containing only `README.md`, `LICENSE`, and Git metadata; there was no application code, dependency manifest, test suite, or environment configuration to preserve.
- Git is on `main`, tracking `origin/main`. The current checkout had no uncommitted changes at the start of this work.
- No application secrets or environment files were present in the inspected repository.
- Runtime tools available in the environment: Python 3.12.3, Node.js 24.15.0, npm 12.2.0, and Cargo.
- No live infrastructure, paid services, external model APIs, procurement portal, or browser automation were contacted.

## Milestones

| Milestone | Status | Notes |
|---|---|---|
| 0 — Repository audit | Complete | Clean starter confirmed; baseline plan and implementation status recorded. |
| 1 — Foundation | Backend and web verified; native build blocked | Next.js/Tauri shell, FastAPI service, Argon2 password hashing, rotating refresh cookie, company membership roles, company CRUD/archive, dashboard summary, SQLAlchemy entity foundation, Alembic migration, and focused tests. The Tauri release build requires Windows SDK libraries (`kernel32.lib`) that are not installed in the current environment. |
| 2 — Company Vault | Core implemented and verified; operational integrations remain | Tenant-scoped document APIs and UI, private local/S3-compatible storage adapters, file validation, PDF/DOCX/XLSX extraction, OCR-required signaling, source/version-linked facts, human review/revisions, expiry, duplicate detection, archive, configurable requirements, and completeness. OCR, AI extraction, malware scanning, cloud provisioning, and backups are not implemented. |
| 3 — Tender Intelligence | Core implemented; live integrations remain | Company-scoped manual tender register, private tender documents and text extraction, source-linked requirements, bounded keyword candidates for human review, and corrigendum history with revised closing dates. No live GeM import, AI analysis, or external source verification. |
| 4 — Eligibility and Products | Core implemented and verified; human review required | Tenant-scoped product catalogue and evidence links, reviewer-gated product specifications, structured deterministic rules, source-backed evaluations, product comparisons, and saved readiness reports. Reports are not legal determinations or final bid decisions. |
| 5 — Document Generation | Implemented | Deterministic DOCX drafts from current human-verified Vault evidence, version history, downloads, and independent internal approvals. No AI drafting or legal-signoff automation. |
| 6 — Local Agent | Implemented with a narrow allowlist | One-time device credentials, revocation, secure WebSocket jobs, checkpoints, reconnect recovery, and user-confirmed opening of HTTPS GeM source URLs only. No page reading, form interaction, or submission. |
| 7 — Guided Participation | Implemented | Evidence-linked preparation, human checklist, independent reviewer, audit history, withdrawal, and manual recording of an externally completed submission. |

## Implemented foundation

- Public account registration and login with per-IP rate limits.
- Short-lived signed access tokens in frontend memory; opaque refresh tokens stored hashed, set as HttpOnly cookies, and rotated.
- Database-backed user sessions and immediate logout revocation.
- Company create/list/read/update/archive with tenant membership filtering, role checks, owner membership on creation, and audit records.
- Dashboard counts are sourced from persisted company, document, approval, and participation records. Metrics not yet implemented are explicitly returned and shown as unavailable rather than fabricated zeroes.
- SQLAlchemy tables for the planned users, company memberships/documents/facts/products, tenders/requirements/eligibility, generated documents, automation/approvals/participations, audit events, agent devices/sessions, and AI configuration/usage.
- Local SQLite configuration and a PostgreSQL-compatible migration path.
- Static-exportable Next.js UI and minimal Tauri v2 packaging configuration.
- Company Vault with authenticated document upload, extraction inspection, version downloads, document review/archive, source-backed fact entry and review history, expiry display, requirement management, and completeness reporting.
- Private local development storage and an S3-compatible production adapter; production configuration refuses the local backend.
- Content/extension validation, bounded file and OOXML checks, PDF/DOCX/XLSX text extraction with source locations, duplicate detection, and explicit OCR-required statuses for images/scanned pages.
- Alembic migrations for vault metadata and fact source-version traceability. Facts are never marked human-verified automatically, and uploading a new version resets prior human verification.
- Tenant-scoped Tender Intelligence API and UI for manual tender intake, official source links, private document uploads/extraction, source-backed requirements, deterministic keyword candidates, and corrigendum history.
- Corrigendum entries retain their reference and optional source document; a manually entered revised closing date updates the current tender deadline while preserving the previous date in the amendment record.
- Tenant-scoped product catalogue with bounded JSON specifications, company Vault source links, human review status, audit records, and review invalidation when specifications or source links change.
- Tender requirements support mandatory/optional flags and validated rules over verified company facts, verified document categories, and reviewed product specifications. Eligibility evaluations use deterministic comparisons, retain evidence and product comparison details in timestamped reports, and explicitly require human judgment.
- Alembic migration for product review metadata, unique product source links, requirement rules, and eligibility report authorship. It refuses to guess authorship for pre-existing eligibility reports.
- Company owners can add or remove existing registered members; owner/admin role boundaries protect company administration. Invitations for unregistered people are not implemented.
- Document drafts use only current human-verified facts and company documents, carry draft/review warnings, retain immutable versions, and require a different authorized member to approve. The renderer is deterministic and does not call an AI provider.
- The local agent uses one-time device tokens stored server-side as hashes, device revocation, company-scoped queued jobs, secure WebSocket authentication, task checkpoints, completion/failure reporting, and interrupted-job recovery. Its only allowed task is to open an HTTPS `gem.gov.in` source URL after interactive local confirmation.
- Guided participation links a tender, a non-`NOT_READY` eligibility report, and an independently approved document. All checklist assertions are human-entered; a different owner/admin reviews readiness; final submission is only recorded after a user's attestation and reference entry.
- Participation status transitions and review actions have tenant-scoped event history and audit entries. Dashboard summary now reports pending internal approvals and participation record counts.

## Security observations and known gaps

- Do not deploy until the service is behind HTTPS, a strong unique `SECRET_KEY` is configured, PostgreSQL and backups are configured, and the production CORS origins are reviewed.
- Open self-service registration is currently enabled; a production tenant may require invitations or an owner-controlled registration policy.
- Refresh cookies in production use `SameSite=None; Secure`; exact CORS origins and the required `X-Requested-With` header are configured to constrain cross-origin use.
- Company owners can add/remove already-registered members, but invitations and account provisioning for unregistered team members are not implemented.
- OCR and malware scanning are not implemented. AI-based fact extraction is not connected; users enter facts manually and review them explicitly.
- No S3 bucket or credentials are provisioned. Production operators must configure a private bucket, least-privilege access, encryption, backups, and recovery procedures.
- Database-level row-level security is not configured; tenant isolation is currently enforced by the API query and membership layer.
- Tender metadata, source URLs, and corrigenda are user-entered and are not independently verified. Keyword matches are only source-backed review candidates, not eligibility decisions or legal advice; no live GeM connection or AI provider is used.
- Eligibility reports only evaluate configured deterministic rules and currently valid, human-reviewed evidence. Missing, stale, disputed, or incomparable evidence remains unknown; reports are decision support, not legal advice or confirmation that a bid is eligible.
- The tender migration refuses to attach pre-existing unscoped tender rows to a tenant automatically; resolve any such legacy records before applying it.
- Device credentials can be revoked, and the WebSocket channel is authenticated; device credential rotation and broader audit coverage remain future work. AI budget controls remain unimplemented because no AI provider is called.
- The local agent deliberately does not automate the GeM site. It can only open a verified official-source URL after a person confirms locally; users must perform every portal action themselves.

## Validation and blockers

- Full backend test suite: **27 passed**; Python compilation passed.
- Full migration upgrade, downgrade to the prior head, re-upgrade, and `alembic check` passed against a temporary SQLite database.
- Frontend TypeScript check and static production build passed.
- `npm audit`: **0 vulnerabilities**.
- Tauri configuration inspection passed, but native Rust compilation cannot complete until the Windows SDK libraries are installed in the build environment.

## Directive capability status (2026-12-16 checkout review)

| Capability | Status | Evidence / blocker |
|---|---|---|
| Gemini tender analysis | IMPLEMENTED — NOT VERIFIED | Server-side structured Gemini call, bounded retry, evidence quote validation and token reservation exist. Backend test regression fixed; real provider call not run because no key was checked/configured. |
| OCR and merged PDF handling | IMPLEMENTED — NOT VERIFIED | Tesseract subprocess path and scanned-page `OCR_REQUIRED` handling exist. OCR is disabled by default and Tesseract is unavailable on PATH; confidence scores and page segmentation are missing. |
| Tender requirement analysis | IMPLEMENTED — NOT VERIFIED | Manual intake, keyword candidates, evidence traceability and optional AI analysis exist. No verified Haldia source mapping or complete multi-document conflict analysis yet. |
| Annexure automation | NOT STARTED | Reference structures are covered by `backend/tests/test_reference_fixtures.py`; no reusable field mapping, filling, preview or format-preserving generation exists. |
| PDF editing and signature placement | NOT STARTED | Current PDF support extracts text; no edit/preview/signature approval workflow. |
| Bid package generation and validation | NOT STARTED | Evidence-grounded DOCX drafts exist; no assembled multi-format bid package or full readiness validator. |
| Playwright local browser agent | NOT STARTED | Current agent can only open a user-confirmed official GeM URL. No page reading, form filling or upload verification. |
| Live GeM integration | BLOCKED BY EXTERNAL DEPENDENCY | No verified supported GeM API/source integration or portal session. Keep manual import and human-controlled final submission until a permitted interface is verified. |

## Next actions

1. Configure and verify a private S3-compatible bucket and operational policies before production deployment.
2. Obtain explicit product/security approval before adding live GeM import, OCR, malware scanning, or provider-backed analysis; retain explicit human review and final-submission controls.
3. Install the Windows 10/11 SDK C++ libraries, then rerun `npm run tauri:build -- --no-bundle` from `frontend/` in a Visual Studio developer shell.

## User action required

- For local API use, create `backend/.env` from `.env.example` and replace the placeholder `SECRET_KEY` with a unique random value.
- To verify/package Tauri on this machine, install the missing Windows SDK C++ libraries, then rebuild from a Visual Studio Developer shell.
- Local development needs no cloud provider, paid service, GeM account, or live portal action. Production S3 configuration is an operator action; no cloud resource or credential is created here.
