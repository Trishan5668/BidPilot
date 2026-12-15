# Architecture

## Current implementation boundary

Milestone 1 implements the desktop-ready UI, authenticated REST API, company workspaces, and database foundation. Milestone 2 adds the Company Intelligence Vault. Milestone 3 adds company-scoped tender records, secure tender document storage and extraction, locally generated keyword candidates, manually confirmed requirements, and corrigendum history. Milestone 4 adds a tenant-scoped product catalogue, human-reviewed evidence, deterministic eligibility rules, product comparisons, and saved readiness reports. Milestones 5–7 add evidence-grounded draft generation and approvals, a narrowly allow-listed outbound local agent, and a human-led participation workflow. No milestone automates legal declarations or final portal submission.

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

Vault routes verify company membership for each operation and restrict writes to owner/admin/editor roles. Uploads are size-limited, filename-sanitized, content-checked, and extracted locally for PDF, DOCX, and XLSX. Images and image-only pages are marked OCR-required; the API does not claim that OCR or AI extraction occurred. Source quotes and pages are checked against extracted text. Facts remain unverified until explicitly reviewed, and a document version change invalidates prior human verification. Revisions retain source-version references.

Development/tests use atomic writes to a private local directory. Production configuration rejects local storage and requires an S3-compatible bucket and explicit credentials. Keep the bucket private and configure its access policy, encryption, lifecycle, backups, and recovery outside this application; no bucket, credentials, scanning service, or backup system is provisioned here. The service does not provide malware scanning or signed URLs.

SQLite is intended only for local development and tests. PostgreSQL is the shared/hosted target. Alembic migrations manage document, extraction, version, fact revision, and requirement tables.

## Tender intelligence

Tender intake is user-entered and tenant-scoped; the API does not fetch external URLs or connect to GeM. Tender files use the private storage adapter and the existing PDF, DOCX, and XLSX extraction pipeline with source locators. The preliminary analysis is a bounded local keyword scan that returns exact evidence fragments as unverified candidates; it does not determine legal eligibility or imply a complete review. Users must explicitly record a requirement after reviewing its source.

Corrigenda are recorded with their source reference and optional linked tender document. If an amendment supplies a revised closing date, that date becomes the tender's current closing date while the amendment remains in history. No portal polling or automatic source verification is performed.

## Eligibility and products

Products are company-scoped and store bounded JSON specifications. Company Vault documents can be linked as product sources; a reviewer must explicitly verify product data, and editing specifications or changing source links invalidates that review. Product verification requires at least one current, verified company document.

Tender requirements can be marked mandatory or optional and configured with deterministic rules for human-verified company facts, current verified document categories, or human-reviewed product specifications. Comparisons support explicit operators and dot-separated value paths. Evaluations use only current evidence, preserve source identifiers and product comparisons in timestamped reports, and leave missing or incomparable evidence unknown. Reports are not legal eligibility decisions, bid approvals, or submissions; a human must verify tender interpretation and the final bid.

The rules run locally in the API without AI or external portal calls. The schema migration refuses to invent authorship for existing eligibility reports and rejects duplicate product-source links before enforcing uniqueness.

## Document generation and approvals

The API renders a deterministic DOCX from user-authored sections and current human-verified Vault facts or documents. Drafts are visibly marked for human review, their source snapshot and file hash are retained in immutable version records, and downloads are tenant-scoped. Internal approval requires an authorized member other than the requester; it is an internal workflow decision, not a legal determination. No model or external service generates content.

## AI gateway

AI provider/model/usage tables are placeholders for later work. No provider adapter, credential management, AI call, cost calculation, quota enforcement, or fallback behavior is implemented. No supplied model catalog or price is treated as verified live configuration.

## Local agent and guided participation

The local Python agent authenticates with a one-time device token whose hash is stored server-side. It connects outbound over WSS, receives company-scoped queued work, reports checkpoints and results, and supports cancellation/recovery. The only allowed action is opening an HTTPS URL on `gem.gov.in` after a second, interactive local confirmation. It does not read page content, use Playwright, receive portal credentials/cookies, fill forms, or submit bids. No live portal API or GeM import is implemented.

Guided participation links a tender, a current eligibility report that is not `NOT_READY`, and an independently approved document. Humans must affirm every preparation checklist item, an independent owner/admin reviews readiness, and event/audit history is retained. The final state is recorded only when a user attests that they submitted externally and enters the reference. The API does not perform that submission.

## Observability and errors

The API assigns a request ID, returns a consistent error envelope, logs structured JSON without request bodies or secret values, and exposes liveness/readiness checks. Persistent audit rows cover account/company changes, vault activity, tender changes, uploaded tender files, confirmed requirement records, and corrigenda. Broader audit coverage is still required for future participation workflows.
