import hashlib
import logging
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.responses import Response as StarletteResponse

from app.api.deps import get_current_user, require_company_role
from app.core.config import get_settings
from app.schemas.eligibility import RequirementUpdate
from app.db.models import (
    AuditLog,
    Company,
    CompanyRole,
    Corrigendum,
    AIUsageRecord,
    Requirement,
    Tender,
    TenderDocument,
    User,
    new_id,
    utc_now,
)
from app.db.session import get_db
from app.schemas.tenders import (
    AIAnalysisRead,
    AIAnalysisRequest,
    AnalysisCandidate,
    CorrigendumCreate,
    CorrigendumRead,
    RequirementCreate,
    RequirementKind,
    RequirementRead,
    TenderAnalysis,
    TenderCreate,
    TenderDocumentRead,
    TenderDocumentType,
    TenderExtractionRead,
    TenderRead,
    TenderStatus,
    TenderUpdate,
)
from app.services.tender_ai_analysis import (
    AIAnalysisInvalidResponse,
    AIAnalysisUnavailable,
    analyze_tender_text,
    estimate_cost_microusd,
    locate_evidence_quote,
)
from app.services.document_ingestion import (
    InvalidDocumentContent,
    OCRProcessingError,
    OCRUnavailable,
    UploadTooLarge,
    ValidatedUpload,
    extract_document_text,
    read_and_validate_upload,
)
from app.services.malware_scanner import (
    MalwareDetected,
    ScannerUnavailable,
    scan_uploaded_content,
)
from app.services.storage import (
    StorageObjectNotFound,
    StorageUnavailable,
    get_storage,
)

router = APIRouter(tags=["tender intelligence"])
logger = logging.getLogger(__name__)
TENDER_WRITE_ROLES = {CompanyRole.owner, CompanyRole.admin, CompanyRole.editor}
TENDER_READ_ROLES = TENDER_WRITE_ROLES | {CompanyRole.viewer}
REQUIREMENT_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("financial", ("turnover", "annual average", "net worth", "financial capacity")),
    ("eligibility", ("eligibility criteria", "eligible bidder", "years of experience")),
    ("bid_security", ("emd", "earnest money", "bid security", "performance security")),
    ("technical", ("technical specification", "technical qualification", "oem authorization")),
    ("delivery", ("delivery period", "delivery schedule", "installation period")),
    ("warranty", ("warranty period", "comprehensive warranty", "defect liability")),
    ("preference", ("msme preference", "make in india", "purchase preference")),
)


def _require_company(
    db: Session,
    company_id: str,
    user: User,
    *,
    write: bool = False,
) -> Company:
    allowed = TENDER_WRITE_ROLES if write else TENDER_READ_ROLES
    require_company_role(db, company_id, user.id, allowed)
    company = db.get(Company, company_id)
    if company is None or company.is_archived:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")
    return company


def _get_tender(db: Session, company_id: str, tender_id: str) -> Tender:
    tender = (
        db.query(Tender)
        .filter_by(id=tender_id, company_id=company_id)
        .one_or_none()
    )
    if tender is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tender not found")
    return tender


def _audit(
    db: Session,
    *,
    user: User,
    tender: Tender,
    action: str,
    resource_type: str,
    resource_id: str,
    details: dict[str, object] | None = None,
) -> None:
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=tender.company_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            details=details or {},
        )
    )


def _read_tender_upload(upload: UploadFile) -> ValidatedUpload:
    try:
        return read_and_validate_upload(
            upload.file,
            upload.filename,
            get_settings().max_upload_bytes,
        )
    except UploadTooLarge as exc:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, str(exc)) from exc
    except InvalidDocumentContent as exc:
        raise HTTPException(HTTPStatus.UNPROCESSABLE_ENTITY, str(exc)) from exc
    finally:
        upload.file.close()


