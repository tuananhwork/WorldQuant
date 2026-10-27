from brain_research.application.tracing import (
    _extract_node_input_summary,
    _extract_node_output_summary,
)
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_core import (
    CandidateStatus,
    ExecutionMode,
    ExternalOperationStatus,
)
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.run_state import GraphStateModel, initial_state
from brain_research.graph.nodes.common_quarantine import extract_quarantine_culprits
from brain_research.graph.nodes.evaluation_nodes import _analyze


def test_analyze_selects_current_experiment_over_last_experiment_in_batch():
    """When evaluating a batch, current_experiment is the best candidate (e.g. cand-2),
    while experiments[-1] is the last item in the batch (e.g. cand-4).
    _analyze must analyze current_experiment (cand-2), NOT blindly take experiments[-1]."""
    base_dict = initial_state(run_id="run-test-sync", iteration_id="iteration-1")
    base = GraphStateModel.from_state(base_dict)

    cand1 = AlphaCandidate(
        candidate_id="cand-1",
        expression="close",
        fingerprint="fp-1",
        status=CandidateStatus.EVALUATED,
    )
    cand2 = AlphaCandidate(
        candidate_id="cand-2",
        expression="open",
        fingerprint="fp-2",
        status=CandidateStatus.EVALUATED,
    )
    cand3 = AlphaCandidate(
        candidate_id="cand-3",
        expression="high",
        fingerprint="fp-3",
        status=CandidateStatus.EVALUATED,
    )
    cand4 = AlphaCandidate(
        candidate_id="cand-4",
        expression="low",
        fingerprint="fp-4",
        status=CandidateStatus.EVALUATED,
    )

    sim1 = SimulationResult(
        operation_key="op-1",
        candidate_id="cand-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 0.1, "fitness": 0.05, "turnover": 0.2},
    )
    sim2 = SimulationResult(
        operation_key="op-2",
        candidate_id="cand-2",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.5, "fitness": 1.2, "turnover": 0.3},
    )
    sim3 = SimulationResult(
        operation_key="op-3",
        candidate_id="cand-3",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": -0.5, "fitness": -0.2, "turnover": 0.4},
    )
    sim4 = SimulationResult(
        operation_key="op-4",
        candidate_id="cand-4",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 0.2, "fitness": 0.1, "turnover": 0.25},
    )

    dec1 = EvaluationDecision(
        candidate_id="cand-1",
        policy_version="v1",
        passed=False,
        scorecard={"sharpe": 0.1, "fitness": 0.05},
    )
    dec2 = EvaluationDecision(
        candidate_id="cand-2",
        policy_version="v1",
        passed=True,
        scorecard={"sharpe": 1.5, "fitness": 1.2},
    )
    dec3 = EvaluationDecision(
        candidate_id="cand-3",
        policy_version="v1",
        passed=False,
        scorecard={"sharpe": -0.5, "fitness": -0.2},
    )
    dec4 = EvaluationDecision(
        candidate_id="cand-4",
        policy_version="v1",
        passed=False,
        scorecard={"sharpe": 0.2, "fitness": 0.1},
    )

    exp1 = CandidateExperiment(
        experiment_id="exp-1",
        candidate=cand1,
        simulation=sim1,
        evaluation=dec1,
        decision=dec1,
        hypothesis_id="hyp-1",
        metrics=dict(sim1.metrics),
    )
    exp2 = CandidateExperiment(
        experiment_id="exp-2",
        candidate=cand2,
        simulation=sim2,
        evaluation=dec2,
        decision=dec2,
        hypothesis_id="hyp-1",
        metrics=dict(sim2.metrics),
    )
    exp3 = CandidateExperiment(
        experiment_id="exp-3",
        candidate=cand3,
        simulation=sim3,
        evaluation=dec3,
        decision=dec3,
        hypothesis_id="hyp-1",
        metrics=dict(sim3.metrics),
    )
    exp4 = CandidateExperiment(
        experiment_id="exp-4",
        candidate=cand4,
        simulation=sim4,
        evaluation=dec4,
        decision=dec4,
        hypothesis_id="hyp-1",
        metrics=dict(sim4.metrics),
    )

    # cand2 is the best candidate and current_experiment
    state = base.model_copy(
        update={
            "candidate": cand2,
            "candidate_id": cand2.candidate_id,
            "current_experiment": exp2,
            "experiments": [exp1, exp2, exp3, exp4],
            "simulation": sim2,
            "evaluation": dec2,
        }
    ).to_state()

    out = _analyze(state)

    # Event should analyze exp-2, NOT exp-4
    events = out.get("audit_events", [])
    analyze_events = [
        e
        for e in events
        if (
            e.get("event_type")
            if isinstance(e, dict)
            else getattr(e, "event_type", None)
        )
        == "EXPERIMENT_ANALYZED"
    ]
    assert len(analyze_events) > 0
    analyzed_payload = (
        analyze_events[-1].get("payload", {})
        if isinstance(analyze_events[-1], dict)
        else getattr(analyze_events[-1], "payload", {})
    )
    assert analyzed_payload.get("experiment_id") == "exp-2", (
        f"Expected exp-2 but got {analyzed_payload.get('experiment_id')}"
    )
    assert (
        analyzed_payload.get("candidate_id") == "cand-2"
        or out.get("diagnostic_report", {}).get("candidate_id") == "cand-2"
    )


