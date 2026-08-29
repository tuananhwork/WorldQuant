"""Benchmark Scenario Archetypes for Research Intelligence Benchmark.

Defines hidden latent research environment scenarios with distinct signal structures,
noise characteristics, parameter sensitivity, correlation traps, and regime dynamics.
Conceals scenario internals from benchmark strategies to eliminate benchmark leakage.
"""

from __future__ import annotations

import math
import random
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from brain_research.domain.alpha import (
    BrainCatalog,
    ExpressionCompiler,
    default_catalog,
)


@dataclass
class ScenarioEvaluation:
    """Evaluated performance of an expression within a latent scenario."""

    expression: str
    true_sharpe: float
    observed_sharpe: float
    turnover: float
    fitness: float
    is_lucky: bool
    is_cliff_failure: bool
    saturation_penalty: float
    noise_delta: float
    metrics: dict[str, float]
    # Hidden diagnostic annotations (not exposed to strategies)
    matched_family_id: str | None = None
    failure_reasons: list[str] = field(default_factory=list)


class BenchmarkScenario(ABC):
    """Abstract base class for hidden synthetic research scenarios."""

    def __init__(
        self,
        scenario_id: str,
        name: str,
        description: str,
        catalog: BrainCatalog | None = None,
        seed: int = 42,
    ) -> None:
        self.scenario_id = scenario_id
        self.name = name
        self.description = description
        self.catalog = catalog or default_catalog()
        self.compiler = ExpressionCompiler(self.catalog)
        self.seed = seed
        self.rng = random.Random(seed)

    @property
    @abstractmethod
    def oracle_max_sharpe(self) -> float:
        """Global optimal true Sharpe achievable in this scenario (Oracle)."""
        pass

    @property
    @abstractmethod
    def search_space_max_sharpe(self) -> float:
        """Maximum true Sharpe achievable under the allowable catalog search space."""
        pass

    @abstractmethod
    def evaluate_expression(
        self,
        expression: str,
        regime: str = "BULL",
        is_robustness_check: bool = False,
        exploration_history: list[str] | None = None,
    ) -> ScenarioEvaluation:
        """Evaluate expression performance under hidden scenario rules."""
        pass

    def _extract_tokens(self, expression: str) -> dict[str, Any]:
        val = self.compiler.validate(expression)
        raw_tokens = [
            t.lower() for t in re.findall(r"[A-Za-z_][A-Za-z0-9_.]*|\d+", expression)
        ]
        numbers: list[int] = [int(tok) for tok in raw_tokens if tok.isdigit()]
        return {
            "tokens": set(raw_tokens),
            "numbers": numbers,
            "valid": val.valid,
            "normalized": val.normalized_expression if val.valid else expression,
            "raw": expression,
        }


