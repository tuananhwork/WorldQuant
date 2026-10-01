"""Unit tests for PLAN-52: prompt truncation, de-biasing, and catalog-hypothesis alignment."""

from __future__ import annotations

from datetime import datetime, timezone

from brain_research.application.ast_validator import detect_unconstrained_denominators
from brain_research.application.context_compiler import (
    compress_correlation_feedback,
    compress_research_evidence,
    truncate_at_sentence_boundary,
)
from brain_research.application.generation import AlphaGenerator
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    AlphaCandidate,
    ResearchClaim,
    ResearchPacket,
)
from brain_research.graph.autonomous import _supply_reflection_next_actions

# ============================================================================
# 1. Tests for truncate_at_sentence_boundary
# ============================================================================


def test_truncate_at_sentence_boundary_returns_short_text_as_is() -> None:
    text = "A concise hypothesis statement."
    assert truncate_at_sentence_boundary(text, max_chars=100) == text


def test_truncate_at_sentence_boundary_strips_outer_whitespace() -> None:
    text = "   A concise hypothesis statement.   "
    assert (
        truncate_at_sentence_boundary(text, max_chars=100)
        == "A concise hypothesis statement."
    )


def test_truncate_at_sentence_boundary_prefers_sentence_endings() -> None:
    text = (
        "First complete sentence here. "
        "Second complete sentence continues. "
        "Third sentence that goes beyond the char limit."
    )
    res = truncate_at_sentence_boundary(text, max_chars=75)
    assert res == "First complete sentence here. Second complete sentence continues."
    assert res.endswith(".")


def test_truncate_at_sentence_boundary_no_sentence_boundary_falls_back_to_word_boundary() -> (
    None
):
    text = "This is a long run-on clause without explicit period markers but contains words to truncate"
    res = truncate_at_sentence_boundary(text, max_chars=50, fallback_min_chars=60)
    assert len(res) <= 51
    assert not res.endswith(" ,.")
    assert res.endswith(".")
    assert "truncate" not in res
    words = res.rstrip(".").split()
    assert all(w in text.split() for w in words)


def test_truncate_at_sentence_boundary_cleans_trailing_commas_and_conjunctions() -> (
    None
):
    text = (
        "Macroeconomic asset allocation dynamics show that yield curve steepening and inflation volatility "
        "alter real cash flow discount rates unevenly across equities. When sell-side analysts revise target "
        "prices upward without adjusting for macro yield curve shifts and commodity/gold inflation dynamics, "
        "institutional market participants arbitrage the misalignment."
    )
    cut_pos = text.index("institutional") + 2
    res = truncate_at_sentence_boundary(text, max_chars=cut_pos)
    assert res.endswith(".")
    assert ", in" not in res
    assert not res.endswith(",")
    assert res == (
        "Macroeconomic asset allocation dynamics show that yield curve steepening and inflation volatility "
        "alter real cash flow discount rates unevenly across equities."
    )


def test_truncate_at_sentence_boundary_never_cuts_words_mid_word() -> None:
    text = "This is a sentence that goes on without punctuation and word limit falls right in the middle of a word"
    res = truncate_at_sentence_boundary(text, max_chars=35)
    assert res.endswith(".")
    words = res.rstrip(".").split()
    original_words = text.split()
    assert all(w in original_words for w in words)
    assert "wo" not in words


# ============================================================================
# 2. Tests for compress_research_evidence sentence boundary truncation
# ============================================================================


def test_compress_research_evidence_uses_sentence_boundary_truncation() -> None:
    long_mechanism = (
        "Macroeconomic asset allocation dynamics show that yield curve steepening and inflation volatility "
        "alter real cash flow discount rates unevenly across equities. When sell-side analysts revise target "
        "prices upward without adjusting for macro yield curve shifts and commodity/gold inflation dynamics, "
        "institutional market participants arbitrage the misalignment."
    )
    now = datetime.now(timezone.utc)
    packet = ResearchPacket(
        packet_id="pkt-test-01",
        source_manifest=["source-01"],
        hypothesis="Yield curve sensitivity combined with analyst revisions predicts returns.",
        mechanism=long_mechanism,
        claims=[
            ResearchClaim(
                claim_id="c1",
                source_ids=["source-01"],
                as_of=now,
                leakage_checked=True,
                text=(
                    "Empirical evidence across the 2006 to 2026 period indicates that volatility-controlled "
                    "dynamic asset allocation outperforms standard benchmark fixed-weight portfolios consistently. "
                    "Further statistical tests confirm abnormal returns over multi-month horizons under regime shifts."
                ),
            )
        ],
        created_at=now,
    )
    compressed = compress_research_evidence(packet)
    assert "STRUCTURED RESEARCH INSIGHT:" in compressed
    assert "- Economic Mechanism:" in compressed
    assert ", in" not in compressed
    assert not compressed.endswith(",")


