"""Synthetic Alpha Landscape for Research Intelligence Benchmark.

Wraps BenchmarkScenario abstractions while providing backward compatibility.
Strictly prevents benchmark strategies from accessing hidden scenario internals.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from brain_research.benchmark.scenarios import (
    BenchmarkScenario,
    MomentumFriendlyScenario,
    ScenarioEvaluation,
    get_scenario,
)
from brain_research.domain.alpha import BrainCatalog, default_catalog


@dataclass
class LatentFactorFamily:
    """Ground-truth factor archetype metadata (used for post-hoc metrics only)."""

    family_id: str
    name: str
    description: str
    base_sharpe: float
    base_turnover: float
    optimal_window: tuple[int, int]
    decay_rate: float
    required_features: list[str]
    forbidden_features: list[str] = field(default_factory=list)
    regime_sensitivity: dict[str, float] = field(
        default_factory=lambda: {
            "BULL": 1.0,
            "BEAR": 0.8,
            "HIGH_VOL": 0.6,
            "LOW_VOL": 1.1,
        }
    )
    saturation_capacity: int = 5


@dataclass
class LandscapeCandidateEvaluation:
    """Evaluated performance of a candidate on synthetic landscape."""

    expression: str
    true_sharpe: float
    observed_sharpe: float
    turnover: float
    fitness: float
    matched_family_id: str | None
    is_lucky: bool
    is_cliff: bool
    saturation_penalty: float
    noise_delta: float
    metrics: dict[str, float]
    failure_reasons: list[str] = field(default_factory=list)


class SyntheticAlphaLandscape:
    """Adapter bridging legacy SyntheticAlphaLandscape to BenchmarkScenario interface."""

    def __init__(
        self,
        catalog: BrainCatalog | None = None,
        seed: int = 42,
        base_noise_std: float = 0.15,
        luck_probability: float = 0.10,
        cliff_probability: float = 0.15,
        scenario: BenchmarkScenario | str | None = None,
    ) -> None:
        self.catalog = catalog or default_catalog()
        self.seed = seed
        if isinstance(scenario, BenchmarkScenario):
            self.scenario = scenario
        elif isinstance(scenario, str):
            self.scenario = get_scenario(scenario, catalog=self.catalog, seed=seed)
        else:
            self.scenario = MomentumFriendlyScenario(catalog=self.catalog, seed=seed)

        self._exploration_history: list[str] = []
        # Expose legacy attributes for backwards compatibility where expected
        self.families = self._get_legacy_families()

    @property
    def oracle_max_sharpe(self) -> float:
        return self.scenario.oracle_max_sharpe

    @property
    def search_space_max_sharpe(self) -> float:
        return self.scenario.search_space_max_sharpe

    def _get_legacy_families(self) -> dict[str, LatentFactorFamily]:
        return {
            "REVERSAL_SHORT_TERM": LatentFactorFamily(
                family_id="REVERSAL_SHORT_TERM",
                name="Short-Term Price Reversal",
                description="Short lookback price reversal with decay",
                base_sharpe=1.65,
                base_turnover=0.45,
                optimal_window=(3, 10),
                decay_rate=0.08,
                required_features=["close", "ts_rank"],
            ),
            "MOMENTUM_TREND": LatentFactorFamily(
                family_id="MOMENTUM_TREND",
                name="Medium-Term Trend Momentum",
                description="Trend following over medium lookback windows",
                base_sharpe=1.75,
                base_turnover=0.25,
                optimal_window=(15, 60),
                decay_rate=0.03,
                required_features=["close", "ts_decay_linear"],
            ),
        }

    def evaluate_expression(
        self,
        expression: str,
        regime: str = "BULL",
        is_robustness_check: bool = False,
    ) -> LandscapeCandidateEvaluation:
        """Evaluate an alpha expression using the encapsulated hidden scenario."""
        ev: ScenarioEvaluation = self.scenario.evaluate_expression(
            expression=expression,
            regime=regime,
            is_robustness_check=is_robustness_check,
            exploration_history=self._exploration_history,
        )
        self._exploration_history.append(expression)

        return LandscapeCandidateEvaluation(
            expression=expression,
            true_sharpe=ev.true_sharpe,
            observed_sharpe=ev.observed_sharpe,
            turnover=ev.turnover,
            fitness=ev.fitness,
            matched_family_id=ev.matched_family_id,
            is_lucky=ev.is_lucky,
            is_cliff=ev.is_cliff_failure,
            saturation_penalty=ev.saturation_penalty,
            noise_delta=ev.noise_delta,
            metrics=ev.metrics,
            failure_reasons=ev.failure_reasons,
        )