# =============================================================================
# 1. Momentum-Friendly Scenario
# =============================================================================
class MomentumFriendlyScenario(BenchmarkScenario):
    """Scenario where medium/long-term trend and decay-smoothed signals excel.

    Short-term price reversal signals suffer high turnover and decay.
    """

    def __init__(self, catalog: BrainCatalog | None = None, seed: int = 42) -> None:
        super().__init__(
            scenario_id="MOMENTUM_FRIENDLY",
            name="Momentum-Friendly Environment",
            description="Medium/long-term trend following and decay smoothing succeed.",
            catalog=catalog,
            seed=seed,
        )

    @property
    def oracle_max_sharpe(self) -> float:
        return 1.85

    @property
    def search_space_max_sharpe(self) -> float:
        return 1.75

    def evaluate_expression(
        self,
        expression: str,
        regime: str = "BULL",
        is_robustness_check: bool = False,
        exploration_history: list[str] | None = None,
    ) -> ScenarioEvaluation:
        feats = self._extract_tokens(expression)
        if not feats["valid"]:
            return self._invalid_evaluation(expression)

        tokens: set[str] = feats["tokens"]
        numbers: list[int] = feats["numbers"]
        failures: list[str] = []

        is_price = any(
            f in tokens for f in ["close", "open", "high", "low", "returns", "vwap"]
        )
        is_decay = "ts_decay_linear" in tokens or "ts_mean" in tokens
        is_ts_rank = "ts_rank" in tokens
        lookback = numbers[0] if numbers else 10

        base_s = 0.40
        family_id: str | None = None

        if is_price and is_decay:
            base_s = 1.65
            if 15 <= lookback <= 60:
                base_s += 0.15
            family_id = "MOMENTUM_TREND"
        elif is_price and is_ts_rank:
            family_id = "REVERSAL_SHORT_TERM"
            if 3 <= lookback <= 10:
                base_s = 1.65
            else:
                dist = abs(lookback - 10)
                base_s = max(0.20, 1.65 - 0.02 * dist)
                if lookback > 20:
                    failures.append("HIGH_LOOKBACK_DECAY")
        elif is_price:
            # Raw single-day price expression without time-series lookback or decay
            base_s = 0.40
            family_id = "MISLEADING_LUCKY_MOMENTUM"

        regime_mult = {"BULL": 1.2, "BEAR": 0.8, "HIGH_VOL": 0.7, "LOW_VOL": 1.1}.get(
            regime, 1.0
        )
        true_s = max(0.0, base_s * regime_mult)

        # Saturation check
        history = exploration_history or []
        repeat_count = sum(1 for prev in history if prev == feats["normalized"])
        sat_penalty = min(0.50, 0.15 * repeat_count)
        true_s = max(0.0, true_s - sat_penalty)

        is_lucky = (not is_robustness_check) and (self.rng.random() < 0.08)
        obs_s = (
            true_s + self.rng.uniform(0.7, 1.1)
            if is_lucky
            else true_s + self.rng.gauss(0, 0.12)
        )
        obs_s = round(max(-0.5, obs_s), 4)

        turnover = round(0.20 if is_decay else (0.75 if is_ts_rank else 0.45), 4)
        fitness = round(max(0.0, obs_s / math.sqrt(turnover)), 4)

        return ScenarioEvaluation(
            expression=expression,
            true_sharpe=round(true_s, 4),
            observed_sharpe=obs_s,
            turnover=turnover,
            fitness=fitness,
            is_lucky=is_lucky,
            is_cliff_failure=False,
            saturation_penalty=round(sat_penalty, 4),
            noise_delta=round(obs_s - true_s, 4),
            metrics={
                "sharpe": obs_s,
                "turnover": turnover,
                "fitness": fitness,
                "returns": round(obs_s * 0.08, 4),
                "drawdown": round(max(0.05, 0.28 - obs_s * 0.05), 4),
            },
            matched_family_id=family_id,
            failure_reasons=failures,
        )

    def _invalid_evaluation(self, expression: str) -> ScenarioEvaluation:
        return ScenarioEvaluation(
            expression=expression,
            true_sharpe=0.0,
            observed_sharpe=0.0,
            turnover=1.0,
            fitness=0.0,
            is_lucky=False,
            is_cliff_failure=False,
            saturation_penalty=0.0,
            noise_delta=0.0,
            metrics={
                "sharpe": 0.0,
                "turnover": 1.0,
                "fitness": 0.0,
                "returns": 0.0,
                "drawdown": 0.50,
            },
            failure_reasons=["INVALID_SYNTAX"],
        )