def test_quarantine_culprits_never_quarantines_operators():
    """Operators like 'max', 'min', 'quantile', 'trade_when' must NEVER be quarantined."""
    catalog = default_catalog()
    expr = "group_neutralize(ts_decay_linear(multiply(group_rank(divide(sales, max(abs(max(assets, 1)), 0.0001)), subindustry), group_rank(divide(equity, max(vwap, 0.001)), subindustry)), 5), subindustry)"

    culprits = extract_quarantine_culprits(
        expression=expr,
        fault_culprit="max(abs(max(assets, 1)), 0.0001)",
        reasons=["WQ_CHECK_FAILED:CONCENTRATED_WEIGHT"],
        failed_checks=["CONCENTRATED_WEIGHT"],
        catalog=catalog,
    )

    assert "max" not in culprits, (
        f"Operator 'max' should not be in quarantined culprits! Got: {culprits}"
    )
    assert "abs" not in culprits, (
        f"Operator 'abs' should not be in quarantined culprits! Got: {culprits}"
    )
    assert {"assets", "sales"} & set(culprits), "Data fields should be extracted"
    assert "vwap" not in culprits, "Core price-volume fields are never quarantined"


def test_tracing_summaries_include_batch_metadata_and_consistent_ids():
    """Test that tracing input and output summaries reflect batch execution and align candidate IDs."""
    cand1 = {"candidate_id": "cand-1", "expression": "close"}
    cand2 = {"candidate_id": "cand-2", "expression": "open"}

    # browser_simulate input summary
    state_sim = {
        "status": "RUNNING",
        "candidate": cand1,
        "candidate_batch": [cand1, cand2],
        "simulation_settings": {"universe": "TOP3000"},
    }
    input_sim = _extract_node_input_summary("browser_simulate", state_sim)
    assert input_sim.get("batch_count") == 2
    assert input_sim.get("candidate_ids") == ["cand-1", "cand-2"]

    # evaluate input summary
    state_eval = {
        "status": "RUNNING",
        "candidate": cand1,
        "simulation": {
            "candidate_id": "cand-1",
            "status": "SUCCEEDED",
            "metrics": {"sharpe": 1.2},
        },
        "simulation_batch": [
            {
                "candidate_id": "cand-1",
                "status": "SUCCEEDED",
                "metrics": {"sharpe": 1.2},
            },
            {
                "candidate_id": "cand-2",
                "status": "SUCCEEDED",
                "metrics": {"sharpe": 0.5},
            },
        ],
    }
    input_eval = _extract_node_input_summary("evaluate", state_eval)
    assert input_eval.get("batch_count") == 2
    assert input_eval.get("candidate_ids") == ["cand-1", "cand-2"]

    # analyze input and output summary consistency
    state_analyze = {
        "status": "RUNNING",
        "candidate": cand1,
        "current_experiment": {
            "experiment_id": "exp-1",
            "candidate_id": "cand-1",
            "evaluation": {"passed": True, "scorecard": {"sharpe": 1.2}},
        },
        "evaluation": {"passed": True, "scorecard": {"sharpe": 1.2}},
    }
    input_analyze = _extract_node_input_summary("analyze", state_analyze)
    assert input_analyze.get("candidate_id") == "cand-1"
    assert input_analyze.get("experiment_id") == "exp-1"


