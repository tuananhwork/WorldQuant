"""Unit tests for analyze node generator wiring and AST crossover promising_alphas fallback."""

from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.application.analysis import SynthesisReflection
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    ExperimentType,
)
from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import ResearchHypothesis
from brain_research.domain.run_state import initial_state
from brain_research.graph.autonomous import build_autonomous_workflow
from brain_research.graph.nodes.evaluation_nodes import _analyze, _analyze_node


def _make_dummy_experiment(
    *,
    cand_id: str = "cand-01",
    expression: str = "ts_rank(close, 10)",
    lineage: list[str] | None = None,
    sharpe: float = 1.30,
    fitness: float = 0.85,
    turnover: float = 0.35,
    passed: bool = False,
    rejection_reasons: list[str] | None = None,
    hyp_id: str = "hyp-01",
) -> tuple[AlphaCandidate, SimulationResult, EvaluationDecision, CandidateExperiment]:
    cand = AlphaCandidate(
        candidate_id=cand_id,
        expression=expression,
        fingerprint=f"fp-{cand_id}",
        lineage=lineage or [cand_id],
        version=1,
    )
    metrics = {"sharpe": sharpe, "fitness": fitness, "turnover": turnover}
    sim = SimulationResult(
        operation_key=f"op-{cand_id}",
        candidate_id=cand_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics=metrics,
    )
    eval_dec = EvaluationDecision(
        candidate_id=cand_id,
        policy_version="v1",
        passed=passed,
        rejection_reasons=rejection_reasons
        or ["SUBMISSION_FAILED:fitness_below_threshold"],
    )
    exp = CandidateExperiment(
        candidate=cand,
        simulation=sim,
        evaluation=eval_dec,
        experiment_type=ExperimentType.INITIAL_ALPHA,
        hypothesis_id=hyp_id,
        metrics=metrics,
        rejection_reasons=list(eval_dec.rejection_reasons),
    )
    return cand, sim, eval_dec, exp


class TestAnalyzeGeneratorWiring:
    """Tests for Vulnerability 5: Wiring generator into _analyze and _analyze_node."""

    def test_analyze_uses_generator_when_provided(self) -> None:
        cand, sim, eval_dec, exp = _make_dummy_experiment(
            passed=True, rejection_reasons=[]
        )
        hyp = ResearchHypothesis(
            hypothesis_id="hyp-01",
            statement="Test momentum signal across US equities",
        )

        state = initial_state()
        state["candidate"] = cand.model_dump(mode="json")
        state["current_hypothesis"] = hyp.model_dump(mode="json")
        state["experiments"] = [exp.model_dump(mode="json")]
        state["current_experiment"] = exp.model_dump(mode="json")

        mock_gen = MagicMock()
        mock_gen.complete_json.return_value = SynthesisReflection(
            conclusion="LLM reflection confirms hypothesis via consistent returns.",
            confidence=0.91,
            evidence_summary="Observed robust metrics across experiments.",
            tags=["momentum", "llm_validated"],
            next_actions=["scale_alpha"],
        )

        # Call _analyze with generator provided
        output = _analyze(state, generator=mock_gen)

        assert mock_gen.complete_json.called
        assert len(output["findings"]) == 1
        finding = output["findings"][0]
        assert (
            finding["conclusion"]
            == "LLM reflection confirms hypothesis via consistent returns."
        )
        assert finding["confidence"] == 0.91
        assert (
            finding["evidence_summary"] == "Observed robust metrics across experiments."
        )

    def test_analyze_node_factory_passes_generator(self) -> None:
        cand, sim, eval_dec, exp = _make_dummy_experiment(
            passed=True, rejection_reasons=[]
        )
        hyp = ResearchHypothesis(
            hypothesis_id="hyp-01",
            statement="Test mean-reversion hypothesis",
        )

        state = initial_state()
        state["candidate"] = cand.model_dump(mode="json")
        state["current_hypothesis"] = hyp.model_dump(mode="json")
        state["experiments"] = [exp.model_dump(mode="json")]
        state["current_experiment"] = exp.model_dump(mode="json")

        mock_gen = MagicMock()
        mock_gen.complete_json.return_value = SynthesisReflection(
            conclusion="Factory injected reflection.",
            confidence=0.85,
            evidence_summary="Factory evidence summary.",
        )

        analyze_fn = _analyze_node(generator=mock_gen)
        output = analyze_fn(state)

        assert mock_gen.complete_json.called
        assert len(output["findings"]) == 1
        assert output["findings"][0]["conclusion"] == "Factory injected reflection."
        assert output["findings"][0]["confidence"] == 0.85

    def test_analyze_without_generator_uses_heuristic_fallback(self) -> None:
        cand, sim, eval_dec, exp = _make_dummy_experiment(
            passed=True, rejection_reasons=[]
        )
        hyp = ResearchHypothesis(
            hypothesis_id="hyp-01",
            statement="Test momentum without LLM",
        )

        state = initial_state()
        state["candidate"] = cand.model_dump(mode="json")
        state["current_hypothesis"] = hyp.model_dump(mode="json")
        state["experiments"] = [exp.model_dump(mode="json")]
        state["current_experiment"] = exp.model_dump(mode="json")

        output = _analyze(state, generator=None)
        assert len(output["findings"]) == 1
        assert "Hypothesis validated" in output["findings"][0]["conclusion"]

    def test_build_autonomous_workflow_wires_analyze_node(self) -> None:
        from langgraph.checkpoint.memory import MemorySaver

        mock_browser = MagicMock()
        mock_gen = MagicMock()
        saver = MemorySaver()

        workflow = build_autonomous_workflow(
            browser=mock_browser,
            checkpointer=saver,
            generator=mock_gen,
        )
        assert workflow is not None
