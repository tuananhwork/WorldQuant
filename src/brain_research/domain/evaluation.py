"""Versioned evaluation policy for simulation and submission gates."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field

from brain_research.domain.evaluation_submission import (
    EvaluationPolicy,
    evaluate_simulation,
    evaluate_submission_qualification,
)
from brain_research.domain.models_core import (
    StrictModel,
    utc_now,
)

__all__ = [
    "EvaluationPolicy",
    "ScreeningEvaluationPolicy",
    "SubperiodPerformance",
    "ComponentAttribution",
    "DiagnosticReport",
    "evaluate_simulation",
    "evaluate_submission_qualification",
]


class ScreeningEvaluationPolicy(EvaluationPolicy):
    """Relaxed evaluation policy for Stage 1 screening (Fast Test).

    Screening phase filters out clear junk alphas (e.g. Sharpe < 0.8 or Turnover > 0.9)
    while being more permissive to avoid false negatives on promising candidates.
    """

    version: str = Field(default="v1-screening", min_length=1, max_length=128)
    min_sharpe: float | None = 0.8
    max_turnover: float | None = 0.9
    reject_grades: list[str] = Field(default_factory=list)


class SubperiodPerformance(StrictModel):
    """Sub-period cycle stability metrics (yearly stats, decay rate, spike detection)."""

    yearly_sharpe: dict[str, float] = Field(default_factory=dict)
    positive_years_ratio: float = 0.0
    prior_sharpe: float = 0.0
    recent_sharpe: float = 0.0
    decay_rate: float = 0.0
    stability_flag: str = "STATIONARY_SIGNAL"
    details: str = ""
    monthly_pnl: list[float] = Field(default_factory=list)


class ComponentAttribution(StrictModel):
    """Attribution and role classification for a decomposed sub-expression."""

    component_expression: str
    role: str = "Core Alpha Driver"
    turnover_contribution: float = 0.0
    sharpe_contribution: float = 0.0
    is_fault_culprit: bool = False
    fault_reason: str | None = None
    actionable_prescription: str | None = None


class DiagnosticReport(StrictModel):
    """Micro-quantitative diagnostic report attributing failure and cycle stability."""

    candidate_id: str
    expression: str
    sub_components: list[str] = Field(default_factory=list)
    component_attributions: list[ComponentAttribution] = Field(default_factory=list)
    subperiod_performance: SubperiodPerformance | None = None
    fault_culprit: str | None = None
    fault_reason: str | None = None
    root_cause_attribution: str = ""
    stability_flag: str = "STATIONARY_SIGNAL"
    stability_summary: str = ""
    actionable_prescription: str = ""
    formatted_report: str = ""
    created_at: datetime = Field(default_factory=utc_now)

    def model_post_init(self, __context: Any) -> None:
        if not self.formatted_report:
            object.__setattr__(self, "formatted_report", self.format_markdown())

    def format_markdown(self) -> str:
        lines = [
            "QUANTITATIVE DIAGNOSTIC REPORT:",
            f"- Root-cause attribution: {self.root_cause_attribution or 'None detected.'}",
            f"- Stability flag: {self.stability_flag}"
            + (f" ({self.stability_summary})" if self.stability_summary else ""),
            f"- Actionable prescription: {self.actionable_prescription or 'None required.'}",
        ]
        return "\n".join(lines)
