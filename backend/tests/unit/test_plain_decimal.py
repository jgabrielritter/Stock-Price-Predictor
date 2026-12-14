"""Exact decimals are sent as plain strings, never in scientific notation."""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel

from app.schemas.common import PlainDecimal


class _Example(BaseModel):
    value: PlainDecimal
    optional: PlainDecimal | None = None


def test_zero_and_tiny_values_are_not_scientific() -> None:
    zero = Decimal(0).quantize(Decimal("1E-10"))
    assert str(zero) == "0E-10"  # what plain str() would have sent
    body = _Example(value=zero, optional=Decimal("1.2E-7")).model_dump_json()
    assert body == '{"value":"0.0000000000","optional":"0.00000012"}'


def test_python_mode_keeps_decimals_and_schema_stays_a_string() -> None:
    assert _Example(value=Decimal("1.5")).model_dump()["value"] == Decimal("1.5")
    schema = _Example.model_json_schema(mode="serialization")
    assert schema["properties"]["value"]["type"] == "string"