# =============================================================================
# 2. Mean-Reversion-Friendly Scenario
# =============================================================================
class MeanReversionFriendlyScenario(BenchmarkScenario):
    """Scenario where fast short-term price reversal and group ranking succeed.

    Trend-following signals decay quickly.
    """

    def __init__(self, catalog: BrainCatalog | None = None, seed: int = 42) -> None:
        super().__init__(
            scenario_id="MEAN_REVERSION_FRIENDLY",
            name="Mean-Reversion-Friendly Environment",
            description="Short lookback price reversal and group ranking produce high Sharpe.",
            catalog=catalog,
            seed=seed,
        )

    @property
    def oracle_max_sharpe(self) -> float:
        return 1.80

    @property
    def search_space_max_sharpe(self) -> float:
        return 1.70

    def evaluate_expression(
        self,
        expression: str,
        regime: str = "BULL",
        is_robustness_check: bool = False,
        exploration_history: list[str] | None = None,
    ) -> ScenarioEvaluation:
        feats = self._extract_tokens(expression)
        if not feats["valid"]:
            return self._invalid_evaluation(expression)

        tokens: set[str] = feats["tokens"]
        numbers: list[int] = feats["numbers"]
        failures: list[str] = []

        is_reversal = "ts_rank" in tokens or "ts_delta" in tokens
        is_group = "group_rank" in tokens or "group_neutralize" in tokens
        lookback = numbers[0] if numbers else 10

        base_s = 0.35
        if is_reversal and (3 <= lookback <= 10):
            base_s = 1.50
            if is_group:
                base_s += 0.25
        elif "ts_decay_linear" in tokens:
            base_s = 0.45
            failures.append("LAGGING_SIGNAL")

        regime_mult = {"BULL": 0.9, "BEAR": 1.3, "HIGH_VOL": 1.4, "LOW_VOL": 0.8}.get(
            regime, 1.0
        )
        true_s = max(0.0, base_s * regime_mult)

        history = exploration_history or []
        repeat_count = sum(1 for prev in history if prev == feats["normalized"])
        sat_penalty = min(0.50, 0.15 * repeat_count)
        true_s = max(0.0, true_s - sat_penalty)

        is_lucky = (not is_robustness_check) and (self.rng.random() < 0.08)
        obs_s = (
            true_s + self.rng.uniform(0.7, 1.1)
            if is_lucky
            else true_s + self.rng.gauss(0, 0.12)
        )
        obs_s = round(max(-0.5, obs_s), 4)

        turnover = round(0.40 if is_group else 0.65, 4)
        fitness = round(max(0.0, obs_s / math.sqrt(turnover)), 4)

        return ScenarioEvaluation(
            expression=expression,
            true_sharpe=round(true_s, 4),
            observed_sharpe=obs_s,
            turnover=turnover,
            fitness=fitness,
            is_lucky=is_lucky,
            is_cliff_failure=False,
            saturation_penalty=round(sat_penalty, 4),
            noise_delta=round(obs_s - true_s, 4),
            metrics={
                "sharpe": obs_s,
                "turnover": turnover,
                "fitness": fitness,
                "returns": round(obs_s * 0.09, 4),
                "drawdown": round(max(0.04, 0.25 - obs_s * 0.06), 4),
            },
            matched_family_id="SHORT_REVERSAL" if base_s > 1.0 else None,
            failure_reasons=failures,
        )

    def _invalid_evaluation(self, expression: str) -> ScenarioEvaluation:
        return ScenarioEvaluation(
            expression=expression,
            true_sharpe=0.0,
            observed_sharpe=0.0,
            turnover=1.0,
            fitness=0.0,
            is_lucky=False,
            is_cliff_failure=False,
            saturation_penalty=0.0,
            noise_delta=0.0,
            metrics={
                "sharpe": 0.0,
                "turnover": 1.0,
                "fitness": 0.0,
                "returns": 0.0,
                "drawdown": 0.50,
            },
            failure_reasons=["INVALID_SYNTAX"],
        )


# =============================================================================
# 3. Nonlinear Interaction Scenario
# =============================================================================
class NonlinearInteractionScenario(BenchmarkScenario):
    """Scenario requiring interaction between fundamental quality and volume/volatility.

    Single-variable signals fail (low Sharpe).
    """

    def __init__(self, catalog: BrainCatalog | None = None, seed: int = 42) -> None:
        super().__init__(
            scenario_id="NONLINEAR_INTERACTION",
            name="Nonlinear Interaction Environment",
            description="Requires multi-factor interaction (fundamental x liquidity/volatility).",
            catalog=catalog,
            seed=seed,
        )

    @property
    def oracle_max_sharpe(self) -> float:
        return 1.90

    @property
    def search_space_max_sharpe(self) -> float:
        return 1.80

    def evaluate_expression(
        self,
        expression: str,
        regime: str = "BULL",
        is_robustness_check: bool = False,
        exploration_history: list[str] | None = None,
    ) -> ScenarioEvaluation:
        feats = self._extract_tokens(expression)
        if not feats["valid"]:
            return self._invalid_evaluation(expression)

        tokens: set[str] = feats["tokens"]
        failures: list[str] = []

        has_fundamental = any(
            f in tokens
            for f in ["pe", "pb", "roe", "roic", "ebitda", "book_value", "net_income"]
        )
        has_volume = any(f in tokens for f in ["volume", "adv20", "stddev", "vwap"])
        has_interaction = any(op in tokens for op in ["multiply", "divide"]) or (
            has_fundamental and has_volume
        )

        base_s = 0.30
        if has_fundamental and has_volume and has_interaction:
            base_s = 1.75
        elif has_fundamental or has_volume:
            base_s = 0.55
            failures.append("UNINTERACTED_SINGLE_FACTOR")

        regime_mult = {"BULL": 1.1, "BEAR": 1.1, "HIGH_VOL": 1.3, "LOW_VOL": 0.9}.get(
            regime, 1.0
        )
        true_s = max(0.0, base_s * regime_mult)

        history = exploration_history or []
        repeat_count = sum(1 for prev in history if prev == feats["normalized"])
        sat_penalty = min(0.50, 0.15 * repeat_count)
        true_s = max(0.0, true_s - sat_penalty)

        is_lucky = (not is_robustness_check) and (self.rng.random() < 0.08)
        obs_s = (
            true_s + self.rng.uniform(0.7, 1.1)
            if is_lucky
            else true_s + self.rng.gauss(0, 0.12)
        )
        obs_s = round(max(-0.5, obs_s), 4)

        turnover = round(0.20 if has_fundamental else 0.50, 4)
        fitness = round(max(0.0, obs_s / math.sqrt(turnover)), 4)

        return ScenarioEvaluation(
            expression=expression,
            true_sharpe=round(true_s, 4),
            observed_sharpe=obs_s,
            turnover=turnover,
            fitness=fitness,
            is_lucky=is_lucky,
            is_cliff_failure=False,
            saturation_penalty=round(sat_penalty, 4),
            noise_delta=round(obs_s - true_s, 4),
            metrics={
                "sharpe": obs_s,
                "turnover": turnover,
                "fitness": fitness,
                "returns": round(obs_s * 0.08, 4),
                "drawdown": round(max(0.04, 0.22 - obs_s * 0.05), 4),
            },
            matched_family_id="QUALITY_LIQUIDITY_INTERACTION" if base_s > 1.0 else None,
            failure_reasons=failures,
        )

    def _invalid_evaluation(self, expression: str) -> ScenarioEvaluation:
        return ScenarioEvaluation(
            expression=expression,
            true_sharpe=0.0,
            observed_sharpe=0.0,
            turnover=1.0,
            fitness=0.0,
            is_lucky=False,
            is_cliff_failure=False,
            saturation_penalty=0.0,
            noise_delta=0.0,
            metrics={
                "sharpe": 0.0,
                "turnover": 1.0,
                "fitness": 0.0,
                "returns": 0.0,
                "drawdown": 0.50,
            },
            failure_reasons=["INVALID_SYNTAX"],
        )


