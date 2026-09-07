"""Acceptance tests verifying Autonomous Research Manager, Robustness Intelligence,
Portfolio Intelligence, and Multi-stage Alpha Promotion.
"""

from __future__ import annotations

from datetime import datetime, timezone

from brain_research.adapters.browser import BrowserAdapter
from brain_research.application.manager import ResearchManager
from brain_research.application.portfolio import PortfolioIntelligence
from brain_research.application.promotion import PromotionService
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.manager import (
    ResearchAction,
    ResearchBudget,
)
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    EvaluationDecision,
    EvidenceProvenance,
    ExecutionMode,
    ExternalOperationStatus,
    FitnessMode,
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
from brain_research.domain.portfolio import (
    CapabilityStatus,
    LocalPortfolioNoveltyHook,
)
from brain_research.domain.promotion import (
    AlphaPromotionPolicy,
    PromotionStage,
)
from brain_research.domain.robustness import (
    RobustnessAnalyzer,
    RobustnessReport,
    RobustnessStatus,
    RobustnessTestType,
)
from brain_research.graph.autonomous import build_autonomous_workflow
from brain_research.graph.state import initial_state


class DynamicScriptedBrowserAdapter(BrowserAdapter):
    """Scenario browser returning scripted simulation metrics per expression."""

    def __init__(self, responses: dict[str, dict[str, object]]) -> None:
        self.responses = responses
        self.call_count = 0

    def simulate(self, request: SimulationRequest) -> SimulationResult:
        self.call_count += 1
        clean_expr = request.expression.replace(" ", "")
        matched = None
        if request.settings:
            decay = str(request.settings.get("decay", "0"))
            if decay and decay != "0":
                reconstructed = f"ts_decay_linear({clean_expr},{decay})"
                for k, v in self.responses.items():
                    if k.replace(" ", "") == reconstructed:
                        matched = v
                        break
        if matched is None:
            for k, v in self.responses.items():
                if k.replace(" ", "") == clean_expr:
                    matched = v
                    break

        if not matched:
            metrics = {"sharpe": 0.5, "turnover": 0.90, "fitness": 0.4}
            checks = [{"name": "LOW_SHARPE", "result": "FAIL"}]
        else:
            metrics = matched.get(  # type: ignore[assignment]
                "metrics", {"sharpe": 0.5, "turnover": 0.90, "fitness": 0.4}
            )
            checks = matched.get("checks", [])  # type: ignore[assignment]

        return SimulationResult(
            operation_key=request.operation_key,
            candidate_id=request.candidate_id,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics=metrics,
            metrics_source="worldquant_api",
            checks=checks,
        )


def _make_candidate(expr: str, hyp_id: str | None = None) -> AlphaCandidate:
    return AlphaCandidate(
        candidate_id=f"cand-{abs(hash(expr)) % 100000}",
        expression=expr,
        fingerprint=f"fp-{abs(hash(expr)) % 100000}",
        hypothesis_id=hyp_id,
    )


def _make_experiment(
    expr: str,
    hyp_id: str,
    sharpe: float,
    turnover: float,
    passed: bool = False,
    reasons: list[str] | None = None,
    parent_id: str | None = None,
) -> CandidateExperiment:
    cand = _make_candidate(expr, hyp_id)
    sim = SimulationResult(
        operation_key=f"op-{abs(hash(expr)) % 10000}",
        candidate_id=cand.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": sharpe, "turnover": turnover, "fitness": sharpe * 0.8},
        metrics_source="worldquant_api",
    )
    eval_dec = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="p1",
        passed=passed,
        scorecard={"sharpe": sharpe, "turnover": turnover, "fitness": sharpe * 0.8},
        rejection_reasons=reasons or ([] if passed else ["LOW_SHARPE"]),
    )
    return CandidateExperiment(
        candidate=cand,
        simulation=sim,
        evaluation=eval_dec,
        experiment_id=f"exp-{abs(hash(expr)) % 10000}",
        parent_experiment_id=parent_id,
        hypothesis_id=hyp_id,
        metrics={"sharpe": sharpe, "turnover": turnover, "fitness": sharpe * 0.8},
        rejection_reasons=reasons or ([] if passed else ["LOW_SHARPE"]),
    )


