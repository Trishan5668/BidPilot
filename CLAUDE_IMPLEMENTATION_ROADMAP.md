# BidPilot implementation status and roadmap

Updated: 2026-12-17. Status distinguishes implementation from verification; the roadmap does not imply live portal capability.

| Capability | Current status | Evidence and remaining boundary |
|---|---|---|
| Company Vault and tenant isolation | IMPLEMENTED | Company-scoped APIs, versioned private storage, current verified facts, role checks, and integration tests. Production S3 configuration remains operator-managed. |
| Tender extraction and analysis | IMPLEMENTED WITH HUMAN REVIEW | Manual tender intake, local PDF/DOCX/XLSX extraction and source maps, deterministic candidates, and optional Gemini-only analysis. Gemini is operator-disabled by default and user consent is required per external analysis request. |
| OCR and upload scanning | CONFIGURATION-GATED | Local Tesseract and ClamAV integrations exist; neither is provisioned. Production configuration requires both. Scanned material remains explicitly flagged when OCR is off or partial. |
| Eligibility and products | IMPLEMENTED WITH HUMAN REVIEW | Deterministic rules use current verified evidence; product data needs human review. Reports are not legal determinations. |
| DOCX annexure analysis/population | IMPLEMENTED — FIXTURE/MOCK VERIFIED | Parses tables, paragraphs, split runs, headers/footers, placeholders, and ordinary labeled blanks; exposes semantic keys and requirement types; blocks unconfirmed declarations and unresolved sample fields; preserves document structure/formatting. Human field mapping and visual review remain necessary. |
| PDF fill, placement, preview | IMPLEMENTED — MOCK VERIFIED | Supports AcroForm values and coordinate overlays, page preview/positioning, explicit authorized PNG placement, and rendered output validation. PNG placement is not a digital signature. |
| Standalone PDF merger | IMPLEMENTED — API/UNIT VERIFIED | Company-authorized inspect/preview/merge API and independent UI; supports ordering, page ranges, rotation, duplicate/input validation, audit, and direct download. Gemini orchestration does not call the service yet. |
| Bid readiness and ZIP | IMPLEMENTED — OFFLINE INTEGRATION VERIFIED | Aggregates source traceability, extraction state, configured current company evidence, fresh deterministic eligibility outcomes, and approved documents. Deterministic ZIP bytes have a source/version manifest and hash; package and sources are revalidated at authorization/preflight. Tender-specific mandatory annexures may still be unrepresented. |
| Local browser agent | PREPARATION + AUTHORIZED-SUBMIT SLICE — MOCK/API VERIFIED | Typed allowlist, persistent local browser, visible text and non-secret values, review-only declaration fields, exact-label verified-fact filling, approved tender DOCX upload, consolidated company/tender/hash-bound final authorization, and single-use final-action preflight. Mock acknowledgement classification is tested. Security challenges and DSC/PIN/token remain user-operated; no live GeM verification, portal adapters, or robust multi-step recovery. |
| Persistent bid execution | IMPLEMENTED — API/UNIT VERIFIED | Database state machine, valid transitions, persisted checkpoints, pause/resume/cancel/retry, tenant isolation, audit events, and workspace controls. Full browser recovery and stage orchestration remain separate. |
| GeM adapters and upload validation | IMPLEMENTED — MOCK VERIFIED | Modular tender/section/draft adapters and multi-format signature, MIME, size, ZIP integrity, and traversal validation. Live slot acceptance remains unverified. |
| Guided participation | IMPLEMENTED | Human checklist, independent reviewer, audit history, and manual submission attestation remain available alongside the separate authorized local-agent submit path. |

## Verification record

- Backend automated suite: 80 passed, with 3 FastAPI/Starlette deprecation warnings.
- `compileall`, targeted Ruff checks, fresh SQLite migration upgrade, and `alembic check`: passed.
- Frontend typecheck and static production build: passed.
- Mocked offline integration used `GeM-Bidding-10187380.pdf`, `ANNEXTURE 1 TO 12.docx`, clearly labeled mock company evidence, and exact ZIP member checks. It did not call an AI provider or GeM.
- Mock browser/API tests verify package revalidation, authorization audit scope, duplicate-attempt prevention, one-time preflight, and synthetic acknowledgement statuses. They do not prove a live GeM submission.
- Historical real integration checks: Gemini schema-valid smoke test (100 input/224 output tokens, 4 candidates); Tesseract 5.4 on the 18-page scanned fixture (21,751 characters and page confidence metadata). These were not rerun in this work unit.
- DOCX visual verification is structural, not pixel rendering; no renderer was available. Generic form filling and upload evidence were tested on a local mock portal. No live GeM workflow, portal-side upload persistence, final submission, or legally valid signature was verified.

## Remaining implementation boundary

1. Add portal-specific field mapping and safe checkpoint/recovery only when representative portal structures are available for testing; never bypass CAPTCHA/OTP/MFA or DSC.
2. Expand the consolidated final review to cover any tender-specific annexures and pricing fields not represented by current readiness/visible-form metadata; verify only in an authorized live GeM session.
3. Keep Gemini/OCR/ClamAV/storage/SMTP under operator control; no paid infrastructure or provider should be enabled automatically.
