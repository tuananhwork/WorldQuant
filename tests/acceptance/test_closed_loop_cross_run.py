"""Acceptance test verifying cross-run research memory retrieval and planner usage.

Run 1 executes -> Synthesizes Finding -> Saves to DB & Memory ->
Run 2 initializes -> Loads Memory -> Planner retrieves Finding & avoids failure modes.
"""

from __future__ import annotations

from pathlib import Path

from brain_research.application.planner import ExperimentPlanner
from brain_research.config import Settings
from brain_research.domain.alpha import default_catalog
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    AlphaCandidate,
    EvaluationDecision,
    ExecutionMode,
    ExperimentDecision,
    ExperimentType,
    ExternalOperationStatus,
    HypothesisStatus,
    ResearchFinding,
    ResearchGoal,
    ResearchHypothesis,
    SimulationResult,
)
from brain_research.persistence.runtime import (
    DomainStateRepository,
    create_runtime_engine,
    initialize_database,
)


def test_closed_loop_cross_run_memory_and_planner_execution(tmp_path: Path):
    db_path = tmp_path / "test_research.db"
    settings = Settings(database_url=f"sqlite:///{db_path}")
    engine = create_runtime_engine(settings)
    initialize_database(engine)
    repo = DomainStateRepository(engine)

    # 1. Run 1: Saves Goal, Hypothesis, Experiment, and Finding to DB
    goal = ResearchGoal(
        goal_id="goal-momentum-1",
        description="Discover momentum alpha with Sharpe > 1.25 and turnover < 0.70",
    )
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-mom-1",
        goal_id=goal.goal_id,
        statement="Intraday momentum generates predictive returns",
        status=HypothesisStatus.ACTIVE,
    )
    repo.save_hypothesis(
        run_id="run-1",
        hypothesis_id=hyp.hypothesis_id,
        statement=hyp.statement,
        status=hyp.status.value,
        goal_id=goal.goal_id,
        title=hyp.title,
    )

    cand1 = AlphaCandidate(
        candidate_id="cand-1",
        expression="rank(close - open)",
        fingerprint="fp-1",
        hypothesis_id=hyp.hypothesis_id,
    )
    repo.save_candidate(run_id="run-1", iteration_id="iter-1", candidate=cand1)

    sim1 = SimulationResult(
        operation_key="op-1",
        candidate_id=cand1.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.60, "turnover": 0.92},
    )
    repo.complete_simulation(sim1)

    eval1 = EvaluationDecision(
        candidate_id=cand1.candidate_id,
        policy_version="policy-v1",
        passed=False,
        rejection_reasons=["WQ_CHECK_FAILED:HIGH_TURNOVER"],
    )
    repo.save_evaluation(candidate_id=cand1.candidate_id, decision=eval1)

    repo.save_experiment(
        run_id="run-1",
        experiment_id="exp-1",
        hypothesis_id=hyp.hypothesis_id,
        candidate_id=cand1.candidate_id,
        experiment_type=ExperimentType.INITIAL_ALPHA.value,
        metrics={"sharpe": 1.60, "turnover": 0.92},
        rejection_reasons=["WQ_CHECK_FAILED:HIGH_TURNOVER"],
        analysis="High Sharpe 1.60 but high turnover 0.92 exceeds threshold 0.70",
        decision=ExperimentDecision.MODIFY_HYPOTHESIS.value,
    )

    finding1 = ResearchFinding(
        finding_id="finding-mom-1",
        hypothesis_id=hyp.hypothesis_id,
        hypothesis_statement=hyp.statement,
        conclusion=(
            "Raw momentum suffers from excessive turnover (> 0.70). "
            "Decay smoothing required."
        ),
        confidence=0.85,
        evidence_summary="Sharpe 1.60 but Turnover 0.92 exceeds threshold.",
        failure_patterns=["HIGH_TURNOVER"],
        recommended_next_actions=["Apply ts_decay_linear(expr, 5)"],
        tags=["turnover_constrained", "momentum"],
    )
    repo.save_finding(
        run_id="run-1",
        finding_id=finding1.finding_id,
        hypothesis_id=finding1.hypothesis_id,
        conclusion=finding1.conclusion,
        confidence=finding1.confidence,
        evidence_summary=finding1.evidence_summary,
        finding_json=finding1.model_dump(mode="json"),
    )

    # 2. Run 2 starts: Loads memory from DB repository
    loaded_raw = repo.load_research_memory(limit=20)
    memory = ResearchMemory()
    for f in loaded_raw.get("findings", []):
        memory.add_finding(f)
    for h in loaded_raw.get("hypotheses", []):
        memory.add_hypothesis(h)

    # Verify memory retrieval ranked findings
    retrieved = memory.retrieve("intraday momentum turnover")
    assert len(retrieved) >= 1
    assert retrieved[0].item_type == "finding"
    assert "excessive turnover" in retrieved[0].summary

    # 3. ResearchPlanner in Run 2 formats retrieved memory context
    formatted_context = memory.format_for_planner("momentum")
    assert "[Key Findings]:" in formatted_context
    assert "Decay smoothing required" in formatted_context

    # 4. ExperimentPlanner in Run 2 uses memory and findings
    planner = ExperimentPlanner(catalog=default_catalog(), memory=memory)
    new_hyp = ResearchHypothesis(
        hypothesis_id="hyp-mom-2",
        statement="Intraday momentum with decay smoothing",
        status=HypothesisStatus.ACTIVE,
    )
    plan = planner.plan_next_experiment(
        hypothesis=new_hyp,
        prior_experiments=[],
        findings=[finding1],
        base_expression="rank(close - open)",
    )

    # Verifies that planner PROACTIVELY used memory to design a smoothing plan
    assert plan.experiment_type == ExperimentType.SMOOTHING
    assert plan.proposed_expression is not None
    assert any(
        op in plan.proposed_expression
        for op in ("ts_decay_linear", "ts_decay_exp_window", "ts_mean")
    )
    assert plan.parameters.get("source") == "cross_run_memory"
