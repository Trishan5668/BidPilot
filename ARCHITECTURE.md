# Architecture

## Current implementation boundary

The existing application includes the chat workspace, Company Intelligence Vault, company-scoped tender intake and extraction, product catalogue, eligibility rules, DOCX/PDF automation, approvals, visible local browser, and guided participation. The requested Milestone 4 work connects tender/document intelligence, source-backed generation and validation, commercial previews, readiness, and existing package assembly to Gemini's tool loop. Legal declarations remain human-controlled. The local agent's final-submission path requires explicit package-bound human authorization and has mock/API verification only.

## Components and data flow

```text
Next.js / React UI (static export; development browser or Tauri WebView)
       | HTTPS REST + short-lived bearer access token
       | HttpOnly refresh cookie (rotated by the API)
       v
FastAPI API (backend/app)
       | SQLAlchemy / Alembic
       v
PostgreSQL (hosted) or SQLite (local development and tests)
       |
       +--> private S3-compatible object store (production)
       +--> private local filesystem (development/tests only)

User-controlled local agent -- outbound authenticated WSS --> FastAPI task channel
```

- `frontend/src/app/` contains the user interface. The Next.js app is statically exported for packaging; browser development uses the same UI.
- `frontend/src-tauri/` is a minimal Tauri v2 shell. The UI has no native filesystem or shell privileges.
- The static Next.js export contains inline framework bootstrap scripts, so the shell CSP permits inline scripts. Keep the bundle static, avoid injecting untrusted HTML, and revisit this tradeoff if the frontend adopts a nonce-capable server-rendered deployment.
- `backend/app/api/` contains the API routes and authentication/authorization dependencies.
- `backend/app/db/models.py` defines normalized foundation entities. Each client-owned row includes a `company_id`; API reads and writes must also enforce a membership check.
- Alembic migrations manage schema changes. The application does not create or alter production tables at startup.

## Authentication and authorization

Passwords are hashed with Argon2id through `pwdlib`. Access tokens are short-lived signed tokens held in browser memory. Refresh tokens are opaque, stored only as SHA-256 hashes in the database, transported in an HttpOnly cookie, and rotated on refresh. Session records are checked on every authenticated request, so logout/revocation takes effect immediately. Authentication routes are rate-limited.

Company membership roles are `owner`, `admin`, `editor`, and `viewer`. The company API filters by the authenticated user's membership; inaccessible company identifiers return not-found responses to avoid disclosing another tenant's existence. Company edits require owner/admin membership; archival is owner-only and preserves records.

Production deployment must terminate HTTPS at the hosting edge, use a unique secret key, set exact allowed frontend origins, and use a managed PostgreSQL database. The example local configuration is not production-ready.

## Company Intelligence Vault

Vault routes verify company membership for each operation and restrict writes to owner/admin/editor roles. Uploads are size-limited, filename-sanitized, content-checked, and extracted locally for PDF, DOCX, and XLSX. Optional Tesseract OCR and ClamAV scanning are controlled by operator settings; both are required by production configuration, but neither service is provisioned by this repository. When OCR is disabled, scanned pages and images are explicitly marked as needing OCR. Facts remain unverified until explicitly reviewed, and a document version change invalidates prior human verification. Revisions retain source-version references.

Development/tests use atomic writes to a private local directory. Production configuration rejects local storage and requires an S3-compatible bucket and explicit credentials. Keep the bucket private and configure its access policy, encryption, lifecycle, backups, and recovery outside this application; no bucket, credentials, scanning service, or backup system is provisioned here. The service does not provide malware scanning or signed URLs.

SQLite is intended only for local development and tests. PostgreSQL is the shared/hosted target. Alembic migrations manage document, extraction, version, fact revision, and requirement tables.

## Tender intelligence

Tender intake is user-entered and tenant-scoped; the backend API does not fetch tender URLs or integrate with a GeM API. The user-controlled local browser agent can navigate official GeM pages after login. Tender files use the private storage adapter and the existing PDF, DOCX, and XLSX extraction pipeline with source locators. The preliminary analysis is a bounded local keyword scan that returns exact evidence fragments as unverified candidates; users must explicitly record a requirement after reviewing its source. Optional Gemini analysis is operator-disabled by default and requires separate user consent to external processing. Candidate quotations are checked against the selected tender document before they can be used as evidence; AI output remains a review aid, not a legal determination.

Corrigenda are recorded with their source reference and optional linked tender document. If an amendment supplies a revised closing date, that date becomes the tender's current closing date while the amendment remains in history. No portal polling or automatic source verification is performed.

## Eligibility and products

Products are company-scoped and store bounded JSON specifications. Company Vault documents can be linked as product sources; a reviewer must explicitly verify product data, and editing specifications or changing source links invalidates that review. Product verification requires at least one current, verified company document.