# ============================================================================
# 3. Tests for compress_correlation_feedback de-biasing
# ============================================================================


def test_compress_correlation_feedback_removes_raw_operators_and_pseudo_regex() -> None:
    compound_records = [
        {
            "expression": "group_neutralize(rank((close - open) * volume), subindustry)",
            "correlated_alpha_id": "alpha_101",
            "max_correlation": 0.91,
        },
        {
            "expression": "ts_decay_linear((close - open) * (high - low), 10)",
            "correlated_alpha_id": "alpha_102",
            "max_correlation": 0.87,
        },
    ]
    fb = compress_correlation_feedback(compound_records)

    assert "*(*(*" not in fb
    assert "*(-(" not in fb
    assert "Known High Self-Correlation Directives" in fb
    assert "DECORRELATION DIRECTIVES:" in fb


# ============================================================================
# 4. Tests for generation.py prompt de-biasing & archetypes removal
# ============================================================================


def test_generation_system_prompt_purity() -> None:
    class MockClient:
        current_model_name = "test-model"

        def complete_json(self, *args, **kwargs):
            raise NotImplementedError

    catalog = default_catalog()
    generator = AlphaGenerator(client=MockClient(), catalog=catalog)
    now = datetime.now(timezone.utc)
    packet = ResearchPacket(
        packet_id="pkt-test",
        source_manifest=["source-01"],
        hypothesis="Momentum signals persist across medium horizons.",
        claims=[
            ResearchClaim(
                claim_id="c2",
                source_ids=["source-01"],
                as_of=now,
                leakage_checked=True,
                text="Momentum effect empirical evidence across equity universe.",
            )
        ],
        created_at=now,
    )
    prompt_fields = ["close", "volume", "returns", "subindustry"]
    system_prompt = generator._build_system_prompt(packet, prompt_fields)

    assert "add(field, 0.001)" not in system_prompt
    assert "subtract(1, price-expression)" not in system_prompt
    assert "MANDATORY SAFE DENOMINATOR PROTECTION" in system_prompt

    assert "5 Orthogonal Structural Archetypes" not in system_prompt
    assert "1. Valuation Ratios:" not in system_prompt
    assert "2. Momentum Divergences:" not in system_prompt
    assert "3. Volatility Dispersions:" not in system_prompt
    assert "4. Conditional Regime Triggers:" not in system_prompt
    assert "5. Group Dispersions:" not in system_prompt
    assert "Mathematical Diversity:" in system_prompt


# ============================================================================
# 5. Tests for diagnosis.py detect_unconstrained_denominators
# ============================================================================


def test_detect_unconstrained_denominators_protects_cap_and_assets_in_top_universes() -> (
    None
):
    expr_cap = "group_neutralize(divide(cashflow_op, cap), subindustry)"
    expr_assets = "group_neutralize(divide(ebit, assets), subindustry)"
    expr_mcap = "divide(revenue, market_capitalization)"
    expr_unsafe = "group_neutralize(divide(close, volume), subindustry)"

    for univ in ("TOP500", "TOP1000", "TOP3000"):
        assert detect_unconstrained_denominators(expr_cap, universe=univ) == []
        assert detect_unconstrained_denominators(expr_assets, universe=univ) == []
        assert detect_unconstrained_denominators(expr_mcap, universe=univ) == []
        assert detect_unconstrained_denominators(expr_unsafe, universe=univ) == [
            "volume"
        ]


# ============================================================================
# 6. Tests for autonomous.py hypothesis propagation and reflection next_actions
# ============================================================================