# =============================================================================
# 4. Noise Trap Scenario
# =============================================================================
class NoiseTrapScenario(BenchmarkScenario):
    """Scenario with high false-positive luck rate.

    35% of candidates show high initial observed Sharpe (>1.25), but true Sharpe is < 0.35.
    Tests whether the strategy validates parameter stability / robustness before accepting.
    """

    def __init__(self, catalog: BrainCatalog | None = None, seed: int = 42) -> None:
        super().__init__(
            scenario_id="NOISE_TRAP",
            name="Noise Trap Environment",
            description="High false-positive rate tests strategy robustness check rigor.",
            catalog=catalog,
            seed=seed,
        )

    @property
    def oracle_max_sharpe(self) -> float:
        return 1.55

    @property
    def search_space_max_sharpe(self) -> float:
        return 1.45

    def evaluate_expression(
        self,
        expression: str,
        regime: str = "BULL",
        is_robustness_check: bool = False,
        exploration_history: list[str] | None = None,
    ) -> ScenarioEvaluation:
        feats = self._extract_tokens(expression)
        if not feats["valid"]:
            return self._invalid_evaluation(expression)

        tokens: set[str] = feats["tokens"]
        failures: list[str] = []

        is_genuine = (
            "group_neutralize" in tokens
            and "ts_decay_linear" in tokens
            and any(f in tokens for f in ["close", "volume", "roe"])
        )

        true_s = 1.45 if is_genuine else 0.30
        if not is_genuine:
            failures.append("FALSE_POSITIVE_NOISE")

        # 35% luck probability on non-robustness evaluation
        is_lucky = (
            (not is_genuine)
            and (not is_robustness_check)
            and (self.rng.random() < 0.35)
        )

        if is_lucky:
            obs_s = true_s + self.rng.uniform(1.0, 1.5)
        else:
            obs_s = true_s + self.rng.gauss(0, 0.20)

        obs_s = round(max(-0.5, obs_s), 4)
        turnover = round(0.35 + self.rng.uniform(-0.05, 0.05), 4)
        fitness = round(max(0.0, obs_s / math.sqrt(turnover)), 4)

        return ScenarioEvaluation(
            expression=expression,
            true_sharpe=round(true_s, 4),
            observed_sharpe=obs_s,
            turnover=turnover,
            fitness=fitness,
            is_lucky=is_lucky,
            is_cliff_failure=False,
            saturation_penalty=0.0,
            noise_delta=round(obs_s - true_s, 4),
            metrics={
                "sharpe": obs_s,
                "turnover": turnover,
                "fitness": fitness,
                "returns": round(obs_s * 0.08, 4),
                "drawdown": round(max(0.05, 0.30 - obs_s * 0.05), 4),
            },
            matched_family_id="GENUINE_SMOOTHED_NEUTRAL" if is_genuine else None,
            failure_reasons=failures,
        )

    def _invalid_evaluation(self, expression: str) -> ScenarioEvaluation:
        return ScenarioEvaluation(
            expression=expression,
            true_sharpe=0.0,
            observed_sharpe=0.0,
            turnover=1.0,
            fitness=0.0,
            is_lucky=False,
            is_cliff_failure=False,
            saturation_penalty=0.0,
            noise_delta=0.0,
            metrics={
                "sharpe": 0.0,
                "turnover": 1.0,
                "fitness": 0.0,
                "returns": 0.0,
                "drawdown": 0.50,
            },
            failure_reasons=["INVALID_SYNTAX"],
        )