Tender requirements can be marked mandatory or optional and configured with deterministic rules for human-verified company facts, current verified document categories, or human-reviewed product specifications. Comparisons support explicit operators and dot-separated value paths. Evaluations use only current evidence, preserve source identifiers and product comparisons in timestamped reports, and leave missing or incomparable evidence unknown. Reports are not legal eligibility decisions, bid approvals, or submissions; a human must verify tender interpretation and the final bid.

The rules run locally in the API without AI or external portal calls. The schema migration refuses to invent authorship for existing eligibility reports and rejects duplicate product-source links before enforcing uniqueness.

## Document automation and approvals

The API renders a deterministic DOCX from user-authored sections and current human-verified Vault facts or documents. Drafts are visibly marked for human review, their source snapshot and file hash are retained in immutable version records, and downloads are tenant-scoped. Internal approval requires an authorized member other than the requester; it is an internal workflow decision, not a legal determination.

Template automation recognizes placeholders and labeled blank/populated fields across body paragraphs, split runs, tables, headers, and footers. Semantic keys and mandatory/conditional/optional/declaration classifications support human mapping. Replacements edit text nodes instead of rebuilding paragraphs, retaining the existing OOXML formatting and structure. Populated sample fields must be replaced with explicitly sourced values or explicitly cleared; sample-value removal also scrubs matching repeated text. Declarations require individual owner/admin confirmation and are never inferred from field presence.

PDF automation fills existing form widgets or accepts page-coordinate text placements. Preview output includes page dimensions and widget metadata for the UI's positioning overlay. The API validates field values, page count, text/field placement, signature image location, output integrity, and rendered pages. A PNG signature is only a human-authorized visual overlay—not a cryptographic or legally valid digital signature.

The standalone PDF merger exposes company-scoped `POST /companies/{company_id}/pdf-tools/inspect`, `/preview`, and `/merge` endpoints. It accepts bounded request-scoped uploads, inspects source pages and form widgets, renders page previews, applies validated page ranges and rotations, and creates a new PDF for direct download. It rejects encrypted/corrupt/duplicate inputs, checks the generated file can be reopened with the expected page count, and writes a company-scoped audit record. The original source documents are not modified or retained by this utility. A human must confirm that the selected sources belong together and acknowledge that source signatures and interactive field behavior may not carry over. The same `merge_pdf_documents` service can be called by backend workflows; no Gemini or conversational-agent tool invokes it yet.

The bid-readiness endpoint combines extraction state, requirement source traceability, configured company document categories, the latest saved eligibility result, approved document state, and participation status. ZIP creation requires a review-ready workflow, current verified company files, approved generated files, all configured required company document categories, and an exact user-declared set of ZIP items. It records a deterministic package SHA-256 and source/version manifest; authorization and local-agent preflight revalidate tender/readiness state, source versions, stored bytes, and exact ZIP contents. The service does not infer every tender-specific mandatory annexure.

## Conversations and chat tools

The primary screen is a persistent company-scoped conversation workspace. Conversation and message rows are company-keyed, access is checked against current membership for every route, and uploaded attachments reference documents already stored in that company's private Vault. Users can search, rename, archive/restore, and delete conversations. Sending a message creates a persistent `AgentExecution` and returns `202 Accepted`; a FastAPI background task runs the agent while the client polls the execution and its ordered event log. The database stores plan steps, checkpointed Gemini contents and pending function calls, token usage, status, errors, and human questions. One active execution is allowed per conversation.

The Gemini chat loop uses native function calling through a schema-validated tool registry. Evidence tools search company facts and document metadata, read extracted company documents, search saved tenders, inspect tender records, and read extracted tender documents. A separate per-message consent can register one additional read-only tool for safe observations from the shared browser. Agent-state tools let Gemini create and revise a dynamic plan, save a checkpoint note, and pause for a user answer. Evidence tools are read-only; plan and checkpoint tools only change agent state. Every record lookup is company-scoped. Tool calls are bounded by round, call, duration, input, output, and shared monthly-token limits. Tender and company source text is untrusted evidence in the model instruction. Each request requires explicit consent to send its message, selected files, and conversation context to Google Gemini. Users can pause, resume, cancel, or retry executions; a queued or running task with no update for 120 seconds is marked interrupted and can be resumed from its last checkpoint. The FastAPI background task is process-local rather than a distributed queue, so a process restart requires a user to reopen the task and resume it. Chat cannot change business records, generate documents, research the web, or perform GeM actions.

## Shared visible browser

The Local Agent runs Playwright against a visible Chromium window backed by its persistent local profile. Chat queues tender-open and page-inspection jobs to that same agent session; it does not launch another browser. The profile preserves browser cookies and local storage across agent restarts. A user signs in and handles OTP, CAPTCHA, DSC, or other challenges directly in the visible local window, then captures the page again from the chat workspace. Login and security-challenge state are part of the page observation.

