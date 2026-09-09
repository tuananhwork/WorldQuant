"""Unit tests for LLM-driven hypothesis formulation and falsifiable contract."""

from datetime import datetime, timezone

from brain_research.application.research import ResearchPacketBuilder
from brain_research.domain.models import (
    EvidenceQuality,
    FalsificationMetricThreshold,
    HypothesisFormulation,
)
from brain_research.domain.research import SourceArtifact
from brain_research.graph.autonomous import _hypothesis_agent
from brain_research.graph.state import initial_state


def test_hypothesis_formulation_bounds_large_payloads():
    import pytest
    with pytest.raises(Exception):
        HypothesisFormulation(title="t", statement="s", rationale="r", target_proxies=["x"] * 33)


def test_hypothesis_formulation_carries_lineage_identity():
    formulation = HypothesisFormulation(title="t", statement="s", rationale="r", lineage_id="line-1", context_snapshot_hash="a" * 64)
    assert formulation.lineage_id == "line-1"
    assert formulation.context_snapshot_hash == "a" * 64


class DummyLLMClient:
    """Mock LLM client returning structured HypothesisFormulation."""

    def __init__(self, formulation: HypothesisFormulation) -> None:
        self._formulation = formulation
        self.call_count = 0
        self.last_system = ""
        self.last_user = ""

    def complete_json(self, *, system: str, user: str, response_model: type, temperature: float = 0.0):
        self.call_count += 1
        self.last_system = system
        self.last_user = user
        return self._formulation


def _make_artifact(text: str = "Capital allocation and asset growth dynamics") -> SourceArtifact:
    return SourceArtifact(
        source_id="source-arxiv-1",
        uri="https://arxiv.org/abs/2609.12345",
        tier="paper",
        retrieved_at=datetime.now(timezone.utc),
        content_type="text/plain",
        sha256="c" * 64,
        byte_size=len(text),
        text=text,
        evidence_quality=EvidenceQuality.CITED,
    )


def test_schema_falsification_metric_threshold():
    threshold = FalsificationMetricThreshold(
        metric="sharpe",
        operator="<",
        threshold=1.25,
        rationale="Signals with Sharpe below 1.25 fail cost-adjusted hurdle",
    )
    assert threshold.metric == "sharpe"
    assert threshold.operator == "<"
    assert threshold.threshold == 1.25


def test_schema_hypothesis_formulation():
    formulation = HypothesisFormulation(
        title="Asset Growth Anomaly with Operating Profitability",
        statement="Cross-sectional firms with aggressive asset growth exhibit negative future returns unless accompanied by high operating profitability.",
        rationale="Capital misallocation drives overinvestment when profitability does not keep pace with asset expansion.",
        target_proxies=["assets", "oper_inc", "capex"],
        expected_direction="positive",
        holding_horizon_days=20,
        falsification_criteria=[
            "Sharpe ratio < 1.25",
            "Turnover > 0.70",
        ],
        falsification_thresholds=[
            FalsificationMetricThreshold(
                metric="sharpe",
                operator="<",
                threshold=1.25,
                rationale="Fails Sharpe threshold",
            ),
            FalsificationMetricThreshold(
                metric="turnover",
                operator=">",
                threshold=0.70,
                rationale="Turnover exceeds maximum allowable limit",
            ),
        ],
    )
    assert formulation.title.startswith("Asset Growth")
    assert len(formulation.falsification_criteria) == 2
    assert formulation.holding_horizon_days == 20


def test_hypothesis_agent_with_llm_generates_active_hypothesis():
    formulation = HypothesisFormulation(
        title="Operating Profitability Spread",
        statement="Firms with high operating cash flow relative to book assets generate persistent risk-adjusted returns over 20-day horizons.",
        rationale="Accrual mispricing causes market participants to underestimate the persistence of cash-based earnings.",
        target_proxies=["cashflow_op", "assets", "sales"],
        expected_direction="positive",
        holding_horizon_days=20,
        falsification_criteria=[
            "Sharpe < 1.25",
            "Turnover > 0.70",
        ],
        falsification_thresholds=[
            FalsificationMetricThreshold(metric="sharpe", operator="<", threshold=1.25, rationale="Sharpe too low"),
            FalsificationMetricThreshold(metric="turnover", operator=">", threshold=0.70, rationale="Turnover too high"),
        ],
    )
    client = DummyLLMClient(formulation)
    packet = ResearchPacketBuilder().build([_make_artifact()], "Initial seed hypothesis")
    state = initial_state()
    state["research_packet"] = packet.model_dump(mode="json")

    output = _hypothesis_agent(state, llm_client=client)

    assert client.call_count == 1
    hyp = output["current_hypothesis"]
    assert hyp["status"] == "ACTIVE"
    assert hyp["statement"] == formulation.statement
    assert hyp["hypothesis_id"] != "hyp-dd5f88dff921"
    assert hyp["hypothesis_id"].startswith("hyp-")
    assert len(hyp["falsification_criteria"]) >= 2
    assert output["current_hypothesis"]["mechanism"] is not None


def test_hypothesis_agent_fallback_on_llm_failure():
    class FailingLLMClient:
        def complete_json(self, *args, **kwargs):
            raise RuntimeError("LLM connection timeout")

    client = FailingLLMClient()
    packet = ResearchPacketBuilder().build([_make_artifact()], "Fallback seed hypothesis")
    state = initial_state()
    state["research_packet"] = packet.model_dump(mode="json")

    # Should not raise; graceful fallback
    output = _hypothesis_agent(state, llm_client=client)
    hyp = output["current_hypothesis"]
    assert hyp["status"] == "ACTIVE"
    assert hyp["hypothesis_id"].startswith("hyp-")
