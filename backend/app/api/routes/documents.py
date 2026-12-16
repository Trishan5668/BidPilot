import hashlib
import logging
import json
from datetime import datetime, timezone
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, Response, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.responses import Response as StarletteResponse

from app.api.deps import get_current_user, require_company_role
from app.db.models import (
    Approval,
    AuditLog,
    Company,
    CompanyDocument,
    CompanyRole,
    DocumentVersion,
    GeneratedDocument,
    GeneratedDocumentVersion,
    Tender,
    User,
    VerifiedFact,
    new_id,
    utc_now,
)
from app.db.session import get_db
from app.schemas.documents import (
    ApprovalDecision,
    ApprovalRead,
    GeneratedDocumentCreate,
    GeneratedDocumentRead,
    GeneratedDocumentVersionRead,
)
from app.services.document_generation import build_draft_docx
from app.services.document_automation import (
    analyze_docx_template,
    edit_pdf,
    fill_docx_template,
)
from app.services.eligibility import is_current_document, is_current_verified_fact
from app.services.storage import (
    StorageObjectNotFound,
    StorageUnavailable,
    get_storage,
)

router = APIRouter(tags=["document generation"])
logger = logging.getLogger(__name__)
READ_ROLES = {CompanyRole.owner, CompanyRole.admin, CompanyRole.editor, CompanyRole.viewer}
WRITE_ROLES = {CompanyRole.owner, CompanyRole.admin, CompanyRole.editor}
APPROVER_ROLES = {CompanyRole.owner, CompanyRole.admin}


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


def _get_document(
    db: Session,
    company_id: str,
    document_id: str,
) -> GeneratedDocument:
    document = (
        db.query(GeneratedDocument)
        .filter_by(id=document_id, company_id=company_id)
        .one_or_none()
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Generated document not found")
    return document


def _source_snapshot(
    db: Session,
    company_id: str,
    payload: GeneratedDocumentCreate,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    today = datetime.now(timezone.utc).date()
    all_sources: dict[tuple[str, str], dict[str, object]] = {}
    sections: list[dict[str, object]] = []

    for section in payload.sections:
        section_sources: list[dict[str, object]] = []
        for fact_id in section.source_fact_ids:
            fact = db.get(VerifiedFact, fact_id)
            if (
                fact is None
                or not is_current_verified_fact(db, fact, company_id, today)
            ):
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_ENTITY,
                    "Every fact source must be current and human-verified for this company",
                )
            source = {
                "source_type": "fact",
                "id": fact.id,
                "label": fact.fact_key,
                "fact_key": fact.fact_key,
                "value": fact.normalized_value or fact.fact_value,
                "document_id": fact.document_id,
                "source_version_id": fact.source_version_id,
                "source_locator": fact.source_locator,
                "page_number": fact.page_number,
            }
            all_sources[("fact", fact.id)] = source
            section_sources.append(source)

        for source_document_id in section.source_document_ids:
            source_document = db.get(CompanyDocument, source_document_id)
            if (
                source_document is None
                or source_document.company_id != company_id
                or not is_current_document(source_document, today)
            ):
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_ENTITY,
                    "Every document source must be current and verified for this company",
                )
            version = (
                db.query(DocumentVersion)
                .filter_by(company_id=company_id, document_id=source_document.id)
                .order_by(DocumentVersion.version_number.desc())
                .first()
            )
            source = {
                "source_type": "document",
                "id": source_document.id,
                "label": source_document.filename,
                "category": source_document.document_type,
                "source_version_id": version.id if version else None,
                "source_locator": None,
                "page_number": None,
            }
            all_sources[("document", source_document.id)] = source
            section_sources.append(source)

        sections.append(
            {
                "heading": section.heading,
                "body": section.body,
                "sources": section_sources,
            }
        )
    return sections, list(all_sources.values())


def _generate_bytes(
    *,
    title: str,
    company: Company,
    tender: Tender | None,
    sections: list[dict[str, object]],
) -> bytes:
    return build_draft_docx(
        title=title,
        company_name=company.legal_name or company.name,
        tender_title=tender.title if tender else None,
        sections=sections,
    )