After separate per-message browser-context consent, Gemini may call the read-only `read_shared_browser` tool. The tool returns bounded page text with identifier/contact redaction, headings, safe field labels, notices, and browser/login state. It excludes screenshots and form-control values, and omits page text during login or security challenges. Screenshot previews travel separately over a one-use device transfer token into private company-scoped storage; authenticated company members can see them in Chat. Gemini is instructed to ask the user to intervene, capture the updated page, and resume before rereading the page. The browser remains limited to official GeM pages and this does not give Gemini browser input or portal mutation tools.

## AI provider controls

Gemini is the only AI provider. `AI_ENABLED` defaults to false and production configuration does not turn it on automatically. An operator must configure the server-side Gemini key and a positive per-company monthly token budget; each request requires explicit user confirmation before data is sent externally. Chat, tender analysis, smoke tests, and bid orchestration count against the same company budget. The non-mutating smoke endpoint sends a fixed prompt without tools and records usage/audit results. The orchestration endpoint may run registered bid tools. The API reserves tokens before requests, records usage, and blocks exhausted budgets. In the runtime checked for this release, AI is disabled and the budget is zero; no live Gemini request was made. Price settings are optional operator-supplied estimates, not verified prices. There is no Bedrock integration or automatic provider fallback.

## Local agent and guided participation

The local Python agent authenticates with a revocable device token whose hash is stored server-side; it connects outbound over WSS and receives company-scoped typed jobs. Playwright uses a persistent local Chromium profile. Inspection returns visible text, non-secret field values, review-only declaration fields, form metadata, notices, tables, an allowlisted final control, and a screenshot hash; a downscaled preview is stored privately for the company UI and never sent to Gemini. Exact-label filling uses current human-verified Vault facts; approved tender-associated DOCX uploads recheck company/tender/version/hash and require a newly observed attachment row inside the semantic slot before reporting portal-visible verification. The Save Draft action is followed by a page reload and approved field-hash comparison; this is mock-tested and does not prove server-side GeM persistence. The consolidated review binds one explicit authorization event to the company, tender, exact inspected final control, and package SHA-256. A single-use preflight revalidates the package before the local agent clicks that control and classifies visible page evidence as verified, failed, waiting, or ambiguous. Ambiguous attempts are blocked from blind retries. Credentials and browser state remain local; CAPTCHA/OTP/MFA and DSC/PIN/token interactions remain user-controlled. Portal-specific GeM structures, multi-step recovery, and live compatibility are not verified. This is not a GeM API integration.

Guided participation links a tender, a current eligibility report that is not `NOT_READY`, and an independently approved document. Humans must affirm every preparation checklist item, an independent owner/admin reviews readiness, and event/audit history is retained. That guided-participation path records external submission only when a user attests it and enters the reference; separately, the authorized local-agent path can attempt final submission after explicit package-bound authorization. Neither path has live GeM verification.

## Observability and errors

The API assigns a request ID, returns a consistent error envelope, logs structured JSON without request bodies or secret values, and exposes liveness/readiness checks. Persistent audit rows cover account/company changes, vault activity, tender changes, uploaded tender files, confirmed requirement records, corrigenda, conversation changes, and chat tool calls. Broader audit coverage is still required for future participation workflows.

## Conversational tender and document tools

The persistent Gemini chat agent can call tenant-scoped tender analysis and passage search. Analysis reports tender document versions, extraction state, recorded requirements, and bounded annexure candidates containing exact source quotes, page/locator references, and hashes. Candidate discovery uses text matching to surface review material; Gemini performs the requested interpretation, and neither the tool nor the model silently records a match as a confirmed requirement. Follow-up searches run over the latest version of each tender document type.

Saved company and tender files can be inspected in PDF, DOCX, XLSX, JPG, and PNG formats. Inspection rechecks the private stored object's SHA-256 before extracting text and format structure. DOCX inspection reports template fields, PDF inspection reports page and AcroForm metadata, spreadsheet inspection returns bounded sheet previews, and images use the configured local OCR path. Scanned or unsupported content remains an extraction gap; source text is always treated as untrusted.

Chat can create a new versioned DOCX draft when every section cites current verified company facts/documents or an exact quote from the selected tender. Tender quotations are checked against extracted text and source-map location before storage, and rendered into the document with their locator/page citation. A read-only validator checks the DOCX hash, ZIP structure, human-review marker, and whether all cited sources are still current. Readiness excludes approved documents whose source provenance is absent or stale. The tool cannot approve or upload the generated draft.

Commercial chat preparation is a non-persistent preview. It checks quantity, unit price, and any non-zero tax or charges against an exact quote in the selected conversation or tender document, applies decimal half-up rounding, and returns line totals with source references. Saving and approval continue through the separate human-controlled commercial-bid API. Existing package assembly remains user-selected and requires independently approved documents, current company evidence, and readiness; the conversational agent reports readiness but does not turn its answer into an approved or submitted package.

These tools reuse existing extraction, eligibility, document generation, approval, and package services. No database migration or new environment variable is required. Gemini remains disabled by default, and user consent for external model processing remains separate from file generation or package review.
