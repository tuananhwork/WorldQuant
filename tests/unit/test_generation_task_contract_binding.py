"""Tests verifying AlphaGenerationTask contract binding and reprompting (ADR-205)."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

from brain_research.domain.alpha import default_catalog
from brain_research.llm_contracts.generation.schemas import (
    AlphaGenerationInput,
    GeneratedAlphaBatch,
    GeneratedCandidate,
)
from brain_research.llm_contracts.generation.task import AlphaGenerationTask


def test_alpha_generation_task_contract_binding_and_reprompt() -> None:
    """Verify AlphaGenerationTask calls complete_json with correct schema and reprompts on AST failure."""
    catalog = default_catalog()
    mock_client = MagicMock()

    call_count = 0

    def mock_complete_json(*args: Any, **kwargs: Any) -> Any:
        nonlocal call_count
        call_count += 1
        # First attempt returns invalid expression, second attempt returns valid
        if call_count == 1:
            return GeneratedAlphaBatch(
                hypothesis="Momentum signal",
                candidates=[
                    GeneratedCandidate(expression="invalid_unregistered_func(close)")
                ],
            )
        return GeneratedAlphaBatch(
            hypothesis="Momentum signal",
            candidates=[
                GeneratedCandidate(
                    expression="group_neutralize(rank(close), subindustry)"
                )
            ],
        )

    mock_client.complete_json = mock_complete_json

    gen_input = AlphaGenerationInput(
        hypothesis_statement="Short term price momentum reverses over 5-day horizon.",
        hypothesis_id="hyp-test-123",
        candidate_fields=["close", "volume", "subindustry"],
        allowed_operators=["group_neutralize", "rank", "ts_decay_linear"],
        grouping_fields=["subindustry"],
        target_universe="TOP3000",
        target_region="USA",
        market_delay=1,
    )

    from brain_research.domain.alpha import ExpressionCompiler

    compiler = ExpressionCompiler(catalog)
    task = AlphaGenerationTask()

    result = task.execute_with_reprompt(
        mock_client,
        gen_input,
        compiler=compiler,
        max_reprompt_attempts=2,
    )

    assert isinstance(result, GeneratedAlphaBatch)
    assert call_count == 2
    assert "group_neutralize(rank(close), subindustry)" in result.expressions