def _download_response(document: TenderDocument) -> Response:
    try:
        content = get_storage().get_bytes(document.storage_key)
    except StorageObjectNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tender document content not found") from exc
    except StorageUnavailable as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Private document storage is unavailable",
        ) from exc
    safe_ascii_name = document.filename.encode("ascii", "ignore").decode("ascii") or "document"
    safe_ascii_name = safe_ascii_name.replace('"', "_").replace("\\", "_")
    disposition = (
        f'attachment; filename="{safe_ascii_name}"; '
        f"filename*=UTF-8''{quote(document.filename, safe='')}"
    )
    return StarletteResponse(
        content=content,
        media_type=document.content_type,
        headers={"Content-Disposition": disposition, "Content-Length": str(len(content))},
    )


@router.get("/companies/{company_id}/tenders", response_model=list[TenderRead])
def list_tenders(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Tender]:
    _require_company(db, company_id, user)
    return (
        db.query(Tender)
        .filter_by(company_id=company_id)
        .order_by(Tender.updated_at.desc(), Tender.created_at.desc())
        .all()
    )


@router.post(
    "/companies/{company_id}/tenders",
    response_model=TenderRead,
    status_code=status.HTTP_201_CREATED,
)
def create_tender(
    company_id: str,
    payload: TenderCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Tender:
    _require_company(db, company_id, user, write=True)
    tender = Tender(
        company_id=company_id,
        external_id=payload.external_id,
        title=payload.title,
        buyer=payload.buyer,
        category=payload.category,
        description=payload.description,
        status=payload.status.value,
        source_url=payload.source_url,
        published_at=payload.published_at,
        closing_at=payload.closing_at,
        created_by=user.id,
    )
    db.add(tender)
    try:
        db.flush()
        _audit(
            db,
            user=user,
            tender=tender,
            action="tender.created",
            resource_type="tender",
            resource_id=tender.id,
            details={"external_id": tender.external_id},
        )
        db.commit()
        db.refresh(tender)
    except IntegrityError as exc:
        db.rollback()
        duplicate = (
            db.query(Tender.id)
            .filter_by(company_id=company_id, external_id=payload.external_id)
            .first()
        )
        if duplicate:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "A tender with this reference already exists in this company",
            ) from exc
        logger.exception("Could not save tender", extra={"company_id": company_id})
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Tender metadata could not be saved",
        ) from exc
    return tender


