import hashlib
import logging
from datetime import date, datetime, timezone
from http import HTTPStatus
from pathlib import PurePosixPath
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy import func, or_
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.responses import Response as StarletteResponse

from app.api.deps import get_current_user, require_company_role
from app.core.config import get_settings
from app.db.models import (
    AuditLog,
    Company,
    CompanyDocument,
    CompanyDocumentRequirement,
    CompanyRole,
    DocumentExtraction,
    DocumentVersion,
    FactRevision,
    FactStatus,
    User,
    VerifiedFact,
    new_id,
    utc_now,
)
from app.db.session import get_db
from app.schemas.vault import (
    DocumentCategory,
    DocumentReview,
    DocumentExtractionRead,
    DocumentRead,
    DocumentRequirementRead,
    DocumentVersionRead,
    FactCreate,
    FactRevisionRead,
    FactReviewStatus,
    FactUpdate,
    VaultCompletenessRead,
    VerifiedFactRead,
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

router = APIRouter(tags=["company vault"])
logger = logging.getLogger(__name__)
VAULT_WRITE_ROLES = {CompanyRole.owner, CompanyRole.admin, CompanyRole.editor}


def _require_company(
    db: Session,
    company_id: str,
    user: User,
    *,
    write: bool = False,
) -> Company:
    allowed = VAULT_WRITE_ROLES if write else {
        CompanyRole.owner,
        CompanyRole.admin,
        CompanyRole.editor,
        CompanyRole.viewer,
    }
    require_company_role(db, company_id, user.id, allowed)
    company = db.get(Company, company_id)
    if company is None or company.is_archived:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")
    return company


def _document_response(db: Session, document: CompanyDocument) -> DocumentRead:
    extraction = (
        db.query(DocumentExtraction)
        .join(DocumentVersion, DocumentVersion.id == DocumentExtraction.version_id)
        .filter(
            DocumentExtraction.company_id == document.company_id,
            DocumentExtraction.document_id == document.id,
        )
        .order_by(DocumentVersion.version_number.desc())
        .first()
    )
    today = datetime.now(timezone.utc).date()
    document_status = document.status
    if document.expiry_date is not None and document.expiry_date < today:
        document_status = "expired"
    return DocumentRead(
        id=document.id,
        company_id=document.company_id,
        category=DocumentCategory(document.document_type),
        filename=document.filename,
        content_type=document.content_type,
        size_bytes=document.size_bytes,
        sha256=document.sha256,
        status=document_status,
        expires_on=document.expiry_date,
        uploaded_at=document.created_at,
        updated_at=document.updated_at or document.created_at,
        versions_count=(
            db.query(func.count(DocumentVersion.id))
            .filter_by(company_id=document.company_id, document_id=document.id)
            .scalar()
            or 0
        ),
        extraction_status=extraction.status if extraction is not None else "NOT_PROCESSED",
        reviewed_by=document.reviewed_by,
        reviewed_at=document.reviewed_at,
        review_note=document.review_note,
    )


def _read_upload(upload: UploadFile) -> ValidatedUpload:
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


def _check_duplicate(
    db: Session,
    company_id: str,
    sha256: str,
) -> None:
    if db.query(CompanyDocument.id).filter_by(company_id=company_id, sha256=sha256).first():
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This file already exists in this company's vault",
        )
    if db.query(DocumentVersion.id).filter_by(company_id=company_id, sha256=sha256).first():
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This file already exists as a version in this company's vault",
        )


