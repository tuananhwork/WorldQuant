"""Unit tests for Hypothesis & Theme Diversification and In-Memory Decorrelation Pre-Check."""

from __future__ import annotations

import pytest

from brain_research.application.theme_diversification import (
    ThemeBanditEngine,
    check_in_memory_decorrelation,
)
from brain_research.domain.models import (
    DecorrelationPreCheckResult,
    InvestmentThemeEnum,
)


def test_theme_bandit_engine_initialization() -> None:
    """Bandit engine initializes with all 8 InvestmentThemeEnum themes."""
    engine = ThemeBanditEngine()
    assert len(engine.themes) == 8
    expected_themes = {
        InvestmentThemeEnum.ANALYST_CONSENSUS,
        InvestmentThemeEnum.SHORT_INTEREST,
        InvestmentThemeEnum.INSTITUTIONAL_FLOW,
        InvestmentThemeEnum.FOOTNOTES_CONSERVATISM,
        InvestmentThemeEnum.MARKET_MICROSTRUCTURE,
        InvestmentThemeEnum.ESG_ALTERNATIVE,
        InvestmentThemeEnum.FUNDAMENTAL_QUALITY,
        InvestmentThemeEnum.PRICE_VOLUME_REVERSION,
    }
    assert set(engine.themes) == expected_themes


def test_theme_bandit_engine_rotation_avoids_recent_themes() -> None:
    """Engine rotates and strictly avoids the 2 most recent themes."""
    engine = ThemeBanditEngine()

    recent_themes = [
        InvestmentThemeEnum.ANALYST_CONSENSUS.value,
        InvestmentThemeEnum.SHORT_INTEREST.value,
    ]
    selected = engine.select_next_theme(recent_themes)
    assert selected not in {
        InvestmentThemeEnum.ANALYST_CONSENSUS,
        InvestmentThemeEnum.SHORT_INTEREST,
    }

    # Test with string names (uppercase)
    recent_upper = ["ANALYST_CONSENSUS", "SHORT_INTEREST"]
    selected_upper = engine.select_next_theme(recent_upper)
    assert selected_upper not in {
        InvestmentThemeEnum.ANALYST_CONSENSUS,
        InvestmentThemeEnum.SHORT_INTEREST,
    }

    # Test continuous sequence: selection never equals either of the 2 preceding themes
    history: list[str] = [
        InvestmentThemeEnum.FUNDAMENTAL_QUALITY.value,
        InvestmentThemeEnum.PRICE_VOLUME_REVERSION.value,
    ]
    for _ in range(10):
        next_theme = engine.select_next_theme(history)
        assert next_theme.value != history[-1]
        assert next_theme.value != history[-2]
        history.append(next_theme.value)


def test_theme_bandit_engine_prioritizes_unexplored_and_high_reward() -> None:
    """Bandit prioritizes unexplored themes or themes with high success rate."""
    engine = ThemeBanditEngine()

    # Record trials for all themes except ESG_ALTERNATIVE
    for theme in engine.themes:
        if theme != InvestmentThemeEnum.ESG_ALTERNATIVE:
            engine.record_result(theme, success=True)

    # When avoiding the last 2 themes, unexplored ESG_ALTERNATIVE should be chosen
    selected = engine.select_next_theme(
        [
            InvestmentThemeEnum.ANALYST_CONSENSUS.value,
            InvestmentThemeEnum.SHORT_INTEREST.value,
        ]
    )
    assert selected == InvestmentThemeEnum.ESG_ALTERNATIVE

    # Now explore ESG_ALTERNATIVE with a failure
    engine.record_result(InvestmentThemeEnum.ESG_ALTERNATIVE, success=False)

    # Set up a scenario where all eligible themes have had multiple trials:
    # Give all themes 5 trials with 0 successes, but FOOTNOTES has 5 trials with 5 successes.
    for theme in engine.themes:
        while engine.trials[theme] < 5:
            if theme == InvestmentThemeEnum.FOOTNOTES_CONSERVATISM:
                engine.record_result(theme, success=True)
            else:
                engine.record_result(theme, success=False)

    # Footnotes (win rate 1.0, equal trial count) should have strictly higher score
    selected_high_reward = engine.select_next_theme(
        [
            InvestmentThemeEnum.ANALYST_CONSENSUS.value,
            InvestmentThemeEnum.SHORT_INTEREST.value,
        ]
    )
    assert selected_high_reward == InvestmentThemeEnum.FOOTNOTES_CONSERVATISM


