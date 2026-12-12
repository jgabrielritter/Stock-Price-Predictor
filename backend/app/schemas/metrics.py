from __future__ import annotations

from pydantic import BaseModel

from app.analytics.financial_metrics.definitions import (
    DisplayFormat,
    InputBasis,
    MetricCategory,
    MetricDefinition,
    MetricUnit,
)


class MetricInputOut(BaseModel):
    line_item: str
    display_name: str
    basis: InputBasis
    optional: bool


class MetricDefinitionOut(BaseModel):
    id: str
    display_name: str
    category: MetricCategory
    description: str
    formula: str
    required_inputs: list[MetricInputOut]
    unit: MetricUnit
    unit_description: str
    display_format: DisplayFormat
    calculation_notes: list[str]
    limitations: list[str]
    methodology_reference: str

    @classmethod
    def from_definition(cls, definition: MetricDefinition) -> MetricDefinitionOut:
        return cls(
            id=definition.id,
            display_name=definition.display_name,
            category=definition.category,
            description=definition.description,
            formula=definition.formula,
            required_inputs=[
                MetricInputOut(
                    line_item=item.line_item,
                    display_name=item.display_name,
                    basis=item.basis,
                    optional=item.optional,
                )
                for item in definition.required_inputs
            ],
            unit=definition.unit,
            unit_description=definition.unit_description,
            display_format=definition.display_format,
            calculation_notes=list(definition.calculation_notes),
            limitations=list(definition.limitations),
            methodology_reference=definition.methodology_reference,
        )


class MetricDefinitionList(BaseModel):
    methodology_version: str
    count: int
    note: str
    items: list[MetricDefinitionOut]
