# Architecture

## Current implementation boundary

The repository is a new starter. The first milestone implements the desktop-ready UI, authenticated REST API, company workspaces, database foundation, and a single Alembic baseline migration. The remaining entities are schema foundations only; their workflows are not represented as working features.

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

## Database and object storage

SQLite is intended only for local development and tests. PostgreSQL is the shared/hosted target. Schema entities for documents keep company scope and private storage keys, but private S3-compatible storage, signed URLs, uploads, malware scanning, file validation, retention, backups, and recovery procedures have not been implemented.

## AI gateway

AI provider/model/usage tables are placeholders for later work. No provider adapter, credential management, AI call, cost calculation, quota enforcement, or fallback behavior is implemented. No supplied model catalog or price is treated as verified live configuration.

## Local agent and guided participation

There is no local browser agent, WebSocket endpoint, device credential flow, GeM integration, or portal automation in this milestone. Any future implementation must connect outbound, enforce explicit allow-listed actions, pause at human-authentication/legal/financial controls, and leave final submission under human control. Browser portal cookies and credentials must never be sent to the frontend or remote service.

## Observability and errors

The API assigns a request ID, returns a consistent error envelope, logs structured JSON without request bodies or secret values, and exposes liveness/readiness checks. Persistent audit rows are written for account and company creation/update/archive. Additional audit coverage is required before document, tender, or participation workflows are enabled.
