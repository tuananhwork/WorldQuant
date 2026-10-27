"""Unit tests for Hypothesis Propagation and Context Compiler Target Proxies (Finding A4).

Validates:
1. _hypothesis_agent outputs 'research_packet' in state dict update.
2. Pivot branch updates and outputs synchronized 'research_packet' in state dict.
3. _expression_agent (generation agent) passes synchronized research packet matching current_hypothesis.
4. retrieve_semantic_fields / retrieve_semantic_fields includes target proxies from conditioning.
5. retrieve_semantic_fields filters common English stopwords from query tokens.
6. retrieve_semantic_fields deduplicates candidate fields by base stem family to prevent metric crowding.
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.application.context_compiler import retrieve_semantic_fields
from brain_research.application.context_compiler_support import (
    COMMON_STOPWORDS,
    _metric_stem,
)
from brain_research.domain.alpha import default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog, CatalogField
from brain_research.domain.models import AlphaCandidate, ResearchDecision
from brain_research.domain.models_core import CandidateStatus
from brain_research.domain.models_research import (
    ExpectedDirection,
    FalsificationCriterion,
    Horizon,
    HorizonUnit,
    HypothesisStatus,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.run_state import initial_state
from brain_research.graph.nodes.expression_nodes import _expression_agent
from brain_research.graph.nodes.hypothesis_nodes import _hypothesis_agent
from brain_research.llm_contracts.hypothesis import (
    FalsificationMetricThreshold,
    HypothesisFormulation,
)


class DummyLLMClient:
    """Mock LLM client returning structured HypothesisFormulation."""

    def __init__(self, formulation: HypothesisFormulation) -> None:
        self._formulation = formulation
        self.call_count = 0

    def complete_json(
        self,
        *,
        system: str,
        user: str,
        response_model: type,
        temperature: float = 0.0,
        **kwargs: object,
    ):
        self.call_count += 1
        return self._formulation


class FailingLLMClient:
    """Mock LLM client that fails to test graceful fallback."""

    def complete_json(self, *args, **kwargs):
        raise RuntimeError("LLM failure")


def _make_packet(
    hypothesis: str = "Operating cash flow accrual anomaly",
    mechanism: str = "Accrual mispricing causes return predictability",
    claims: list[str] | None = None,
    conditioning: list[str] | None = None,
) -> ResearchPacket:
    claims_text = claims or ["First claim: cash flow vs net income accrual dynamics"]
    claim_objs = [
        ResearchClaim(
            claim_id=f"claim-{i}",
            text=t,
            source_ids=[f"src-{i}"],
            as_of=datetime.now(timezone.utc),
            leakage_checked=True,
        )
        for i, t in enumerate(claims_text)
    ]
    return ResearchPacket(
        packet_id="packet-test-1",
        source_manifest=["source-1"],
        created_at=datetime.now(timezone.utc),
        hypothesis=hypothesis,
        mechanism=mechanism,
        claims=claim_objs,
        conditioning=conditioning or ["cashflow_op", "net_income"],
        expected_direction=ExpectedDirection.POSITIVE,
        horizon=Horizon(value=20, unit=HorizonUnit.DAYS),
        falsification_criteria=[
            FalsificationCriterion(
                metric="sharpe", operator="<", threshold=1.25, window="in-sample"
            ),
            FalsificationCriterion(
                metric="turnover", operator=">", threshold=0.70, window="in-sample"
            ),
        ],
    )


def test_hypothesis_agent_outputs_research_packet_in_state_dict_update():
    """Requirement 1a: _hypothesis_agent MUST return updated_packet in state update dict."""
    formulation = HypothesisFormulation(
        title="Profitability Spread",
        statement="Firms with high cash flow relative to assets generate persistent risk-adjusted returns.",
        rationale="Accrual mispricing drives alpha.",
        target_proxies=["cashflow_op", "assets", "sales"],
        expected_direction="positive",
        holding_horizon_days=15,
        falsification_criteria=["Sharpe < 1.25", "Turnover > 0.70"],
        falsification_thresholds=[
            FalsificationMetricThreshold(
                metric="sharpe", operator="<", threshold=1.25, rationale="Low Sharpe"
            ),
            FalsificationMetricThreshold(
                metric="turnover",
                operator=">",
                threshold=0.70,
                rationale="High turnover",
            ),
        ],
        supporting_claim_ids=["claim-1"],
    )
    client = DummyLLMClient(formulation)
    packet = _make_packet()
    client = DummyLLMClient(
        formulation.model_copy(
            update={
                "supporting_claim_ids": [packet.claims[0].claim_id],
                "horizon_change_reason": "Compare a 15-day window",
            }
        )
    )
    state = initial_state()
    state["research_packet"] = packet.model_dump(mode="json")

    output = _hypothesis_agent(state, llm_client=client)

    # Key requirement: research_packet must be present in output dict
    assert "research_packet" in output, "output dict must contain 'research_packet'"
    out_packet = output["research_packet"]
    assert isinstance(out_packet, dict)
    assert out_packet["hypothesis"] == formulation.statement
    assert out_packet["conditioning"] == formulation.target_proxies
    assert out_packet["horizon"]["value"] == 15
    assert len(out_packet["falsification_criteria"]) >= 2
    assert output["current_hypothesis"]["statement"] == formulation.statement


def test_hypothesis_agent_fallback_outputs_research_packet():
    """Requirement 1a fallback: When LLM fails, research_packet is still in output matching fallback hypothesis."""
    packet = _make_packet(hypothesis="Initial fallback hypothesis")
    state = initial_state()
    state["research_packet"] = packet.model_dump(mode="json")

    output = _hypothesis_agent(state, llm_client=FailingLLMClient())

    assert "research_packet" in output
    assert output["research_packet"]["hypothesis"] == "Initial fallback hypothesis"
    assert output["current_hypothesis"]["statement"] == "Initial fallback hypothesis"


def test_pivot_branch_synchronizes_and_outputs_research_packet():
    """Requirement 1b: Pivot branch synchronizes updated_packet and returns research_packet in output."""
    pivoted_claim = "Secondary Orthogonal Claim: Short-term inventory buildup predicts negative earnings surprise"
    packet = _make_packet(
        hypothesis="Old Original Hypothesis",
        mechanism="Old Mechanism",
        claims=["First original claim", pivoted_claim],
        conditioning=["old_field_1", "old_field_2"],
    )
    current_hyp = ResearchHypothesis(
        hypothesis_id="hyp-old",
        goal_id="goal-1",
        title="Old Original Hypothesis",
        statement="Old Original Hypothesis",
        status=HypothesisStatus.ACTIVE,
        mechanism="Old Mechanism",
    )

    state = initial_state()
    state["research_packet"] = packet.model_dump(mode="json")
    state["current_hypothesis"] = current_hyp.model_dump(mode="json")
    state["research_decision"] = ResearchDecision.PIVOT

    output = _hypothesis_agent(state, llm_client=FailingLLMClient())

    assert "research_packet" in output, "Pivot branch must return 'research_packet'"
    out_packet = output["research_packet"]
    assert out_packet["hypothesis"] == pivoted_claim
    assert output["current_hypothesis"]["statement"] == pivoted_claim
    assert output["current_hypothesis"]["tags"] == ["pivoted_hypothesis"]
    # Synchronized fields check
    assert out_packet["mechanism"] == output["current_hypothesis"]["mechanism"]
    assert (
        out_packet["expected_direction"]
        == output["current_hypothesis"]["expected_direction"]
    )
    assert out_packet["horizon"] == output["current_hypothesis"]["horizon"]
    assert out_packet["conditioning"] == output["current_hypothesis"]["conditioning"]
    assert (
        out_packet["falsification_criteria"]
        == output["current_hypothesis"]["falsification_criteria"]
    )
    assert out_packet["hypothesis_id"] == output["current_hypothesis"]["hypothesis_id"]
    assert out_packet["lineage_id"] == output["current_hypothesis"]["lineage_id"]


def test_pivot_branch_with_string_pivot_decision():
    """Requirement 1b: String 'PIVOT' decision also triggers pivot branch synchronization."""
    pivoted_claim = (
        "String Pivot Claim: Capital expenditure deceleration indicates margin recovery"
    )
    packet = _make_packet(
        hypothesis="Initial Topic Hypothesis",
        claims=["Claim A", pivoted_claim],
    )
    state = initial_state()
    state["research_packet"] = packet.model_dump(mode="json")
    state["current_hypothesis"] = ResearchHypothesis(
        hypothesis_id="hyp-prior",
        goal_id="goal-1",
        title="Initial Topic Hypothesis",
        statement="Initial Topic Hypothesis",
        status=HypothesisStatus.ACTIVE,
    ).model_dump(mode="json")
    state["research_decision"] = "PIVOT"

    output = _hypothesis_agent(state, llm_client=FailingLLMClient())

    assert "research_packet" in output
    assert output["research_packet"]["hypothesis"] == pivoted_claim
    assert output["current_hypothesis"]["statement"] == pivoted_claim


def test_generation_agent_uses_hypothesis_synchronized_research_packet():
    """Requirement 1c: _expression_agent ensures research_packet used matches current.current_hypothesis."""
    mock_generator = MagicMock()
    fake_candidate = AlphaCandidate(
        candidate_id="cand-1",
        expression="rank(cashflow_op / assets)",
        fingerprint="fp-1",
        hypothesis_id="hyp-new-123",
        version=1,
        status=CandidateStatus.GENERATED,
    )
    fake_result = MagicMock()
    fake_result.candidates = [fake_candidate]
    fake_result.prompt_version = "v1"
    fake_result.model_name = "mock"
    fake_result.prompt_hash = "hash123"
    fake_result.rejected_expressions = []
    fake_result.usage = {}
    mock_generator.generate.return_value = fake_result

    packet = _make_packet(
        hypothesis="Original paper abstract about biotech",
        mechanism="Original mechanism",
        conditioning=["biotech_field"],
    )
    new_hyp = ResearchHypothesis(
        hypothesis_id="hyp-new-123",
        goal_id="goal-1",
        title="Operating Profitability Novel",
        statement="Operating Profitability Spread across Liquid Equities",
        status=HypothesisStatus.ACTIVE,
        mechanism="Cashflow superiority over accruals",
        conditioning=["cashflow_op", "assets"],
    )

    state = initial_state()
    state["research_packet"] = packet.model_dump(mode="json")
    state["current_hypothesis"] = new_hyp.model_dump(mode="json")

    agent_fn = _expression_agent(generator=mock_generator)
    agent_fn(state)

    assert mock_generator.generate.called
    called_packet = mock_generator.generate.call_args[0][0]
    assert isinstance(called_packet, ResearchPacket)
    assert (
        called_packet.hypothesis
        == "Operating Profitability Spread across Liquid Equities"
    )
    assert called_packet.mechanism == "Cashflow superiority over accruals"
    assert list(called_packet.conditioning) == ["cashflow_op", "assets"]


def test_retrieve_semantic_fields_includes_target_proxies_from_conditioning():
    """Requirement 2a: Conditioning target proxies must be queried and prioritized."""
    fields = [
        CatalogField(
            name="subindustry",
            category="CLASSIFICATION",
            description="GICS subindustry group",
            data_type="group",
        ),
        CatalogField(
            name="exchange",
            category="CLASSIFICATION",
            description="Exchange code",
            data_type="group",
        ),
        CatalogField(
            name="analyst_target_spread",
            category="ANALYST_ESTIMATES",
            description="Analyst revisions and target consensus spread",
        ),
        CatalogField(
            name="valuation_multiple_pe",
            category="FUNDAMENTAL_BASIC",
            description="Valuation multiples price to earnings ratio",
        ),
        CatalogField(
            name="generic_random_field_1",
            category="FUNDAMENTAL_BASIC",
            description="General unspecified metric",
        ),
        CatalogField(
            name="generic_random_field_2",
            category="FUNDAMENTAL_BASIC",
            description="General unspecified metric 2",
        ),
    ]
    catalog = BrainCatalog(
        catalog_version="v1", fields=fields, operators=default_catalog().operators
    )
    packet = _make_packet(
        hypothesis="General Equity Market Dynamics",
        mechanism="Market spread dynamics",
        conditioning=["analyst_target_spread", "valuation_multiple_pe"],
    )

    selected = retrieve_semantic_fields(catalog, packet, min_fields=3, max_fields=4)

    assert "analyst_target_spread" in selected
    assert "valuation_multiple_pe" in selected


def test_retrieve_semantic_fields_filters_stopwords():
    """Requirement 2b: Common English stopwords must be filtered from query tokens."""
    # Verify stopwords definition
    assert "the" in COMMON_STOPWORDS
    assert "of" in COMMON_STOPWORDS
    assert "and" in COMMON_STOPWORDS
    assert "in" in COMMON_STOPWORDS
    assert "for" in COMMON_STOPWORDS

    fields = [
        CatalogField(
            name="subindustry",
            category="CLASSIFICATION",
            description="GICS subindustry",
            data_type="group",
        ),
        CatalogField(
            name="close", category="PRICE_VOLUME", description="Daily closing price"
        ),
        CatalogField(
            name="sales",
            category="FUNDAMENTAL_BASIC",
            description="Gross revenue and sales volume",
        ),
    ]
    catalog = BrainCatalog(
        catalog_version="v1", fields=fields, operators=default_catalog().operators
    )

    # Hypothesis composed almost entirely of stopwords + one signal token "sales"
    packet = _make_packet(
        hypothesis="The study of and in to for with a an is by on that as at from sales",
        mechanism="The dynamics in the market of sales",
        conditioning=[],
    )

    selected = retrieve_semantic_fields(catalog, packet, min_fields=2, max_fields=3)
    assert "sales" in selected


def test_retrieve_semantic_fields_limits_metric_stem_family_duplicates():
    """Requirement 2c: Variants of the exact same metric stem must not crowd out the shortlist."""
    # Create multiple stem variants of accrued_liabilities_total plus diverse alternative metrics
    fields = [
        CatalogField(
            name="subindustry",
            category="CLASSIFICATION",
            description="Subindustry group",
            data_type="group",
        ),
        CatalogField(
            name="accrued_liabilities_total",
            category="FUNDAMENTAL_BASIC",
            description="Accrued liabilities total liabilities",
        ),
        CatalogField(
            name="accrued_liabilities_total_2",
            category="FUNDAMENTAL_BASIC",
            description="Accrued liabilities total 2",
        ),
        CatalogField(
            name="accrued_liabilities_total_a",
            category="FUNDAMENTAL_BASIC",
            description="Accrued liabilities total annual",
        ),
        CatalogField(
            name="accrued_liabilities_total_q",
            category="FUNDAMENTAL_BASIC",
            description="Accrued liabilities total quarterly",
        ),
        CatalogField(
            name="operating_profitability",
            category="FUNDAMENTAL_BASIC",
            description="Operating profitability ratio",
        ),
        CatalogField(
            name="cashflow_op",
            category="FUNDAMENTAL_BASIC",
            description="Operating cash flow",
        ),
        CatalogField(
            name="sales", category="FUNDAMENTAL_BASIC", description="Revenues and sales"
        ),
        CatalogField(
            name="net_income",
            category="FUNDAMENTAL_BASIC",
            description="Reported net income",
        ),
        CatalogField(
            name="ebitda", category="FUNDAMENTAL_BASIC", description="EBITDA margin"
        ),
        CatalogField(
            name="assets",
            category="FUNDAMENTAL_BASIC",
            description="Total assets balance sheet",
        ),
        CatalogField(
            name="debt",
            category="FUNDAMENTAL_BASIC",
            description="Total debt outstanding",
        ),
    ]
    catalog = BrainCatalog(
        catalog_version="v1", fields=fields, operators=default_catalog().operators
    )

    packet = _make_packet(
        hypothesis="Accrued liabilities and operating profitability accruals",
        mechanism="Accrued liabilities total obligations",
        conditioning=["accrued_liabilities_total", "operating_profitability"],
    )

    # Request 8 fields
    selected = retrieve_semantic_fields(catalog, packet, min_fields=5, max_fields=8)

    # Stem check: accrued_liabilities_total variants should NOT take 4 slots
    accrued_variants = [
        f for f in selected if _metric_stem(f) == "accrued_liabilities_total"
    ]
    assert len(accrued_variants) <= 2, (
        f"Expected at most 2 stem variants, got {accrued_variants}"
    )
    # Ensure other diverse metrics were selected into the shortlist
    assert any(
        f in selected
        for f in (
            "operating_profitability",
            "cashflow_op",
            "sales",
            "net_income",
            "assets",
        )
    )


def test_hypothesis_agent_syncs_target_categories_and_keywords_to_packet_and_state() -> (
    None
):
    """Requirement 3: Verify _hypothesis_agent syncs target_categories and target_field_keywords into updated_packet and state."""
    from brain_research.domain.run_state import GraphStateModel
    from brain_research.graph.nodes.hypothesis_nodes import _hypothesis_agent

    formulation = HypothesisFormulation(
        title="Analyst Options Interaction",
        statement="Analyst target price revisions confirmed by implied volatility skew generate alpha.",
        rationale="Institutional flow drives asymmetric options demand ahead of revisions.",
        target_proxies=["target_price", "iv_skew"],
        expected_direction="positive",
        holding_horizon_days=20,
        target_categories=["ANALYST_ESTIMATES", "OPTIONS"],
        target_field_keywords=["target_price", "iv_skew", "recommendation"],
    )
    mock_client = DummyLLMClient(formulation)

    packet = _make_packet(
        hypothesis="Analyst forecast revisions and option implied volatility",
        mechanism="Analyst revisions interact with options skew",
        conditioning=["target_price", "iv_skew"],
    )
    packet = packet.model_copy(
        update={
            "target_categories": ["ANALYST_ESTIMATES", "OPTIONS"],
            "target_field_keywords": ["target_price", "iv_skew", "recommendation"],
        }
    )

    state = GraphStateModel(run_id="run-sync-test", research_packet=packet).to_state()
    out = _hypothesis_agent(state, llm_client=mock_client)

    assert "research_packet" in out
    assert "current_hypothesis" in out
    out_packet = out["research_packet"]
    out_hyp = out["current_hypothesis"]

    assert out_packet.get("target_categories") == ["ANALYST_ESTIMATES", "OPTIONS"]
    assert out_packet.get("target_field_keywords") == [
        "target_price",
        "iv_skew",
        "recommendation",
    ]
    assert out_hyp.get("target_categories") == ["ANALYST_ESTIMATES", "OPTIONS"]
    assert out_hyp.get("target_field_keywords") == [
        "target_price",
        "iv_skew",
        "recommendation",
    ]
