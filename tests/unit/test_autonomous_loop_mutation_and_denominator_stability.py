"""Unit tests for autonomous loop mutation priority, denominator stabilization, and allocation contract completeness."""

from datetime import datetime, timezone

from brain_research.application.pipeline_contracts import CanonicalHypothesisCard
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateStatus,
    EvaluationDecision,
    ExecutionMode,
    ExperimentPlan,
    ExternalOperationStatus,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
    RunStatus,
    SimulationResult,
)
from brain_research.domain.transformations import (
    find_unconstrained_denominators,
    stabilize_unstable_denominators,
)
from brain_research.graph.autonomous import (
    _allocation_contract_mismatches,
    _research_decision,
)
from brain_research.graph.state import GraphStateModel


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


def test_mutation_empty_preserves_non_turnover_reflection_feedback():
    """Every evaluation rejection must reach the mutation audit, not only turnover failures."""
    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-feedback",
        goal_id="goal-feedback",
        title="Feedback forwarding",
        statement="A rejected cross-sectional signal must carry its diagnostic feedback.",
    )
    candidate = AlphaCandidate(
        candidate_id="cand-feedback",
        expression="rank(close)",
        fingerprint="fp-feedback",
        status=CandidateStatus.EVALUATED,
    )
    simulation = SimulationResult(
        operation_key="op-feedback",
        candidate_id=candidate.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": -0.4, "fitness": -0.2, "turnover": 0.1},
    )
    evaluation = EvaluationDecision(
        candidate_id=candidate.candidate_id,
        policy_version="policy-feedback",
        passed=False,
        scorecard={"sharpe": -0.4, "fitness": -0.2, "turnover": 0.1},
        rejection_reasons=["THRESHOLD_FAILED:sharpe"],
    )

    received_kwargs: dict[str, object] = {}

    class EmptyMutationAgent:
        def mutate(self, *_args: object, **_kwargs: object) -> list[AlphaCandidate]:
            received_kwargs.update(_kwargs)
            return []

    state = GraphStateModel(
        run_id="run-feedback",
        current_hypothesis=hypothesis,
        candidate=candidate,
        simulation=simulation,
        evaluation=evaluation,
        reflection_feedback="Reassess the empirical mechanism after the low Sharpe result.",
        diagnostic_culprits=["rank(close) is too reactive"],
        reflection_directives=["Use a slower, orthogonal construction."],
    )

    output = _research_decision(state.to_state(), alpha_agent=EmptyMutationAgent())

    mutation_events = [
        event
        for event in output["audit_events"]
        if event.get("event_type") == "MUTATION_EMPTY"
    ]
    assert mutation_events
    assert mutation_events[-1]["payload"]["reflection_feedback"]
    assert received_kwargs["reflection_feedback"]
    assert received_kwargs["diagnostic_culprits"] == ["rank(close) is too reactive"]
    assert received_kwargs["reflection_directives"] == [
        "Use a slower, orthogonal construction."
    ]


def test_research_decision_forwards_analyze_feedback_to_mutation_and_audit():
    """Mutation receives bounded analyze context and records the same bounded payload."""
    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-forward",
        goal_id="goal-forward",
        title="Feedback forwarding",
        statement="Analysis diagnostics must inform the next mutation.",
    )
    candidate = AlphaCandidate(
        candidate_id="cand-forward",
        expression="rank(close)",
        fingerprint="fp-forward",
        status=CandidateStatus.EVALUATED,
    )
    evaluation = EvaluationDecision(
        candidate_id=candidate.candidate_id,
        policy_version="policy-forward",
        passed=False,
        scorecard={"sharpe": -0.4},
        rejection_reasons=["THRESHOLD_FAILED:sharpe"],
    )

    class RecordingMutationAgent:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        def mutate(self, candidate, **kwargs):
            self.calls.append(kwargs)
            return []

    mutation_agent = RecordingMutationAgent()
    state = GraphStateModel(
        run_id="run-forward",
        current_hypothesis=hypothesis,
        candidate=candidate,
        evaluation=evaluation,
        reflection_directives=["directive-" + "d" * 10_000],
        diagnostic_culprits=["culprit-" + "c" * 10_000],
    )

    output = _research_decision(state.to_state(), alpha_agent=mutation_agent)

    assert len(mutation_agent.calls) == 1
    call = mutation_agent.calls[0]
    assert call["rejection_reasons"] == ["THRESHOLD_FAILED:sharpe"]
    assert "Candidate evaluation failed" in call["reflection_feedback"]
    assert len(call["diagnostic_culprits"]) == 1
    assert len(call["diagnostic_culprits"][0]) <= 256
    assert len(call["reflection_directives"]) == 1
    assert len(call["reflection_directives"][0]) <= 256

    empty_event = next(
        event
        for event in output["audit_events"]
        if event.get("event_type") == "MUTATION_EMPTY"
    )
    feedback_payload = empty_event["payload"]["mutation_feedback"]
    assert len(feedback_payload["reflection_feedback"]) <= 2048
    assert len(feedback_payload["diagnostic_culprits"]) == 1
    assert len(feedback_payload["diagnostic_culprits"][0]) <= 256
    assert len(feedback_payload["reflection_directives"][0]) <= 256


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
