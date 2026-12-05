from decimal import Decimal

import pytest
from pydantic import BaseModel

from ledgerlens.money import Money, OptMoney, fmt_money, money, quantity, to_decimal, to_wire


def test_float_boundary_has_no_binary_noise():
    assert to_decimal(0.1 + 0.2) != Decimal("0.3")  # honest: the float itself is noisy
    assert money(3360.1) == Decimal("3360.10")
    assert money(38640.0) == Decimal("38640.00")


def test_rounding_is_half_up():
    assert money("2.345") == Decimal("2.35")
    assert money("2.344") == Decimal("2.34")
    assert quantity("1.2345") == Decimal("1.235")


def test_parses_arabic_digits_and_separators():
    assert money("٣٣٬٦٠٠٫٥٠") == Decimal("33600.50")
    assert money("1,234.50") == Decimal("1234.50")


@pytest.mark.parametrize("bad", ["abc", "NaN", "Infinity", True, None, []])
def test_rejects_invalid(bad):
    with pytest.raises(ValueError):
        money(bad)


def test_wire_format_is_plain_string():
    assert to_wire(Decimal("1E+3")) == "1000"
    assert to_wire(Decimal("5040.00")) == "5040.00"
    assert to_wire(None) is None


def test_fmt_money():
    assert fmt_money(Decimal("38640")) == "38,640.00"
    assert fmt_money(None) == "-"


def test_pydantic_types_serialize_to_strings_not_floats():
    class M(BaseModel):
        a: Money
        b: OptMoney = None

    m = M(a=3360.1, b="")
    assert m.a == Decimal("3360.10") and m.b is None
    assert m.model_dump(mode="json") == {"a": "3360.10", "b": None}