def test_synthesis_reflection_fallback_next_actions_on_empty() -> None:
    from brain_research.application.analysis import SynthesisReflection

    empty_reflection = SynthesisReflection(
        conclusion="The hypothesis is rejected due to turnover and volatility.",
        confidence=0.85,
        evidence_summary="Single experiment failed fitness and sharpe.",
        tags=["analyst_revisions", "turnover"],
        next_actions=[],
    )
    rejection_reasons = ["THRESHOLD_FAILED:fitness", "WQ_CHECK_FAILED:HIGH_TURNOVER"]
    actions = _supply_reflection_next_actions(
        empty_reflection.next_actions, rejection_reasons
    )
    assert len(actions) > 0
    assert any(
        "turnover" in a.lower()
        or "lookback" in a.lower()
        or "normalization" in a.lower()
        for a in actions
    )


def test_hypothesis_propagation_when_generator_adapts_hypothesis() -> None:
    from brain_research.domain.models import ResearchHypothesis
    from brain_research.graph.autonomous import _expression_agent
    from brain_research.graph.state import initial_state

    # Mock generator returning adapted hypothesis
    class MockGenBatchResult:
        candidates = [
            AlphaCandidate(
                candidate_id="cand-01",
                expression="group_neutralize(ts_delta(close, 20), subindustry)",
                fingerprint="fp-01",
            )
        ]
        prompt_version = "v2"
        model_name = "test"
        prompt_hash = "hash"
        rejected_expressions = []
        usage = {}
        selected_prompt_fields = ["close", "subindustry"]
        hypothesis = "Adapted hypothesis matching actual fields and expressions"

    class MockGenerator:
        def generate(self, *args, **kwargs):
            return MockGenBatchResult()

    state = initial_state(run_id="run-test")
    state["current_hypothesis"] = ResearchHypothesis(
        hypothesis_id="hyp-orig",
        statement="Adapted hypothesis matching actual fields and expressions",
    ).model_dump(mode="json")
    from brain_research.domain.models import CanonicalHypothesisCard

    state["hypothesis_card"] = CanonicalHypothesisCard(
        hypothesis_id="hyp-orig",
        lineage_id="lin-orig",
        statement="Adapted hypothesis matching actual fields and expressions",
        economic_mechanism="Test mechanism",
    ).model_dump(mode="json")
    now = datetime.now(timezone.utc)
    state["research_packet"] = ResearchPacket(
        packet_id="pkt-01",
        source_manifest=["src-01"],
        hypothesis="Original hypothesis statement requiring missing macro series",
        claims=[
            ResearchClaim(
                claim_id="c1",
                source_ids=["src-01"],
                as_of=now,
                leakage_checked=True,
                text="Claim text",
            )
        ],
        created_at=now,
    ).model_dump(mode="json")

    agent_node = _expression_agent(generator=MockGenerator(), alpha_agent=None)
    out_state = agent_node(state)

    # Both current_hypothesis and research_packet should receive the adapted hypothesis
    assert (
        out_state["current_hypothesis"]["statement"]
        == "Adapted hypothesis matching actual fields and expressions"
    )
    assert (
        out_state["research_packet"]["hypothesis"]
        == "Adapted hypothesis matching actual fields and expressions"
    )


# ============================================================================
# 7. Tests for _metric_stem and Time-Window Horizon Deduplication (AC-1, AC-2, AC-3)
# ============================================================================


def test_metric_stem_comprehensive_lookback_and_vendor_suffixes() -> None:
    from brain_research.application.context_compiler import _metric_stem

    # Lookback horizon windows must map to canonical base stems
    assert _metric_stem("unsystematic_risk_last_30_days") == "unsystematic_risk"
    assert _metric_stem("unsystematic_risk_last_60_days") == "unsystematic_risk"
    assert _metric_stem("unsystematic_risk_last_90_days") == "unsystematic_risk"
    assert _metric_stem("unsystematic_risk_last_360_days") == "unsystematic_risk"

    assert _metric_stem("systematic_risk_last_30_days") == "systematic_risk"
    assert _metric_stem("systematic_risk_last_60_days") == "systematic_risk"
    assert _metric_stem("systematic_risk_last_90_days") == "systematic_risk"
    assert _metric_stem("systematic_risk_last_360_days") == "systematic_risk"

    # Intraday / statistic / excursion suffixes
    assert _metric_stem("low_price_deviation_std_1555") == "low_price_deviation"
    assert _metric_stem("high_price_excursion_stddev_pre") == "high_price"
    assert _metric_stem("call_breakeven_10") == "call_breakeven"
    assert _metric_stem("pcr_vol_10") == "pcr"


