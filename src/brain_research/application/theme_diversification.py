"""Theme Diversification & In-Memory Decorrelation Pre-Check.

Implements theme bandit rotation across 84 datasets and pre-check
decorrelation to avoid self-correlation rejections on WorldQuant BRAIN.
"""

from __future__ import annotations

import math
from typing import Any

from brain_research.domain.models import (
    DecorrelationPreCheckResult,
    InvestmentThemeEnum,
)

# Canonical guidance mapping for 8 orthogonal investment themes
THEME_GUIDANCE_CATALOG: dict[InvestmentThemeEnum, dict[str, Any]] = {
    InvestmentThemeEnum.ANALYST_CONSENSUS: {
        "description": (
            "Exploit information asymmetry, analyst herd behavior, and post-revision price drift "
            "following earnings and target price revisions."
        ),
        "target_categories": ["Analyst"],
        "target_keywords": [
            "est_eps",
            "target_price",
            "recommendation",
            "surprise_eps",
            "estimate",
            "analyst",
        ],
    },
    InvestmentThemeEnum.SHORT_INTEREST: {
        "description": (
            "Measure aggregate short interest ratio, options put-call asymmetry, "
            "short selling pressure, and price-volume short squeeze momentum."
        ),
        "target_categories": ["Option", "Price Volume"],
        "target_keywords": [
            "short_interest_ratio",
            "put_call_ratio",
            "options_skew",
            "days_to_cover",
            "volume_imbalance",
        ],
    },
    InvestmentThemeEnum.INSTITUTIONAL_FLOW: {
        "description": (
            "Capture persistent institutional capital accumulation, insider executive conviction signals, "
            "analyst revision consensus, and order flow conviction signals."
        ),
        "target_categories": ["Model", "Fundamental", "Analyst", "Price Volume"],
        "target_keywords": [
            "institution",
            "insider",
            "shares_held",
            "fund_flow",
            "13f",
            "concentration",
            "analyst_consensus",
            "target_price_revision",
            "order_flow",
            "institutional_volume",
            "recommendation_drift",
        ],
    },
    InvestmentThemeEnum.FOOTNOTES_CONSERVATISM: {
        "description": (
            "Detect latent accounting anomalies, accrual quality, revenue conservatism, "
            "and off-balance-sheet commitments."
        ),
        "target_categories": ["Fundamental"],
        "target_keywords": [
            "footnote",
            "lease",
            "pension",
            "restatement",
            "accrual",
            "audit",
            "operating_lease",
        ],
    },
    InvestmentThemeEnum.MARKET_MICROSTRUCTURE: {
        "description": (
            "Capture intraday order flow imbalance, liquidity friction, spread skew, "
            "and asymmetric volatility."
        ),
        "target_categories": ["Price Volume"],
        "target_keywords": [
            "spread",
            "skew",
            "order_flow",
            "vwap",
            "imbalance",
            "realized_volatility",
            "bid_ask",
        ],
    },
    InvestmentThemeEnum.ESG_ALTERNATIVE: {
        "description": (
            "Measure environmental compliance drag, supply chain dependency bottlenecks, "
            "and intangible asset innovation."
        ),
        "target_categories": ["Model", "News", "Social Media"],
        "target_keywords": [
            "carbon",
            "esg",
            "emissions",
            "controversy",
            "supply_chain",
            "patent",
            "ghg",
        ],
    },
    InvestmentThemeEnum.FUNDAMENTAL_QUALITY: {
        "description": (
            "Exploit earnings quality, operating efficiency, return on invested capital, "
            "and robust free cash flow generation."
        ),
        "target_categories": ["Fundamental"],
        "target_keywords": [
            "operating_income",
            "roe",
            "gross_margin",
            "free_cash_flow",
            "quality",
            "ebitda",
            "roic",
        ],
    },
    InvestmentThemeEnum.PRICE_VOLUME_REVERSION: {
        "description": (
            "Exploit short-term behavioral overreaction to liquidity shocks, overnight return gaps, "
            "and volume spikes."
        ),
        "target_categories": ["Price Volume"],
        "target_keywords": [
            "reversion",
            "overnight",
            "turnover",
            "momentum_divergence",
            "range",
            "volume_spike",
        ],
    },
}