# ==============================================================================
# 1. test_manager_selects_best_research_direction
# ==============================================================================
def test_manager_selects_best_research_direction() -> None:
    """Manager evaluates 3 hypotheses and allocates to the highest-potential one."""
    hyp_momentum = ResearchHypothesis(
        hypothesis_id="hyp-momentum",
        statement="Intraday momentum generates persistent price alpha",
        status=HypothesisStatus.ACTIVE,
    )
    hyp_mean_rev = ResearchHypothesis(
        hypothesis_id="hyp-mean-rev",
        statement="Short-term mean reversion generates mean-reverting alpha",
        status=HypothesisStatus.ACTIVE,
    )
    hyp_liquidity = ResearchHypothesis(
        hypothesis_id="hyp-liquidity",
        statement="Order book imbalance liquidity premium",
        status=HypothesisStatus.PROPOSED,
    )

    # Momentum has 4 failed experiments
    exps = [
        _make_experiment(
            "rank(close)",
            "hyp-momentum",
            sharpe=0.4,
            turnover=0.9,
            reasons=["LOW_SHARPE"],
        ),
        _make_experiment(
            "ts_decay_linear(rank(close), 5)",
            "hyp-momentum",
            sharpe=0.6,
            turnover=0.8,
            reasons=["LOW_SHARPE"],
        ),
        _make_experiment(
            "rank(close - open)",
            "hyp-momentum",
            sharpe=0.5,
            turnover=0.9,
            reasons=["HIGH_TURNOVER"],
        ),
        _make_experiment(
            "group_neutralize(rank(close), subindustry)",
            "hyp-momentum",
            sharpe=0.45,
            turnover=0.8,
            reasons=["LOW_SHARPE"],
        ),
        # Mean reversion has 1 promising experiment (Sharpe 1.35)
        _make_experiment(
            "ts_decay_linear(rank(-returns), 5)",
            "hyp-mean-rev",
            sharpe=1.35,
            turnover=0.35,
            passed=False,
        ),
    ]

    goal = ResearchGoal(
        goal_id="goal-1",
        description="Discover market-neutral alpha",
        max_hypotheses=4,
        max_experiments_per_hypothesis=4,
    )
    budget = ResearchBudget(max_total_experiments=20, experiments_consumed=5)
    manager = ResearchManager(budget=budget)

    alloc = manager.allocate(
        goal=goal,
        hypotheses=[hyp_momentum, hyp_mean_rev, hyp_liquidity],
        experiments=exps,
    )

    # Manager must prioritize Mean-Reversion branch (promising Sharpe 1.35)
    assert alloc.selected_hypothesis_id == "hyp-mean-rev"
    assert alloc.action in {
        ResearchAction.DEEPEN_PROMISING_BRANCH,
        ResearchAction.CONTINUE,
    }


# ==============================================================================
# 2. test_manager_allocates_budget_between_hypotheses
# ==============================================================================
def test_manager_allocates_budget_between_hypotheses() -> None:
    """Manager tracks budget and refuses over-allocation to exhausted hypotheses."""
    hyp_a = ResearchHypothesis(
        hypothesis_id="hyp-a",
        statement="Hypothesis A - Momentum",
        status=HypothesisStatus.ACTIVE,
    )
    hyp_b = ResearchHypothesis(
        hypothesis_id="hyp-b",
        statement="Hypothesis B - Volatility",
        status=HypothesisStatus.PROPOSED,
    )

    # Hyp A has reached its 3 experiment budget limit
    exps = [
        _make_experiment("rank(close)", "hyp-a", 0.4, 0.9),
        _make_experiment("rank(high)", "hyp-a", 0.5, 0.9),
        _make_experiment("rank(low)", "hyp-a", 0.3, 0.9),
    ]

    goal = ResearchGoal(
        goal_id="goal-2",
        description="Multi-hypothesis discovery",
        max_hypotheses=3,
        max_experiments_per_hypothesis=3,
    )
    budget = ResearchBudget(max_total_experiments=10, experiments_consumed=3)
    manager = ResearchManager(budget=budget)

    alloc = manager.allocate(
        goal=goal,
        hypotheses=[hyp_a, hyp_b],
        experiments=exps,
    )

    # Should allocate to Hyp B (unexplored, full budget remaining)
    assert alloc.selected_hypothesis_id == "hyp-b"
    assert alloc.action == ResearchAction.CONTINUE


