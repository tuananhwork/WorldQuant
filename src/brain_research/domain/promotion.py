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
from brain_research.domain.models import AlphaCandidate, Experiment
from brain_research.domain.models_core import EvidenceProvenance, StrictModel, utc_now
from brain_research.domain.models_execution import EvaluationDecision
from brain_research.domain.models_research import ResearchPacket
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
from brain_research.domain.portfolio_correlation import CapabilityStatus
from brain_research.domain.portfolio_fit import PortfolioAssessment
from brain_research.domain.robustness_analysis import RobustnessReport, RobustnessStatus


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


class _PromotionEvaluation:
    """Method-object form of `AlphaPromotionPolicy.evaluate_promotion`: locals become attributes, phases become methods."""

    def __init__(self, owner: "AlphaPromotionPolicy") -> None:
        self.owner = owner

    def run(
        self,
        *,
        candidate: AlphaCandidate,
        evaluation: EvaluationDecision | None,
        robustness: RobustnessReport | None = None,
        portfolio: PortfolioAssessment | None = None,
        experiments: list[Experiment] | None = None,
        research_packet: ResearchPacket | None = None,
    ) -> PromotionDecision:
        self.candidate = candidate
        self.evaluation = evaluation
        self.robustness = robustness
        self.portfolio = portfolio
        self.experiments = experiments
        self.research_packet = research_packet
        self.reasons: list[str] = []
        # Research provenance is evaluated first so synthetic fallback cannot be
        # obscured by a later metric/holdout failure.
        early = self._check_evidence_authority()
        if early is not None:
            return early
        self.passed_gates: list[str] = []
        self.current_stage = PromotionStage.UNASSESSED

        # 1. Gate: BASIC_PASS (evaluation decision exists and passed)
        early = self._check_metric_thresholds()
        if early is not None:
            return early

        # 2. Gate: ROBUST (Robustness Intelligence Report)
        early = self._check_robustness_gate()
        if early is not None:
            return early

        # 3. Gate: PORTFOLIO_CANDIDATE (Structural Novelty & Diversification)
        early = self._check_portfolio_gate()
        if early is not None:
            return early

        # All sequential gates passed -> Promote!
        self.confidence = (
            self.robustness.confidence
            if (self.robustness and hasattr(self.robustness, "confidence"))
            else 0.90
        )
        return PromotionDecision(
            candidate_id=self.candidate.candidate_id,
            expression=self.candidate.expression,
            stage=PromotionStage.PROMOTED,
            promoted=True,
            rejection_reasons=[],
            passed_gates=self.passed_gates,
            confidence=self.confidence,
            summary=(
                f"Promoted to portfolio candidate: Sharpe={self.sharpe:.2f}, "
                f"Stage={self.current_stage.value}."
            ),
        )

    def _check_evidence_authority(self) -> PromotionDecision | None:
        """Block promotion on insufficient research evidence or a non-authoritative holdout."""
        if (
            self.research_packet is not None
            and not self.research_packet.sufficient_for_promotion
        ):
            return PromotionDecision(
                candidate_id=self.candidate.candidate_id,
                expression=self.candidate.expression,
                stage=PromotionStage.REJECTED,
                rejection_reasons=["INSUFFICIENT_RESEARCH_EVIDENCE:SYNTHETIC_FALLBACK"],
                summary="Rejected: synthetic fallback research is exploration-only",
            )
        if self.owner.require_authoritative_holdout and (
            self.evaluation is None
            or self.evaluation.provenance != EvidenceProvenance.AUTHORITATIVE
            or self.evaluation.metrics_source != "worldquant_api"
            or self.evaluation.fitness_mode.value != "EMPIRICAL"
            or not self.evaluation.metric_sets
            or not any(key in self.evaluation.metric_sets for key in ("test", "os"))
            or not any(key in self.evaluation.metric_sets for key in ("train", "is"))
            or (
                self.evaluation.metric_sets.get("train")
                or self.evaluation.metric_sets.get("is")
            )
            == (
                self.evaluation.metric_sets.get("test")
                or self.evaluation.metric_sets.get("os")
            )
            or not self.evaluation.train_dataset_id
            or not self.evaluation.test_dataset_id
            or self.evaluation.train_dataset_id == self.evaluation.test_dataset_id
        ):
            return PromotionDecision(
                candidate_id=self.candidate.candidate_id,
                expression=self.candidate.expression,
                stage=PromotionStage.REJECTED,
                promoted=False,
                rejection_reasons=["MISSING_AUTHORITATIVE_DISTINCT_HOLDOUT"],
                summary="Rejected: authoritative distinct train/test evidence is required",
            )
        return None

    def _check_metric_thresholds(self) -> PromotionDecision | None:
        """Require a passing evaluation and the policy metric thresholds."""
        if self.evaluation is None or not self.evaluation.passed:
            self.eval_reasons = (
                self.evaluation.rejection_reasons
                if self.evaluation
                else ["NO_EVALUATION"]
            )
            self.reasons.extend(self.eval_reasons)
            return PromotionDecision(
                candidate_id=self.candidate.candidate_id,
                expression=self.candidate.expression,
                stage=PromotionStage.REJECTED,
                promoted=False,
                rejection_reasons=self.reasons,
                passed_gates=self.passed_gates,
                summary=f"Rejected at Basic Evaluation gate: {'; '.join(self.reasons)}",
            )
        self.passed_gates.append("BASIC_PASS")
        self.current_stage = PromotionStage.BASIC_PASS

        # Check basic metrics
        self.sharpe = self.evaluation.scorecard.get("sharpe", 0.0)
        self.fitness = self.evaluation.scorecard.get("fitness")
        self.turnover = self.evaluation.scorecard.get("turnover", 0.0)

        if self.sharpe < self.owner.min_sharpe:
            self.reasons.append(
                f"SHARPE_BELOW_MIN:{self.sharpe:.2f}<{self.owner.min_sharpe:.2f}"
            )
        if self.fitness is not None and self.fitness < self.owner.min_fitness:
            self.reasons.append(
                f"FITNESS_BELOW_MIN:{self.fitness:.2f}<{self.owner.min_fitness:.2f}"
            )
        if self.turnover > self.owner.max_turnover and self.turnover > 0.0:
            self.reasons.append(
                f"TURNOVER_EXCEEDS_MAX:{self.turnover:.2f}>{self.owner.max_turnover:.2f}"
            )

        if self.reasons:
            return PromotionDecision(
                candidate_id=self.candidate.candidate_id,
                expression=self.candidate.expression,
                stage=PromotionStage.REJECTED,
                promoted=False,
                rejection_reasons=self.reasons,
                passed_gates=self.passed_gates,
                summary=f"Rejected at Metric Thresholds: {'; '.join(self.reasons)}",
            )

        self.passed_gates.append("METRIC_THRESHOLDS_PASSED")
        self.current_stage = PromotionStage.PROMISING
        return None

    def _check_robustness_gate(self) -> PromotionDecision | None:
        """Require passing robustness evidence when the policy demands it."""
        if self.owner.require_robustness:
            if self.robustness is None:
                self.reasons.append("MISSING_ROBUSTNESS_REPORT")
            elif self.robustness.status != RobustnessStatus.ROBUST:
                self.reasons.append(f"ROBUSTNESS_FAILED:{self.robustness.status.value}")
            elif self.robustness.confidence < self.owner.min_robustness_confidence:
                self.reasons.append(
                    f"ROBUSTNESS_CONFIDENCE_LOW:{self.robustness.confidence:.2f}<"
                    f"{self.owner.min_robustness_confidence:.2f}"
                )
            elif (
                self.robustness.deflated_sharpe_ratio
                < self.owner.min_deflated_sharpe_ratio
            ):
                self.reasons.append(
                    f"DSR_BELOW_MIN:{self.robustness.deflated_sharpe_ratio:.2f}<"
                    f"{self.owner.min_deflated_sharpe_ratio:.2f}"
                )
            elif self.robustness.parameter_cliff_detected:
                self.reasons.append("PARAMETER_CLIFF_OVERFIT_DETECTED")

            if any(
                r.startswith("ROBUSTNESS_")
                or r.startswith("DSR_")
                or r.startswith("PARAMETER_CLIFF_")
                or r == "MISSING_ROBUSTNESS_REPORT"
                for r in self.reasons
            ):
                return PromotionDecision(
                    candidate_id=self.candidate.candidate_id,
                    expression=self.candidate.expression,
                    stage=self.current_stage,
                    promoted=False,
                    rejection_reasons=self.reasons,
                    passed_gates=self.passed_gates,
                    summary=f"Held at Promising stage: {'; '.join(self.reasons)}",
                )
            self.passed_gates.append("ROBUSTNESS_PASSED")
            self.current_stage = PromotionStage.ROBUST
        return None

    def _check_portfolio_gate(self) -> PromotionDecision | None:
        """Require portfolio novelty and decorrelation when the policy demands it."""
        if self.owner.require_portfolio_novelty:
            if self.portfolio is None:
                self.reasons.append("MISSING_PORTFOLIO_ASSESSMENT")
            else:
                if (
                    not self.portfolio.is_structurally_novel
                    or self.portfolio.structural_novelty_score
                    < self.owner.min_structural_novelty
                ):
                    self.reasons.append("FAILED_PORTFOLIO_STRUCTURAL_NOVELTY")

                self.max_corr_val = (
                    self.portfolio.max_absolute_correlation
                    if self.portfolio.max_absolute_correlation is not None
                    else self.portfolio.max_correlation
                )
                if (
                    self.max_corr_val is not None
                    and self.max_corr_val > self.owner.max_portfolio_correlation
                ):
                    self.reasons.append(
                        f"PORTFOLIO_CORRELATION_EXCEEDS_MAX:{self.max_corr_val:.2f}>{self.owner.max_portfolio_correlation:.2f}"
                    )
                if (
                    self.portfolio.marginal_sharpe_gain
                    < self.owner.min_marginal_sharpe_gain
                ):
                    self.reasons.append(
                        f"NEGATIVE_MARGINAL_SHARPE_GAIN:{self.portfolio.marginal_sharpe_gain:.3f}<{self.owner.min_marginal_sharpe_gain:.2f}"
                    )

            if any(
                r.startswith("FAILED_PORTFOLIO")
                or r.startswith("PORTFOLIO_CORRELATION")
                or r.startswith("NEGATIVE_MARGINAL")
                or r == "MISSING_PORTFOLIO_ASSESSMENT"
                for r in self.reasons
            ):
                return PromotionDecision(
                    candidate_id=self.candidate.candidate_id,
                    expression=self.candidate.expression,
                    stage=self.current_stage,
                    promoted=False,
                    rejection_reasons=self.reasons,
                    passed_gates=self.passed_gates,
                    summary=f"Held at Robust stage: {'; '.join(self.reasons)}",
                )
            self.passed_gates.append("PORTFOLIO_NOVELTY_PASSED")
            if (
                self.portfolio
                and self.portfolio.correlation_status
                == CapabilityStatus.LOCAL_APPROXIMATION
            ):
                self.current_stage = PromotionStage.CONDITIONAL_PORTFOLIO_CANDIDATE
            else:
                self.current_stage = PromotionStage.PORTFOLIO_CANDIDATE
        return None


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
        return _PromotionEvaluation(self).run(
            candidate=candidate,
            evaluation=evaluation,
            robustness=robustness,
            portfolio=portfolio,
            experiments=experiments,
            research_packet=research_packet,
        )
