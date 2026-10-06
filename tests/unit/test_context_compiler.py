"""Unit tests for the Alpha Generation Context Compiler.

Validates:
1. Evidence Compression (structured mechanism -> empirical claim -> alpha implication, no raw crawl noise).
2. Semantic Field Retrieval (Top-K 10-25, unknown field exclusion, group preservation).
3. Operator Contract Context (compact signatures, arity metadata).
4. Self-Correlation Compression (structural fingerprints, negative factor patterns, deduplication).
5. Prompt Integrity (no empty/dangling section headings, deduplicated directives).
6. Objective Hierarchy (fidelity -> validity -> decorrelation -> diversity).
7. Dynamic Exploration Guidance (strictly derived from active catalog/context).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock

from brain_research.application.context_compiler import (
    bound_excluded_expressions,
    build_dynamic_exploration_guidance,
    build_objective_hierarchy,
    clean_evidence_text,
    compile_operator_contracts,
    compress_correlation_feedback,
    compress_research_evidence,
    curate_thematic_datafields_with_llm,
    extract_signal_structural_fingerprint,
    retrieve_candidate_field_pool,
    retrieve_semantic_fields,
    summarize_expression_semantic_motif,
)
from brain_research.application.generation import AlphaGenerator
from brain_research.domain.alpha import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
    default_catalog,
)
from brain_research.domain.models import (
    CorrelationFeedback,
    CorrelationRecord,
    ExpectedDirection,
    Horizon,
    HorizonUnit,
    ResearchClaim,
    ResearchPacket,
)


def _sample_packet(
    hypothesis: str = "Operating cash flow accrual anomaly",
    claims_text: list[str] | None = None,
    mechanism: str | None = None,
) -> ResearchPacket:
    default_claim = (
        "<html><head><title>Research Home</title></head><body>"
        "<nav>Skip to main content. Sign in. Subscribe to newsletter.</nav>"
        "<h1>Findings</h1>"
        "<p>Firms with high operating cash flow relative to reported net income exhibit persistent abnormal returns over quarterly horizons.</p>"
        "<footer>Source available: https://arxiv.org/abs/example. All rights reserved. Cookie policy.</footer></body></html>"
    )
    texts = claims_text or [default_claim]
    claims = [
        ResearchClaim(
            claim_id=f"claim-{i}",
            text=t,
            source_ids=[f"src-{i}"],
            as_of=datetime.now(timezone.utc),
            leakage_checked=True,
        )
        for i, t in enumerate(texts)
    ]
    return ResearchPacket(
        packet_id="pkt-context-test",
        source_manifest=["manifest-1"],
        claims=claims,
        hypothesis=hypothesis,
        mechanism=mechanism
        or "Accrual mispricing due to retail earnings fixation and delayed institutional response.",
        expected_direction=ExpectedDirection.POSITIVE,
        horizon=Horizon(value=20, unit=HorizonUnit.DAYS),
        created_at=datetime.now(timezone.utc),
    )


def test_evidence_compression_eliminates_crawl_and_formats_structured_insight() -> None:
    """Requirement 1: Evidence is compressed to mechanism -> empirical claim -> alpha implication without crawl noise."""
    packet = _sample_packet()
    compressed = compress_research_evidence(packet)

    assert "STRUCTURED RESEARCH INSIGHT:" in compressed
    assert "- Economic Mechanism:" in compressed
    assert "Accrual mispricing due to retail earnings fixation" in compressed
    assert "- Empirical Claim:" in compressed
    assert "persistent abnormal returns over quarterly horizons" in compressed
    assert "- Alpha Implication:" in compressed
    assert "Direction=POSITIVE" in compressed
    assert "Horizon=20 days" in compressed

    # Verify complete elimination of raw HTML and homepage noise
    assert "<html>" not in compressed
    assert "<nav>" not in compressed
    assert "<footer>" not in compressed
    assert "Skip to main content" not in compressed
    assert "Cookie policy" not in compressed
    assert "Source available:" not in compressed
    assert "All rights reserved" not in compressed


def test_clean_evidence_text_removes_boilerplate() -> None:
    """Requirement 1: clean_evidence_text filters common webpage boilerplate."""
    noisy = (
        "Source available: https://example.com/research. "
        "Skip to main content. "
        "Real research empirical finding: momentum persists across 20-day horizons. "
        "Subscribe to newsletter. All rights reserved. Terms of service."
    )
    cleaned = clean_evidence_text(noisy)
    assert "momentum persists across 20-day horizons" in cleaned
    assert "Source available:" not in cleaned
    assert "Skip to main content" not in cleaned
    assert "Subscribe to newsletter" not in cleaned
    assert "All rights reserved" not in cleaned


def test_semantic_field_retrieval_bounded_and_excludes_unknown() -> None:
    """Requirement 2: Semantic retrieval selects Top-K (10-25), downranks unknown fields, preserves group fields."""
    cat = default_catalog()
    packet = _sample_packet(hypothesis="Cash flow and earnings quality accrual metrics")

    selected = retrieve_semantic_fields(cat, packet, min_fields=10, max_fields=20)
    assert 10 <= len(selected) <= 25
    assert len(selected) == len(set(selected))

    # Core relevant fields should be present
    assert any(
        f in selected
        for f in ("cashflow_op", "net_income", "ebitda", "assets", "sales")
    )

    # Group classification fields must be preserved for valid group operators
    by_name = {f.name: f for f in cat.fields}
    assert any(
        by_name[f].category == "CLASSIFICATION"
        or getattr(by_name[f], "data_type", "") == "group"
        or f in {"subindustry", "sector", "industry"}
        for f in selected
    )

    # Add unknown fields to catalog and verify they are NOT injected when irrelevant
    custom_fields = list(cat.fields) + [
        CatalogField(
            name="irrelevant_unknown_1", category="unknown", description="unknown"
        ),
        CatalogField(
            name="irrelevant_unknown_2", category="unknown", description="unknown"
        ),
    ]
    extended_cat = BrainCatalog(
        catalog_version="ext", fields=custom_fields, operators=cat.operators
    )
    selected_ext = retrieve_semantic_fields(
        extended_cat, packet, min_fields=10, max_fields=20
    )
    assert "irrelevant_unknown_1" not in selected_ext
    assert "irrelevant_unknown_2" not in selected_ext


def test_operator_contract_context_includes_signatures_and_arities() -> None:
    """Requirement 3: Operator contracts provide compact signature and arity metadata by category."""
    cat = default_catalog()
    rendered = compile_operator_contracts(
        cat, ["ts_rank", "group_rank", "if_else", "add"]
    )

    assert "Allowed operators by Category:" in rendered
    assert "- Time Series:" in rendered
    assert "ts_rank(x, d)" in rendered
    assert "- Cross Sectional:" in rendered or "- Group:" in rendered
    assert "group_rank(x, group)" in rendered
    assert "- Logical:" in rendered
    assert "if_else(condition, true_expr, false_expr)" in rendered
    assert "- Math:" in rendered
    assert "add(x, y)" in rendered


def test_correlation_compression_structural_fingerprints_and_no_dangling() -> None:
    """Requirements 4 & 5: Compress correlation into structural fingerprints without dangling sections."""
    # 1. With correlated expressions
    rec = CorrelationRecord(target_alpha_id="P_corr_01", correlation=0.88)
    feedback = CorrelationFeedback(
        alpha_id="alpha_test",
        failed_check="SELF_CORRELATION",
        max_correlation=0.88,
        correlated_records=[rec],
        detected_toxic_denominators=["cap"],
    )
    fb_obj = compress_correlation_feedback(feedback)
    assert "Saturated denominator tokens to avoid: cap" in fb_obj

    # Depth < 3 primitive wrapper is protected from negative skeleton bans
    primitive_records = [
        {
            "expression": "group_neutralize(ts_decay_linear(close, 10), subindustry)",
            "correlated_alpha_id": "alpha_1",
            "max_correlation": 0.90,
        },
    ]
    fb_prim = compress_correlation_feedback(primitive_records)
    assert "Known High Self-Correlation Directives" in fb_prim
    assert "group_neutralize(ts_decay_linear(...))" in fb_prim
    assert "Decorrelate factor interactions" in fb_prim

    # Depth >= 3 compound pattern is included in decorrelation directives
    compound_records = [
        {
            "expression": "group_neutralize(rank(ts_decay_linear(close, 10)), subindustry)",
            "correlated_alpha_id": "alpha_1",
            "max_correlation": 0.90,
        },
    ]
    fb = compress_correlation_feedback(compound_records)
    assert "Known High Self-Correlation Directives" in fb
    assert "Saturated Pattern:" in fb
    assert "group_neutralize(rank(ts_decay_linear(...)))" in fb
    assert "DECORRELATION DIRECTIVES:" in fb
    assert (
        "Decorrelate factor interactions and explore orthogonal structural topologies"
        in fb
    )

    # 2. When empty, guarantee NO dangling header
    assert compress_correlation_feedback(None) == ""
    assert compress_correlation_feedback([]) == ""
    assert compress_correlation_feedback({}) == ""


def test_objective_hierarchy_prioritizes_fidelity_over_diversity() -> None:
    """Requirement 6: Objective hierarchy explicitly prioritizes hypothesis fidelity -> valid FASTEXPR -> decorrelation -> diversity."""
    hierarchy = build_objective_hierarchy()
    assert "OBJECTIVE HIERARCHY (Strict Priority Order):" in hierarchy
    assert "1. HYPOTHESIS FIDELITY" in hierarchy
    assert "2. FASTEXPR VALIDITY" in hierarchy
    assert "3. DECORRELATION" in hierarchy
    assert "4. DIVERSITY" in hierarchy

    # Fidelity comes before diversity
    idx_fid = hierarchy.index("1. HYPOTHESIS FIDELITY")
    idx_val = hierarchy.index("2. FASTEXPR VALIDITY")
    idx_decorr = hierarchy.index("3. DECORRELATION")
    idx_div = hierarchy.index("4. DIVERSITY")
    assert idx_fid < idx_val < idx_decorr < idx_div
    assert "WITHOUT deviating from the core economic mechanism" in hierarchy


def test_dynamic_exploration_guidance_strict_to_catalog() -> None:
    """Requirement 7: Dynamic exploration guidance adapts strictly to catalog categories."""
    # Catalog with only Fundamental and Price/Volume
    pure_price_fund_cat = BrainCatalog(
        catalog_version="pure",
        fields=[
            CatalogField(name="close", category="PRICE_VOLUME"),
            CatalogField(name="sales", category="FUNDAMENTAL_BASIC"),
        ],
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )
    guidance_pure = build_dynamic_exploration_guidance(
        pure_price_fund_cat, ["close", "sales"]
    )
    assert "OPTIONS" not in guidance_pure
    assert "NEWS_SENTIMENT" not in guidance_pure
    assert "ANALYST_ESTIMATES" not in guidance_pure
    assert "MICROSTRUCTURE_SHORT" not in guidance_pure

    # Catalog with custom category
    custom_cat = BrainCatalog(
        catalog_version="custom",
        fields=[
            CatalogField(name="supply_chain_lead_time", category="SUPPLY_CHAIN"),
            CatalogField(name="close", category="PRICE_VOLUME"),
        ],
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )
    guidance_custom = build_dynamic_exploration_guidance(
        custom_cat, ["supply_chain_lead_time", "close"]
    )
    assert "SUPPLY_CHAIN" in guidance_custom
    assert "OPTIONS" not in guidance_custom


def test_alpha_generator_full_context_compiler_integration() -> None:
    """Acceptance Criteria: Generation prompt has no raw crawl, no duplicated correlation directives, and valid schema."""
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.current_model_name = "gpt-4o"
    mock_client.last_usage = {"prompt_tokens": 100.0, "completion_tokens": 50.0}

    captured_prompts: dict[str, str] = {}

    def mock_complete_json(*args: Any, **kwargs: Any) -> Any:
        captured_prompts["system"] = str(kwargs.get("system", ""))
        captured_prompts["user"] = str(kwargs.get("user", ""))
        model_cls: type = kwargs.get("response_model")  # type: ignore[assignment]
        return model_cls(
            hypothesis="Accrual anomaly with persistent drift",
            expressions=["group_rank(divide(cashflow_op, assets), subindustry)"],
        )

    mock_client.complete_json = mock_complete_json
    generator = AlphaGenerator(client=mock_client, catalog=catalog)

    corr_data = [
        {
            "expression": "group_neutralize(ts_decay_linear(close, 5), subindustry)",
            "correlated_alpha_id": "alpha_101",
            "max_correlation": 0.92,
        }
    ]
    packet = _sample_packet()

    res = generator.generate(packet, known_correlations=corr_data)

    system_prompt = captured_prompts["system"]
    user_prompt = captured_prompts["user"]

    # 1. Evidence is compressed, zero raw crawl HTML
    assert "STRUCTURED RESEARCH INSIGHT:" in user_prompt
    assert "<html>" not in user_prompt
    assert "Skip to main content" not in user_prompt
    assert "Cookie policy" not in user_prompt

    # 2. Objective hierarchy in system prompt
    assert "OBJECTIVE HIERARCHY (Strict Priority Order):" in system_prompt
    assert "1. HYPOTHESIS FIDELITY" in system_prompt

    # 3. Correlation deduplication: NOT in system prompt, present once in user prompt
    assert "Known High Self-Correlation Directives" not in system_prompt
    assert "Known High Self-Correlation Directives" in user_prompt
    assert "Saturated Pattern:" in user_prompt

    # 4. No empty or dangling sections
    assert "DECORRELATION DIRECTIVE:\n\n" not in user_prompt
    assert not user_prompt.endswith("DECORRELATION DIRECTIVE:")

    # 5. Output validity
    assert len(res.candidates) >= 1
    assert res.candidates[0].expression in (
        "group_rank(divide(cashflow_op,assets),subindustry)",
        "group_rank(divide(cashflow_op,max(abs(assets),0.0001)),subindustry)",
        "group_rank(divide(cashflow_op,add(abs(assets),0.0001)),subindustry)",
    )


def test_subindustry_prioritized_over_country_exchange() -> None:
    """Requirement 1: Equity grouping hierarchy subindustry > industry > sector > country > exchange."""
    cat = default_catalog()
    # Hypothesis does NOT mention any group field (no 'subindustry', 'sector', etc.)
    packet = _sample_packet(hypothesis="General cross-sectional valuation divergence")

    selected = retrieve_semantic_fields(cat, packet, min_fields=10, max_fields=20)
    by_name = {f.name: f for f in cat.fields}

    classification_selected = [
        f
        for f in selected
        if by_name[f].category == "CLASSIFICATION"
        or f in {"subindustry", "industry", "sector", "country", "exchange"}
    ]
    # subindustry must be prioritized first
    assert "subindustry" in classification_selected
    assert "country" not in classification_selected
    assert "exchange" not in classification_selected

    # Fallback case: Catalog with ONLY country and exchange (no subindustry/industry/sector)
    geo_only_fields = [
        CatalogField(name="close", category="PRICE_VOLUME"),
        CatalogField(name="sales", category="FUNDAMENTAL_BASIC"),
        CatalogField(name="country", category="CLASSIFICATION"),
        CatalogField(name="exchange", category="CLASSIFICATION"),
    ] + [CatalogField(name=f"price_{i}", category="PRICE_VOLUME") for i in range(10)]
    geo_cat = BrainCatalog(
        catalog_version="geo-only",
        fields=geo_only_fields,
        operators=[CatalogOperator(name="group_rank", min_args=2, max_args=2)],
    )
    selected_geo = retrieve_semantic_fields(
        geo_cat, packet, min_fields=5, max_fields=10
    )
    assert "country" in selected_geo
    assert "exchange" in selected_geo


def test_evidence_provenance_unspecified_and_conflicting_handling() -> None:
    """Requirement 2: Unspecified when direction/horizon is None, no crawl artifacts as claims, multi-sentence preservation."""
    # 1. Packet with None direction and None horizon
    p_none = ResearchPacket(
        packet_id="pkt-none",
        source_manifest=["m1"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                text="Stock returns display momentum.",
                source_ids=["s1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Momentum",
        expected_direction=None,
        horizon=None,
        created_at=datetime.now(timezone.utc),
    )
    res_none = compress_research_evidence(p_none)
    assert "Direction=Unspecified" in res_none
    assert "Horizon=Unspecified" in res_none
    assert "LONG_SHORT" not in res_none
    assert "10-40 trading days" not in res_none

    # 2. Packet with 404 / error artifact claims
    p_artifact = ResearchPacket(
        packet_id="pkt-artifact",
        source_manifest=["m1"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                text="<html><head><title>404 Not Found</title></head><body>404 Not Found. Page not found. Access denied.</body></html>",
                source_ids=["s1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Failed fetch",
        created_at=datetime.now(timezone.utc),
    )
    res_artifact = compress_research_evidence(p_artifact)
    assert "Empirical Claim: Insufficient evidence." in res_artifact
    assert "404 Not Found" not in res_artifact

    # 3. Packet with conflicting claims from different studies
    p_conflict = ResearchPacket(
        packet_id="pkt-conflict",
        source_manifest=["m1"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                text="Study Alpha finds high momentum stocks crash unpredictably. Study Beta finds momentum delivers persistent positive alpha.",
                source_ids=["s1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Momentum conflict",
        created_at=datetime.now(timezone.utc),
    )
    res_conflict = compress_research_evidence(p_conflict)
    # Both studies must be preserved, not truncated after sentence 1
    assert "Study Alpha finds" in res_conflict
    assert "Study Beta finds" in res_conflict


def test_trade_when_correlation_fingerprint_payload_discrimination() -> None:
    """Requirement 3: trade_when fingerprint targets signal payload (arg 2), eliminating false positives."""
    e1 = "trade_when(greater(volume, adv20), group_rank(divide(cashflow_op, assets), subindustry), -1)"
    e2_diff_trigger = "trade_when(less(open, close), group_rank(divide(cashflow_op, assets), subindustry), -1)"
    e3_diff_signal = "trade_when(greater(volume, adv20), ts_rank(returns, 20), -1)"

    fp1 = extract_signal_structural_fingerprint(e1)
    fp2 = extract_signal_structural_fingerprint(e2_diff_trigger)
    fp3 = extract_signal_structural_fingerprint(e3_diff_signal)

    # a) Same signal payload with different trigger -> must match
    assert fp1 == fp2
    assert "trade_when(signal: group_rank(divide(...)))" == fp1

    # b) Different signal payload with same trigger -> must NOT match (no false positive)
    assert fp1 != fp3
    assert "trade_when(signal: ts_rank(...))" == fp3

    # c) Verify correlation feedback formatting has no double dash
    corr_record = [
        {
            "expression": e1,
            "correlated_alpha_id": "alpha_target",
            "max_correlation": 0.89,
        }
    ]
    fb = compress_correlation_feedback(corr_record)
    assert "- Saturated Pattern:" in fb
    assert "trade_when(signal: group_rank(divide(...)))" in fb
    assert (
        "Decorrelate factor interactions and explore orthogonal structural topologies distinct from the saturated patterns: trade_when(signal: group_rank(divide(...)))."
        in fb
    )


def test_clean_evidence_no_midword_truncation() -> None:
    """Verify evidence text does not truncate words mid-word."""
    long_sentence = (
        "Economic Rationale: Institutional investors possessing informed negative outlooks "
        "or tail-risk hedging demands disproportionately trade out-of-the-money put options "
        "when spot equity is expensive."
    )
    packet = _sample_packet(claims_text=[long_sentence])
    compressed = compress_research_evidence(packet)
    assert (
        "spot equit\n" not in compressed
        and "spot equit " not in compressed
        and not compressed.endswith("spot equit")
    )
    assert (
        "spot equity" in compressed
        or "expensive." in compressed
        or "out-of-the-money" in compressed
    )
    for line in compressed.split("\n"):
        if line.startswith("- Empirical Claim:"):
            claim_body = line.replace("- Empirical Claim:", "").strip()
            assert claim_body.endswith((".", "!", "?"))
            assert not claim_body.endswith(" equit")


def test_summarize_expression_semantic_motif() -> None:
    """Verifies qualitative expression semantic motif summarization."""
    assert summarize_expression_semantic_motif("") == "Empty or invalid expression"
    m1 = summarize_expression_semantic_motif("ts_mean(close, 20)")
    assert "field 'close'" in m1
    m2 = summarize_expression_semantic_motif("divide(volume, adv20)")
    assert "Multi-field motif" in m2
    assert "volume" in m2 and "adv20" in m2


def test_bound_excluded_expressions() -> None:
    """Verifies bounding excluded expressions in prompt context with hypothesis matching."""
    assert bound_excluded_expressions([]) == []
    assert bound_excluded_expressions(None) == []

    exprs = [f"expr_{i}" for i in range(100)]
    bounded = bound_excluded_expressions(exprs, limit=10)
    assert len(bounded) == 10
    assert bounded[-1] == "expr_99"

    # With matching hypothesis experiments
    mock_exp1 = MagicMock()
    mock_exp1.hypothesis_id = "hyp-target"
    mock_exp1.expression = "expr_5"

    mock_exp2 = MagicMock()
    mock_exp2.hypothesis_id = "hyp-other"
    mock_exp2.expression = "expr_90"

    bounded_hyp = bound_excluded_expressions(
        exprs, limit=5, hypothesis_id="hyp-target", experiments=[mock_exp1, mock_exp2]
    )
    assert len(bounded_hyp) == 5
    assert "expr_5" in bounded_hyp


def test_retrieve_candidate_field_pool() -> None:
    """Verifies building balanced candidate pool across categories."""
    catalog = default_catalog()
    packet = _sample_packet()
    pool = retrieve_candidate_field_pool(catalog, packet, topic="VOLUME_LIQUIDITY", pool_size=20)
    assert len(pool) >= 15
    assert any(g in pool for g in ("subindustry", "industry", "sector"))


def test_curate_thematic_datafields_with_llm() -> None:
    """Verifies heuristic and LLM fallback curation of thematic datafields."""
    catalog = default_catalog()
    packet = _sample_packet()
    candidate_pool = ["subindustry", "industry", "adv20", "volume", "close", "returns", "vwap"]
    curated = curate_thematic_datafields_with_llm(
        client=None, packet=packet, candidate_pool=candidate_pool, catalog=catalog, target_field_count=6
    )
    assert len(curated.selected_fields) >= 4
    assert "subindustry" in curated.selected_fields
    assert any(r.role == "SCALE_DENOMINATOR" for r in curated.field_roles)
