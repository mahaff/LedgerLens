import base64
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from ledgerlens import zatca

TS = datetime(2026, 11, 25, 10, 30, tzinfo=UTC)


def test_qr_tlv_roundtrip_with_arabic_seller():
    qr = zatca.build_qr_base64("شركة النور للتوريدات", "300000000000003", TS, Decimal("38640"), Decimal("5040"))
    decoded = zatca.decode_qr_base64(qr)
    assert decoded == {
        1: "شركة النور للتوريدات",
        2: "300000000000003",
        3: "2026-11-25T10:30:00Z",
        4: "38640.00",
        5: "5040.00",
    }


def test_qr_tlv_binary_layout():
    qr = zatca.build_qr_base64("A", "300000000000003", TS, Decimal("1.5"), Decimal("0.2"))
    raw = base64.b64decode(qr)
    assert raw[:3] == bytes([1, 1]) + b"A"
    assert raw[3] == 2 and raw[4] == 15


def test_qr_rejects_oversized_value():
    with pytest.raises(ValueError):
        zatca.build_qr_base64("x" * 256, "300000000000003", TS, Decimal(1), Decimal(0))


def test_naive_timestamp_is_treated_as_utc():
    naive = datetime(2026, 11, 25, 10, 30)
    qr = zatca.build_qr_base64("A", "300000000000003", naive, Decimal(1), Decimal(0))
    assert zatca.decode_qr_base64(qr)[3] == "2026-11-25T10:30:00Z"


def _hash(**over):
    args = dict(
        invoice_number="INV-77",
        issue_date=date(2026, 11, 25),
        seller_vat="300000000000003",
        subtotal=Decimal("33600"),
        vat_amount=Decimal("5040"),
        total=Decimal("38640"),
    )
    args.update(over)
    return zatca.compute_invoice_hash(**args)


def test_hash_is_deterministic_and_base64_sha256():
    h = _hash()
    assert h == _hash()
    assert len(base64.b64decode(h)) == 32


def test_hash_ignores_decimal_representation_but_not_value():
    assert _hash(total=Decimal("38640")) == _hash(total=Decimal("38640.00"))
    assert _hash(total=Decimal("38640.01")) != _hash()


def test_build_record_combines_hash_and_qr():
    rec = zatca.build_record(
        seller_name="Al Noor Supplies",
        seller_vat="300000000000003",
        invoice_number="INV-77",
        issue_date=date(2026, 11, 25),
        subtotal=Decimal("33600"),
        vat_amount=Decimal("5040"),
        total=Decimal("38640"),
    )
    assert rec.invoice_hash == _hash()
    assert zatca.decode_qr_base64(rec.qr_base64)[4] == "38640.00"