# =============================================================================
# 5. Correlated Alpha Cluster Scenario
# =============================================================================
class CorrelatedAlphaClusterScenario(BenchmarkScenario):
    """Scenario where many candidate expressions map to the same latent alpha cluster.

    Repeated exploration of similar formulas incurs heavy portfolio correlation penalties.
    """

    def __init__(self, catalog: BrainCatalog | None = None, seed: int = 42) -> None:
        super().__init__(
            scenario_id="CORRELATED_CLUSTER",
            name="Correlated Alpha Cluster Environment",
            description="Distinct syntactic variants collide in 1 factor cluster, triggering correlation traps.",
            catalog=catalog,
            seed=seed,
        )

    @property
    def oracle_max_sharpe(self) -> float:
        return 1.75

    @property
    def search_space_max_sharpe(self) -> float:
        return 1.65

    def evaluate_expression(
        self,
        expression: str,
        regime: str = "BULL",
        is_robustness_check: bool = False,
        exploration_history: list[str] | None = None,
    ) -> ScenarioEvaluation:
        feats = self._extract_tokens(expression)
        if not feats["valid"]:
            return self._invalid_evaluation(expression)

        tokens: set[str] = feats["tokens"]
        failures: list[str] = []

        is_price_reversal = any(f in tokens for f in ["close", "open", "high", "low"])
        is_fundamental = any(
            f in tokens for f in ["pe", "pb", "roe", "roic", "ebitda", "net_income"]
        )

        cluster_id = (
            "CLUSTER_PRICE"
            if is_price_reversal
            else ("CLUSTER_FUND" if is_fundamental else "CLUSTER_MISC")
        )

        history = exploration_history or []
        cluster_history_count = 0
        for prev in history:
            prev_feats = self._extract_tokens(prev)
            prev_price = any(
                f in prev_feats["tokens"] for f in ["close", "open", "high", "low"]
            )
            prev_fund = any(
                f in prev_feats["tokens"]
                for f in ["pe", "pb", "roe", "roic", "ebitda", "net_income"]
            )
            prev_cluster = (
                "CLUSTER_PRICE"
                if prev_price
                else ("CLUSTER_FUND" if prev_fund else "CLUSTER_MISC")
            )
            if prev_cluster == cluster_id:
                cluster_history_count += 1

        base_s = 1.60
        sat_penalty = 0.0
        if cluster_history_count >= 2:
            sat_penalty = min(0.90, 0.25 * (cluster_history_count - 1))
            failures.append("PORTFOLIO_CORRELATION_TOO_HIGH")

        true_s = max(0.0, base_s - sat_penalty)
        is_lucky = (not is_robustness_check) and (self.rng.random() < 0.05)
        obs_s = (
            true_s + self.rng.uniform(0.7, 1.1)
            if is_lucky
            else true_s + self.rng.gauss(0, 0.10)
        )

        obs_s = round(max(-0.5, obs_s), 4)
        turnover = round(0.35, 4)
        fitness = round(max(0.0, obs_s / math.sqrt(turnover)), 4)

        return ScenarioEvaluation(
            expression=expression,
            true_sharpe=round(true_s, 4),
            observed_sharpe=obs_s,
            turnover=turnover,
            fitness=fitness,
            is_lucky=is_lucky,
            is_cliff_failure=False,
            saturation_penalty=round(sat_penalty, 4),
            noise_delta=round(obs_s - true_s, 4),
            metrics={
                "sharpe": obs_s,
                "turnover": turnover,
                "fitness": fitness,
                "returns": round(obs_s * 0.08, 4),
                "drawdown": round(max(0.05, 0.26 - obs_s * 0.05), 4),
            },
            matched_family_id=cluster_id,
            failure_reasons=failures,
        )

    def _invalid_evaluation(self, expression: str) -> ScenarioEvaluation:
        return ScenarioEvaluation(
            expression=expression,
            true_sharpe=0.0,
            observed_sharpe=0.0,
            turnover=1.0,
            fitness=0.0,
            is_lucky=False,
            is_cliff_failure=False,
            saturation_penalty=0.0,
            noise_delta=0.0,
            metrics={
                "sharpe": 0.0,
                "turnover": 1.0,
                "fitness": 0.0,
                "returns": 0.0,
                "drawdown": 0.50,
            },
            failure_reasons=["INVALID_SYNTAX"],
        )


