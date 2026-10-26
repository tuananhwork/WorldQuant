"""Source collection allowlist, snapshot schema, and citation models."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import Field

from brain_research.domain.models_core import StrictModel
from brain_research.domain.models_research import (
    EvidenceQuality,
    ExpectedDirection,
    FalsificationCriterion,
    Horizon,
    HorizonUnit,
    HypothesisContract,
    ResearchClaim,
    ResearchHypothesisPayload,
    ResearchPacket,
)


class MultiFactorCategory(StrEnum):
    """5 diverse multi-factor categories expanding the BRAIN hypothesis space."""

    FUNDAMENTAL_RATIOS = "Fundamental Data & Financial Ratios"
    ANALYST_EARNINGS = "Analyst Estimates & Earnings Momentum"
    VOLUME_VOLATILITY = "Volume & Volatility Dynamics"
    MULTI_TIMEFRAME_TREND = "Multi-Timeframe Trend & Momentum"
    LIQUIDITY_MICROSTRUCTURE = "Liquidity Imbalance & Microstructure Reversal"


MULTI_FACTOR_CATEGORY_SPECS: dict[MultiFactorCategory, dict[str, Any]] = {
    MultiFactorCategory.FUNDAMENTAL_RATIOS: {
        "name": MultiFactorCategory.FUNDAMENTAL_RATIOS.value,
        "description": (
            "Financial statements, balance sheet ratios, asset efficiency, "
            "and valuation multiples"
        ),
        "key_fields": [
            "assets",
            "sales",
            "cash",
            "debt",
            "equity",
            "pb",
            "pe",
            "roic",
            "gross_margin",
        ],
        "operators": ["group_rank", "group_neutralize", "divide", "ts_decay_linear"],
        "hypothesis_template": (
            "Cross-sectional valuation ratios and fundamental capital efficiency "
            "predict long-term equity returns."
        ),
    },
    MultiFactorCategory.ANALYST_EARNINGS: {
        "name": MultiFactorCategory.ANALYST_EARNINGS.value,
        "description": (
            "Analyst earnings estimates, profit margins, EPS expectations, "
            "and earnings momentum"
        ),
        "key_fields": ["eps", "ebit", "ebitda", "net_income", "roe", "roa"],
        "operators": ["ts_delta", "group_rank", "group_neutralize", "ts_decay_linear"],
        "hypothesis_template": (
            "Earnings surprise, profitability metrics, and analyst estimate "
            "revisions generate strong momentum drift."
        ),
    },
    MultiFactorCategory.VOLUME_VOLATILITY: {
        "name": MultiFactorCategory.VOLUME_VOLATILITY.value,
        "description": (
            "Trading volume dynamics, volatility scaling, return dispersion, "
            "and turnover ratios"
        ),
        "key_fields": ["volume", "adv20", "returns", "turnover", "high", "low"],
        "operators": ["ts_std_dev", "stddev", "divide", "multiply", "ts_rank"],
        "hypothesis_template": (
            "Volume shocks and volatility-adjusted returns isolate institutional "
            "accumulation and risk premia."
        ),
    },
    MultiFactorCategory.MULTI_TIMEFRAME_TREND: {
        "name": MultiFactorCategory.MULTI_TIMEFRAME_TREND.value,
        "description": (
            "Multi-horizon trend and momentum signals across 5-day, 20-day, "
            "and 60-day lookbacks"
        ),
        "key_fields": ["close", "returns", "vwap", "open"],
        "operators": ["ts_delta", "ts_rank", "ts_mean", "group_rank"],
        "lookbacks": [5, 20, 60],
        "hypothesis_template": (
            "Cross-sectional momentum integrated across 5-day, 20-day, and 60-day "
            "horizons captures multi-timeframe trend persistence."
        ),
    },
    MultiFactorCategory.LIQUIDITY_MICROSTRUCTURE: {
        "name": MultiFactorCategory.LIQUIDITY_MICROSTRUCTURE.value,
        "description": (
            "Intraday liquidity imbalance, order flow pressure, VWAP divergence, "
            "and short-term reversal"
        ),
        "key_fields": ["close", "open", "vwap", "volume", "turnover", "adv20"],
        "operators": ["subtract", "divide", "group_neutralize", "ts_decay_linear"],
        "hypothesis_template": (
            "Short-term intraday order flow imbalance and VWAP price spreads "
            "predict microstructure mean reversion."
        ),
    },
}


class SourceSpec(StrictModel):
    source_id: str = Field(min_length=1, max_length=128)
    uri: str = Field(min_length=1, max_length=2_048)
    tier: str = Field(min_length=1, max_length=32)
    allowlisted: bool = False
    publication_date: datetime | None = None


class SourceArtifact(StrictModel):
    source_id: str
    uri: str
    tier: str = Field(default="unknown", min_length=1, max_length=32)
    retrieved_at: datetime
    content_type: str
    sha256: str = Field(min_length=64, max_length=64)
    byte_size: int = Field(ge=0)
    publication_date: datetime | None = None
    snapshot_ref: str | None = None
    text: str = ""
    evidence_quality: EvidenceQuality = EvidenceQuality.UNKNOWN


__all__ = [
    "MULTI_FACTOR_CATEGORY_SPECS",
    "MultiFactorCategory",
    "EvidenceQuality",
    "ResearchClaim",
    "ResearchHypothesisPayload",
    "ResearchPacket",
    "HypothesisContract",
    "ExpectedDirection",
    "FalsificationCriterion",
    "Horizon",
    "HorizonUnit",
    "SourceArtifact",
    "SourceSpec",
]
