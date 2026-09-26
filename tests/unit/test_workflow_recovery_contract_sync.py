"""Unit tests for Decision 78: Workflow Orchestration Recovery & Contract Synchronization.

Verifies:
1. _pop_next_supported_hypothesis & _planner_agent properly synchronize allocation_contract.
2. _allocation_contract_mismatches returns no errors after planner recovery.
3. save_state lifecycle transitions prior RUNNING iterations to COMPLETED.
4. build_simulation_diagnostics produces LOW_FITNESS feedback when WQ check fails despite local min_fitness.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import create_engine

from brain_research.application.dynamic_diagnostic import (
    DiagnosticCategory,
    build_simulation_diagnostics,
)
from brain_research.domain.alpha import default_catalog
from brain_research.domain.evaluation import EvaluationPolicy
from brain_research.domain.models import (
    ExpectedDirection,
    FalsificationCriterion,
    Horizon,
    HorizonUnit,
    HypothesisStatus,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.graph.nodes.hypothesis_contract import (
    _allocation_contract_mismatches,
)
from brain_research.graph.nodes.planning_nodes import _planner_agent
from brain_research.graph.state import GraphStateModel, initial_state
from brain_research.persistence.models import Base
from brain_research.persistence.runtime import (
    DomainStateRepository,
    _iteration_record_key,
)


def test_planner_recovery_synchronizes_allocation_contract() -> None:
    """When planner recovery pops a new supported hypothesis, allocation_contract must be synced."""
    catalog = default_catalog()

    # Initial packet with Macro keywords that will fail intent mapping
    unsupported_hyp = ResearchHypothesis(
        hypothesis_id="hyp-macro-01",
        title="Macro Spillover",
        statement="Macro interest rate regime shifts and sector rotation.",
        mechanism="Macro shock causing equity leadership change.",
        target_categories=["Macro", "Model"],
        target_field_keywords=["macro_shift", "cross_asset", "intermarket", "regime"],
        target_intents=["macro_shift", "cross_asset", "intermarket"],
        status=HypothesisStatus.ACTIVE,
        expected_direction=ExpectedDirection.POSITIVE,
        horizon=Horizon(value=5, unit=HorizonUnit.DAYS),
        falsification_criteria=[
            FalsificationCriterion(
                metric="sharpe",
                operator=">=",
                threshold=1.25,
                window="train",
            )
        ],
    )

    supported_hyp = ResearchHypothesis(
        hypothesis_id="hyp-supported-02",
        title="Cash Flow Quality",
        statement="High operating cash flow to assets outperforms low cash flow accruals.",
        mechanism="Cash earnings persistence over accruals.",
        target_categories=["Fundamental"],
        target_field_keywords=["operating_income", "assets", "adv20"],
        target_intents=["operating_income", "assets"],
        status=HypothesisStatus.ACTIVE,
        expected_direction=ExpectedDirection.POSITIVE,
        horizon=Horizon(value=5, unit=HorizonUnit.DAYS),
        falsification_criteria=[
            FalsificationCriterion(
                metric="sharpe",
                operator=">=",
                threshold=1.25,
                window="train",
            )
        ],
    )

    packet = ResearchPacket(
        packet_id="pkt-sync-test",
        source_manifest=["https://arxiv.org/abs/2401.00001"],
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Operating cash flows persist longer than accruals.",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis=unsupported_hyp.statement,
        mechanism=unsupported_hyp.mechanism,
        target_categories=["Macro"],
        target_field_keywords=["macro_shift", "cross_asset"],
        created_at=datetime.now(timezone.utc),
    )

    allocation_contract = {
        "allocation_id": "alloc-test-1",
        "opportunity_id": "opp-test-1",
        "selected_theme": "QUALITY_PROFITABILITY",
        "target_categories": ["Macro"],
        "target_keywords": ["macro_shift", "cross_asset", "intermarket", "regime"],
        "candidate_fields": ["macro_shift", "cross_asset", "intermarket", "regime"],
    }

    state = initial_state(
        run_id="run-test-sync",
        iteration_id="iteration-1",
        workflow_mode="autonomous",
        pipeline_v2_mode="enforced",
    )
    state_model = GraphStateModel.from_state(state)
    state_model = state_model.model_copy(
        update={
            "current_hypothesis": unsupported_hyp,
            "research_packet": packet,
            "hypothesis_queue": [supported_hyp.model_dump(mode="json")],
            "hypotheses": [unsupported_hyp, supported_hyp],
            "allocation_contract": allocation_contract,
            "catalog": catalog,
        }
    )

    planner_node = _planner_agent()
    result_state = planner_node(state_model.to_state())
    merged_state = {**state_model.to_state(), **result_state}
    result_model = GraphStateModel.from_state(merged_state)

    # Hypothesis must have transitioned to the supported one
    assert result_model.current_hypothesis is not None
    assert result_model.current_hypothesis.statement == supported_hyp.statement

    # Allocation contract MUST be synced with the new hypothesis keywords!
    contract = result_model.allocation_contract
    assert contract is not None
    assert "operating_income" in contract.get(
        "target_keywords", []
    ) or "assets" in contract.get("target_keywords", [])
    assert "macro_shift" not in contract.get("target_keywords", [])

    # Crucial test: _allocation_contract_mismatches must NOT fail!
    mismatches = _allocation_contract_mismatches(result_model)
    assert not mismatches, (
        f"Expected no contract mismatches after planner recovery, got: {mismatches}"
    )


def test_iteration_record_lifecycle_transitions_completed() -> None:
    """Saving state for a new iteration must transition older RUNNING iterations to COMPLETED."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    repo = DomainStateRepository(engine)

    run_id = "run-lifecycle-test"

    # 1. Start iteration 1
    repo.save_state(
        run_id=run_id,
        iteration_id="iteration-1",
        policy_version="v1",
        status="RUNNING",
        state={"step": 1},
    )

    with repo.engine.connect() as conn:
        row1 = conn.exec_driver_sql(
            "SELECT status, completed_at FROM iterations WHERE iteration_id = ?",
            (_iteration_record_key(run_id, "iteration-1"),),
        ).fetchone()
        assert row1 is not None
        assert row1[0] == "RUNNING"
        assert row1[1] is None

    # 2. Advance to iteration 2
    repo.save_state(
        run_id=run_id,
        iteration_id="iteration-2",
        policy_version="v1",
        status="RUNNING",
        state={"step": 2},
    )

    with repo.engine.connect() as conn:
        # iteration 1 must now be COMPLETED with a timestamp
        row1 = conn.exec_driver_sql(
            "SELECT status, completed_at FROM iterations WHERE iteration_id = ?",
            (_iteration_record_key(run_id, "iteration-1"),),
        ).fetchone()
        assert row1 is not None
        assert row1[0] == "COMPLETED"
        assert row1[1] is not None

        # iteration 2 is currently RUNNING
        row2 = conn.exec_driver_sql(
            "SELECT status, completed_at FROM iterations WHERE iteration_id = ?",
            (_iteration_record_key(run_id, "iteration-2"),),
        ).fetchone()
        assert row2 is not None
        assert row2[0] == "RUNNING"
        assert row2[1] is None

    # 3. Terminate run at iteration 2
    repo.save_state(
        run_id=run_id,
        iteration_id="iteration-2",
        policy_version="v1",
        status="BLOCKED",
        state={"step": 2, "terminal": True},
    )

    with repo.engine.connect() as conn:
        row2 = conn.exec_driver_sql(
            "SELECT status, completed_at FROM iterations WHERE iteration_id = ?",
            (_iteration_record_key(run_id, "iteration-2"),),
        ).fetchone()
        assert row2 is not None
        assert row2[0] == "BLOCKED"
        assert row2[1] is not None