def _persist_uploaded_version(
    *,
    db: Session,
    user: User,
    company_id: str,
    document: CompanyDocument,
    category: DocumentCategory,
    filename: str,
    content_type: str,
    content: bytes,
    expiry_date: date | None,
    extraction_status: str,
    extraction_method: str,
    extracted_text: str,
    source_map: list[dict[str, object]],
) -> CompanyDocument:
    sha256 = hashlib.sha256(content).hexdigest()
    version_id = new_id()
    storage_key = f"companies/{company_id}/documents/{document.id}/{version_id}"
    storage = get_storage()
    try:
        storage.put_bytes(storage_key, content, content_type)
    except StorageUnavailable as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Private document storage is unavailable",
        ) from exc

    try:
        version_number = (
            db.query(func.max(DocumentVersion.version_number))
            .filter_by(company_id=company_id, document_id=document.id)
            .scalar()
            or 0
        ) + 1
        document.document_type = category.value
        document.filename = filename
        document.storage_key = storage_key
        document.content_type = content_type
        document.size_bytes = len(content)
        document.sha256 = sha256
        document.status = "pending_verification"
        document.expiry_date = expiry_date
        document.updated_at = utc_now()
        document.archived_at = None
        document.reviewed_by = None
        document.reviewed_at = None
        document.review_note = None
        db.add(document)
        db.flush()
        db.add(
            DocumentVersion(
                id=version_id,
                company_id=company_id,
                document_id=document.id,
                version_number=version_number,
                storage_key=storage_key,
                filename=filename,
                content_type=content_type,
                size_bytes=len(content),
                sha256=sha256,
                expiry_date=expiry_date,
            )
        )
        db.flush()
        verified_facts = (
            db.query(VerifiedFact)
            .filter_by(
                company_id=company_id,
                document_id=document.id,
                verification_status=FactStatus.human_verified.value,
            )
            .all()
        )
        for fact in verified_facts:
            previous_review_note = fact.review_note
            fact.verification_status = FactStatus.unverified.value
            fact.verified_by = None
            fact.verified_at = None
            fact.review_note = "Source document version changed; review this fact again."
            db.add(
                FactRevision(
                    company_id=company_id,
                    fact_id=fact.id,
                    changed_by=user.id,
                    previous_value=fact.fact_value,
                    new_value=fact.fact_value,
                    previous_normalized_value=fact.normalized_value,
                    new_normalized_value=fact.normalized_value,
                    previous_evidence=fact.evidence,
                    new_evidence=fact.evidence,
                    previous_status=FactStatus.human_verified.value,
                    new_status=FactStatus.unverified.value,
                    previous_source_version_id=fact.source_version_id,
                    new_source_version_id=fact.source_version_id,
                    previous_review_note=previous_review_note,
                    new_review_note=fact.review_note,
                    review_note=fact.review_note,
                )
            )
            db.add(
                AuditLog(
                    user_id=user.id,
                    company_id=company_id,
                    action="verified_fact.source_version_changed",
                    resource_type="verified_fact",
                    resource_id=fact.id,
                    details={"document_id": document.id, "version": version_number},
                )
            )
        db.add(
            DocumentExtraction(
                id=new_id(),
                company_id=company_id,
                document_id=document.id,
                version_id=version_id,
                status=extraction_status,
                method=extraction_method,
                extracted_text=extracted_text,
                source_map=source_map,
                character_count=len(extracted_text),
            )
        )
        db.add(
            AuditLog(
                user_id=user.id,
                company_id=company_id,
                action="company_document.version_uploaded",
                resource_type="company_document",
                resource_id=document.id,
                details={"category": category.value, "version": version_number},
            )
        )
        db.flush()
        db.refresh(document)
        db.commit()
        return document
    except SQLAlchemyError as exc:
        logger.exception(
            "Could not save company document metadata",
            extra={"company_id": company_id, "document_id": document.id},
        )
        db.rollback()
        try:
            storage.delete(storage_key)
        except StorageUnavailable:
            logger.exception(
                "Could not remove document object after database failure",
                extra={"company_id": company_id, "document_id": document.id},
            )
        try:
            duplicate_document = (
                db.query(CompanyDocument.id)
                .filter_by(company_id=company_id, sha256=sha256)
                .first()
            )
            duplicate_version = (
                db.query(DocumentVersion.id)
                .filter_by(company_id=company_id, sha256=sha256)
                .first()
            )
        except SQLAlchemyError as lookup_error:
            logger.exception(
                "Could not check document duplicate after database failure",
                extra={"company_id": company_id, "document_id": document.id},
            )
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "Document metadata could not be saved",
            ) from lookup_error
        if duplicate_document or duplicate_version:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "This file already exists in this company's vault",
            ) from exc
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Document metadata could not be saved",
        ) from exc