def test_persist_does_not_create_empty_experiments_pre_simulation(tmp_path):
    """Test that saving state during pre-simulation stages does not insert empty ExperimentRecord entries."""
    from brain_research.application.service import AutonomousRunService
    from brain_research.config import Settings
    from brain_research.persistence.runtime_support import (
        create_runtime_engine,
        initialize_database,
    )

    db_path = str(tmp_path / "test_persist.db")
    settings = Settings(database_url=f"sqlite:///{db_path}")
    engine = create_runtime_engine(settings)
    initialize_database(engine)

    svc = AutonomousRunService(settings=settings)

    base_dict = initial_state(run_id="run-test-persist", iteration_id="iteration-1")
    cand = AlphaCandidate(
        candidate_id="cand-1",
        expression="close",
        fingerprint="fp-1",
        status=CandidateStatus.STATIC_VALID,
    )
    state = GraphStateModel.from_state(base_dict).model_copy(
        update={
            "candidate": cand,
            "candidate_id": cand.candidate_id,
            "candidate_batch": [cand],
            "simulation": None,
            "evaluation": None,
            "experiments": [],
        }
    )

    svc._persist(state)

    # Check that candidate was saved but no experiments were saved
    mem = svc.repository.load_research_memory()
    assert len(mem.get("experiments", [])) == 0, (
        "No experiments should be saved when simulation/evaluation are None!"
    )
    assert svc.repository.candidate_fingerprint_exists(fingerprint="fp-1") is True, (
        "Candidate fingerprint should be persisted!"
    )


def test_expression_agent_tracing_output_summary_includes_all_batch_expressions():
    """AC: When expression_agent generates a batch of 3 candidates, the parent span's output
    summary must include all 3 candidate_ids, candidate_expressions, and candidate_batch."""
    cand1 = AlphaCandidate(
        candidate_id="cand-1",
        expression="group_rank(close, industry)",
        fingerprint="fp-1",
        status=CandidateStatus.STATIC_VALID,
    )
    cand2 = AlphaCandidate(
        candidate_id="cand-2",
        expression="group_rank(open, industry)",
        fingerprint="fp-2",
        status=CandidateStatus.STATIC_VALID,
    )
    cand3 = AlphaCandidate(
        candidate_id="cand-3",
        expression="group_rank(high, industry)",
        fingerprint="fp-3",
        status=CandidateStatus.STATIC_VALID,
    )

    result_state = {
        "candidate": cand1.model_dump(mode="json"),
        "candidate_id": cand1.candidate_id,
        "candidate_batch": [
            cand1.model_dump(mode="json"),
            cand2.model_dump(mode="json"),
            cand3.model_dump(mode="json"),
        ],
        "candidate_queue": [
            cand2.model_dump(mode="json"),
            cand3.model_dump(mode="json"),
        ],
        "audit_events": [
            {
                "event_type": "CANDIDATES_GENERATED",
                "payload": {
                    "candidate_count": 3,
                    "candidate_ids": ["cand-1", "cand-2", "cand-3"],
                    "candidate_expressions": [
                        "group_rank(close, industry)",
                        "group_rank(open, industry)",
                        "group_rank(high, industry)",
                    ],
                },
            }
        ],
    }

    out_summary = _extract_node_output_summary("expression_agent", result_state)

    assert out_summary.get("batch_count") == 3
    assert out_summary.get("candidate_ids") == ["cand-1", "cand-2", "cand-3"]
    assert out_summary.get("candidate_expressions") == [
        "group_rank(close, industry)",
        "group_rank(open, industry)",
        "group_rank(high, industry)",
    ]


