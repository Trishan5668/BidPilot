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
| Readiness and ZIP assembly | Implemented; offline integration tested | Aggregates tender extraction, mandatory source-quote traceability, configured current company document categories, saved eligibility plus current deterministic rule outcomes, and approved documents. ZIP creation verifies selected inputs, source hashes/versions, exact required-item keys, and records a deterministic package hash and manifest; authorization revalidates the snapshot. Users remain responsible for identifying any tender-specific mandatory annexures not represented in readiness. |
| Gemini orchestration and bid preparation | Implemented; API/unit mock verified | Typed Gemini function declarations and allowlisted real-tool dispatcher are wired to requirement reconciliation, technical bid generation, and deterministic commercial bid calculation. An explicit-consent operator smoke endpoint sends a fixed prompt without tools and validates a fixed response. Tests cover structured tool calls, disabled mode, smoke success/failure, timeouts, failure auditing, and usage accounting. No live Gemini request or function-calling was verified. Current runtime has a configured backend key, `AI_ENABLED=false`, and `AI_MONTHLY_TOKEN_LIMIT=0`; no request was attempted. |
| Tender requirement and commercial/technical models | Implemented; API/unit verified | Requirement registry fields persist category, title, clause, format, signatory, template, source evidence and completion status. Technical bid records map requirements to evidence; commercial bid records use Decimal arithmetic, approval gates and deterministic SHA-256 hashes. |
| Approvals and participation | Implemented | Generated-document approval, independent participation review, human checklist, and user-attested external submission remain available. A separate local-agent workflow can execute a final action only after the explicit package-bound authorization described below. |
| Local browser agent | Preparation plus authorized-submit slice; mock/API verified | Typed allowlisted actions inspect visible text, non-secret field values, review-only declarations, tables, notices, and exact final controls; fill exact-label fields from current human-verified Vault facts; and upload approved tender-associated DOCX files. Upload verification requires a newly observed attachment row inside the exact semantic slot; generic notices do not qualify. A draft action clicks the exact `Save Draft` control, reloads the page, compares approved field hashes, and persists reconciliation results; a later inspection is still required for final submission authorization. A consolidated review binds an immutable audit event to company, tender, inspection, control, and package SHA-256. A single-use preflight revalidates sources before the local agent clicks; visible outcomes distinguish verified submission, attempted-unverified, failed, authentication wait, and DSC wait. Ambiguous attempts are not retried. CAPTCHA/OTP/MFA and DSC/PIN/token interactions remain with the user. No live GeM verification, portal-specific adapter coverage, general multi-step recovery, or non-DOCX local-agent upload support exists. |
| Persistent bid execution | Implemented; API/unit verified | BidExecution database state machine provides persisted stages, checkpoints, valid-transition enforcement, pause/resume/cancel/retry, tenant scoping, and audit events. A React workspace panel exposes the real execution state and controls. Full tender-stage orchestration and live browser recovery remain separate. |
| GeM browser adapters and upload validation | Implemented; mock verified | Modular tender discovery and section inspection; exact Save Draft click followed by page reload and approved field-hash reconciliation; plus PDF/DOCX/DOC/XLS/XLSX/JPG/PNG/ZIP signature, MIME, size, archive-integrity, and traversal validation. Local-agent upload remains DOCX-only. Slot-specific live acceptance and server-confirmed persistence remain unverified. |

## Verification levels

### Mocked and fixture-based verification

- Backend automated tests use an isolated SQLite database and mock company evidence. The latest full suite completed with 87 passing tests and 2 Starlette deprecation warnings.
- The integration test processes the supplied searchable GeM tender PDF and `ANNEXTURE 1 TO 12.docx`, maps clearly labeled mock company data, checks source traceability and sample-identity removal, and validates the exact ZIP contents and tenant isolation.
- PDF editing, preview metadata, rendering, form values, coordinate placement, and signature authorization use generated/mock PDFs; these do not verify a live procurement portal or a legally valid signature.
- The standalone PDF merger has service/API tests for ordering, ranges, rotation, corrupt/encrypted/duplicate rejection, audit records, and tenant isolation. These use generated PDFs and do not guarantee retention of every PDF extension or interactive feature.
- Package authorization, duplicate-attempt rejection, hash/source revalidation, and the single-use final-action preflight are covered by isolated SQLite API tests. Submission acknowledgement classification and the allowlisted mock submit control are component-tested against a local portal fixture; the complete local-agent-to-GeM workflow is not live verified.
- DOCX tests assert formatting/structure invariants, not pixel-for-pixel screenshots. A DOCX renderer was unavailable during this work; human visual review is still required.

### Live and local integration evidence

- No live Gemini request was performed in this verification. Runtime configuration has a backend key, `AI_ENABLED=false`, and `AI_MONTHLY_TOKEN_LIMIT=0`; a live call remains blocked until an operator explicitly enables AI and approves a positive budget.
- The fixed-prompt smoke-test route has mock verification for success, response validation, usage/audit logging, and disabled-mode refusal. It sends no function tools and makes no bid changes.
- Tesseract 5.4 was previously run against all 18 pages of `T2_0001_merged (1).pdf`, extracting 21,751 characters with page confidence metadata. This is historical local OCR verification; the fixture remains OCR-disabled by default in tests.
- No paid infrastructure or provider was provisioned during this work.

### End-to-end verification

- The offline backend integration test covers the tender evidence → mock Vault evidence → annexure population → readiness → exact ZIP path.
- Mock browser form filling, exact-slot attachment row detection, draft save/reload/read-back, exact submit-control inspection, and a synthetic acknowledgement were tested against a local portal. API tests persist matching and mismatched field reconciliations. Package-bound authorization and preflight were API tested. These results do not prove GeM server-side persistence. No live GeM account/session, actual portal-side upload persistence, live final submission, portal checkpoint/recovery, or legally valid signature has been end-to-end verified.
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
- The agent cannot establish server-side persistence solely from portal-visible DOM read-back. The draft save/reload behavior is mock-tested only. The local agent supports approved DOCX upload, not PDF/XLSX upload. Final submission compatibility is unverified on live GeM; CAPTCHA/OTP/MFA and DSC/PIN/token actions remain user-operated. Tender-specific adapters, interruption recovery, conversational orchestration, and comprehensive live pricing/field validation remain unimplemented.
