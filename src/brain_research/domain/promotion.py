"""Alpha Promotion Policy and multi-stage lifecycle verification.

Guarantees that an alpha is never promoted directly from a single baseline pass.
Requires passing all gates:
BASIC_PASS -> PROMISING -> ROBUST -> PORTFOLIO_CANDIDATE -> PROMOTED.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import Field

from brain_research.config import Settings
from brain_research.domain.models import (
    AlphaCandidate,
    EvaluationDecision,
    EvidenceProvenance,
    Experiment,
    ResearchPacket,
    StrictModel,
    utc_now,
)
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
from brain_research.domain.portfolio import CapabilityStatus, PortfolioAssessment
from brain_research.domain.robustness import RobustnessReport, RobustnessStatus


class PromotionStage(StrEnum):
    """Sequential stages of alpha maturity toward promotion and submission."""

    UNASSESSED = "UNASSESSED"
    BASIC_PASS = "BASIC_PASS"
    PROMISING = "PROMISING"
    ROBUST = "ROBUST"
    PORTFOLIO_CANDIDATE = "PORTFOLIO_CANDIDATE"
    CONDITIONAL_PORTFOLIO_CANDIDATE = "CONDITIONAL_PORTFOLIO_CANDIDATE"
    PROMOTED = "PROMOTED"
    SUBMITTED = "SUBMITTED"
    REJECTED = "REJECTED"


class PromotionDecision(StrictModel):
    """Formal audit decision certifying whether an alpha qualifies for promotion."""

    candidate_id: str = Field(min_length=1, max_length=128)
    expression: str = Field(min_length=1, max_length=16_384)
    stage: PromotionStage
    promoted: bool = False
    rejection_reasons: list[str] = Field(default_factory=list)
    passed_gates: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    summary: str = ""
    evaluated_at: datetime = Field(default_factory=utc_now)


class AlphaPromotionPolicy(StrictModel):
    """Deterministic multi-stage promotion gate policy."""

    min_sharpe: float = Field(
        default_factory=lambda: resolve_policy_thresholds().min_sharpe
    )
    min_fitness: float = Field(
        default_factory=lambda: resolve_policy_thresholds().min_fitness
    )
    max_turnover: float = Field(
        default_factory=lambda: resolve_policy_thresholds().max_turnover
    )
    require_robustness: bool = True
    require_portfolio_novelty: bool = True
    min_robustness_confidence: float = 0.70
    min_deflated_sharpe_ratio: float = 0.85
    max_portfolio_correlation: float = 0.50
    min_structural_novelty: float = 0.50
    min_marginal_sharpe_gain: float = 0.0
    allow_diversifying_promotion: bool = True
    require_authoritative_holdout: bool = True
    allow_legacy_fixture_promotion: bool = False

    @classmethod
    def from_settings(cls, settings: Settings) -> AlphaPromotionPolicy:
        kwargs: dict[str, Any] = {}
        if settings.evaluation_min_sharpe is not None:
            kwargs["min_sharpe"] = settings.evaluation_min_sharpe
        if settings.evaluation_min_fitness is not None:
            kwargs["min_fitness"] = settings.evaluation_min_fitness
        if settings.evaluation_max_turnover is not None:
            kwargs["max_turnover"] = settings.evaluation_max_turnover
        if hasattr(settings, "evaluation_optimal_correlation"):
            kwargs["max_portfolio_correlation"] = (
                settings.evaluation_optimal_correlation
            )
        elif hasattr(settings, "evaluation_max_correlation"):
            kwargs["max_portfolio_correlation"] = settings.evaluation_max_correlation
        if hasattr(settings, "promotion_require_authoritative_holdout"):
            kwargs["require_authoritative_holdout"] = getattr(
                settings, "promotion_require_authoritative_holdout"
            )
        elif getattr(settings, "wqb_adapter_mode", None) == "direct_api":
            kwargs["require_authoritative_holdout"] = False
        return cls(**kwargs)

    def evaluate_promotion(
        self,
        *,
        candidate: AlphaCandidate,
        evaluation: EvaluationDecision | None,
        robustness: RobustnessReport | None = None,
        portfolio: PortfolioAssessment | None = None,
        experiments: list[Experiment] | None = None,
        research_packet: ResearchPacket | None = None,
    ) -> PromotionDecision:
        """Evaluate candidate against all sequential promotion stages."""
        reasons: list[str] = []
        # Research provenance is evaluated first so synthetic fallback cannot be
        # obscured by a later metric/holdout failure.
        if research_packet is not None and not research_packet.sufficient_for_promotion:
            return PromotionDecision(
                candidate_id=candidate.candidate_id,
                expression=candidate.expression,
                stage=PromotionStage.REJECTED,
                rejection_reasons=["INSUFFICIENT_RESEARCH_EVIDENCE:SYNTHETIC_FALLBACK"],
                summary="Rejected: synthetic fallback research is exploration-only",
            )
        if self.require_authoritative_holdout and (
            evaluation is None
            or evaluation.provenance != EvidenceProvenance.AUTHORITATIVE
            or evaluation.metrics_source != "worldquant_api"
            or evaluation.fitness_mode.value != "EMPIRICAL"
            or not evaluation.metric_sets
            or not any(key in evaluation.metric_sets for key in ("test", "os"))
            or not any(key in evaluation.metric_sets for key in ("train", "is"))
            or (evaluation.metric_sets.get("train") or evaluation.metric_sets.get("is"))
            == (evaluation.metric_sets.get("test") or evaluation.metric_sets.get("os"))
            or not evaluation.train_dataset_id
            or not evaluation.test_dataset_id
            or evaluation.train_dataset_id == evaluation.test_dataset_id
        ):
            return PromotionDecision(
                candidate_id=candidate.candidate_id,
                expression=candidate.expression,
                stage=PromotionStage.REJECTED,
                promoted=False,
                rejection_reasons=["MISSING_AUTHORITATIVE_DISTINCT_HOLDOUT"],
                summary="Rejected: authoritative distinct train/test evidence is required",
            )
        passed_gates: list[str] = []
        current_stage = PromotionStage.UNASSESSED

        # 1. Gate: BASIC_PASS (evaluation decision exists and passed)
        if evaluation is None or not evaluation.passed:
            eval_reasons = (
                evaluation.rejection_reasons if evaluation else ["NO_EVALUATION"]
            )
            reasons.extend(eval_reasons)
            return PromotionDecision(
                candidate_id=candidate.candidate_id,
                expression=candidate.expression,
                stage=PromotionStage.REJECTED,
                promoted=False,
                rejection_reasons=reasons,
                passed_gates=passed_gates,
                summary=f"Rejected at Basic Evaluation gate: {'; '.join(reasons)}",
            )
        passed_gates.append("BASIC_PASS")
        current_stage = PromotionStage.BASIC_PASS

        # Check basic metrics
        sharpe = evaluation.scorecard.get("sharpe", 0.0)
        fitness = evaluation.scorecard.get("fitness")
        turnover = evaluation.scorecard.get("turnover", 0.0)

        if sharpe < self.min_sharpe:
            reasons.append(f"SHARPE_BELOW_MIN:{sharpe:.2f}<{self.min_sharpe:.2f}")
        if fitness is not None and fitness < self.min_fitness:
            reasons.append(f"FITNESS_BELOW_MIN:{fitness:.2f}<{self.min_fitness:.2f}")
        if turnover > self.max_turnover and turnover > 0.0:
            reasons.append(
                f"TURNOVER_EXCEEDS_MAX:{turnover:.2f}>{self.max_turnover:.2f}"
            )

        if reasons:
            return PromotionDecision(
                candidate_id=candidate.candidate_id,
                expression=candidate.expression,
                stage=PromotionStage.REJECTED,
                promoted=False,
                rejection_reasons=reasons,
                passed_gates=passed_gates,
                summary=f"Rejected at Metric Thresholds: {'; '.join(reasons)}",
            )

        passed_gates.append("METRIC_THRESHOLDS_PASSED")
        current_stage = PromotionStage.PROMISING

        # 2. Gate: ROBUST (Robustness Intelligence Report)
        if self.require_robustness:
            if robustness is None:
                reasons.append("MISSING_ROBUSTNESS_REPORT")
            elif robustness.status != RobustnessStatus.ROBUST:
                reasons.append(f"ROBUSTNESS_FAILED:{robustness.status.value}")
            elif robustness.confidence < self.min_robustness_confidence:
                reasons.append(
                    f"ROBUSTNESS_CONFIDENCE_LOW:{robustness.confidence:.2f}<"
                    f"{self.min_robustness_confidence:.2f}"
                )
            elif robustness.deflated_sharpe_ratio < self.min_deflated_sharpe_ratio:
                reasons.append(
                    f"DSR_BELOW_MIN:{robustness.deflated_sharpe_ratio:.2f}<"
                    f"{self.min_deflated_sharpe_ratio:.2f}"
                )
            elif robustness.parameter_cliff_detected:
                reasons.append("PARAMETER_CLIFF_OVERFIT_DETECTED")

            if any(
                r.startswith("ROBUSTNESS_")
                or r.startswith("DSR_")
                or r.startswith("PARAMETER_CLIFF_")
                or r == "MISSING_ROBUSTNESS_REPORT"
                for r in reasons
            ):
                return PromotionDecision(
                    candidate_id=candidate.candidate_id,
                    expression=candidate.expression,
                    stage=current_stage,
                    promoted=False,
                    rejection_reasons=reasons,
                    passed_gates=passed_gates,
                    summary=f"Held at Promising stage: {'; '.join(reasons)}",
                )
            passed_gates.append("ROBUSTNESS_PASSED")
            current_stage = PromotionStage.ROBUST

        # 3. Gate: PORTFOLIO_CANDIDATE (Structural Novelty & Diversification)
        if self.require_portfolio_novelty:
            if portfolio is None:
                reasons.append("MISSING_PORTFOLIO_ASSESSMENT")
            else:
                if (
                    not portfolio.is_structurally_novel
                    or portfolio.structural_novelty_score < self.min_structural_novelty
                ):
                    reasons.append("FAILED_PORTFOLIO_STRUCTURAL_NOVELTY")

                max_corr_val = (
                    portfolio.max_absolute_correlation
                    if portfolio.max_absolute_correlation is not None
                    else portfolio.max_correlation
                )
                if (
                    max_corr_val is not None
                    and max_corr_val > self.max_portfolio_correlation
                ):
                    reasons.append(
                        f"PORTFOLIO_CORRELATION_EXCEEDS_MAX:{max_corr_val:.2f}>{self.max_portfolio_correlation:.2f}"
                    )
                if portfolio.marginal_sharpe_gain < self.min_marginal_sharpe_gain:
                    reasons.append(
                        f"NEGATIVE_MARGINAL_SHARPE_GAIN:{portfolio.marginal_sharpe_gain:.3f}<{self.min_marginal_sharpe_gain:.2f}"
                    )

            if any(
                r.startswith("FAILED_PORTFOLIO")
                or r.startswith("PORTFOLIO_CORRELATION")
                or r.startswith("NEGATIVE_MARGINAL")
                or r == "MISSING_PORTFOLIO_ASSESSMENT"
                for r in reasons
            ):
                return PromotionDecision(
                    candidate_id=candidate.candidate_id,
                    expression=candidate.expression,
                    stage=current_stage,
                    promoted=False,
                    rejection_reasons=reasons,
                    passed_gates=passed_gates,
                    summary=f"Held at Robust stage: {'; '.join(reasons)}",
                )
            passed_gates.append("PORTFOLIO_NOVELTY_PASSED")
            if (
                portfolio
                and portfolio.correlation_status == CapabilityStatus.LOCAL_APPROXIMATION
            ):
                current_stage = PromotionStage.CONDITIONAL_PORTFOLIO_CANDIDATE
            else:
                current_stage = PromotionStage.PORTFOLIO_CANDIDATE

        # All sequential gates passed -> Promote!
        confidence = (
            robustness.confidence
            if (robustness and hasattr(robustness, "confidence"))
            else 0.90
        )
        return PromotionDecision(
            candidate_id=candidate.candidate_id,
            expression=candidate.expression,
            stage=PromotionStage.PROMOTED,
            promoted=True,
            rejection_reasons=[],
            passed_gates=passed_gates,
            confidence=confidence,
            summary=(
                f"Promoted to portfolio candidate: Sharpe={sharpe:.2f}, "
                f"Stage={current_stage.value}."
            ),
        )
