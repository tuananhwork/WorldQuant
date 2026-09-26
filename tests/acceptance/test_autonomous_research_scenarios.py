"""Acceptance tests auditing 8 concrete autonomous research scenarios:

1. CONTINUE_HYPOTHESIS (planner uses prior evidence across experiments)
2. MODIFY_HYPOTHESIS (hypothesis refined with parent lineage)
3. NEW_HYPOTHESIS (abandon exhausted hypothesis and pivot)
4. ABANDON (bounded stopping condition preventing infinite mutation)
5. ROBUSTNESS_TEST (policy-triggered decay test before promotion)
6. PORTFOLIO_TEST (local token novelty hook; remote engine NOT IMPLEMENTED)
7. CROSS_RUN LEARNING (Run 1 memory alters Run 2 planner decision)
8. RESEARCH BRANCHING (branch lineage tracking and best-branch selection)
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from brain_research.adapters.browser import BrowserAdapter
from brain_research.application.planner import ExperimentPlanner
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    EvaluationDecision,
    ExecutionMode,
    Experiment,
    ExperimentType,
    ExternalOperationStatus,
    HypothesisStatus,
    PolicySnapshot,
    ResearchClaim,
    ResearchFinding,
    ResearchGoal,
    ResearchHypothesis,
    ResearchPacket,
    SimulationRequest,
    SimulationResult,
)
from brain_research.domain.robustness import (
    LocalPortfolioNoveltyHook,
)
from brain_research.graph.autonomous import build_autonomous_workflow
from brain_research.graph.state import initial_state


class ScriptedScenarioBrowserAdapter(BrowserAdapter):
    """Deterministic browser adapter responding with custom metrics per expression."""

    def __init__(self, responses: dict[str, dict[str, Any]]) -> None:
        self.responses = responses
        self.call_log: list[str] = []

    def simulate(self, request: SimulationRequest) -> SimulationResult:
        self.call_log.append(request.expression)
        matched = self.responses.get(request.expression)
        if matched is None and request.settings:
            decay = str(request.settings.get("decay", "0"))
            if decay and decay != "0":
                reconstructed = (
                    f"ts_decay_linear({request.expression.replace(' ', '')},{decay})"
                )
                matched = self.responses.get(reconstructed)
        if matched is None:
            # Default to failing metrics if not explicitly specified
            metrics = {"sharpe": 0.35, "turnover": 0.85, "fitness": 0.30}
            checks = [{"name": "LOW_SHARPE", "result": "FAIL"}]
        else:
            metrics = matched.get("metrics", {"sharpe": 0.5, "turnover": 0.9})
            checks = matched.get("checks", [])

        return SimulationResult(
            operation_key=request.operation_key,
            candidate_id=request.candidate_id,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics=metrics,
            metrics_source="worldquant_api",
            checks=checks,
        )


# ==============================================================================
# Scenario 1: CONTINUE_HYPOTHESIS
# ==============================================================================
def test_scenario_1_continue_hypothesis_uses_prior_evidence(sqlite_saver):
    """Demonstrate that planner uses failure metrics from Exp 1 to design Exp 2."""
    responses = {
        "rank(close-open)": {
            "metrics": {"sharpe": 1.60, "turnover": 0.95, "fitness": 0.80},
            "checks": [{"name": "HIGH_TURNOVER", "result": "FAIL"}],
        },
        "ts_decay_linear(rank(close-open),9)": {
            "metrics": {"sharpe": 1.55, "turnover": 0.35, "fitness": 1.25},
            "checks": [{"name": "PASS", "result": "PASS"}],
        },
        "ts_decay_linear(rank(close-open),5)": {
            "metrics": {"sharpe": 1.55, "turnover": 0.35, "fitness": 1.25},
            "checks": [{"name": "PASS", "result": "PASS"}],
        },
    }
    browser = ScriptedScenarioBrowserAdapter(responses)
    compiler = ExpressionCompiler(default_catalog())
    candidate = compiler.compile(candidate_id="cand-1", expression="rank(close - open)")

    packet = ResearchPacket(
        packet_id="pkt-s1",
        source_manifest=["src-1"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                text="Intraday momentum",
                source_ids=["s1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Intraday momentum generates predictive signal",
        created_at=datetime.now(timezone.utc),
    )
    policy = PolicySnapshot(
        version="p1", autonomous_submit_enabled=False, browser_automation_enabled=True
    )

    graph = build_autonomous_workflow(
        browser=browser, checkpointer=sqlite_saver, seed_packet=packet
    )
    state = initial_state(
        run_id="run-s1",
        iteration_id="i1",
        policy=policy,
        candidate=candidate,
        workflow_mode="autonomous",
    )

    result = graph.invoke(state, {"configurable": {"thread_id": "thread-s1"}})

    # Verifies that 2 experiments ran sequentially under the hypothesis
    assert len(result["experiments"]) == 2
    assert result["experiments"][0]["metrics"]["turnover"] == 0.95
    assert result["experiments"][1]["metrics"]["turnover"] == 0.35
    assert (
        result["experiments"][1]["parent_experiment_id"]
        == result["experiments"][0]["experiment_id"]
    )
    assert result["research_decision"] == "PROMOTE"


# ==============================================================================
# Scenario 2: MODIFY_HYPOTHESIS
# ==============================================================================
def test_scenario_2_modify_hypothesis_updates_statement_and_lineage(sqlite_saver):
    """Demonstrate that hypothesis object is refined with parent lineage."""
    responses = {
        "rank(close-open)": {
            "metrics": {"sharpe": 1.50, "turnover": 0.90},
            "checks": [{"name": "HIGH_TURNOVER", "result": "FAIL"}],
        },
        "ts_decay_linear(rank(close-open),5)": {
            "metrics": {"sharpe": 1.45, "turnover": 0.32},
            "checks": [{"name": "PASS", "result": "PASS"}],
        },
    }
    browser = ScriptedScenarioBrowserAdapter(responses)
    compiler = ExpressionCompiler(default_catalog())
    candidate = compiler.compile(
        candidate_id="cand-s2", expression="rank(close - open)"
    )

    packet = ResearchPacket(
        packet_id="pkt-s2",
        source_manifest=["src-1"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                text="Intraday momentum",
                source_ids=["s1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Raw intraday momentum is sufficient for alpha generation",
        created_at=datetime.now(timezone.utc),
    )
    policy = PolicySnapshot(
        version="p1", autonomous_submit_enabled=False, browser_automation_enabled=True
    )

    graph = build_autonomous_workflow(
        browser=browser, checkpointer=sqlite_saver, seed_packet=packet
    )
    state = initial_state(
        run_id="run-s2",
        iteration_id="i1",
        policy=policy,
        candidate=candidate,
        workflow_mode="autonomous",
    )

    result = graph.invoke(state, {"configurable": {"thread_id": "thread-s2"}})

    # Verifies hypothesis was modified and recorded in hypotheses list
    assert len(result["hypotheses"]) >= 2
    modified_hyp = next(
        h for h in result["hypotheses"] if h.get("parent_hypothesis_id") is not None
    )
    assert (
        modified_hyp["parent_hypothesis_id"] == result["hypotheses"][0]["hypothesis_id"]
    )
    assert "Refined" in modified_hyp["statement"]
    assert (
        modified_hyp["hypothesis_id"]
        == result["experiments"][1]["candidate"]["hypothesis_id"]
    )


# ==============================================================================
# Scenario 3: NEW_HYPOTHESIS
# ==============================================================================
def test_scenario_3_new_hypothesis_transitions_after_repeated_failures(sqlite_saver):
    """Demonstrate that failed hypothesis is abandoned and replaced."""
    # Every formulation under hypothesis 1 fails with LOW_SHARPE
    responses = {
        "rank(close-open)": {
            "metrics": {"sharpe": 0.40, "turnover": 0.20},
            "checks": [{"name": "LOW_SHARPE", "result": "FAIL"}],
        },
        "multiply(rank(close-open),rank(volume))": {
            "metrics": {"sharpe": 0.45, "turnover": 0.25},
            "checks": [{"name": "LOW_SHARPE", "result": "FAIL"}],
        },
        "zscore(multiply(rank(close-open),rank(volume)))": {
            "metrics": {"sharpe": 0.35, "turnover": 0.20},
            "checks": [{"name": "LOW_SHARPE", "result": "FAIL"}],
        },
        "rank(returns)": {
            "metrics": {"sharpe": 1.45, "turnover": 0.30},
            "checks": [{"name": "PASS", "result": "PASS"}],
        },
    }
    browser = ScriptedScenarioBrowserAdapter(responses)
    compiler = ExpressionCompiler(default_catalog())
    candidate = compiler.compile(
        candidate_id="cand-s3", expression="rank(close - open)"
    )

    packet = ResearchPacket(
        packet_id="pkt-s3",
        source_manifest=["src-1"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                text="Intraday spread momentum",
                source_ids=["s1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            ),
            ResearchClaim(
                claim_id="c2",
                text="Volume-liquidity cross-sectional reversal",
                source_ids=["s2"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            ),
        ],
        hypothesis="Intraday spread momentum generates predictive return",
        created_at=datetime.now(timezone.utc),
    )
    # Configure max 2 experiments per hypothesis to trigger transition faster
    goal = ResearchGoal(
        goal_id="goal-s3",
        description="Discover robust alpha",
        max_hypotheses=3,
        max_experiments_per_hypothesis=2,
    )
    policy = PolicySnapshot(
        version="p1", autonomous_submit_enabled=False, browser_automation_enabled=True
    )

    graph = build_autonomous_workflow(
        browser=browser, checkpointer=sqlite_saver, seed_packet=packet
    )
    state = initial_state(
        run_id="run-s3",
        iteration_id="i1",
        policy=policy,
        candidate=candidate,
        workflow_mode="autonomous",
    )
    state["research_goal"] = goal.model_dump(mode="json")

    result = graph.invoke(state, {"configurable": {"thread_id": "thread-s3"}})

    # Verifies that initial hypothesis was abandoned and next was activated
    hyps = result["hypotheses"]
    assert len(hyps) >= 2
    assert any(h["status"] == "ABANDONED" for h in hyps)
    event_types = [e["event_type"] for e in result["audit_events"]]
    assert "HYPOTHESIS_ACCEPTED" in event_types
    assert "DECISION_MADE" in event_types


# ==============================================================================
# Scenario 4: ABANDON
# ==============================================================================
def test_scenario_4_abandon_stops_without_infinite_mutation(sqlite_saver):
    """Demonstrate that exhausted budgets cause clean abandonment."""
    # All expressions fail
    responses = {
        "rank(close)": {
            "metrics": {"sharpe": 0.20, "turnover": 0.90},
            "checks": [{"name": "LOW_SHARPE", "result": "FAIL"}],
        },
        "zscore(rank(close))": {
            "metrics": {"sharpe": 0.25, "turnover": 0.90},
            "checks": [{"name": "LOW_SHARPE", "result": "FAIL"}],
        },
    }
    browser = ScriptedScenarioBrowserAdapter(responses)
    compiler = ExpressionCompiler(default_catalog())
    candidate = compiler.compile(candidate_id="cand-s4", expression="rank(close)")

    packet = ResearchPacket(
        packet_id="pkt-s4",
        source_manifest=["src-1"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                text="Unusable claim",
                source_ids=["s1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Defective hypothesis",
        created_at=datetime.now(timezone.utc),
    )
    goal = ResearchGoal(
        goal_id="goal-s4",
        description="Strict budget",
        max_hypotheses=1,
        max_experiments_per_hypothesis=1,
    )
    policy = PolicySnapshot(
        version="p1", autonomous_submit_enabled=False, browser_automation_enabled=True
    )

    graph = build_autonomous_workflow(
        browser=browser, checkpointer=sqlite_saver, seed_packet=packet
    )
    state = initial_state(
        run_id="run-s4",
        iteration_id="i1",
        policy=policy,
        candidate=candidate,
        workflow_mode="autonomous",
    )
    state["research_goal"] = goal.model_dump(mode="json")

    result = graph.invoke(state, {"configurable": {"thread_id": "thread-s4"}})

    # Verifies clean termination with ABANDON decision and no infinite loop
    assert result["research_decision"] == "ABANDON"
    assert result["next_candidate_queued"] is False
    assert result["current_node"] == "persist_memory"


# ==============================================================================
# Scenario 5: ROBUSTNESS_TEST
# ==============================================================================
def test_scenario_5_robustness_test_triggers_before_promotion(sqlite_saver):
    """Demonstrate robustness mode runs robustness experiment first."""
    responses = {
        "rank(close)": {
            "metrics": {"sharpe": 1.45, "turnover": 0.40, "fitness": 1.20},
            "checks": [{"name": "PASS", "result": "PASS"}],
        },
        "ts_decay_linear(rank(close),8)": {
            "metrics": {"sharpe": 1.42, "turnover": 0.30, "fitness": 1.25},
            "checks": [{"name": "PASS", "result": "PASS"}],
        },
    }
    browser = ScriptedScenarioBrowserAdapter(responses)
    compiler = ExpressionCompiler(default_catalog())
    candidate = compiler.compile(candidate_id="cand-s5", expression="rank(close)")

    packet = ResearchPacket(
        packet_id="pkt-s5",
        source_manifest=["src-1"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                text="Momentum",
                source_ids=["s1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Momentum signal",
        created_at=datetime.now(timezone.utc),
    )
    policy = PolicySnapshot(
        version="p1",
        autonomous_submit_enabled=False,
        browser_automation_enabled=True,
    )

    graph = build_autonomous_workflow(
        browser=browser, checkpointer=sqlite_saver, seed_packet=packet
    )
    state = initial_state(
        run_id="run-s5",
        iteration_id="i1",
        policy=policy,
        candidate=candidate,
        workflow_mode="robustness_test",
    )

    result = graph.invoke(state, {"configurable": {"thread_id": "thread-s5"}})

    # Verifies that 2 experiments ran: Exp 1 (baseline) -> Exp 2 (robustness test)
    assert len(result["experiments"]) == 2
    assert result["experiments"][1]["experiment_type"] == "ROBUSTNESS_TEST"
    assert "ts_decay_linear" in result["experiments"][1]["candidate"]["expression"]
    assert "ROBUSTNESS_TEST_REQUESTED" in [
        e.get("payload", {}).get("reason") for e in result["audit_events"]
    ]


# ==============================================================================
# Scenario 6: PORTFOLIO_TEST (Honest Local Novelty Hook & Remote NOT IMPLEMENTED)
# ==============================================================================
def test_scenario_6_portfolio_novelty_hook_and_not_implemented_boundary():
    """Verify local novelty hook; remote correlation is NOT IMPLEMENTED."""
    hook = LocalPortfolioNoveltyHook()
    compiler = ExpressionCompiler(default_catalog())
    cand = compiler.compile(
        candidate_id="c-nov", expression="ts_decay_linear(rank(close), 5)"
    )

    # 1. Local novelty check against reference portfolio
    reference_portfolio = [
        "rank(volume)",
        "group_rank(returns, subindustry)",
    ]
    check = hook.check_novelty(cand, reference_portfolio)
    assert check.is_novel is True
    # Reason explicitly states that remote correlation engine is not connected
    assert "remote correlation engine not connected" in check.reason

    # 2. Exact duplicate check
    dup_check = hook.check_novelty(cand, ["ts_decay_linear(rank(close), 5)"])
    assert dup_check.is_novel is False
    assert dup_check.similarity_score == 1.0


# ==============================================================================
# Scenario 7: CROSS_RUN LEARNING
# ==============================================================================
def test_scenario_7_cross_run_learning_proactively_alters_planner_plan():
    """Demonstrate that Run 2 changes plan based on Run 1 memory."""
    # 1. Run 1 records finding that raw price momentum suffers from HIGH_TURNOVER
    memory = ResearchMemory()
    finding_from_run_1 = ResearchFinding(
        finding_id="f-run1",
        hypothesis_id="hyp-mom",
        hypothesis_statement="Short-term intraday momentum generates predictive alpha",
        conclusion=(
            "Raw momentum suffers from excessive turnover (> 0.70). "
            "Linear decay smoothing required."
        ),
        confidence=0.85,
        evidence_summary="Tested 3 raw formulations, all failed with HIGH_TURNOVER.",
        failure_patterns=["HIGH_TURNOVER"],
        recommended_next_actions=["Apply ts_decay_linear(expr, 5)"],
        tags=["turnover_constrained", "momentum"],
    )
    memory.add_finding(finding_from_run_1)
    memory.record_rejected_pattern("HIGH_TURNOVER")

    # 2. Run 2 planner initializes with memory from Run 1
    planner = ExperimentPlanner(catalog=default_catalog(), memory=memory)
    new_hyp = ResearchHypothesis(
        hypothesis_id="hyp-run2",
        statement="Short-term intraday momentum signal",
        status=HypothesisStatus.ACTIVE,
    )

    # 3. Plan initial experiment with base expression 'rank(close - open)'
    plan = planner.plan_next_experiment(
        hypothesis=new_hyp,
        prior_experiments=[],
        base_expression="rank(close - open)",
    )

    # Verifies that planner proposed smoothing instead of the raw expression
    assert plan.experiment_type == ExperimentType.SMOOTHING
    assert plan.proposed_expression is not None
    assert "ts_decay_linear" in plan.proposed_expression
    assert plan.parameters.get("source") == "cross_run_memory"


# ==============================================================================
# Scenario 8: RESEARCH BRANCHING & LINEAGE
# ==============================================================================
def test_scenario_8_research_branching_and_best_branch_selection():
    """Demonstrate branch lineage tracking and best-branch selection."""
    compiler = ExpressionCompiler(default_catalog())
    planner = ExperimentPlanner(catalog=default_catalog())
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-branch",
        statement="Mean reversion",
        status=HypothesisStatus.ACTIVE,
    )

    # Root experiment
    root_cand = compiler.compile(candidate_id="c-root", expression="rank(close)")
    root_exp = Experiment(
        candidate=root_cand,
        simulation=SimulationResult(
            operation_key="op-root",
            candidate_id="c-root",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={"sharpe": 1.10, "turnover": 0.85},
        ),
        evaluation=EvaluationDecision(
            candidate_id="c-root",
            policy_version="p1",
            passed=False,
            rejection_reasons=["HIGH_TURNOVER"],
        ),
        hypothesis_id=hyp.hypothesis_id,
        experiment_type=ExperimentType.INITIAL_ALPHA,
    )

    # Branch A: Smoothing branch (parent = root_exp)
    cand_a = compiler.compile(
        candidate_id="c-branch-a",
        expression="ts_decay_linear(rank(close), 5)",
        lineage=[root_cand.candidate_id, "branch-a"],
    )
    exp_a = Experiment(
        candidate=cand_a,
        simulation=SimulationResult(
            operation_key="op-a",
            candidate_id="c-branch-a",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={"sharpe": 1.50, "turnover": 0.35, "fitness": 1.25},
        ),
        evaluation=EvaluationDecision(
            candidate_id="c-branch-a", policy_version="p1", passed=True
        ),
        parent_experiment_id=root_exp.experiment_id,
        hypothesis_id=hyp.hypothesis_id,
        experiment_type=ExperimentType.SMOOTHING,
    )

    # Branch B: Neutralization branch (parent = root_exp)
    cand_b = compiler.compile(
        candidate_id="c-branch-b",
        expression="group_neutralize(rank(close), subindustry)",
        lineage=[root_cand.candidate_id, "branch-b"],
    )
    exp_b = Experiment(
        candidate=cand_b,
        simulation=SimulationResult(
            operation_key="op-b",
            candidate_id="c-branch-b",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={"sharpe": 0.70, "turnover": 0.80, "fitness": 0.40},
        ),
        evaluation=EvaluationDecision(
            candidate_id="c-branch-b",
            policy_version="p1",
            passed=False,
            rejection_reasons=["LOW_SHARPE"],
        ),
        parent_experiment_id=root_exp.experiment_id,
        hypothesis_id=hyp.hypothesis_id,
        experiment_type=ExperimentType.NEUTRALIZATION,
    )

    # Verifies distinct branch lineages
    assert exp_a.parent_experiment_id == root_exp.experiment_id
    assert exp_b.parent_experiment_id == root_exp.experiment_id
    assert exp_a.candidate.lineage != exp_b.candidate.lineage

    # Verifies planner selects Branch A as best branch over Branch B
    best_branch = planner.select_best_branch(
        [root_exp, exp_a, exp_b], hypothesis_id=hyp.hypothesis_id
    )
    assert best_branch is not None
    assert best_branch.experiment_id == exp_a.experiment_id
    assert best_branch.metrics["sharpe"] == 1.50
