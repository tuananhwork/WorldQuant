from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.application.robustness import RobustnessService
from brain_research.application.submission import SubmissionService
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import RunStatus
from brain_research.domain.models_execution import (
    EvaluationDecision,
    SimulationResult,
    SubmissionRequest,
)
from brain_research.domain.run_state import GraphState
from brain_research.graph.nodes.decision_promotion import (
    _browser_submit,
    _robustness_agent,
)


def test_robustness_agent_preserves_already_passed_candidate() -> None:
    """When a candidate has already passed evaluation, robustness_agent must preserve the original expression."""
    catalog = default_catalog()
    browser = MagicMock()

    base_expr = (
        "group_rank(ts_decay_linear(multiply(rank(close), rank(volume)), 2), sector)"
    )
    candidate = AlphaCandidate(
        candidate_id="cand-opt-1",
        expression=base_expr,
        fingerprint="fp-base-1",
    )

    simulation = SimulationResult(
        operation_key="op-sim-1",
        candidate_id="cand-opt-1",
        status="SUCCEEDED",
        execution_mode="REAL",
        metrics={"sharpe": 1.64, "fitness": 1.18, "turnover": 0.26},
    )

    evaluation = EvaluationDecision(
        candidate_id="cand-opt-1",
        policy_version="eval-v1",
        passed=True,
        status="EVALUATED",
        scorecard={"sharpe": 1.64, "fitness": 1.18, "turnover": 0.26},
    )

    state: GraphState = {
        "run_id": "run-test-1",
        "iteration_id": "iteration-1",
        "candidate": candidate.model_dump(mode="json"),
        "candidate_id": candidate.candidate_id,
        "simulation": simulation.model_dump(mode="json"),
        "evaluation": evaluation.model_dump(mode="json"),
        "status": RunStatus.RUNNING.value,
        "experiments": [],
        "errors": [],
        "audit_events": [],
    }

    # Mock robustness service that produces a passing perturbation variant with slightly higher Sharpe
    mock_rob_service = MagicMock(spec=RobustnessService)
    from brain_research.domain.robustness_analysis import (
        RobustnessReport,
        RobustnessStatus,
    )

    mock_report = RobustnessReport(
        candidate_id="cand-opt-1",
        base_expression=base_expr,
        status=RobustnessStatus.ROBUST,
        passed=True,
        pass_rate=1.0,
        deflated_sharpe_ratio=1.0,
        parameter_cliff_detected=False,
    )

    perturbed_cand = AlphaCandidate(
        candidate_id="cand-opt-1-neut-scale-sector",
        expression="group_scale(group_rank(ts_decay_linear(multiply(rank(close), rank(volume)), 2), sector), sector)",
        fingerprint="fp-neut-1",
    )
    perturbed_sim = SimulationResult(
        operation_key="op-sim-neut",
        candidate_id="cand-opt-1-neut-scale-sector",
        status="SUCCEEDED",
        execution_mode="REAL",
        metrics={"sharpe": 1.70, "fitness": 1.20, "turnover": 0.25},
    )

    mock_rob_service.generate_full_suite.return_value = [perturbed_cand]
    mock_rob_service.evaluate_results.return_value = mock_report
    mock_rob_service.early_stop_on_first_failure = False
    browser.simulate.return_value = perturbed_sim

    node = _robustness_agent(
        browser, robustness_service=mock_rob_service, catalog=catalog
    )
    output = node(state)

    # The candidate in output MUST be preserved as the original base_expr, NOT the perturbed wrapper
    assert output["candidate"]["candidate_id"] == "cand-opt-1"
    assert output["candidate"]["expression"] == base_expr
    assert "group_scale" not in output["candidate"]["expression"]


def test_submission_service_uses_dynamic_max_self_correlation() -> None:
    """SubmissionService must pass self.max_self_correlation dynamically to check_signal_correlation."""
    store = MagicMock()
    store.get.return_value = None
    store.create_pending.return_value = (MagicMock(), True)
    store.get_signal_correlation_memory.return_value = MagicMock()

    browser = MagicMock()
    service = SubmissionService(store, browser, max_self_correlation=0.72)

    request = SubmissionRequest(
        operation_key="op-sub-1",
        candidate_id="cand-1",
        candidate_fingerprint="fp-1",
        expression="rank(close)",
        alpha_id="alpha-1",
        policy_version="eval-v1",
        evidence_refs=["evidence-1"],
        autonomous_submit_enabled=True,
    )

    from unittest.mock import patch

    with patch(
        "brain_research.domain.portfolio_correlation.check_signal_correlation"
    ) as mock_check:
        mock_check.return_value = MagicMock(is_decorrelated=True)
        service.submit(request, candidate_returns=[0.01, 0.02, 0.03])

        mock_check.assert_called_once()
        _, kwargs = mock_check.call_args
        assert kwargs.get("threshold") == 0.72


