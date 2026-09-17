"""Unit tests for the 7 audit findings fixed from docs/reports/audit_prompt_context_run_1d21cef0.md."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.application.generation import _catalog_fallback_expressions
from brain_research.application.hypothesis_planning import _UNSUPPORTED_INTENT_MARKERS
from brain_research.application.pipeline_contracts import FieldIntentMapper
from brain_research.domain.alpha import BrainCatalog, CatalogField, default_catalog
from brain_research.domain.catalog_data import BRAIN_OPERATORS_CATALOG
from brain_research.domain.models import (
    CanonicalHypothesisCard,
    EvidenceQuality,
    ExpectedDirection,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.graph.nodes.hypothesis_contract import _scope_hypothesis_to_run
from brain_research.graph.nodes.hypothesis_formulation import _catalog_backed_intents


def _make_dummy_claim() -> ResearchClaim:
    return ResearchClaim(
        claim_id="claim-1",
        text="Dummy research claim text",
        source_ids=["source-1"],
        source_tier="academic-paper",
        as_of=datetime.now(timezone.utc),
        published_at=datetime.now(timezone.utc),
        leakage_checked=True,
        leakage_reasons=[],
        evidence_quality=EvidenceQuality.CITED,
        locators=["char:0-100"],
        content_hash="a" * 64,
    )


def test_finding_1_field_intent_mapper_filters_event_fields():
    default_cat = default_catalog()
    catalog = BrainCatalog(
        catalog_version="1.0.0",
        fields=[
            CatalogField(
                name="news_pe_ratio",
                field_name="news_pe_ratio",
                category="NEWS",
                data_type="matrix",
                is_event=True,
                is_licensed=True,
            ),
            CatalogField(
                name="pe_ratio",
                field_name="pe_ratio",
                category="FINANCIAL_RATIOS",
                data_type="matrix",
                is_event=False,
                is_licensed=True,
            ),
        ],
        operators=default_cat.operators,
    )
    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-1",
        goal_id="goal-1",
        lineage_id="lineage-1",
        statement="Test statement",
        economic_mechanism="Test mechanism",
        expected_direction=ExpectedDirection.POSITIVE,
        holding_horizon_days=20,
        required_intents=["pe_ratio"],
        target_region="USA",
        target_universe="TOP3000",
    )
    mapper = FieldIntentMapper(catalog, mode="enforced")
    intent_map = mapper.map(card, regular_only=True)
    for binding in intent_map.bindings:
        if binding.selected_fields:
            for field_name in binding.selected_fields:
                assert field_name != "news_pe_ratio", "is_event: True field should be filtered in regular_only mode"


def test_finding_2_catalog_backed_intents_boundaries():
    cat = default_catalog()
    intents = _catalog_backed_intents(cat, ["iv_skew", "borrow_fee", "pe_ratio"])
    assert "pe_ratio" in intents or len(intents) > 0
    assert "iv_skew" not in intents, "unsupported intent iv_skew should be excluded from catalog backed intents"
    assert "borrow_fee" not in intents, "unsupported intent borrow_fee should be excluded from catalog backed intents"


def test_finding_3_group_mean_signature_in_catalog_data():
    group_mean_op = next((op for op in BRAIN_OPERATORS_CATALOG if op["name"] == "group_mean"), None)
    assert group_mean_op is not None, "group_mean operator must be present in catalog data"
    assert group_mean_op["min_args"] == 3
    assert group_mean_op["max_args"] == 3


def test_finding_4_research_packet_conditioning_sanitization():
    assert "borrow_fee" in _UNSUPPORTED_INTENT_MARKERS
    assert "short_interest" in _UNSUPPORTED_INTENT_MARKERS

    packet = ResearchPacket(
        packet_id="pkt-123",
        source_manifest=["a" * 64],
        claims=[_make_dummy_claim()],
        hypothesis="Test packet",
        created_at=datetime.now(timezone.utc),
        conditioning=["pe_ratio", "borrow_fee", "short_interest", "adv20"],
    )
    assert "borrow_fee" not in packet.conditioning
    assert "short_interest" not in packet.conditioning
    assert "pe_ratio" in packet.conditioning
    assert "adv20" in packet.conditioning


def test_finding_5_hypotheses_retain_valid_packet_id():
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-orphan",
        packet_id=None,
        statement="Test hypothesis statement",
    )
    scoped = _scope_hypothesis_to_run(
        hyp,
        run_id="run-1",
        iteration_id="iter-1",
        packet_id="pkt-valid-123",
    )
    assert scoped.packet_id == "pkt-valid-123"


def test_finding_6_fallback_candidates_structure():
    default_cat = default_catalog()
    catalog = BrainCatalog(
        catalog_version="1.0.0",
        fields=[
            CatalogField(name=f"f{i}", field_name=f"f{i}", category="FINANCIAL", data_type="matrix", is_event=False, is_licensed=True)
            for i in range(1, 9)
        ] + [CatalogField(name="subindustry", field_name="subindustry", category="GROUP", data_type="group", is_event=False, is_licensed=True)],
        operators=default_cat.operators,
    )
    fallbacks = _catalog_fallback_expressions(
        catalog,
        limit=5,
        required_fields=[f"f{i}" for i in range(1, 9)],
    )
    for expr in fallbacks:
        assert expr.count("subtract(") <= 2, f"Fallback expression {expr} contains too many nested subtractions"


def test_finding_7_concentrated_weight_field_subset_expansion():
    from brain_research.agents.alpha_agent import AlphaAgent
    from brain_research.domain.models import AlphaCandidate

    cat = default_catalog()
    agent = AlphaAgent(generator=MagicMock(), catalog=cat)
    candidate = AlphaCandidate(
        candidate_id="cand-1",
        expression="group_neutralize(ts_zscore(close, 10), subindustry)",
        hypothesis_id="hyp-1",
        fingerprint="fp123" * 5,
    )
    scorecard = {
        "longCount": 4,
        "shortCount": 4,
        "checks": [{"name": "CONCENTRATED_WEIGHT", "result": "FAIL"}],
    }
    mutations = agent.mutate(
        candidate,
        metrics=scorecard,
        rejection_reasons=["CONCENTRATED_WEIGHT"],
    )
    assert len(mutations) > 0
    assert any("adv20" in m.expression or "volume" in m.expression or "sector" in m.expression or "group_neutralize" in m.expression for m in mutations)
