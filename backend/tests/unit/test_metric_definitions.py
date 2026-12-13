import re
from decimal import Decimal
from pathlib import Path

import pytest

from app.analytics.financial_metrics import METRIC_DEFINITIONS
from app.analytics.results import MetricResult, MetricStatus

REPO_ROOT = Path(__file__).resolve().parents[3]
METHODOLOGY = REPO_ROOT / "docs" / "FINANCIAL_METHODOLOGY.md"

REQUIRED_METRICS = {
    "revenue_growth",
    "gross_margin",
    "operating_margin",
    "net_profit_margin",
    "current_ratio",
    "quick_ratio",
    "debt_to_equity",
    "return_on_assets",
    "return_on_equity",
    "free_cash_flow",
    # Added in Phase 3 (FINANCIAL_METHODOLOGY §3.3–§3.6)
    "debt_ratio",
    "asset_turnover",
    "inventory_turnover",
    "operating_income_growth",
    "net_income_growth",
    "operating_cash_flow_margin",
    "free_cash_flow_margin",
}


def _github_anchor(heading: str) -> str:
    slug = re.sub(r"[^\w\- ]", "", heading.strip().lower())
    return slug.replace(" ", "-")


def test_registry_contains_exactly_the_documented_metrics() -> None:
    assert set(METRIC_DEFINITIONS) == REQUIRED_METRICS


@pytest.mark.parametrize("metric_id", sorted(REQUIRED_METRICS))
def test_definition_is_complete(metric_id: str) -> None:
    definition = METRIC_DEFINITIONS[metric_id]
    assert definition.id == metric_id
    for text_field in (definition.display_name, definition.description, definition.formula):
        assert text_field.strip()
    assert definition.required_inputs
    assert definition.limitations
    assert definition.calculation_notes
    assert definition.unit_description


@pytest.mark.skipif(not METHODOLOGY.exists(), reason="docs/ not present (e.g. inside the image)")
def test_methodology_references_point_at_real_sections() -> None:
    headings = re.findall(r"^#+ (.+)$", METHODOLOGY.read_text(encoding="utf-8"), re.MULTILINE)
    anchors = {_github_anchor(heading) for heading in headings}
    for definition in METRIC_DEFINITIONS.values():
        assert definition.methodology_section in anchors, definition.id


def test_ok_result_requires_value_and_no_reason() -> None:
    assert MetricResult("gross_margin", MetricStatus.OK, value=Decimal("0.4")).value == Decimal(
        "0.4"
    )
    with pytest.raises(ValueError):
        MetricResult("gross_margin", MetricStatus.OK)
    with pytest.raises(ValueError):
        MetricResult("gross_margin", MetricStatus.OK, value=Decimal("0.4"), reason="x")


@pytest.mark.parametrize(
    "status", [MetricStatus.UNAVAILABLE, MetricStatus.NOT_MEANINGFUL, MetricStatus.NOT_APPLICABLE]
)
def test_non_ok_result_never_carries_a_value(status: MetricStatus) -> None:
    assert MetricResult("roe", status, reason="negative_equity").value is None
    with pytest.raises(ValueError):
        MetricResult("roe", status, value=Decimal(0), reason="negative_equity")
    with pytest.raises(ValueError):
        MetricResult("roe", status)
