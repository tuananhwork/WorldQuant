"""Narrative text in LLM output must never void an otherwise usable response."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from brain_research.llm_contracts.intent_grounding.schemas import IntentGrounding
from brain_research.llm_contracts.refinement.schemas import AlphaRefinementResponse

RUNAWAY = "cleanly safely properly " * 2000


def _refinement(**candidate: Any) -> dict[str, Any]:
    return {"refined_candidates": [{"expression": "rank(close)", **candidate}]}


def test_runaway_rationale_is_truncated_not_rejected() -> None:
    response = AlphaRefinementResponse.model_validate(_refinement(rationale=RUNAWAY))

    candidate = response.refined_candidates[0]
    assert candidate.expression == "rank(close)"
    assert 0 < len(candidate.rationale) <= 4096


@pytest.mark.parametrize(
    "payload",
    [
        {**_refinement(), "reasoning": "extra top-level key"},
        _refinement(confidence=0.9),
    ],
    ids=["extra-response-key", "extra-candidate-key"],
)
def test_unknown_keys_are_ignored(payload: dict[str, Any]) -> None:
    response = AlphaRefinementResponse.model_validate(payload)

    assert [c.expression for c in response.refined_candidates] == ["rank(close)"]


@pytest.mark.parametrize(
    "payload",
    [
        {"refined_candidates": [{"rationale": "no expression"}]},
        {"refined_candidates": [{"expression": ""}]},
        {"refined_candidates": "rank(close)"},
    ],
    ids=["missing-expression", "empty-expression", "not-a-list"],
)
def test_unusable_refinement_is_still_rejected(payload: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        AlphaRefinementResponse.model_validate(payload)


def test_runaway_grounding_rationale_is_truncated() -> None:
    grounding = IntentGrounding.model_validate(
        {"intent": "momentum", "selected_fields": ["close"], "rationale": RUNAWAY}
    )

    assert grounding.selected_fields == ["close"]
    assert 0 < len(grounding.rationale) <= 512
