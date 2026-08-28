"""Robustness Intelligence application service.

Coordinates the planning, variant generation, simulation execution, and
multi-evidence synthesis for alpha candidate robustness testing.
"""

from __future__ import annotations

from brain_research.domain.alpha import BrainCatalog
from brain_research.domain.models import AlphaCandidate, Experiment
from brain_research.domain.robustness import (
    RobustnessAnalyzer,
    RobustnessReport,
    RobustnessSuite,
    RobustnessTestType,
)


class RobustnessService:
    """End-to-end service for managing alpha robustness evaluations."""

    def __init__(
        self,
        catalog: BrainCatalog,
        analyzer: RobustnessAnalyzer | None = None,
    ) -> None:
        self.suite = RobustnessSuite(catalog)
        self.analyzer = analyzer or RobustnessAnalyzer()

    def generate_decay_suite(self, candidate: AlphaCandidate) -> list[AlphaCandidate]:
        """Generate time-series decay variations (3, 5, 10, 20 days)."""
        return self.suite.generate_decay_variants(candidate, windows=(3, 5, 10, 20))

    def generate_neutralization_suite(
        self, candidate: AlphaCandidate
    ) -> list[AlphaCandidate]:
        """Generate industry/sector/subindustry neutralization variations."""
        return self.suite.generate_neutralization_variants(
            candidate, groups=("subindustry", "sector", "industry")
        )

    def generate_perturbation_suite(
        self, candidate: AlphaCandidate
    ) -> list[AlphaCandidate]:
        """Generate lookback/constant parameter perturbation variations."""
        return self.suite.generate_parameter_perturbations(
            candidate, perturbation_factors=(0.8, 1.2)
        )

    def generate_full_suite(self, candidate: AlphaCandidate) -> list[AlphaCandidate]:
        """Generate comprehensive multi-dimensional robustness candidates."""
        variants: list[AlphaCandidate] = []
        # 1. Decay variations
        variants.extend(self.generate_decay_suite(candidate)[:2])
        # 2. Neutralization variations
        variants.extend(self.generate_neutralization_suite(candidate)[:2])
        # 3. Parameter perturbations
        variants.extend(self.generate_perturbation_suite(candidate)[:2])
        return variants

    def evaluate_results(
        self,
        *,
        candidate_id: str,
        base_expression: str,
        test_type: RobustnessTestType = RobustnessTestType.DECAY,
        experiments: list[Experiment],
        total_trials: int = 1,
        all_trial_sharpes: list[float] | None = None,
    ) -> RobustnessReport:
        """Synthesize multi-configuration evidence into an authoritative report."""
        return self.analyzer.analyze(
            candidate_id=candidate_id,
            base_expression=base_expression,
            test_type=test_type,
            experiments=experiments,
            total_trials=total_trials,
            all_trial_sharpes=all_trial_sharpes,
        )
