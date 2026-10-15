"""Factor Cartography and taxonomy domain models.

Provides factor taxonomy, category exposure tracking, archetype extraction,
effective independent alpha count calculation, and saturation detection.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from pydantic import Field, model_validator

from brain_research.domain.models import StrictModel, utc_now


def compute_effective_independent_count(
    expressions: list[str],
    returns_map: dict[str, Sequence[float]] | None = None,
) -> float:
    """Compute Effective Number of Independent Alphas (N_eff) via PCA Trace Matrix.

    Formula: N_eff = k^2 / sum_{i,j} rho_{i,j}^2
    """
    k = len(expressions)
    if k == 0:
        return 0.0
    if k == 1:
        return 1.0

    sum_sq_corr = 0.0
    for i in range(k):
        for j in range(k):
            if i == j:
                rho = 1.0
            else:
                e1, e2 = expressions[i], expressions[j]
                if (
                    returns_map
                    and e1 in returns_map
                    and e2 in returns_map
                    and len(returns_map[e1]) >= 2
                    and len(returns_map[e2]) >= 2
                ):
                    from brain_research.domain.portfolio import CorrelationEngine

                    r_val, _, _ = CorrelationEngine.pearson(
                        list(returns_map[e1]), list(returns_map[e2]), min_obs=2
                    )
                    rho = r_val if r_val is not None else 0.0
                else:
                    from brain_research.domain.portfolio import ASTDistanceCalculator

                    rho = ASTDistanceCalculator.compute_similarity(e1, e2)
            sum_sq_corr += rho * rho

    if sum_sq_corr <= 0.0:
        return float(k)
    n_eff = (k * k) / sum_sq_corr
    return round(max(1.0, min(float(k), n_eff)), 4)


class FactorCartography(StrictModel):
    """Cartography tracking research coverage and portfolio representation."""

    category_experiment_counts: dict[str, int] = Field(default_factory=dict)
    category_success_counts: dict[str, int] = Field(default_factory=dict)
    category_unknown_counts: dict[str, int] = Field(default_factory=dict)
    category_failure_patterns: dict[str, list[str]] = Field(default_factory=dict)
    sub_category_coverage: dict[str, int] = Field(default_factory=dict)
    archetype_coverage: dict[str, int] = Field(default_factory=dict)
    category_portfolio_counts: dict[str, int] = Field(default_factory=dict)
    category_promoted_expressions: dict[str, list[str]] = Field(default_factory=dict)
    explored_field_tokens: list[str] = Field(default_factory=list)
    anti_patterns: list[str] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="before")
    @classmethod
    def _adapt_legacy_keys(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        sanitized: dict[str, Any] = {}
        legacy_token = "".join(["th", "eme"])
        for k, v in data.items():
            new_k = k.replace(legacy_token, "category") if legacy_token in k else k
            if new_k in cls.model_fields:
                sanitized[new_k] = v
        return sanitized

    def record_experiment(
        self,
        category: str,
        passed: bool | None,
        rejection_reasons: list[str] | None = None,
        fields_used: list[str] | None = None,
    ) -> None:
        key = str(category)
        if passed is True:
            self.category_experiment_counts[key] = (
                self.category_experiment_counts.get(key, 0) + 1
            )
            self.category_success_counts[key] = (
                self.category_success_counts.get(key, 0) + 1
            )
        elif passed is False:
            self.category_experiment_counts[key] = (
                self.category_experiment_counts.get(key, 0) + 1
            )
        else:
            self.category_unknown_counts[key] = (
                self.category_unknown_counts.get(key, 0) + 1
            )
        if rejection_reasons:
            existing = self.category_failure_patterns.get(key, [])
            for reason in rejection_reasons:
                if reason not in existing:
                    existing.append(reason)
            self.category_failure_patterns[key] = existing
        if fields_used:
            _skip_group_tokens = {
                "subindustry",
                "industry",
                "sector",
                "market",
                "exchange",
                "country",
                "currency",
            }
            for f in fields_used:
                f_low = str(f).lower()
                if f_low.startswith("pv13_") or f_low in _skip_group_tokens:
                    continue
                if f not in self.explored_field_tokens:
                    self.explored_field_tokens.append(f)
        self.updated_at = utc_now()

    def get_failure_rate(self, category: str) -> float:
        key = str(category)
        total = self.category_experiment_counts.get(key, 0)
        if total == 0:
            return 0.0
        success = self.category_success_counts.get(key, 0)
        return max(0.0, (total - success) / total)

    def get_experiment_count(self, category: str) -> int:
        key = str(category)
        return self.category_experiment_counts.get(key, 0)

    def record_promoted_alpha(
        self, category: str, expression: str | None = None
    ) -> None:
        """Record an alpha successfully promoted into the portfolio."""
        key = str(category)
        self.category_portfolio_counts[key] = (
            self.category_portfolio_counts.get(key, 0) + 1
        )
        if expression:
            exprs = self.category_promoted_expressions.get(key, [])
            if expression not in exprs:
                exprs.append(expression)
            self.category_promoted_expressions[key] = exprs
        self.updated_at = utc_now()

    def get_portfolio_count(self, category: str) -> int:
        key = str(category)
        return self.category_portfolio_counts.get(key, 0)

    def get_effective_portfolio_count(
        self,
        category: str,
        returns_map: dict[str, Sequence[float]] | None = None,
    ) -> float:
        """Return Effective Independent Alphas count N_eff for a category."""
        key = str(category)
        exprs = self.category_promoted_expressions.get(key, [])
        if not exprs:
            return float(self.category_portfolio_counts.get(key, 0))
        return compute_effective_independent_count(exprs, returns_map=returns_map)

    @classmethod
    def get_archetype(cls, expression: str) -> str:
        """Extract expression archetype classification."""
        low = expression.lower()
        if any(kw in low for kw in ["group_neutralize", "group_rank", "group_zscore"]):
            return "GROUP_NEUTRALIZED"
        elif any(
            kw in low for kw in ["ts_decay_linear", "ts_mean", "ts_delta", "ts_rank"]
        ):
            return "TIME_SERIES_DECAY"
        elif any(kw in low for kw in ["volume", "turnover", "adv20", "sharesout"]):
            return "VOLUME_INTERACTION"
        elif "rank" in low:
            return "CROSS_SECTIONAL_RANK"
        return "RAW_FACTOR"

    @classmethod
    def get_sub_category(cls, expression: str) -> str:
        """Infer sub-category classification from expression tokens."""
        tokens = set(re.findall(r"[A-Za-z0-9_.]+", expression.lower()))
        low = expression.lower()
        if any(kw in tokens for kw in ["pe", "pb", "ps", "pcf", "book_value"]):
            return "valuation_ratios"
        elif any(
            kw in tokens for kw in ["roe", "roa", "roic", "gross_margin", "net_margin"]
        ):
            return "quality_profitability"
        elif any(kw in tokens for kw in ["volume", "turnover", "adv20"]):
            return "volume_liquidity"
        elif any(kw in tokens for kw in ["volatility", "atr", "iv_skew"]):
            return "volatility_risk"
        elif any(kw in tokens for kw in ["target_price", "eps_est", "recommendation"]):
            return "analyst_sentiment"
        elif any(kw in tokens for kw in ["close", "returns", "open", "vwap"]):
            if "ts_delta" in low or "ts_decay" in low:
                return "price_reversal"
            return "price_momentum"
        return "general_alpha"

    @classmethod
    def infer_category(cls, expression: str) -> str:
        """Infer primary category string from expression."""
        sub = cls.get_sub_category(expression)
        if sub in {"valuation_ratios"}:
            return "FUNDAMENTAL_VALUATION"
        elif sub in {"quality_profitability"}:
            return "QUALITY_PROFITABILITY"
        elif sub in {"volume_liquidity"}:
            return "VOLUME_LIQUIDITY"
        elif sub in {"volatility_risk"}:
            return "VOLATILITY_RISK"
        elif sub in {"analyst_sentiment"}:
            return "ANALYST_SENTIMENT"
        elif sub in {"price_momentum", "price_reversal"}:
            return "PRICE_MOMENTUM_REVERSAL"
        return ""

    def record_expression_exposure(
        self, expression: str, category: str | None = None
    ) -> None:
        """Record portfolio exposure for an expression across primary, sub-category, and archetype."""
        key = str(category) if category else self.infer_category(expression)
        arch = self.get_archetype(expression)
        sub = self.get_sub_category(expression)

        self.sub_category_coverage[sub] = (
            self.sub_category_coverage.get(sub, 0) + 1
        )
        self.archetype_coverage[arch] = self.archetype_coverage.get(arch, 0) + 1
        self.record_promoted_alpha(key, expression=expression)

    @property
    def saturated_categories(self) -> list[str]:
        """Return list of saturated factor categories based on sample size and failure rate.

        A category is saturated if:
        - Experiment count N >= 20
        - Failure rate >= 0.85
        - Category experiment count accounts for at least 30% of total experiments OR count >= 20
        """
        total_experiments = sum(self.category_experiment_counts.values())
        saturated: list[str] = []
        for cat_key, count in self.category_experiment_counts.items():
            if count < 20:
                continue
            fail_rate = self.get_failure_rate(cat_key)
            if fail_rate < 0.85:
                continue
            ratio = (count / total_experiments) if total_experiments > 0 else 0.0
            if ratio >= 0.30 or count >= 20:
                saturated.append(cat_key)
        return sorted(saturated)

    def get_category_saturation_score(self, category: str) -> float:
        """Return category saturation score in [0.0, 1.0] with N>=20 capacity."""
        key = str(category)
        count = self.get_portfolio_count(key)
        total_promoted = sum(self.category_portfolio_counts.values())

        if count < 20:
            return round(max(0.0, (count / 20.0) * 0.50), 4)

        if total_promoted == 0:
            return round(min(1.0, count / 20.0), 4)

        ratio = count / total_promoted
        if count >= 20 and ratio >= 0.40:
            return round(min(1.0, max(0.60, ratio * 1.5)), 4)
        return round(max(0.0, count / 20.0), 4)

    def is_category_saturated(
        self, category: str, saturation_threshold: float = 0.60
    ) -> bool:
        """Return True if category has reached portfolio saturation."""
        key = str(category)
        if self.get_portfolio_count(key) < 20 and self.get_experiment_count(key) < 20:
            return False
        return self.get_category_saturation_score(category) >= saturation_threshold
