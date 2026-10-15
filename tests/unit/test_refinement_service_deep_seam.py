"""Tests for RefinementService deep seam (ADR-210, codebase-design)."""

from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.agents.alpha.modeler import RefinementService
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import AlphaCandidate
from brain_research.llm_contracts.refinement.schemas import (
    AlphaRefinementResponse,
    RefinedAlphaCandidate,
    RefinementInput,
)


def test_refinement_service_executes_and_validates_candidates():
    mock_client = MagicMock()
    # Mock LLM returning candidate with bounded denominator
    mock_client.complete_json.return_value = AlphaRefinementResponse(
        refined_candidates=[
            RefinedAlphaCandidate(
                expression="divide(close, max(rank(open), 0.01))",
                rationale="Momentum ratio with bounded rank denominator",
            )
        ]
    )

    service = RefinementService(client=mock_client, catalog=default_catalog())
    payload = RefinementInput(
        candidate_id="cand-001",
        expression="rank(close)",
        hypothesis_id="hyp-001",
        directive="Improve Sharpe ratio",
    )

    candidates = service.refine(payload)
    assert len(candidates) == 1
    cand = candidates[0]
    assert isinstance(cand, AlphaCandidate)
    assert cand.candidate_id == "cand-001-ref-1"
    # Verify Pure LLM Formula Sovereignty: expression is preserved without mechanical AST mutation
    assert cand.expression == "divide(close,max(rank(open),0.01))"
    assert "0.001" not in cand.expression
