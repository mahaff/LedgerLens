"""ZATCA-aligned helpers that must run in Python: QR (TLV, base64) and invoice hash.

SIMULATED, NOT CERTIFIED. No ZATCA SDK is used. Validation rules (VAT format,
15% VAT, totals, currency) already live in the database function ``zatca_check``
and the chain in ``add_to_chain``; they are intentionally NOT re-implemented here.
"""

import base64
import hashlib
from datetime import UTC, date, datetime, time
from decimal import Decimal

from pydantic import BaseModel

from .money import money

TAG_SELLER, TAG_VAT, TAG_TIME, TAG_TOTAL, TAG_VAT_AMOUNT = 1, 2, 3, 4, 5


class ZatcaRecord(BaseModel):
    invoice_hash: str
    qr_base64: str


def _tlv(tag: int, value: str) -> bytes:
    raw = value.encode("utf-8")
    if len(raw) > 255:
        raise ValueError(f"TLV tag {tag} value exceeds 255 bytes")
    return bytes([tag, len(raw)]) + raw


def _iso_utc(ts: datetime) -> str:
    ts = ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)
    return ts.strftime("%Y-%m-%dT%H:%M:%SZ")


def build_qr_base64(
    seller_name: str, vat_number: str, timestamp: datetime, total: Decimal, vat_amount: Decimal
) -> str:
    """Phase-1 style QR: TLV of seller, VAT no., timestamp, total, VAT amount; base64."""
    payload = b"".join(
        (
            _tlv(TAG_SELLER, seller_name),
            _tlv(TAG_VAT, vat_number),
            _tlv(TAG_TIME, _iso_utc(timestamp)),
            _tlv(TAG_TOTAL, format(money(total), "f")),
            _tlv(TAG_VAT_AMOUNT, format(money(vat_amount), "f")),
        )
    )
    return base64.b64encode(payload).decode("ascii")


def decode_qr_base64(qr_base64: str) -> dict[int, str]:
    data = base64.b64decode(qr_base64)
    out: dict[int, str] = {}
    i = 0
    while i < len(data):
        tag, length = data[i], data[i + 1]
        out[tag] = data[i + 2 : i + 2 + length].decode("utf-8")
        i += 2 + length
    return out


def compute_invoice_hash(
    invoice_number: str,
    issue_date: date,
    seller_vat: str,
    subtotal: Decimal,
    vat_amount: Decimal,
    total: Decimal,
) -> str:
    """base64(SHA-256) of a canonical field string (simulation of the XML hash)."""
    canonical = "\n".join(
        (
            invoice_number,
            issue_date.isoformat(),
            seller_vat,
            format(money(subtotal), "f"),
            format(money(vat_amount), "f"),
            format(money(total), "f"),
        )
    )
    return base64.b64encode(hashlib.sha256(canonical.encode("utf-8")).digest()).decode("ascii")


def build_record(
    *,
    seller_name: str,
    seller_vat: str,
    invoice_number: str,
    issue_date: date,
    subtotal: Decimal,
    vat_amount: Decimal,
    total: Decimal,
) -> ZatcaRecord:
    stamp = datetime.combine(issue_date, time.min, tzinfo=UTC)
    return ZatcaRecord(
        invoice_hash=compute_invoice_hash(
            invoice_number, issue_date, seller_vat, subtotal, vat_amount, total
        ),
        qr_base64=build_qr_base64(seller_name, seller_vat, stamp, total, vat_amount),
    )