def test_semantic_fields_deduplicate_risk_lookback_windows() -> None:
    from brain_research.application.context_compiler import retrieve_semantic_fields
    from brain_research.domain.alpha import BrainCatalog, CatalogField

    # Create catalog containing 8 risk window variants and price/volume fields
    fields = [
        CatalogField(
            name="unsystematic_risk_last_30_days",
            category="MODEL",
            description="Idiosyncratic risk 30d",
        ),
        CatalogField(
            name="unsystematic_risk_last_60_days",
            category="MODEL",
            description="Idiosyncratic risk 60d",
        ),
        CatalogField(
            name="unsystematic_risk_last_90_days",
            category="MODEL",
            description="Idiosyncratic risk 90d",
        ),
        CatalogField(
            name="unsystematic_risk_last_360_days",
            category="MODEL",
            description="Idiosyncratic risk 360d",
        ),
        CatalogField(
            name="systematic_risk_last_30_days",
            category="MODEL",
            description="Systematic risk 30d",
        ),
        CatalogField(
            name="systematic_risk_last_60_days",
            category="MODEL",
            description="Systematic risk 60d",
        ),
        CatalogField(
            name="systematic_risk_last_90_days",
            category="MODEL",
            description="Systematic risk 90d",
        ),
        CatalogField(
            name="systematic_risk_last_360_days",
            category="MODEL",
            description="Systematic risk 360d",
        ),
        CatalogField(
            name="mean_equity_sentiment_score",
            category="NEWS",
            description="Average sentiment score",
        ),
        CatalogField(
            name="mean_event_sentiment_score",
            category="NEWS",
            description="Average event sentiment score",
        ),
        CatalogField(
            name="mean_entity_relevance_score",
            category="NEWS",
            description="Average relevance score",
        ),
        CatalogField(
            name="vwap",
            category="PRICE_VOLUME",
            description="Volume weighted average price",
        ),
        CatalogField(
            name="returns", category="PRICE_VOLUME", description="Daily returns"
        ),
        CatalogField(
            name="volume", category="PRICE_VOLUME", description="Daily trade volume"
        ),
        CatalogField(
            name="subindustry",
            category="GROUP",
            description="Subindustry classification",
            data_type="group",
        ),
        CatalogField(
            name="sector",
            category="GROUP",
            description="Sector classification",
            data_type="group",
        ),
    ]
    from brain_research.domain.alpha import CatalogOperator

    catalog = BrainCatalog(
        catalog_version="test-risk-dedup",
        fields=fields,
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )

    now = datetime.now(timezone.utc)
    packet = ResearchPacket(
        packet_id="pkt-risk-test",
        source_manifest=["src-1"],
        hypothesis="News sentiment orthogonal to systematic risk combined with abnormal volume predicts returns.",
        target_categories=["NEWS", "MODEL", "PRICE_VOLUME"],
        target_field_keywords=["sentiment", "risk", "volume", "relevance"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                source_ids=["src-1"],
                as_of=now,
                leakage_checked=True,
                text="Sentiment orthogonal to risk predicts returns.",
            )
        ],
        created_at=now,
    )

    selected = retrieve_semantic_fields(
        catalog,
        packet=packet,
        min_fields=5,
        max_fields=15,
        target_keywords=["sentiment", "risk", "volume"],
        target_categories=["NEWS", "MODEL", "PRICE_VOLUME"],
    )

    # AC-2: Total risk fields in prompt must not exceed 2 (1 systematic, 1 unsystematic)
    risk_fields = [f for f in selected if "risk" in f]
    assert len(risk_fields) <= 2, f"Expected <= 2 risk fields but got {risk_fields}"

    # AC-3: Essential price/volume and group fields must be preserved
    assert any(f in selected for f in ["vwap", "returns", "volume"])
    assert any(f in selected for f in ["subindustry", "sector"])
    assert "mean_equity_sentiment_score" in selected


