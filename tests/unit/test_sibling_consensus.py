"""An in-sample pass is annotated with how many sibling experiments back it up."""

from __future__ import annotations

from brain_research.application.alpha_pass_report import sibling_support
from brain_research.domain.models import AlphaCandidate, CandidateExperiment

HYPOTHESIS = "hyp-1"


def _experiment(
    cid: str, sharpe: float, hypothesis: str = HYPOTHESIS
) -> CandidateExperiment:
    return CandidateExperiment(
        candidate=AlphaCandidate(
            candidate_id=cid, expression=f"rank({cid})", fingerprint=f"fp-{cid}"
        ),
        hypothesis_id=hypothesis,
        metrics={"sharpe": sharpe},
    )


def test_counts_other_siblings_near_or_above_the_sharpe_floor() -> None:
    experiments = [
        _experiment("self", 1.60),
        _experiment("near", 1.30),
        _experiment("high", 1.90),
        _experiment("weak", 0.40),
    ]

    assert sibling_support(experiments, HYPOTHESIS, "self", min_sharpe=1.25) == 2


def test_other_hypotheses_and_the_candidate_itself_do_not_count() -> None:
    experiments = [
        _experiment("self", 1.60),
        _experiment("elsewhere", 1.80, hypothesis="hyp-2"),
    ]

    assert sibling_support(experiments, HYPOTHESIS, "self", min_sharpe=1.25) == 0


def test_unknown_floor_reports_nothing() -> None:
    assert sibling_support([_experiment("a", 2.0)], HYPOTHESIS, "b", None) is None


def test_pass_payload_and_progress_line_report_zero_support() -> None:
    from brain_research.application.alpha_pass_report import is_pass_payload
    from brain_research.domain.models_execution import EvaluationDecision
    from brain_research.domain.run_events import format_progress_line

    decision = EvaluationDecision(
        candidate_id="c",
        policy_version="p",
        passed=True,
        scorecard={"sharpe": 1.7, "self_correlation": 0.4},
    )

    payload = is_pass_payload(decision, "alpha-1", 0.7, siblings=0)

    assert payload["sibling_support"] == 0
    assert "sibling_support=0" in format_progress_line(
        "run-1", "evaluate", "EVALUATION_COMPLETED", payload
    )
