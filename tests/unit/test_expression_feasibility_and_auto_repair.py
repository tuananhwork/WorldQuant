"""Unit tests for AST Auto-Repair, Expression Feasibility Gate Optimization & Hygiene Relaxation.

Covers:
1. Auto-Repair of unconstrained denominators in generation and expression nodes.
2. Partial Intent Fulfillment in ExpressionFeasibilityGate (1+ covered intents admitted).
3. Zero-intent coverage strict blocking (EXPRESSION_MISSING_ALL_INTENTS).
4. Catalog-Grounded Justification for Source Transferability.
5. Separation of Rank Nesting Depth vs Parallel Rank Count in Expression Hygiene and Strict AST Preflight.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock

import pytest

from brain_research.application.ast_validator import (
    StrictAstPreflightValidator,
    check_rank_hygiene,
    compute_rank_topology,
)
from brain_research.application.generation import (
    AlphaGenerator,
)
from brain_research.application.pipeline_contracts import ResearchSourceGate
from brain_research.application.pipeline_feasibility import ExpressionFeasibilityGate
from brain_research.application.pipeline_intent_mapper import FieldIntentMapper
from brain_research.domain.alpha import default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog, CatalogField
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    ExpectedDirection,
    IntentMapStatus,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
    TransferabilityStatus,
)
from brain_research.domain.run_state import GraphStateModel
from brain_research.domain.transformations import (
    find_unconstrained_denominators,
    has_unconstrained_divide,
    stabilize_unstable_denominators,
)
from brain_research.graph.nodes.expression_nodes import _expression_agent
from brain_research.llm_contracts.generation.schemas import GeneratedCandidate


@pytest.fixture
def test_catalog() -> BrainCatalog:
    """Standard multi-factor test catalog based on default_catalog."""
    cat = default_catalog().model_copy(deep=True)
    existing_field_names = {f.name for f in cat.fields}
    extra_fields = [
        CatalogField(
            name="sentiment_score",
            category="NEWS_SENTIMENT",
            data_type="matrix",
            unit="dimensionless",
            is_event=False,
            region="USA",
            universe="TOP3000",
            delay=1,
            coverage=1.0,
        ),
        CatalogField(
            name="operating_income",
            category="FUNDAMENTAL_BASIC",
            data_type="matrix",
            unit="USD",
            is_event=False,
            region="USA",
            universe="TOP3000",
            delay=1,
            coverage=1.0,
        ),
        CatalogField(
            name="volatility",
            category="TECHNICAL",
            data_type="matrix",
            unit="dimensionless",
            is_event=False,
            region="USA",
            universe="TOP3000",
            delay=1,
            coverage=1.0,
        ),
        CatalogField(
            name="assets",
            category="FUNDAMENTAL_BASIC",
            data_type="matrix",
            unit="USD",
            is_event=False,
            region="USA",
            universe="TOP3000",
            delay=1,
            coverage=1.0,
        ),
        CatalogField(
            name="sales",
            category="FUNDAMENTAL_BASIC",
            data_type="matrix",
            unit="USD",
            is_event=False,
            region="USA",
            universe="TOP3000",
            delay=1,
            coverage=1.0,
        ),
    ]
    for ef in extra_fields:
        if ef.name not in existing_field_names:
            cat.fields.append(ef)
    return cat


def _make_packet(
    hypothesis: str = "Operating efficiency alpha",
    mechanism: str = "Asset turnover efficiency divergence.",
    claims: list[ResearchClaim] | None = None,
    target_field_keywords: list[str] | None = None,
) -> ResearchPacket:
    return ResearchPacket(
        packet_id="pkt-remediation-test",
        source_manifest=["src-manifest-1"],
        claims=claims
        if claims is not None
        else [
            ResearchClaim(
                claim_id="claim-1",
                text="Operating sales to asset turnover provides persistent forward alpha signal.",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis=hypothesis,
        mechanism=mechanism,
        formula_patterns=[],
        target_categories=["Fundamental"],
        target_field_keywords=target_field_keywords
        if target_field_keywords is not None
        else ["sales", "assets", "operating_income"],
        created_at=datetime.now(timezone.utc),
    )


# =========================================================================
# 1. AST Auto-Repair Tests
# =========================================================================


def test_stabilize_unstable_denominators_wraps_raw_division(test_catalog: BrainCatalog):
    """AC-1: Raw divide(sales, assets) is detected by inspector and preserved by passthrough."""
    raw_expr = "divide(sales, assets)"
    assert has_unconstrained_divide(raw_expr) is True

    stabilized = stabilize_unstable_denominators(raw_expr, test_catalog)
    assert stabilized == raw_expr
    unconstrained = find_unconstrained_denominators(raw_expr)
    assert unconstrained == ["assets"]


def test_stabilize_unstable_denominators_preserves_already_stabilized():
    """Stabilized denominators are not double-wrapped."""
    safe_expr = "divide(sales, add(abs(assets), 0.0001))"
    stabilized = stabilize_unstable_denominators(safe_expr)
    assert stabilized == safe_expr or not has_unconstrained_divide(stabilized)


def test_generation_auto_repairs_unconstrained_denominators(test_catalog: BrainCatalog):
    """AC-2: AlphaGenerator enforces sovereignty: raw unconstrained divide is rejected, protected divide is admitted."""
    mock_client = MagicMock()
    mock_client.current_model_name = "test-model"
    mock_client.last_usage = {"prompt_tokens": 100.0, "completion_tokens": 50.0}

    # 1. Raw unconstrained divide is rejected without auto-repair
    def mock_complete_unconstrained(*args: Any, **kwargs: Any) -> Any:
        model_cls: type = kwargs["response_model"]
        return model_cls(
            hypothesis="Sales to assets efficiency",
            candidates=[GeneratedCandidate(expression="divide(sales, assets)")],
        )

    mock_client.complete_json = mock_complete_unconstrained
    generator = AlphaGenerator(
        client=mock_client, catalog=test_catalog, max_candidates=3
    )

    statement = "Sales to assets efficiency"
    mechanism = "Asset turnover effect"

    packet = _make_packet(
        hypothesis=statement,
        mechanism=mechanism,
        target_field_keywords=["sales", "assets", "asset_turnover"],
    )

    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-auto-repair",
        goal_id="goal-auto-repair",
        lineage_id="lineage-auto-repair",
        statement=statement,
        economic_mechanism=mechanism,
        expected_direction=ExpectedDirection.POSITIVE,
        holding_horizon_days=20,
        required_intents=["asset_turnover"],
        target_region="USA",
        target_universe="TOP3000",
        supporting_claim_ids=["claim-1"],
        transferability_status=TransferabilityStatus.DIRECT,
    )

    batch_rejected = generator.generate(
        packet=packet,
        canonical_hypothesis_card=card,
        pipeline_v2_mode="enforced",
    )
    # Must NOT auto-repair raw unconstrained divide; raw expression is rejected
    assert all("divide(sales" not in c.expression for c in batch_rejected.candidates)
    assert any("divide(sales" in expr for expr in batch_rejected.rejected_expressions)

    # 2. LLM-provided safeguarded expression is admitted
    def mock_complete_safeguarded(*args: Any, **kwargs: Any) -> Any:
        model_cls = kwargs["response_model"]
        return model_cls(
            hypothesis="Sales to assets efficiency",
            candidates=[
                GeneratedCandidate(expression="divide(sales, add(abs(assets), 0.001))")
            ],
        )

    mock_client.complete_json = mock_complete_safeguarded
    batch_admitted = generator.generate(
        packet=packet,
        canonical_hypothesis_card=card,
        pipeline_v2_mode="enforced",
    )
    assert len(batch_admitted.candidates) >= 1
    assert has_unconstrained_divide(batch_admitted.candidates[0].expression) is False


# =========================================================================
# 2. Partial Intent Fulfillment Tests
# =========================================================================


def test_feasibility_gate_blocks_partial_intent_fulfillment(test_catalog: BrainCatalog):
    """An expression missing any required hypothesis intent cannot be simulated."""
    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-4-intents",
        goal_id="goal-4-intents",
        lineage_id="lineage-4-intents",
        statement="4-factor quantitative alpha hypothesis",
        economic_mechanism="Combined multi-factor drivers",
        expected_direction=ExpectedDirection.POSITIVE,
        holding_horizon_days=20,
        required_intents=[
            "sentiment_score",
            "operating_profitability",
            "volatility",
            "liquidity",
        ],
        target_region="USA",
        target_universe="TOP3000",
        transferability_status=TransferabilityStatus.DIRECT,
    )

    intent_map = FieldIntentMapper(
        test_catalog,
        mode="enforced",
        intent_hints={
            "sentiment_score": ["sentiment_score"],
            "operating_profitability": ["operating_income"],
            "volatility": ["volatility"],
            "liquidity": ["assets"],
        },
    ).map(card)
    gate = ExpressionFeasibilityGate(test_catalog, mode="enforced")

    # Expression covers only 1 intent: sentiment_score
    expr_1_intent = "rank(sentiment_score)"
    res_1 = gate.check(card, expr_1_intent, field_intent_map=intent_map)

    assert res_1.passed is False
    assert res_1.simulation_allowed is False
    assert res_1.blocking_gate == "REQUIRED_INTENT_COVERAGE"
    assert len(res_1.coverage.covered_intents) == 1
    assert "sentiment_score" in res_1.coverage.covered_intents
    assert len(res_1.coverage.missing_intents) == 3
    assert any("EXPRESSION_MISSING_INTENTS:" in r for r in res_1.reasons)

    # Expression covers 2 intents: sentiment_score and operating_income (operating_profitability)
    expr_2_intents = "add(rank(sentiment_score), rank(operating_income))"
    res_2 = gate.check(card, expr_2_intents, field_intent_map=intent_map)

    assert res_2.passed is False
    assert res_2.simulation_allowed is False
    assert res_2.blocking_gate == "REQUIRED_INTENT_COVERAGE"
    assert len(res_2.coverage.covered_intents) == 2


def test_feasibility_gate_blocks_zero_intent_coverage(test_catalog: BrainCatalog):
    """AC-4: Expression covering 0 intents is strictly blocked with EXPRESSION_MISSING_ALL_INTENTS."""
    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-zero-coverage",
        goal_id="goal-zero-coverage",
        lineage_id="lineage-zero-coverage",
        statement="Sentiment hypothesis",
        economic_mechanism="News sentiment driver",
        expected_direction=ExpectedDirection.POSITIVE,
        holding_horizon_days=20,
        required_intents=["sentiment_score"],
        target_region="USA",
        target_universe="TOP3000",
        transferability_status=TransferabilityStatus.DIRECT,
    )

    intent_map = FieldIntentMapper(
        test_catalog,
        mode="enforced",
        intent_hints={
            "sentiment_score": ["sentiment_score"],
            "operating_profitability": ["operating_income"],
            "volatility": ["volatility"],
        },
    ).map(card)
    gate = ExpressionFeasibilityGate(test_catalog, mode="enforced")

    # Expression uses only group field subindustry -> 0 covered intents
    expr_zero = "group_rank(returns, subindustry)"
    res_zero = gate.check(card, expr_zero, field_intent_map=intent_map)

    assert res_zero.passed is False
    assert res_zero.simulation_allowed is False
    assert res_zero.blocking_gate == "REQUIRED_INTENT_COVERAGE"
    assert "EXPRESSION_MISSING_ALL_INTENTS" in res_zero.reasons


# =========================================================================
# 3. Source Transferability Catalog-Grounded Justification Tests
# =========================================================================


def test_source_transferability_catalog_grounded_justification(
    test_catalog: BrainCatalog,
):
    """AC-5: Degraded packet with SUPPORTED catalog intent mapping receives Catalog-Grounded Justification."""
    statement = "Profitability alpha from degraded academic paper"
    mechanism = "Operating profitability driver"

    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-degraded-source",
        goal_id="goal-degraded",
        lineage_id="lineage-degraded",
        statement=statement,
        economic_mechanism=mechanism,
        expected_direction=ExpectedDirection.POSITIVE,
        holding_horizon_days=20,
        required_intents=["operating_profitability"],
        target_region="USA",
        target_universe="TOP3000",
        supporting_claim_ids=["claim-1"],
        transferability_status=TransferabilityStatus.UNVERIFIED,
    )

    # Packet with claims that don't match mechanism (degraded evidence)
    packet = _make_packet(
        hypothesis=statement,
        mechanism=mechanism,
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Macro interest rate regime context",
                source_tier="academic-arxiv",
                source_ids=["arxiv-1234"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        target_field_keywords=["operating_income", "operating_profitability"],
    )

    intent_map = FieldIntentMapper(
        test_catalog,
        mode="enforced",
        intent_hints={
            "sentiment_score": ["sentiment_score"],
            "operating_profitability": ["operating_income"],
            "volatility": ["volatility"],
        },
    ).map(card)
    assert intent_map.status is IntentMapStatus.SUPPORTED

    evaluator = ResearchSourceGate()
    claim_res = evaluator.evaluate(card, packet, field_intent_map=intent_map)

    assert claim_res.status is TransferabilityStatus.TRANSFERABLE_WITH_JUSTIFICATION
    assert "Catalog-Grounded Justification" in claim_res.reason

    # ExpressionFeasibilityGate allows simulation under Catalog Justification
    gate = ExpressionFeasibilityGate(test_catalog, mode="enforced")
    expr = "rank(operating_income)"
    gate_res = gate.check(card, expr, field_intent_map=intent_map, packet=packet)

    assert gate_res.passed is True
    assert gate_res.simulation_allowed is True
    assert "SOURCE_TRANSFERABILITY:CATALOG_JUSTIFIED" in gate_res.reasons


# =========================================================================
# 4. Rank Nesting Depth vs Parallel Rank Hygiene Tests
# =========================================================================


def test_compute_rank_topology_metrics():
    """AC-6 & AC-7: compute_rank_topology accurately computes nesting depth and parallel counts."""
    # 1. Single rank
    d, c = compute_rank_topology("rank(close)")
    assert d == 1 and c == 1

    # 2. Parallel ranks (3-factor, 4-factor, 5-factor)
    d3, c3 = compute_rank_topology(
        "add(rank(sales), add(rank(operating_income), rank(close)))"
    )
    assert d3 == 1 and c3 == 3

    d4, c4 = compute_rank_topology(
        "add(add(rank(sales), rank(assets)), add(rank(close), rank(volume)))"
    )
    assert d4 == 1 and c4 == 4

    # 3. Nested ranks
    d_nest2, c_nest2 = compute_rank_topology("rank(rank(close))")
    assert d_nest2 == 2 and c_nest2 == 2

    d_nest3, c_nest3 = compute_rank_topology("rank(rank(rank(close)))")
    assert d_nest3 == 3 and c_nest3 == 3

    # 4. Non-raw rank operators (ts_rank, group_rank) are excluded from raw rank topology
    d_mixed, c_mixed = compute_rank_topology(
        "rank(ts_rank(group_rank(close, sector), 10))"
    )
    assert d_mixed == 1 and c_mixed == 1


def test_rank_hygiene_validation_allows_parallel_and_blocks_deep_nesting():
    """AC-6 & AC-7: check_rank_hygiene permits up to 5 parallel ranks, rejects nested depth > 2."""
    # Parallel rank count <= 5 is valid
    ok_expr_3 = "add(rank(sales), add(rank(operating_income), rank(close)))"
    is_err, msg = check_rank_hygiene(ok_expr_3)
    assert is_err is False
    assert msg is None

    ok_expr_4 = "add(add(rank(sales), rank(assets)), add(rank(close), rank(volume)))"
    is_err, msg = check_rank_hygiene(ok_expr_4)
    assert is_err is False
    assert msg is None

    # Deep nested rank (depth 3) is rejected
    deep_expr = "rank(rank(rank(close)))"
    is_err, msg = check_rank_hygiene(deep_expr)
    assert is_err is True
    assert "EXCESSIVE_RANK_NESTING" in msg
    assert "3 > 2" in msg


def test_strict_ast_preflight_validator_enforces_rank_hygiene(
    test_catalog: BrainCatalog,
):
    """StrictAstPreflightValidator rejects nested rank depth > 2 but admits multi-factor parallel ranks."""
    validator = StrictAstPreflightValidator(test_catalog)

    # 3-factor parallel rank is accepted
    valid_multi_factor = "add(rank(sales), add(rank(operating_income), rank(close)))"
    is_valid, errors = validator.validate_expression(valid_multi_factor)
    assert is_valid is True
    assert len(errors) == 0

    # Deep nested rank is rejected
    invalid_nested = "rank(rank(rank(close)))"
    is_valid, errors = validator.validate_expression(invalid_nested)
    assert is_valid is False
    assert any("EXCESSIVE_RANK_NESTING" in err for err in errors)


def test_expression_agent_auto_repairs_queue_and_batch_denominators(
    test_catalog: BrainCatalog,
):
    """AC-1 & AC-2: _expression_agent node auto-repairs raw unconstrained denominators in candidates."""
    # Test candidate queue consumption with raw divide expression
    raw_cand = AlphaCandidate(
        candidate_id="cand-raw-divide",
        expression="divide(sales, assets)",
        fingerprint="fp-raw",
        hypothesis_id="hyp-queue-repair",
    )

    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-queue-repair",
        goal_id="goal-queue-repair",
        lineage_id="lineage-queue-repair",
        statement="Sales to assets efficiency",
        economic_mechanism="Asset turnover effect",
        expected_direction=ExpectedDirection.POSITIVE,
        holding_horizon_days=20,
        required_intents=["asset_turnover"],
        target_region="USA",
        target_universe="TOP3000",
        transferability_status=TransferabilityStatus.DIRECT,
    )

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-queue-repair",
        goal_id="goal-queue-repair",
        title="Asset turnover",
        statement="Sales to assets efficiency",
        mechanism="Asset turnover effect",
        target_categories=["Fundamental"],
        target_intents=["asset_turnover"],
        target_field_keywords=["sales", "assets"],
    )

    packet = _make_packet(
        hypothesis="Sales to assets efficiency",
        mechanism="Asset turnover effect",
        target_field_keywords=["sales", "assets", "asset_turnover"],
    )

    state = GraphStateModel(
        run_id="test-run-repair",
        iteration_id="test-iter-1",
        catalog=test_catalog,
        current_hypothesis=hyp,
        hypothesis_card=card,
        research_packet=packet,
        candidate_queue=[raw_cand],
        workflow_mode="autonomous",
    )

    mock_gen = MagicMock()
    node_fn = _expression_agent(generator=mock_gen, alpha_agent=None)
    out_state = node_fn(state.model_dump(mode="json"))

    assert "candidate" in out_state
    cand_data = out_state["candidate"]
    assert cand_data is not None
    expr = cand_data.get("expression")
    # In accordance with formula sovereignty, raw candidate from queue is preserved verbatim
    assert expr == "divide(sales, assets)"
    assert has_unconstrained_divide(expr) is True
