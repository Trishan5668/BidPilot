import hashlib
import io
import json
import zipfile
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import (
    CompanyDocument,
    GeneratedDocument,
    GeneratedDocumentVersion,
    Tender,
)
from app.services.bid_orchestrator import build_bid_readiness
from app.services.eligibility import is_current_document
from app.services.storage import StorageObjectNotFound, StorageUnavailable, get_storage

MAX_BID_PACKAGE_BYTES = 100 * 1024 * 1024


class BidPackageChanged(ValueError):
    pass


def bid_readiness_hash(readiness: dict[str, Any]) -> str:
    serialized = json.dumps(
        readiness,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def package_zip(entries: list[tuple[str, bytes]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as archive:
        for filename, content in entries:
            info = zipfile.ZipInfo(filename, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_STORED
            archive.writestr(info, content)
    return buffer.getvalue()


def verify_bid_package_snapshot(
    db: Session,
    *,
    company_id: str,
    tender: Tender,
    details: dict[str, Any],
) -> bool:
    package_hash = details.get("package_sha256")
    manifest = details.get("package_manifest")
    if (
        not isinstance(package_hash, str)
        or len(package_hash) != 64
        or not isinstance(manifest, list)
        or not manifest
        or details.get("tender_updated_at") != tender.updated_at.isoformat()
    ):
        return False

    readiness = build_bid_readiness(
        db,
        company_id=company_id,
        tender=tender,
        today=datetime.now(UTC).date(),
    )
    if (
        readiness["readiness"] != "READY_FOR_HUMAN_REVIEW"
        or details.get("readiness_snapshot_sha256") != bid_readiness_hash(readiness)
    ):
        return False

    storage = get_storage()
    entries: list[tuple[str, bytes]] = []
    filenames: set[str] = set()
    categories: set[str] = set()
    generated_ids: set[str] = set()
    total_bytes = 0
    for item in manifest:
        if not isinstance(item, dict):
            return False
        source_type = item.get("source_type")
        source_id = item.get("source_id")
        filename = item.get("filename")
        expected_hash = item.get("content_sha256")
        version = item.get("version")
        if (
            source_type not in {"company_document", "generated_document"}
            or not isinstance(source_id, str)
            or not isinstance(filename, str)
            or not filename
            or not isinstance(expected_hash, str)
            or len(expected_hash) != 64
        ):
            return False
        if filename.casefold() in filenames:
            return False
        filenames.add(filename.casefold())

        if source_type == "company_document":
            source = (
                db.query(CompanyDocument)
                .filter_by(id=source_id, company_id=company_id)
                .one_or_none()
            )
            if (
                source is None
                or not is_current_document(source, datetime.now(UTC).date())
                or source.sha256 != expected_hash
                or source.document_type != item.get("category")
                or str(source.updated_at) != version
            ):
                return False
            categories.add(source.document_type)
            storage_key = source.storage_key
        else:
            source = (
                db.query(GeneratedDocument)
                .filter_by(id=source_id, company_id=company_id)
                .one_or_none()
            )
            if (
                source is None
                or source.status != "approved"
                or source.tender_id not in {None, tender.id}
                or source.current_version != version
                or source.content_hash != expected_hash
            ):
                return False
            source_version = (
                db.query(GeneratedDocumentVersion)
                .filter_by(
                    company_id=company_id,
                    generated_document_id=source_id,
                    version_number=source.current_version,
                )
                .one_or_none()
            )
            if source_version is None or source_version.content_hash != expected_hash:
                return False
            generated_ids.add(source.id)
            storage_key = source_version.storage_key
        try:
            content = storage.get_bytes(storage_key)
        except (StorageObjectNotFound, StorageUnavailable):
            return False
        if hashlib.sha256(content).hexdigest() != expected_hash:
            return False
        total_bytes += len(content)
        if total_bytes > MAX_BID_PACKAGE_BYTES:
            return False
        entries.append((filename, content))

    if not set(readiness["required_company_document_categories"]).issubset(categories):
        return False
    approved_tender_document_ids = {
        row[0]
        for row in db.query(GeneratedDocument.id)
        .filter_by(company_id=company_id, tender_id=tender.id, status="approved")
        .all()
    }
    if (
        not approved_tender_document_ids.issubset(generated_ids)
        or not generated_ids
    ):
        return False
    content = package_zip(entries)
    return hashlib.sha256(content).hexdigest() == package_hash
