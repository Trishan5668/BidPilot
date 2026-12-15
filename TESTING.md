# Testing

## Commands

Run backend checks from `backend/`:

```powershell
pip install -r requirements.txt
pytest
alembic upgrade head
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

Milestone 1 tests cover registration/login, password policy, authenticated access, company CRUD and role enforcement, tenant isolation, dashboard counts, refresh-token rotation, logout revocation, and structured validation errors.

The UI currently has no separate component-test runner. Its production build and TypeScript check validate compilation and static export; API behavior is exercised with FastAPI's in-process test client and an isolated SQLite database.

## Actual results

- `python -m pytest`: **5 passed**.
- `python -m compileall -q app migrations tests`: passed.
- `alembic upgrade head`: applied baseline migration to local SQLite.
- `alembic check`: no schema drift detected.
- `npm run typecheck`: passed.
- `npm run build`: passed; Next.js generated a static production export.
- `npm audit`: **0 vulnerabilities**.
- `npx tauri info`: Tauri configuration and platform tooling detected.
- `npm run tauri:build -- --no-bundle`: blocked at native linking because the Windows SDK is absent (`kernel32.lib` not found). This environment has MSVC but no Windows SDK libraries.

## Known limitations

- No integration test runs against hosted PostgreSQL or a remote API.
- No file upload, document-processing, AI, tender, local-agent, or participation workflow exists to test.
- Tauri packaging depends on Windows prerequisites not verified by the web production build.
