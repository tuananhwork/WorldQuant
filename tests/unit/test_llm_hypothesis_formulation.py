"""Unit tests for LLM-driven hypothesis formulation and falsifiable contract."""

from datetime import datetime, timezone

from brain_research.application.hypothesis_planning import (
    build_evidence_dossier,
    normalize_hypothesis_formulation,
)
from brain_research.application.research import ResearchPacketBuilder
from brain_research.domain.models_research import EvidenceQuality
from brain_research.domain.research import SourceArtifact
from brain_research.domain.run_state import initial_state
from brain_research.graph.nodes.hypothesis_nodes import _hypothesis_agent
from brain_research.llm_contracts.hypothesis import (
    FalsificationMetricThreshold,
    HypothesisFormulation,
)


def test_hypothesis_formulation_bounds_large_payloads():
    import pytest

    with pytest.raises(Exception):
        HypothesisFormulation(
            title="t", statement="s", rationale="r", target_proxies=["x"] * 33
        )


def test_hypothesis_formulation_carries_lineage_identity():
    formulation = HypothesisFormulation(
        title="t",
        statement="s",
        rationale="r",
        lineage_id="line-1",
        context_snapshot_hash="a" * 64,
    )
    assert formulation.lineage_id == "line-1"
    assert formulation.context_snapshot_hash == "a" * 64


class DummyLLMClient:
    """Mock LLM client returning structured HypothesisFormulation."""

    def __init__(self, formulation: HypothesisFormulation) -> None:
        self._formulation = formulation
        self.call_count = 0
        self.last_system = ""
        self.last_user = ""

    def complete_json(
        self,
        *,
        system: str,
        user: str,
        response_model: type,
        temperature: float = 0.0,
        **_kwargs: object,
    ):
        if response_model.__name__ == "IntentGroundingOutput":
            return response_model()
        self.call_count += 1
        self.last_system = system
        self.last_user = user
        return self._formulation


def _make_artifact(
    text: str = "Capital allocation and asset growth dynamics",
) -> SourceArtifact:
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
            FalsificationMetricThreshold(
                metric="sharpe",
                operator="<",
                threshold=1.25,
                rationale="Sharpe too low",
            ),
            FalsificationMetricThreshold(
                metric="turnover",
                operator=">",
                threshold=0.70,
                rationale="Turnover too high",
            ),
        ],
        supporting_claim_ids=["claim-1"],
    )
    client = DummyLLMClient(formulation)
    packet = ResearchPacketBuilder().build(
        [_make_artifact()], "Initial seed hypothesis"
    )
    client = DummyLLMClient(
        formulation.model_copy(
            update={"supporting_claim_ids": [packet.claims[0].claim_id]}
        )
    )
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
    packet = ResearchPacketBuilder().build(
        [_make_artifact()], "Fallback seed hypothesis"
    )
    state = initial_state()
    state["research_packet"] = packet.model_dump(mode="json")

    # Should not raise; graceful fallback
    output = _hypothesis_agent(state, llm_client=client)
    hyp = output["current_hypothesis"]
    assert hyp["status"] in ("ACTIVE", "EXPLORATION_ONLY")
    assert hyp["hypothesis_id"].startswith("hyp-")


def test_system_prompt_debiasing_no_field_examples():
    """Verify AC-1: System prompt is generic and does not contain hardcoded field examples."""
    formulation = HypothesisFormulation(
        title="Generic Momentum",
        statement="Equities with price displacement experience mean reversion.",
        rationale="Microstructure liquidity shock.",
        target_proxies=["returns"],
        expected_direction="positive",
        holding_horizon_days=5,
        falsification_criteria=["sharpe < 1.25", "turnover > 0.70"],
        falsification_thresholds=[
            FalsificationMetricThreshold(metric="sharpe", operator="<", threshold=1.25),
            FalsificationMetricThreshold(
                metric="turnover", operator=">", threshold=0.70
            ),
        ],
    )
    client = DummyLLMClient(formulation)
    packet = ResearchPacketBuilder().build([_make_artifact()], "Seed hypothesis")
    state = initial_state()
    state["research_packet"] = packet.model_dump(mode="json")

    _hypothesis_agent(state, llm_client=client)

    assert client.call_count == 1
    # Check no hardcoded field examples in system prompt
    assert "eps_forecast" not in client.last_system
    assert "analyst_dispersion" not in client.last_system
    assert "target_price" not in client.last_system
    assert (
        "field selection must be resolved later through the active catalog"
        in client.last_system
    )


