"""Acceptance test verifying portfolio-level diversity, satiation penalties,
and orthogonal alpha discovery across research themes.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

from langgraph.checkpoint.memory import MemorySaver

from brain_research.adapters.browser import FixtureBrowserAdapter
from brain_research.application.generation import GenerationResult
from brain_research.domain.alpha import default_catalog
from brain_research.domain.manager import FactorTheme
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    EvaluationDecision,
    ExecutionMode,
    ExternalOperationStatus,
    PolicySnapshot,
    ResearchClaim,
    ResearchPacket,
    RunStatus,
    SimulationResult,
    SubmissionRecord,
    SubmissionStatus,
)
from brain_research.graph.autonomous import build_autonomous_workflow
from brain_research.graph.state import initial_state


class MockAlphaAgent:
    """Mock alpha agent generating orthogonal alpha candidates."""

    def generate(self, packet: Any, prior_experiments: Any = None) -> GenerationResult:
        p_hash = hashlib.sha256(b"mock-prompt").hexdigest()
        return GenerationResult(
            prompt_version="v1",
            prompt_hash=p_hash,
            model_name="mock-model",
            generated_at=datetime.now(timezone.utc),
            candidates=[
                AlphaCandidate(
                    candidate_id="cand-ortho-1",
                    expression=(
                        "group_neutralize(group_rank(pe, subindustry), subindustry)"
                    ),
                    fingerprint="fp-ortho-1",
                )
            ],
        )


def test_portfolio_diversity_discovery_and_satiation_shift() -> None:
    """Verify that after promoting a price alpha, Manager shifts to orthogonal theme."""
    sim_res = SimulationResult(
        operation_key="op-sim-div",
        candidate_id="cand-ortho-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.65, "turnover": 0.28, "fitness": 1.45},
        metric_sets={
            "train": {"sharpe": 1.65, "fitness": 1.45, "turnover": 0.28},
            "test": {"sharpe": 1.40, "fitness": 1.20, "turnover": 0.28},
        },
        metrics_source="worldquant_api",
        evidence_refs=["fixture://simulation/op-sim-div"],
        provenance="AUTHORITATIVE",
        fitness_mode="EMPIRICAL",
        train_dataset_id="diversity-train-v1",
        test_dataset_id="diversity-test-v1",
    )

    sub_res = SubmissionRecord(
        operation_key="op-sub-div",
        candidate_id="cand-ortho-1",
        candidate_fingerprint="fp-ortho-1",
        request_hash="req-div",
        status=SubmissionStatus.SUCCEEDED,
    )

    browser = FixtureBrowserAdapter(
        simulation_result=sim_res,
        submit_result=sub_res,
    )
    checkpointer = MemorySaver()
    catalog = default_catalog()

    packet = ResearchPacket(
        packet_id="pkt-diversity-1",
        source_manifest=["src-div"],
        created_at=datetime.now(timezone.utc),
        claims=[
            ResearchClaim(
                claim_id="c1",
                text="Multi-factor market anomalies",
                source_ids=["src-div"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Cross-sectional multi-factor signals generate steady alpha",
    )

    policy = PolicySnapshot(
        version="diversity-policy",
        autonomous_submit_enabled=True,
        submit_contract_verified=True,
        browser_automation_enabled=True,
    )

    memory = ResearchMemory()
    memory.cartography.record_promoted_alpha(FactorTheme.PRICE_MOMENTUM_REVERSAL)
    memory.cartography.record_promoted_alpha(FactorTheme.PRICE_MOMENTUM_REVERSAL)

    memory.add_experiment(
        CandidateExperiment(
            experiment_id="exp-price-prior",
            hypothesis_id="hyp-prior",
            candidate=AlphaCandidate(
                candidate_id="cand-p1",
                expression="rank(close)",
                fingerprint="fp-p1",
            ),
            metrics={"sharpe": 1.50, "turnover": 0.30, "fitness": 1.2},
            evaluation=EvaluationDecision(
                candidate_id="cand-p1",
                policy_version="diversity-policy",
                passed=True,
            ),
        )
    )

    app = build_autonomous_workflow(
        browser=browser,
        checkpointer=checkpointer,
        catalog=catalog,
        seed_packet=packet,
        alpha_agent=MockAlphaAgent(),  # type: ignore[arg-type]
    )

    state = initial_state(
        run_id="run-diversity-1",
        iteration_id="iter-1",
        policy=policy,
        workflow_mode="autonomous",
    )
    state["research_memory"] = memory.model_dump(mode="json")

    thread = {"configurable": {"thread_id": "thread-diversity-lifecycle"}}
    res = app.invoke(state, config=thread)

    assert res.get("status") == RunStatus.COMPLETED.value
    allocated_theme = res["research_allocation"]["selected_theme"]
    assert allocated_theme != FactorTheme.PRICE_MOMENTUM_REVERSAL.value

    assert "promotion_decision" in res
    assert res["promotion_decision"]["promoted"] is True
    assert "portfolio_assessment" in res
    port_eval = res["portfolio_assessment"]
    assert port_eval["is_structurally_novel"] is True
    assert port_eval["marginal_sharpe_gain"] is not None