def test_compute_candidate_composite_score_prioritizes_low_turnover_and_fitness() -> (
    None
):
    """Spec 68 AC-1: Composite score prioritizes candidate with high fitness, low turnover and high PnL over high-turnover noise."""
    from brain_research.graph.nodes.evaluation_nodes_support import (
        compute_candidate_composite_score,
    )

    # Candidate A: High quality, low turnover, positive PnL
    cand_a_metrics = {
        "sharpe": 0.80,
        "fitness": 0.65,
        "turnover": 0.12,
        "margin": 0.0035,
        "pnl": 3500000.0,
    }
    cand_a_checks = [{"name": "CONCENTRATED_WEIGHT", "result": "PASS"}]
    score_a = compute_candidate_composite_score(
        cand_a_metrics, cand_a_checks, passed=False
    )

    # Candidate B: Slightly higher raw Sharpe but garbage fitness, extreme turnover, negative PnL, failed checks
    cand_b_metrics = {
        "sharpe": 0.85,
        "fitness": 0.05,
        "turnover": 0.88,
        "margin": 0.0001,
        "pnl": -200000.0,
    }
    cand_b_checks = [
        {"name": "HIGH_TURNOVER", "result": "FAIL"},
        {"name": "LOW_FITNESS", "result": "FAIL"},
    ]
    score_b = compute_candidate_composite_score(
        cand_b_metrics, cand_b_checks, passed=False
    )

    assert score_a > score_b, (
        f"Expected Candidate A score ({score_a}) > Candidate B score ({score_b})"
    )


def test_evaluate_cleans_evaluated_candidates_from_queue() -> None:
    """Spec 68 AC-2: Batch evaluation removes evaluated candidate IDs from candidate_queue.

    Failed members are dropped; only passed non-primary members would be kept as backlog.
    """
    from brain_research.domain.run_state import GraphStateModel
    from brain_research.graph.nodes.evaluation_nodes import _evaluate_impl

    catalog = default_catalog()
    cand1 = AlphaCandidate(
        candidate_id="c1",
        expression="rank(close)",
        fingerprint="fp1",
        status=CandidateStatus.STATIC_VALID,
    )
    cand2 = AlphaCandidate(
        candidate_id="c2",
        expression="rank(open)",
        fingerprint="fp2",
        status=CandidateStatus.STATIC_VALID,
    )
    cand3 = AlphaCandidate(
        candidate_id="c3",
        expression="rank(high)",
        fingerprint="fp3",
        status=CandidateStatus.STATIC_VALID,
    )
    cand_unrelated = AlphaCandidate(
        candidate_id="c-unrelated",
        expression="rank(low)",
        fingerprint="fp-u",
        status=CandidateStatus.STATIC_VALID,
    )

    sim1 = SimulationResult(
        operation_key="op1",
        candidate_id="c1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 0.60},
        checks=[{"name": "LOW_SHARPE", "result": "FAIL"}],
    )
    sim2 = SimulationResult(
        operation_key="op2",
        candidate_id="c2",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 0.70},
    )
    sim3 = SimulationResult(
        operation_key="op3",
        candidate_id="c3",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 0.50},
        checks=[{"name": "LOW_SHARPE", "result": "FAIL"}],
    )

    state = GraphStateModel(
        run_id="run-test-queue-clean",
        candidate=cand1,
        candidate_batch=[cand1, cand2, cand3],
        candidate_queue=[cand2, cand3, cand_unrelated],
        simulation_batch=[sim1, sim2, sim3],
        catalog=catalog,
    )

    out = _evaluate_impl(state.to_state())

    remaining_queue = out.get("candidate_queue", [])
    remaining_ids = [
        q.get("candidate_id") if isinstance(q, dict) else q.candidate_id
        for q in remaining_queue
    ]
    assert "c2" not in remaining_ids
    assert "c3" not in remaining_ids
    assert "c-unrelated" in remaining_ids


