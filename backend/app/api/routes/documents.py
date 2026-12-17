import hashlib
import io
import json
import logging
import math
import re
import zipfile
from datetime import UTC, datetime
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.responses import Response as StarletteResponse

from app.api.deps import get_current_user, require_company_role
from app.db.models import (
    Approval,
    AuditLog,
    Company,
    CompanyDocument,
    CompanyMember,
    CompanyRole,
    DocumentVersion,
    GeneratedDocument,
    GeneratedDocumentVersion,
    Tender,
    TenderDocument,
    User,
    VerifiedFact,
    new_id,
    utc_now,
)
from app.db.session import get_db
from app.schemas.documents import (
    ApprovalDecision,
    ApprovalRead,
    BidPackageCreate,
    GeneratedDocumentCreate,
    GeneratedDocumentRead,
    GeneratedDocumentVersionRead,
)
from app.services.bid_orchestrator import build_bid_readiness
from app.services.bid_package import bid_readiness_hash
from app.services.document_automation import (
    FieldValue,
    PDFFieldPlacement,
    analyze_docx_template,
    edit_pdf,
    fill_docx_template,
    render_pdf_page,
)
from app.services.document_generation import build_draft_docx
from app.services.document_provenance import validate_source_snapshot
from app.services.eligibility import is_current_document, is_current_verified_fact
from app.services.storage import (
    StorageObjectNotFound,
    StorageUnavailable,
    get_storage,
)
from app.services.tender_ai_analysis import locate_evidence_quote

router = APIRouter(tags=["document generation"])
logger = logging.getLogger(__name__)
READ_ROLES = {CompanyRole.owner, CompanyRole.admin, CompanyRole.editor, CompanyRole.viewer}
WRITE_ROLES = {CompanyRole.owner, CompanyRole.admin, CompanyRole.editor}
APPROVER_ROLES = {CompanyRole.owner, CompanyRole.admin}
MAX_BID_PACKAGE_BYTES = 100 * 1024 * 1024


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
    today = datetime.now(UTC).date()
    tender = (
        db.query(Tender).filter_by(id=payload.tender_id, company_id=company_id).one_or_none()
        if payload.tender_id
        else None
    )
    if payload.tender_id and tender is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tender not found")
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
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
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
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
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
                "sha256": version.sha256 if version else source_document.sha256,
                "source_locator": None,
                "page_number": None,
            }
            all_sources[("document", source_document.id)] = source
            section_sources.append(source)

        for tender_source in section.tender_sources:
            source_document = (
                db.query(TenderDocument)
                .join(Tender, Tender.id == TenderDocument.tender_id)
                .filter(
                    TenderDocument.id == tender_source.document_id,
                    TenderDocument.tender_id == payload.tender_id,
                    Tender.company_id == company_id,
                )
                .one_or_none()
            )
            if source_document is None or tender is None:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "Tender sources must belong to the selected company tender",
                )
            latest_document = (
                db.query(TenderDocument)
                .filter_by(
                    tender_id=tender.id,
                    document_type=source_document.document_type,
                )
                .order_by(TenderDocument.version_number.desc())
                .first()
            )
            if latest_document is None or latest_document.id != source_document.id:
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    "Tender sources must use the latest document version",
                )
            quote_span = locate_evidence_quote(
                source_document.extracted_text, tender_source.quote
            )
            matching_segments = [
                entry
                for entry in source_document.source_map
                if isinstance(entry, dict)
                and quote_span is not None
                and isinstance(entry.get("start"), int)
                and isinstance(entry.get("end"), int)
                and entry["start"] <= quote_span[0]
                and entry["end"] >= quote_span[1]
            ]
            if (
                source_document.extraction_status not in {"READY", "PARTIAL_OCR_REQUIRED"}
                or quote_span is None
                or (
                    tender_source.source_locator is not None
                    and not any(
                        entry.get("locator") == tender_source.source_locator
                        for entry in matching_segments
                    )
                )
                or (
                    tender_source.page_number is not None
                    and not any(
                        entry.get("page_number") == tender_source.page_number
                        for entry in matching_segments
                    )
                )
            ):
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "Tender source quotes and locations must match extracted tender evidence",
                )
            source = {
                "source_type": "tender_document",
                "id": source_document.id,
                "label": source_document.filename,
                "tender_id": tender.id,
                "version_number": source_document.version_number,
                "sha256": source_document.sha256,
                "source_locator": tender_source.source_locator,
                "page_number": tender_source.page_number,
                "quote": source_document.extracted_text[quote_span[0] : quote_span[1]],
            }
            all_sources[("tender_document", source_document.id)] = source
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