def test_dynamic_diagnostic_fitness_check_failure_feedback() -> None:
    """When WQ platform check LOW_FITNESS fails (limit 1.0), feedback must be generated even if local min_fitness is 0.70."""
    scorecard = {
        "sharpe": 1.32,
        "fitness": 0.86,
        "turnover": 0.0556,
        "pnl": 2597808.0,
    }
    policy = EvaluationPolicy(
        version="eval-v1",
        min_sharpe=1.25,
        min_fitness=0.70,  # Local policy threshold lower than platform check
        max_turnover=0.70,
    )
    failed_checks = [
        {"name": "LOW_SHARPE", "result": "PASS", "limit": 1.25, "value": 1.32},
        {"name": "LOW_FITNESS", "result": "FAIL", "limit": 1.0, "value": 0.86},
        {"name": "LOW_TURNOVER", "result": "PASS", "limit": 0.01, "value": 0.0556},
    ]

    diagnostics = build_simulation_diagnostics(
        checks=failed_checks,
        scorecard=scorecard,
        policy=policy,
        catalog=default_catalog(),
    )

    fitness_diag = next(
        (
            d
            for d in diagnostics
            if d.category
            in (
                DiagnosticCategory.LOW_FITNESS,
                DiagnosticCategory.NEAR_MISS_FITNESS_TURNOVER_CHURN,
            )
        ),
        None,
    )
    assert fitness_diag is not None, (
        "Expected LOW_FITNESS diagnostic feedback to be generated."
    )
    assert fitness_diag.cues[0].observed_value == 0.86
    assert fitness_diag.cues[0].threshold_value == 1.0
    assert any(
        "Temporal Turnover Smoothing" in f.family_name
        for f in fitness_diag.recommended_operator_families
    )
