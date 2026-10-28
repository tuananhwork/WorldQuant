"""Unit tests for Post-IS Alpha Optimization Engine and Graph Integration."""

from __future__ import annotations

from typing import cast
from unittest.mock import MagicMock

from brain_research.application.contracts import BrowserOperationTimeoutError
from brain_research.application.optimizer import (
    AlphaOptimizerEngine,
    OptimizationResult,
)
from brain_research.application.optimizer_support import (
    calculate_composite_fitness_score,
)
from brain_research.domain.alpha import (
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
from brain_research.domain.models_execution import (
    EvaluationDecision,
    SimulationRequest,
    SimulationResult,
)


def _make_candidate(cand_id: str, expr: str) -> AlphaCandidate:
    compiler = ExpressionCompiler(default_catalog())
    return compiler.compile(
        candidate_id=cand_id,
        expression=expr,
        hypothesis_id="hyp-test-1",
        lineage=["hyp-test-1"],
    )


def _make_eval(
    cand_id: str = "cand-1",
    sharpe: float = 1.30,
    fitness: float = 1.10,
    turnover: float = 0.35,
    passed: bool = True,
) -> EvaluationDecision:
    return EvaluationDecision(
        candidate_id=cand_id,
        passed=passed,
        policy_version="1.0",
        scorecard={
            "sharpe": sharpe,
            "fitness": fitness,
            "turnover": turnover,
            "sub_universe_sharpe": 1.15,
        },
        rejection_reasons=[] if passed else ["LOW_SHARPE"],
    )


def _make_sim_result(
    cand_id: str, expr: str, sharpe: float, fitness: float, turnover: float
) -> SimulationResult:
    return SimulationResult(
        operation_key=f"sim-{cand_id}",
        candidate_id=cand_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={
            "sharpe": sharpe,
            "fitness": fitness,
            "turnover": turnover,
            "sub_universe_sharpe": 1.15,
        },
        metric_sets={
            "is": {
                "sharpe": sharpe,
                "fitness": fitness,
                "turnover": turnover,
            }
        },
    )


def test_calculate_composite_fitness_score():
    score_baseline = calculate_composite_fitness_score(
        {"sharpe": 1.30, "fitness": 1.10, "turnover": 0.40}
    )
    score_higher_sharpe = calculate_composite_fitness_score(
        {"sharpe": 1.80, "fitness": 1.10, "turnover": 0.40}
    )
    score_higher_turnover = calculate_composite_fitness_score(
        {"sharpe": 1.30, "fitness": 1.10, "turnover": 0.80}
    )

    assert score_higher_sharpe > score_baseline
    assert score_higher_turnover < score_baseline
    assert (
        calculate_composite_fitness_score(
            {"sharpe": -0.5, "fitness": 0.5, "turnover": 0.3}
        )
        == 0.0
    )


def test_generate_optimization_variants():
    catalog = default_catalog()
    mock_modeler = MagicMock()
    mock_cand = _make_candidate(
        "cand-opt-1", "group_neutralize(ts_decay_linear(rank(close), 8), subindustry)"
    )
    mock_modeler.refine_candidate_with_llm.return_value = [mock_cand]
    optimizer = AlphaOptimizerEngine(catalog=catalog, modeler=mock_modeler)
    compiler = ExpressionCompiler(catalog)

    base_expr = "group_neutralize(ts_decay_linear(rank(close), 5), subindustry)"
    variants = optimizer.generate_optimization_variants(base_expr)

    assert len(variants) > 0
    # Check that all generated variants are AST-valid and sourced from LLM
    for var in variants:
        val = compiler.validate(var)
        assert val.valid, f"Variant {var} is invalid AST: {val.errors}"
        assert var != base_expr


def test_generate_optimization_variants_no_mechanical_wrapping():
    optimizer = AlphaOptimizerEngine(catalog=default_catalog(), modeler=None)
    base_expr = (
        "group_neutralize(multiply(ts_rank(returns,20),ts_rank(volume,20)),subindustry)"
    )

    variants = optimizer.generate_optimization_variants(base_expr)
    # ADR-216: Deterministic parameter grid sweep generates valid AST variants without mechanical string concatenation
    assert all(
        ExpressionCompiler(default_catalog()).validate(v).valid for v in variants
    )


def test_alpha_optimizer_improves_candidate():
    catalog = default_catalog()
    mock_modeler = MagicMock()
    mock_cand = _make_candidate(
        "cand-opt-improved",
        "group_neutralize(ts_decay_linear(rank(close), 8), subindustry)",
    )
    mock_modeler.refine_candidate_with_llm.return_value = [mock_cand]
    optimizer = AlphaOptimizerEngine(
        catalog=catalog, max_steps=2, min_improvement=0.02, modeler=mock_modeler
    )

    base_cand = _make_candidate(
        "cand-base", "group_neutralize(ts_decay_linear(rank(close), 5), subindustry)"
    )
    base_eval = _make_eval(sharpe=1.28, fitness=1.05, turnover=0.45)
    base_sim = _make_sim_result("cand-base", base_cand.expression, 1.28, 1.05, 0.45)

    # Mock browser that gives higher metrics to an optimized variant (e.g., decay 8)
    mock_browser = MagicMock()

    def mock_simulate(req: SimulationRequest) -> SimulationResult:
        expr = req.expression
        if "8" in expr or "sector" in expr:
            # Better candidate
            return _make_sim_result(
                req.candidate_id, expr, sharpe=1.92, fitness=1.65, turnover=0.32
            )
        return _make_sim_result(
            req.candidate_id, expr, sharpe=1.20, fitness=0.95, turnover=0.50
        )

    mock_browser.simulate.side_effect = mock_simulate

    result = optimizer.optimize(
        candidate=base_cand,
        initial_evaluation=base_eval,
        initial_simulation=base_sim,
        browser=mock_browser,
        evaluation_policy=EvaluationPolicy(version="1.0"),
        run_id="run-opt-1",
        iteration_id="iter-1",
    )

    assert isinstance(result, OptimizationResult)
    assert result.improved is True
    assert result.best_score > result.initial_score
    assert result.best_metrics["sharpe"] > result.initial_metrics["sharpe"]
    assert result.best_candidate.candidate_id != base_cand.candidate_id
    assert "opt" in result.best_candidate.candidate_id


def test_alpha_optimizer_early_stops_when_no_improvement():
    catalog = default_catalog()
    mock_modeler = MagicMock()
    mock_modeler.refine_candidate_with_llm.return_value = [
        _make_candidate(
            "cand-opt-v1",
            "group_neutralize(ts_decay_linear(rank(close), 8), subindustry)",
        )
    ]
    optimizer = AlphaOptimizerEngine(
        catalog=catalog, max_steps=3, min_improvement=0.02, modeler=mock_modeler
    )

    base_cand = _make_candidate(
        "cand-base", "group_neutralize(ts_decay_linear(rank(close), 5), subindustry)"
    )
    base_eval = _make_eval(sharpe=1.50, fitness=1.30, turnover=0.30)
    base_sim = _make_sim_result("cand-base", base_cand.expression, 1.50, 1.30, 0.30)

    mock_browser = MagicMock()
    # All variants fail to beat base_cand
    mock_browser.simulate.side_effect = lambda req: _make_sim_result(
        req.candidate_id, req.expression, sharpe=1.10, fitness=0.80, turnover=0.60
    )

    result = optimizer.optimize(
        candidate=base_cand,
        initial_evaluation=base_eval,
        initial_simulation=base_sim,
        browser=mock_browser,
        evaluation_policy=EvaluationPolicy(version="1.0"),
        run_id="run-opt-2",
        iteration_id="iter-1",
    )

    assert result.improved is False
    assert result.best_candidate.expression == base_cand.expression
    assert result.best_metrics["sharpe"] == 1.50
    assert result.iterations_run == 1


def test_alpha_optimizer_honors_run_simulation_budget():
    """Optimizer variants must not bypass the graph's remaining simulation quota."""
    mock_modeler = MagicMock()
    mock_modeler.refine_candidate_with_llm.return_value = [
        _make_candidate(
            f"cand-budget-v{i}",
            f"group_neutralize(ts_decay_linear(rank(close), {5 + i}), subindustry)",
        )
        for i in range(1, 5)
    ]
    optimizer = AlphaOptimizerEngine(
        catalog=default_catalog(),
        max_steps=3,
        min_improvement=0.02,
        modeler=mock_modeler,
    )
    base_cand = _make_candidate(
        "cand-budget", "group_neutralize(ts_decay_linear(rank(close), 5), subindustry)"
    )
    base_eval = _make_eval(sharpe=1.50, fitness=1.30, turnover=0.30)
    base_sim = _make_sim_result("cand-budget", base_cand.expression, 1.50, 1.30, 0.30)
    mock_browser = MagicMock()
    mock_browser.simulate.side_effect = lambda req: _make_sim_result(
        req.candidate_id, req.expression, sharpe=1.10, fitness=0.80, turnover=0.60
    )

    result = optimizer.optimize(
        candidate=base_cand,
        initial_evaluation=base_eval,
        initial_simulation=base_sim,
        browser=mock_browser,
        evaluation_policy=EvaluationPolicy(version="1.0"),
        max_simulations=2,
    )

    assert result.simulations_run == 2
    assert mock_browser.simulate.call_count == 2


def test_alpha_optimizer_rejects_initial_candidate_when_semantic_gate_fails():
    mock_modeler = MagicMock()
    mock_modeler.refine_candidate_with_llm.return_value = [
        _make_candidate(
            "cand-gate-v1",
            "group_neutralize(ts_decay_linear(rank(close), 8), subindustry)",
        )
    ]
    optimizer = AlphaOptimizerEngine(
        catalog=default_catalog(), max_steps=1, modeler=mock_modeler
    )
    candidate = _make_candidate(
        "cand-initial-gate",
        "group_neutralize(ts_decay_linear(rank(close), 5), subindustry)",
    )
    evaluation = _make_eval(sharpe=1.50, fitness=1.30, turnover=0.30)
    simulation = _make_sim_result(
        candidate.candidate_id, candidate.expression, 1.50, 1.30, 0.30
    )
    browser = MagicMock()

    result = optimizer.optimize(
        candidate=candidate,
        initial_evaluation=evaluation,
        initial_simulation=simulation,
        browser=browser,
        evaluation_policy=EvaluationPolicy(version="1.0"),
        candidate_gate=lambda _candidate: None,
    )

    assert result.simulations_run == 0
    assert result.best_candidate.candidate_id == candidate.candidate_id
    browser.simulate.assert_not_called()


def test_alpha_optimizer_applies_active_candidate_gate_before_simulation():
    optimizer = AlphaOptimizerEngine(catalog=default_catalog(), max_steps=1)
    base_cand = _make_candidate(
        "cand-gated",
        "group_neutralize(ts_decay_linear(rank(close), 5), subindustry)",
    )
    base_eval = _make_eval(sharpe=1.50, fitness=1.30, turnover=0.30)
    base_sim = _make_sim_result("cand-gated", base_cand.expression, 1.50, 1.30, 0.30)
    mock_browser = MagicMock()
    mock_browser.simulate.side_effect = lambda req: _make_sim_result(
        req.candidate_id, req.expression, sharpe=1.60, fitness=1.30, turnover=0.30
    )

    optimizer.generate_optimization_variants = lambda _expression, *_a, **_k: [
        "group_neutralize(ts_decay_linear(rank(accrued_liabilities_total), 5), subindustry)"
    ]

    result = optimizer.optimize(
        candidate=base_cand,
        initial_evaluation=base_eval,
        initial_simulation=base_sim,
        browser=mock_browser,
        evaluation_policy=EvaluationPolicy(version="1.0"),
        candidate_gate=lambda candidate: (
            None if "accrued_liabilities_total" in candidate.expression else candidate
        ),
    )

    assert result.simulations_run == 0
    mock_browser.simulate.assert_not_called()


def test_optimize_node_execution():
    from brain_research.domain.run_state import GraphState, initial_state
    from brain_research.graph.nodes.decision_promotion import _optimize_agent
    from brain_research.graph.nodes.persistence_nodes import _route_after_optimize
    from brain_research.graph.nodes.persistence_routes import (
        _route_after_research_decision,
    )

    base_cand = _make_candidate(
        "cand-node", "group_neutralize(ts_decay_linear(rank(close), 5), subindustry)"
    )
    base_eval = _make_eval(
        cand_id="cand-node", sharpe=1.28, fitness=1.05, turnover=0.45
    )
    base_sim = _make_sim_result("cand-node", base_cand.expression, 1.28, 1.05, 0.45)

    mock_browser = MagicMock()
    mock_browser.simulate.side_effect = lambda req: _make_sim_result(
        req.candidate_id, req.expression, sharpe=2.10, fitness=1.85, turnover=0.28
    )

    state: GraphState = initial_state()
    state["candidate"] = base_cand.model_dump(mode="json")
    state["candidate_id"] = base_cand.candidate_id
    state["evaluation"] = base_eval.model_dump(mode="json")
    state["simulation"] = base_sim.model_dump(mode="json")
    state["evaluation_policy"] = EvaluationPolicy(version="1.0").model_dump(mode="json")

    # Verify routing (Decision 41/105: routes to optimize_agent before optimization)
    assert _route_after_research_decision(state) == "optimize_agent"
    # Execute optimize node
    mock_modeler = MagicMock()
    mock_modeler.refine_candidate_with_llm.return_value = [
        _make_candidate(
            "cand-node-opt",
            "group_neutralize(ts_decay_linear(rank(close), 8), subindustry)",
        )
    ]
    node_fn = _optimize_agent(mock_browser, modeler=mock_modeler)
    out_state = node_fn(state)

    assert "optimization_report" in out_state
    assert out_state["optimization_report"]["improved"] is True
    assert out_state["candidate_id"] != base_cand.candidate_id
    assert out_state["candidate"]["expression"] != base_cand.expression
    assert out_state["simulation"]["metrics"]["sharpe"] == 2.10

    # Verify routing after optimize
    merged_state = cast(GraphState, {**state, **out_state})
    assert _route_after_optimize(merged_state) == "robustness_agent"


def test_optimizer_emits_step_and_variant_progress_spans(monkeypatch):
    from contextlib import contextmanager

    mock_modeler = MagicMock()
    mock_modeler.refine_candidate_with_llm.return_value = [
        _make_candidate(
            "cand-trace-v1",
            "group_neutralize(ts_decay_linear(rank(close), 8), subindustry)",
        )
    ]
    optimizer = AlphaOptimizerEngine(
        catalog=default_catalog(), max_steps=1, modeler=mock_modeler
    )
    base_cand = _make_candidate(
        "cand-trace", "group_neutralize(ts_decay_linear(rank(close), 5), subindustry)"
    )
    base_eval = _make_eval(sharpe=1.50, fitness=1.30, turnover=0.30)
    base_sim = _make_sim_result("cand-trace", base_cand.expression, 1.50, 1.30, 0.30)
    mock_browser = MagicMock()
    mock_browser.simulate.side_effect = lambda req: _make_sim_result(
        req.candidate_id, req.expression, sharpe=1.10, fitness=0.80, turnover=0.60
    )
    spans = []

    @contextmanager
    def fake_trace_span(name, **kwargs):
        observation = MagicMock()
        spans.append((name, kwargs, observation))
        yield observation

    import brain_research.application.optimizer as optimizer_module
    import brain_research.application.optimizer_variants as variants_module

    for module in (optimizer_module, variants_module):
        monkeypatch.setattr(
            module, "LangfuseTracer", MagicMock(trace_span=fake_trace_span)
        )
    optimizer.optimize(
        candidate=base_cand,
        initial_evaluation=base_eval,
        initial_simulation=base_sim,
        browser=mock_browser,
        evaluation_policy=EvaluationPolicy(version="1.0"),
        run_id="run-trace",
        iteration_id="iter-trace",
    )

    names = [name for name, _, _ in spans]
    assert any(name == "optimizer.step" for name in names)
    assert any(name == "optimizer.variant" for name in names)
    variant = next(
        kwargs for name, kwargs, _ in spans if name == "optimizer.variant"
    )
    assert variant["metadata"]["optimizer_step"] == 1
    assert "variant_index" in variant["metadata"]
    assert variant["metadata"]["candidate_id"]


def test_optimize_node_terminalizes_external_timeout():
    from brain_research.domain.run_state import GraphState, initial_state
    from brain_research.graph.nodes.decision_promotion import _optimize_agent

    base_cand = _make_candidate(
        "cand-timeout",
        "group_neutralize(ts_decay_linear(rank(close), 5), subindustry)",
    )
    base_eval = _make_eval(
        "cand-timeout", sharpe=1.28, fitness=0.82, turnover=0.45, passed=False
    )
    base_sim = _make_sim_result("cand-timeout", base_cand.expression, 1.28, 0.82, 0.45)

    mock_browser = MagicMock()
    mock_browser.simulate.side_effect = BrowserOperationTimeoutError(
        "sim-timeout-candidate"
    )

    state: GraphState = initial_state()
    state["candidate"] = base_cand.model_dump(mode="json")
    state["candidate_id"] = base_cand.candidate_id
    state["evaluation"] = base_eval.model_dump(mode="json")
    state["simulation"] = base_sim.model_dump(mode="json")
    state["evaluation_policy"] = EvaluationPolicy(version="1.0").model_dump(mode="json")

    mock_modeler = MagicMock()
    mock_modeler.refine_candidate_with_llm.return_value = [
        _make_candidate(
            "cand-timeout-opt",
            "group_neutralize(ts_decay_linear(rank(close), 8), subindustry)",
        )
    ]
    out_state = _optimize_agent(mock_browser, modeler=mock_modeler)(state)

    assert out_state["status"] == "RUNNING"
    assert (
        out_state["optimization_report"]["best_candidate"]["candidate_id"]
        == "cand-timeout"
    )
    assert out_state["optimization_report"]["variants_skipped"] > 0


def test_build_autonomous_workflow_includes_optimize_agent():
    from langgraph.checkpoint.memory import MemorySaver

    from brain_research.graph.autonomous import build_autonomous_workflow

    mock_browser = MagicMock()
    saver = MemorySaver()

    workflow = build_autonomous_workflow(
        browser=mock_browser,
        checkpointer=saver,
    )
    assert workflow is not None
    # Verify optimize_agent is registered in nodes
    assert "optimize_agent" in workflow.nodes