def test_hypothesis_fallback_dynamic_policy_thresholds():
    """Verify AC-4: Dynamic fallback criteria use current.policy min_sharpe and max_turnover."""
    from brain_research.domain.evaluation_submission import EvaluationPolicy
    from brain_research.graph.nodes.hypothesis_formulation import (
        _build_hypothesis_from_formulation,
    )

    custom_policy = EvaluationPolicy(
        version="custom-test-policy",
        min_sharpe=1.65,
        max_turnover=0.35,
    )
    # Formulation with empty falsification criteria/thresholds
    formulation = HypothesisFormulation(
        title="Custom Policy Fallback Test",
        statement="A test statement for dynamic policy threshold injection.",
        rationale="Testing dynamic policy injection.",
        target_proxies=["sales"],
        expected_direction="positive",
        holding_horizon_days=10,
        falsification_criteria=[],
        falsification_thresholds=[],
    )
    packet = ResearchPacketBuilder().build(
        [_make_artifact()], "Fallback test hypothesis"
    )

    hyp, updated_packet = _build_hypothesis_from_formulation(
        formulation,
        goal_id="test-goal",
        packet=packet,
        tags=["test"],
        policy=custom_policy,
    )

    criteria = hyp.falsification_criteria
    assert len(criteria) == 2
    sharpe_crit = next(c for c in criteria if c.metric == "sharpe")
    turnover_crit = next(c for c in criteria if c.metric == "turnover")

    assert sharpe_crit.threshold == 1.65
    assert turnover_crit.threshold == 0.35


def test_hypothesis_agent_filters_macro_indicators_from_candidate_proxies():
    """Verify AC-1: Macro proxies (e.g. macro_yield_curve, macro_regime, T10Y2Y) are filtered out from equity candidate target proxies."""
    formulation = HypothesisFormulation(
        title="Equity Clean Proxies",
        statement="Equities with revenue surprise drift positively.",
        rationale="Earnings momentum.",
        target_proxies=["sales", "operating_profitability"],
        expected_direction="positive",
        holding_horizon_days=20,
        falsification_criteria=["sharpe < 1.25", "turnover > 0.70"],
        falsification_thresholds=[
            FalsificationMetricThreshold(metric="sharpe", operator="<", threshold=1.25),
            FalsificationMetricThreshold(
                metric="turnover", operator=">", threshold=0.70
            ),
        ],
    )
    client = DummyLLMClient(formulation)
    # Packet containing macro proxies in hypothesis_payload and conditioning
    packet = ResearchPacketBuilder().build([_make_artifact()], "Seed hypothesis")
    from brain_research.domain.research import (
        Horizon,
        HorizonUnit,
        ResearchHypothesisPayload,
    )

    packet = packet.model_copy(
        update={
            "hypothesis_payload": ResearchHypothesisPayload(
                anomaly_name="Macro Anomaly Test",
                economic_mechanism="Macro regime conditioning test.",
                horizon=Horizon(value=20, unit=HorizonUnit.DAYS),
                target_proxies=[
                    "macro_yield_curve",
                    "macro_regime",
                    "sales",
                    "T10Y2Y",
                    "operating_profitability",
                ],
            )
        }
    )
    state = initial_state()
    state["research_packet"] = packet.model_dump(mode="json")

    _hypothesis_agent(state, llm_client=client)

    assert client.call_count == 1
    # Check that candidate data intents in the evidence dossier exclude macro indicators.
    assert "macro_yield_curve" not in client.last_user
    assert "macro_regime" not in client.last_user
    assert "T10Y2Y" not in client.last_user
    assert (
        "analyst_estimates" in client.last_user.lower()
        or "fundamental_basic" in client.last_user.lower()
    )


def test_hypothesis_provider_prose_is_normalized_to_domain_direction_and_intents():
    packet = ResearchPacketBuilder().build([_make_artifact()], "Momentum hypothesis")
    formulation = HypothesisFormulation(
        title="Momentum",
        statement="Momentum persists over the holding horizon.",
        mechanism="Delayed information diffusion.",
        expected_direction="Positive: higher-ranked stocks outperform lower-ranked stocks.",
        holding_horizon_days=20,
        target_intents=["cross-sectional momentum ranking"],
        supporting_claim_ids=[packet.claims[0].claim_id],
    )

    normalized = normalize_hypothesis_formulation(
        formulation,
        build_evidence_dossier(packet),
    )

    assert normalized.expected_direction == "positive"
    assert normalized.rationale == "Delayed information diffusion."
    assert normalized.target_proxies == ["cross-sectional momentum ranking"]
