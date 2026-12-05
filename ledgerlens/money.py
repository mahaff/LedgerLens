"""Decimal-only money handling. numeric(18,2) in SQL <-> Decimal here. Never float.

The one unavoidable float boundary is PostgREST returning numeric columns as JSON
numbers. ``to_decimal`` converts those through ``repr`` (shortest round-trip form),
which is exact for numeric(18,2) values of realistic invoice size.
Outgoing values are always sent as strings (``to_wire``).
"""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Annotated, Any

from pydantic import BeforeValidator, PlainSerializer

CENT = Decimal("0.01")
MILLI = Decimal("0.001")

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬", "0123456789.,")


def to_decimal(value: Any) -> Decimal:
    """Convert str/int/float/Decimal to a finite Decimal without binary-float noise."""
    if isinstance(value, bool) or value is None:
        raise ValueError("not a number")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, int):
        result = Decimal(value)
    elif isinstance(value, float):
        result = Decimal(repr(value))
    elif isinstance(value, str):
        cleaned = value.translate(_DIGITS).replace(",", "").replace(" ", "").strip()
        if cleaned.startswith("(") and cleaned.endswith(")"):
            cleaned = "-" + cleaned[1:-1]
        try:
            result = Decimal(cleaned)
        except InvalidOperation as exc:
            raise ValueError(f"not a number: {value!r}") from exc
    else:
        raise ValueError(f"unsupported type: {type(value).__name__}")
    if not result.is_finite():
        raise ValueError("number must be finite")
    return result


def money(value: Any) -> Decimal:
    """Quantize to 2 decimals (numeric(18,2)), half-up."""
    return to_decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def quantity(value: Any) -> Decimal:
    """Quantize to 3 decimals (numeric(18,3))."""
    return to_decimal(value).quantize(MILLI, rounding=ROUND_HALF_UP)


def to_wire(value: Decimal | None) -> str | None:
    """Plain-string form for sending numerics to PostgREST (no exponent, no float)."""
    return None if value is None else format(value, "f")


def fmt_money(value: Decimal | None) -> str:
    return "-" if value is None else f"{value:,.2f}"


def fmt_money_locale(value: Decimal | None, lang: str = "en") -> str:
    """Intl-style grouping: en ``1,000.00`` / ar ``1٬000٫00`` (western digits)."""
    if value is None:
        return "-"
    text = f"{value:,.2f}"
    if lang == "ar":
        return text.replace(",", "٬").replace(".", "٫")
    return text


def fmt_currency_amount(value: Decimal | None, currency: str | None, lang: str = "en") -> str:
    code = (currency or "SAR").upper()
    return f"{code} {fmt_money_locale(value, lang)}"


def fmt_sar_equivalent(
    amount: Decimal | None,
    currency: str | None,
    *,
    total_sar: Decimal | None,
    exchange_rate: Decimal | None,
    lang: str = "en",
) -> str:
    """e.g. ``USD 1,000.00 = SAR 3,750.00 at 3.75``. SAR-only amounts omit the conversion."""
    code = (currency or "SAR").upper()
    left = fmt_currency_amount(amount, code, lang)
    if code == "SAR" or total_sar is None:
        return left
    rate = fmt_money_locale(exchange_rate, lang) if exchange_rate is not None else "-"
    right = fmt_currency_amount(total_sar, "SAR", lang)
    if lang == "ar":
        return f"{left} = {right} @ {rate}"
    return f"{left} = {right} at {rate}"


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _opt(fn):
    def inner(value: Any):
        return None if _blank(value) else fn(value)

    return inner


def _ser(value: Decimal) -> str:
    return format(value, "f")


def _ser_opt(value: Decimal | None) -> str | None:
    return None if value is None else format(value, "f")


Money = Annotated[
    Decimal, BeforeValidator(money), PlainSerializer(_ser, return_type=str, when_used="json")
]
Qty = Annotated[
    Decimal, BeforeValidator(quantity), PlainSerializer(_ser, return_type=str, when_used="json")
]
# Generic Decimal for derived comparisons (variance %, allowed tolerance) where 2dp is wrong.
OptNum = Annotated[
    Decimal | None,
    BeforeValidator(_opt(to_decimal)),
    PlainSerializer(_ser_opt, return_type=str | None, when_used="json"),
]
OptMoney = Annotated[
    Decimal | None,
    BeforeValidator(_opt(money)),
    PlainSerializer(_ser_opt, return_type=str | None, when_used="json"),
]
OptQty = Annotated[
    Decimal | None,
    BeforeValidator(_opt(quantity)),
    PlainSerializer(_ser_opt, return_type=str | None, when_used="json"),
]
