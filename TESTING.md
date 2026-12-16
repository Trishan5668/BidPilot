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

Local-agent tests cover visible page status/values, declaration review-only metadata, security challenge detection, typed final-submit allowlisting, acknowledgement/outcome classification, GeM URL validation, device credentials/revocation, job lifecycle, and interrupted-task recovery. Browser automation tests exercise a persistent Chromium context against a local mock portal, including exact-label inspection/fill, declaration blocking, approved DOCX selection, portal-visible upload notices, exact final-control inspection, synthetic acknowledgement, and persistent profiles. API tests cover company-scoped fact/document transfer, package hash/source-version revalidation, exact authorization audit scope, duplicate-attempt rejection, and single-use final-action preflight.

There is no standalone frontend component-test runner. TypeScript validation and the production Next.js static build are run; API workflows are tested with FastAPI's in-process client and isolated SQLite database.

## Verification record

- Full backend suite: `python -m pytest -ra` — **75 passed**, with 3 deprecation warnings (258.37 seconds).
- Final local-agent verification: `python -m pytest tests\test_local_agent.py -q` — **7 passed**, including mismatched bid-version/package-hash rejection.
- `python -m compileall -q app migrations tests` passed. Ruff passed for the changed backend modules and tests with `E501` ignored.
- Frontend `npm run typecheck` and `npm run build` both passed. No standalone frontend component-test runner is configured.
- The package/authorization slice adds no database migration and invokes no paid integration.
- DOCX tests assert structural and formatting invariants, not rendered pixel comparison. LibreOffice was not available for automated DOCX rendering in this environment; human visual inspection remains required.

## Verification boundaries

- The integration test is offline and uses mock company facts. It is not a real tender submission or hosted-system test.
- Gemini and Tesseract have historical real-integration smoke-test results documented in [IMPLEMENTATION_STATUS.md](./IMPLEMENTATION_STATUS.md); they were not called during this test run.
- Browser filling/upload and a synthetic mock acknowledgement are exercised only against a local mock portal. Package-bound authorization and preflight are API-tested. No live GeM login/session, real portal-side upload persistence, live final submission, CAPTCHA/OTP/MFA handling, DSC action, or legally valid signature was tested.
- PDF merge verification uses generated local PDFs and an isolated SQLite API test database. It does not establish preservation of every PDF vendor extension, annotation type, interactive form, bookmark, or digital signature.
- Tauri native packaging and hosted PostgreSQL were not verified in this run.
