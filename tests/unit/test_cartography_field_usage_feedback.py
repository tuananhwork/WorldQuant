"""The cartographer is told which catalog fields earlier experiments already used."""

from __future__ import annotations

from typing import Any

from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_research import ResearchHypothesis
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.cartography_nodes import _data_cartographer_agent


class _RecordingAgent:
    def __init__(self) -> None:
        self.saturation_feedback: str | None = None

    def explore_and_map(self, **kwargs: Any) -> Any:
        self.saturation_feedback = kwargs.get("saturation_feedback")
        raise RuntimeError("stop after recording")


def _experiment(idx: int, expression: str) -> CandidateExperiment:
    return CandidateExperiment(
        candidate=AlphaCandidate(
            candidate_id=f"cand-{idx}", expression=expression, fingerprint=f"fp-{idx}"
        ),
        hypothesis_id="hyp-1",
    )


def _feedback(expressions: list[str]) -> str | None:
    catalog = default_catalog()
    state = GraphStateModel(
        run_id="run-usage",
        iteration_id="iter-1",
        catalog=catalog,
        current_hypothesis=ResearchHypothesis(
            hypothesis_id="hyp-2", statement="Next thesis", title="Next thesis"
        ),
        experiments=[_experiment(i, e) for i, e in enumerate(expressions)],
    ).to_state()
    agent = _RecordingAgent()

    _data_cartographer_agent(agent=agent)(state)  # type: ignore[arg-type]

    return agent.saturation_feedback


def test_fields_used_by_prior_experiments_are_reported_most_used_first() -> None:
    feedback = _feedback(
        [
            "rank(close)",
            "rank(ts_delta(close, 5))",
            "rank(ts_zscore(close, 10))",
            "rank(volume)",
        ]
    )

    assert feedback is not None
    assert "close" in feedback and "volume" in feedback
    assert feedback.index("close") < feedback.index("volume")


def test_no_usage_feedback_without_prior_experiments() -> None:
    assert _feedback([]) is None


def test_submitted_alpha_fields_are_ranked_by_usage_not_alphabetically() -> None:
    names = [f"field_{chr(97 + i)}" for i in range(16)]
    submitted = [{"fields": [name]} for name in names]
    submitted += [{"fields": ["zeta_field"]} for _ in range(3)]
    state = GraphStateModel(
        run_id="run-usage",
        iteration_id="iter-1",
        catalog=default_catalog(),
        current_hypothesis=ResearchHypothesis(
            hypothesis_id="hyp-2", statement="Next thesis", title="Next thesis"
        ),
        research_memory={"submitted_alphas": submitted},
    ).to_state()
    agent = _RecordingAgent()

    _data_cartographer_agent(agent=agent)(state)  # type: ignore[arg-type]

    assert agent.saturation_feedback is not None
    assert "zeta_field" in agent.saturation_feedback