def _save_version(
    db: Session,
    *,
    user: User,
    company_id: str,
    generated_document: GeneratedDocument,
    version_number: int,
    storage_key: str,
    content_hash: str,
    sections: list[dict[str, object]],
    source_snapshot: list[dict[str, object]],
) -> None:
    db.add(
        GeneratedDocumentVersion(
            id=new_id(),
            company_id=company_id,
            generated_document_id=generated_document.id,
            version_number=version_number,
            storage_key=storage_key,
            content_hash=content_hash,
            sections=sections,
            source_snapshot=source_snapshot,
            created_by=user.id,
        )
    )


@router.post(
    "/companies/{company_id}/generated-documents",
    response_model=GeneratedDocumentRead,
    status_code=status.HTTP_201_CREATED,
)
def create_generated_document(
    company_id: str,
    payload: GeneratedDocumentCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GeneratedDocument:
    company = _require_company(db, company_id, user, roles=WRITE_ROLES)
    tender: Tender | None = None
    if payload.tender_id:
        tender = (
            db.query(Tender)
            .filter_by(id=payload.tender_id, company_id=company_id)
            .one_or_none()
        )
        if tender is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Tender not found")

    sections, source_snapshot = _source_snapshot(db, company_id, payload)
    generated_document_id = new_id()
    storage_key = (
        f"companies/{company_id}/generated-documents/{generated_document_id}/v1.docx"
    )
    content = _generate_bytes(
        title=payload.title,
        company=company,
        tender=tender,
        sections=sections,
    )
    content_hash = hashlib.sha256(content).hexdigest()
    try:
        get_storage().put_bytes(
            storage_key,
            content,
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
    except StorageUnavailable as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Private document storage is unavailable",
        ) from exc

    generated_document = GeneratedDocument(
        id=generated_document_id,
        company_id=company_id,
        tender_id=tender.id if tender else None,
        title=payload.title,
        document_kind=payload.document_kind,
        storage_key=storage_key,
        sections=sections,
        source_snapshot=source_snapshot,
        content_hash=content_hash,
        current_version=1,
        status="draft",
        created_by=user.id,
    )
    db.add(generated_document)
    _save_version(
        db,
        user=user,
        company_id=company_id,
        generated_document=generated_document,
        version_number=1,
        storage_key=storage_key,
        content_hash=content_hash,
        sections=sections,
        source_snapshot=source_snapshot,
    )
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action="generated_document.created",
            resource_type="generated_document",
            resource_id=generated_document.id,
            details={"version": 1, "content_hash": content_hash},
        )
    )
    try:
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        try:
            get_storage().delete(storage_key)
        except StorageUnavailable:
            logger.exception(
                "Could not remove generated document after database failure",
                extra={"company_id": company_id, "document_id": generated_document_id},
            )
        logger.exception(
            "Could not persist generated document",
            extra={"company_id": company_id, "document_id": generated_document_id},
        )
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Generated document metadata could not be saved",
        ) from exc
    db.refresh(generated_document)
    return generated_document


