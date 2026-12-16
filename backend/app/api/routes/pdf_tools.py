import hashlib
import json

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from pydantic import ValidationError
from sqlalchemy.orm import Session
from starlette.responses import Response as StarletteResponse

from app.api.deps import get_current_user, require_company_role
from app.db.models import AuditLog, Company, CompanyRole, User, new_id
from app.db.session import get_db
from app.schemas.pdf_tools import PDFInspectionItem, PDFInspectionResponse, PDFMergePlan
from app.services.document_automation import render_pdf_page
from app.services.pdf_merger import (
    MAX_PDF_FILE_BYTES,
    MAX_PDF_FILES,
    MAX_PDF_TOTAL_BYTES,
    PDFMergeError,
    PDFMergeSource,
    inspect_pdf,
    merge_pdf_documents,
)

router = APIRouter(tags=["PDF tools"])
READ_ROLES = {CompanyRole.owner, CompanyRole.admin, CompanyRole.editor, CompanyRole.viewer}
WRITE_ROLES = {CompanyRole.owner, CompanyRole.admin, CompanyRole.editor}


def _require_company(
    db: Session,
    company_id: str,
    user: User,
    *,
    roles: set[CompanyRole] = READ_ROLES,
) -> Company:
    require_company_role(db, company_id, user.id, roles)
    company = db.get(Company, company_id)
    if company is None or company.is_archived:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")
    return company


def _safe_filename(filename: str | None, file_index: int) -> str:
    value = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    return value[:255] or f"document-{file_index + 1}.pdf"


async def _read_uploads(files: list[UploadFile]) -> list[bytes]:
    if not 1 <= len(files) <= MAX_PDF_FILES:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Select between 1 and 10 PDF files.",
        )
    contents: list[bytes] = []
    total_bytes = 0
    for file in files:
        content = await file.read(MAX_PDF_FILE_BYTES + 1)
        if len(content) > MAX_PDF_FILE_BYTES:
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE,
                f"{_safe_filename(file.filename, len(contents))} exceeds the 25 MiB limit.",
            )
        total_bytes += len(content)
        if total_bytes > MAX_PDF_TOTAL_BYTES:
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE,
                "The combined source PDFs exceed the 100 MiB total limit.",
            )
        contents.append(content)
    return contents


@router.post(
    "/companies/{company_id}/pdf-tools/inspect",
    response_model=PDFInspectionResponse,
)
async def inspect_sources(
    company_id: str,
    files: list[UploadFile] = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PDFInspectionResponse:
    _require_company(db, company_id, user)
    contents = await _read_uploads(files)
    items: list[PDFInspectionItem] = []
    for index, (file, content) in enumerate(zip(files, contents, strict=True)):
        filename = _safe_filename(file.filename, index)
        try:
            metadata = inspect_pdf(content, filename)
        except PDFMergeError as exc:
            items.append(
                PDFInspectionItem(
                    file_index=index,
                    filename=filename,
                    size_bytes=len(content),
                    status="error",
                    message=str(exc),
                )
            )
            continue
        items.append(
            PDFInspectionItem(
                file_index=index,
                filename=filename,
                size_bytes=metadata.size_bytes,
                status="ready",
                page_count=metadata.page_count,
                interactive_field_count=metadata.interactive_field_count,
                signature_field_count=metadata.signature_field_count,
            )
        )
    return PDFInspectionResponse(items=items)


@router.post("/companies/{company_id}/pdf-tools/preview")
async def preview_source_page(
    company_id: str,
    file: UploadFile = File(...),
    page_number: int = Form(..., ge=1, le=500),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    _require_company(db, company_id, user)
    content = await file.read(MAX_PDF_FILE_BYTES + 1)
    if len(content) > MAX_PDF_FILE_BYTES:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "The PDF exceeds the 25 MiB limit.",
        )
    try:
        png, page_count, _, page_size = render_pdf_page(content, page_number)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return StarletteResponse(
        content=png,
        media_type="image/png",
        headers={
            "Cache-Control": "no-store",
            "X-PDF-Page-Count": str(page_count),
            "X-PDF-Page-Size": json.dumps(page_size),
        },
    )


@router.post("/companies/{company_id}/pdf-tools/merge")
async def merge_sources(
    company_id: str,
    files: list[UploadFile] = File(...),
    merge_plan: str = Form(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    _require_company(db, company_id, user, roles=WRITE_ROLES)
    try:
        plan = PDFMergePlan.model_validate_json(merge_plan)
    except ValidationError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"The merge plan is invalid: {exc.errors()[0]['msg']}",
        ) from exc
    if not plan.confirm_related_bundle:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Confirm that the selected PDFs belong together and should be combined.",
        )
    if not plan.acknowledge_pdf_features:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Acknowledge that source signatures and interactive form behavior "
            "may not be preserved in the merged file.",
        )
    if len(files) != len(plan.sources) or {
        source.file_index for source in plan.sources
    } != set(range(len(files))):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Each uploaded PDF must appear exactly once in the merge order.",
        )

    contents = await _read_uploads(files)
    sources_by_index: dict[int, PDFMergeSource] = {}
    for file_index, (file, content) in enumerate(zip(files, contents, strict=True)):
        filename = _safe_filename(file.filename, file_index)
        source_plan = next(
            item for item in plan.sources if item.file_index == file_index
        )
        sources_by_index[file_index] = PDFMergeSource(
            filename=filename,
            content=content,
            page_ranges=source_plan.page_ranges,
            rotations={
                rotation.page_number: rotation.degrees
                for rotation in source_plan.rotations
            },
        )
    ordered_sources = [
        sources_by_index[source.file_index] for source in plan.sources
    ]
    try:
        result = merge_pdf_documents(ordered_sources)
    except PDFMergeError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    db.add(
        AuditLog(
            id=new_id(),
            user_id=user.id,
            company_id=company_id,
            action="pdf_tools.merged",
            resource_type="pdf_merge",
            details={
                "sources": result.source_pages,
                "output_page_count": result.page_count,
                "output_sha256": hashlib.sha256(result.content).hexdigest(),
                "warnings": result.warnings,
            },
        )
    )
    db.commit()
    return StarletteResponse(
        content=result.content,
        media_type="application/pdf",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": 'attachment; filename="merged-bid-documents.pdf"',
            "Content-Length": str(len(result.content)),
            "X-PDF-Page-Count": str(result.page_count),
            "X-PDF-Source-Count": str(len(ordered_sources)),
            "X-PDF-Warnings": json.dumps(result.warnings, separators=(",", ":")),
        },
    )
