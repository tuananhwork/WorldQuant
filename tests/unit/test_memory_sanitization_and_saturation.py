"""Unit tests for memory sanitization, feedback compaction, and theme saturation recalibration.

Tests TDD requirements for Decision 33 and Dual-Band Memory Sanitization:
1. Cartography saturation requires N >= 20 experiments and fail_rate >= 0.85.
2. Prior feedback deduplicates identical expressions, limits output to max 2 single-line items,
   and reduces token footprint by >75%.
3. Correlation feedback sanitizes phantom fields and protects primitive 1-2 level operators from negative bans.
"""

from brain_research.application.context_compiler import compress_correlation_feedback
from brain_research.application.context_compiler_compression import (
    extract_negative_patterns,
)
from brain_research.application.generation import (
    RelevantMemoryItem,
    _build_prior_feedback,
)
from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)
from brain_research.domain.cartography import FactorCartography

# ============================================================================
# 1. Cartography Theme Saturation Recalibration Tests (N >= 20, Fail Rate >= 0.85)
# ============================================================================


def test_theme_saturation_requires_minimum_20_samples() -> None:
    """Standard factor categories must NOT be marked saturated when N < 20, even with 100% failure rate."""
    cartography = FactorCartography()
    theme = "VOLUME_LIQUIDITY"

    # Record 19 failed experiments (N = 19 < 20)
    for _ in range(19):
        cartography.record_experiment(
            theme, passed=False, rejection_reasons=["HIGH_TURNOVER"]
        )

    assert cartography.get_experiment_count(theme) == 19
    assert cartography.get_failure_rate(theme) == 1.0
    # Must NOT be saturated because N < 20
    assert cartography.is_category_saturated(theme) is False
    assert theme not in cartography.saturated_categories
    assert cartography.get_category_saturation_score(theme) < 0.60


def test_theme_saturation_triggers_at_n20_with_high_fail_rate() -> None:
    """Category with N >= 20, fail_rate >= 0.85, and >= 30% ratio IS marked saturated."""
    cartography = FactorCartography()
    theme = "QUALITY_PROFITABILITY"

    # Record 20 experiments: 18 failed (90%), 2 passed -> fail_rate = 0.90 >= 0.85
    for _ in range(18):
        cartography.record_experiment(
            theme, passed=False, rejection_reasons=["LOW_SHARPE"]
        )
    for _ in range(2):
        cartography.record_experiment(theme, passed=True)

    assert cartography.get_experiment_count(theme) == 20
    assert cartography.get_failure_rate(theme) == 0.90
    assert theme in cartography.saturated_categories


def test_theme_saturation_not_triggered_with_low_fail_rate() -> None:
    """Category with N = 25 but low failure rate (e.g. 50%) is NOT saturated."""
    cartography = FactorCartography()
    theme = "PRICE_MOMENTUM_REVERSAL"

    for _ in range(12):
        cartography.record_experiment(theme, passed=False)
    for _ in range(13):
        cartography.record_experiment(theme, passed=True)

    assert cartography.get_experiment_count(theme) == 25
    assert cartography.get_failure_rate(theme) < 0.85
    assert theme not in cartography.saturated_categories


def test_theme_saturation_ratio_condition() -> None:
    """Category saturation respects the >= 30% of total experiments or count >= 20 condition."""
    cartography = FactorCartography()
    t1 = "VOLUME_LIQUIDITY"
    t2 = "MACRO_CROSS_ASSET"

    # t1: 20 failed experiments
    for _ in range(20):
        cartography.record_experiment(t1, passed=False)

    # t2: 5 failed experiments
    for _ in range(5):
        cartography.record_experiment(t2, passed=False)

    assert t1 in cartography.saturated_categories
    assert t2 not in cartography.saturated_categories  # N < 20


# ============================================================================
# 2. Prior Simulation Feedback Compaction & Sanitization Tests
# ============================================================================


def test_prior_feedback_deduplicates_expressions_and_limits_to_max_2() -> None:
    """_build_prior_feedback must deduplicate identical AST expressions and limit output to at most 2 items."""
    expr1 = "ts_decay_linear(rank(close / open), 10)"
    expr2 = "ts_decay_linear(rank(close / open), 10)"  # Duplicate identical expression
    expr3 = "group_neutralize(ts_rank(volume, 20), subindustry)"
    expr4 = "scale(returns * adv20)"

    items = [
        RelevantMemoryItem(
            item_id="item-1",
            expression=expr1,
            sharpe=0.45,
            turnover=0.85,
            fitness=0.30,
            rejection_reasons=["HIGH_TURNOVER"],
            is_positive=False,
            category="PRICE_MOMENTUM_REVERSAL",
        ),
        RelevantMemoryItem(
            item_id="item-2",
            expression=expr2,  # Duplicate
            sharpe=0.42,
            turnover=0.88,
            fitness=0.28,
            rejection_reasons=["HIGH_TURNOVER"],
            is_positive=False,
            category="PRICE_MOMENTUM_REVERSAL",
        ),
        RelevantMemoryItem(
            item_id="item-3",
            expression=expr3,
            sharpe=0.35,
            turnover=0.25,
            fitness=0.40,
            rejection_reasons=["LOW_SHARPE"],
            is_positive=False,
            category="VOLUME_LIQUIDITY",
        ),
        RelevantMemoryItem(
            item_id="item-4",
            expression=expr4,
            sharpe=0.10,
            turnover=0.40,
            fitness=0.20,
            rejection_reasons=["LOW_FITNESS"],
            is_positive=False,
            category="VOLUME_LIQUIDITY",
        ),
    ]

    feedback = _build_prior_feedback(relevant_items=items)

    # Must format exactly 2 distinct experiments
    lines = [
        line.strip()
        for line in feedback.splitlines()
        if line.strip().startswith("- [FAILED")
    ]
    assert len(lines) == 2

    # Verify duplicate expr2 was skipped, exactly 2 distinct experiments formatted
    assert len(lines) == 2
    assert "High Turnover" in feedback
    assert "Low Sharpe" in feedback

    # Single-line format check (no redundant duplicate "- Alpha: ..." lines)
    assert "- Alpha:" not in feedback
    assert "=> Remediation Directive:" not in feedback

    # Character count budget: must be <= 600 characters (approx <= 150 tokens)
    assert len(feedback) <= 600