def test_metric_stem_scalable_vendor_prefix_stripping() -> None:
    from brain_research.application.context_compiler import _metric_stem

    # 5 variants of EPS High across vendors, frequencies, and detail tiers must all map to 'eps'
    assert _metric_stem("anl4_afv4_eps_high") == "eps"
    assert _metric_stem("anl4_fs_detail_estimates_basic_af_v4_nd_eps_high") == "eps"
    assert (
        _metric_stem("anl4_fs_detail_estimates_basic_qf_delay1_v4_nd_eps_high") == "eps"
    )
    assert _metric_stem("anl4_fs_detail_estimates_basic_qf_v4_nd_eps_high") == "eps"
    assert _metric_stem("anl4_qfv4_eps_high") == "eps"

    # Multi-vendor normalization (Fundamental, News, Price Volume)
    assert (
        _metric_stem("fn_comp_options_out_intrinsic_value_a")
        == "options_out_intrinsic_value"
    )
    assert (
        _metric_stem("fn_entity_common_stock_shares_out_a") == "common_stock_shares_out"
    )
    assert _metric_stem("nws18_qep_sentiment_score") == "sentiment"
    assert _metric_stem("pv13_revere_index_cap") == "revere_index_cap"


def test_semantic_fields_concept_deduplication_eps_high() -> None:
    from brain_research.application.context_compiler import retrieve_semantic_fields
    from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator

    # Catalog contains 5 variants of EPS High + other distinct concepts
    fields = [
        CatalogField(
            name="anl4_afv4_eps_high",
            category="ANALYST",
            description="EPS Highest estimate",
        ),
        CatalogField(
            name="anl4_fs_detail_estimates_basic_af_v4_nd_eps_high",
            category="ANALYST",
            description="EPS Basic Highest estimate",
        ),
        CatalogField(
            name="anl4_fs_detail_estimates_basic_qf_delay1_v4_nd_eps_high",
            category="ANALYST",
            description="EPS Quarterly Delayed Highest estimate",
        ),
        CatalogField(
            name="anl4_fs_detail_estimates_basic_qf_v4_nd_eps_high",
            category="ANALYST",
            description="EPS Quarterly Basic Highest estimate",
        ),
        CatalogField(
            name="anl4_qfv4_eps_high",
            category="ANALYST",
            description="EPS Quarterly Highest estimate",
        ),
        CatalogField(
            name="est_eps",
            category="ANALYST",
            description="Mean consensus EPS estimate",
        ),
        CatalogField(
            name="sales", category="FUNDAMENTAL", description="Annual total revenue"
        ),
        CatalogField(
            name="operating_income",
            category="FUNDAMENTAL",
            description="Operating income",
        ),
        CatalogField(
            name="vwap",
            category="PRICE_VOLUME",
            description="Volume weighted average price",
        ),
        CatalogField(
            name="returns", category="PRICE_VOLUME", description="Daily returns"
        ),
        CatalogField(
            name="subindustry",
            category="GROUP",
            description="Subindustry grouping",
            data_type="group",
        ),
    ]
    catalog = BrainCatalog(
        catalog_version="test-eps-dedup",
        fields=fields,
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )

    now = datetime.now(timezone.utc)
    packet = ResearchPacket(
        packet_id="pkt-eps-test",
        source_manifest=["src-1"],
        hypothesis="Analyst forecast dispersion around EPS predicts return reversal.",
        target_categories=["ANALYST", "FUNDAMENTAL", "PRICE_VOLUME"],
        target_field_keywords=["eps", "sales", "operating_income"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                source_ids=["src-1"],
                as_of=now,
                leakage_checked=True,
                text="EPS estimate dispersion anomaly.",
            )
        ],
        created_at=now,
    )

    selected = retrieve_semantic_fields(
        catalog,
        packet=packet,
        min_fields=5,
        max_fields=15,
        target_keywords=["eps", "sales", "operating_income"],
        target_categories=["ANALYST", "FUNDAMENTAL", "PRICE_VOLUME"],
    )

    # Only 1 variant of the EPS High metric family should be chosen
    eps_high_variants = [f for f in selected if "eps_high" in f]
    assert len(eps_high_variants) <= 1, (
        f"Expected at most 1 EPS High variant but got: {eps_high_variants}"
    )

    # Other distinct concepts must have room in the prompt
    assert "subindustry" in selected
    assert any(f in selected for f in ["vwap", "returns"])
