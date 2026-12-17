# BidPilot progress

Updated: 2026-12-16

## Implemented in this hardening pass

- DOCX analysis/population covers body paragraphs, split runs, tables, headers, footers, placeholders, and ordinary labeled blanks/populated values. Field classes and semantic keys are exposed to the UI; declaration confirmation and sample-value clearing/replacement are explicit. Replacements retain OOXML paragraph/table structure and run formatting.
- PDF editing supports interactive fields and coordinate text placement. The Document Centre previews pages, displays form metadata, maps clicks to PDF points, shows a placement overlay, requires explicit owner/admin signature-image authorization, and labels PNG signatures as visual overlays.
- Added a standalone, tenant-authorized PDF merger with drag-reorder, page ranges, per-page rotation and preview, duplicate/encryption/corruption checks, output reopen/page-count validation, explicit same-package and signature/form warnings, direct download, and audit logging. The reusable service is not yet wired to Gemini agent tool calls.
- Preview page dimensions/widget metadata are exposed to the browser through CORS. Output verification covers PDF integrity, page rendering/count, form values, text placement, and signature image position.
- Bid readiness now aggregates traceable tender-source quotes, extraction state, configured current company document categories, saved eligibility plus fresh deterministic rule outcomes, generated-document approval, and participation state.
- ZIP assembly is tenant-scoped and requires a review-ready workflow, current verified company files, approved documents, configured required categories, a declared exact file selection, unique safe filenames, and bounded size. An offline integration test exercises the supplied tender and annexure with explicitly marked mock seller data.
- Bid packages record a deterministic SHA-256 and source/version manifest; exact bytes, readiness, company/tender scope, and versions are revalidated before authorization and immediately before submission.
- The local agent captures visible values (excluding credentials), review-only declaration fields, portal tables/notices, and allowlisted final controls. The consolidated review records one audit event bound to company, tender, inspection, control, and package hash. After authorization, typed local execution clicks the exact observed control and classifies visible acknowledgement evidence; ambiguous attempts cannot be blindly retried.
- Exact-slot attachment verification requires a newly observed attachment row under the requested semantic slot; generic upload notices are insufficient. Draft save clicks the exact control, reloads the page, compares approved field hashes, and persists reconciliation results. The browser workspace blocks final review on mismatches and invalidates review after a later save/fill/upload/navigation action.
- Routine opening, inspection, verified field filling, and approved DOCX uploads no longer require repeated local prompts. Users still handle login challenges and DSC/PIN/token actions. Current portal execution remains generic, DOCX-only for local-agent uploads, and unverified against live GeM.
- Added an explicit-consent Gemini smoke endpoint with a fixed prompt and no tools. The operator must enable AI and set a positive per-company budget; the smoke check is never automatic.
- Reconciled the product documentation for Gemini-only AI, operator-controlled enablement, local OCR/ClamAV requirements, package limitations, and human-controlled portal/legal actions.

## Verification

- Backend: 87 automated tests passed with 2 Starlette deprecation warnings; Python compilation passed.
- Targeted Ruff checks passed; `E501` was ignored only for the existing agent route's prior overlength lines.
- SQLite migration upgrade and `alembic check` passed with no schema drift.
- Frontend typecheck and production static build passed.
- The offline integration test opens the actual generated DOCX and PDF files and asserts the exact ZIP member list and company boundary.
- Package hash/source validation, scoped final authorization, duplicate-attempt rejection, and single-use preflight are covered by isolated SQLite API tests. Local submission-result classification and mock final-control behavior have focused tests.

## Verification distinctions

- Mocked/fixture verification: DOCX, PDF, agent metadata, readiness/package, and company-isolation tests; mock seller evidence is clearly identified.
- No live Gemini API request was executed in the current verification. The local runtime has a configured backend key, `AI_ENABLED=false`, and `AI_MONTHLY_TOKEN_LIMIT=0`; the smoke endpoint was tested with mocked responses only.
- Historical local OCR evidence: Tesseract 5.4 processed the 18-page scanned fixture (21,751 characters, page confidence metadata); this was not rerun in the current verification.
- End-to-end: local mock browser form filling/upload, exact-slot row detection, draft reload/read-back, and synthetic submit acknowledgement are tested; authorization/preflight lifecycle is API-tested. No real GeM account/page session, server-side upload persistence, final submission, or legally valid signature was verified.
- DOCX pixel rendering was not available; the tests check structural/formatting invariants and still require human visual review.

## Remaining work

- Portal-specific field adapters, robust multi-step checkpoint/recovery, and live GeM compatibility remain unimplemented. Current form fill/upload support is generic and exact-label based; it does not prove live portal compatibility or server-side upload persistence.
- Tender-specific mandatory annexure sets are not inferred automatically. A human must identify them and review exact ZIP contents.
- Continue surfacing tender-specific annexure gaps, verified claim sources, declarations, signature authorization, and complete final review. Users handle CAPTCHA/OTP/MFA and DSC/PIN/token actions; no live submission claim is made until an authorized GeM session verifies it.
- Tesseract, ClamAV, S3, SMTP, and Gemini remain operator-managed, configuration-gated integrations; no infrastructure or paid services were provisioned.
