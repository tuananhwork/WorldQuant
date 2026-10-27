"""Terminal outcomes describe the active attempt, not unrelated history."""

from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_execution import SimulationResult
from brain_research.domain.models_research import ResearchHypothesis
from brain_research.domain.run_state import GraphStateModel, make_terminal_summary


def _experiment(hypothesis_id: str = "old") -> CandidateExperiment:
    return CandidateExperiment(
        candidate=AlphaCandidate(
            candidate_id="old-candidate",
            expression="rank(close)",
            fingerprint="old",
            hypothesis_id=hypothesis_id,
        ),
        simulation=SimulationResult(
            operation_key="old-op",
            candidate_id="old-candidate",
            status="SUCCEEDED",
            execution_mode="REAL",
        ),
    )


def test_new_hypothesis_does_not_inherit_old_simulation() -> None:
    summary = make_terminal_summary(
        GraphStateModel(
            run_id="scope",
            current_hypothesis=ResearchHypothesis(hypothesis_id="new", statement="New"),
            experiments=[_experiment()],
        ),
        terminal_gate="cartography",
        terminal_reason="INVALID_MAPPING",
    )
    assert summary.hypothesis_id == "new"
    assert summary.history_count == 1
    assert summary.simulation_attempted is False
    assert summary.simulation_status is None
    assert summary.metrics_completeness == "unknown"


def test_active_candidate_does_not_inherit_sibling_outcome() -> None:
    summary = make_terminal_summary(
        GraphStateModel(
            run_id="scope",
            current_hypothesis=ResearchHypothesis(hypothesis_id="old", statement="Old"),
            candidate=AlphaCandidate(
                candidate_id="new-candidate",
                expression="rank(open)",
                fingerprint="new",
                hypothesis_id="old",
            ),
            experiments=[_experiment()],
        ),
        terminal_gate="expression",
        terminal_reason="REJECTED",
    )
    assert summary.simulation_attempted is False
    assert summary.simulation_status is None


def test_explicit_not_attempted_suppresses_history_status() -> None:
    summary = make_terminal_summary(
        GraphStateModel(
            run_id="scope",
            experiments=[_experiment()],
        ),
        terminal_gate="expression",
        terminal_reason="REJECTED",
        simulation_attempted=False,
    )
    assert summary.simulation_attempted is False
    assert summary.simulation_status is None


def test_failed_simulation_without_metrics_is_not_complete() -> None:
    experiment = _experiment()
    experiment.simulation = experiment.simulation.model_copy(
        update={"status": "FAILED"}
    )
    summary = make_terminal_summary(
        GraphStateModel(run_id="scope", experiments=[experiment]),
        terminal_gate="simulate",
        terminal_reason="FAILED",
    )
    assert summary.metrics_completeness == "unknown"


def test_legacy_history_only_terminal_still_reports_latest_outcome() -> None:
    summary = make_terminal_summary(
        GraphStateModel(run_id="legacy", candidate=None, experiments=[_experiment()]),
        terminal_gate="persist",
        terminal_reason="FINISHED",
    )
    assert summary.simulation_attempted is True
    assert summary.simulation_status == "SUCCEEDED"
    assert summary.hypothesis_id == "old"
