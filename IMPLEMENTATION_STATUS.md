# Implementation status

Last updated: 2026-12-16

## Current capability

| Area | Status | Implemented behavior and boundary |
|---|---|---|
| Company tenancy and Vault | Implemented | Company-scoped records and access checks; current/verified document facts; private storage adapters; local PDF/DOCX/XLSX extraction. |
| OCR and upload scanning | Optional integrations | Local Tesseract OCR and ClamAV scanning are configuration-gated. Production configuration requires both; the repository does not provision either daemon. |
| Tender intake and analysis | Implemented with human review | Manual tender/document intake, extraction source maps, deterministic evidence candidates, and optional Gemini analysis with explicit per-request consent and per-company monthly token budget. Gemini is the only AI provider and is disabled by default. |
| Products and eligibility | Implemented with human review | Deterministic comparisons over current verified evidence and reviewed product data; reports are decision support, not legal determinations. |
| DOCX annexure automation | Implemented; mock and fixture verified | Detects placeholders and labeled blank/populated fields in paragraphs, split runs, tables, headers, and footers; classifies field types; preserves OOXML formatting; blocks unsupported sample carryover and unconfirmed declarations. The user must map and review every field. |
| PDF workflow | Editing plus standalone merger implemented; mock/API verified | Fills existing form fields or user-positioned text; previews page dimensions and widget metadata; validates rendered output. The independent merger supports source page inspection/preview, reordering, ranges, rotation, validation, download, company authorization, and audit records. It rejects duplicate/corrupt/encrypted PDFs and warns that source signatures and interactive forms may not carry over. The merger is not yet invoked by Gemini orchestration. PNG signature overlays are not legal digital signatures. |
| Readiness and ZIP assembly | Implemented; offline integration tested | Aggregates tender extraction, mandatory source-quote traceability, configured current company document categories, saved eligibility plus current deterministic rule outcomes, and approved documents. ZIP creation verifies selected inputs and exact required-item keys; only the declared files are included. Users remain responsible for identifying the full mandatory annexure list and reviewing the output. |
| Approvals and participation | Implemented | Generated-document approval, independent participation review, human checklist, and user-attested recording of external submission. BidPilot does not submit. |
| Local browser agent | Guided preparation; mock-portal verified | Typed allowlisted actions inspect visible page content, fill exact-label fields only from explicitly approved current human-verified Vault facts, and select approved tender-associated DOCX files for exact file inputs. Uses a persistent local Chromium profile and one-time per-transfer credentials; screenshots stay local. Conflicts and security challenges stop work. Upload statuses distinguish file selection from a portal-visible success notice. No portal-specific multi-step recovery, live GeM verification, CAPTCHA/OTP/MFA interaction, declaration, signature, or final submission action exists. |

## Verification levels

### Mocked and fixture-based verification

- Backend automated tests use an isolated SQLite database and mock company evidence.
- The integration test processes the supplied searchable GeM tender PDF and `ANNEXTURE 1 TO 12.docx`, maps clearly labeled mock company data, checks source traceability and sample-identity removal, and validates the exact ZIP contents and tenant isolation.
- PDF editing, preview metadata, rendering, form values, coordinate placement, and signature authorization use generated/mock PDFs; these do not verify a live procurement portal or a legally valid signature.
- The standalone PDF merger has service/API tests for ordering, ranges, rotation, corrupt/encrypted/duplicate rejection, audit records, and tenant isolation. These use generated PDFs and do not guarantee retention of every PDF extension or interactive feature.
- DOCX tests assert formatting/structure invariants, not pixel-for-pixel screenshots. A DOCX renderer was unavailable during this work; human visual review is still required.

### Real integration verification recorded earlier

- Gemini was previously tested against the live configured Gemini service and returned schema-valid output (100 input tokens, 224 output tokens, 4 candidates). This is historical smoke-test evidence, not a current-turn or production guarantee.
- Tesseract 5.4 was previously run against all 18 pages of `T2_0001_merged (1).pdf`, extracting 21,751 characters with page confidence metadata. This is historical local OCR verification; the fixture remains OCR-disabled by default in tests.
- No paid infrastructure or provider was provisioned during this work.

### End-to-end verification

- The offline backend integration test covers the tender evidence → mock Vault evidence → annexure population → readiness → exact ZIP path.
- Mock browser form filling and file selection were tested only against a local portal. No live GeM account/session, real portal-side upload persistence, portal checkpoint/recovery, final bid submission, or legally valid signature has been end-to-end verified.
- No hosted PostgreSQL or remote deployment was exercised. A native Tauri package requires Windows SDK libraries not available in the prior build environment.
- The merger is user-operated and not yet available as a Gemini conversational tool; it does not infer document relationships or create persistent Vault evidence bundles.

## Operator configuration

- AI and OCR default off. To enable Gemini, an operator must approve data processing and cost, configure `GEMINI_API_KEY`, set `AI_ENABLED=true`, and set a positive `AI_MONTHLY_TOKEN_LIMIT`; the user separately confirms external processing per analysis request.
- To enable OCR, install Tesseract plus requested language data, then set `OCR_ENABLED=true`.
- Production settings require private S3-compatible storage, OCR, ClamAV, SMTP, HTTPS, and operator-managed secrets. No cloud storage, scanner, model, or infrastructure is provisioned automatically.
- See [ENVIRONMENT_SETUP.md](./ENVIRONMENT_SETUP.md) and [COST_CONTROL.md](./COST_CONTROL.md).

## Remaining limitations

- Requirement and document mapping is evidence-supported but not a legal review; unsupported claims must be supplied or confirmed by a human.
- The package builder uses explicitly selected files and configured company-document requirements. It cannot independently know every tender-specific mandatory annexure.
- The agent cannot recover a multi-step portal workflow or verify backend persistence from a page notice. It supports only approved DOCX file selection, not PDF/XLSX upload. Human review of every result, security control, legal action, and final submission remains required.
