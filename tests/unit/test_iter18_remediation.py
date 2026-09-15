"""Unit tests for Iteration 18 remediations:
1. Preservation of research_hypotheses.packet_id across DB upserts.
2. Multi-factor crossover & settings escalation for promising alphas (Sharpe 0.3-0.8, PnL > $200k).
"""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from brain_research.domain.models import (
    AlphaCandidate,
    EvaluationDecision,
    HypothesisStatus,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
    RunStatus,
    SimulationResult,
    utc_now,
)
from brain_research.graph.nodes.decision_nodes import _research_decision_impl
from brain_research.graph.state import GraphStateModel
from brain_research.persistence.models import Base, ResearchHypothesisRecord
from brain_research.persistence.runtime import DomainStateRepository


def test_hypothesis_packet_id_preservation_on_upsert() -> None:
    """Ensure hypothesis packet_id is preserved 100% on DB upsert."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    repo = DomainStateRepository(engine)

    run_id = "run-test-iter18"
    p1_id = "packet-001-alpha"
    p2_id = "packet-002-beta"
    hyp_id = "hyp-001-orig"

    # 1. First save for Hypothesis 1 with Packet 1
    repo.save_hypothesis(
        run_id=run_id,
        hypothesis_id=hyp_id,
        packet_id=p1_id,
        statement="Original statement for packet 1",
        status="ACTIVE",
        title="Hypothesis 1",
        rationale="Rationale 1",
    )

    with Session(engine) as session:
        rec = session.get(ResearchHypothesisRecord, hyp_id)
        assert rec is not None
        assert rec.hypothesis_id == hyp_id
        assert rec.packet_id == p1_id

    # 2. Subsequent save (upsert) during Packet 2 execution
    repo.save_hypothesis(
        run_id=run_id,
        hypothesis_id=hyp_id,
        packet_id=p2_id,  # Attempting to pass Packet 2 ID
        statement="Updated statement during packet 2",
        status="ACTIVE",
        title="Hypothesis 1 updated",
        rationale="Rationale 1 updated",
    )

    with Session(engine) as session:
        rec_after = session.get(ResearchHypothesisRecord, hyp_id)
        assert rec_after is not None
        # Crucial check: packet_id must remain original p1_id!
        assert rec_after.packet_id == p1_id
        assert rec_after.statement == "Updated statement during packet 2"


def test_research_hypothesis_model_has_packet_id() -> None:
    """Verify ResearchHypothesis Pydantic model retains packet_id field."""
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-123",
        packet_id="packet-abc",
        statement="Test hypothesis statement",
        status=HypothesisStatus.ACTIVE,
    )
    assert hyp.packet_id == "packet-abc"


def test_promising_alpha_multi_factor_crossover_escalation() -> None:
    """Verify candidate with Sharpe 0.3-0.8 and PnL > $200k gets multi-factor wrapping & TOP3000 settings."""
    cand = AlphaCandidate(
        candidate_id="cand-promising-01",
        fingerprint="fp-promising-01",
        expression="close / vwap",
        hypothesis_id="hyp-001",
        lineage=["cand-promising-01"],
    )
    sim = SimulationResult(
        operation_key="op-sim-01",
        candidate_id="cand-promising-01",
        execution_mode="REAL",
        status="SUCCEEDED",
        metrics={
            "sharpe": 0.37,
            "fitness": 0.07,
            "pnl": 451256.0,
            "turnover": 0.25,
        },
        checks=[],
    )
    eval_res = EvaluationDecision(
        candidate_id="cand-promising-01",
        policy_version="1.0.0",
        passed=False,
        rejection_reasons=["LOW_SHARPE"],
        scorecard={"sharpe": 0.37, "fitness": 0.07},
    )
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-001",
        packet_id="packet-001",
        statement="Test hypothesis statement",
        status=HypothesisStatus.ACTIVE,
    )
    now = utc_now()
    claim = ResearchClaim(
        claim_id="claim-001",
        text="Test claim text",
        source_ids=["src-001"],
        as_of=now,
        leakage_checked=True,
    )
    packet = ResearchPacket(
        packet_id="packet-001",
        hypothesis="Test hypothesis statement",
        source_manifest=["https://arxiv.org/abs/2101.00001"],
        claims=[claim],
        created_at=now,
    )

    state = GraphStateModel(
        run_id="run-iter18-test",
        status=RunStatus.RUNNING,
        candidate=cand,
        simulation=sim,
        evaluation=eval_res,
        current_hypothesis=hyp,
        hypotheses=[hyp],
        research_packet=packet,
        simulation_settings={
            "universe": "TOP500",
            "decay": "10",
            "neutralization": "NONE",
        },
    ).to_state()

    out_state = _research_decision_impl(state)

    # Verify simulation settings updated to TOP3000, decay=4, neutralization=SUBINDUSTRY, truncation=0.05
    settings = out_state.get("simulation_settings", {})
    assert settings.get("universe") == "TOP3000"
    assert settings.get("decay") == "4"
    assert settings.get("neutralization") == "SUBINDUSTRY"
    assert settings.get("truncation") == "0.05"

    # Verify candidate expression updated with multi-factor wrapping (group_neutralize & ts_decay_linear & subindustry)
    mutated_cand = out_state.get("candidate")
    assert mutated_cand is not None
    expr = mutated_cand.get("expression", "") if isinstance(mutated_cand, dict) else getattr(mutated_cand, "expression", "")
    assert "group_neutralize" in expr
    assert "subindustry" in expr
    assert "ts_decay_linear" in expr