def test_rollback_to_peak_candidate_on_severe_degradation() -> None:
    """Spec 68 AC-4: If candidate at depth >= 2 degrades severely compared to lineage peak, decision rollbacks to peak candidate."""
    from unittest.mock import MagicMock

    from brain_research.domain.run_state import GraphStateModel
    from brain_research.graph.nodes.decision_nodes import _inner_research_decision_impl

    catalog = default_catalog()
    alpha_agent = MagicMock()
    alpha_agent.refine_candidate_with_llm.return_value = [
        AlphaCandidate(
            candidate_id="cand-rollback-refined",
            expression="rank(close)",
            fingerprint="fp-rb",
            status=CandidateStatus.STATIC_VALID,
        )
    ]

    # Peak candidate from Gen 1 (Sharpe 2.13, PnL $3.9M)
    cand_peak = AlphaCandidate(
        candidate_id="c-peak",
        expression="rank(close)",
        fingerprint="fp-peak",
        lineage=["seed", "llm_refinement"],
        version=2,
    )
    sim_peak = SimulationResult(
        operation_key="op-peak",
        candidate_id="c-peak",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 2.13, "fitness": 1.19, "pnl": 3900000.0},
    )
    eval_peak = EvaluationDecision(
        candidate_id="c-peak",
        policy_version="v1",
        passed=False,
        rejection_reasons=["CONCENTRATED_WEIGHT"],
    )
    exp_peak = CandidateExperiment(
        candidate=cand_peak,
        simulation=sim_peak,
        evaluation=eval_peak,
        metrics=dict(sim_peak.metrics),
    )

    # Current candidate from Gen 3 that severely degraded (Sharpe 0.10, Fitness 0.02, PnL $50k)
    cand_degraded = AlphaCandidate(
        candidate_id="c-degraded",
        expression="rank(open)",
        fingerprint="fp-deg",
        lineage=["seed", "llm_refinement", "c-mid", "llm_refinement"],
        version=3,
    )
    sim_degraded = SimulationResult(
        operation_key="op-deg",
        candidate_id="c-degraded",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 0.10, "fitness": 0.02, "pnl": 50000.0},
    )
    eval_degraded = EvaluationDecision(
        candidate_id="c-degraded",
        policy_version="v1",
        passed=False,
        rejection_reasons=["LOW_SHARPE"],
    )

    state = GraphStateModel(
        run_id="run-rollback-test",
        candidate=cand_degraded,
        candidate_id=cand_degraded.candidate_id,
        simulation=sim_degraded,
        evaluation=eval_degraded,
        experiments=[exp_peak],
        catalog=catalog,
    )

    out = _inner_research_decision_impl(state.to_state(), alpha_agent=alpha_agent)

    # Verify refine_candidate_with_llm was called with candidate=cand_peak (the peak candidate!)
    assert alpha_agent.refine_candidate_with_llm.called
    kwargs = alpha_agent.refine_candidate_with_llm.call_args.kwargs
    passed_candidate = kwargs.get("candidate")
    assert passed_candidate.candidate_id == "c-peak"
    assert out["research_decision"] == "MUTATE_CANDIDATE"


def test_ts_decay_linear_rejects_event_field_inputs():
    """AC: Operator ts_decay_linear does not support raw event inputs and must fail preflight AST validation."""
    from brain_research.domain.alpha import ExpressionCompiler
    from brain_research.domain.alpha_default_catalog import (
        BrainCatalog,
        CatalogField,
        CatalogOperator,
    )

    catalog = BrainCatalog(
        catalog_version="test-event-cat",
        fields=[
            CatalogField(
                name="close",
                category="PRICE_VOLUME",
                data_type="matrix",
                is_event=False,
            ),
            CatalogField(
                name="after_session_vwap",
                category="PRICE_VOLUME",
                data_type="vector",
                is_event=True,
            ),
        ],
        operators=[
            CatalogOperator(name="ts_decay_linear", min_args=1, max_args=2),
        ],
    )
    compiler = ExpressionCompiler(catalog)

    # ts_decay_linear on matrix field -> VALID
    val_valid = compiler.validate("ts_decay_linear(close, 20)")
    assert val_valid.valid is True

    # ts_decay_linear on event field -> INVALID (SEMANTIC_EVENT_TYPE_INCOMPATIBLE)
    val_invalid = compiler.validate("ts_decay_linear(after_session_vwap, 20)")
    assert val_invalid.valid is False
    assert any(
        "does not support event inputs" in str(err)
        or "SEMANTIC_EVENT_TYPE_INCOMPATIBLE" in getattr(err, "rule_code", "")
        for err in val_invalid.error_details
    )


