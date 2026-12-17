# Testing

## Commands

Run backend checks from `backend/`:

```powershell
python -m pytest -q
python -m compileall -q app migrations tests
python -m ruff check app\automation\gem_adapters.py app\automation\upload_manager.py app\local_agent.py app\schemas\agent.py app\api\routes\bid_preparation.py app\services\bid_preparation.py app\services\gemini_orchestration.py app\api\routes\conversations.py app\schemas\conversations.py app\services\agent_runtime.py app\services\agent_tools.py app\services\chat_agent.py tests\test_browser_automation.py tests\test_agent_automation_api.py tests\test_bid_preparation.py tests\test_conversations.py
python -m ruff check app\api\routes\agent.py --ignore E501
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

Conversation tests cover company-scoped history, rename/archive/restore/delete, per-request external-processing consent, Vault attachments, and the mocked Gemini tool-call path with persisted tool activity. Persistent pause/resume/cancel and human-escalation controls still need dedicated lifecycle tests.

Gemini orchestration tests cover structured tool calls, disabled mode, timeout auditing, token usage, and explicit external-processing consent. The fixed-prompt smoke-test endpoint is mocked for success and invalid-response handling; it sends no function tools and was not called against the live provider.

Document automation tests cover the supplied Annexure 1–12 DOCX, split-run replacement, tables, headers/footers, pre-populated seller-data removal, explicit declaration confirmation, PDF form fields, coordinate placement, signature authorization, page rendering, and preview metadata exposure through CORS.

PDF merger tests cover valid and corrupt/encrypted inputs, page counts, page-range validation, ordering, rotation, interactive-field warnings, duplicate rejection, source immutability, authenticated company-scoped inspect/preview/merge endpoints, audit records, and cross-company isolation.

The offline bid-workflow integration test uses the supplied searchable GeM tender PDF and Annexure 1–12 DOCX with explicitly labeled mock company evidence. It checks exact source-quote/page traceability, current eligibility evidence, declaration review, sample seller identity removal, output opening, exact ZIP members, and cross-company rejection. It does not call Gemini, OCR, or GeM.

Local-agent tests cover visible page status/values, declaration review-only metadata, security challenge detection, typed final-submit allowlisting, acknowledgement/outcome classification, GeM URL validation, device credentials/revocation, job lifecycle, and interrupted-task recovery. Browser automation tests exercise a persistent Chromium context against a local mock portal, including exact-label inspection/fill, declaration blocking, approved DOCX selection, exact attachment-slot row read-back, draft save followed by reload and field-hash reconciliation, mismatch detection, exact final-control inspection, synthetic acknowledgement, and persistent profiles. API tests cover company-scoped fact/document transfer, package hash/source-version revalidation, exact authorization audit scope, duplicate-attempt rejection, single-use final-action preflight, and durable draft/portal reconciliation records.

There is no standalone frontend component-test runner. TypeScript validation and the production Next.js static build are run; API workflows are tested with FastAPI's in-process client and isolated SQLite database.

## Verification record

- Full backend suite: `python -m pytest` — **90 passed**, with 2 Starlette deprecation warnings (185.13 seconds).
- Changed conversation/runtime modules and the conversation test pass Ruff. `python -m compileall -q app` passed.
- The 90-test result above predates Milestone 2; the full backend suite was not rerun after the execution runtime changes.
- Frontend `npx tsc --noEmit` and `npm run build` passed. No standalone frontend component-test runner is configured.
- The full Alembic chain, including the agent execution migration, upgraded successfully and `alembic check` reported no schema drift on a temporary SQLite database. No migration was applied to a user or production database.
- Gemini was not called in this verification. Runtime configuration has `AI_ENABLED=false`, `AI_MONTHLY_TOKEN_LIMIT=0`, and a configured backend Gemini key; therefore the operator enablement/budget gate correctly prevented a live request. The non-mutating smoke endpoint can be called only after operator enablement and positive budget configuration.
- DOCX tests assert structural and formatting invariants, not rendered pixel comparison. LibreOffice was not available for automated DOCX rendering in this environment; human visual inspection remains required.

## Verification boundaries

- The integration test is offline and uses mock company facts. It is not a real tender submission or hosted-system test.
- No Gemini API request was executed in this verification. The disabled operator flag and zero token budget are explicit blockers; no inference is made from the configured key alone.
- Browser filling/upload and a synthetic mock acknowledgement are exercised only against a local mock portal. Exact-slot evidence is a newly observed attachment row inside the semantic slot, not independent GeM server-side persistence. Draft read-back reloads a mock saved form and persists value-hash reconciliation through the API; no live portal draft was reopened. Package-bound authorization and preflight are API-tested. No live GeM login/session, portal-side upload persistence, live final submission, CAPTCHA/OTP/MFA handling, DSC action, or legally valid signature was tested.
- PDF merge verification uses generated local PDFs and an isolated SQLite API test database. It does not establish preservation of every PDF vendor extension, annotation type, interactive form, bookmark, or digital signature.
- Tauri native packaging and hosted PostgreSQL were not verified in this run.

## First authorized live verification

1. **Gemini smoke test:** an operator reviews provider privacy/retention and cost, configures the backend-only key, enables `AI_ENABLED`, and sets a positive token budget. Use a disposable company, test tender, and execution; call `POST /api/v1/companies/{company_id}/tenders/{tender_id}/gemini-smoke-test` with `{"execution_id":"<execution-id>","external_ai_consent":true}`. Confirm `PASS`, model/token counts, and the audit/usage records. This request has no function tools and does not change bid data.
2. **GeM read-only inspection:** the authorized company representative registers/connects the local device and personally completes GeM login challenges. Inspect only the exact tender, buyer, page structure, form metadata, and attachment slots; do not fill fields, upload files, or save a draft in this stage.
3. **Draft verification:** proceed only with the representative's approval and a designated non-submitted draft/test opportunity. Fill approved fields, save, reload, verify exact field hashes, and confirm each attachment in its exact slot. Review the persisted reconciliation and upload records.
4. **Final review:** validate company/tender/package scope, every field/declaration/document, warnings, hashes, and portal validation. Confirm no mismatch or unresolved mandatory requirement.
5. **Submission:** never use a real bid to test submission. A company representative must explicitly authorize the exact company, tender, bid version, and package hash. If a separate authorized live submission is subsequently approved, verify the portal acknowledgement and final status; otherwise stop before submission.

Stages 2–5 have not been performed against live GeM. The current live blockers are an authorized GeM session and an operator-approved Gemini enablement/budget.
