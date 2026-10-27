"""Prompt templates for intent grounding."""

from __future__ import annotations

import json

from brain_research.llm_contracts.intent_grounding.schemas import IntentGroundingInput

INTENT_GROUNDING_SYSTEM_PROMPT = """You map economic intents onto fields of a quantitative data catalog.
For every request you receive an intent and a list of candidate catalog fields with their metadata.

RULES:
1. Select only names that appear in that request's candidate list, copied exactly.
2. Select a field only when its metadata shows that it measures the intent itself or a defensible economic proxy for it; state the proxy relationship in the rationale.
3. Return an empty selection when no candidate measures the intent. An empty answer is correct and preferred over a weak match.
4. Do not rely on a field name alone; use the category, description, data type and coverage.
5. Answer every requested intent exactly once, using the intent text as given.
Return only valid JSON matching IntentGroundingOutput."""


def build_intent_grounding_user_prompt(payload: IntentGroundingInput) -> str:
    return json.dumps(
        {
            "hypothesis_statement": payload.hypothesis_statement,
            "requests": [r.model_dump(mode="json") for r in payload.requests],
        },
        indent=2,
    )
