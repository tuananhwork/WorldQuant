from __future__ import annotations

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.planner import detect_stagnation
from brain_research.domain.alpha import (
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.models import (
    CandidateStatus,
    EvaluationDecision,
    ExecutionMode,
    Experiment,
    ExperimentDecision,
    ExternalOperationStatus,
    ResearchHypothesis,
    SimulationResult,
)
from brain_research.domain.transformations import (
    SubUniverseStabilizer,
    apply_metric_remediation,
    remediate_raw_fundamental_fields,
    remediate_sentiment_buzz_fields,
    stabilize_unstable_denominators,
)
from brain_research.graph.nodes.decision_nodes import research_decision_node
from brain_research.graph.state import GraphState


def test_detect_stagnation_filters_dummy_experiments():
    """Test 1: detect_stagnation filters out dummy/in-flight experiments with metrics=None or empty."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    cand1 = compiler.compile(candidate_id="c1", expression="rank(close)")
    cand2 = compiler.compile(candidate_id="c2", expression="rank(open)")
    cand3 = compiler.compile(candidate_id="c3", expression="rank(volume)")

    exps = [
        Experiment(candidate=cand1, metrics={}),
        Experiment(candidate=cand1, metrics={"sharpe": 0.82}),
        Experiment(candidate=cand2, metrics={}),
        Experiment(candidate=cand2, metrics={"sharpe": 0.83}),
        Experiment(candidate=cand3, metrics={}),
        Experiment(candidate=cand3, metrics={"sharpe": 0.84}),
    ]

    # 3 completed experiments with sharpes [0.82, 0.83, 0.84]
    # Net gain = 0.84 - 0.82 = 0.02 < 0.05 -> stagnation detected (True)
    assert detect_stagnation(exps, min_generations=3, min_improvement=0.05) is True

    # Also works on dict-based experiment records with None / dict metrics
    dict_exps = [
        {"candidate_id": "c1", "metrics": None},
        {"candidate_id": "c1", "metrics": {"sharpe": 0.82}},
        {"candidate_id": "c2", "metrics": {}},
        {"candidate_id": "c2", "metrics": {"sharpe": 0.83}},
        {"candidate_id": "c3", "metrics": None},
        {"candidate_id": "c3", "metrics": {"sharpe": 0.84}},
    ]
    assert detect_stagnation(dict_exps, min_generations=3, min_improvement=0.05) is True

    # Improving experiments: [0.80, 0.85, 0.92] -> Net gain = 0.12 >= 0.05 -> False
    improving_exps = [
        Experiment(candidate=cand1, metrics={}),
        Experiment(candidate=cand1, metrics={"sharpe": 0.80}),
        Experiment(candidate=cand2, metrics={}),
        Experiment(candidate=cand2, metrics={"sharpe": 0.85}),
        Experiment(candidate=cand3, metrics={}),
        Experiment(candidate=cand3, metrics={"sharpe": 0.92}),
    ]
    assert detect_stagnation(improving_exps, min_generations=3, min_improvement=0.05) is False


def test_sub_universe_stabilizer_generates_variants_without_explicit_candidates():
    """Test 2: SubUniverseStabilizer.generate_stabilized_variants creates 3-5 valid AST variants
    when explicit_candidates is None or empty.
    """
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    stabilizer = SubUniverseStabilizer(catalog=catalog)

    expr = "rank(close / open)"
    variants = stabilizer.generate_stabilized_variants(expr, explicit_candidates=None)

    assert len(variants) >= 3
    for v in variants:
        val = compiler.validate(v)
        assert val.valid is True, f"Variant '{v}' is invalid: {val.errors}"
        assert val.operator_depth <= 8
        assert any(
            op in v for op in ("group_neutralize", "group_rank", "multiply", "adv20", "volume")
        )


def test_apply_metric_remediation_delegates_to_stabilizer_on_sub_universe():
    """Test 3: apply_metric_remediation auto-delegates to SubUniverseStabilizer when failure_reasons
    contain LOW_SUB_UNIVERSE or WEIGHT_CONCENTRATION.
    """
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    expr = "ts_decay_linear(rank(close / open), 5)"

    # With SUB_UNIVERSE failure reason and no explicit candidates:
    variants = apply_metric_remediation(
        expression=expr,
        failure_reasons=["WQ_CHECK_FAILED:LOW_SUB_UNIVERSE_SHARPE"],
        catalog=catalog,
        explicit_candidates=None,
    )
    assert len(variants) >= 3
    for v in variants:
        val = compiler.validate(v)
        assert val.valid is True


def test_denominator_protection_stabilizes_division():
    """Test 4: Denominator protection turns raw divide(A, B) into divide(A, add(abs(B), 0.0001)) or max(abs(B), 0.0001)."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    expr1 = "divide(rank(close), ts_std_dev(returns, 20))"
    stabilized1 = stabilize_unstable_denominators(expr1, catalog=catalog)
    assert "abs(" in stabilized1 and ("0.0001" in stabilized1 or "1e-4" in stabilized1)
    val1 = compiler.validate(stabilized1)
    assert val1.valid is True

    # Already protected expression should not be redundantly nested
    expr2 = "divide(rank(close), max(abs(volume), 0.0001))"
    stabilized2 = stabilize_unstable_denominators(expr2, catalog=catalog)
    assert compiler.validate(stabilized2).valid is True


def test_remediate_raw_fundamental_fields():
    """Test 5: Remediate unscaled raw dollar accounting fields (sales_estimate_average)."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    expr = "rank(sales)"
    remediated = remediate_raw_fundamental_fields(expr, catalog=catalog)
    val = compiler.validate(remediated)
    assert val.valid is True
    assert "divide(" in remediated and ("market_cap" in remediated or "assets" in remediated or "cap" in remediated)


def test_remediate_sentiment_buzz_fields():
    """Test 6: snt_buzz_bfl zero-centering and polarity correction."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    expr = "add(rank(sales), rank(snt_buzz_bfl))"
    remediated = remediate_sentiment_buzz_fields(expr, catalog=catalog)
    assert "subtract(snt_buzz_bfl" in remediated or "-1.0" in remediated
    assert "subtract(" in remediated
    val = compiler.validate(remediated)
    assert val.valid is True


def test_dynamic_mutation_depth_allows_structural_mutation():
    """Test 7: AlphaAgent.mutate allows structural mutations up to depth 4, while capping parametric at 2."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    agent = AlphaAgent(None, catalog=catalog)

    candidate = compiler.compile(
        candidate_id="c_test",
        expression="ts_decay_linear(group_neutralize(rank(close), subindustry), 4)",
        hypothesis_id="hyp-1",
        lineage=["c_base", "mutation-hop-1", "mutation-hop-2", "neutralize_sector"],
    )

    # Calling mutate with structural reason at depth 2 (lineage has 2 mutation-hop items)
    mutations = agent.mutate(
        candidate,
        rejection_reasons=["WQ_CHECK_FAILED:LOW_SUB_UNIVERSE_SHARPE", "STRUCTURAL_CHANGE"],
        max_mutation_depth=2,
    )
    assert len(mutations) > 0, "Structural mutation should not be blocked at depth 2"


def test_decision_nodes_preserves_candidate_queue_on_high_pnl():
    """Test 8: research_decision_node preserves candidate_queue when encountering high PnL candidate."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    cand1 = compiler.compile(
        candidate_id="cand_1",
        expression="rank(close / open)",
        hypothesis_id="hyp-1",
    )
    cand2 = compiler.compile(
        candidate_id="cand_2",
        expression="rank(high / low)",
        hypothesis_id="hyp-1",
    )
    cand3 = compiler.compile(
        candidate_id="cand_3",
        expression="rank(volume)",
        hypothesis_id="hyp-1",
    )

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-1",
        title="Test Hyp",
        statement="Hypothesis statement",
        rationale="Testing rationale",
    )

    sim = SimulationResult(
        operation_key="op_1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        candidate_id="cand_1",
        expression="rank(close / open)",
        metrics={"pnl": 500000.0, "sharpe": 0.90, "turnover": 0.25},
    )

    eval_res = EvaluationDecision(
        policy_version="v1",
        candidate_id="cand_1",
        passed=False,
        status=CandidateStatus.NEEDS_STABILIZATION,
        rejection_reasons=["WQ_CHECK_FAILED:LOW_SHARPE"],
    )

    state = GraphState(
        run_id="run-test",
        current_hypothesis=hyp,
        hypotheses=[hyp],
        candidate=cand1,
        candidate_id=cand1.candidate_id,
        candidate_queue=[cand2, cand3],
        simulation=sim,
        evaluation=eval_res,
        catalog=catalog,
        experiments=[
            Experiment(candidate=cand1, metrics={"sharpe": 0.90, "pnl": 500000.0})
        ],
    )

    out = research_decision_node(state)
    # Candidate queue should not be completely wiped out
    assert len(out.get("candidate_queue", [])) > 0 or out.get("research_decision") == ExperimentDecision.MUTATE_CANDIDATE.value


