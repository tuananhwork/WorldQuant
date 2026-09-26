"""Unit tests for Candidate ID Entropy and Collision Elimination (Decision 74)."""

from __future__ import annotations

from typing import Any

from brain_research.agents.alpha_agent import AlphaAgent, _safe_candidate_id
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    AlphaCandidate,
    AlphaRefinementResponse,
    RefinedAlphaCandidate,
    ResearchHypothesis,
    StrategicDecisionType,
    StrategicDirective,
    SynthesisReflectionDecision,
)
from brain_research.graph.nodes.common import safe_candidate_id


class MockModelerClient:
    def __init__(self, responses: list[AlphaRefinementResponse]) -> None:
        self.responses = list(responses)
        self.call_count = 0

    def complete_json(self, **kwargs: Any) -> Any:
        if self.call_count < len(self.responses):
            res = self.responses[self.call_count]
            self.call_count += 1
            return res
        return self.responses[-1]


def test_safe_candidate_id_different_expressions_produce_unique_ids() -> None:
    """Ensure _safe_candidate_id and safe_candidate_id generate unique IDs for different expressions."""
    base_id = "cand-peak123"
    expr1 = "rank(ts_decay_linear(close, 10))"
    expr2 = "group_zscore(returns, subindustry)"
    expr3 = "multiply(-1.0, rank(ts_decay_linear(close, 10)))"

    id1 = _safe_candidate_id(base_id=base_id, action="refine", extra=expr1)
    id2 = _safe_candidate_id(base_id=base_id, action="refine", extra=expr2)
    id3 = _safe_candidate_id(base_id=base_id, action="refine", extra=expr3)

    assert id1 != id2
    assert id1 != id3
    assert id2 != id3

    # Test common.safe_candidate_id
    cid1 = safe_candidate_id(base_id=base_id, action="refine", extra=expr1)
    cid2 = safe_candidate_id(base_id=base_id, action="refine", extra=expr2)
    cid3 = safe_candidate_id(base_id=base_id, action="refine", extra=expr3)

    assert cid1 != cid2
    assert cid1 != cid3
    assert cid2 != cid3


def test_safe_candidate_id_length_and_format() -> None:
    """Candidate IDs should be <= 48 characters and contain root slug + action + hash."""
    long_base_id = "cand-verylongidentifiernamethatexceedsnormalbounds1234567890"
    res_id = _safe_candidate_id(
        base_id=long_base_id, action="refine", extra="rank(close)", max_len=48
    )

    assert len(res_id) <= 48

    common_id = safe_candidate_id(
        base_id=long_base_id, action="refine", extra="rank(close)", max_len=48
    )
    assert len(common_id) <= 48


