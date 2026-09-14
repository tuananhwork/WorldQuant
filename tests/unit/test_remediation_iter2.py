"""Unit tests for Iteration 2 root cause remediations."""

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.agents.research_agent import ResearchAgent
from brain_research.application.context_compiler import (
    extract_signal_structural_fingerprint,
)
from brain_research.application.pipeline_contracts import (
    FieldIntentMapper,
    IntentMapStatus,
)
from brain_research.config import Settings
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    CanonicalHypothesisCard,
    ExpectedDirection,
)


def test_field_intent_mapper_ratio_proxy_mapping():
    """Verify financial ratio intents map to base catalog fields as approved proxies."""
    cat = default_catalog()
    # Ensure authoritative metadata for test
    for f in cat.fields:
        f.metadata_status = "authoritative"
        f.coverage = 0.95
        f.scope = ["USA"]

    mapper = FieldIntentMapper(cat, mode="enforced")
    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-ratio",
        goal_id="goal-ratio",
        lineage_id="lineage-ratio",
        statement="Ratio test hypothesis",
        economic_mechanism="ratio test",
        expected_direction=ExpectedDirection.POSITIVE,
        holding_horizon_days=20,
        required_intents=["fnd_roe", "roic", "gross_margin", "operating_margin", "sales"],
        target_region="USA",
        target_universe="TOP3000",
        supporting_claim_ids=[],
    )
    result = mapper.map(card)
    assert result.status == IntentMapStatus.SUPPORTED
    bound_intents = [b.intent for b in result.bindings if b.mapping_kind.value != "UNSUPPORTED"]
    assert "fnd_roe" in bound_intents
    assert "roic" in bound_intents
    assert "gross_margin" in bound_intents


def test_ast_topology_fingerprint_novelty_and_diagnostic_wrappers():
    """Verify candidate mutation applies diagnostic wrappers and prioritizes novel AST topology."""
    cat = default_catalog()
    agent = AlphaAgent(generator=None, catalog=cat)

    parent_expr = "zscore(subtract(rank(ts_av_diff(sales,20)),rank(ts_mean(equity,10))))"
    parent_fp = extract_signal_structural_fingerprint(parent_expr)

    # Mutate for LOW_SHARPE failure
    mutated = agent.mutate_expression(
        parent_expr,
        rejection_reasons=["LOW_SHARPE"],
        limit=5,
    )
    assert len(mutated) > 0

    first_fp = extract_signal_structural_fingerprint(mutated[0])
    has_wrapper = any(w in mutated[0] for w in ("group_neutralize", "ts_decay_linear", "group_zscore", "ts_zscore"))
    assert first_fp != parent_fp or has_wrapper


def test_research_agent_cross_run_source_exclusion():
    """Verify ResearchAgent filters out previously used source URIs across runs."""
    settings = Settings()
    agent = ResearchAgent(settings, allowed_hosts={"arxiv.org"})

    source_uris = ["https://arxiv.org/abs/2101.00001", "https://arxiv.org/abs/2101.00002"]
    packet1 = agent.build_packet(
        source_uris,
        hypothesis="Test hypothesis 1",
    )
    assert len(packet1.source_urls) == 2

    # Second call with same source_uris
    source_uris_2 = ["https://arxiv.org/abs/2101.00001", "https://arxiv.org/abs/2101.00003"]
    packet2 = agent.build_packet(
        source_uris_2,
        hypothesis="Test hypothesis 2",
    )
    # The previously seen URI 2101.00001 was excluded, leaving only 2101.00003
    assert len(packet2.source_urls) == 1
    assert "https://arxiv.org/abs/2101.00003" in packet2.source_urls.values()
