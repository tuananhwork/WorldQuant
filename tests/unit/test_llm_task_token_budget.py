"""Free-form refinement tasks must bound their output so a runaway reply cannot stall a stage."""

from __future__ import annotations

from typing import Any

from brain_research.llm_contracts.refinement.schemas import (
    AlphaRefinementResponse,
    RefinementInput,
    SyntaxRepairInput,
    SyntaxRepairResponse,
)
from brain_research.llm_contracts.refinement.task import (
    AlphaRefinementTask,
    SyntaxRepairTask,
)


class _RecordingClient:
    def __init__(self, response: Any) -> None:
        self.response = response
        self.kwargs: dict[str, Any] = {}

    def complete_json(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        return self.response


def _assert_bounded(client: _RecordingClient) -> None:
    budget = client.kwargs.get("max_tokens")
    assert isinstance(budget, int) and 0 < budget <= 8192


def test_refinement_requests_are_token_bounded() -> None:
    client = _RecordingClient(AlphaRefinementResponse(refined_candidates=[]))

    AlphaRefinementTask().execute(
        client,  # type: ignore[arg-type]
        RefinementInput(candidate_id="c-1", expression="rank(close)"),
    )

    _assert_bounded(client)


def test_syntax_repair_requests_are_token_bounded() -> None:
    client = _RecordingClient(SyntaxRepairResponse(expression="rank(close)"))

    SyntaxRepairTask().execute(
        client,  # type: ignore[arg-type]
        SyntaxRepairInput(
            broken_expression="rank(close", syntax_error_message="unbalanced"
        ),
    )

    _assert_bounded(client)