def test_refine_with_strategic_directive_generates_unique_candidate_ids_across_rounds() -> (
    None
):
    """When refining the same parent candidate across two rounds with different expressions,

    the candidate IDs must NOT collide.
    """
    catalog = default_catalog()
    parent_cand = AlphaCandidate(
        candidate_id="cand-peak-99bac5eb",
        expression="rank(close)",
        fingerprint="fp-peak-1",
        lineage=["seed"],
    )
    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-1",
        statement="Price momentum signals provide positive alpha in equities.",
        title="Price Momentum",
        rationale="Momentum signals provide positive alpha.",
    )
    decision = SynthesisReflectionDecision(
        economic_diagnosis="Sharpe is weak",
        chosen_decision=StrategicDecisionType.DEEP_REFINE,
        target_candidate_id=parent_cand.candidate_id,
        strategic_directives=[
            StrategicDirective(action="Add smoothing", intended_improvement="Sharpe")
        ],
    )

    # Round 1 response
    r1_resp = AlphaRefinementResponse(
        economic_analysis="Adding decay",
        refined_candidates=[
            RefinedAlphaCandidate(
                expression="rank(ts_decay_linear(close, 5))",
                rationale="Smoothing",
                intended_improvements=["Sharpe"],
            ),
            RefinedAlphaCandidate(
                expression="rank(ts_decay_linear(close, 10))",
                rationale="Smoothing 10",
                intended_improvements=["Sharpe"],
            ),
        ],
    )

    # Round 2 response with different expressions
    r2_resp = AlphaRefinementResponse(
        economic_analysis="Adding zscore",
        refined_candidates=[
            RefinedAlphaCandidate(
                expression="group_zscore(close, subindustry)",
                rationale="Cross-sectional standardization",
                intended_improvements=["Turnover"],
            ),
            RefinedAlphaCandidate(
                expression="group_zscore(close, industry)",
                rationale="Industry-level close standardization",
                intended_improvements=["Turnover"],
            ),
        ],
    )

    client1 = MockModelerClient([r1_resp])
    agent1 = AlphaAgent(generator=None, catalog=catalog, client=client1)
    round1_cands = agent1.refine_with_strategic_directive(
        decision=decision,
        target_candidate=parent_cand,
        hypothesis=hypothesis,
    )

    client2 = MockModelerClient([r2_resp])
    agent2 = AlphaAgent(generator=None, catalog=catalog, client=client2)
    round2_cands = agent2.refine_with_strategic_directive(
        decision=decision,
        target_candidate=parent_cand,
        hypothesis=hypothesis,
    )

    assert len(round1_cands) == 2
    assert len(round2_cands) == 2
    assert len({candidate.candidate_id for candidate in round1_cands}) == 2
    assert len({candidate.candidate_id for candidate in round2_cands}) == 2

    r1_ids = {c.candidate_id for c in round1_cands}
    r2_ids = {c.candidate_id for c in round2_cands}

    # CRITICAL: IDs across rounds with different expressions must have 0 overlap!
    collision = r1_ids.intersection(r2_ids)
    assert not collision, f"Found candidate ID collisions across rounds: {collision}"


def test_refine_candidate_with_llm_generates_unique_candidate_ids_across_rounds() -> (
    None
):
    """When using refine_candidate_with_llm across two rounds with different expressions,

    the candidate IDs must NOT collide.
    """
    catalog = default_catalog()
    parent_cand = AlphaCandidate(
        candidate_id="cand-peak-99bac5eb",
        expression="rank(close)",
        fingerprint="fp-peak-1",
    )
    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-1",
        statement="Price momentum signals provide positive alpha in equities.",
        title="Price Momentum",
        rationale="Momentum signals provide positive alpha.",
    )

    # Round 1 response
    r1_resp = AlphaRefinementResponse(
        economic_analysis="Adding decay",
        refined_candidates=[
            RefinedAlphaCandidate(
                expression="rank(ts_decay_linear(close, 5))",
                rationale="Smoothing",
                intended_improvements=["Sharpe"],
            ),
        ],
    )

    # Round 2 response with different expressions
    r2_resp = AlphaRefinementResponse(
        economic_analysis="Adding zscore",
        refined_candidates=[
            RefinedAlphaCandidate(
                expression="group_zscore(close, subindustry)",
                rationale="Cross-sectional standardization",
                intended_improvements=["Turnover"],
            ),
        ],
    )

    client1 = MockModelerClient([r1_resp])
    agent1 = AlphaAgent(generator=None, catalog=catalog, client=client1)
    round1_cands = agent1.refine_candidate_with_llm(
        candidate=parent_cand,
        hypothesis=hypothesis,
    )

    client2 = MockModelerClient([r2_resp])
    agent2 = AlphaAgent(generator=None, catalog=catalog, client=client2)
    round2_cands = agent2.refine_candidate_with_llm(
        candidate=parent_cand,
        hypothesis=hypothesis,
    )

    assert len(round1_cands) == 1
    assert len(round2_cands) == 1

    assert round1_cands[0].candidate_id != round2_cands[0].candidate_id
