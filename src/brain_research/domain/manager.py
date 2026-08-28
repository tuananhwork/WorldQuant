"""Research Manager domain models and budget allocation contracts.

Provides data structures for research space prioritization, hypothesis branch
scoring, deterministic budget tracking, factor cartography, and opportunity ranking.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum
from typing import Any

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


class ResearchAction(StrEnum):
    """High-level action decided by the Research Manager."""

    CONTINUE = "CONTINUE"
    EXPLORE_NEW_HYPOTHESIS = "EXPLORE_NEW_HYPOTHESIS"
    DEEPEN_PROMISING_BRANCH = "DEEPEN_PROMISING_BRANCH"
    RUN_ROBUSTNESS = "RUN_ROBUSTNESS"
    RUN_PORTFOLIO_TEST = "RUN_PORTFOLIO_TEST"
    ABANDON_BRANCH = "ABANDON_BRANCH"
    PROMOTE_ALPHA = "PROMOTE_ALPHA"
    TERMINATE = "TERMINATE"


class ResearchBudget(StrictModel):
    """Hard-gated experiment and hypothesis budget tracking."""

    max_total_experiments: int = Field(default=20, ge=1, le=10_000)
    experiments_consumed: int = Field(default=0, ge=0)
    max_hypotheses: int = Field(default=5, ge=1, le=100)
    active_hypotheses_count: int = Field(default=0, ge=0)
    per_hypothesis_budget: int = Field(default=4, ge=1, le=100)
    estimated_experiment_cost: float = Field(default=1.0, ge=0.0)

    @property
    def remaining_experiments(self) -> int:
        return max(0, self.max_total_experiments - self.experiments_consumed)

    @property
    def is_exhausted(self) -> bool:
        return self.remaining_experiments <= 0

    def can_allocate_experiment(self, cost: float = 1.0) -> bool:
        """Deterministic hard gate: LLM or manager cannot bypass total budget."""
        return (self.experiments_consumed + int(cost)) <= self.max_total_experiments

    def can_create_hypothesis(self) -> bool:
        """Deterministic hard gate on maximum hypothesis count."""
        return self.active_hypotheses_count < self.max_hypotheses

    def consume(self, cost: float = 1.0) -> None:
        """Record experiment consumption."""
        object.__setattr__(
            self, "experiments_consumed", self.experiments_consumed + int(cost)
        )


def _default_allocation_id() -> str:
    return f"alloc-{uuid.uuid4().hex[:8]}"


def _default_opportunity_id() -> str:
    return f"opp-{uuid.uuid4().hex[:8]}"


class ResearchOpportunity(StrictModel):
    """Quantified research direction opportunity scored by value & novelty."""

    opportunity_id: str = Field(default_factory=_default_opportunity_id)
    theme: FactorTheme
    title: str
    economic_rationale: str
    candidate_fields: list[str] = Field(default_factory=list)
    suggested_operators: list[str] = Field(default_factory=list)
    target_horizon_days: int = 1
    expected_value: float = Field(default=0.5, ge=0.0, le=1.0)
    expected_information_gain: float = Field(default=0.5, ge=0.0, le=1.0)
    portfolio_orthogonality: float = Field(default=1.0, ge=0.0, le=1.0)
    failure_penalty: float = Field(default=0.0, ge=0.0, le=1.0)
    satiation_penalty: float = Field(default=0.0, ge=0.0, le=1.0)
    score: float = Field(default=0.0, ge=0.0, le=1.0)
    status: str = "OPEN"
    created_at: datetime = Field(default_factory=utc_now)


def compute_effective_independent_count(
    expressions: list[str],
    returns_map: dict[str, Sequence[float]] | None = None,
) -> float:
    """Compute Effective Number of Independent Alphas (N_eff) via PCA Trace Matrix.

    Formula: N_eff = k^2 / sum_{i,j} rho_{i,j}^2
    - If k Alphas are 100% correlated (rho = 1.0), N_eff = 1.0 (no true satiation).
    - If k Alphas are orthogonal (rho = 0.0), N_eff = k (full independent coverage).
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
                    from brain_research.domain.portfolio import PortfolioMatrixEngine

                    rho = PortfolioMatrixEngine._pearson_correlation(
                        list(returns_map[e1]), list(returns_map[e2])
                    )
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
        passed: bool,
        rejection_reasons: list[str] | None = None,
        fields_used: list[str] | None = None,
    ) -> None:
        key = theme.value if isinstance(theme, FactorTheme) else str(theme)
        self.theme_experiment_counts[key] = self.theme_experiment_counts.get(key, 0) + 1
        if passed:
            self.theme_success_counts[key] = self.theme_success_counts.get(key, 0) + 1
        if rejection_reasons:
            existing = self.theme_failure_patterns.get(key, [])
            for reason in rejection_reasons:
                if reason not in existing:
                    existing.append(reason)
            self.theme_failure_patterns[key] = existing
        if fields_used:
            for f in fields_used:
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


class ResearchAllocation(StrictModel):
    """Decision output from Research Manager specifying WHERE to spend budget."""

    allocation_id: str = Field(default_factory=_default_allocation_id)
    action: ResearchAction
    selected_hypothesis_id: str | None = None
    selected_branch_id: str | None = None
    selected_opportunity_id: str | None = None
    selected_theme: str | None = None
    candidate_id: str | None = None
    objective: str = Field(min_length=1, max_length=8_192)
    rationale: str = ""
    priority: int = Field(default=1, ge=1, le=10)
    expected_value: float = Field(default=0.5, ge=0.0, le=1.0)
    expected_information_gain: float = Field(default=0.5, ge=0.0, le=1.0)
    estimated_cost: float = Field(default=1.0, ge=0.0)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class HypothesisScoreCard(StrictModel):
    """Quantitative scoring card for evaluating competing research hypotheses."""

    hypothesis_id: str
    statement: str
    experiments_count: int = 0
    passed_count: int = 0
    best_sharpe: float = 0.0
    best_fitness: float = 0.0
    average_turnover: float = 0.0
    failure_count: int = 0
    failure_patterns: list[str] = Field(default_factory=list)
    remaining_hypothesis_budget: int = 0
    score: float = 0.0
    is_exhausted: bool = False
    is_promising: bool = False
    is_abandoned: bool = False