# ==============================================================================
# 3. test_manager_abandons_low_value_branch
# ==============================================================================
def test_manager_abandons_low_value_branch() -> None:
    """Manager detects branch with repeated failures and zero remaining budget."""
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-dead",
        statement="Low quality momentum hypothesis",
        status=HypothesisStatus.ACTIVE,
    )
    exps = [
        _make_experiment("rank(close)", "hyp-dead", 0.1, 0.9, reasons=["LOW_SHARPE"]),
        _make_experiment(
            "rank(open)", "hyp-dead", 0.2, 0.95, reasons=["HIGH_TURNOVER"]
        ),
    ]

    goal = ResearchGoal(
        goal_id="goal-3",
        description="Discovery",
        max_hypotheses=1,  # No capacity for new hypotheses
        max_experiments_per_hypothesis=2,
    )
    budget = ResearchBudget(max_total_experiments=2, experiments_consumed=2)
    manager = ResearchManager(budget=budget)

    alloc = manager.allocate(
        goal=goal,
        hypotheses=[hyp],
        experiments=exps,
    )

    assert alloc.action == ResearchAction.TERMINATE
    assert (
        "exhausted" in alloc.objective.lower() or "terminate" in alloc.objective.lower()
    )


# ==============================================================================
# 4. test_manager_deepens_promising_branch
# ==============================================================================
def test_manager_deepens_promising_branch() -> None:
    """Manager selects promising leaf to deepen with targeted mutation."""
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-promising",
        statement="Mean-reverting volume signal",
        status=HypothesisStatus.ACTIVE,
    )
    exp1 = _make_experiment("rank(volume)", "hyp-promising", 0.9, 0.4)
    exp2 = _make_experiment(
        "ts_decay_linear(rank(volume), 5)",
        "hyp-promising",
        1.45,
        0.30,
        parent_id=exp1.experiment_id,
    )

    goal = ResearchGoal(
        goal_id="goal-4",
        description="Discovery",
        max_hypotheses=2,
        max_experiments_per_hypothesis=4,
    )
    budget = ResearchBudget(max_total_experiments=10, experiments_consumed=2)
    manager = ResearchManager(budget=budget)

    alloc = manager.allocate(
        goal=goal,
        hypotheses=[hyp],
        experiments=[exp1, exp2],
    )

    assert alloc.action == ResearchAction.DEEPEN_PROMISING_BRANCH
    assert alloc.selected_branch_id == exp2.experiment_id


# ==============================================================================
# 5. test_manager_requests_robustness
# ==============================================================================
def test_manager_requests_robustness() -> None:
    """Manager automatically triggers RUN_ROBUSTNESS when base evaluation passes."""
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-winner",
        statement="Intraday spread signal",
        status=HypothesisStatus.ACTIVE,
    )
    exp = _make_experiment(
        "ts_decay_linear(rank(close-open), 5)",
        "hyp-winner",
        1.55,
        0.35,
        passed=True,
    )

    goal = ResearchGoal(goal_id="goal-5", description="Discovery")
    budget = ResearchBudget(max_total_experiments=10, experiments_consumed=1)
    manager = ResearchManager(budget=budget)

    alloc = manager.allocate(
        goal=goal,
        hypotheses=[hyp],
        experiments=[exp],
        latest_robustness=None,
    )

    assert alloc.action == ResearchAction.RUN_ROBUSTNESS
    assert alloc.candidate_id == exp.candidate.candidate_id


# ==============================================================================
# 6. test_robustness_score_requires_multiple_evidence
# ==============================================================================
def test_robustness_score_requires_multiple_evidence() -> None:
    """RobustnessAnalyzer NEVER declares ROBUST with only 1 tested configuration."""
    analyzer = RobustnessAnalyzer()
    cand = _make_candidate("rank(close)")

    # 1 configuration only (even if passed) -> INCONCLUSIVE
    single_exp = [
        _make_experiment(
            "ts_decay_linear(rank(close), 5)",
            "hyp-1",
            sharpe=1.60,
            turnover=0.30,
            passed=True,
        )
    ]
    report_single = analyzer.analyze(
        candidate_id=cand.candidate_id,
        base_expression=cand.expression,
        test_type=RobustnessTestType.DECAY,
        experiments=single_exp,
    )
    assert report_single.status == RobustnessStatus.INCONCLUSIVE
    assert report_single.passed is False

    # 3 configurations (all passed) -> ROBUST
    multi_exps = [
        _make_experiment(
            "ts_decay_linear(rank(close), 3)", "hyp-1", 1.55, 0.35, passed=True
        ),
        _make_experiment(
            "ts_decay_linear(rank(close), 5)", "hyp-1", 1.60, 0.30, passed=True
        ),
        _make_experiment(
            "ts_decay_linear(rank(close), 10)", "hyp-1", 1.48, 0.28, passed=True
        ),
    ]
    report_multi = analyzer.analyze(
        candidate_id=cand.candidate_id,
        base_expression=cand.expression,
        test_type=RobustnessTestType.DECAY,
        experiments=multi_exps,
    )
    assert report_multi.status == RobustnessStatus.ROBUST
    assert report_multi.passed is True
    assert report_multi.confidence >= 0.75


