from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.domain.models import (
    AlphaCandidate,
    CandidateStatus,
    EvaluationDecision,
    ExecutionMode,
    ExternalOperationStatus,
    ResearchHypothesis,
    SimulationResult,
    SubmissionRecord,
    SubmissionStatus,
)
from brain_research.graph.autonomous import (
    _browser_submit,
    _research_decision,
    _simulation_semantic_errors,
    build_evaluation_reflection_feedback,
)
from brain_research.graph.state import GraphStateModel


def test_mutation_intent_preservation_and_preflight_gate_alignment() -> None:
    candidate = AlphaCandidate(
        candidate_id="cand-parent-1",
        expression="rank(close)",
        fingerprint="fp-parent-1",
        hypothesis_id="hyp-123",
        card_hash="hash-123",
        field_intents=["price_momentum"],
        status=CandidateStatus.EVALUATED,
    )
    state = GraphStateModel(
        run_id="run-test",
        candidate=candidate,
        field_intent_map=None,
    )
    errors = _simulation_semantic_errors(state)
    assert errors == []


def test_auto_universe_escalation_for_high_pnl_or_concentrated_weight() -> None:
    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-5252",
        title="DuPont Margin Decomposition",
        statement="Margin decomposition alpha",
    )
    candidate = AlphaCandidate(
        candidate_id="cand-5252",
        expression="rank(close)",
        fingerprint="fp-5252",
        status=CandidateStatus.EVALUATED,
    )
    simulation = SimulationResult(
        operation_key="op-5252",
        candidate_id="cand-5252",
        execution_mode=ExecutionMode.REAL,
        status=ExternalOperationStatus.SUCCEEDED,
        metrics={"pnl": 5955360.0, "sharpe": 0.91, "fitness": 0.53, "turnover": 0.361},
        checks=[{"name": "CONCENTRATED_WEIGHT", "result": "FAIL"}],
    )
    evaluation = EvaluationDecision(
        candidate_id="cand-5252",
        policy_version="v1",
        passed=False,
        rejection_reasons=["THRESHOLD_FAILED:sharpe", "WQ_CHECK_FAILED:CONCENTRATED_WEIGHT"],
    )
    state = GraphStateModel(
        run_id="run-5252",
        current_hypothesis=hypothesis,
        candidate=candidate,
        simulation=simulation,
        evaluation=evaluation,
        simulation_settings={"region": "USA", "universe": "TOP500", "delay": "1"},
    )
    output = _research_decision(state.to_state())
    # Verify universe escalation to TOP3000
    assert output.get("simulation_settings", {}).get("universe") == "TOP3000"


def test_feedback_context_propagation_for_concentrated_weight_and_low_sharpe() -> None:
    feedback = build_evaluation_reflection_feedback(
        candidate_expr="rank(close)",
        metrics={"pnl": 5955360.0, "sharpe": 0.91, "fitness": 0.53},
        rejection_reasons=["THRESHOLD_FAILED:sharpe", "CONCENTRATED_WEIGHT"],
    )
    assert "CONCENTRATED_WEIGHT" in feedback
    assert "group_neutralize" in feedback
    assert "TOP3000" in feedback


def test_submission_gate_transitions_to_submitted_status() -> None:
    candidate = AlphaCandidate(
        candidate_id="cand-sub-1",
        expression="group_neutralize(ts_decay_linear(rank(close), 10), subindustry)",
        fingerprint="fp-sub-1",
        status=CandidateStatus.EVALUATED,
    )
    submission_res = SubmissionRecord(
        operation_key="sub-op-1",
        candidate_id="cand-sub-1",
        candidate_fingerprint="fp-sub-1",
        status=SubmissionStatus.SUCCEEDED,
        external_id="WQ-ALPHA-9999",
        request_hash="hash-sub-1",
        evidence_refs=["cand-sub-1"],
    )
    state = GraphStateModel(
        run_id="run-sub",
        candidate=candidate,
        simulation=SimulationResult(
            operation_key="sub-op-1",
            candidate_id="cand-sub-1",
            execution_mode=ExecutionMode.REAL,
            status=ExternalOperationStatus.SUCCEEDED,
            metrics={"sharpe": 1.45, "fitness": 0.85, "turnover": 0.25},
        ),
        evaluation=EvaluationDecision(
            candidate_id="cand-sub-1",
            policy_version="v1",
            passed=True,
            rejection_reasons=[],
        ),
        submission=submission_res,
        submission_request={
            "operation_key": "sub-op-1",
            "candidate_id": "cand-sub-1",
            "candidate_fingerprint": "fp-sub-1",
            "policy_version": "v1",
            "evidence_refs": ["cand-sub-1"],
            "autonomous_submit_enabled": True,
            "expression": candidate.expression,
            "settings": {"universe": "TOP3000"},
        },
    )
    browser = MagicMock()
    browser.submit.return_value = submission_res
    browser.get_known_submitted_alphas.return_value = []
    store = MagicMock()
    store.get.return_value = None
    store.create_pending.return_value = (submission_res, True)
    store.update.return_value = submission_res

    node = _browser_submit(browser, store)
    output = node(state.to_state())
    assert output["status"] == "COMPLETED"
    cand_dict = output["candidate"]
    assert cand_dict["status"] == CandidateStatus.SUBMITTED.value
    assert cand_dict["alpha_id"] == "WQ-ALPHA-9999"
