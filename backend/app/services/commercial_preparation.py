import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import ConversationMessage, Tender, TenderDocument
from app.services.tender_ai_analysis import locate_evidence_quote

NUMBER_PATTERN = re.compile(
    r"(?<![\d.])(?:\d{1,2}(?:,\d{2})*,\d{3}|\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?!\d)"
)
MAX_VALUE = Decimal("1000000000000")


def _amount(value: object, label: str) -> Decimal:
    if not isinstance(value, str) or not value.strip() or len(value) > 40:
        raise ValueError(f"{label} must be a non-empty decimal string.")
    try:
        number = Decimal(value.strip().replace(",", ""))
    except InvalidOperation as exc:
        raise ValueError(f"{label} is not a valid decimal value.") from exc
    if not number.is_finite() or abs(number) > MAX_VALUE:
        raise ValueError(f"{label} is outside the supported range.")
    return number


def _quote_numbers(quote: str) -> list[Decimal]:
    values = []
    for match in NUMBER_PATTERN.finditer(quote):
        try:
            values.append(Decimal(match.group().replace(",", "")))
        except InvalidOperation:
            continue
    return values


def _round_money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def preview_commercial_bid(
    db: Session,
    *,
    company_id: str,
    conversation_id: str,
    tender_id: str,
    currency: str,
    items: list[dict[str, Any]],
) -> dict[str, Any]:
    tender = db.query(Tender).filter_by(id=tender_id, company_id=company_id).one_or_none()
    if tender is None:
        raise ValueError("Tender not found in the selected company.")
    currency = currency.strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{3,12}", currency):
        raise ValueError("Currency must be a 3 to 12 character code.")

    output_items: list[dict[str, Any]] = []
    grand_total = Decimal("0")
    for index, item in enumerate(items, start=1):
        source_type = item.get("source_type")
        source_id = item.get("source_id")
        quote = item.get("source_quote")
        if not isinstance(source_id, str) or not isinstance(quote, str) or not quote.strip():
            raise ValueError(f"Item {index} needs a source id and source quote.")
        if source_type == "user_message":
            source_message = (
                db.query(ConversationMessage)
                .filter_by(
                    id=source_id,
                    conversation_id=conversation_id,
                    company_id=company_id,
                    role="user",
                )
                .one_or_none()
            )
            source_text = source_message.content if source_message else ""
            source_label = "user message"
            source_provenance = {
                "source_type": source_type,
                "source_id": source_id,
                "label": source_label,
            }
        elif source_type == "tender_document":
            source_document = (
                db.query(TenderDocument)
                .filter_by(id=source_id, tender_id=tender.id)
                .one_or_none()
            )
            latest_document = (
                db.query(TenderDocument)
                .filter_by(
                    tender_id=tender.id,
                    document_type=source_document.document_type,
                )
                .order_by(TenderDocument.version_number.desc())
                .first()
                if source_document is not None
                else None
            )
            if (
                source_document is None
                or latest_document is None
                or latest_document.id != source_document.id
            ):
                raise ValueError(f"Item {index} must cite the latest tender document version.")
            source_text = source_document.extracted_text if source_document else ""
            source_label = source_document.filename if source_document else ""
            source_provenance = {
                "source_type": source_type,
                "source_id": source_id,
                "label": source_label,
                "version_number": source_document.version_number,
                "sha256": source_document.sha256,
            }
        else:
            raise ValueError(f"Item {index} uses an unsupported commercial source type.")
        if not source_text or locate_evidence_quote(source_text, quote) is None:
            raise ValueError(f"Item {index} source quote could not be verified.")

        quantity = _amount(item.get("quantity"), f"Item {index} quantity")
        unit_price = _amount(item.get("unit_price"), f"Item {index} unit price")
        tax_rate = _amount(item.get("tax_rate", "0"), f"Item {index} tax rate")
        freight = _amount(item.get("freight", "0"), f"Item {index} freight")
        additional = _amount(
            item.get("additional_charges", "0"), f"Item {index} additional charges"
        )
        if quantity <= 0 or min(unit_price, tax_rate, freight, additional) < 0:
            raise ValueError(f"Item {index} contains a negative or zero commercial value.")
        quoted_numbers = _quote_numbers(quote)
        required_values = [quantity, unit_price]
        required_values.extend(value for value in (tax_rate, freight, additional) if value != 0)
        if any(value not in quoted_numbers for value in required_values):
            raise ValueError(
                f"Item {index} quantity, price, tax, and charges must appear in the cited quote."
            )
        base = _round_money(quantity * unit_price)
        tax = _round_money(base * tax_rate / Decimal("100"))
        line_total = _round_money(base + tax + freight + additional)
        grand_total += line_total
        output_items.append(
            {
                "item_id": item.get("item_id") or f"item-{index}",
                "description": str(item.get("description", ""))[:500],
                "quantity": str(quantity),
                "unit": str(item.get("unit", ""))[:40],
                "unit_price": str(unit_price),
                "tax_rate": str(tax_rate),
                "tax_amount": str(tax),
                "freight": str(freight),
                "additional_charges": str(additional),
                "base_amount": str(base),
                "line_total": str(line_total),
                "source": {
                    **source_provenance,
                    "quote": quote[:2_000],
                },
            }
        )
    return {
        "tender_id": tender.id,
        "currency": currency,
        "items": output_items,
        "grand_total": str(_round_money(grand_total)),
        "calculation": (
            "quantity × unit price; tax is applied to the base, then freight and charges are added"
        ),
        "persisted": False,
        "human_approval": "required before a commercial bid is saved or used",
    }