def _download_response(storage_key: str, filename: str, content_type: str) -> Response:
    try:
        content = get_storage().get_bytes(storage_key)
    except StorageObjectNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document content not found") from exc
    except StorageUnavailable as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Private document storage is unavailable",
        ) from exc
    safe_ascii_name = filename.encode("ascii", "ignore").decode("ascii") or "document"
    safe_ascii_name = safe_ascii_name.replace('"', "_").replace("\\", "_")
    disposition = (
        f'attachment; filename="{safe_ascii_name}"; '
        f"filename*=UTF-8''{quote(filename, safe='')}"
    )
    return StarletteResponse(
        content=content,
        media_type=content_type,
        headers={"Content-Disposition": disposition, "Content-Length": str(len(content))},
    )


@router.get(
    "/companies/{company_id}/documents",
    response_model=list[DocumentRead],
)
def list_documents(
    company_id: str,
    category: DocumentCategory | None = None,
    document_status: str | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[DocumentRead]:
    _require_company(db, company_id, user)
    query = db.query(CompanyDocument).filter_by(company_id=company_id, archived_at=None)
    if category is not None:
        query = query.filter_by(document_type=category.value)
    if document_status is not None:
        if document_status not in {"pending_verification", "verified", "rejected", "expired"}:
            raise HTTPException(HTTPStatus.UNPROCESSABLE_ENTITY, "Invalid document status")
        if document_status == "expired":
            query = query.filter(
                CompanyDocument.expiry_date.is_not(None),
                CompanyDocument.expiry_date < datetime.now(timezone.utc).date(),
            )
        else:
            today = datetime.now(timezone.utc).date()
            query = query.filter(
                CompanyDocument.status == document_status,
                or_(
                    CompanyDocument.expiry_date.is_(None),
                    CompanyDocument.expiry_date >= today,
                ),
            )
    documents = query.order_by(CompanyDocument.created_at.desc()).all()
    return [_document_response(db, document) for document in documents]


@router.post(
    "/companies/{company_id}/documents",
    response_model=DocumentRead,
    status_code=status.HTTP_201_CREATED,
)
def upload_document(
    company_id: str,
    file: UploadFile = File(...),
    category: DocumentCategory = Form(...),
    expires_on: date | None = Form(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DocumentRead:
    _require_company(db, company_id, user, write=True)
    validated = _read_upload(file)
    try:
        scan_uploaded_content(validated.content)
    except MalwareDetected as exc:
        raise HTTPException(HTTPStatus.UNPROCESSABLE_ENTITY, str(exc)) from exc
    except ScannerUnavailable as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "The required malware scanning service is unavailable",
        ) from exc
    sha256 = hashlib.sha256(validated.content).hexdigest()
    _check_duplicate(db, company_id, sha256)
    try:
        extraction = extract_document_text(
            validated.filename,
            validated.content,
            get_settings(),
        )
    except InvalidDocumentContent as exc:
        raise HTTPException(HTTPStatus.UNPROCESSABLE_ENTITY, str(exc)) from exc
    except OCRUnavailable as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    except OCRProcessingError as exc:
        raise HTTPException(HTTPStatus.UNPROCESSABLE_ENTITY, str(exc)) from exc
    document_id = new_id()
    document = CompanyDocument(
        id=document_id,
        company_id=company_id,
        document_type=category.value,
        filename=validated.filename,
        storage_key="pending",
        content_type=validated.content_type,
        size_bytes=len(validated.content),
        sha256=sha256,
        status="pending_verification",
        expiry_date=expires_on,
        uploaded_by=user.id,
    )
    _persist_uploaded_version(
        db=db,
        user=user,
        company_id=company_id,
        document=document,
        category=category,
        filename=validated.filename,
        content_type=validated.content_type,
        content=validated.content,
        expiry_date=expires_on,
        extraction_status=extraction.status,
        extraction_method=extraction.method,
        extracted_text=extraction.extracted_text,
        source_map=extraction.source_map,
    )
    return _document_response(db, document)


@router.post(
    "/companies/{company_id}/documents/{document_id}/versions",
    response_model=DocumentRead,
)
def upload_document_version(
    company_id: str,
    document_id: str,
    file: UploadFile = File(...),
    expires_on: date | None = Form(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DocumentRead:
    _require_company(db, company_id, user, write=True)
    document = (
        db.query(CompanyDocument)
        .filter_by(id=document_id, company_id=company_id, archived_at=None)
        .one_or_none()
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company document not found")
    validated = _read_upload(file)
    try:
        scan_uploaded_content(validated.content)
    except MalwareDetected as exc:
        raise HTTPException(HTTPStatus.UNPROCESSABLE_ENTITY, str(exc)) from exc
    except ScannerUnavailable as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "The required malware scanning service is unavailable",
        ) from exc
    if (
        PurePosixPath(validated.filename).suffix.lower()
        != PurePosixPath(document.filename).suffix.lower()
    ):
        raise HTTPException(
            HTTPStatus.UNPROCESSABLE_ENTITY,
            "A replacement version must use the same file type",
        )
    _check_duplicate(
        db,
        company_id,
        hashlib.sha256(validated.content).hexdigest(),
    )
    try:
        extraction = extract_document_text(
            validated.filename,
            validated.content,
            get_settings(),
        )
    except InvalidDocumentContent as exc:
        raise HTTPException(HTTPStatus.UNPROCESSABLE_ENTITY, str(exc)) from exc
    except OCRUnavailable as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    except OCRProcessingError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    _persist_uploaded_version(
        db=db,
        user=user,
        company_id=company_id,
        document=document,
        category=DocumentCategory(document.document_type),
        filename=validated.filename,
        content_type=validated.content_type,
        content=validated.content,
        expiry_date=expires_on if expires_on is not None else document.expiry_date,
        extraction_status=extraction.status,
        extraction_method=extraction.method,
        extracted_text=extraction.extracted_text,
        source_map=extraction.source_map,
    )
    return _document_response(db, document)


@router.get(
    "/companies/{company_id}/documents/{document_id}/versions",
    response_model=list[DocumentVersionRead],
)
def list_document_versions(
    company_id: str,
    document_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[DocumentVersionRead]:
    _require_company(db, company_id, user)
    document = (
        db.query(CompanyDocument)
        .filter_by(id=document_id, company_id=company_id, archived_at=None)
        .one_or_none()
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company document not found")
    versions = (
        db.query(DocumentVersion)
        .filter_by(company_id=company_id, document_id=document_id)
        .order_by(DocumentVersion.version_number.desc())
        .all()
    )
    return [
        DocumentVersionRead(
            id=version.id,
            version_number=version.version_number,
            filename=version.filename or document.filename,
            content_type=version.content_type or document.content_type,
            size_bytes=version.size_bytes or document.size_bytes,
            sha256=version.sha256,
            expires_on=version.expiry_date,
            created_at=version.created_at,
        )
        for version in versions
    ]


@router.get(
    "/companies/{company_id}/documents/{document_id}/versions/{version_id}/download",
)
def download_document_version(
    company_id: str,
    document_id: str,
    version_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    _require_company(db, company_id, user)
    version = (
        db.query(DocumentVersion)
        .join(CompanyDocument, CompanyDocument.id == DocumentVersion.document_id)
        .filter(
            DocumentVersion.id == version_id,
            DocumentVersion.document_id == document_id,
            DocumentVersion.company_id == company_id,
            CompanyDocument.company_id == company_id,
            CompanyDocument.archived_at.is_(None),
        )
        .one_or_none()
    )
    if version is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company document version not found")
    document = db.get(CompanyDocument, document_id)
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company document not found")
    return _download_response(
        version.storage_key,
        version.filename or document.filename,
        version.content_type or document.content_type,
    )


@router.get("/companies/{company_id}/documents/{document_id}/download")
def download_document(
    company_id: str,
    document_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    _require_company(db, company_id, user)
    document = (
        db.query(CompanyDocument)
        .filter_by(id=document_id, company_id=company_id, archived_at=None)
        .one_or_none()
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company document not found")
    return _download_response(document.storage_key, document.filename, document.content_type)


@router.get(
    "/companies/{company_id}/documents/{document_id}/extraction",
    response_model=DocumentExtractionRead,
)
def get_document_extraction(
    company_id: str,
    document_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DocumentExtraction:
    _require_company(db, company_id, user)
    document = (
        db.query(CompanyDocument)
        .filter_by(id=document_id, company_id=company_id, archived_at=None)
        .one_or_none()
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company document not found")
    extraction = _latest_extraction(db, company_id, document_id)
    if extraction is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document text has not been extracted")
    return extraction


@router.get(
    "/companies/{company_id}/documents/{document_id}/versions/{version_id}/extraction",
    response_model=DocumentExtractionRead,
)
def get_document_version_extraction(
    company_id: str,
    document_id: str,
    version_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DocumentExtraction:
    _require_company(db, company_id, user)
    document_exists = (
        db.query(CompanyDocument.id)
        .filter_by(id=document_id, company_id=company_id, archived_at=None)
        .first()
    )
    if document_exists is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company document not found")
    extraction = (
        db.query(DocumentExtraction)
        .filter_by(
            company_id=company_id,
            document_id=document_id,
            version_id=version_id,
        )
        .one_or_none()
    )
    if extraction is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document version extraction not found")
    return extraction


@router.post(
    "/companies/{company_id}/documents/{document_id}/archive",
    response_model=DocumentRead,
)
def archive_document(
    company_id: str,
    document_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DocumentRead:
    _require_company(db, company_id, user, write=True)
    document = (
        db.query(CompanyDocument)
        .filter_by(id=document_id, company_id=company_id, archived_at=None)
        .one_or_none()
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company document not found")
    document.archived_at = utc_now()
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action="company_document.archived",
            resource_type="company_document",
            resource_id=document.id,
            details={},
        )
    )
    db.commit()
    db.refresh(document)
    return _document_response(db, document)


@router.patch(
    "/companies/{company_id}/documents/{document_id}/review",
    response_model=DocumentRead,
)
def review_document(
    company_id: str,
    document_id: str,
    payload: DocumentReview,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DocumentRead:
    _require_company(db, company_id, user, write=True)
    document = (
        db.query(CompanyDocument)
        .filter_by(id=document_id, company_id=company_id, archived_at=None)
        .one_or_none()
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company document not found")
    document.status = payload.status
    document.reviewed_by = user.id
    document.reviewed_at = utc_now()
    document.review_note = payload.review_note
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action="company_document.reviewed",
            resource_type="company_document",
            resource_id=document.id,
            details={"status": payload.status},
        )
    )
    db.commit()
    db.refresh(document)
    return _document_response(db, document)


@router.get(
    "/companies/{company_id}/facts",
    response_model=list[VerifiedFactRead],
)
def list_company_facts(
    company_id: str,
    verification_status: FactStatus | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[VerifiedFact]:
    _require_company(db, company_id, user)
    query = db.query(VerifiedFact).filter_by(company_id=company_id)
    if verification_status is not None:
        query = query.filter_by(verification_status=verification_status.value)
    return query.order_by(VerifiedFact.created_at.desc()).all()


@router.post(
    "/companies/{company_id}/facts",
    response_model=VerifiedFactRead,
    status_code=status.HTTP_201_CREATED,
)
def create_company_fact(
    company_id: str,
    payload: FactCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> VerifiedFact:
    _require_company(db, company_id, user, write=True)
    document = (
        db.query(CompanyDocument)
        .filter_by(
            id=payload.document_id,
            company_id=company_id,
            archived_at=None,
        )
        .one_or_none()
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Source document not found")
    extraction = _latest_extraction(db, company_id, document.id)
    if extraction is None:
        raise HTTPException(
            HTTPStatus.UNPROCESSABLE_ENTITY,
            "The source document has no extracted text or page map",
        )
    _validate_fact_evidence(
        extraction,
        payload.page_number,
        payload.source_locator,
        payload.supporting_text,
    )
    evidence = {
        "page_number": payload.page_number,
        "source_locator": payload.source_locator,
        "supporting_text": payload.supporting_text,
    }
    fact = VerifiedFact(
        company_id=company_id,
        document_id=document.id,
        fact_key=payload.fact_key.strip(),
        fact_value=payload.fact_value,
        source_version_id=extraction.version_id,
        source_locator=payload.source_locator,
        normalized_value=payload.normalized_value,
        evidence=evidence,
        supporting_text=payload.supporting_text,
        page_number=payload.page_number,
        verification_status=FactStatus.unverified.value,
    )
    db.add(fact)
    db.flush()
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action="verified_fact.created",
            resource_type="verified_fact",
            resource_id=fact.id,
            details={"document_id": document.id, "status": fact.verification_status},
        )
    )
    db.commit()
    db.refresh(fact)
    return fact


@router.patch(
    "/companies/{company_id}/facts/{fact_id}",
    response_model=VerifiedFactRead,
)
def update_company_fact(
    company_id: str,
    fact_id: str,
    payload: FactUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> VerifiedFact:
    _require_company(db, company_id, user, write=True)
    fact = (
        db.query(VerifiedFact)
        .filter_by(id=fact_id, company_id=company_id)
        .one_or_none()
    )
    if fact is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company fact not found")
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        return fact
    requested_status = changes.pop("verification_status", None)
    review_note = changes.pop("review_note", fact.review_note)
    if (
        requested_status == FactReviewStatus.disputed
        and not review_note
    ):
        raise HTTPException(
            HTTPStatus.UNPROCESSABLE_ENTITY,
            "A review note is required when disputing a fact",
        )
    previous_value = fact.fact_value
    previous_normalized_value = fact.normalized_value
    previous_evidence = fact.evidence
    previous_source_version_id = fact.source_version_id
    previous_status = fact.verification_status
    previous_review_note = fact.review_note
    evidence_changed = False
    for field in (
        "fact_value",
        "normalized_value",
        "page_number",
        "source_locator",
        "supporting_text",
    ):
        if field in changes:
            value = changes.pop(field)
            if getattr(fact, field) != value:
                setattr(fact, field, value)
                evidence_changed = True
    fact.evidence = {
        "page_number": fact.page_number,
        "source_locator": fact.source_locator,
        "supporting_text": fact.supporting_text,
    }
    if requested_status is not None:
        fact.verification_status = requested_status.value
    elif evidence_changed:
        fact.verification_status = FactStatus.unverified.value
        review_note = None
    if evidence_changed or fact.verification_status == FactStatus.human_verified.value:
        if fact.document_id is None:
            raise HTTPException(
                HTTPStatus.UNPROCESSABLE_ENTITY,
                "A source document is required to verify this fact",
            )
        document = (
            db.query(CompanyDocument)
            .filter_by(
                id=fact.document_id,
                company_id=company_id,
                archived_at=None,
            )
            .one_or_none()
        )
        if document is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Source document not found")
        extraction = _latest_extraction(db, company_id, document.id)
        _validate_fact_evidence(
            extraction,
            fact.page_number,
            fact.source_locator,
            fact.supporting_text or "",
        )
        if extraction is None:
            raise HTTPException(
                HTTPStatus.UNPROCESSABLE_ENTITY,
                "The source document has no extracted text or page map",
            )
        fact.source_version_id = extraction.version_id

    if fact.verification_status == FactStatus.human_verified.value:
        fact.verified_by = user.id
        fact.verified_at = utc_now()
    else:
        fact.verified_by = None
        fact.verified_at = None
    fact.review_note = review_note
    if (
        previous_value != fact.fact_value
        or previous_normalized_value != fact.normalized_value
        or previous_evidence != fact.evidence
        or previous_source_version_id != fact.source_version_id
        or previous_status != fact.verification_status
        or previous_review_note != review_note
        or requested_status is not None
    ):
        db.add(
            FactRevision(
                company_id=company_id,
                fact_id=fact.id,
                changed_by=user.id,
                previous_source_version_id=previous_source_version_id,
                new_source_version_id=fact.source_version_id,
                previous_value=previous_value,
                new_value=fact.fact_value,
                previous_normalized_value=previous_normalized_value,
                new_normalized_value=fact.normalized_value,
                previous_evidence=previous_evidence,
                new_evidence=fact.evidence,
                previous_status=previous_status,
                new_status=fact.verification_status,
                previous_review_note=previous_review_note,
                new_review_note=review_note,
                review_note=review_note,
            )
        )
        db.add(
            AuditLog(
                user_id=user.id,
                company_id=company_id,
                action="verified_fact.reviewed",
                resource_type="verified_fact",
                resource_id=fact.id,
                details={"status": fact.verification_status},
            )
        )
    db.commit()
    db.refresh(fact)
    return fact


def _latest_extraction(
    db: Session,
    company_id: str,
    document_id: str,
) -> DocumentExtraction | None:
    return (
        db.query(DocumentExtraction)
        .join(DocumentVersion, DocumentVersion.id == DocumentExtraction.version_id)
        .filter(
            DocumentExtraction.company_id == company_id,
            DocumentExtraction.document_id == document_id,
        )
        .order_by(DocumentVersion.version_number.desc())
        .first()
    )


def _validate_fact_evidence(
    extraction: DocumentExtraction | None,
    page_number: int | None,
    source_locator: str | None,
    supporting_text: str,
) -> None:
    if extraction is None or not extraction.extracted_text.strip():
        raise HTTPException(
            HTTPStatus.UNPROCESSABLE_ENTITY,
            "The source document has no extracted text or page map",
        )
    source_text = extraction.extracted_text
    if source_locator is not None:
        page_source = next(
            (
                source
                for source in extraction.source_map
                if source.get("locator") == source_locator
            ),
            None,
        )
        if page_source is None:
            raise HTTPException(
                HTTPStatus.UNPROCESSABLE_ENTITY,
                "The cited source location is not present in the document",
            )
        if page_number is not None and page_source.get("page_number") != page_number:
            raise HTTPException(
                HTTPStatus.UNPROCESSABLE_ENTITY,
                "The cited page and source location do not match",
            )
        start = page_source.get("start")
        end = page_source.get("end")
        if not isinstance(start, int) or not isinstance(end, int):
            raise HTTPException(
                HTTPStatus.UNPROCESSABLE_ENTITY,
                "The cited location does not contain extracted text",
            )
        source_text = source_text[start:end]
    elif page_number is not None:
        page_source = next(
            (
                source
                for source in extraction.source_map
                if source.get("page_number") == page_number
            ),
            None,
        )
        if page_source is None:
            raise HTTPException(
                HTTPStatus.UNPROCESSABLE_ENTITY,
                "The cited page is not present in the source document",
            )
        start = page_source.get("start")
        end = page_source.get("end")
        if not isinstance(start, int) or not isinstance(end, int):
            raise HTTPException(
                HTTPStatus.UNPROCESSABLE_ENTITY,
                "The cited page does not contain extracted text",
            )
        source_text = source_text[start:end]
    normalized_quote = " ".join(supporting_text.split()).casefold()
    if not normalized_quote or normalized_quote not in " ".join(source_text.split()).casefold():
        raise HTTPException(
            HTTPStatus.UNPROCESSABLE_ENTITY,
            "The cited text does not match the extracted source text",
        )


@router.get(
    "/companies/{company_id}/facts/{fact_id}/revisions",
    response_model=list[FactRevisionRead],
)
def list_fact_revisions(
    company_id: str,
    fact_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[FactRevision]:
    _require_company(db, company_id, user)
    fact_exists = (
        db.query(VerifiedFact.id)
        .filter_by(id=fact_id, company_id=company_id)
        .first()
    )
    if fact_exists is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company fact not found")
    return (
        db.query(FactRevision)
        .filter_by(company_id=company_id, fact_id=fact_id)
        .order_by(FactRevision.created_at.desc())
        .all()
    )


@router.get(
    "/companies/{company_id}/vault/completeness",
    response_model=VaultCompletenessRead,
)
def vault_completeness(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> VaultCompletenessRead:
    _require_company(db, company_id, user)
    requirements = (
        db.query(CompanyDocumentRequirement)
        .filter_by(company_id=company_id)
        .order_by(CompanyDocumentRequirement.category)
        .all()
    )
    required = {DocumentCategory(item.category) for item in requirements}
    documents = (
        db.query(CompanyDocument)
        .filter_by(company_id=company_id, archived_at=None)
        .all()
    )
    today = datetime.now(timezone.utc).date()
    satisfied: set[DocumentCategory] = set()
    unverified: set[DocumentCategory] = set()
    expired: set[DocumentCategory] = set()
    present: dict[DocumentCategory, list[CompanyDocument]] = {}
    for document in documents:
        category = DocumentCategory(document.document_type)
        present.setdefault(category, []).append(document)
    for category in required:
        matches = present.get(category, [])
        valid = [
            item
            for item in matches
            if item.expiry_date is None or item.expiry_date >= today
        ]
        if any(item.status == "verified" for item in valid):
            satisfied.add(category)
        elif matches:
            if valid:
                unverified.add(category)
            else:
                expired.add(category)
    missing = required - set(present)
    percent = round(len(satisfied) / len(required) * 100, 1) if required else None
    return VaultCompletenessRead(
        required_categories=sorted(required, key=lambda item: item.value),
        satisfied_categories=sorted(satisfied, key=lambda item: item.value),
        missing_categories=sorted(missing, key=lambda item: item.value),
        unverified_categories=sorted(unverified, key=lambda item: item.value),
        expired_categories=sorted(expired, key=lambda item: item.value),
        completeness_percent=percent,
    )


@router.put(
    "/companies/{company_id}/vault/document-requirements/{category}",
    response_model=DocumentRequirementRead,
)
def add_document_requirement(
    company_id: str,
    category: DocumentCategory,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DocumentRequirementRead:
    _require_company(db, company_id, user, write=True)
    requirement = (
        db.query(CompanyDocumentRequirement)
        .filter_by(company_id=company_id, category=category.value)
        .one_or_none()
    )
    if requirement is None:
        requirement = CompanyDocumentRequirement(
            company_id=company_id,
            category=category.value,
            created_by=user.id,
        )
        db.add(requirement)
        db.add(
            AuditLog(
                user_id=user.id,
                company_id=company_id,
                action="company_document_requirement.created",
                resource_type="company_document_requirement",
                details={"category": category.value},
            )
        )
        db.commit()
        db.refresh(requirement)
    return DocumentRequirementRead(
        category=DocumentCategory(requirement.category),
        created_at=requirement.created_at,
    )


@router.delete(
    "/companies/{company_id}/vault/document-requirements/{category}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_document_requirement(
    company_id: str,
    category: DocumentCategory,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    _require_company(db, company_id, user, write=True)
    requirement = (
        db.query(CompanyDocumentRequirement)
        .filter_by(company_id=company_id, category=category.value)
        .one_or_none()
    )
    if requirement is not None:
        db.delete(requirement)
        db.add(
            AuditLog(
                user_id=user.id,
                company_id=company_id,
                action="company_document_requirement.removed",
                resource_type="company_document_requirement",
                details={"category": category.value},
            )
        )
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