def test_theme_bandit_guidance() -> None:
    """Guidance returns economic rationale, target categories, and target keywords."""
    engine = ThemeBanditEngine()

    for theme in InvestmentThemeEnum:
        guidance = engine.get_theme_guidance(theme)
        assert "description" in guidance or "economic_rationale" in guidance
        assert "target_categories" in guidance
        assert "target_keywords" in guidance
        assert len(guidance["target_categories"]) > 0
        assert len(guidance["target_keywords"]) > 0

    analyst_guide = engine.get_theme_guidance(InvestmentThemeEnum.ANALYST_CONSENSUS)
    assert any(cat.lower() == "analyst" for cat in analyst_guide["target_categories"])
    assert any(
        "eps" in kw or "target_price" in kw for kw in analyst_guide["target_keywords"]
    )
    assert "Exploit information asymmetry" in analyst_guide["description"]

    short_guide = engine.get_theme_guidance(InvestmentThemeEnum.SHORT_INTEREST)
    assert any(
        cat.lower() in ["model", "option", "price volume"]
        for cat in short_guide["target_categories"]
    )
    assert any(
        "short_interest" in kw or "borrow_fee" in kw
        for kw in short_guide["target_keywords"]
    )
    assert "short selling pressure" in short_guide["description"]

    # Verify all categories strictly belong to the 7 official WorldQuant Brain categories
    valid_brain_categories = {
        "analyst",
        "fundamental",
        "model",
        "news",
        "option",
        "price volume",
        "social media",
    }
    for theme in InvestmentThemeEnum:
        guide = engine.get_theme_guidance(theme)
        for cat in guide["target_categories"]:
            assert cat.lower() in valid_brain_categories, (
                f"Invalid category '{cat}' found in theme {theme}"
            )

    # Verify 100% pure English standardization (zero non-ASCII / Vietnamese characters)
    for theme in InvestmentThemeEnum:
        guide = engine.get_theme_guidance(theme)
        desc = guide["description"]
        assert desc.isascii(), (
            f"Theme {theme} description contains non-ASCII characters: {desc}"
        )


def test_check_in_memory_decorrelation_high_overlap_rejected() -> None:
    """Jaccard similarity = 1.0 triggers rejection with conflicting fields."""
    candidate_fields = ["sales", "equity"]
    submitted_alphas = [
        {
            "alpha_id": "alpha_submitted_001",
            "fields": ["sales", "equity"],
        },
        {
            "alpha_id": "alpha_submitted_002",
            "fields": ["capex", "operating_income"],
        },
    ]

    result = check_in_memory_decorrelation(
        candidate_fields, submitted_alphas, max_allowed_jaccard=0.60
    )
    assert isinstance(result, DecorrelationPreCheckResult)
    assert result.passed is False
    assert result.max_jaccard_similarity == 1.0
    assert result.correlated_alpha_id == "alpha_submitted_001"
    assert set(result.conflicting_fields) == {"sales", "equity"}
    assert "alpha_submitted_001" in result.message


def test_check_in_memory_decorrelation_novel_fields_passed() -> None:
    """Candidate with completely novel fields (Jaccard = 0.0) passes pre-check."""
    candidate_fields = ["est_eps", "target_price"]
    submitted_alphas = [
        {
            "alpha_id": "alpha_submitted_001",
            "fields": ["sales", "equity"],
        },
        {
            "alpha_id": "alpha_submitted_002",
            "fields": ["capex", "operating_income"],
        },
    ]

    result = check_in_memory_decorrelation(
        candidate_fields, submitted_alphas, max_allowed_jaccard=0.60
    )
    assert isinstance(result, DecorrelationPreCheckResult)
    assert result.passed is True
    assert result.max_jaccard_similarity == 0.0
    assert result.conflicting_fields == []