@router.get(
    "/companies/{company_id}/generated-documents",
    response_model=list[GeneratedDocumentRead],
)
def list_generated_documents(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[GeneratedDocument]:
    _require_company(db, company_id, user)
    return (
        db.query(GeneratedDocument)
        .filter_by(company_id=company_id)
        .order_by(GeneratedDocument.updated_at.desc())
        .all()
    )


@router.get(
    "/companies/{company_id}/generated-documents/{document_id}",
    response_model=GeneratedDocumentRead,
)
def get_generated_document(
    company_id: str,
    document_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GeneratedDocument:
    _require_company(db, company_id, user)
    return _get_document(db, company_id, document_id)


@router.put(
    "/companies/{company_id}/generated-documents/{document_id}",
    response_model=GeneratedDocumentRead,
)
def update_generated_document(
    company_id: str,
    document_id: str,
    payload: GeneratedDocumentCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GeneratedDocument:
    company = _require_company(db, company_id, user, roles=WRITE_ROLES)
    generated_document = _get_document(db, company_id, document_id)
    if generated_document.status == "pending_approval":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "A document cannot be edited while its approval is pending",
        )
    tender: Tender | None = None
    if payload.tender_id:
        tender = (
            db.query(Tender)
            .filter_by(id=payload.tender_id, company_id=company_id)
            .one_or_none()
        )
        if tender is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Tender not found")

    sections, source_snapshot = _source_snapshot(db, company_id, payload)
    next_version = generated_document.current_version + 1
    storage_key = (
        f"companies/{company_id}/generated-documents/{generated_document.id}/"
        f"v{next_version}.docx"
    )
    content = _generate_bytes(
        title=payload.title,
        company=company,
        tender=tender,
        sections=sections,
    )
    content_hash = hashlib.sha256(content).hexdigest()
    try:
        get_storage().put_bytes(
            storage_key,
            content,
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
    except StorageUnavailable as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Private document storage is unavailable",
        ) from exc

    generated_document.tender_id = tender.id if tender else None
    generated_document.title = payload.title
    generated_document.document_kind = payload.document_kind
    generated_document.storage_key = storage_key
    generated_document.sections = sections
    generated_document.source_snapshot = source_snapshot
    generated_document.content_hash = content_hash
    generated_document.current_version = next_version
    generated_document.status = "draft"
    generated_document.reviewed_by = None
    generated_document.reviewed_at = None
    generated_document.review_note = None
    generated_document.updated_at = utc_now()
    _save_version(
        db,
        user=user,
        company_id=company_id,
        generated_document=generated_document,
        version_number=next_version,
        storage_key=storage_key,
        content_hash=content_hash,
        sections=sections,
        source_snapshot=source_snapshot,
    )
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action="generated_document.version_created",
            resource_type="generated_document",
            resource_id=generated_document.id,
            details={"version": next_version, "content_hash": content_hash},
        )
    )
    try:
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        try:
            get_storage().delete(storage_key)
        except StorageUnavailable:
            logger.exception(
                "Could not remove generated document version after database failure",
                extra={"company_id": company_id, "document_id": generated_document.id},
            )
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Generated document version could not be saved",
        ) from exc
    db.refresh(generated_document)
    return generated_document


@router.get(
    "/companies/{company_id}/generated-documents/{document_id}/versions",
    response_model=list[GeneratedDocumentVersionRead],
)
def list_generated_document_versions(
    company_id: str,
    document_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[GeneratedDocumentVersion]:
    _require_company(db, company_id, user)
    _get_document(db, company_id, document_id)
    return (
        db.query(GeneratedDocumentVersion)
        .filter_by(company_id=company_id, generated_document_id=document_id)
        .order_by(GeneratedDocumentVersion.version_number.desc())
        .all()
    )


@router.get(
    "/companies/{company_id}/generated-documents/{document_id}/versions/{version_number}/download"
)
def download_generated_document_version(
    company_id: str,
    document_id: str,
    version_number: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    _require_company(db, company_id, user)
    _get_document(db, company_id, document_id)
    version = (
        db.query(GeneratedDocumentVersion)
        .filter_by(
            company_id=company_id,
            generated_document_id=document_id,
            version_number=version_number,
        )
        .one_or_none()
    )
    if version is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Generated document version not found")
    try:
        content = get_storage().get_bytes(version.storage_key)
    except StorageObjectNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Generated document content not found") from exc
    except StorageUnavailable as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Private document storage is unavailable",
        ) from exc
    return StarletteResponse(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            "Content-Disposition": (
                f'attachment; filename="draft-v{version_number}.docx"; '
                f"filename*=UTF-8''draft-v{version_number}.docx"
            ),
            "Content-Length": str(len(content)),
        },
    )


