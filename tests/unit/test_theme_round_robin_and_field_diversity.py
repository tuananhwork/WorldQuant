"""Unit tests for Theme Round-Robin / MAB Selector and Data Field Quota enforcement."""

from brain_research.application.manager import (
    ThemeSelector,
    enforce_non_price_field_quota,
)
from brain_research.application.service import AutonomousRunService
from brain_research.config import Settings
from brain_research.domain.cartography import FactorCartography, FactorTheme


def test_theme_selector_round_robin_cycles_all_themes():
    """Verify that ThemeSelector in round-robin mode cycles through all 7 FactorThemes sequentially."""
    cartography = FactorCartography()
    selector = ThemeSelector(strategy="round_robin")

    expected_themes = [
        FactorTheme.ANALYST_SENTIMENT,
        FactorTheme.QUALITY_PROFITABILITY,
        FactorTheme.VOLATILITY_RISK,
        FactorTheme.FUNDAMENTAL_VALUATION,
        FactorTheme.MACRO_CROSS_ASSET,
        FactorTheme.VOLUME_LIQUIDITY,
        FactorTheme.PRICE_MOMENTUM_REVERSAL,
    ]

    selected = [
        selector.select_next_theme(cartography, iteration_index=i)
        for i in range(len(expected_themes) * 2)
    ]

    # First cycle
    assert selected[:7] == expected_themes
    # Second cycle repeats
    assert selected[7:14] == expected_themes


def test_theme_selector_mab_explores_unexplored_theme():
    """Verify that ThemeSelector in MAB (UCB1) mode prioritizes themes with 0 trials."""
    cartography = FactorCartography()
    selector = ThemeSelector(strategy="mab")

    # Record 10 promoted alphas in PRICE_MOMENTUM_REVERSAL, 0 in others
    for _ in range(10):
        cartography.record_promoted_alpha(FactorTheme.PRICE_MOMENTUM_REVERSAL)

    # First MAB picks will explore themes with 0 experiments/trials
    picked = selector.select_next_theme(cartography, iteration_index=1)
    assert picked != FactorTheme.PRICE_MOMENTUM_REVERSAL


def test_service_build_research_packet_uses_theme_hypothesis_not_hardcode(tmp_path):
    """Verify that AutonomousRunService._build_research_packet creates hypothesis from theme,

    not the old hardcoded price/volume string.
    """
    service = AutonomousRunService(
        Settings(database_url=f"sqlite:///{tmp_path / 'test_service_theme.db'}")
    )
    try:
        packet = service._build_research_packet(
            uris=["https://example.org/analyst_paper"],
            theme=FactorTheme.ANALYST_SENTIMENT,
        )
        assert (
            packet.hypothesis
            != "Find a bounded cross-sectional price/volume signal without look-ahead."
        )
        assert (
            "analyst" in packet.hypothesis.lower()
            or "consensus" in packet.hypothesis.lower()
            or "estimate" in packet.hypothesis.lower()
        )

        packet_quality = service._build_research_packet(
            uris=["https://example.org/quality_paper"],
            theme=FactorTheme.QUALITY_PROFITABILITY,
        )
        assert (
            "quality" in packet_quality.hypothesis.lower()
            or "profitability" in packet_quality.hypothesis.lower()
        )
    finally:
        service.close()


def test_enforce_non_price_field_quota_at_least_50_percent():
    """Verify enforce_non_price_field_quota guarantees at least 50% non-price/volume fields."""
    all_fields = [
        # Price/Volume
        "close",
        "open",
        "high",
        "low",
        "volume",
        "vwap",
        "returns",
        # Non-Price/Volume
        "pe",
        "pb",
        "roe",
        "roic",
        "gross_margin",
        "target_price",
        "iv_skew",
    ]

    # If we request 6 fields, at least 3 must be non-price/volume
    sampled = enforce_non_price_field_quota(all_fields, sample_size=6, min_ratio=0.50)
    assert len(sampled) == 6

    price_fields = {
        "close",
        "open",
        "high",
        "low",
        "volume",
        "vwap",
        "returns",
        "adv20",
        "turnover",
    }
    non_price_count = sum(1 for f in sampled if f not in price_fields)
    assert non_price_count / len(sampled) >= 0.50