def test_robustness_agent_rescues_unpassed_candidate_when_variant_passes() -> None:
    """When a candidate has NOT passed evaluation, robustness_agent can update to a passing variant."""
    catalog = default_catalog()
    browser = MagicMock()

    base_expr = "group_rank(multiply(rank(close), rank(volume)), sector)"
    candidate = AlphaCandidate(
        candidate_id="cand-unpassed-1",
        expression=base_expr,
        fingerprint="fp-base-unpassed",
    )

    simulation = SimulationResult(
        operation_key="op-sim-1",
        candidate_id="cand-unpassed-1",
        status="SUCCEEDED",
        execution_mode="REAL",
        metrics={"sharpe": 1.10, "fitness": 0.85, "turnover": 0.26},
    )

    evaluation = EvaluationDecision(
        candidate_id="cand-unpassed-1",
        policy_version="eval-v1",
        passed=False,
        status="EVALUATED",
        rejection_reasons=["LOW_SHARPE", "LOW_FITNESS"],
        scorecard={"sharpe": 1.10, "fitness": 0.85, "turnover": 0.26},
    )

    state: GraphState = {
        "run_id": "run-test-2",
        "iteration_id": "iteration-1",
        "candidate": candidate.model_dump(mode="json"),
        "candidate_id": candidate.candidate_id,
        "simulation": simulation.model_dump(mode="json"),
        "evaluation": evaluation.model_dump(mode="json"),
        "status": RunStatus.RUNNING.value,
        "experiments": [],
        "errors": [],
        "audit_events": [],
    }

    mock_rob_service = MagicMock(spec=RobustnessService)
    from brain_research.domain.robustness_analysis import (
        RobustnessReport,
        RobustnessStatus,
    )

    mock_report = RobustnessReport(
        candidate_id="cand-unpassed-1",
        base_expression=base_expr,
        status=RobustnessStatus.ROBUST,
        passed=True,
        pass_rate=1.0,
        deflated_sharpe_ratio=1.0,
        parameter_cliff_detected=False,
    )

    passing_variant_cand = AlphaCandidate(
        candidate_id="cand-unpassed-1-neut-sector",
        expression="group_neutralize(group_rank(multiply(rank(close), rank(volume)), sector), sector)",
        fingerprint="fp-neut-pass",
    )
    passing_variant_sim = SimulationResult(
        operation_key="op-sim-pass",
        candidate_id="cand-unpassed-1-neut-sector",
        status="SUCCEEDED",
        execution_mode="REAL",
        metrics={"sharpe": 1.45, "fitness": 1.10, "turnover": 0.22},
    )

    mock_rob_service.generate_full_suite.return_value = [passing_variant_cand]
    mock_rob_service.evaluate_results.return_value = mock_report
    mock_rob_service.early_stop_on_first_failure = False
    browser.simulate.return_value = passing_variant_sim

    node = _robustness_agent(
        browser, robustness_service=mock_rob_service, catalog=catalog
    )
    output = node(state)

    # Since base candidate did NOT pass, it should be updated to the passing robust variant
    assert output["candidate"]["candidate_id"] == "cand-unpassed-1-neut-sector"
    assert output["candidate"]["expression"] == passing_variant_cand.expression


def test_browser_submit_reads_dynamic_jaccard_similarity() -> None:
    """_browser_submit node must pass dynamic policy/settings max_jaccard_similarity to check_in_memory_decorrelation."""
    from brain_research.domain.models_core import SubmissionStatus
    from brain_research.domain.models_execution import SubmissionRecord

    store = MagicMock()
    rec = SubmissionRecord(
        operation_key="op-sub-1",
        candidate_id="cand-1",
        candidate_fingerprint="fp-1",
        request_hash="req-1",
        status=SubmissionStatus.SUCCEEDED,
        external_id="ext-1",
        evidence_refs=["ev-1"],
    )
    store.get.return_value = rec
    browser = MagicMock()
    browser.get_known_submitted_alphas.return_value = [
        {"alpha_id": "prev-1", "fields": ["close", "volume"]}
    ]
    browser.settings = MagicMock(evaluation_max_correlation=0.68)

    request = SubmissionRequest(
        operation_key="op-sub-1",
        candidate_id="cand-1",
        candidate_fingerprint="fp-1",
        expression="rank(close)",
        alpha_id="alpha-1",
        policy_version="eval-v1",
        evidence_refs=["evidence-1"],
        autonomous_submit_enabled=True,
    )

    state: GraphState = {
        "run_id": "run-test-3",
        "iteration_id": "iteration-1",
        "submission_request": request.model_dump(mode="json"),
        "status": RunStatus.RUNNING.value,
        "evaluation_policy": {
            "version": "runtime-v1",
            "max_self_correlation": 0.65,
        },
        "errors": [],
        "audit_events": [],
    }

    from unittest.mock import patch

    with patch(
        "brain_research.graph.nodes.promotion_submit.check_in_memory_decorrelation"
    ) as mock_decorr:
        from brain_research.domain.models import DecorrelationPreCheckResult

        mock_decorr.return_value = DecorrelationPreCheckResult(
            passed=True,
            max_jaccard_similarity=0.0,
            conflicting_fields=[],
            message="passed",
        )
        node = _browser_submit(browser, store)
        node(state)

        mock_decorr.assert_called_once()
        _, kwargs = mock_decorr.call_args
        assert kwargs.get("max_allowed_jaccard") == 0.65
