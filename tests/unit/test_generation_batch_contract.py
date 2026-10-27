"""The generation output contract must not offer an empty batch as a valid answer."""

import pytest
from pydantic import ValidationError

from brain_research.llm_contracts.generation.schemas import (
    GeneratedAlphaBatch,
    GeneratedCandidate,
)


def test_batch_without_candidates_violates_the_output_contract() -> None:
    with pytest.raises(ValidationError):
        GeneratedAlphaBatch.model_validate({"hypothesis": "h", "candidates": []})


def test_json_schema_sent_to_the_provider_requires_at_least_one_candidate() -> None:
    schema = GeneratedAlphaBatch.model_json_schema()
    assert schema["properties"]["candidates"]["minItems"] >= 1


def test_single_candidate_batch_is_valid() -> None:
    batch = GeneratedAlphaBatch(
        hypothesis="h", candidates=[GeneratedCandidate(expression="rank(close)")]
    )
    assert batch.expressions == ["rank(close)"]
