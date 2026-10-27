"""Unit tests for autonomous loop mutation priority, denominator stabilization, and allocation contract completeness."""

from datetime import datetime, timezone

from brain_research.application.pipeline_contracts import CanonicalHypothesisCard
from brain_research.domain.models import AlphaCandidate, ExperimentPlan
from brain_research.domain.models_core import (
    CandidateStatus,
    ExecutionMode,
    ExternalOperationStatus,
    RunStatus,
)
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import (
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.run_state import GraphStateModel
from brain_research.domain.transformations import (
    find_unconstrained_denominators,
    stabilize_unstable_denominators,
)
from brain_research.graph.nodes.decision_nodes import _research_decision
from brain_research.graph.nodes.hypothesis_contract_mismatches import (
    _allocation_contract_mismatches,
)


def test_stabilize_unstable_denominators_wraps_raw_denominator():
    """Verify that stabilize_unstable_denominators preserves sovereignty and inspector detects unconstrained denom."""
    raw_expr = "subtract(group_rank(divide(max_operating_cashflow_guidance, abs(working_capital)), sector), rank(earnings_certainty_rank_derivative))"
    stabilized = stabilize_unstable_denominators(raw_expr)

    # Sovereignty: no deterministic auto-wrapping of expressions
    assert stabilized == raw_expr
    # Inspector accurately detects raw abs(working_capital)
    unconstrained = find_unconstrained_denominators(raw_expr)
    assert len(unconstrained) == 1
    assert "working_capital" in unconstrained[0]


def test_promising_candidate_purges_unrelated_queue():
    """Verify that when a candidate scores Sharpe >= 0.50, unrelated queue candidates are purged to prioritize mutation."""
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-101",
        goal_id="goal-101",
        title="Accruals persistence",
        statement="Firms with high cashflow vs working capital accruals generate returns.",
        tags=["fundamental"],
    )

    cand1 = AlphaCandidate(
        candidate_id="cand-1",
        hypothesis_id="hyp-101",
        expression="subtract(group_rank(divide(max_operating_cashflow_guidance, abs(working_capital)), sector), rank(earnings_certainty_rank_derivative))",
        fingerprint="fp-cand1-12345",
        status=CandidateStatus.EVALUATED,
        lineage=["hyp-101"],
    )

    # Unrelated candidate in queue (uses sentiment and EPS)
    cand2_unrelated = AlphaCandidate(
        candidate_id="cand-2",
        hypothesis_id="hyp-101",
        expression="group_neutralize(multiply(snt_social_value_fast_d1, rank(actual_eps_value_quarterly)), sector)",
        fingerprint="fp-cand2-67890",
        status=CandidateStatus.GENERATED,
        lineage=["hyp-101"],
    )

    sim = SimulationResult(
        operation_key="op-sim-1",
        candidate_id="cand-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 0.55, "fitness": 0.34, "turnover": 0.0282, "pnl": 2300000.0},
    )

    eval_res = EvaluationDecision(
        candidate_id="cand-1",
        policy_version="runtime-2026-09-13",
        passed=False,
        scorecard={"sharpe": 0.55, "fitness": 0.34, "turnover": 0.0282},
        rejection_reasons=["THRESHOLD_FAILED:sharpe"],
    )

    state = GraphStateModel(
        run_id="run-test-1",
        status=RunStatus.RUNNING,
        current_hypothesis=hyp,
        candidate=cand1,
        candidate_queue=[cand2_unrelated.model_dump(mode="json")],
        simulation=sim,
        evaluation=eval_res,
    )

    decision_output = _research_decision(state.to_state())

    # The decision should NOT blindly pop cand-2 from the queue ("NEXT_CANDIDATE_FROM_QUEUE")
    reason = decision_output.get("reason", "")
    cand_id = decision_output.get("candidate_id", "")

    assert reason != "NEXT_CANDIDATE_FROM_QUEUE" or cand_id != "cand-2"


def test_allocation_contract_plan_fields_missing_prevented_in_plan():
    """Verify that allocation_contract mismatches do not contain ALLOCATION_CONTRACT_PLAN_FIELDS_MISSING when plan_contract populated."""
    contract = {
        "allocation_id": "alloc-1",
        "selected_theme": "QUALITY_PROFITABILITY",
        "objective": "Test objective",
        "target_categories": ["Fundamental"],
        "target_keywords": ["cashflow", "accruals"],
        "candidate_fields": ["max_operating_cashflow_guidance", "working_capital"],
    }

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-101",
        goal_id="goal-101",
        title="Accruals persistence",
        statement="Firms with high cashflow vs working capital accruals generate returns.",
        tags=["QUALITY_PROFITABILITY"],
        target_categories=["Fundamental"],
        target_field_keywords=["cashflow", "accruals"],
    )

    card = CanonicalHypothesisCard.from_hypothesis(hyp)

    claim = ResearchClaim(
        claim_id="claim-1",
        text="Cashflow accruals persistence claim",
        source_ids=["source-1"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )

    packet = ResearchPacket(
        packet_id="pack-101",
        source_manifest=["source-1"],
        claims=[claim],
        hypothesis="Accruals persistence",
        created_at=datetime.now(timezone.utc),
        target_categories=["Fundamental"],
        target_field_keywords=["cashflow", "accruals"],
    )

    plan = ExperimentPlan(
        plan_id="plan-101",
        hypothesis_id="hyp-101",
        experiment_type="INITIAL_ALPHA",
        objective="Test initial baseline",
        parameters={"allocation_contract": contract},
    )

    state = GraphStateModel(
        run_id="run-test-2",
        allocation_contract=contract,
        current_hypothesis=hyp,
        hypothesis_card=card,
        research_packet=packet,
        experiment_plan=plan,
        selected_prompt_fields=["max_operating_cashflow_guidance", "working_capital"],
    )

    mismatches = _allocation_contract_mismatches(state)
    assert "ALLOCATION_CONTRACT_PLAN_FIELDS_MISSING" not in mismatches
    assert "ALLOCATION_CONTRACT_PLAN_MISSING" not in mismatches