def _safe_package_filename(filename: str) -> str:
    basename = filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
    safe_name = re.sub(r"[\x00-\x1f<>:\"/\\|?*]", "_", basename).strip(" .")
    reserved_names = {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{index}" for index in range(1, 10)),
        *(f"LPT{index}" for index in range(1, 10)),
    }
    if not safe_name:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "A selected package document has an invalid filename",
        )
    if safe_name.split(".", 1)[0].upper() in reserved_names:
        safe_name = f"_{safe_name}"
    return safe_name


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
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "Generated document content not found",
        ) from exc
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
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "Generated document content not found",
        ) from exc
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


@router.post("/companies/{company_id}/tenders/{tender_id}/bid-package")
def download_bid_package(
    company_id: str,
    tender_id: str,
    payload: BidPackageCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    _require_company(db, company_id, user, roles=WRITE_ROLES)
    tender = (
        db.query(Tender)
        .filter_by(id=tender_id, company_id=company_id)
        .one_or_none()
    )
    if tender is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tender not found")
    readiness = build_bid_readiness(
        db,
        company_id=company_id,
        tender=tender,
        today=datetime.now(UTC).date(),
    )
    if readiness["readiness"] != "READY_FOR_HUMAN_REVIEW":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The bid package is blocked until workflow gaps are reviewed: "
            + "; ".join(readiness["blocking_gaps"]),
        )

    selected_pairs = [(item.source_type, item.source_id) for item in payload.items]
    if len(set(selected_pairs)) != len(selected_pairs):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "A source document cannot be added to the package more than once",
        )

    storage = get_storage()
    package_buffer = io.BytesIO()
    filenames: set[str] = set()
    total_bytes = 0
    selected_company_categories: set[str] = set()
    selected_generated_ids: set[str] = set()
    package_manifest: list[dict[str, object]] = []
    try:
        with zipfile.ZipFile(package_buffer, "w", compression=zipfile.ZIP_STORED) as archive:
            for item in payload.items:
                if item.source_type == "company_document":
                    source = (
                        db.query(CompanyDocument)
                        .filter_by(id=item.source_id, company_id=company_id)
                        .one_or_none()
                    )
                    if source is None:
                        raise HTTPException(
                            status.HTTP_404_NOT_FOUND,
                            "A selected company document was not found",
                        )
                    if not is_current_document(source, datetime.now(UTC).date()):
                        raise HTTPException(
                            status.HTTP_409_CONFLICT,
                            f"Company document {item.key} is not current and human-verified",
                        )
                    selected_company_categories.add(source.document_type)
                    storage_key = source.storage_key
                    filename = source.filename
                    category = source.document_type
                    version = str(source.updated_at)
                else:
                    source = (
                        db.query(GeneratedDocument)
                        .filter_by(id=item.source_id, company_id=company_id)
                        .one_or_none()
                    )
                    if source is None:
                        raise HTTPException(
                            status.HTTP_404_NOT_FOUND,
                            "A selected generated document was not found",
                        )
                    if source.tender_id not in {None, tender_id}:
                        raise HTTPException(
                            status.HTTP_422_UNPROCESSABLE_CONTENT,
                            f"Generated document {item.key} belongs to another tender",
                        )
                    if source.status != "approved":
                        raise HTTPException(
                            status.HTTP_409_CONFLICT,
                            f"Generated document {item.key} must be independently approved",
                        )
                    provenance = validate_source_snapshot(
                        db,
                        company_id=company_id,
                        document=source,
                        today=datetime.now(UTC).date(),
                    )
                    if not provenance["current"]:
                        raise HTTPException(
                            status.HTTP_409_CONFLICT,
                            f"Generated document {item.key} has missing or stale source provenance",
                        )
                    source_version = (
                        db.query(GeneratedDocumentVersion)
                        .filter_by(
                            company_id=company_id,
                            generated_document_id=source.id,
                            version_number=source.current_version,
                        )
                        .one_or_none()
                    )
                    if (
                        source_version is None
                        or source_version.content_hash != source.content_hash
                    ):
                        raise HTTPException(
                            status.HTTP_409_CONFLICT,
                            f"Generated document {item.key} has no matching approved version",
                        )
                    selected_generated_ids.add(source.id)
                    storage_key = source_version.storage_key
                    filename = f"{source.title}.docx"
                    category = None
                    version = source_version.version_number

                archive_name = _safe_package_filename(filename)
                normalized_name = archive_name.casefold()
                if normalized_name in filenames:
                    raise HTTPException(
                        status.HTTP_422_UNPROCESSABLE_CONTENT,
                        "Selected documents must have unique filenames in the package",
                    )
                filenames.add(normalized_name)
                try:
                    document_bytes = storage.get_bytes(storage_key)
                except StorageObjectNotFound as exc:
                    raise HTTPException(
                        status.HTTP_404_NOT_FOUND,
                        "A selected private document is unavailable",
                    ) from exc
                except StorageUnavailable as exc:
                    raise HTTPException(
                        status.HTTP_503_SERVICE_UNAVAILABLE,
                        "Private document storage is unavailable",
                    ) from exc
                expected_source_hash = (
                    source.sha256
                    if item.source_type == "company_document"
                    else source.content_hash
                )
                if hashlib.sha256(document_bytes).hexdigest() != expected_source_hash:
                    raise HTTPException(
                        status.HTTP_409_CONFLICT,
                        (
                            f"Selected document {item.key} no longer matches "
                            "its approved source version"
                        ),
                    )
                total_bytes += len(document_bytes)
                if total_bytes > MAX_BID_PACKAGE_BYTES:
                    raise HTTPException(
                        status.HTTP_413_CONTENT_TOO_LARGE,
                        "The selected bid package exceeds the 100 MiB limit",
                    )
                archive_info = zipfile.ZipInfo(
                    archive_name,
                    date_time=(1980, 1, 1, 0, 0, 0),
                )
                archive_info.compress_type = zipfile.ZIP_STORED
                archive.writestr(archive_info, document_bytes)
                package_manifest.append(
                    {
                        "key": item.key,
                        "source_type": item.source_type,
                        "source_id": source.id,
                        "filename": archive_name,
                        "category": category,
                        "version": version,
                        "content_sha256": hashlib.sha256(document_bytes).hexdigest(),
                    }
                )
    except zipfile.LargeZipFile as exc:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "The selected bid package exceeds the supported ZIP limits",
        ) from exc

    missing_categories = (
        set(readiness["required_company_document_categories"])
        - selected_company_categories
    )
    if missing_categories:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "The package is missing required current company evidence categories: "
            + ", ".join(sorted(missing_categories)),
        )
    approved_tender_document_ids = {
        row[0]
        for row in db.query(GeneratedDocument.id)
        .filter_by(company_id=company_id, tender_id=tender_id, status="approved")
        .all()
    }
    if not approved_tender_document_ids.issubset(selected_generated_ids):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Every independently approved tender-specific generated document must be included",
        )
    if not selected_generated_ids:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Include at least one independently approved generated bid document",
        )

    content = package_buffer.getvalue()
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action="bid_package.downloaded",
            resource_type="tender",
            resource_id=tender_id,
            details={
                "item_count": len(payload.items),
                "required_item_count": len(payload.required_item_keys),
                "source_types": sorted({item.source_type for item in payload.items}),
                "package_sha256": hashlib.sha256(content).hexdigest(),
                "package_manifest": package_manifest,
                "tender_updated_at": tender.updated_at.isoformat(),
                "readiness_snapshot_sha256": bid_readiness_hash(readiness),
            },
        )
    )
    db.commit()
    return StarletteResponse(
        content=content,
        media_type="application/zip",
        headers={
            "Content-Disposition": 'attachment; filename="bid-package.zip"',
            "Content-Length": str(len(content)),
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/companies/{company_id}/tenders/{tender_id}/bid-readiness")
def get_bid_readiness(
    company_id: str,
    tender_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    _require_company(db, company_id, user)
    tender = (
        db.query(Tender)
        .filter_by(id=tender_id, company_id=company_id)
        .one_or_none()
    )
    if tender is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tender not found")
    return build_bid_readiness(
        db,
        company_id=company_id,
        tender=tender,
        today=datetime.now(UTC).date(),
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


def _validated_field_values(
    db: Session,
    company_id: str,
    raw_values: object,
) -> dict[str, FieldValue]:
    if not isinstance(raw_values, dict):
        raise ValueError("Field values must be a JSON object")
    values: dict[str, FieldValue] = {}
    for key, raw in raw_values.items():
        if not isinstance(key, str) or not isinstance(raw, dict):
            raise ValueError("Each field value must include source and confirmation metadata")
        value = raw.get("value")
        source_kind = raw.get("source_kind")
        explicitly_confirmed = raw.get("explicitly_confirmed")
        if (
            not isinstance(value, str)
            or not value.strip()
            or len(value) > 2_000
            or explicitly_confirmed is not True
        ):
            raise ValueError(f"{key} must have a nonblank value and explicit human confirmation")
        if source_kind == "verified_company_fact":
            fact_id = raw.get("source_id")
            if not isinstance(fact_id, str):
                raise ValueError(f"{key} must identify its company fact source")
            fact = db.get(VerifiedFact, fact_id)
            if (
                fact is None
                or fact.company_id != company_id
                or not is_current_verified_fact(
                    db, fact, company_id, datetime.now(UTC).date()
                )
            ):
                raise ValueError(
                    f"{key} does not reference current verified evidence for this company"
                )
            evidence_text = fact.supporting_text or json.dumps(
                fact.normalized_value or fact.fact_value,
                ensure_ascii=False,
                sort_keys=True,
            )
            if value.casefold() not in evidence_text.casefold():
                raise ValueError(f"{key} value is not present in its verified source evidence")
            source_label = f"verified_company_fact:{fact.id}"
        elif source_kind == "human_confirmed":
            source_label = "human-confirmed input"
        else:
            raise ValueError(f"{key} has an unsupported evidence source")
        values[key] = FieldValue(
            value=value.strip(),
            source_kind=source_kind,
            source_label=source_label,
            explicitly_confirmed=True,
        )
    return values


def _json_string_set(raw: str, label: str) -> set[str]:
    try:
        values = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{label} must be a JSON array") from exc
    if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
        raise ValueError(f"{label} must be a JSON array of strings")
    return set(values)


def _coordinates(raw: object, label: str) -> tuple[float, float, float, float]:
    if not isinstance(raw, list) or len(raw) != 4:
        raise ValueError(f"{label} must contain four coordinates")
    values = [float(value) for value in raw]
    if not all(math.isfinite(value) for value in values):
        raise ValueError(f"{label} coordinates must be finite numbers")
    return values[0], values[1], values[2], values[3]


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
                "field_type": field.field_type,
                "semantic_key": field.semantic_key,
                "prepopulated": field.prepopulated,
                "requires_human_confirmation": field.requires_human_confirmation,
                "review_excerpt": field.review_excerpt,
            }
            for field in analysis.fields
        ],
        "missing_fields": analysis.missing_fields,
        "prepopulated_fields": analysis.prepopulated_fields,
        "declarations_requiring_confirmation": analysis.declarations_requiring_confirmation,
    }


@router.post("/companies/{company_id}/document-automation/fill-docx")
async def fill_docx_template_endpoint(
    company_id: str,
    file: UploadFile = File(...),
    values: str = Form("{}"),
    confirmed_declarations: str = Form("[]"),
    clear_prepopulated: str = Form("[]"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    _require_company(db, company_id, user, roles=WRITE_ROLES)
    try:
        mapping = _validated_field_values(db, company_id, json.loads(values))
        confirmations = _json_string_set(confirmed_declarations, "Declaration confirmations")
        cleared = _json_string_set(clear_prepopulated, "Pre-populated field clearing")
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    content = await file.read(25 * 1024 * 1024)
    try:
        template_analysis = analyze_docx_template(file.filename or "template.docx", content)
        known_fields = {field.key for field in template_analysis.fields}
        if not set(mapping).issubset(known_fields):
            raise ValueError("Field map contains keys that are not in this template")
        if confirmations:
            member = (
                db.query(CompanyMember)
                .filter_by(company_id=company_id, user_id=user.id)
                .one_or_none()
            )
            if member is None or member.role not in {CompanyRole.owner, CompanyRole.admin}:
                raise ValueError("Only a company owner or admin can confirm legal declarations")
        filled, analysis = fill_docx_template(
            file.filename or "template.docx",
            content,
            mapping,
            confirmed_declarations=confirmations,
            clear_prepopulated=cleared,
        )
    except (ValueError, KeyError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    unresolved = sorted(set(analysis.missing_fields + analysis.prepopulated_fields))
    if unresolved:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The document is still incomplete; map or explicitly clear every listed field: "
            + ", ".join(unresolved),
        )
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
                "source_kinds": sorted({value.source_kind for value in mapping.values()}),
                "confirmed_declaration_count": len(confirmations),
                "cleared_prepopulated_count": len(cleared),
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
    placements: str = Form("[]"),
    signature_authorized: bool = Form(False),
    signature_page: int | None = Form(None),
    signature_rect: str | None = Form(None),
    signature: UploadFile | None = File(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    _require_company(db, company_id, user, roles=WRITE_ROLES)
    try:
        raw_fields = json.loads(field_values)
        field_mapping = _validated_field_values(db, company_id, raw_fields)
        raw_placements = json.loads(placements)
        if not isinstance(raw_placements, list):
            raise ValueError("PDF placements must be a JSON array")
        placement_mapping: dict[str, FieldValue] = {}
        for item in raw_placements:
            if not isinstance(item, dict) or not isinstance(item.get("key"), str):
                raise ValueError("Each PDF placement must have a field key")
            placement_mapping[item["key"]] = FieldValue(
                value=item.get("value", ""),
                source_kind=item.get("source_kind", ""),
                source_label="",
                explicitly_confirmed=item.get("explicitly_confirmed") is True,
            )
        verified_placements = _validated_field_values(
            db,
            company_id,
            {
                key: {
                    "value": value.value,
                    "source_kind": value.source_kind,
                    "explicitly_confirmed": value.explicitly_confirmed,
                    "source_id": next(
                        (
                            item.get("source_id")
                            for item in raw_placements
                            if item.get("key") == key
                        ),
                        None,
                    ),
                }
                for key, value in placement_mapping.items()
            },
        )
        pdf_placements = []
        for item in raw_placements:
            key = item["key"]
            if key not in verified_placements:
                raise ValueError(f"{key} placement has no verified or explicitly confirmed value")
            page_number = item.get("page_number")
            if not isinstance(page_number, int):
                raise ValueError(f"{key} placement needs a page and four coordinates")
            pdf_placements.append(
                PDFFieldPlacement(
                    key=key,
                    page_number=page_number,
                    rectangle=_coordinates(item.get("rectangle"), f"{key} placement"),
                    value=verified_placements[key].value,
                )
            )
        rect = None
        if signature_rect:
            rect = _coordinates(json.loads(signature_rect), "Signature rectangle")
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    content = await file.read(25 * 1024 * 1024 + 1)
    if len(content) > 25 * 1024 * 1024:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "The PDF exceeds the 25 MiB limit")
    signature_content = await signature.read(5 * 1024 * 1024 + 1) if signature is not None else None
    if signature_content is not None and len(signature_content) > 5 * 1024 * 1024:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "The signature image exceeds the 5 MiB limit",
        )
    if signature is not None and not signature_authorized:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Explicit signatory authorization is required before signature placement",
        )
    if signature is not None:
        member = (
            db.query(CompanyMember)
            .filter_by(company_id=company_id, user_id=user.id)
            .one_or_none()
        )
        if member is None or member.role not in {CompanyRole.owner, CompanyRole.admin}:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Only a company owner or admin can authorize signature placement",
            )
    try:
        result = edit_pdf(
            content,
            {key: value.value for key, value in field_mapping.items()},
            placements=pdf_placements,
            signature_png=signature_content,
            signature_page=signature_page,
            signature_rect=rect,
            signature_authorized=signature_authorized,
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
                "signature_authorized": signature_authorized if result.signature_placed else False,
                "signature_page": result.signature_page,
                "signature_rectangle": result.signature_rectangle,
                "rendered_page_count": result.rendered_page_count,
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


@router.post("/companies/{company_id}/document-automation/preview-pdf")
async def preview_pdf_page_endpoint(
    company_id: str,
    file: UploadFile = File(...),
    page_number: int = Form(1),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    _require_company(db, company_id, user)
    content = await file.read(25 * 1024 * 1024 + 1)
    if len(content) > 25 * 1024 * 1024:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "The PDF exceeds the 25 MiB limit")
    try:
        png, page_count, widgets, page_size = render_pdf_page(
            content,
            page_number,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action="pdf_document.previewed",
            resource_type="pdf_document",
            resource_id=None,
            details={"page_number": page_number, "page_count": page_count},
        )
    )
    db.commit()
    return StarletteResponse(
        content=png,
        media_type="image/png",
        headers={
            "X-PDF-Page-Count": str(page_count),
            "X-PDF-Page-Size": json.dumps(page_size),
            "X-PDF-Widgets": json.dumps(widgets, separators=(",", ":")),
        },
    )
