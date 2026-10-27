"""Shared LLM test doubles."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from brain_research.llm_contracts.intent_grounding import IntentGroundingOutput


def ground_aware(response: Any) -> Callable[..., Any]:
    """complete_json side effect: empty intent grounding, ``response`` for everything else."""

    def _complete_json(**kwargs: Any) -> Any:
        if kwargs.get("response_model") is IntentGroundingOutput:
            return IntentGroundingOutput()
        return response

    return _complete_json
