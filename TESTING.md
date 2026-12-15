# Testing

## Commands

Run backend checks from `backend/`:

```powershell
pip install -r requirements.txt
pytest
alembic upgrade head
alembic check
```

Run frontend checks from `frontend/`:

```powershell
npm install
npm run typecheck
npm run build
```

For a Tauri package, after installing platform prerequisites:

```powershell
npm run tauri:build
```

## Coverage

Backend tests cover registration/login, password policy, authenticated access, company CRUD and role enforcement, tenant isolation, dashboard counts, refresh-token rotation, logout revocation, and structured validation errors. Vault tests cover upload validation and size limits, PDF/DOCX/XLSX extraction and source maps, OCR-required signaling, duplicate detection, document version/download behavior, fact evidence and human review revisions, expiry/completeness, archiving, and cross-company access control. Tender tests cover company-scoped tender references, tenant isolation, secure document uploads and extraction, deterministic analysis evidence, explicit requirement recording, duplicate files/corrigenda, and revised closing dates. Eligibility/product tests cover comparison and rule validation, product source and review prerequisites, tenant isolation, review invalidation, verified-fact evaluation, product comparisons, and saved report history.

The UI currently has no separate component-test runner. Its production build and TypeScript check validate compilation and static export; API behavior is exercised with FastAPI's in-process test client and an isolated SQLite database.

## Actual results

- `python -m pytest`: **19 passed**.
- `python -m compileall -q app migrations tests`: passed.
- Alembic migrations upgraded against temporary SQLite; the eligibility/product migration downgraded and reapplied, and `alembic check` found no schema drift.
- `npm run typecheck`: passed.
- `npm run build`: passed; Next.js generated a static production export with the Eligibility Reports and Product Catalogue views.
- `npm audit`: **0 vulnerabilities**.
- `npx tauri info`: Tauri configuration and platform tooling detected.
- `npm run tauri:build -- --no-bundle`: blocked at native linking because the Windows SDK is absent (`kernel32.lib` not found). This environment has MSVC but no Windows SDK libraries.

## Known limitations

- No integration test runs against hosted PostgreSQL or a remote API.
- OCR, malware scanning, AI analysis, live GeM import, local-agent, and participation workflows do not exist to test.
- Tauri packaging depends on Windows prerequisites not verified by the web production build.