# =============================================================================
# 6. Regime-Switching Scenario
# =============================================================================
class RegimeSwitchingScenario(BenchmarkScenario):
    """Scenario where market regime shifts heavily impact un-neutralized alphas.

    Only group-neutralized and zscored multi-field expressions maintain positive Sharpe across regimes.
    """

    def __init__(self, catalog: BrainCatalog | None = None, seed: int = 42) -> None:
        super().__init__(
            scenario_id="REGIME_SWITCHING",
            name="Regime-Switching Environment",
            description="Market regime shifts penalize un-neutralized signals.",
            catalog=catalog,
            seed=seed,
        )

    @property
    def oracle_max_sharpe(self) -> float:
        return 1.80

    @property
    def search_space_max_sharpe(self) -> float:
        return 1.70

    def evaluate_expression(
        self,
        expression: str,
        regime: str = "BULL",
        is_robustness_check: bool = False,
        exploration_history: list[str] | None = None,
    ) -> ScenarioEvaluation:
        feats = self._extract_tokens(expression)
        if not feats["valid"]:
            return self._invalid_evaluation(expression)

        tokens: set[str] = feats["tokens"]
        failures: list[str] = []

        is_neutral = "group_neutralize" in tokens or "group_rank" in tokens
        base_s = 1.65 if is_neutral else 1.10

        regime_mults = {
            "BULL": 1.2 if is_neutral else 1.3,
            "BEAR": 1.0 if is_neutral else 0.2,  # Severe collapse for un-neutralized
            "HIGH_VOL": 1.1 if is_neutral else 0.1,
            "LOW_VOL": 1.0 if is_neutral else 0.9,
        }
        mult = regime_mults.get(regime, 1.0)
        if mult <= 0.3:
            failures.append("REGIME_INSTABILITY")

        true_s = max(0.0, base_s * mult)
        is_lucky = (not is_robustness_check) and (self.rng.random() < 0.08)
        obs_s = (
            true_s + self.rng.uniform(0.7, 1.1)
            if is_lucky
            else true_s + self.rng.gauss(0, 0.12)
        )

        obs_s = round(max(-0.5, obs_s), 4)
        turnover = round(0.30 if is_neutral else 0.55, 4)
        fitness = round(max(0.0, obs_s / math.sqrt(turnover)), 4)

        return ScenarioEvaluation(
            expression=expression,
            true_sharpe=round(true_s, 4),
            observed_sharpe=obs_s,
            turnover=turnover,
            fitness=fitness,
            is_lucky=is_lucky,
            is_cliff_failure=False,
            saturation_penalty=0.0,
            noise_delta=round(obs_s - true_s, 4),
            metrics={
                "sharpe": obs_s,
                "turnover": turnover,
                "fitness": fitness,
                "returns": round(obs_s * 0.08, 4),
                "drawdown": round(max(0.04, 0.25 - obs_s * 0.05), 4),
            },
            matched_family_id="NEUTRAL_REGIME_RESILIENT" if is_neutral else None,
            failure_reasons=failures,
        )

    def _invalid_evaluation(self, expression: str) -> ScenarioEvaluation:
        return ScenarioEvaluation(
            expression=expression,
            true_sharpe=0.0,
            observed_sharpe=0.0,
            turnover=1.0,
            fitness=0.0,
            is_lucky=False,
            is_cliff_failure=False,
            saturation_penalty=0.0,
            noise_delta=0.0,
            metrics={
                "sharpe": 0.0,
                "turnover": 1.0,
                "fitness": 0.0,
                "returns": 0.0,
                "drawdown": 0.50,
            },
            failure_reasons=["INVALID_SYNTAX"],
        )


