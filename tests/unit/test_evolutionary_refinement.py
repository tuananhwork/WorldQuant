"""Unit tests for Local AST Filtering and Evolutionary Refinement Loop (Spec 58)."""

from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.application.ast_validator import StrictAstPreflightValidator
from brain_research.application.planner import ExperimentPlanner
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    ExperimentDecision,
    ExperimentPlan,
    ExperimentType,
)
from brain_research.domain.models_core import (
    CandidateStatus,
    ExecutionMode,
    ExternalOperationStatus,
    utc_now,
)
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import (
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.run_state import GraphStateModel, initial_state
from brain_research.graph.nodes.decision_nodes import _research_decision
from brain_research.graph.nodes.evaluation_nodes import _analyze
from brain_research.graph.nodes.expression_nodes import (
    _dedupe,
    _expression_agent,
    _static_validate,
)
from brain_research.graph.nodes.simulation_nodes_support import (
    _simulation_semantic_errors,
)


def test_strict_ast_preflight_validator_rejects_invalid_syntax_and_arity():
    """Verify StrictAstPreflightValidator rejects bad syntax, bad arity, and invalid lookbacks locally."""
    validator = StrictAstPreflightValidator(default_catalog())

    # Invalid syntax
    is_valid, errors = validator.validate_expression("ts_mean(close,")
    assert not is_valid
    assert len(errors) > 0

    # Invalid arity (ts_mean expects 2 args)
    is_valid, errors = validator.validate_expression("ts_mean(close)")
    assert not is_valid
    assert any("ts_mean" in err for err in errors)

    # Invalid lookback (negative lookback)
    is_valid, errors = validator.validate_expression("ts_mean(close, -5)")
    assert not is_valid
    assert len(errors) > 0

    # Valid expression passes
    is_valid, errors = validator.validate_expression("ts_mean(close, 10)")
    assert is_valid
    assert len(errors) == 0


def test_static_validate_node_blocks_invalid_ast_candidates_locally():
    """Verify _static_validate node blocks bad AST syntax or arity candidates locally."""
    invalid_cand = AlphaCandidate(
        candidate_id="cand-invalid-1",
        expression="ts_mean(close)",  # missing lookback arg
        fingerprint="fp-invalid-1",
    )
    state = initial_state(
        run_id="run-test-static-val",
        candidate=invalid_cand,
    )

    output = _static_validate(state)

    assert output.get("static_validation_failed") is True
    res_candidate = output.get("candidate", {})
    assert res_candidate.get("status") == CandidateStatus.BLOCKED.value
    events = output.get("audit_events", [])
    assert any(e.get("event_type") == "STATIC_VALIDATION_FAILED" for e in events)


def test_dedupe_node_blocks_semantic_duplicates_locally():
    """Verify _dedupe node blocks exact and semantic duplicates locally without simulation."""
    duplicate_expr = "rank(close)"
    cand1 = AlphaCandidate(
        candidate_id="cand-orig-1",
        expression=duplicate_expr,
        fingerprint="fp-dup-1",
    )
    cand2 = AlphaCandidate(
        candidate_id="cand-dup-1",
        expression=duplicate_expr,
        fingerprint="fp-dup-1",
    )

    prior_exp = CandidateExperiment(
        experiment_id="exp-prior-1",
        candidate=cand1,
    )

    state = initial_state(
        run_id="run-test-dedupe",
        candidate=cand2,
    )
    state["experiments"] = [prior_exp.model_dump(mode="json")]

    dedupe_fn = _dedupe(duplicate_check=None)
    output = dedupe_fn(state)

    res_cand = output.get("candidate", {})
    assert res_cand.get("status") == CandidateStatus.DUPLICATE.value
    events = output.get("audit_events", [])
    assert any(e.get("event_type") == "CANDIDATE_DUPLICATE" for e in events)


def test_simulation_semantic_errors_blocks_dispatch():
    """Verify _simulation_semantic_errors returns non-empty error list for invalid AST expressions."""
    invalid_cand = AlphaCandidate(
        candidate_id="cand-bad-1",
        expression="bucket(group_rank(returns, subindustry), 1, 2)",  # bucket expects 2 args
        fingerprint="fp-bad-1",
    )
    state = initial_state(
        run_id="run-test-sim-semantic",
        candidate=invalid_cand,
    )
    current = GraphStateModel.from_state(state)

    errors = _simulation_semantic_errors(current)
    assert len(errors) > 0
    assert any("bucket" in err.lower() for err in errors)


def test_analyze_node_sets_exploitation_mode_on_passed_evaluation():
    """Verify _analyze node sets workflow_mode = 'exploitation' and parent_candidate when candidate passes evaluation."""
    cand = AlphaCandidate(
        candidate_id="cand-pass-1",
        expression="rank(close / open)",
        fingerprint="fp-pass-1",
    )
    sim_res = SimulationResult(
        operation_key="op-key-1",
        candidate_id=cand.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 1.65, "fitness": 0.85, "turnover": 0.25},
    )
    eval_dec = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="policy-v1",
        passed=True,
        scorecard={"sharpe": 1.65, "fitness": 0.85},
    )
    exp = CandidateExperiment(
        experiment_id="exp-pass-1",
        candidate=cand,
        passed=True,
        metrics={"sharpe": 1.65, "fitness": 0.85},
        simulation=sim_res,
        evaluation=eval_dec,
    )

    state = initial_state(
        run_id="run-test-analyze-exploit",
        candidate=cand,
        workflow_mode="exploration",
    )
    state["experiments"] = [exp.model_dump(mode="json")]
    state["evaluation"] = eval_dec.model_dump(mode="json")

    output = _analyze(state)

    assert output.get("workflow_mode") == "exploitation"
    assert output.get("parent_candidate") is not None
    assert output["parent_candidate"]["candidate_id"] == "cand-pass-1"


