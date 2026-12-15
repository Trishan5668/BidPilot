from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_company_role
from app.db.models import (
    AuditLog,
    Company,
    CompanyDocument,
    CompanyRole,
    Product,
    ProductDocument,
    User,
    new_id,
    utc_now,
)
from app.db.session import get_db
from app.schemas.products import (
    ProductCreate,
    ProductDocumentLinkCreate,
    ProductDocumentRead,
    ProductRead,
    ProductReadWithDocuments,
    ProductReview,
    ProductUpdate,
)

router = APIRouter(tags=["products"])
READ_ROLES = {CompanyRole.owner, CompanyRole.admin, CompanyRole.editor, CompanyRole.viewer}
WRITE_ROLES = {CompanyRole.owner, CompanyRole.admin, CompanyRole.editor}


def _require_company(
    db: Session,
    company_id: str,
    user: User,
    *,
    write: bool = False,
) -> Company:
    allowed = WRITE_ROLES if write else READ_ROLES
    require_company_role(db, company_id, user.id, allowed)
    company = db.get(Company, company_id)
    if company is None or company.is_archived:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")
    return company


def _get_product(db: Session, company_id: str, product_id: str) -> Product:
    product = (
        db.query(Product)
        .filter_by(id=product_id, company_id=company_id)
        .one_or_none()
    )
    if product is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found")
    return product


def _product_read(db: Session, product: Product) -> ProductRead:
    if product.review_status == "UNVERIFIED":
        review_status: Literal["UNVERIFIED", "HUMAN_VERIFIED", "DISPUTED"] = "UNVERIFIED"
    elif product.review_status == "HUMAN_VERIFIED":
        review_status = "HUMAN_VERIFIED"
    elif product.review_status == "DISPUTED":
        review_status = "DISPUTED"
    else:
        raise ValueError("Product has an unsupported review status")
    linked_document_count = (
        db.query(func.count(ProductDocument.id))
        .filter_by(company_id=product.company_id, product_id=product.id)
        .scalar()
        or 0
    )
    return ProductRead(
        id=product.id,
        company_id=product.company_id,
        name=product.name,
        sku=product.sku,
        specifications=product.specifications,
        review_status=review_status,
        reviewed_by=product.reviewed_by,
        reviewed_at=product.reviewed_at,
        review_note=product.review_note,
        linked_document_count=linked_document_count,
        created_at=product.created_at,
        updated_at=product.updated_at,
    )


def _linked_documents(
    db: Session,
    product: Product,
) -> list[ProductDocumentRead]:
    rows = (
        db.query(ProductDocument, CompanyDocument)
        .join(CompanyDocument, CompanyDocument.id == ProductDocument.document_id)
        .filter(
            ProductDocument.company_id == product.company_id,
            ProductDocument.product_id == product.id,
            CompanyDocument.company_id == product.company_id,
        )
        .order_by(CompanyDocument.created_at.desc())
        .all()
    )
    return [
        ProductDocumentRead(
            link_id=link.id,
            document_id=document.id,
            category=document.document_type,
            filename=document.filename,
            status=document.status,
            expires_on=document.expiry_date,
            sha256=document.sha256,
        )
        for link, document in rows
    ]


def _audit(
    db: Session,
    *,
    user: User,
    company_id: str,
    action: str,
    product_id: str,
    details: dict[str, object] | None = None,
) -> None:
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action=action,
            resource_type="product",
            resource_id=product_id,
            details=details or {},
        )
    )


@router.get("/companies/{company_id}/products", response_model=list[ProductRead])
def list_products(
    company_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ProductRead]:
    _require_company(db, company_id, user)
    products = (
        db.query(Product)
        .filter_by(company_id=company_id)
        .order_by(Product.name, Product.id)
        .all()
    )
    return [_product_read(db, product) for product in products]