class ThemeBanditEngine:
    """Multi-Armed Bandit engine for orthogonal investment theme rotation."""

    def __init__(self, exploration_constant: float = 1.414) -> None:
        self.c = exploration_constant
        self.themes: list[InvestmentThemeEnum] = [
            InvestmentThemeEnum.ANALYST_CONSENSUS,
            InvestmentThemeEnum.SHORT_INTEREST,
            InvestmentThemeEnum.INSTITUTIONAL_FLOW,
            InvestmentThemeEnum.FOOTNOTES_CONSERVATISM,
            InvestmentThemeEnum.MARKET_MICROSTRUCTURE,
            InvestmentThemeEnum.ESG_ALTERNATIVE,
            InvestmentThemeEnum.FUNDAMENTAL_QUALITY,
            InvestmentThemeEnum.PRICE_VOLUME_REVERSION,
        ]
        self.trials: dict[InvestmentThemeEnum, int] = {t: 0 for t in self.themes}
        self.successes: dict[InvestmentThemeEnum, int] = {t: 0 for t in self.themes}
        self.total_reward: dict[InvestmentThemeEnum, float] = {
            t: 0.0 for t in self.themes
        }

    def to_dict(self) -> dict[str, Any]:
        """Serialize bandit state with string theme keys."""
        return {
            "exploration_constant": self.c,
            "trials": {t.value: count for t, count in self.trials.items()},
            "successes": {t.value: count for t, count in self.successes.items()},
            "total_reward": {
                t.value: reward for t, reward in self.total_reward.items()
            },
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ThemeBanditEngine:
        """Deserialize bandit state from dictionary representation."""
        if not data or not isinstance(data, dict):
            return cls()
        c = float(data.get("exploration_constant", 1.414))
        engine = cls(exploration_constant=c)
        raw_trials = data.get("trials", {})
        raw_successes = data.get("successes", {})
        raw_rewards = data.get("total_reward", {})

        if isinstance(raw_trials, dict):
            for t_key, count in raw_trials.items():
                try:
                    theme = cls.normalize_theme(t_key)
                    engine.trials[theme] = int(count)
                except ValueError, TypeError:
                    continue

        if isinstance(raw_successes, dict):
            for t_key, count in raw_successes.items():
                try:
                    theme = cls.normalize_theme(t_key)
                    engine.successes[theme] = int(count)
                except ValueError, TypeError:
                    continue

        if isinstance(raw_rewards, dict):
            for t_key, reward in raw_rewards.items():
                try:
                    theme = cls.normalize_theme(t_key)
                    engine.total_reward[theme] = float(reward)
                except ValueError, TypeError:
                    continue

        return engine

    @staticmethod
    def normalize_theme(theme: InvestmentThemeEnum | str) -> InvestmentThemeEnum:
        """Normalize string name, enum value, or enum instance to InvestmentThemeEnum."""
        if isinstance(theme, InvestmentThemeEnum):
            return theme
        theme_str = str(theme).strip()
        # Try by value
        try:
            return InvestmentThemeEnum(theme_str.lower())
        except ValueError:
            pass
        # Try by enum member name
        try:
            return InvestmentThemeEnum[theme_str.upper()]
        except KeyError:
            pass

        # Robust mapping for FactorTheme & aliases
        alias_norm = theme_str.upper().replace(" ", "_").replace("-", "_")
        aliases: dict[str, InvestmentThemeEnum] = {
            "ANALYST_SENTIMENT": InvestmentThemeEnum.ANALYST_CONSENSUS,
            "ANALYST_CONSENSUS": InvestmentThemeEnum.ANALYST_CONSENSUS,
            "PRICE_MOMENTUM_REVERSAL": InvestmentThemeEnum.PRICE_VOLUME_REVERSION,
            "PRICE_VOLUME_REVERSION": InvestmentThemeEnum.PRICE_VOLUME_REVERSION,
            "VOLUME_LIQUIDITY": InvestmentThemeEnum.MARKET_MICROSTRUCTURE,
            "MARKET_MICROSTRUCTURE": InvestmentThemeEnum.MARKET_MICROSTRUCTURE,
            "FUNDAMENTAL_VALUATION": InvestmentThemeEnum.FUNDAMENTAL_QUALITY,
            "FUNDAMENTAL_QUALITY": InvestmentThemeEnum.FUNDAMENTAL_QUALITY,
            "QUALITY_PROFITABILITY": InvestmentThemeEnum.FUNDAMENTAL_QUALITY,
            "FOOTNOTES_CONSERVATISM": InvestmentThemeEnum.FOOTNOTES_CONSERVATISM,
            "SHORT_INTEREST": InvestmentThemeEnum.SHORT_INTEREST,
            "VOLATILITY_RISK": InvestmentThemeEnum.SHORT_INTEREST,
            "INSTITUTIONAL_FLOW": InvestmentThemeEnum.INSTITUTIONAL_FLOW,
            "ESG_ALTERNATIVE": InvestmentThemeEnum.ESG_ALTERNATIVE,
            "MACRO_CROSS_ASSET": InvestmentThemeEnum.INSTITUTIONAL_FLOW,
        }
        if alias_norm in aliases:
            return aliases[alias_norm]

        raise ValueError(f"Unknown investment theme: {theme}")

    def record_result(
        self,
        theme: InvestmentThemeEnum | str,
        success: bool = True,
        reward: float | None = None,
    ) -> None:
        """Record trial outcome and reward for a theme arm."""
        normalized = self.normalize_theme(theme)
        self.trials[normalized] += 1
        if success:
            self.successes[normalized] += 1

        effective_reward = reward if reward is not None else (1.0 if success else 0.0)
        self.total_reward[normalized] += effective_reward

    def select_next_theme(
        self,
        recent_themes: list[str | InvestmentThemeEnum] | None = None,
    ) -> InvestmentThemeEnum:
        """Select next theme avoiding the 2 most recent themes and balancing UCB1 exploration.

        Avoids the 2 most recent themes to guarantee diversification and signal rotation.
        Prioritizes unexplored themes (cold-start), then maximizes UCB1 score.
        """
        forbidden: set[InvestmentThemeEnum] = set()
        if recent_themes:
            last_two = recent_themes[-2:]
            for rt in last_two:
                try:
                    forbidden.add(self.normalize_theme(rt))
                except ValueError:
                    continue

        eligible = [t for t in self.themes if t not in forbidden]
        # Defensive fallback if all themes somehow forbidden
        if not eligible:
            eligible = list(self.themes)

        # 1. Prioritize unexplored themes (cold start)
        unexplored = [t for t in eligible if self.trials[t] == 0]
        if unexplored:
            return unexplored[0]

        # 2. UCB1 scoring for all eligible explored themes
        total_trials = sum(self.trials.values())
        best_theme = eligible[0]
        best_score = float("-inf")

        for t in eligible:
            n_i = self.trials[t]
            win_rate = self.successes[t] / n_i
            exploration = self.c * math.sqrt(math.log(max(total_trials, 1)) / n_i)
            score = win_rate + exploration
            if score > best_score:
                best_score = score
                best_theme = t

        return best_theme

    def get_theme_guidance(self, theme: InvestmentThemeEnum | str) -> dict[str, Any]:
        """Return economic rationale, target categories, and target keywords for a theme."""
        normalized = self.normalize_theme(theme)
        catalog_entry = THEME_GUIDANCE_CATALOG.get(normalized, {})
        description = catalog_entry.get("description", "")
        categories = list(catalog_entry.get("target_categories", []))
        keywords = list(catalog_entry.get("target_keywords", []))

        return {
            "theme": normalized.value,
            "description": description,
            "economic_rationale": description,
            "target_categories": categories,
            "target_keywords": keywords,
        }


def check_in_memory_decorrelation(
    candidate_fields: list[str],
    submitted_alphas: list[dict[str, Any]],
    max_allowed_jaccard: float = 0.60,
) -> DecorrelationPreCheckResult:
    """Pre-check Jaccard field similarity against submitted alphas in memory.

    Args:
        candidate_fields: Data fields used by the candidate alpha.
        submitted_alphas: Historical submitted alphas with their field sets.
        max_allowed_jaccard: Maximum allowed Jaccard similarity threshold.

    Returns:
        DecorrelationPreCheckResult indicating passed status, maximum similarity,
        and conflict details if any.
    """
    candidate_set = {
        f.strip().lower() for f in candidate_fields if isinstance(f, str) and f.strip()
    }

    if not candidate_set or not submitted_alphas:
        return DecorrelationPreCheckResult(
            passed=True,
            max_jaccard_similarity=0.0,
            correlated_alpha_id=None,
            conflicting_fields=[],
            message="Decorrelation pre-check passed (no candidate fields or no submitted alphas).",
        )

    max_sim: float = 0.0
    worst_alpha_id: str | None = None
    worst_conflicts: list[str] = []

    for submitted in submitted_alphas:
        alpha_id = str(
            submitted.get("alpha_id")
            or submitted.get("id")
            or submitted.get("candidate_id")
            or "unknown"
        )
        raw_fields = (
            submitted.get("fields")
            or submitted.get("candidate_fields")
            or submitted.get("used_fields")
            or submitted.get("data_fields")
            or []
        )
        submitted_set = {
            f.strip().lower() for f in raw_fields if isinstance(f, str) and f.strip()
        }

        intersection = candidate_set & submitted_set
        union = candidate_set | submitted_set
        sim = len(intersection) / len(union) if union else 0.0

        if sim > max_sim:
            max_sim = sim
            worst_alpha_id = alpha_id
            worst_conflicts = list(intersection)

    rounded_sim = round(max_sim, 4)

    if rounded_sim > max_allowed_jaccard:
        return DecorrelationPreCheckResult(
            passed=False,
            max_jaccard_similarity=rounded_sim,
            correlated_alpha_id=worst_alpha_id,
            conflicting_fields=sorted(worst_conflicts),
            message=(
                f"Candidate field Jaccard similarity {rounded_sim:.2f} exceeds threshold "
                f"{max_allowed_jaccard:.2f} with submitted alpha '{worst_alpha_id}'. "
                f"Conflicting fields: {sorted(worst_conflicts)}"
            ),
        )

    return DecorrelationPreCheckResult(
        passed=True,
        max_jaccard_similarity=rounded_sim,
        correlated_alpha_id=worst_alpha_id if rounded_sim > 0 else None,
        conflicting_fields=sorted(worst_conflicts) if rounded_sim > 0 else [],
        message=(
            f"Decorrelation pre-check passed. Max Jaccard similarity {rounded_sim:.2f} "
            f"<= threshold {max_allowed_jaccard:.2f}."
        ),
    )