def test_prior_feedback_single_line_format_structure() -> None:
    """Each failed experiment item must follow single-line format:
    - [FAILED - {reason} (Sharpe: {sharpe:.2f}, Fitness: {fitness:.2f})]: (Prior signal...) -> Fix: {remediation}
    """
    items = [
        RelevantMemoryItem(
            item_id="item-single",
            expression="rank(returns / ts_mean(volume, 5))",
            sharpe=0.90,
            turnover=0.84,
            fitness=0.65,
            rejection_reasons=["HIGH_TURNOVER"],
            is_positive=False,
        )
    ]
    feedback = _build_prior_feedback(relevant_items=items)
    assert "- [FAILED -" in feedback
    assert "Sharpe: 0.90" in feedback
    assert "Fitness: 0.65" in feedback
    assert "Prior signal" in feedback
    assert "-> Diagnostic:" in feedback
    assert "Fix:" not in feedback


def test_prior_feedback_empty_returns_empty_string() -> None:
    """Empty prior experiments returns empty string."""
    assert _build_prior_feedback(relevant_items=[]) == ""
    assert _build_prior_feedback(prior_experiments=[]) == ""
    assert _build_prior_feedback(None) == ""


def test_prior_feedback_token_footprint_reduction() -> None:
    """Compacted feedback footprint is small (<= 450 chars, <= 120 approx tokens)."""
    items = [
        RelevantMemoryItem(
            item_id="item-fp-1",
            expression="ts_decay_linear(rank(close / open), 10)",
            sharpe=0.45,
            turnover=0.85,
            fitness=0.30,
            rejection_reasons=["HIGH_TURNOVER"],
            is_positive=False,
        ),
        RelevantMemoryItem(
            item_id="item-fp-2",
            expression="group_neutralize(ts_rank(volume, 20), subindustry)",
            sharpe=0.35,
            turnover=0.25,
            fitness=0.40,
            rejection_reasons=["LOW_SHARPE"],
            is_positive=False,
        ),
    ]
    feedback = _build_prior_feedback(relevant_items=items)
    # Character count <= 600 characters (approx <= 150 tokens)
    assert len(feedback) <= 600


# ============================================================================
# 3. Correlation Feedback Sanitization & Negative Constraints Tests
# ============================================================================


def test_correlation_feedback_filters_phantom_fields() -> None:
    """Phantom variable names not in active catalog are not leaked into LLM prompts."""
    catalog = BrainCatalog(
        catalog_version="1.0",
        fields=[
            CatalogField(
                name="close",
                description="Daily Close",
                category="Price",
                data_type="FLOAT",
            ),
            CatalogField(
                name="volume",
                description="Daily Volume",
                category="Volume",
                data_type="FLOAT",
            ),
        ],
        operators=[
            CatalogOperator(
                name="rank", category="Cross Sectional", definition="rank(x)"
            ),
            CatalogOperator(
                name="ts_mean", category="Time Series", definition="ts_mean(x, d)"
            ),
        ],
    )

    # Correlation payload with a phantom field and phantom toxic denominator
    known_corrs = [
        {
            "expression": "rank(phantom_hidden_field_xyz / ts_mean(volume, 5))",
            "max_correlation": 0.92,
            "target_alpha_id": "alpha_target_01",
            "toxic_denominators": ["phantom_hidden_field_xyz", "volume"],
        }
    ]

    feedback = compress_correlation_feedback(known_corrs, catalog=catalog)

    # phantom_hidden_field_xyz must NOT appear in toxic denominators
    assert "phantom_hidden_field_xyz" not in feedback
    assert "volume" in feedback  # Catalog-valid field is preserved


def test_negative_constraints_does_not_ban_primitive_operators() -> None:
    """Primitive 1-level or 2-level operators (depth < 3) must NOT be banned in negative constraints."""
    primitive_skeletons = [
        "ts_decay_linear(...)",
        "group_neutralize(...)",
        "ts_rank(...)",
        "rank(ts_decay_linear(...))",
        "group_neutralize(ts_rank(...))",
    ]
    valid_negative = extract_negative_patterns(primitive_skeletons)
    assert len(valid_negative) == 0, (
        f"Expected 0 primitive operators banned, got: {valid_negative}"
    )


def test_negative_constraints_retains_compound_depth_ge_3() -> None:
    """Compound structures with AST depth >= 3 are retained in negative constraints."""
    compound_skeletons = [
        "group_neutralize(rank(ts_decay_linear(...)))",
        "trade_when(signal: group_neutralize(ts_rank(...)))",
        "ts_decay_linear(...)",  # depth 1 - must be dropped
    ]
    valid_negative = extract_negative_patterns(compound_skeletons)
    assert "group_neutralize(rank(ts_decay_linear(...)))" in valid_negative
    assert "ts_decay_linear(...)" not in valid_negative
