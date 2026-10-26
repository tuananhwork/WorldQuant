"""Research lab models helpers split from research_lab."""

from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import TYPE_CHECKING, Any

from pydantic import Field, field_validator, model_validator

from brain_research.application.research_lab_types import NoveltyConflict, ResearchLane
from brain_research.domain.models_core import StrictModel, utc_now
from brain_research.domain.models_research import (
    ExpectedDirection,
    ExpressionCoverage,
)
from brain_research.llm_contracts.base import StrictContractModel

if TYPE_CHECKING:
    from brain_research.application.research_lab_types import (
        NoveltyConflict,
        ResearchLane,
    )

logger = logging.getLogger(__name__)


class ThesisProposal(StrictContractModel):
    """LLM contract for one economic thesis, without formula or field names."""

    title: str = Field(min_length=3, max_length=256)
    statement: str = Field(min_length=20, max_length=2_048)
    mechanism: str = Field(min_length=20, max_length=4_096)
    expected_direction: str = Field(default="positive", max_length=32)
    holding_horizon_days: int = Field(default=20, ge=1, le=10_000)
    required_intents: list[str] = Field(min_length=1, max_length=8)
    target_categories: list[str] = Field(default_factory=list, max_length=8)
    # Provider output may omit this list; ``ResearchLab`` binds the sole
    # per-turn dossier claim and then enforces non-empty canonical evidence.
    supporting_claim_ids: list[str] = Field(default_factory=list, max_length=8)
    testable_predictions: list[str] = Field(min_length=1, max_length=5)
    falsifiers: list[str] = Field(min_length=1, max_length=5)
    novelty_axis: str = Field(min_length=3, max_length=256)
    assumptions: list[str] = Field(default_factory=list, max_length=8)

    @model_validator(mode="before")
    @classmethod
    def normalize_provider_aliases(cls, value: object) -> object:
        if not isinstance(value, dict):
            return value
        data = dict(value)
        aliases = {
            "hypothesis": "statement",
            "economic_mechanism": "mechanism",
            "rationale": "mechanism",
            "direction": "expected_direction",
            "required_data_intents": "required_intents",
            "conceptual_intents": "required_intents",
            "claim_ids": "supporting_claim_ids",
            "predictions": "testable_predictions",
            "falsification_conditions": "falsifiers",
            "novelty": "novelty_axis",
        }
        for source, target in aliases.items():
            if target not in data and source in data:
                data[target] = data[source]
            data.pop(source, None)
        if "holding_horizon_days" not in data and "holding_horizon" in data:
            raw_horizon = str(data["holding_horizon"] or "")
            numbers = re.findall(r"\d+", raw_horizon)
            if numbers:
                value_days = int(numbers[0])
                lowered = raw_horizon.lower()
                if "month" in lowered:
                    value_days *= 20
                elif "week" in lowered:
                    value_days *= 5
                data["holding_horizon_days"] = max(1, value_days)
            else:
                data["holding_horizon_days"] = 20
        data.pop("holding_horizon", None)
        return data

    @field_validator("expected_direction", mode="before")
    @classmethod
    def normalize_direction(cls, value: object) -> str:
        normalized = " ".join(str(value or "positive").strip().lower().split())
        if "negative" in normalized and "positive" not in normalized:
            return "negative"
        if "null" in normalized or "neutral" in normalized:
            return "null"
        if "positive" in normalized:
            return "positive"
        if normalized.startswith("go long") or (
            "long" in normalized and "short" in normalized
        ):
            return "positive"
        if normalized.startswith("go short"):
            return "negative"
        if normalized.startswith("long"):
            return "positive"
        if normalized.startswith("short"):
            return "negative"
        if "long" in normalized and "short" not in normalized:
            return "positive"
        if "short" in normalized and "long" not in normalized:
            return "negative"
        raise ValueError("expected_direction must describe positive, negative, or null")


class ResearchTurn(StrictModel):
    """One admitted discovery turn and its downstream feasibility evidence."""

    run_id: str
    turn_id: str
    turn_index: int = Field(ge=1)
    lane: ResearchLane
    topic: str
    packet_id: str
    source_id: str
    source_uri: str
    source_sha256: str = Field(min_length=64, max_length=64)
    source_tier: str
    source_retrieved_at: datetime
    claim_ids: list[str] = Field(min_length=1, max_length=8)
    title: str
    statement: str
    mechanism: str
    expected_direction: ExpectedDirection
    holding_horizon_days: int = Field(ge=1, le=10_000)
    required_intents: list[str] = Field(min_length=1, max_length=8)
    target_categories: list[str] = Field(default_factory=list, max_length=8)
    target_intents: list[str] = Field(default_factory=list, max_length=8)
    testable_predictions: list[str] = Field(min_length=1, max_length=5)
    falsifiers: list[str] = Field(min_length=1, max_length=5)
    novelty_axis: str
    assumptions: list[str] = Field(default_factory=list, max_length=8)
    mechanism_signature: str = Field(min_length=64, max_length=64)
    intent_signature: str = Field(min_length=64, max_length=64)
    independence_score: float = Field(ge=0.0, le=1.0)
    independent_of_prior: bool
    novelty_conflicts: list[NoveltyConflict] = Field(default_factory=list, max_length=8)
    card_hash: str
    transferability_status: str
    transferability_reason: str
    field_map_status: str
    selected_fields: list[str] = Field(default_factory=list, max_length=32)
    field_map: dict[str, Any] = Field(default_factory=dict)
    expressions: list[str] = Field(default_factory=list, max_length=8)
    expression_signatures: list[str] = Field(default_factory=list, max_length=8)
    expression_coverage: list[ExpressionCoverage] = Field(
        default_factory=list, max_length=8
    )
    expression_status: str = "NOT_REQUESTED"
    generation_usage: dict[str, float] = Field(default_factory=dict)
    citation_repaired: bool = False
    llm_model: str
    proposal_attempts: int = Field(ge=1)
    created_at: datetime = Field(default_factory=utc_now)
