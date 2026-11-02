"""The cartography contract accepts the shapes the LLM actually returned in live runs.

run58 and run60 each lost a cartography turn (one extra LLM call and ~30 s) because the
final message named concept fields `target_concept` / `mapped_fields` / `economic_rationale`
and echoed catalog metadata (`category`, `coverage`, `delay`) or extra blocks (`status`,
`runtime_environment`). The intent was unambiguous; only the keys differed.
"""

from __future__ import annotations

import json

from brain_research.llm_contracts.cartography.schemas import DataCartographyContract

RUN58_SHAPE = {
    "status": "COMPLETE",
    "cartography_status": "COMPLETED",
    "reasoning_summary": "Skew decoupling mapped to option and volatility fields.",
    "mapped_concepts": [
        {
            "target_concept": "30-day mean implied volatility skew",
            "mapped_fields": ["implied_volatility_mean_skew_30"],
            "economic_rationale": "Downside tail-risk pricing.",
        }
    ],
    "final_selected_fields": ["implied_volatility_mean_skew_30"],
}

RUN60_SHAPE = {
    "cartography_status": "COMPLETED",
    "reasoning_summary": "Sentiment and option fields.",
    "runtime_environment": {"target_region": "USA"},
    "unmapped_concepts": [],
    "mapped_concepts": [
        {
            "concept_name": "news sentiment",
            "mapped_fields": ["mean_composite_sentiment_score"],
            "category": "News",
            "coverage": 1.0,
            "delay": 1,
            "target_concept_index": 0,
        }
    ],
    "final_selected_fields": ["mean_composite_sentiment_score"],
}


def test_alias_concept_keys_and_echoed_metadata_still_parse() -> None:
    contract = DataCartographyContract.model_validate_json(json.dumps(RUN58_SHAPE))

    concept = contract.mapped_concepts[0]
    assert concept.concept_name == "30-day mean implied volatility skew"
    assert concept.selected_fields == ["implied_volatility_mean_skew_30"]
    assert concept.rationale == "Downside tail-risk pricing."


def test_extra_blocks_and_field_metadata_are_dropped() -> None:
    contract = DataCartographyContract.model_validate_json(json.dumps(RUN60_SHAPE))

    assert contract.mapped_concepts[0].selected_fields == [
        "mean_composite_sentiment_score"
    ]
    assert contract.final_selected_fields == ["mean_composite_sentiment_score"]
