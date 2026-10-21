"""Syntax repair may not redesign economic parameters or input dependencies."""

from unittest.mock import MagicMock

import pytest

from brain_research.llm_contracts.refinement import (
    SyntaxRepairInput,
    SyntaxRepairResponse,
    SyntaxRepairTask,
)


@pytest.mark.parametrize(
    ("original", "repaired"),
    [
        ("divide(close,max(volume,1000000))", "divide(close,max(volume,1))"),
        (
            "add(rank(close),multiply(0.5,rank(volume)))",
            "add(rank(close),rank(volume))",
        ),
        ("rank(close)", "rank(volume)"),
        ("divide(close,volume)", "multiply(close,volume)"),
        ("divide(close,volume)", "divide(volume,close)"),
        ("multiply(.5,close)", "multiply(.8,close)"),
    ],
)
def test_repair_rejects_changed_constants_or_dependencies(
    original: str, repaired: str
) -> None:
    client = MagicMock()
    client.complete_json.return_value = SyntaxRepairResponse(expression=repaired)
    with pytest.raises(ValueError, match="semantic redesign"):
        SyntaxRepairTask().execute(
            client,
            SyntaxRepairInput(
                broken_expression=original,
                syntax_error_message="Invalid expression",
                allowed_operators=["add", "divide", "max", "rank", "multiply"],
            ),
        )


def test_repair_allows_positional_grammar_without_parameter_changes() -> None:
    client = MagicMock()
    client.complete_json.return_value = SyntaxRepairResponse(
        expression="ts_mean(close,20)"
    )
    result = SyntaxRepairTask().execute(
        client,
        SyntaxRepairInput(
            broken_expression="ts_mean(close, d=20)",
            syntax_error_message="Keyword arguments unsupported",
            allowed_operators=["ts_mean"],
        ),
    )
    assert result.expression == "ts_mean(close,20)"