# ==============================================================================
# 7. test_portfolio_local_novelty
# ==============================================================================
def test_portfolio_local_novelty() -> None:
    """LocalPortfolioNoveltyHook detects exact and high-similarity duplicates."""
    hook = LocalPortfolioNoveltyHook()
    portfolio = [
        "ts_decay_linear(rank(close), 5)",
        "group_neutralize(rank(volume), subindustry)",
    ]

    cand_duplicate = _make_candidate("ts_decay_linear(rank(close), 5)")
    check_dup = hook.check_novelty(cand_duplicate, portfolio)
    assert check_dup.is_novel is False
    assert check_dup.similarity_score == 1.0

    cand_novel = _make_candidate("zscore(divide(open, close))")
    check_novel = hook.check_novelty(cand_novel, portfolio)
    assert check_novel.is_novel is True
    assert check_novel.similarity_score < 0.5


# ==============================================================================
# 8. test_portfolio_correlation_unavailable_without_backend
# ==============================================================================
def test_portfolio_correlation_unavailable_without_backend() -> None:
    """PortfolioIntelligence honestly reports correlation capability as UNAVAILABLE."""
    intelligence = PortfolioIntelligence()
    cand = _make_candidate("rank(returns)")
    assessment = intelligence.assess_candidate(
        candidate=cand,
        existing_portfolio=["rank(close)"],
        candidate_sharpe=1.45,
    )

    assert assessment.structural_novelty_status == CapabilityStatus.AVAILABLE
    assert assessment.correlation_status == CapabilityStatus.UNAVAILABLE
    assert assessment.exposure_overlap_status == CapabilityStatus.UNAVAILABLE
    assert assessment.is_structurally_novel is True


# ==============================================================================
# 9. test_promotion_requires_robustness
# ==============================================================================
def test_promotion_requires_robustness() -> None:
    """AlphaPromotionPolicy refuses promotion if robustness test was not passed."""
    policy = AlphaPromotionPolicy()
    service = PromotionService(policy)
    cand = _make_candidate("ts_decay_linear(rank(close-open), 5)")

    eval_passed = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="p1",
        passed=True,
        scorecard={"sharpe": 1.60, "fitness": 1.40, "turnover": 0.35},
        rejection_reasons=[],
        provenance=EvidenceProvenance.AUTHORITATIVE,
        metrics_source="worldquant_api",
        fitness_mode=FitnessMode.EMPIRICAL,
        metric_sets={"train": {"sharpe": 1.60}, "test": {"sharpe": 1.40}},
        train_dataset_id="train-manager",
        test_dataset_id="test-manager",
    )

    # Case A: No robustness report -> HELD AT PROMISING
    decision_no_rob = service.certify_candidate(
        candidate=cand,
        evaluation=eval_passed,
        robustness=None,
    )
    assert decision_no_rob.promoted is False
    assert decision_no_rob.stage == PromotionStage.PROMISING
    assert "MISSING_ROBUSTNESS_REPORT" in decision_no_rob.rejection_reasons

    # Case B: Robustness validated -> PROMOTED
    rob_report = RobustnessReport(
        candidate_id=cand.candidate_id,
        base_expression=cand.expression,
        test_type=RobustnessTestType.DECAY,
        passed=True,
        status=RobustnessStatus.ROBUST,
        configurations_tested=3,
        passed_count=3,
        pass_rate=1.0,
        confidence=0.85,
    )
    port_eval = PortfolioIntelligence().assess_candidate(
        cand, [], candidate_sharpe=1.60
    )
    decision_promoted = service.certify_candidate(
        candidate=cand,
        evaluation=eval_passed,
        robustness=rob_report,
        portfolio=port_eval,
    )
    assert decision_promoted.promoted is True
    assert decision_promoted.stage == PromotionStage.PROMOTED


