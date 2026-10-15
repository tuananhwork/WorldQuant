"""Research Manager domain models and budget allocation contracts.

Provides data structures for research space prioritization, hypothesis branch
scoring, deterministic budget tracking, factor cartography, and opportunity ranking.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import Field, model_validator

from brain_research.domain.cartography import (
    FactorCartography,
    compute_effective_independent_count,
)
from brain_research.domain.models import StrictModel, utc_now

__all__ = [
    "FactorCartography",
    "HypothesisScoreCard",
    "ResearchAction",
    "ResearchAllocation",
    "ResearchBudget",
    "ResearchOpportunity",
    "ResourceAllocation",
    "compute_effective_independent_count",
]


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

    max_total_experiments: int = Field(default=500, ge=1, le=10_000)
    experiments_consumed: int = Field(default=0, ge=0)
    max_hypotheses: int = Field(default=20, ge=1, le=100)
    active_hypotheses_count: int = Field(default=0, ge=0)
    per_hypothesis_budget: int = Field(default=25, ge=1, le=100)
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
    category: str = "general"
    theme: str = "general"
    title: str
    economic_rationale: str
    candidate_fields: list[str] = Field(default_factory=list)
    target_categories: list[str] = Field(default_factory=list)
    target_keywords: list[str] = Field(default_factory=list)
    target_datasets: list[str] = Field(default_factory=list)
    dataset_capabilities_brief: str = ""
    suggested_operators: list[str] = Field(default_factory=list)
    target_horizon_days: int | None = None
    expected_value: float = Field(default=0.5, ge=0.0, le=1.0)
    expected_information_gain: float = Field(default=0.5, ge=0.0, le=1.0)
    portfolio_orthogonality: float = Field(default=1.0, ge=0.0, le=1.0)
    failure_penalty: float = Field(default=0.0, ge=0.0, le=1.0)
    satiation_penalty: float = Field(default=0.0, ge=0.0, le=1.0)
    score: float = Field(default=0.0, ge=0.0, le=1.0)
    status: str = "OPEN"

    @model_validator(mode="before")
    @classmethod
    def _sync_category_and_theme(cls, data: Any) -> Any:
        if isinstance(data, dict):
            cat = data.get("category")
            th = data.get("theme")
            if cat and (not th or th == "general"):
                data["theme"] = cat
            elif th and (not cat or cat == "general"):
                data["category"] = th
        return data
    created_at: datetime = Field(default_factory=utc_now)


class ResourceAllocation(StrictModel):
    """Resource allocation decision for research hypotheses and branches."""

    allocation_id: str = Field(default_factory=_default_allocation_id)
    hypothesis_id: str = Field(min_length=1, max_length=128)
    recommended_action: ResearchAction
    experiment_budget_allocated: int = Field(default=1, ge=0, le=100)
    priority: int = Field(default=1, ge=1, le=10)
    rationale: str = ""
    target_expression: str | None = None
    created_at: datetime = Field(default_factory=utc_now)


class ResearchAllocation(StrictModel):
    """Decision output from Research Manager specifying WHERE to spend budget."""

    allocation_id: str = Field(default_factory=_default_allocation_id)
    action: ResearchAction = Field(default=ResearchAction.CONTINUE)
    selected_hypothesis_id: str | None = None
    selected_branch_id: str | None = None
    selected_opportunity_id: str | None = None
    category: str | None = None
    selected_theme: str | None = None
    candidate_id: str | None = None
    objective: str = Field(default="Research objective", min_length=1, max_length=8_192)
    rationale: str = ""
    priority: int = Field(default=1, ge=1, le=10)
    expected_value: float = Field(default=0.5, ge=0.0, le=1.0)
    expected_information_gain: float = Field(default=0.5, ge=0.0, le=1.0)
    estimated_cost: float = Field(default=1.0, ge=0.0)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="before")
    @classmethod
    def _sync_category_and_theme(cls, data: Any) -> Any:
        if isinstance(data, dict):
            cat = data.get("category")
            theme = data.get("selected_theme")
            if not cat and theme:
                data["category"] = theme
            elif not theme and cat:
                data["selected_theme"] = cat
        return data


class HypothesisScoreCard(StrictModel):
    """Quantitative scoring card for evaluating competing research hypotheses."""

    hypothesis_id: str
    statement: str = ""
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
