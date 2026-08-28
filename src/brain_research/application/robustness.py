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

    def generate_decay_suite(
        self, candidate: AlphaCandidate
    ) -> list[AlphaCandidate]:
        """Generate time-series decay variations (3, 5, 10, 20 days)."""
        return self.suite.generate_decay_variants(candidate, windows=(3, 5, 10, 20))

    def generate_neutralization_suite(
        self, candidate: AlphaCandidate
    ) -> list[AlphaCandidate]:
        """Generate industry/sector/subindustry neutralization variations."""
        return self.suite.generate_neutralization_variants(
            candidate, groups=("subindustry", "sector", "industry")
        )

    def evaluate_results(
        self,
        *,
        candidate_id: str,
        base_expression: str,
        test_type: RobustnessTestType,
        experiments: list[Experiment],
    ) -> RobustnessReport:
        """Synthesize multi-configuration evidence into an authoritative report."""
        return self.analyzer.analyze(
            candidate_id=candidate_id,
            base_expression=base_expression,
            test_type=test_type,
            experiments=experiments,
        )