def test_check_in_memory_decorrelation_partial_overlap_threshold() -> None:
    """Candidate with partial overlap within tolerance passes; exceeding tolerance fails."""
    # 2 out of 4 union fields = 0.50 Jaccard (allowed when threshold = 0.60)
    candidate_fields = ["sales", "equity", "volume"]
    submitted_alphas = [
        {
            "alpha_id": "alpha_partial",
            "fields": ["sales", "equity", "close"],
        }
    ]
    # Union: {sales, equity, volume, close} = 4. Intersection: {sales, equity} = 2. Jaccard = 2/4 = 0.50

    pass_result = check_in_memory_decorrelation(
        candidate_fields, submitted_alphas, max_allowed_jaccard=0.60
    )
    assert pass_result.passed is True
    assert pass_result.max_jaccard_similarity == pytest.approx(0.50, abs=1e-4)

    fail_result = check_in_memory_decorrelation(
        candidate_fields, submitted_alphas, max_allowed_jaccard=0.40
    )
    assert fail_result.passed is False
    assert fail_result.max_jaccard_similarity == pytest.approx(0.50, abs=1e-4)
    assert fail_result.correlated_alpha_id == "alpha_partial"
    assert set(fail_result.conflicting_fields) == {"sales", "equity"}


def test_check_in_memory_decorrelation_empty_inputs() -> None:
    """Empty candidate fields or empty submitted alphas safely pass."""
    assert check_in_memory_decorrelation([], []).passed is True
    assert check_in_memory_decorrelation(["sales"], []).passed is True
    assert (
        check_in_memory_decorrelation(
            [], [{"alpha_id": "a1", "fields": ["sales"]}]
        ).passed
        is True
    )


def test_normalize_theme_edge_cases() -> None:
    """Test theme normalization with enum, name, value, whitespace, and invalid strings."""
    engine = ThemeBanditEngine()
    assert (
        engine.normalize_theme("ANALYST_CONSENSUS")
        == InvestmentThemeEnum.ANALYST_CONSENSUS
    )
    assert (
        engine.normalize_theme("  analyst_consensus  ")
        == InvestmentThemeEnum.ANALYST_CONSENSUS
    )
    assert (
        engine.normalize_theme(InvestmentThemeEnum.ESG_ALTERNATIVE)
        == InvestmentThemeEnum.ESG_ALTERNATIVE
    )

    with pytest.raises(ValueError, match="Unknown investment theme"):
        engine.normalize_theme("NON_EXISTENT_THEME")


def test_select_next_theme_fallback_and_invalid_history() -> None:
    """Fallback to all themes when all are forbidden and skip invalid history values."""
    engine = ThemeBanditEngine()

    # Invalid values in recent_themes should be safely skipped
    selected = engine.select_next_theme(["INVALID_THEME_1", "INVALID_THEME_2"])
    assert selected in engine.themes

    # Forcing all themes to be forbidden triggers fallback
    selected_fallback = engine.select_next_theme([t.value for t in engine.themes])
    assert selected_fallback in engine.themes


def test_check_in_memory_decorrelation_alternate_keys() -> None:
    """Verify check_in_memory_decorrelation supports various field key naming conventions."""
    candidate_fields = ["sales", "operating_income"]
    submitted = [
        {"id": "s1", "candidate_fields": ["sales", "operating_income"]},
        {"candidate_id": "s2", "used_fields": ["cashflow"]},
        {"alpha_id": "s3", "data_fields": ["assets"]},
    ]
    res = check_in_memory_decorrelation(
        candidate_fields, submitted, max_allowed_jaccard=0.50
    )
    assert res.passed is False
    assert res.correlated_alpha_id == "s1"
    assert res.max_jaccard_similarity == 1.0
