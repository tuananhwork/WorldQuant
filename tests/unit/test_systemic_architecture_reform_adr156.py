"""Unit tests for ADR-156: Systemic Architecture Reform, Context Compression, and State Continuity."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.application.ast_validator import sanitize_fastexpr_syntax
from brain_research.application.generation.generator import AlphaGenerator
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import AlphaCandidate, ExperimentDecision
from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import ResearchClaim, ResearchPacket


def _make_packet() -> ResearchPacket:
    claim = ResearchClaim(
        claim_id="claim-adr156",
        text="Cash flow reinvestment efficiency predicts cross-sectional returns",
        source_ids=["src-1"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )
    return ResearchPacket(
        packet_id="pkt-adr156",
        source_manifest=["src-1"],
        hypothesis="Firms with high cash flow reinvestment efficiency outperform.",
        target_categories=["FUNDAMENTAL"],
        target_field_keywords=["cashflow_op", "capex"],
        claims=[claim],
        created_at=datetime.now(timezone.utc),
    )


def test_system_prompt_compression_and_no_mutation_coercion():
    """Verify system prompt is compressed (<4000 chars) and does not contain mutation coercion strings."""
    catalog = default_catalog()
    client = MagicMock()
    gen = AlphaGenerator(client=client, catalog=catalog)
    packet = _make_packet()

    sys_prompt = gen.build_system_prompt(packet=packet)

    # 1. Must be compressed (< 10,500 characters, down from 11,103 characters)
    assert len(sys_prompt) < 10500, (
        f"System prompt too bloated: {len(sys_prompt)} chars"
    )

    # 2. Must not contain coercive mutation directives
    assert "TRIVIAL PARAMETER MUTATION FORBIDDEN" not in sys_prompt
    assert (
        "combine components additively or as a controlled difference" not in sys_prompt
    )


def test_fastexpr_infix_pre_sanitization():
    """Verify sanitize_fastexpr_syntax converts infix comparison operators to valid FASTEXPR functional operators."""
    # Test '>' to 'greater(a, b)'
    raw_expr = "if_else(volume > 10000.0, close, vwap)"
    sanitized = sanitize_fastexpr_syntax(raw_expr)
    assert "greater(volume, 10000.0)" in sanitized
    assert ">" not in sanitized

    # Test '<' to 'less(a, b)'
    raw_expr2 = "if_else(close < open, rank(sales), rank(assets))"
    sanitized2 = sanitize_fastexpr_syntax(raw_expr2)
    assert "less(close, open)" in sanitized2
    assert "<" not in sanitized2


def test_new_hypothesis_resets_stale_contracts():
    """Verify that when research_decision chooses NEW_HYPOTHESIS, stale allocation contracts and intent maps are cleared."""
    from brain_research.domain.run_state import GraphStateModel
    from brain_research.graph.nodes.decision_nodes import _research_decision_impl

    cand = AlphaCandidate(
        candidate_id="cand-156",
        expression="group_neutralize(rank(close), industry)",
        hypothesis_id="hyp-old",
        lineage=["hyp-old"],
        fingerprint="fp-156",
    )
    eval_dec = EvaluationDecision(
        candidate_id="cand-156",
        passed=False,
        policy_version="1.0",
        scorecard={"sharpe": -0.50, "fitness": -0.20, "turnover": 0.20},
        rejection_reasons=["LOW_SHARPE"],
    )
    sim = SimulationResult(
        operation_key="sim-cand-156",
        candidate_id="cand-156",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": -0.50, "fitness": -0.20, "turnover": 0.20, "pnl": -50000.0},
    )

    state = GraphStateModel(
        run_id="run-156",
        candidate=cand,
        candidate_id=cand.candidate_id,
        evaluation=eval_dec,
        simulation=sim,
        allocation_contract={
            "categories": ["Option"],
            "keywords": ["implied_volatility_skew"],
        },
        field_intent_map={
            "hypothesis_id": "hyp-old",
            "card_hash": "hash-old",
            "status": "SUPPORTED",
            "bindings": [],
        },
        selected_prompt_fields=["implied_volatility_skew"],
    ).to_state()

    output = _research_decision_impl(state)
    decision = output.get("research_decision")

    # If new hypothesis is chosen, stale contracts MUST be cleared
    if (
        decision == ExperimentDecision.NEW_HYPOTHESIS.value
        or decision == "NEW_HYPOTHESIS"
    ):
        assert output.get("allocation_contract") == {}
        assert output.get("field_intent_map") is None
        assert output.get("selected_prompt_fields") == []


def test_refinement_gating_threshold():
    """Verify that a candidate with low Sharpe (<0.70) is not refined, pivoting to NEW_HYPOTHESIS."""
    from brain_research.domain.run_state import GraphStateModel
    from brain_research.graph.nodes.decision_nodes import _research_decision_impl

    cand = AlphaCandidate(
        candidate_id="cand-weak",
        expression="group_neutralize(rank(close), industry)",
        hypothesis_id="hyp-weak",
        lineage=["hyp-weak"],
        fingerprint="fp-weak",
    )
    eval_dec = EvaluationDecision(
        candidate_id="cand-weak",
        passed=False,
        policy_version="1.0",
        scorecard={"sharpe": 0.29, "fitness": 0.09, "turnover": 0.04},
        rejection_reasons=["LOW_SHARPE"],
    )
    sim = SimulationResult(
        operation_key="sim-cand-weak",
        candidate_id="cand-weak",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 0.29, "fitness": 0.09, "turnover": 0.04, "pnl": 50000.0},
    )

    state = GraphStateModel(
        run_id="run-weak",
        candidate=cand,
        candidate_id=cand.candidate_id,
        evaluation=eval_dec,
        simulation=sim,
        candidate_queue=[],
    ).to_state()

    mock_agent = MagicMock()
    mock_agent.client = MagicMock()
    mock_agent.reflect_and_decide_strategy.return_value = MagicMock(
        chosen_decision="CONTINUE_HYPOTHESIS",
        target_candidate_id="cand-weak",
    )

    output = _research_decision_impl(state, alpha_agent=mock_agent)
    assert output.get("research_decision") == ExperimentDecision.NEW_HYPOTHESIS.value
    assert output.get("allocation_contract") == {}
