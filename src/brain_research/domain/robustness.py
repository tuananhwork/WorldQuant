"""Robustness and portfolio evaluation hooks and extension points.

This module provides explicit contracts and generators for decay testing,
neutralization testing, parameter sweeps, and portfolio novelty checks without
faking remote WorldQuant correlation/portfolio services when not connected.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum
from typing import Any, Protocol

from pydantic import Field

from brain_research.domain.alpha import BrainCatalog, ExpressionCompiler
from brain_research.domain.models import AlphaCandidate, StrictModel, utc_now


class RobustnessTestType(StrEnum):
    DECAY = "DECAY"
    NEUTRALIZATION = "NEUTRALIZATION"
    PARAMETER_SWEEP = "PARAMETER_SWEEP"
    UNIVERSE_SPLIT = "UNIVERSE_SPLIT"
    TIME_STABILITY = "TIME_STABILITY"


class RobustnessSpec(StrictModel):
    """Specification for a robustness evaluation run."""

    test_type: RobustnessTestType
    candidate_id: str = Field(min_length=1, max_length=128)
    base_expression: str = Field(min_length=1, max_length=16_384)
    parameters: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class RobustnessReport(StrictModel):
    """Outcome of a robustness test run."""

    test_type: RobustnessTestType
    candidate_id: str = Field(min_length=1, max_length=128)
    passed: bool
    details: dict[str, Any] = Field(default_factory=dict)
    summary: str = ""
    created_at: datetime = Field(default_factory=utc_now)


class RobustnessSuite:
    """Generates structured robustness candidate variants."""

    def __init__(self, catalog: BrainCatalog) -> None:
        self.compiler = ExpressionCompiler(catalog)

    def generate_decay_variants(
        self,
        candidate: AlphaCandidate,
        windows: Sequence[int] = (3, 5, 10, 20),
    ) -> list[AlphaCandidate]:
        """Generate time-series decay variations for decay robustness testing."""
        variants: list[AlphaCandidate] = []
        for window in windows:
            expr = f"ts_decay_linear({candidate.expression}, {window})"
            val = self.compiler.validate(expr)
            if val.valid:
                compiled = self.compiler.compile(
                    candidate_id=f"{candidate.candidate_id}-decay-{window}",
                    expression=val.normalized_expression,
                    lineage=[
                        *candidate.lineage,
                        candidate.candidate_id,
                        f"decay-{window}",
                    ],
                )
                variants.append(compiled)
        return variants

    def generate_neutralization_variants(
        self,
        candidate: AlphaCandidate,
        groups: Sequence[str] = ("subindustry", "sector", "industry"),
    ) -> list[AlphaCandidate]:
        """Generate group neutralization variations."""
        variants: list[AlphaCandidate] = []
        for group in groups:
            expr = f"group_neutralize({candidate.expression}, {group})"
            val = self.compiler.validate(expr)
            if val.valid:
                compiled = self.compiler.compile(
                    candidate_id=f"{candidate.candidate_id}-neut-{group}",
                    expression=val.normalized_expression,
                    lineage=[
                        *candidate.lineage,
                        candidate.candidate_id,
                        f"neut-{group}",
                    ],
                )
                variants.append(compiled)
        return variants

    def generate_parameter_sweep(
        self,
        template: str,
        param_placeholder: str,
        values: Sequence[int | float],
        base_id: str = "sweep",
    ) -> list[AlphaCandidate]:
        """Generate variants across a numeric parameter grid."""
        variants: list[AlphaCandidate] = []
        for val in values:
            expr = template.replace(param_placeholder, str(val))
            val_report = self.compiler.validate(expr)
            if val_report.valid:
                compiled = self.compiler.compile(
                    candidate_id=f"{base_id}-{val}",
                    expression=val_report.normalized_expression,
                    lineage=[base_id, f"param-{val}"],
                )
                variants.append(compiled)
        return variants


class PortfolioNoveltyCheck(StrictModel):
    """Result of evaluating an alpha candidate against a reference portfolio."""

    candidate_id: str = Field(min_length=1, max_length=128)
    is_novel: bool = True
    max_correlation: float | None = None
    correlated_alpha_id: str | None = None
    reason: str = "NO_PORTFOLIO_ENGINE_ATTACHED"
    similarity_score: float = 0.0
    checked_at: datetime = Field(default_factory=utc_now)


class PortfolioEvaluator(Protocol):
    """Contract for cross-alpha correlation and portfolio novelty evaluation."""

    def check_novelty(
        self, candidate: AlphaCandidate, existing_expressions: Sequence[str]
    ) -> PortfolioNoveltyCheck:
        """Evaluate whether candidate is novel compared to reference alphas."""
        ...


class LocalPortfolioNoveltyHook:
    """Honest local novelty evaluator using expression fingerprint and similarity.

    Explicitly reports that no external portfolio correlation engine is attached.
    """

    def check_novelty(
        self, candidate: AlphaCandidate, existing_expressions: Sequence[str]
    ) -> PortfolioNoveltyCheck:
        if not existing_expressions:
            return PortfolioNoveltyCheck(
                candidate_id=candidate.candidate_id,
                is_novel=True,
                reason="EMPTY_REFERENCE_PORTFOLIO",
                similarity_score=0.0,
            )

        cand_tokens = set(
            candidate.expression.replace("(", " ")
            .replace(")", " ")
            .replace(",", " ")
            .split()
        )
        max_sim = 0.0
        most_similar = None

        for idx, other_expr in enumerate(existing_expressions):
            if candidate.expression == other_expr:
                return PortfolioNoveltyCheck(
                    candidate_id=candidate.candidate_id,
                    is_novel=False,
                    max_correlation=1.0,
                    correlated_alpha_id=f"portfolio-alpha-{idx + 1}",
                    reason="EXACT_EXPRESSION_DUPLICATE_IN_PORTFOLIO",
                    similarity_score=1.0,
                )
            other_tokens = set(
                other_expr.replace("(", " ").replace(")", " ").replace(",", " ").split()
            )
            if cand_tokens and other_tokens:
                jaccard = len(cand_tokens & other_tokens) / len(
                    cand_tokens | other_tokens
                )
                if jaccard > max_sim:
                    max_sim = jaccard
                    most_similar = f"portfolio-alpha-{idx + 1}"

        is_novel = max_sim < 0.85
        reason = (
            "PASSED_LOCAL_TOKEN_NOVELTY_CHECK "
            "(note: remote correlation engine not connected)"
            if is_novel
            else f"HIGH_STRUCTURAL_SIMILARITY_WITH_{most_similar}"
        )
        return PortfolioNoveltyCheck(
            candidate_id=candidate.candidate_id,
            is_novel=is_novel,
            correlated_alpha_id=most_similar if not is_novel else None,
            reason=reason,
            similarity_score=max_sim,
        )
