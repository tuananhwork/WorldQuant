"""Unit tests for Iteration 11 root cause remediations."""

from datetime import datetime, timezone

from brain_research.domain.models import (
    AlphaCandidate,
    EvaluationDecision,
    ExecutionMode,
    ExperimentDecision,
    ExternalOperationStatus,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
    SimulationResult,
    utc_now,
)
from brain_research.graph.nodes.decision_nodes import _research_decision_impl
from brain_research.graph.nodes.expression_nodes import _dedupe
from brain_research.graph.nodes.hypothesis_nodes import _hypothesis_agent
from brain_research.graph.state import GraphStateModel, initial_state


def test_parent_candidate_dict_coercion_and_safe_access() -> None:
    """Verify GraphStateModel coerces dict parent_candidate to AlphaCandidate safely."""
    dict_parent = {
        "candidate_id": "cand-parent-1",
        "expression": "rank(close)",
        "fingerprint": "fp-parent-123",
        "simulation_settings": {"universe": "TOP3000", "decay": "4"},
    }
    raw_state = initial_state(run_id="run-test-parent-dict")
    raw_state["parent_candidate"] = dict_parent

    model = GraphStateModel.from_state(raw_state)
    assert isinstance(model.parent_candidate, AlphaCandidate)
    assert model.parent_candidate.fingerprint == "fp-parent-123"

    # Test dedupe node handles raw dict or model safely
    dedupe_fn = _dedupe(duplicate_check=None)
    res_state = dedupe_fn(raw_state)
    assert res_state is not None


def test_reflection_directives_reset_on_hypothesis_change() -> None:
    """Verify reflection_directives and diagnostic_culprits reset on hypothesis pop/fallback."""
    claim = ResearchClaim(
        claim_id="claim-1",
        text="claim text",
        source_ids=["src-1"],
        as_of=datetime(2020, 1, 1, tzinfo=timezone.utc),
        leakage_checked=True,
    )
    packet = ResearchPacket(
        packet_id="pkt-1",
        source_manifest=["src-1"],
        claims=[claim],
        created_at=utc_now(),
        hypothesis="Next hypothesis statement for testing.",
        target_categories=["price_volume"],
        target_field_keywords=["close"],
    )
    raw_state = initial_state(run_id="run-test-directives")
    raw_state["reflection_directives"] = ["STALE_DIRECTIVE_1"]
    raw_state["diagnostic_culprits"] = ["volume"]
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-next-1",
        statement="Next hypothesis statement for testing.",
        supporting_claim_ids=["claim-1"],
        target_categories=["price_volume"],
        target_field_keywords=["close"],
    )
    raw_state["research_packet"] = packet.model_dump(mode="json")
    raw_state["hypothesis_queue"] = [hyp.model_dump(mode="json")]

    event_dict = _hypothesis_agent(raw_state)
    assert event_dict is not None
    assert event_dict.get("reflection_directives") == []
    assert event_dict.get("diagnostic_culprits") == []


def test_concentrated_weight_high_pnl_remediation() -> None:
    """Verify candidate with PnL > $1M USD and CONCENTRATED_WEIGHT is auto-neutralized."""
    cand = AlphaCandidate(
        candidate_id="cand-high-pnl-1",
        expression="rank(ts_decay_linear(returns, 10))",
        fingerprint="fp-high-pnl-1",
    )
    sim = SimulationResult(
        operation_key="op-high-pnl-1",
        candidate_id="cand-high-pnl-1",
        expression="rank(ts_decay_linear(returns, 10))",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"pnl": 2_019_993.0, "sharpe": 0.95, "turnover": 0.15},
        checks=[
            {"name": "CONCENTRATED_WEIGHT", "result": "FAIL", "value": 0.35},
        ],
    )
    eval_dec = EvaluationDecision(
        candidate_id="cand-high-pnl-1",
        policy_version="policy-v1",
        passed=False,
        rejection_reasons=["WQ_CHECK_FAILED:CONCENTRATED_WEIGHT"],
    )
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-test-1",
        statement="Test hypothesis for high PnL candidate",
    )

    raw_state = initial_state(
        run_id="run-test-conc-weight",
        candidate=cand,
    )
    raw_state["simulation"] = sim.model_dump(mode="json")
    raw_state["evaluation"] = eval_dec.model_dump(mode="json")
    raw_state["current_hypothesis"] = hyp.model_dump(mode="json")

    output = _research_decision_impl(raw_state)
    assert output is not None
    assert output.get("research_decision") == ExperimentDecision.MUTATE_CANDIDATE.value

    new_cand = output.get("candidate")
    assert new_cand is not None
    assert "group_neutralize" in new_cand.get("expression", "")
    assert "subindustry" in new_cand.get("expression", "")

    new_settings = output.get("simulation_settings", {})
    assert new_settings.get("universe") == "TOP3000"
    assert new_settings.get("decay") == "4"
    assert new_settings.get("neutralization") == "SUBINDUSTRY"
