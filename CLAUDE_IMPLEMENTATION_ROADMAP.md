# BidPilot implementation roadmap

Updated: 2026-12-16

This roadmap reflects the current checkout and the available reference files. Status means code-level evidence only unless a verification result is listed.

| Capability | Status | Evidence and remaining work |
|---|---|---|
| Auth, company tenancy, vault, products, eligibility, approvals, participation | PARTIALLY IMPLEMENTED | Backend routes, models, migrations and focused tests exist; current full test run has two failures in tender AI integration. |
| Tender intake and deterministic requirement candidates | PARTIALLY IMPLEMENTED | `backend/app/api/routes/tenders.py`, `backend/app/services/tender_ai_analysis.py`; manual registration and keyword candidates exist. Live GeM import and complete cross-document conflict analysis are absent. |
| Gemini tender analysis | IMPLEMENTED — REAL SMOKE VERIFIED | `backend/app/services/tender_ai_analysis.py` performs a server-side Gemini request with schema validation, bounded retries and evidence quote checks. Live smoke test returned 100 input/224 output tokens and 4 candidates. |
| OCR and page extraction | IMPLEMENTED — REAL INTEGRATION VERIFIED | Tesseract 5.4 extracted 21,751 characters and page confidence metadata from all 18 pages of `T2_0001_merged (1).pdf`. Hindi data, visual page review and full segmentation remain follow-up items. |
| Annexure template extraction and population | IMPLEMENTED — MOCK-VERIFIED | `backend/app/services/document_automation.py` parses DOCX fields/placeholders, reports missing fields and fills DOCX templates while preserving structure. Supplied Annexure fixture tests pass. |
| PDF editing and authorized signature placement | IMPLEMENTED — MOCK-VERIFIED | `backend/app/services/document_automation.py` fills PDF form fields and adds an explicitly approved PNG signature overlay with page/rectangle validation. Automated output rendering passes. |
| Document package generation | PARTIALLY IMPLEMENTED | `backend/app/services/document_generation.py` generates evidence-grounded DOCX drafts with approval/versioning; multi-format bid packages and validation are absent. |
| Local GeM browser automation | PARTIALLY IMPLEMENTED | `backend/app/local_agent.py` and agent routes support a user-confirmed official URL open only. Playwright, page inspection, form filling and verified uploads are absent. |
| Bid readiness and end-to-end workflow | PARTIALLY IMPLEMENTED | Eligibility and guided participation exist, but annexure generation, complete package validation and browser workflow are missing. |
| Frontend workflow integration | PARTIALLY IMPLEMENTED | Existing workspaces are present; annexure editor, PDF/signature workflow and real automation controls are absent. |
| Reference fixture classification | PARTIALLY IMPLEMENTED | Added parseability and scanned-page characterization tests in `backend/tests/test_reference_fixtures.py`. Root contains scanned/merged PDFs, DOCX and XLSX fixtures. Primary file is named `T2_0001_merged (1).pdf`; the exact `T2_0001_merged.pdf` name is absent. Annexure DOCX: 298 paragraphs, 7 tables, 58 rows. Annexure PDF: 16 pages. GATC DOCX: 1,037 paragraphs, 14 tables, 158 rows. `FILES.xlsx`: one sheet, 37 rows, 15 columns with item, quantity, UOM and price columns. These are structural observations only; Haldia tender identity and complete field mapping are not established. |

## Verification in this work unit

- `python -m pytest -q` from `backend/`: 45 passed. Two Starlette deprecation warnings remain.
- `python -m pytest tests/test_reference_fixtures.py -q`: 2 passed. Tests confirm fixture formats/structures and that the 18-page scanned merged PDF is correctly marked `OCR_REQUIRED` with page references when OCR is disabled.
- Real Gemini smoke test passed with the configured key.
- Real Tesseract OCR passed on the 18-page merged fixture.
- No live GeM portal session or human visual comparison of generated documents has been performed.

## Next implementation task

Install/configure Tesseract and add page-level OCR confidence; then build reusable annexure field extraction and a human-review preview based on the supplied templates. Preserve the sample seller data as test-only content and never use it as a source for another company.
