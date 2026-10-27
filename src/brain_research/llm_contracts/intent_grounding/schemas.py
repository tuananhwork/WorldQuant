"""Schemas for LLM grounding of economic intents onto catalog datafields."""

from __future__ import annotations

from pydantic import Field

from brain_research.llm_contracts.base import StrictContractModel


class GroundingCandidate(StrictContractModel):
    """One catalog datafield the model may select for an intent."""

    name: str
    category: str = ""
    description: str = Field(default="", max_length=240)
    data_type: str = ""
    coverage: float | None = None


class IntentGroundingRequest(StrictContractModel):
    """One economic intent together with its catalog-retrieved candidate fields."""

    intent: str = Field(min_length=1, max_length=128)
    candidates: list[GroundingCandidate] = Field(default_factory=list, max_length=60)


class IntentGroundingInput(StrictContractModel):
    """Intents to ground for one hypothesis batch."""

    hypothesis_statement: str = ""
    requests: list[IntentGroundingRequest] = Field(min_length=1, max_length=16)


class IntentGrounding(StrictContractModel):
    """The datafields the model judges to measure one intent."""

    intent: str
    selected_fields: list[str] = Field(
        default_factory=list,
        max_length=6,
        description="Candidate names measuring the intent; empty when none does",
    )
    rationale: str = Field(default="", max_length=512)


class IntentGroundingOutput(StrictContractModel):
    """Grounding decision for every requested intent."""

    groundings: list[IntentGrounding] = Field(default_factory=list, max_length=16)