def test_research_decision_node_sets_exploitation_mode_and_parent_candidate():
    """Verify _research_decision sets workflow_mode = 'exploitation' and parent_candidate when evaluation passed."""
    cand = AlphaCandidate(
        candidate_id="cand-pass-2",
        expression="ts_decay_linear(rank(close), 5)",
        fingerprint="fp-pass-2",
    )
    eval_dec = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="policy-v1",
        passed=True,
        scorecard={"sharpe": 1.50, "fitness": 0.75},
    )
    exp = CandidateExperiment(
        experiment_id="exp-pass-2",
        candidate=cand,
        passed=True,
        metrics={"sharpe": 1.50, "fitness": 0.75},
    )

    state = initial_state(
        run_id="run-test-decision-exploit",
        candidate=cand,
        workflow_mode="exploration",
    )
    state["experiments"] = [exp.model_dump(mode="json")]
    state["current_experiment"] = exp.model_dump(mode="json")
    state["evaluation"] = eval_dec.model_dump(mode="json")

    output = _research_decision(state)

    assert output.get("workflow_mode") == "exploitation"
    assert output.get("parent_candidate") is not None
    assert output["parent_candidate"]["candidate_id"] == "cand-pass-2"


def test_planner_plans_mutation_and_crossover_on_passed_experiment():
    """Verify ExperimentPlanner plans MUTATION for single passed candidate and CROSSOVER for multiple passed candidates."""
    catalog = default_catalog()
    planner = ExperimentPlanner(catalog=catalog)
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-1",
        statement="Value signals based on price-to-book ratio generate excess returns.",
    )

    cand1 = AlphaCandidate(
        candidate_id="c1", expression="rank(close / open)", fingerprint="fp1"
    )
    exp1 = CandidateExperiment(
        experiment_id="exp-1",
        hypothesis_id="hyp-1",
        candidate=cand1,
        passed=True,
        metrics={"sharpe": 1.40, "fitness": 0.65},
    )

    # 1. Single passed experiment -> MUTATION
    plan_mut = planner.plan_next_experiment(
        hypothesis=hyp,
        prior_experiments=[exp1],
    )
    assert plan_mut.experiment_type == ExperimentType.MUTATION

    # 2. Explicit MUTATE_CANDIDATE decision -> MUTATION
    plan_mut_exp = planner.plan_next_experiment(
        hypothesis=hyp,
        prior_experiments=[exp1],
        decision=ExperimentDecision.MUTATE_CANDIDATE,
        base_expression=cand1.expression,
    )
    assert plan_mut_exp.experiment_type == ExperimentType.MUTATION

    # 3. Multiple passed experiments -> CROSSOVER
    cand2 = AlphaCandidate(
        candidate_id="c2", expression="ts_rank(volume, 10)", fingerprint="fp2"
    )
    exp2 = CandidateExperiment(
        experiment_id="exp-2",
        hypothesis_id="hyp-1",
        candidate=cand2,
        passed=True,
        metrics={"sharpe": 1.60, "fitness": 0.80},
    )
    plan_cross = planner.plan_next_experiment(
        hypothesis=hyp,
        prior_experiments=[exp1, exp2],
    )
    assert plan_cross.experiment_type == ExperimentType.CROSSOVER


def test_expression_agent_executes_exploitation_mode_with_parent_candidate():
    """Verify _expression_agent passes mode='exploitation' and parent_candidate when workflow_mode='exploitation'."""
    cand_parent = AlphaCandidate(
        candidate_id="cand-parent-1",
        expression="rank(close)",
        fingerprint="fp-parent-1",
    )
    exp_plan = ExperimentPlan(
        plan_id="plan-mut-1",
        hypothesis_id="hyp-1",
        objective="Mutate parent candidate",
        experiment_type=ExperimentType.MUTATION,
        proposed_expression="ts_decay_linear(rank(close), 5)",
    )

    mock_alpha_agent = MagicMock()
    mock_alpha_agent.generate.return_value = MagicMock(
        candidates=[
            AlphaCandidate(
                candidate_id="cand-mutant-1",
                expression="ts_decay_linear(rank(close), 5)",
                fingerprint="fp-mutant-1",
            )
        ],
        prompt_version="v1",
        model_name="test-model",
        prompt_hash="hash1",
        rejected_expressions=[],
        rejection_reasons={},
        usage={},
    )

    hyp = ResearchHypothesis(hypothesis_id="hyp-1", statement="Test hypothesis")
    state = initial_state(
        run_id="run-test-expression-exploit",
        workflow_mode="exploitation",
        parent_candidate=cand_parent,
    )
    state["current_hypothesis"] = hyp.model_dump(mode="json")
    state["experiment_plan"] = exp_plan.model_dump(mode="json")
    state["current_experiment"] = CandidateExperiment(
        experiment_id="exp-p-1",
        candidate=cand_parent,
    ).model_dump(mode="json")
    state["research_packet"] = ResearchPacket(
        packet_id="pkt-1",
        source_manifest=["manifest-1"],
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Test claim text",
                source_ids=["src-1"],
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        hypothesis=hyp.statement,
        created_at=utc_now(),
    ).model_dump(mode="json")

    node = _expression_agent(generator=None, alpha_agent=mock_alpha_agent)
    output = node(state)

    assert mock_alpha_agent.generate.called
    _, kwargs = mock_alpha_agent.generate.call_args
    assert kwargs.get("mode") == "exploitation"
    assert kwargs.get("parent_candidate") is not None
    assert output.get("candidate", {}).get("candidate_id") == "cand-mutant-1"
