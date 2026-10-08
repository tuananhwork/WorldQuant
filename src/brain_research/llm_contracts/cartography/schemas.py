"""Schemas for the Data Cartographer Agentic Task (ADR-181, ADR-197)."""

from __future__ import annotations

from typing import Any

from pydantic import Field

from brain_research.llm_contracts.base import StrictContractModel


class DataCartographyConceptMapping(StrictContractModel):
    """Mapping of a single economic concept to catalog datafields."""

    concept_name: str = Field(description="Name or description of the economic concept")
    selected_fields: list[str] = Field(
        default_factory=list,
        description="Catalog datafields selected to represent this economic concept",
    )
    rationale: str = Field(
        default="",
        description="Economic and quantitative justification for selecting these datafields",
    )


class DataCartographyContract(StrictContractModel):
    """Authoritative contract output produced by the Data Cartographer."""

    cartography_status: str = Field(
        default="COMPLETED",
        description="Status of data cartography exploration (COMPLETED, PARTIAL, FAILED)",
    )
    reasoning_summary: str = Field(
        default="",
        description="Synthesis explaining how the selected fields fulfill hypothesis requirements",
    )
    mapped_concepts: list[DataCartographyConceptMapping] = Field(
        default_factory=list,
        description="Detailed concept-by-concept datafield mapping",
    )
    final_selected_fields: list[str] = Field(
        default_factory=list,
        description="Deduplicated list of authoritative datafields to be exposed to Alpha Modeler",
    )
    suggested_grouping_field: str | None = Field(
        default=None,
        description="Recommended grouping field (e.g. subindustry, sector) for neutralization",
    )


class CartographyInput(StrictContractModel):
    """Strict input contract for Data Cartography exploration."""

    hypothesis_statement: str
    anomaly_name: str = ""
    target_concepts: list[str] = Field(default_factory=list)
    target_categories: list[str] = Field(default_factory=list)
    target_proxies: list[str] = Field(default_factory=list)
    allocation_contract: dict[str, Any] = Field(default_factory=dict)
    saturation_feedback: str | None = None
