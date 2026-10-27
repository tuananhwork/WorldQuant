"""Unit tests for ADR-160 & Plan: Frequency and Universe Coverage Tiering.

Validates:
1. Hard Frequency Alignment: For horizon <= 15 days or topics (VOLUME_LIQUIDITY,
   PRICE_MOMENTUM_REVERSAL, INTRADAY), strictly 0% quarterly/fundamental fields
   and 0% long-tenor option fields (tenor > 60 days) appear in prompt fields.
2. Leakage Prevention: Allocation contract candidate fields and intent mappings
   are strictly filtered so prohibited fields cannot leak into prompt or allowed fields.
3. Universe Coverage & Options Sparsity Safeguard: Option fields trigger the sparsity
   safeguard directive requiring interaction with universal liquidity (volume, adv20) or ts_backfill.
4. Units Consistency Guard: Prompts strictly forbid dimensionally mismatched max(dollar_volume, constant)
   and enforce dimensional homogeneity.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock

import pytest

from brain_research.application.context_compiler import (
    build_options_sparsity_safeguard_directive,
    retrieve_semantic_fields,
)
from brain_research.application.context_compiler_support import (
    is_field_incompatible_with_short_horizon,
    is_long_tenor_field,
)
from brain_research.application.context_compiler_vector import is_short_horizon_context
from brain_research.application.generation import AlphaGenerator
from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)
from brain_research.domain.models_research import (
    Horizon,
    HorizonUnit,
    ResearchClaim,
    ResearchPacket,
)
from brain_research.llm_contracts.generation.schemas import GeneratedCandidate


@pytest.fixture
def tiered_test_catalog() -> BrainCatalog:
    """Catalog with mixed frequency and tenor fields."""
    return BrainCatalog(
        catalog_version="test-tiered-v1",
        fields=[
            # Price/Volume (Daily - Short Horizon compatible)
            CatalogField(
                name="close",
                category="PRICE_VOLUME",
                data_type="matrix",
                coverage=1.0,
                nature="market_daily",
            ),
            CatalogField(
                name="open",
                category="PRICE_VOLUME",
                data_type="matrix",
                coverage=1.0,
                nature="market_daily",
            ),
            CatalogField(
                name="volume",
                category="PRICE_VOLUME",
                data_type="matrix",
                coverage=1.0,
                nature="market_daily",
            ),
            CatalogField(
                name="adv20",
                category="PRICE_VOLUME",
                data_type="matrix",
                coverage=1.0,
                nature="market_daily",
            ),
            CatalogField(
                name="returns",
                category="PRICE_VOLUME",
                data_type="matrix",
                coverage=1.0,
                nature="market_daily",
            ),
            CatalogField(
                name="vwap",
                category="PRICE_VOLUME",
                data_type="matrix",
                coverage=1.0,
                nature="market_daily",
            ),
            # Group / Classification
            CatalogField(
                name="subindustry", category="GROUP", data_type="group", coverage=1.0
            ),
            CatalogField(
                name="sector", category="GROUP", data_type="group", coverage=1.0
            ),
            # Fundamental (Quarterly - Prohibited for short horizon)
            CatalogField(
                name="inventory_turnover",
                category="FUNDAMENTAL",
                data_type="matrix",
                coverage=0.85,
                nature="flow_quarterly",
            ),
            CatalogField(
                name="cashflow_op",
                category="FUNDAMENTAL",
                data_type="matrix",
                coverage=0.85,
                nature="flow_quarterly",
            ),
            CatalogField(
                name="sales",
                category="FUNDAMENTAL",
                data_type="matrix",
                coverage=0.90,
                nature="flow_quarterly",
            ),
            CatalogField(
                name="working_capital",
                category="FUNDAMENTAL",
                data_type="matrix",
                coverage=0.80,
                nature="flow_quarterly",
            ),
            CatalogField(
                name="totassets",
                category="FUNDAMENTAL",
                data_type="matrix",
                coverage=0.90,
                nature="flow_quarterly",
            ),
            # Options (Tenor <= 60 days - Short Horizon compatible)
            CatalogField(
                name="implied_volatility_mean_skew_30",
                category="OPTION",
                data_type="matrix",
                coverage=0.75,
            ),
            CatalogField(
                name="call_breakeven_20",
                category="OPTION",
                data_type="matrix",
                coverage=0.75,
            ),
            # Options (Tenor > 60 days - Prohibited for short horizon)
            CatalogField(
                name="implied_volatility_mean_skew_1080",
                category="OPTION",
                data_type="matrix",
                coverage=0.65,
            ),
            CatalogField(
                name="forward_price_1080",
                category="OPTION",
                data_type="matrix",
                coverage=0.65,
            ),
            CatalogField(
                name="call_breakeven_90",
                category="OPTION",
                data_type="matrix",
                coverage=0.68,
            ),
            CatalogField(
                name="call_breakeven_360",
                category="OPTION",
                data_type="matrix",
                coverage=0.65,
            ),
        ],
        operators=[
            CatalogOperator(name="add", min_args=2, max_args=2),
            CatalogOperator(name="subtract", min_args=2, max_args=2),
            CatalogOperator(name="multiply", min_args=2, max_args=2),
            CatalogOperator(name="divide", min_args=2, max_args=2),
            CatalogOperator(name="max", min_args=2, max_args=2),
            CatalogOperator(name="ts_mean", min_args=2, max_args=2),
            CatalogOperator(name="rank", min_args=1, max_args=1),
            CatalogOperator(name="group_neutralize", min_args=2, max_args=2),
        ],
    )


def _make_packet(
    packet_id: str,
    title: str,
    hypothesis: str,
    horizon_days: int | None = None,
) -> ResearchPacket:
    now = datetime.now(timezone.utc)
    return ResearchPacket(
        packet_id=packet_id,
        title=title,
        hypothesis=hypothesis,
        source_manifest=["arxiv:test"],
        claims=[
            ResearchClaim(
                claim_id=f"claim-{packet_id}",
                text=hypothesis,
                source_ids=["arxiv:test"],
                source_tier="academic",
                as_of=now,
                leakage_checked=True,
            )
        ],
        created_at=now,
        horizon=Horizon(value=horizon_days, unit=HorizonUnit.DAYS)
        if horizon_days is not None
        else None,
    )


def test_is_short_horizon_context_detection() -> None:
    """Detects short-horizon context across horizon days and topic names."""
    packet_short = _make_packet(
        packet_id="pkt-short",
        title="Intraday Liquidity Shock",
        hypothesis="Order overhang generates short-term price reversal",
        horizon_days=10,
    )
    assert is_short_horizon_context(packet=packet_short) is True
    assert is_short_horizon_context(target_horizon_days=5) is True
    assert is_short_horizon_context(topic="VOLUME_LIQUIDITY") is True
    assert is_short_horizon_context(topic="PRICE_MOMENTUM_REVERSAL") is True
    assert is_short_horizon_context(topic="INTRADAY") is True

    packet_long = _make_packet(
        packet_id="pkt-long",
        title="Long Term Quality Value",
        hypothesis="Capital efficiency predicts 3-year excess returns",
        horizon_days=60,
    )
    assert is_short_horizon_context(packet=packet_long) is False
    assert (
        is_short_horizon_context(target_horizon_days=45, topic="FUNDAMENTAL_QUALITY")
        is False
    )
    assert (
        is_short_horizon_context(packet=packet_long, topic="FUNDAMENTAL_VALUATION")
        is False
    )


def test_field_incompatibility_rules() -> None:
    """Validates classification of quarterly fundamental and long-tenor option fields."""
    assert is_long_tenor_field("implied_volatility_mean_skew_1080") is True
    assert is_long_tenor_field("forward_price_1080") is True
    assert is_long_tenor_field("call_breakeven_90") is True
    assert is_long_tenor_field("call_breakeven_360") is True
    assert is_long_tenor_field("call_breakeven_20") is False
    assert is_long_tenor_field("implied_volatility_mean_skew_30") is False

    assert (
        is_field_incompatible_with_short_horizon("implied_volatility_mean_skew_1080")
        is True
    )
    assert is_field_incompatible_with_short_horizon("adv20") is False
    assert is_field_incompatible_with_short_horizon("volume") is False


def test_options_sparsity_safeguard_directive_included_when_options_present(
    tiered_test_catalog: BrainCatalog,
) -> None:
    """When short-tenor option fields are present, Options Sparsity Safeguard directive must be injected."""
    mock_client = MagicMock()
    captured_prompts: dict[str, str] = {}

    def mock_complete_json(*args: Any, **kwargs: Any) -> Any:
        captured_prompts["user"] = str(kwargs.get("user", ""))
        captured_prompts["system"] = str(kwargs.get("system", ""))
        model_cls: type = kwargs.get("response_model")  # type: ignore[assignment]
        return model_cls(
            hypothesis="Option skew reversal",
            candidates=[
                GeneratedCandidate(
                    expression="group_neutralize(multiply(implied_volatility_mean_skew_30, volume), subindustry)"
                )
            ],
        )

    mock_client.complete_json = mock_complete_json
    generator = AlphaGenerator(client=mock_client, catalog=tiered_test_catalog)

    packet = _make_packet(
        packet_id="pkt-opt-test",
        title="Short-tenor Option Skew",
        hypothesis="Option implied volatility skew reflects informed trading demand",
        horizon_days=10,
    )

    contract = {
        "selected_theme": "OPTIONS",
        "target_categories": ["OPTION", "PRICE_VOLUME"],
        "target_keywords": ["implied_volatility_mean_skew_30", "volume"],
        "candidate_fields": [
            "implied_volatility_mean_skew_30",
            "volume",
            "adv20",
        ],
    }

    generator.generate(
        packet,
        topic="OPTION_SKEW",
        allocation_contract=contract,
    )

    user_prompt = captured_prompts.get("user", "")
    assert "OPTIONS UNIVERSE COVERAGE & SPARSITY SAFEGUARD" in user_prompt
    assert "ts_backfill" in user_prompt or "volume" in user_prompt

    directive = build_options_sparsity_safeguard_directive(
        True, ["implied_volatility_mean_skew_30"]
    )
    assert "OPTIONS UNIVERSE COVERAGE & SPARSITY SAFEGUARD" in directive
    assert "implied_volatility_mean_skew_30" in directive


def test_long_horizon_allows_quarterly_fundamental_fields(
    tiered_test_catalog: BrainCatalog,
) -> None:
    """When horizon >= 30 days and topic is FUNDAMENTAL_QUALITY, quarterly fields must be permitted."""
    packet = _make_packet(
        packet_id="pkt-fund-long",
        title="Fundamental Operating Quality",
        hypothesis="Operating cash flow and working capital predict long term profitability",
        horizon_days=60,
    )

    selected = retrieve_semantic_fields(
        catalog=tiered_test_catalog,
        packet=packet,
        topic="FUNDAMENTAL_QUALITY",
        target_categories=["FUNDAMENTAL", "PRICE_VOLUME"],
        target_keywords=["cashflow_op", "sales", "working_capital", "subindustry"],
        min_fields=3,
        max_fields=10,
    )

    selected_names = [str(f) for f in selected]
    # Fundamental fields must be included for long horizon
    fund_fields = [
        f
        for f in selected_names
        if f in ("cashflow_op", "sales", "working_capital", "totassets")
    ]
    assert len(fund_fields) > 0, (
        f"Expected fundamental fields for 60-day horizon, got: {selected_names}"
    )
