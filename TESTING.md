# Testing

## Commands

Run backend checks from `backend/`:

```powershell
python -m pytest -q
python -m compileall -q app migrations tests
python -m ruff check app/services/bid_orchestrator.py app/services/document_automation.py app/local_agent.py tests/test_bid_orchestrator.py tests/test_document_automation.py tests/test_local_agent.py
alembic upgrade head
alembic check
```

Run frontend checks from `frontend/`:

```powershell
npm run typecheck
npm run build
```

For a Tauri package, after installing platform prerequisites:

```powershell
npm run tauri:build
```

## Coverage

Backend tests cover authentication, company access control, tenant isolation, Vault upload/version/fact review, local extraction/OCR-required behavior, tender source documents and requirements, deterministic eligibility, product evidence, approvals, participation, and local-agent job/device lifecycle.

Document automation tests cover the supplied Annexure 1–12 DOCX, split-run replacement, tables, headers/footers, pre-populated seller-data removal, explicit declaration confirmation, PDF form fields, coordinate placement, signature authorization, page rendering, and preview metadata exposure through CORS.

PDF merger tests cover valid and corrupt/encrypted inputs, page counts, page-range validation, ordering, rotation, interactive-field warnings, duplicate rejection, source immutability, authenticated company-scoped inspect/preview/merge endpoints, audit records, and cross-company isolation.

The offline bid-workflow integration test uses the supplied searchable GeM tender PDF and Annexure 1–12 DOCX with explicitly labeled mock company evidence. It checks exact source-quote/page traceability, current eligibility evidence, declaration review, sample seller identity removal, output opening, exact ZIP members, and cross-company rejection. It does not call Gemini, OCR, or GeM.

Local-agent tests cover page-content status, visible form-metadata filtering, security challenge detection, typed action allowlisting, GeM URL validation, device credentials/revocation, job lifecycle, and interrupted-task recovery. Browser automation tests exercise a persistent Chromium context against a local mock portal, including exact-label inspection/fill, conflict and declaration blocking, security challenges, approved DOCX selection, visible success evidence, and one-time transfer restrictions. API tests cover company-scoped human-verified fact mapping and approved-document transfer, replay rejection, and stale-document invalidation.

There is no standalone frontend component-test runner. TypeScript validation and the production Next.js static build are run; API workflows are tested with FastAPI's in-process client and isolated SQLite database.

## Verification recorded for the PDF merger slice

- Backend: `python -m pytest -q` — **74 passed**.
- Focused PDF merger tests — **14 passed**, covering service and authenticated API behavior.
- Python: `python -m compileall -q app migrations tests` — passed.
- Targeted Ruff checks on the PDF merger route, schema, service, tests, and router registration — passed. The repository-wide Ruff run reports 95 existing findings across the backend, including legacy line-length/import-style violations; those unrelated files were not changed to avoid expanding scope.
- Frontend: `npm run typecheck` and `npm run build` — passed; build produced the static export.
- No database schema changes or additional dependencies were introduced for PDF merging. No paid integrations were called.
- DOCX tests assert structural and formatting invariants, not rendered pixel comparison. LibreOffice was not available for automated DOCX rendering in this environment; human visual inspection remains required.

## Verification boundaries

- The integration test is offline and uses mock company facts. It is not a real tender submission or hosted-system test.
- Gemini and Tesseract have historical real-integration smoke-test results documented in [IMPLEMENTATION_STATUS.md](./IMPLEMENTATION_STATUS.md); they were not called during this test run.
- Browser filling/upload was exercised only against a local mock portal. No live GeM login/session, portal upload, CAPTCHA/OTP/MFA interaction, legal declaration execution, final submission, or legally valid signature was tested or automated.
- PDF merge verification uses generated local PDFs and an isolated SQLite API test database. It does not establish preservation of every PDF vendor extension, annotation type, interactive form, bookmark, or digital signature.
- Tauri native packaging and hosted PostgreSQL were not verified in this run.