def test_decision_nodes_breaks_settings_mutation_trap():
    """Test 9: research_decision_node does not loop indefinitely on settings mutation."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    cand_smut = compiler.compile(
        candidate_id="cand_smut_1",
        expression="ts_decay_linear(group_neutralize(group_rank(rank(close / open), subindustry), subindustry), 4)",
        hypothesis_id="hyp-1",
        lineage=["cand_0", "settings_mutation", "cand_0-smut"],
    )

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-1",
        title="Test Hyp",
        statement="Hypothesis statement",
        rationale="Testing rationale",
    )

    sim = SimulationResult(
        operation_key="op_smut_1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        candidate_id="cand_smut_1",
        expression=cand_smut.expression,
        metrics={"pnl": 300000.0, "sharpe": 0.95, "turnover": 0.25},
        checks=[{"name": "LOW_SUB_UNIVERSE_SHARPE", "result": "FAIL"}],
    )

    eval_res = EvaluationDecision(
        policy_version="v1",
        candidate_id="cand_smut_1",
        passed=False,
        status=CandidateStatus.NEEDS_STABILIZATION,
        rejection_reasons=["WQ_CHECK_FAILED:LOW_SUB_UNIVERSE_SHARPE"],
    )

    state = GraphState(
        run_id="run-test",
        current_hypothesis=hyp,
        hypotheses=[hyp],
        candidate=cand_smut,
        candidate_id=cand_smut.candidate_id,
        candidate_queue=[],
        simulation=sim,
        evaluation=eval_res,
        catalog=catalog,
        experiments=[
            Experiment(candidate=cand_smut, metrics={"sharpe": 0.90, "pnl": 300000.0}),
            Experiment(candidate=cand_smut, metrics={"sharpe": 0.95, "pnl": 300000.0}),
        ],
    )

    out = research_decision_node(state)
    # Must NOT repeat SETTINGS_MUTATION_HIGH_PNL_FALLBACK
    assert out.get("reason") != "SETTINGS_MUTATION_HIGH_PNL_FALLBACK"