@router.post(
    "/companies/{company_id}/products",
    response_model=ProductRead,
    status_code=status.HTTP_201_CREATED,
)
def create_product(
    company_id: str,
    payload: ProductCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProductRead:
    _require_company(db, company_id, user, write=True)
    review_status: Literal["UNVERIFIED"] = "UNVERIFIED"
    product = Product(
        company_id=company_id,
        name=payload.name,
        sku=payload.sku,
        specifications=payload.specifications,
        review_status=review_status,
    )
    db.add(product)
    db.flush()
    _audit(
        db,
        user=user,
        company_id=company_id,
        action="product.created",
        product_id=product.id,
        details={"sku": product.sku},
    )
    db.commit()
    db.refresh(product)
    return _product_read(db, product)


@router.get(
    "/companies/{company_id}/products/{product_id}",
    response_model=ProductReadWithDocuments,
)
def get_product(
    company_id: str,
    product_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProductReadWithDocuments:
    _require_company(db, company_id, user)
    product = _get_product(db, company_id, product_id)
    return ProductReadWithDocuments(
        **_product_read(db, product).model_dump(),
        source_documents=_linked_documents(db, product),
    )


@router.patch(
    "/companies/{company_id}/products/{product_id}",
    response_model=ProductRead,
)
def update_product(
    company_id: str,
    product_id: str,
    payload: ProductUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProductRead:
    _require_company(db, company_id, user, write=True)
    product = _get_product(db, company_id, product_id)
    changes = payload.model_dump(exclude_unset=True)
    for field, value in changes.items():
        setattr(product, field, value)
    if changes:
        product.review_status = "UNVERIFIED"
        product.reviewed_by = None
        product.reviewed_at = None
        product.review_note = None
        product.updated_at = utc_now()
        _audit(
            db,
            user=user,
            company_id=company_id,
            action="product.updated",
            product_id=product.id,
            details={"fields": sorted(changes), "review_invalidated": True},
        )
    db.commit()
    db.refresh(product)
    return _product_read(db, product)


@router.delete(
    "/companies/{company_id}/products/{product_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_product(
    company_id: str,
    product_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    _require_company(db, company_id, user, write=True)
    product = _get_product(db, company_id, product_id)
    _audit(
        db,
        user=user,
        company_id=company_id,
        action="product.deleted",
        product_id=product.id,
        details={"name": product.name},
    )
    db.delete(product)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/companies/{company_id}/products/{product_id}/documents",
    response_model=list[ProductDocumentRead],
)
def list_product_documents(
    company_id: str,
    product_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ProductDocumentRead]:
    _require_company(db, company_id, user)
    product = _get_product(db, company_id, product_id)
    return _linked_documents(db, product)


@router.post(
    "/companies/{company_id}/products/{product_id}/documents",
    response_model=list[ProductDocumentRead],
    status_code=status.HTTP_201_CREATED,
)
def link_product_document(
    company_id: str,
    product_id: str,
    payload: ProductDocumentLinkCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ProductDocumentRead]:
    _require_company(db, company_id, user, write=True)
    product = _get_product(db, company_id, product_id)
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
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company source document not found")
    existing = (
        db.query(ProductDocument.id)
        .filter_by(
            company_id=company_id,
            product_id=product.id,
            document_id=document.id,
        )
        .first()
    )
    if existing:
        raise HTTPException(status.HTTP_409_CONFLICT, "This document is already linked")
    link = ProductDocument(
        id=new_id(),
        company_id=company_id,
        product_id=product.id,
        document_id=document.id,
    )
    db.add(link)
    product.review_status = "UNVERIFIED"
    product.reviewed_by = None
    product.reviewed_at = None
    product.review_note = None
    product.updated_at = utc_now()
    _audit(
        db,
        user=user,
        company_id=company_id,
        action="product.source_document_linked",
        product_id=product.id,
        details={"document_id": document.id},
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This document is already linked",
        ) from exc
    return _linked_documents(db, product)


@router.delete(
    "/companies/{company_id}/products/{product_id}/documents/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def unlink_product_document(
    company_id: str,
    product_id: str,
    document_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    _require_company(db, company_id, user, write=True)
    product = _get_product(db, company_id, product_id)
    link = (
        db.query(ProductDocument)
        .filter_by(
            company_id=company_id,
            product_id=product.id,
            document_id=document_id,
        )
        .one_or_none()
    )
    if link is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Product source link not found")
    db.delete(link)
    product.review_status = "UNVERIFIED"
    product.reviewed_by = None
    product.reviewed_at = None
    product.review_note = None
    product.updated_at = utc_now()
    _audit(
        db,
        user=user,
        company_id=company_id,
        action="product.source_document_unlinked",
        product_id=product.id,
        details={"document_id": document_id},
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch(
    "/companies/{company_id}/products/{product_id}/review",
    response_model=ProductRead,
)
def review_product(
    company_id: str,
    product_id: str,
    payload: ProductReview,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProductRead:
    _require_company(db, company_id, user, write=True)
    product = _get_product(db, company_id, product_id)
    if payload.status == "HUMAN_VERIFIED":
        today = datetime.now(timezone.utc).date()
        valid_source = (
            db.query(ProductDocument.id)
            .join(CompanyDocument, CompanyDocument.id == ProductDocument.document_id)
            .filter(
                ProductDocument.company_id == company_id,
                ProductDocument.product_id == product.id,
                CompanyDocument.company_id == company_id,
                CompanyDocument.archived_at.is_(None),
                CompanyDocument.status == "verified",
                (CompanyDocument.expiry_date.is_(None))
                | (CompanyDocument.expiry_date >= today),
            )
            .first()
        )
        if valid_source is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "Link at least one current, human-verified company document before verifying product data",
            )
    product.review_status = payload.status
    product.reviewed_by = user.id
    product.reviewed_at = utc_now()
    product.review_note = payload.review_note
    product.updated_at = utc_now()
    _audit(
        db,
        user=user,
        company_id=company_id,
        action="product.reviewed",
        product_id=product.id,
        details={"status": payload.status},
    )
    db.commit()
    db.refresh(product)
    return _product_read(db, product)