@router.get(
    "/companies/{company_id}/tenders/{tender_id}",
    response_model=TenderRead,
)
def get_tender(
    company_id: str,
    tender_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Tender:
    _require_company(db, company_id, user)
    return _get_tender(db, company_id, tender_id)


@router.patch(
    "/companies/{company_id}/tenders/{tender_id}",
    response_model=TenderRead,
)
def update_tender(
    company_id: str,
    tender_id: str,
    payload: TenderUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Tender:
    _require_company(db, company_id, user, write=True)
    tender = _get_tender(db, company_id, tender_id)
    changes = payload.model_dump(exclude_unset=True)
    if "status" in changes and changes["status"] is not None:
        changes["status"] = changes["status"].value
    for field, value in changes.items():
        setattr(tender, field, value)
    tender.updated_at = utc_now()
    _audit(
        db,
        user=user,
        tender=tender,
        action="tender.updated",
        resource_type="tender",
        resource_id=tender.id,
        details={"fields": sorted(changes)},
    )
    db.commit()
    db.refresh(tender)
    return tender


@router.post(
    "/companies/{company_id}/tenders/{tender_id}/documents",
    response_model=TenderDocumentRead,
    status_code=status.HTTP_201_CREATED,
)
def upload_tender_document(
    company_id: str,
    tender_id: str,
    document_type: TenderDocumentType = Form(...),
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TenderDocument:
    _require_company(db, company_id, user, write=True)
    tender = _get_tender(db, company_id, tender_id)
    upload = _read_tender_upload(file)
    try:
        scan_uploaded_content(upload.content)
    except MalwareDetected as exc:
        raise HTTPException(HTTPStatus.UNPROCESSABLE_ENTITY, str(exc)) from exc
    except ScannerUnavailable as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "The required malware scanning service is unavailable",
        ) from exc
    sha256 = hashlib.sha256(upload.content).hexdigest()
    if db.query(TenderDocument.id).filter_by(tender_id=tender.id, sha256=sha256).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "This file already exists for this tender")

    version_number = (
        db.query(func.max(TenderDocument.version_number))
        .filter_by(tender_id=tender.id, document_type=document_type.value)
        .scalar()
        or 0
    ) + 1
    document_id = new_id()
    storage_key = f"tenders/{company_id}/{tender.id}/documents/{document_id}"
    try:
        extraction = extract_document_text(
            upload.filename,
            upload.content,
            get_settings(),
        )
        get_storage().put_bytes(storage_key, upload.content, upload.content_type)
    except InvalidDocumentContent as exc:
        raise HTTPException(HTTPStatus.UNPROCESSABLE_ENTITY, str(exc)) from exc
    except OCRUnavailable as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    except OCRProcessingError as exc:
        raise HTTPException(HTTPStatus.UNPROCESSABLE_ENTITY, str(exc)) from exc
    except StorageUnavailable as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Private document storage is unavailable",
        ) from exc

    document = TenderDocument(
        id=document_id,
        tender_id=tender.id,
        filename=upload.filename,
        storage_key=storage_key,
        document_type=document_type.value,
        content_type=upload.content_type,
        size_bytes=len(upload.content),
        sha256=sha256,
        version_number=version_number,
        extraction_status=extraction.status,
        extraction_method=extraction.method,
        extracted_text=extraction.extracted_text,
        source_map=extraction.source_map,
        character_count=extraction.character_count,
        uploaded_by=user.id,
    )
    db.add(document)
    try:
        db.flush()
        tender.updated_at = utc_now()
        _audit(
            db,
            user=user,
            tender=tender,
            action="tender_document.uploaded",
            resource_type="tender_document",
            resource_id=document.id,
            details={
                "document_type": document.document_type,
                "version": version_number,
                "extraction_status": extraction.status,
            },
        )
        db.commit()
        db.refresh(document)
    except SQLAlchemyError as exc:
        logger.exception(
            "Could not save tender document metadata",
            extra={"company_id": company_id, "tender_id": tender.id},
        )
        db.rollback()
        try:
            get_storage().delete(storage_key)
        except StorageUnavailable:
            logger.exception(
                "Could not remove tender object after database failure",
                extra={"company_id": company_id, "tender_id": tender.id},
            )
        try:
            duplicate = (
                db.query(TenderDocument.id)
                .filter_by(tender_id=tender.id, sha256=sha256)
                .first()
            )
        except SQLAlchemyError as lookup_error:
            logger.exception(
                "Could not check tender document duplicate",
                extra={"company_id": company_id, "tender_id": tender.id},
            )
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "Tender document metadata could not be saved",
            ) from lookup_error
        if duplicate:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "This file already exists for this tender",
            ) from exc
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Tender document metadata could not be saved",
        ) from exc
    return document