def test_browser_simulate_clears_simulated_candidates_from_queue():
    """AC: When browser_simulate runs a batch of candidates, all simulated candidates must be
    removed from candidate_queue, preventing redundant sequential re-simulation on batch failure."""
    from brain_research.graph.nodes.simulation_nodes import _browser_simulate

    cand1 = AlphaCandidate(
        candidate_id="cand-1",
        expression="close",
        fingerprint="fp-1",
        status=CandidateStatus.STATIC_VALID,
    )
    cand2 = AlphaCandidate(
        candidate_id="cand-2",
        expression="open",
        fingerprint="fp-2",
        status=CandidateStatus.STATIC_VALID,
    )
    cand3 = AlphaCandidate(
        candidate_id="cand-3",
        expression="high",
        fingerprint="fp-3",
        status=CandidateStatus.STATIC_VALID,
    )

    # Mock adapter that returns FAILED results for all candidates
    class FailingBrowser:
        def simulate_batch(self, requests):
            return [
                SimulationResult(
                    operation_key=req.operation_key,
                    candidate_id=req.candidate_id,
                    status=ExternalOperationStatus.FAILED,
                    execution_mode=ExecutionMode.REAL,
                    error_code="SIMULATION_ERROR: test failure",
                    metrics={},
                )
                for req in requests
            ]

    base_dict = initial_state(run_id="run-test-queue-clear", iteration_id="iteration-1")
    state = (
        GraphStateModel.from_state(base_dict)
        .model_copy(
            update={
                "candidate": cand1,
                "candidate_id": cand1.candidate_id,
                "candidate_batch": [cand1, cand2, cand3],
                "candidate_queue": [cand2, cand3],
            }
        )
        .to_state()
    )

    sim_node = _browser_simulate(FailingBrowser())
    out = sim_node(state)

    # candidate_queue MUST be empty because cand2 and cand3 were in the simulated batch!
    assert out.get("candidate_queue") == [], (
        f"Expected empty candidate_queue but got: {out.get('candidate_queue')}"
    )


def test_planner_agent_synchronizes_pivoted_hypothesis_statement_with_card() -> None:
    """Test that when planning_nodes pivots an FX/sovereign card to equity domain, it synchronizes current_hypothesis statement."""
    from brain_research.domain.alpha import default_catalog
    from brain_research.domain.models_research import (
        CanonicalHypothesisCard,
        ResearchHypothesis,
    )
    from brain_research.domain.run_state import GraphStateModel, initial_state
    from brain_research.graph.nodes.planning_nodes import _planner_agent

    catalog = default_catalog()
    raw_stmt = "Sovereign Spread & Currency Regime Spillover Dynamics: Foreign exchange volatility and sovereign yield differentials inducing persistent capital reallocations."
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-infeasible-fx",
        statement=raw_stmt,
        goal_id="goal-1",
    )
    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-infeasible-fx",
        lineage_id="hyp-infeasible-fx",
        statement=raw_stmt,
        goal_id="goal-1",
        economic_mechanism="Sovereign FX volatility",
    )

    state = GraphStateModel.from_state(
        initial_state(run_id="run-pivoted-sync")
    ).model_copy(
        update={
            "current_hypothesis": hyp,
            "hypothesis_card": card,
            "catalog": catalog,
        }
    )

    node = _planner_agent()
    out = node(state.to_state())

    # Unsupported concepts must not be rewritten into a different economic thesis.
    assert out.get("status") == "BLOCKED"
    assert out.get("experiment_plan") is None
    assert out["current_hypothesis"]["statement"] == raw_stmt
    assert out.get("hypothesis_card", {}).get("statement") == out.get(
        "current_hypothesis", {}
    ).get("statement")
