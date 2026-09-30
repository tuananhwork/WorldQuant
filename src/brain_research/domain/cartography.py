"""Factor Cartography and taxonomy domain models.

Provides factor taxonomy, theme exposure tracking, archetype extraction,
effective independent alpha count calculation, and saturation detection.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum

from pydantic import Field

from brain_research.domain.models import StrictModel, utc_now


class FactorTheme(StrEnum):
    """High-level economic quantitative factor categories."""

    PRICE_MOMENTUM_REVERSAL = "PRICE_MOMENTUM_REVERSAL"
    VOLUME_LIQUIDITY = "VOLUME_LIQUIDITY"
    FUNDAMENTAL_VALUATION = "FUNDAMENTAL_VALUATION"
    QUALITY_PROFITABILITY = "QUALITY_PROFITABILITY"
    ANALYST_SENTIMENT = "ANALYST_SENTIMENT"
    VOLATILITY_RISK = "VOLATILITY_RISK"
    MACRO_CROSS_ASSET = "MACRO_CROSS_ASSET"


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

    theme_experiment_counts: dict[str, int] = Field(default_factory=dict)
    theme_success_counts: dict[str, int] = Field(default_factory=dict)
    theme_unknown_counts: dict[str, int] = Field(default_factory=dict)
    theme_failure_patterns: dict[str, list[str]] = Field(default_factory=dict)
    sub_theme_coverage: dict[str, int] = Field(default_factory=dict)
    archetype_coverage: dict[str, int] = Field(default_factory=dict)
    theme_portfolio_counts: dict[str, int] = Field(default_factory=dict)
    theme_promoted_expressions: dict[str, list[str]] = Field(default_factory=dict)
    explored_field_tokens: list[str] = Field(default_factory=list)
    anti_patterns: list[str] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=utc_now)

    def record_experiment(
        self,
        theme: FactorTheme | str,
        passed: bool | None,
        rejection_reasons: list[str] | None = None,
        fields_used: list[str] | None = None,
    ) -> None:
        key = theme.value if isinstance(theme, FactorTheme) else str(theme)
        if passed is True:
            self.theme_experiment_counts[key] = (
                self.theme_experiment_counts.get(key, 0) + 1
            )
            self.theme_success_counts[key] = self.theme_success_counts.get(key, 0) + 1
        elif passed is False:
            self.theme_experiment_counts[key] = (
                self.theme_experiment_counts.get(key, 0) + 1
            )
        else:
            self.theme_unknown_counts[key] = self.theme_unknown_counts.get(key, 0) + 1
        if rejection_reasons:
            existing = self.theme_failure_patterns.get(key, [])
            for reason in rejection_reasons:
                if reason not in existing:
                    existing.append(reason)
            self.theme_failure_patterns[key] = existing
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

    def get_failure_rate(self, theme: FactorTheme | str) -> float:
        key = theme.value if isinstance(theme, FactorTheme) else str(theme)
        total = self.theme_experiment_counts.get(key, 0)
        if total == 0:
            return 0.0
        success = self.theme_success_counts.get(key, 0)
        return max(0.0, (total - success) / total)

    def get_experiment_count(self, theme: FactorTheme | str) -> int:
        key = theme.value if isinstance(theme, FactorTheme) else str(theme)
        return self.theme_experiment_counts.get(key, 0)

    def record_promoted_alpha(
        self, theme: FactorTheme | str, expression: str | None = None
    ) -> None:
        """Record an alpha successfully promoted into the portfolio."""
        key = theme.value if isinstance(theme, FactorTheme) else str(theme)
        self.theme_portfolio_counts[key] = self.theme_portfolio_counts.get(key, 0) + 1
        if expression:
            exprs = self.theme_promoted_expressions.get(key, [])
            if expression not in exprs:
                exprs.append(expression)
            self.theme_promoted_expressions[key] = exprs
        self.updated_at = utc_now()

    def get_portfolio_count(self, theme: FactorTheme | str) -> int:
        key = theme.value if isinstance(theme, FactorTheme) else str(theme)
        return self.theme_portfolio_counts.get(key, 0)

    def get_effective_portfolio_count(
        self,
        theme: FactorTheme | str,
        returns_map: dict[str, Sequence[float]] | None = None,
    ) -> float:
        """Return Effective Independent Alphas count N_eff for a theme."""
        key = theme.value if isinstance(theme, FactorTheme) else str(theme)
        exprs = self.theme_promoted_expressions.get(key, [])
        if not exprs:
            return float(self.theme_portfolio_counts.get(key, 0))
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
    def get_sub_theme(cls, expression: str) -> str:
        """Infer sub-theme classification from expression tokens."""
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
    def infer_theme(cls, expression: str) -> str:
        """Infer primary FactorTheme string from expression."""
        sub = cls.get_sub_theme(expression)
        if sub in {"valuation_ratios"}:
            return FactorTheme.FUNDAMENTAL_VALUATION.value
        elif sub in {"quality_profitability"}:
            return FactorTheme.QUALITY_PROFITABILITY.value
        elif sub in {"volume_liquidity"}:
            return FactorTheme.VOLUME_LIQUIDITY.value
        elif sub in {"volatility_risk"}:
            return FactorTheme.VOLATILITY_RISK.value
        elif sub in {"analyst_sentiment"}:
            return FactorTheme.ANALYST_SENTIMENT.value
        return FactorTheme.PRICE_MOMENTUM_REVERSAL.value

    def record_expression_exposure(
        self, expression: str, theme: FactorTheme | str | None = None
    ) -> None:
        """Record portfolio exposure for an expression across primary, sub-theme, and archetype."""
        key = (
            theme.value
            if isinstance(theme, FactorTheme)
            else (str(theme) if theme else self.infer_theme(expression))
        )
        arch = self.get_archetype(expression)
        sub = self.get_sub_theme(expression)

        self.sub_theme_coverage[sub] = self.sub_theme_coverage.get(sub, 0) + 1
        self.archetype_coverage[arch] = self.archetype_coverage.get(arch, 0) + 1
        self.record_promoted_alpha(key, expression=expression)

    @property
    def saturated_themes(self) -> list[str]:
        """Return list of saturated factor themes based on sample size and failure rate.

        A theme is saturated if:
        - Experiment count N >= 20
        - Failure rate >= 0.85
        - Theme experiment count accounts for at least 30% of total experiments OR count >= 20
        """
        total_experiments = sum(self.theme_experiment_counts.values())
        saturated: list[str] = []
        for theme_key, count in self.theme_experiment_counts.items():
            if count < 20:
                continue
            fail_rate = self.get_failure_rate(theme_key)
            if fail_rate < 0.85:
                continue
            ratio = (count / total_experiments) if total_experiments > 0 else 0.0
            if ratio >= 0.30 or count >= 20:
                saturated.append(theme_key)
        return sorted(saturated)

    def get_theme_saturation_score(self, theme: FactorTheme | str) -> float:
        """Return theme saturation score in [0.0, 1.0] with N>=20 capacity."""
        key = theme.value if isinstance(theme, FactorTheme) else str(theme)
        count = self.get_portfolio_count(key)
        total_promoted = sum(self.theme_portfolio_counts.values())

        if count < 20:
            return round(max(0.0, (count / 20.0) * 0.50), 4)

        if total_promoted == 0:
            return round(min(1.0, count / 20.0), 4)

        ratio = count / total_promoted
        if count >= 20 and ratio >= 0.40:
            return round(min(1.0, max(0.60, ratio * 1.5)), 4)
        return round(max(0.0, count / 20.0), 4)

    def is_theme_saturated(
        self, theme: FactorTheme | str, saturation_threshold: float = 0.60
    ) -> bool:
        """Return True if theme has reached portfolio saturation."""
        key = theme.value if isinstance(theme, FactorTheme) else str(theme)
        if self.get_portfolio_count(key) < 20 and self.get_experiment_count(key) < 20:
            return False
        return self.get_theme_saturation_score(theme) >= saturation_threshold