@router.get(
    "/companies/{company_id}/tenders/{tender_id}/documents",
    response_model=list[TenderDocumentRead],
)
def list_tender_documents(
    company_id: str,
    tender_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[TenderDocument]:
    _require_company(db, company_id, user)
    tender = _get_tender(db, company_id, tender_id)
    return (
        db.query(TenderDocument)
        .filter_by(tender_id=tender.id)
        .order_by(TenderDocument.document_type, TenderDocument.version_number.desc())
        .all()
    )


@router.get(
    "/companies/{company_id}/tenders/{tender_id}/documents/{document_id}/extraction",
    response_model=TenderExtractionRead,
)
def get_tender_document_extraction(
    company_id: str,
    tender_id: str,
    document_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TenderExtractionRead:
    _require_company(db, company_id, user)
    tender = _get_tender(db, company_id, tender_id)
    document = (
        db.query(TenderDocument)
        .filter_by(id=document_id, tender_id=tender.id)
        .one_or_none()
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tender document not found")
    return TenderExtractionRead(
        document_id=document.id,
        extraction_status=document.extraction_status,
        extraction_method=document.extraction_method,
        extracted_text=document.extracted_text,
        source_map=document.source_map,
        character_count=document.character_count,
    )


@router.get(
    "/companies/{company_id}/tenders/{tender_id}/documents/{document_id}/download",
    response_model=None,
)
def download_tender_document(
    company_id: str,
    tender_id: str,
    document_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    _require_company(db, company_id, user)
    tender = _get_tender(db, company_id, tender_id)
    document = (
        db.query(TenderDocument)
        .filter_by(id=document_id, tender_id=tender.id)
        .one_or_none()
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tender document not found")
    return _download_response(document)


@router.get(
    "/companies/{company_id}/tenders/{tender_id}/requirements",
    response_model=list[RequirementRead],
)
def list_tender_requirements(
    company_id: str,
    tender_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Requirement]:
    _require_company(db, company_id, user)
    tender = _get_tender(db, company_id, tender_id)
    return (
        db.query(Requirement)
        .filter_by(tender_id=tender.id)
        .order_by(Requirement.kind, Requirement.id)
        .all()
    )


@router.post(
    "/companies/{company_id}/tenders/{tender_id}/requirements",
    response_model=RequirementRead,
    status_code=status.HTTP_201_CREATED,
)
def create_tender_requirement(
    company_id: str,
    tender_id: str,
    payload: RequirementCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Requirement:
    _require_company(db, company_id, user, write=True)
    tender = _get_tender(db, company_id, tender_id)
    if payload.source_document_id:
        source_document = (
            db.query(TenderDocument.id)
            .filter_by(id=payload.source_document_id, tender_id=tender.id)
            .first()
        )
        if source_document is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Tender source document not found")
    requirement = Requirement(
        tender_id=tender.id,
        kind=payload.kind.value,
        description=payload.description,
        source_document_id=payload.source_document_id,
        source_evidence=payload.source_evidence,
        is_mandatory=payload.is_mandatory,
        evaluation_rule=(
            payload.evaluation_rule.model_dump(mode="json")
            if payload.evaluation_rule is not None
            else None
        ),
    )
    db.add(requirement)
    db.flush()
    _audit(
        db,
        user=user,
        tender=tender,
        action="tender_requirement.created",
        resource_type="tender_requirement",
        resource_id=requirement.id,
        details={"kind": requirement.kind, "source_document_id": requirement.source_document_id},
    )
    db.commit()
    db.refresh(requirement)
    return requirement


@router.patch(
    "/companies/{company_id}/tenders/{tender_id}/requirements/{requirement_id}",
    response_model=RequirementRead,
)
def update_tender_requirement(
    company_id: str,
    tender_id: str,
    requirement_id: str,
    payload: RequirementUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Requirement:
    _require_company(db, company_id, user, write=True)
    tender = _get_tender(db, company_id, tender_id)
    requirement = (
        db.query(Requirement)
        .filter_by(id=requirement_id, tender_id=tender.id)
        .one_or_none()
    )
    if requirement is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tender requirement not found")
    changes = payload.model_dump(exclude_unset=True)
    if "evaluation_rule" in changes and payload.evaluation_rule is not None:
        changes["evaluation_rule"] = payload.evaluation_rule.model_dump(mode="json")
    for field, value in changes.items():
        setattr(requirement, field, value)
    _audit(
        db,
        user=user,
        tender=tender,
        action="tender_requirement.rule_updated",
        resource_type="tender_requirement",
        resource_id=requirement.id,
        details={"fields": sorted(changes)},
    )
    db.commit()
    db.refresh(requirement)
    return requirement


@router.delete(
    "/companies/{company_id}/tenders/{tender_id}/requirements/{requirement_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_tender_requirement(
    company_id: str,
    tender_id: str,
    requirement_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    _require_company(db, company_id, user, write=True)
    tender = _get_tender(db, company_id, tender_id)
    requirement = (
        db.query(Requirement)
        .filter_by(id=requirement_id, tender_id=tender.id)
        .one_or_none()
    )
    if requirement is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tender requirement not found")
    db.delete(requirement)
    _audit(
        db,
        user=user,
        tender=tender,
        action="tender_requirement.deleted",
        resource_type="tender_requirement",
        resource_id=requirement.id,
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/companies/{company_id}/tenders/{tender_id}/corrigenda",
    response_model=list[CorrigendumRead],
)
def list_corrigenda(
    company_id: str,
    tender_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Corrigendum]:
    _require_company(db, company_id, user)
    tender = _get_tender(db, company_id, tender_id)
    return (
        db.query(Corrigendum)
        .filter_by(tender_id=tender.id)
        .order_by(Corrigendum.published_at.desc(), Corrigendum.created_at.desc())
        .all()
    )


@router.post(
    "/companies/{company_id}/tenders/{tender_id}/corrigenda",
    response_model=CorrigendumRead,
    status_code=status.HTTP_201_CREATED,
)
def create_corrigendum(
    company_id: str,
    tender_id: str,
    payload: CorrigendumCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Corrigendum:
    _require_company(db, company_id, user, write=True)
    tender = _get_tender(db, company_id, tender_id)
    content_hash = payload.content_hash
    if payload.source_document_id:
        source_document = (
            db.query(TenderDocument)
            .filter_by(id=payload.source_document_id, tender_id=tender.id)
            .one_or_none()
        )
        if source_document is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Corrigendum source document not found")
        if content_hash is not None and content_hash != source_document.sha256:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "Corrigendum content hash must match the linked source document",
            )
        content_hash = source_document.sha256
    corrigendum = Corrigendum(
        tender_id=tender.id,
        external_id=payload.external_id,
        title=payload.title,
        summary=payload.summary,
        published_at=payload.published_at,
        revised_closing_at=payload.revised_closing_at,
        source_url=payload.source_url,
        source_document_id=payload.source_document_id,
        content_hash=content_hash,
        created_by=user.id,
    )
    db.add(corrigendum)
    if payload.revised_closing_at is not None:
        tender.closing_at = payload.revised_closing_at
    tender.updated_at = utc_now()
    try:
        db.flush()
        _audit(
            db,
            user=user,
            tender=tender,
            action="tender.corrigendum_recorded",
            resource_type="corrigendum",
            resource_id=corrigendum.id,
            details={
                "external_id": corrigendum.external_id,
                "revised_closing_at": (
                    corrigendum.revised_closing_at.isoformat()
                    if corrigendum.revised_closing_at
                    else None
                ),
            },
        )
        db.commit()
        db.refresh(corrigendum)
    except IntegrityError as exc:
        db.rollback()
        duplicate = (
            db.query(Corrigendum.id)
            .filter_by(tender_id=tender.id, external_id=payload.external_id)
            .first()
        )
        if duplicate:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "This corrigendum reference is already recorded",
            ) from exc
        logger.exception(
            "Could not save corrigendum",
            extra={"company_id": company_id, "tender_id": tender.id},
        )
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Corrigendum metadata could not be saved",
        ) from exc
    return corrigendum


@router.get(
    "/companies/{company_id}/tenders/{tender_id}/analysis",
    response_model=TenderAnalysis,
)
def analyze_tender(
    company_id: str,
    tender_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TenderAnalysis:
    _require_company(db, company_id, user)
    tender = _get_tender(db, company_id, tender_id)
    documents = (
        db.query(TenderDocument)
        .filter_by(tender_id=tender.id)
        .order_by(TenderDocument.created_at)
        .all()
    )
    requirements_count = (
        db.query(func.count(Requirement.id)).filter_by(tender_id=tender.id).scalar() or 0
    )
    corrigenda_count = (
        db.query(func.count(Corrigendum.id)).filter_by(tender_id=tender.id).scalar() or 0
    )
    source_gaps: list[str] = []
    if not tender.source_url:
        source_gaps.append("Add the official tender source URL.")
    if not tender.buyer:
        source_gaps.append("Confirm the buyer or procuring organization.")
    if tender.closing_at is None:
        source_gaps.append("Confirm the current bid closing date.")
    if not documents:
        source_gaps.append("Upload the official tender notice and supporting documents.")
    if requirements_count == 0:
        source_gaps.append("Review the documents and record confirmed requirements.")

    candidate_requirements: list[AnalysisCandidate] = []
    seen_candidates: set[tuple[str, str, str]] = set()
    documents_requiring_ocr: list[str] = []
    extracted_document_count = 0
    for document in documents:
        if document.extraction_status in {"OCR_REQUIRED", "PARTIAL_OCR_REQUIRED"}:
            documents_requiring_ocr.append(
                f"{document.filename} ({document.extraction_status})"
            )
        if document.character_count == 0:
            if document.extraction_status != "READY":
                source_gaps.append(f"No searchable text is available for {document.filename}.")
            continue
        extracted_document_count += 1
        for source in document.source_map:
            start = source.get("start")
            end = source.get("end")
            if not isinstance(start, int) or not isinstance(end, int):
                continue
            segment = document.extracted_text[start:end]
            for line in segment.splitlines():
                quote_text = line.strip()
                if not quote_text:
                    continue
                normalized = quote_text.casefold()
                for kind, keywords in REQUIREMENT_KEYWORDS:
                    if not any(keyword in normalized for keyword in keywords):
                        continue
                    key = (kind, document.id, quote_text.casefold())
                    if key in seen_candidates:
                        continue
                    seen_candidates.add(key)
                    candidate_requirements.append(
                        AnalysisCandidate(
                            kind=RequirementKind(kind),
                            description=quote_text[:1000],
                            source_document_id=document.id,
                            source_filename=document.filename,
                            source_locator=source.get("locator"),
                            page_number=source.get("page_number"),
                            evidence_quote=quote_text[:1000],
                        )
                    )
                    if len(candidate_requirements) >= 100:
                        break
                if len(candidate_requirements) >= 100:
                    break
            if len(candidate_requirements) >= 100:
                break
        if len(candidate_requirements) >= 100:
            break
    now = datetime.now(timezone.utc)
    if tender.status == TenderStatus.open.value and tender.closing_at is not None:
        closing_at = tender.closing_at
        if closing_at.tzinfo is None:
            closing_at = closing_at.replace(tzinfo=timezone.utc)
        if closing_at <= now:
            source_gaps.append("The recorded closing date has passed; verify the tender status.")

    return TenderAnalysis(
        tender=TenderRead.model_validate(tender),
        document_count=len(documents),
        extracted_document_count=extracted_document_count,
        documents_requiring_ocr=documents_requiring_ocr,
        requirement_count=requirements_count,
        corrigendum_count=corrigenda_count,
        candidate_requirements=candidate_requirements,
        source_gaps=source_gaps,
        analysis_method="local_keyword_scan_v1",
        limitations=[
            "Keyword matches are review candidates, not verified eligibility or legal conclusions.",
            "The scan only uses text extracted from uploaded documents; scanned content may be incomplete.",
            "Tender data and corrigenda are entered by users; no live GeM import or source verification occurs.",
        ],
    )


@router.post(
    "/companies/{company_id}/tenders/{tender_id}/ai-analysis",
    response_model=AIAnalysisRead,
)
def analyze_tender_with_ai(
    company_id: str,
    tender_id: str,
    payload: AIAnalysisRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AIAnalysisRead:
    settings = get_settings()
    if not settings.ai_enabled:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Provider-backed analysis is disabled by the operator",
        )
    tender = _get_tender(db, company_id, tender_id)
    document = (
        db.query(TenderDocument)
        .filter_by(id=payload.tender_document_id, tender_id=tender.id)
        .one_or_none()
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tender document not found")
    latest_version = (
        db.query(func.max(TenderDocument.version_number))
        .filter_by(tender_id=tender.id, document_type=document.document_type)
        .scalar()
    )
    if document.version_number != latest_version:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "AI analysis only accepts the current document version",
        )
    if (
        document.extraction_status not in {"READY", "PARTIAL_OCR_REQUIRED"}
        or not document.extracted_text.strip()
    ):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "The selected document does not have usable extracted text",
        )
    if len(document.extracted_text) > settings.ai_max_input_characters:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "The selected document exceeds the configured AI input limit",
        )

    month_start = datetime.now(timezone.utc).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )
    stale_before = datetime.now(timezone.utc) - timedelta(minutes=10)
    db.query(AIUsageRecord).filter(
        AIUsageRecord.company_id == company_id,
        AIUsageRecord.task_type == "tender_analysis_reservation",
        AIUsageRecord.created_at < stale_before,
    ).update(
        {"task_type": "tender_analysis_failed"},
        synchronize_session=False,
    )
    db.query(Company.id).filter_by(id=company_id).with_for_update().one()
    used_tokens = (
        db.query(
            func.coalesce(
                func.sum(AIUsageRecord.input_tokens + AIUsageRecord.output_tokens),
                0,
            )
        )
        .filter(
            AIUsageRecord.company_id == company_id,
            AIUsageRecord.task_type.in_(
                {
                    "tender_analysis",
                    "tender_analysis_failed",
                    "tender_analysis_reservation",
                }
            ),
            AIUsageRecord.created_at >= month_start,
        )
        .scalar()
        or 0
    )
    reserved_tokens = (
        len(document.extracted_text.encode("utf-8"))
        + 4_096
        + settings.ai_max_output_tokens
    )
    if used_tokens + reserved_tokens > settings.ai_monthly_token_limit:
        db.rollback()
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "The company's configured monthly AI token budget is exhausted",
        )

    reservation = AIUsageRecord(
        id=new_id(),
        company_id=company_id,
        provider_id=None,
        model_id=settings.gemini_model,
        task_type="tender_analysis_reservation",
        input_tokens=reserved_tokens,
        output_tokens=0,
        estimated_cost_microusd=None,
        request_id=new_id(),
    )
    db.add(reservation)
    db.commit()
    try:
        result = analyze_tender_text(
            text=document.extracted_text,
            filename=document.filename,
            settings=settings,
        )
        candidates: list[AnalysisCandidate] = []
        for candidate in result.output.candidate_requirements:
            span = locate_evidence_quote(document.extracted_text, candidate.evidence_quote)
            if span is None:
                raise AIAnalysisInvalidResponse(
                    "The AI provider returned a quote that is not present in the source"
                )
            start, end = span
            source = next(
                (
                    item
                    for item in document.source_map
                    if isinstance(item.get("start"), int)
                    and isinstance(item.get("end"), int)
                    and item["start"] <= start
                    and end <= item["end"]
                ),
                None,
            )
            if source is None:
                raise AIAnalysisInvalidResponse(
                    "The AI provider returned a quote without a verifiable source locator"
                )
            candidates.append(
                AnalysisCandidate(
                    kind=candidate.kind,
                    description=candidate.description,
                    source_document_id=document.id,
                    source_filename=document.filename,
                    source_locator=source.get("locator"),
                    page_number=source.get("page_number"),
                    evidence_quote=candidate.evidence_quote,
                )
            )
    except AIAnalysisUnavailable as exc:
        reservation.task_type = "tender_analysis_failed"
        db.commit()
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "The configured AI provider is unavailable",
        ) from exc
    except AIAnalysisInvalidResponse as exc:
        reservation.task_type = "tender_analysis_failed"
        db.commit()
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            str(exc),
        ) from exc

    cost = estimate_cost_microusd(
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        input_price_per_million=settings.ai_input_price_microusd_per_million,
        output_price_per_million=settings.ai_output_price_microusd_per_million,
    )
    reservation.task_type = "tender_analysis"
    reservation.input_tokens = result.input_tokens
    reservation.output_tokens = result.output_tokens
    reservation.estimated_cost_microusd = cost
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action="tender.ai_analysis_completed",
            resource_type="tender_document",
            resource_id=document.id,
            details={
                "model_id": settings.gemini_model,
                "candidate_count": len(candidates),
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
                "estimated_cost_microusd": cost,
            },
        )
    )
    db.commit()
    return AIAnalysisRead(
        model_id=settings.gemini_model,
        candidate_requirements=candidates,
        source_gaps=result.output.source_gaps,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        estimated_cost_microusd=cost,
    )
