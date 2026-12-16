# BidPilot implementation roadmap

Updated: 2026-12-16

This roadmap reflects the current checkout and the available reference files. Status means code-level evidence only unless a verification result is listed.

| Capability | Status | Evidence and remaining work |
|---|---|---|
| Auth, company tenancy, vault, products, eligibility, approvals, participation | PARTIALLY IMPLEMENTED | Backend routes, models, migrations and focused tests exist; current full test run has two failures in tender AI integration. |
| Tender intake and deterministic requirement candidates | PARTIALLY IMPLEMENTED | `backend/app/api/routes/tenders.py`, `backend/app/services/tender_ai_analysis.py`; manual registration and keyword candidates exist. Live GeM import and complete cross-document conflict analysis are absent. |
| Gemini tender analysis | PARTIALLY IMPLEMENTED | `backend/app/services/tender_ai_analysis.py` performs a server-side Gemini request with schema validation, bounded retries and evidence quote checks. Per-company monthly usage reservation and audit records are in `tenders.py`. Fixed the missing `locate_evidence_quote` import; backend suite now passes. Real API remains unverified; no configured key was inspected or used. |
| OCR and page extraction | PARTIALLY IMPLEMENTED | `backend/app/services/document_ingestion.py` renders image-only PDF pages and invokes Tesseract; configuration exists in `backend/app/core/config.py`. OCR confidence, Hindi installation verification and segmentation/classification are absent. `tesseract` executable is not available on PATH in this environment. |
| Annexure template extraction and population | MISSING | No template engine or generation workflow found. Fixtures are present: `ANNEXTURE 1 TO 12.docx`, `.pdf`, `FILES.xlsx`, and `filled.pdf`; must be parsed and visually compared before claiming completion. |
| PDF editing and authorized signature placement | MISSING | PyMuPDF is used for extraction only. No editor, preview or signature approval workflow found. |
| Document package generation | PARTIALLY IMPLEMENTED | `backend/app/services/document_generation.py` generates evidence-grounded DOCX drafts with approval/versioning; multi-format bid packages and validation are absent. |
| Local GeM browser automation | PARTIALLY IMPLEMENTED | `backend/app/local_agent.py` and agent routes support a user-confirmed official URL open only. Playwright, page inspection, form filling and verified uploads are absent. |
| Bid readiness and end-to-end workflow | PARTIALLY IMPLEMENTED | Eligibility and guided participation exist, but annexure generation, complete package validation and browser workflow are missing. |
| Frontend workflow integration | PARTIALLY IMPLEMENTED | Existing workspaces are present; annexure editor, PDF/signature workflow and real automation controls are absent. |
| Reference fixture classification | PARTIALLY IMPLEMENTED | Added parseability and scanned-page characterization tests in `backend/tests/test_reference_fixtures.py`. Root contains scanned/merged PDFs, DOCX and XLSX fixtures. Primary file is named `T2_0001_merged (1).pdf`; the exact `T2_0001_merged.pdf` name is absent. Annexure DOCX: 298 paragraphs, 7 tables, 58 rows. Annexure PDF: 16 pages. GATC DOCX: 1,037 paragraphs, 14 tables, 158 rows. `FILES.xlsx`: one sheet, 37 rows, 15 columns with item, quantity, UOM and price columns. These are structural observations only; Haldia tender identity and complete field mapping are not established. |

## Verification in this work unit

- `python -m pytest -q` from `backend/`: passed after importing `locate_evidence_quote` in the tender route. Two Starlette deprecation warnings remain.
- `python -m pytest tests/test_reference_fixtures.py -q`: 2 passed. Tests confirm fixture formats/structures and that the 18-page scanned merged PDF is correctly marked `OCR_REQUIRED` with page references when OCR is disabled.
- No real Gemini request, GeM session, OCR run or generated-document visual comparison has been performed yet.

## Next implementation task

Install/configure Tesseract and add page-level OCR confidence; then build reusable annexure field extraction and a human-review preview based on the supplied templates. Preserve the sample seller data as test-only content and never use it as a source for another company.