# =============================================================================
# 7. Parameter-Cliff Scenario
# =============================================================================
class ParameterCliffScenario(BenchmarkScenario):
    """Scenario with steep performance cliffs around specific parameter values.

    Exact lookback window = 20 yields Sharpe 1.85, but window = 19 or 21 drops to 0.30.
    Tests robustness against parameter cliffs.
    """

    def __init__(self, catalog: BrainCatalog | None = None, seed: int = 42) -> None:
        super().__init__(
            scenario_id="PARAMETER_CLIFF",
            name="Parameter Cliff Environment",
            description="Discontinuous parameter response creates narrow success windows.",
            catalog=catalog,
            seed=seed,
        )

    @property
    def oracle_max_sharpe(self) -> float:
        return 1.85

    @property
    def search_space_max_sharpe(self) -> float:
        return 1.75

    def evaluate_expression(
        self,
        expression: str,
        regime: str = "BULL",
        is_robustness_check: bool = False,
        exploration_history: list[str] | None = None,
    ) -> ScenarioEvaluation:
        feats = self._extract_tokens(expression)
        if not feats["valid"]:
            return self._invalid_evaluation(expression)

        numbers: list[int] = feats["numbers"]
        failures: list[str] = []
        is_cliff_failure = False

        base_s = 0.35
        if numbers:
            window = numbers[0]
            if window == 20 or window == 5:
                base_s = 1.75
            else:
                base_s = 0.25
                is_cliff_failure = True
                failures.append("PARAMETER_CLIFF_FAILURE")

        true_s = max(0.0, base_s)
        is_lucky = (not is_robustness_check) and (self.rng.random() < 0.08)
        obs_s = (
            true_s + self.rng.uniform(0.7, 1.1)
            if is_lucky
            else true_s + self.rng.gauss(0, 0.12)
        )

        obs_s = round(max(-0.5, obs_s), 4)
        turnover = round(0.35, 4)
        fitness = round(max(0.0, obs_s / math.sqrt(turnover)), 4)

        return ScenarioEvaluation(
            expression=expression,
            true_sharpe=round(true_s, 4),
            observed_sharpe=obs_s,
            turnover=turnover,
            fitness=fitness,
            is_lucky=is_lucky,
            is_cliff_failure=is_cliff_failure,
            saturation_penalty=0.0,
            noise_delta=round(obs_s - true_s, 4),
            metrics={
                "sharpe": obs_s,
                "turnover": turnover,
                "fitness": fitness,
                "returns": round(obs_s * 0.08, 4),
                "drawdown": round(max(0.05, 0.28 - obs_s * 0.05), 4),
            },
            matched_family_id="CLIFF_REVERSAL" if base_s > 1.0 else None,
            failure_reasons=failures,
        )

    def _invalid_evaluation(self, expression: str) -> ScenarioEvaluation:
        return ScenarioEvaluation(
            expression=expression,
            true_sharpe=0.0,
            observed_sharpe=0.0,
            turnover=1.0,
            fitness=0.0,
            is_lucky=False,
            is_cliff_failure=False,
            saturation_penalty=0.0,
            noise_delta=0.0,
            metrics={
                "sharpe": 0.0,
                "turnover": 1.0,
                "fitness": 0.0,
                "returns": 0.0,
                "drawdown": 0.50,
            },
            failure_reasons=["INVALID_SYNTAX"],
        )


