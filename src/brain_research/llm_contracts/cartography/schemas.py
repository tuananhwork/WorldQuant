"""Schemas for the Data Cartographer Agentic Task (ADR-181, ADR-197)."""

from __future__ import annotations

from typing import Any

from pydantic import Field, model_validator

from brain_research.domain.expression_limits import SPARSE_COVERAGE_THRESHOLD
from brain_research.llm_contracts.base import StrictContractModel, known_keys_only

# Key names the LLM used for concept fields in live runs (run58, run60).
_CONCEPT_KEY_ALIASES = {
    "target_concept": "concept_name",
    "mapped_fields": "selected_fields",
    "economic_rationale": "rationale",
}


class DataCartographyConceptMapping(StrictContractModel):
    """Mapping of a single economic concept to catalog datafields."""

    concept_name: str = Field(
        ..., description="Name or description of the economic concept"
    )
    selected_fields: list[str] = Field(
        ...,
        min_length=1,
        max_length=8,
        description="Catalog datafields selected to represent this economic concept",
    )
    rationale: str = Field(
        default="",
        description="Economic and quantitative justification for selecting these datafields",
    )
    satisfies_intents: list[str] = Field(
        default_factory=list,
        max_length=16,
        description=(
            "Exact names from required_intents that the selected fields measure. "
            "Leave empty when the concept does not measure a required intent."
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def _accept_live_key_shapes(cls, data: Any) -> Any:
        """Map alias keys to the contract and drop echoed catalog metadata."""
        if isinstance(data, dict):
            data = dict(data)
            for alias, key in _CONCEPT_KEY_ALIASES.items():
                if alias in data and key not in data:
                    data[key] = data.pop(alias)
        return known_keys_only(cls, data)


class FieldSpecification(StrictContractModel):
    """Enriched datafield specification carrying cadence, unit, and sub-universe suitability (ADR-206)."""

    name: str = Field(description="Catalog datafield name")
    cadence: str = Field(
        default="UNKNOWN", description="Catalog-verified update frequency, or UNKNOWN"
    )
    unit: str = Field(
        default="UNKNOWN",
        description="Measurement unit: DOLLAR_PER_SHARE, CURRENCY, RATIO, VOLATILITY_POINT, SHARE_COUNT, PERCENT, UNKNOWN",
    )
    is_event: bool = Field(
        default=False, description="Whether field is event-driven discrete data"
    )
    subuniverse_suitability: str = Field(
        default="UNKNOWN", description="Verified subuniverse suitability, or UNKNOWN"
    )
    coverage: float = Field(
        default=1.0, description="Cross-sectional coverage ratio in active universe"
    )
    is_sparse: bool = Field(
        default=False,
        description=f"True if cross-sectional coverage is below {SPARSE_COVERAGE_THRESHOLD:.2f}",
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
        ...,
        min_length=1,
        max_length=16,
        description="Detailed concept-by-concept datafield mapping",
    )
    final_selected_fields: list[str] = Field(
        ...,
        min_length=1,
        max_length=16,
        description="Deduplicated list of authoritative datafields to be exposed to Alpha Modeler",
    )
    field_specifications: dict[str, FieldSpecification] = Field(
        default_factory=dict,
        description="Enriched metadata per field specifying cadence, unit, and universe suitability",
    )
    suggested_grouping_field: str | None = Field(
        default=None,
        description="Recommended grouping field for neutralization",
    )

    @model_validator(mode="before")
    @classmethod
    def _ignore_unknown_keys(cls, data: Any) -> Any:
        return known_keys_only(cls, data)


class CartographyInput(StrictContractModel):
    """Strict input contract for Data Cartography exploration."""

    hypothesis_statement: str
    anomaly_name: str = ""
    target_concepts: list[str] = Field(default_factory=list)
    required_intents: list[str] = Field(default_factory=list)
    target_categories: list[str] = Field(default_factory=list)
    target_proxies: list[str] = Field(default_factory=list)
    allocation_contract: dict[str, Any] = Field(default_factory=dict)
    saturation_feedback: str | None = None
    target_region: str = Field(default="USA", description="Active simulation region")
    target_universe: str = Field(
        default="TOP3000", description="Active simulation universe"
    )
    market_delay: int = Field(default=1, ge=0, description="Active execution delay")
    min_required_coverage: float = Field(
        default=0.65, ge=0, le=1, description="Required field coverage"
    )


class ThematicFieldRole(StrictContractModel):
    """Semantic role assignment for a curated datafield."""

    field: str = Field(min_length=1, description="Catalog field name")
    role: str = Field(
        description="Role: CORE_PRICE_ANCHOR, CORE_FUNDAMENTAL_SIGNAL, SCALE_DENOMINATOR, REGIME_RISK_NORMALIZATION, GROUPING_FIELD, EXHAUSTION_SIGNAL, etc."
    )
    rationale: str = Field(
        default="", description="Economic and financial rationale for role assignment"
    )


class ThematicDatafieldSelection(StrictContractModel):
    """Structured curation response from LLM Data Architect."""

    selected_fields: list[str] = Field(
        default_factory=list, description="Curated catalog datafields"
    )
    field_roles: list[ThematicFieldRole] = Field(
        default_factory=list, description="Assigned roles for each field"
    )
    recommended_grouping_fields: list[str] = Field(
        default_factory=list, description="Recommended grouping/neutralization fields"
    )
    thematic_summary: str = Field(
        default="", description="Summary of the thematic selection"
    )