@router.get("/companies/{company_id}/generated-documents/{document_id}/download")
def download_generated_document(
    company_id: str,
    document_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    _require_company(db, company_id, user)
    generated_document = _get_document(db, company_id, document_id)
    try:
        content = get_storage().get_bytes(generated_document.storage_key)
    except StorageObjectNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Generated document content not found") from exc
    except StorageUnavailable as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Private document storage is unavailable",
        ) from exc
    safe_name = f"{generated_document.title}.docx"
    ascii_name = safe_name.encode("ascii", "ignore").decode("ascii") or "draft.docx"
    ascii_name = ascii_name.replace('"', "_").replace("\\", "_")
    return StarletteResponse(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            "Content-Disposition": (
                f'attachment; filename="{ascii_name}"; '
                f"filename*=UTF-8''{quote(safe_name, safe='')}"
            ),
            "Content-Length": str(len(content)),
        },
    )


@router.post(
    "/companies/{company_id}/generated-documents/{document_id}/submit-for-review",
    response_model=ApprovalRead,
    status_code=status.HTTP_201_CREATED,
)
def submit_generated_document_for_review(
    company_id: str,
    document_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Approval:
    _require_company(db, company_id, user, roles=WRITE_ROLES)
    generated_document = _get_document(db, company_id, document_id)
    if generated_document.status not in {"draft", "rejected"}:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Only a draft or rejected version can be submitted for review",
        )
    approval = Approval(
        id=new_id(),
        company_id=company_id,
        requested_by=user.id,
        status="pending",
        payload={
            "kind": "generated_document",
            "document_id": generated_document.id,
            "version": generated_document.current_version,
        },
    )
    generated_document.status = "pending_approval"
    generated_document.reviewed_by = None
    generated_document.reviewed_at = None
    generated_document.review_note = None
    generated_document.updated_at = utc_now()
    db.add(approval)
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action="generated_document.submitted_for_review",
            resource_type="generated_document",
            resource_id=generated_document.id,
            details={"approval_id": approval.id, "version": generated_document.current_version},
        )
    )
    db.commit()
    db.refresh(approval)
    return approval


@router.get(
    "/companies/{company_id}/approvals",
    response_model=list[ApprovalRead],
)
def list_document_approvals(
    company_id: str,
    status_filter: str | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Approval]:
    _require_company(db, company_id, user)
    if status_filter is not None and status_filter not in {
        "pending",
        "approved",
        "rejected",
    }:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Invalid approval status")
    query = db.query(Approval).filter_by(company_id=company_id)
    if status_filter:
        query = query.filter_by(status=status_filter)
    return [
        approval
        for approval in query.order_by(Approval.created_at.desc()).all()
        if approval.payload.get("kind") == "generated_document"
    ]


@router.patch(
    "/companies/{company_id}/approvals/{approval_id}",
    response_model=ApprovalRead,
)
def decide_document_approval(
    company_id: str,
    approval_id: str,
    payload: ApprovalDecision,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Approval:
    _require_company(db, company_id, user, roles=APPROVER_ROLES)
    approval = (
        db.query(Approval)
        .filter_by(id=approval_id, company_id=company_id)
        .one_or_none()
    )
    if approval is None or approval.payload.get("kind") != "generated_document":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Approval not found")
    if approval.status != "pending":
        raise HTTPException(status.HTTP_409_CONFLICT, "This approval is no longer pending")
    if approval.requested_by == user.id:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "The requester cannot approve their own document",
        )
    generated_document = _get_document(
        db,
        company_id,
        str(approval.payload.get("document_id", "")),
    )
    if (
        generated_document.status != "pending_approval"
        or generated_document.current_version != approval.payload.get("version")
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The document version no longer matches this approval request",
        )

    approval.status = payload.status
    approval.reviewed_by = user.id
    approval.reviewed_at = utc_now()
    approval.review_note = payload.review_note
    generated_document.status = payload.status
    generated_document.reviewed_by = user.id
    generated_document.reviewed_at = approval.reviewed_at
    generated_document.review_note = payload.review_note
    generated_document.updated_at = utc_now()
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action=f"generated_document.{payload.status}",
            resource_type="generated_document",
            resource_id=generated_document.id,
            details={
                "approval_id": approval.id,
                "version": generated_document.current_version,
            },
        )
    )
    db.commit()
    db.refresh(approval)
    return approval


