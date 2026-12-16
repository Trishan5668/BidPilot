# BidPilot implementation status and roadmap

Updated: 2026-12-16. Status distinguishes implementation from verification; the roadmap does not imply live portal capability.

| Capability | Current status | Evidence and remaining boundary |
|---|---|---|
| Company Vault and tenant isolation | IMPLEMENTED | Company-scoped APIs, versioned private storage, current verified facts, role checks, and integration tests. Production S3 configuration remains operator-managed. |
| Tender extraction and analysis | IMPLEMENTED WITH HUMAN REVIEW | Manual tender intake, local PDF/DOCX/XLSX extraction and source maps, deterministic candidates, and optional Gemini-only analysis. Gemini is operator-disabled by default and user consent is required per external analysis request. |
| OCR and upload scanning | CONFIGURATION-GATED | Local Tesseract and ClamAV integrations exist; neither is provisioned. Production configuration requires both. Scanned material remains explicitly flagged when OCR is off or partial. |
| Eligibility and products | IMPLEMENTED WITH HUMAN REVIEW | Deterministic rules use current verified evidence; product data needs human review. Reports are not legal determinations. |
| DOCX annexure analysis/population | IMPLEMENTED — FIXTURE/MOCK VERIFIED | Parses tables, paragraphs, split runs, headers/footers, placeholders, and ordinary labeled blanks; exposes semantic keys and requirement types; blocks unconfirmed declarations and unresolved sample fields; preserves document structure/formatting. Human field mapping and visual review remain necessary. |
| PDF fill, placement, preview | IMPLEMENTED — MOCK VERIFIED | Supports AcroForm values and coordinate overlays, page preview/positioning, explicit authorized PNG placement, and rendered output validation. PNG placement is not a digital signature. |
| Standalone PDF merger | IMPLEMENTED — API/UNIT VERIFIED | Company-authorized inspect/preview/merge API and independent UI; supports ordering, page ranges, rotation, duplicate/input validation, audit, and direct download. Gemini orchestration does not call the service yet. |
| Bid readiness and ZIP | IMPLEMENTED — OFFLINE INTEGRATION VERIFIED | Aggregates source traceability, extraction state, configured current company evidence, fresh deterministic eligibility outcomes, and approved documents. Exact selected ZIP contents are validated and isolated by company. Tender-specific mandatory annexures must still be identified by a person. |
| Local browser agent | GUIDED PREPARATION — MOCK VERIFIED | Typed allowlist, persistent local browser profile, visible text/form metadata, screenshot hash/challenge status, exact-label filling from approved current verified facts, and approved tender-scoped DOCX selection with transfer-token and stale-version checks. No CAPTCHA/OTP/MFA interaction, declaration/signing/final submission, portal-specific recovery, or live GeM verification. |
| Guided participation | IMPLEMENTED | Human checklist, independent reviewer, audit history, and manual submission attestation. The API does not submit bids. |

## Verification record

- Backend automated suite after PDF-merger changes: 74 passed.
- `compileall`, targeted Ruff checks, fresh SQLite migration upgrade, and `alembic check`: passed.
- Frontend typecheck and static production build: passed.
- Mocked offline integration used `GeM-Bidding-10187380.pdf`, `ANNEXTURE 1 TO 12.docx`, clearly labeled mock company evidence, and exact ZIP member checks. It did not call an AI provider or GeM.
- Historical real integration checks: Gemini schema-valid smoke test (100 input/224 output tokens, 4 candidates); Tesseract 5.4 on the 18-page scanned fixture (21,751 characters and page confidence metadata). These were not rerun in this work unit.
- DOCX visual verification is structural, not pixel rendering; no renderer was available. Generic form filling and upload evidence were tested on a local mock portal. No live GeM workflow, portal-side upload persistence, final submission, or legally valid signature was verified.

## Remaining implementation boundary

1. Add portal-specific field mapping, screenshot preview, and safe checkpoint/recovery only when portal structures are available for testing; keep all portal security controls manual.
2. Keep human ownership of tender-specific annexure selection, company claims, declarations, signature authorization, final document review, and final submission.
3. Keep Gemini/OCR/ClamAV/storage/SMTP under operator control; no paid infrastructure or provider should be enabled automatically.