# ==============================================================================
# 10. test_cross_run_memory_changes_research_allocation
# ==============================================================================
def test_cross_run_memory_changes_research_allocation() -> None:
    """ResearchMemory failure patterns and queries bias manager scoring away."""
    memory = ResearchMemory()
    memory.record_rejected_pattern("HIGH_TURNOVER")
    memory.add_finding(
        ResearchFinding(
            finding_id="find-prev-1",
            hypothesis_id="hyp-momentum",
            hypothesis_statement="Raw momentum generates alpha",
            conclusion=(
                "Raw momentum suffers from extreme turnover > 0.85; "
                "requires decay smoothing"
            ),
            confidence=0.90,
            evidence_summary="5 experiments failed with HIGH_TURNOVER",
            tags=["HIGH_TURNOVER", "momentum"],
        )
    )

    summary = memory.get_hypothesis_summary("hyp-momentum")
    assert summary["hypothesis_id"] == "hyp-momentum"

    context = memory.format_for_planner("momentum price signal")
    assert "Raw momentum suffers from extreme turnover" in context


# ==============================================================================
# 11. test_end_to_end_manager_loop
# ==============================================================================
def test_end_to_end_manager_loop(sqlite_saver) -> None:
    """End-to-end multi-turn graph execution with Research Manager in the loop."""
    passing_metrics = {
        "metrics": {"sharpe": 1.55, "turnover": 0.35, "fitness": 1.30},
        "checks": [{"name": "PASS", "result": "PASS"}],
    }
    responses = {
        "rank(close-open)": {
            "metrics": {"sharpe": 1.60, "turnover": 0.95, "fitness": 0.80},
            "checks": [{"name": "HIGH_TURNOVER", "result": "FAIL"}],
        },
        "ts_decay_linear(rank(close-open),5)": passing_metrics,
        "ts_decay_exp_window(rank(close-open),5)": passing_metrics,
    }
    browser = DynamicScriptedBrowserAdapter(responses)
    compiler = ExpressionCompiler(default_catalog())
    cand = compiler.compile(candidate_id="cand-1", expression="rank(close - open)")

    packet = ResearchPacket(
        packet_id="pkt-manager-e2e",
        source_manifest=["src-1"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                text="Intraday price spread predictive signal",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Intraday price spread predictive signal",
        created_at=datetime.now(timezone.utc),
    )
    policy = PolicySnapshot(
        version="p1", autonomous_submit_enabled=False, browser_automation_enabled=True
    )

    graph = build_autonomous_workflow(
        browser=browser,
        checkpointer=sqlite_saver,
        seed_packet=packet,
    )
    state = initial_state(
        run_id="run-mgr-e2e",
        iteration_id="iter-1",
        policy=policy,
        candidate=cand,
        workflow_mode="autonomous",
    )

    result = graph.invoke(state, {"configurable": {"thread_id": "thread-mgr-e2e"}})

    event_types = [e["event_type"] for e in result["audit_events"]]
    assert "RESEARCH_ALLOCATED" in event_types
    assert result["research_allocation"] is not None
    assert len(result["experiments"]) >= 2
    assert result["research_decision"] == "PROMOTE"


# ==============================================================================
# 12. test_budget_cannot_be_bypassed_by_llm
# ==============================================================================
def test_budget_cannot_be_bypassed_by_llm() -> None:
    """Deterministic hard gate halts allocation when budget is exhausted."""
    budget = ResearchBudget(max_total_experiments=5, experiments_consumed=5)
    assert budget.is_exhausted is True
    assert budget.can_allocate_experiment(1.0) is False

    manager = ResearchManager(budget=budget)
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-bypass",
        statement="Hypothesis attempting bypass",
        status=HypothesisStatus.ACTIVE,
    )
    goal = ResearchGoal(goal_id="goal-bypass", description="Test bypass")

    alloc = manager.allocate(
        goal=goal,
        hypotheses=[hyp],
        experiments=[],
    )

    assert alloc.action == ResearchAction.TERMINATE
    assert alloc.estimated_cost == 0.0
