"""Unit tests for analyze node generator wiring and AST crossover promising_alphas fallback."""

from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.application.analysis import SynthesisReflection
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    EvaluationDecision,
    ExecutionMode,
    ExperimentDecision,
    ExperimentType,
    ExternalOperationStatus,
    ResearchHypothesis,
    SimulationResult,
)
from brain_research.graph.autonomous import (
    _analyze,
    _analyze_node,
    _research_decision,
    build_autonomous_workflow,
)
from brain_research.graph.state import initial_state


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


class TestCrossoverPromisingAlphasFallback:
    """Tests for Vulnerability 6: AST Genetic Recombination crossover with promising_alphas."""

    def test_crossover_falls_back_to_promising_alphas_when_no_second_experiment_parent(
        self,
    ) -> None:
        cand, sim, eval_dec, exp = _make_dummy_experiment(
            cand_id="cand-near-pass",
            expression="ts_rank(close, 10)",
            lineage=["cand-near-pass", "LOCAL_OPTIMIZATION"],  # has_tried_param = True
            sharpe=1.30,
            fitness=0.85,
            turnover=0.35,
            passed=False,
            rejection_reasons=["SUBMISSION_FAILED:fitness_below_threshold"],
        )
        hyp = ResearchHypothesis(
            hypothesis_id="hyp-01",
            statement="Test near-pass crossover recombination",
        )
        # Seed research memory with winning alphas from submitted archive
        mem = ResearchMemory(promising_alphas=["ts_mean(volume, 20)"])

        state = initial_state()
        state["pipeline_v2_mode"] = "shadow"
        state["candidate"] = cand.model_dump(mode="json")
        state["candidate_id"] = cand.candidate_id
        state["simulation"] = sim.model_dump(mode="json")
        state["evaluation"] = eval_dec.model_dump(mode="json")
        state["current_hypothesis"] = hyp.model_dump(mode="json")
        # Only ONE experiment in history (the current candidate itself)
        state["experiments"] = [exp.model_dump(mode="json")]
        state["current_experiment"] = exp.model_dump(mode="json")
        state["research_memory"] = mem.model_dump(mode="json")

        output = _research_decision(state)

        # Crossover decision must be made
        assert output.get("research_decision") == ExperimentDecision.CROSSOVER.value
        new_cand = output.get("candidate")
        assert new_cand is not None
        # Lineage records ast_crossover
        assert "ast_crossover" in new_cand["lineage"]
        # Audit event records parent_a and parent_b
        audit_events = output.get("audit_events", [])
        crossover_events = [
            e
            for e in audit_events
            if e.get("event_type") == "DECISION_MADE"
            and e.get("payload", {}).get("decision")
            == ExperimentDecision.CROSSOVER.value
        ]
        assert len(crossover_events) >= 1
        payload = crossover_events[0]["payload"]
        assert payload["parent_a"] == "ts_rank(close, 10)"
        assert payload["parent_b"] == "ts_mean(volume, 20)"

    def test_crossover_skips_same_expression_in_promising_alphas(self) -> None:
        cand, sim, eval_dec, exp = _make_dummy_experiment(
            cand_id="cand-near-pass",
            expression="ts_rank(close, 10)",
            lineage=["cand-near-pass", "LOCAL_OPTIMIZATION"],
            sharpe=1.30,
            fitness=0.85,
            turnover=0.35,
            passed=False,
        )
        hyp = ResearchHypothesis(
            hypothesis_id="hyp-01",
            statement="Test skip identical expression in promising_alphas",
        )
        # promising_alphas contains ONLY the same expression as current candidate
        mem = ResearchMemory(promising_alphas=["ts_rank(close, 10)"])

        state = initial_state()
        state["pipeline_v2_mode"] = "shadow"
        state["candidate"] = cand.model_dump(mode="json")
        state["candidate_id"] = cand.candidate_id
        state["simulation"] = sim.model_dump(mode="json")
        state["evaluation"] = eval_dec.model_dump(mode="json")
        state["current_hypothesis"] = hyp.model_dump(mode="json")
        state["experiments"] = [exp.model_dump(mode="json")]
        state["current_experiment"] = exp.model_dump(mode="json")
        state["research_memory"] = mem.model_dump(mode="json")

        output = _research_decision(state)
        # Since no different parent B is available, crossover should not be selected
        assert output.get("research_decision") != ExperimentDecision.CROSSOVER.value

    def test_crossover_skips_known_correlated_in_promising_alphas(self) -> None:
        cand, sim, eval_dec, exp = _make_dummy_experiment(
            cand_id="cand-near-pass-corr",
            expression="ts_rank(close, 10)",
            lineage=["cand-near-pass-corr", "LOCAL_OPTIMIZATION"],
            sharpe=1.30,
            fitness=0.85,
            turnover=0.35,
            passed=False,
        )
        hyp = ResearchHypothesis(
            hypothesis_id="hyp-01",
            statement="Test skip correlated expression in promising_alphas",
        )
        # promising_alphas has a candidate, but that candidate is known correlated >= 0.70 with a submitted alpha
        mem = ResearchMemory(promising_alphas=["ts_mean(volume, 20)"])
        mem.record_actual_correlation(
            expression="ts_mean(volume, 20)",
            max_correlation=0.85,
            correlated_alpha_id="submitted-os-alpha-1",
        )

        state = initial_state()
        state["candidate"] = cand.model_dump(mode="json")
        state["candidate_id"] = cand.candidate_id
        state["simulation"] = sim.model_dump(mode="json")
        state["evaluation"] = eval_dec.model_dump(mode="json")
        state["current_hypothesis"] = hyp.model_dump(mode="json")
        state["experiments"] = [exp.model_dump(mode="json")]
        state["current_experiment"] = exp.model_dump(mode="json")
        state["research_memory"] = mem.model_dump(mode="json")

        output = _research_decision(state)
        # Saturated/correlated alpha in promising_alphas must be skipped
        assert output.get("research_decision") != ExperimentDecision.CROSSOVER.value

    def test_crossover_prefers_experiment_history_over_promising_alphas(self) -> None:
        cand, sim, eval_dec, exp = _make_dummy_experiment(
            cand_id="cand-near-pass-2",
            expression="ts_rank(close, 10)",
            lineage=["cand-near-pass-2", "LOCAL_OPTIMIZATION"],
            sharpe=1.30,
            fitness=0.85,
            turnover=0.35,
            passed=False,
        )
        cand_prior, sim_prior, eval_prior, exp_prior = _make_dummy_experiment(
            cand_id="cand-prior",
            expression="ts_delta(open, 5)",
            lineage=["cand-prior"],
            sharpe=1.10,
            fitness=0.75,
            turnover=0.40,
            passed=False,
        )
        hyp = ResearchHypothesis(
            hypothesis_id="hyp-01",
            statement="Test prefer experiment history",
        )
        mem = ResearchMemory(promising_alphas=["ts_mean(volume, 20)"])

        state = initial_state()
        state["pipeline_v2_mode"] = "shadow"
        state["candidate"] = cand.model_dump(mode="json")
        state["candidate_id"] = cand.candidate_id
        state["simulation"] = sim.model_dump(mode="json")
        state["evaluation"] = eval_dec.model_dump(mode="json")
        state["current_hypothesis"] = hyp.model_dump(mode="json")
        state["experiments"] = [
            exp_prior.model_dump(mode="json"),
            exp.model_dump(mode="json"),
        ]
        state["current_experiment"] = exp.model_dump(mode="json")
        state["research_memory"] = mem.model_dump(mode="json")

        output = _research_decision(state)
        assert output.get("research_decision") == ExperimentDecision.CROSSOVER.value
        audit_events = output.get("audit_events", [])
        crossover_events = [
            e
            for e in audit_events
            if e.get("event_type") == "DECISION_MADE"
            and e.get("payload", {}).get("decision")
            == ExperimentDecision.CROSSOVER.value
        ]
        assert len(crossover_events) >= 1
        payload = crossover_events[0]["payload"]
        # Experiments history parent was preferred
        assert payload["parent_b"] == "ts_delta(open, 5)"

    def test_crossover_skips_ast_similar_expression_in_promising_alphas(self) -> None:
        """Verify candidate with AST similarity > 0.60 (e.g. same tree, only constant differs) is skipped."""
        cand, sim, eval_dec, exp = _make_dummy_experiment(
            cand_id="cand-near-pass-sim",
            expression="ts_rank(close, 10)",
            lineage=["cand-near-pass-sim", "LOCAL_OPTIMIZATION"],
            sharpe=1.30,
            fitness=0.85,
            turnover=0.35,
            passed=False,
        )
        hyp = ResearchHypothesis(
            hypothesis_id="hyp-01",
            statement="Test skip structurally similar alpha in crossover",
        )
        # promising_alphas contains an expression with AST similarity == 1.0 (only window differs)
        mem = ResearchMemory(promising_alphas=["ts_rank(close, 20)"])

        state = initial_state()
        state["candidate"] = cand.model_dump(mode="json")
        state["candidate_id"] = cand.candidate_id
        state["simulation"] = sim.model_dump(mode="json")
        state["evaluation"] = eval_dec.model_dump(mode="json")
        state["current_hypothesis"] = hyp.model_dump(mode="json")
        state["experiments"] = [exp.model_dump(mode="json")]
        state["current_experiment"] = exp.model_dump(mode="json")
        state["research_memory"] = mem.model_dump(mode="json")

        output = _research_decision(state)
        # Since the only candidate in promising_alphas has similarity > 0.60, it must NOT be used for crossover
        assert output.get("research_decision") != ExperimentDecision.CROSSOVER.value

    def test_crossover_selects_dissimilar_when_similar_present(self) -> None:
        """Verify that when both similar (>0.60) and dissimilar (<=0.60) candidates exist,

        only the dissimilar candidate is eligible for crossover.
        """
        cand, sim, eval_dec, exp = _make_dummy_experiment(
            cand_id="cand-near-pass-sim2",
            expression="ts_rank(close, 10)",
            lineage=["cand-near-pass-sim2", "LOCAL_OPTIMIZATION"],
            sharpe=1.30,
            fitness=0.85,
            turnover=0.35,
            passed=False,
        )
        hyp = ResearchHypothesis(
            hypothesis_id="hyp-01",
            statement="Test select dissimilar candidate for crossover",
        )
        # promising_alphas contains one similar (ts_rank(close, 20)) and one dissimilar (ts_mean(volume, 20))
        mem = ResearchMemory(
            promising_alphas=["ts_rank(close, 20)", "ts_mean(volume, 20)"]
        )

        state = initial_state()
        state["pipeline_v2_mode"] = "shadow"
        state["candidate"] = cand.model_dump(mode="json")
        state["candidate_id"] = cand.candidate_id
        state["simulation"] = sim.model_dump(mode="json")
        state["evaluation"] = eval_dec.model_dump(mode="json")
        state["current_hypothesis"] = hyp.model_dump(mode="json")
        state["experiments"] = [exp.model_dump(mode="json")]
        state["current_experiment"] = exp.model_dump(mode="json")
        state["research_memory"] = mem.model_dump(mode="json")

        output = _research_decision(state)
        assert output.get("research_decision") == ExperimentDecision.CROSSOVER.value
        audit_events = output.get("audit_events", [])
        crossover_events = [
            e
            for e in audit_events
            if e.get("event_type") == "DECISION_MADE"
            and e.get("payload", {}).get("decision")
            == ExperimentDecision.CROSSOVER.value
        ]
        assert len(crossover_events) >= 1
        payload = crossover_events[0]["payload"]
        # Must select the dissimilar candidate, skipping ts_rank(close, 20)
        assert payload["parent_b"] == "ts_mean(volume, 20)"