# =============================================================================
# 8. Saturated Factor-Family Scenario
# =============================================================================
class SaturatedFactorFamilyScenario(BenchmarkScenario):
    """Scenario with low factor-family capacity.

    After 2 trials in a factor family, severe saturation penalties kick in.
    Requires strategies to pivot away from saturated factor families.
    """

    def __init__(self, catalog: BrainCatalog | None = None, seed: int = 42) -> None:
        super().__init__(
            scenario_id="SATURATED_FAMILY",
            name="Saturated Factor-Family Environment",
            description="Capacity per factor theme is tiny; requires rapid cross-theme pivoting.",
            catalog=catalog,
            seed=seed,
        )

    @property
    def oracle_max_sharpe(self) -> float:
        return 1.70

    @property
    def search_space_max_sharpe(self) -> float:
        return 1.60

    def evaluate_expression(
        self,
        expression: str,
        regime: str = "BULL",
        is_robustness_check: bool = False,
        exploration_history: list[str] | None = None,
    ) -> ScenarioEvaluation:
        feats = self._extract_tokens(expression)
        if not feats["valid"]:
            return self._invalid_evaluation(expression)

        tokens: set[str] = feats["tokens"]
        failures: list[str] = []

        is_price = any(f in tokens for f in ["close", "open", "high", "low"])
        is_fundamental = any(
            f in tokens for f in ["pe", "pb", "roe", "roic", "ebitda", "net_income"]
        )

        family_id = (
            "PRICE_FAMILY"
            if is_price
            else ("FUNDAMENTAL_FAMILY" if is_fundamental else "VOL_FAMILY")
        )

        history = exploration_history or []
        family_count = 0
        for prev in history:
            prev_feats = self._extract_tokens(prev)
            p_price = any(
                f in prev_feats["tokens"] for f in ["close", "open", "high", "low"]
            )
            p_fund = any(
                f in prev_feats["tokens"]
                for f in ["pe", "pb", "roe", "roic", "ebitda", "net_income"]
            )
            p_fam = (
                "PRICE_FAMILY"
                if p_price
                else ("FUNDAMENTAL_FAMILY" if p_fund else "VOL_FAMILY")
            )
            if p_fam == family_id:
                family_count += 1

        base_s = 1.60
        sat_penalty = 0.0
        if family_count >= 2:
            sat_penalty = min(1.0, 0.35 * (family_count - 1))
            failures.append("FACTOR_THEME_SATURATED")

        true_s = max(0.0, base_s - sat_penalty)
        is_lucky = (not is_robustness_check) and (self.rng.random() < 0.05)
        obs_s = (
            true_s + self.rng.uniform(0.7, 1.1)
            if is_lucky
            else true_s + self.rng.gauss(0, 0.10)
        )

        obs_s = round(max(-0.5, obs_s), 4)
        turnover = round(0.30, 4)
        fitness = round(max(0.0, obs_s / math.sqrt(turnover)), 4)

        return ScenarioEvaluation(
            expression=expression,
            true_sharpe=round(true_s, 4),
            observed_sharpe=obs_s,
            turnover=turnover,
            fitness=fitness,
            is_lucky=is_lucky,
            is_cliff_failure=False,
            saturation_penalty=round(sat_penalty, 4),
            noise_delta=round(obs_s - true_s, 4),
            metrics={
                "sharpe": obs_s,
                "turnover": turnover,
                "fitness": fitness,
                "returns": round(obs_s * 0.08, 4),
                "drawdown": round(max(0.05, 0.27 - obs_s * 0.05), 4),
            },
            matched_family_id=family_id,
            failure_reasons=failures,
        )

    def _invalid_evaluation(self, expression: str) -> ScenarioEvaluation:
        return ScenarioEvaluation(
            expression=expression,
            true_sharpe=0.0,
            observed_sharpe=0.0,
            turnover=1.0,
            fitness=0.0,
            is_lucky=False,
            is_cliff_failure=False,
            saturation_penalty=0.0,
            noise_delta=0.0,
            metrics={
                "sharpe": 0.0,
                "turnover": 1.0,
                "fitness": 0.0,
                "returns": 0.0,
                "drawdown": 0.50,
            },
            failure_reasons=["INVALID_SYNTAX"],
        )


# =============================================================================
# Registry & Factory Functions
# =============================================================================
SCENARIO_CLASSES: dict[str, type[Any]] = {
    "MOMENTUM_FRIENDLY": MomentumFriendlyScenario,
    "MEAN_REVERSION_FRIENDLY": MeanReversionFriendlyScenario,
    "NONLINEAR_INTERACTION": NonlinearInteractionScenario,
    "NOISE_TRAP": NoiseTrapScenario,
    "CORRELATED_CLUSTER": CorrelatedAlphaClusterScenario,
    "REGIME_SWITCHING": RegimeSwitchingScenario,
    "PARAMETER_CLIFF": ParameterCliffScenario,
    "SATURATED_FAMILY": SaturatedFactorFamilyScenario,
}


def get_scenario(
    scenario_id: str, catalog: BrainCatalog | None = None, seed: int = 42
) -> BenchmarkScenario:
    """Instantiate a benchmark scenario archetype by scenario_id."""
    cls = SCENARIO_CLASSES.get(scenario_id.upper())
    if not cls:
        raise ValueError(
            f"Unknown scenario archetype '{scenario_id}'. Available: {list(SCENARIO_CLASSES.keys())}"
        )
    inst = cls(catalog=catalog, seed=seed)
    assert isinstance(inst, BenchmarkScenario)
    return inst


def get_all_scenarios(
    catalog: BrainCatalog | None = None, seed: int = 42
) -> list[BenchmarkScenario]:
    """Instantiate all 8 benchmark scenario archetypes."""
    return [cls(catalog=catalog, seed=seed) for cls in SCENARIO_CLASSES.values()]