@router.post("/companies/{company_id}/document-automation/analyze-docx")
async def analyze_docx_template_endpoint(
    company_id: str,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    _require_company(db, company_id, user, roles=WRITE_ROLES)
    content = await file.read(25 * 1024 * 1024)
    if not content:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The template is empty")
    try:
        analysis = analyze_docx_template(file.filename or "template.docx", content)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action="document_template.analyzed",
            resource_type="document_template",
            resource_id=None,
            details={"filename": file.filename, "field_count": len(analysis.fields)},
        )
    )
    db.commit()
    return {
        "filename": analysis.filename,
        "format": analysis.format,
        "table_count": analysis.table_count,
        "paragraph_count": analysis.paragraph_count,
        "fields": [
            {
                "key": field.key,
                "label": field.label,
                "locator": field.locator,
                "required": field.required,
                "value": field.value,
            }
            for field in analysis.fields
        ],
        "missing_fields": analysis.missing_fields,
    }


@router.post("/companies/{company_id}/document-automation/fill-docx")
async def fill_docx_template_endpoint(
    company_id: str,
    file: UploadFile = File(...),
    values: str = Form("{}"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    _require_company(db, company_id, user, roles=WRITE_ROLES)
    try:
        mapping = json.loads(values)
        if not isinstance(mapping, dict) or not all(
            isinstance(key, str) and isinstance(value, str)
            for key, value in mapping.items()
        ):
            raise ValueError("Values must be a JSON object of string fields")
    except json.JSONDecodeError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Values must be valid JSON") from exc
    content = await file.read(25 * 1024 * 1024)
    try:
        filled, analysis = fill_docx_template(file.filename or "template.docx", content, mapping)
    except (ValueError, KeyError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action="document_template.filled",
            resource_type="document_template",
            resource_id=None,
            details={
                "filename": file.filename,
                "field_count": len(analysis.fields),
                "missing_fields": analysis.missing_fields,
            },
        )
    )
    db.commit()
    safe_name = (file.filename or "filled-template.docx").replace('"', "_")
    return StarletteResponse(
        content=filled,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            "Content-Disposition": f'attachment; filename="filled-{safe_name}"',
            "Content-Length": str(len(filled)),
        },
    )


@router.post("/companies/{company_id}/document-automation/edit-pdf")
async def edit_pdf_endpoint(
    company_id: str,
    file: UploadFile = File(...),
    field_values: str = Form("{}"),
    signature_page: int | None = Form(None),
    signature_rect: str | None = Form(None),
    signature: UploadFile | None = File(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    _require_company(db, company_id, user, roles=WRITE_ROLES)
    try:
        mapping = json.loads(field_values)
        if not isinstance(mapping, dict) or not all(
            isinstance(key, str) and isinstance(value, str)
            for key, value in mapping.items()
        ):
            raise ValueError("Field values must be a JSON object of string fields")
        rect = None
        if signature_rect:
            rect_values = json.loads(signature_rect)
            if not isinstance(rect_values, list) or len(rect_values) != 4:
                raise ValueError("Signature rectangle must contain four coordinates")
            rect = tuple(float(value) for value in rect_values)
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    content = await file.read(25 * 1024 * 1024)
    signature_content = await signature.read(5 * 1024 * 1024) if signature is not None else None
    try:
        result = edit_pdf(
            file.filename or "document.pdf",
            content,
            mapping,
            signature_png=signature_content,
            signature_page=signature_page,
            signature_rect=rect,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action="pdf_document.edited",
            resource_type="pdf_document",
            resource_id=None,
            details={
                "filename": file.filename,
                "page_count": result.page_count,
                "fields_filled": result.fields_filled,
                "signature_placed": result.signature_placed,
            },
        )
    )
    db.commit()
    safe_name = (file.filename or "edited.pdf").replace('"', "_")
    return StarletteResponse(
        content=result.content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="edited-{safe_name}"',
            "Content-Length": str(len(result.content)),
        },
    )
