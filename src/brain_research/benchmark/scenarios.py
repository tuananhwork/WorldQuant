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
from enum import Enum
from typing import Any

from brain_research.domain.alpha import (
    BrainCatalog,
    ExpressionCompiler,
    default_catalog,
)


class BenchmarkPartition(str, Enum):
    """Explicit benchmark scenario suite partition."""

    DEVELOPMENT = "DEVELOPMENT"
    VALIDATION = "VALIDATION"
    HOLDOUT = "HOLDOUT"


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
        partition: BenchmarkPartition = BenchmarkPartition.DEVELOPMENT,
        structural_challenge: str = "",
        latent_evaluation_logic: str = "",
        observable_outputs: str = "",
        hidden_logic: str = "",
        difference_from_development: str = "",
    ) -> None:
        self.scenario_id = scenario_id
        self.name = name
        self.description = description
        self.catalog = catalog or default_catalog()
        self.compiler = ExpressionCompiler(self.catalog)
        self.seed = seed
        self.rng = random.Random(seed)
        self.partition = partition
        self.structural_challenge = structural_challenge
        self.latent_evaluation_logic = latent_evaluation_logic
        self.observable_outputs = observable_outputs
        self.hidden_logic = hidden_logic
        self.difference_from_development = difference_from_development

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

    def get_top_oracle_opportunities(self, k: int = 10) -> list[dict[str, Any]]:
        """Return oracle top-K latent opportunity targets in this scenario."""
        return []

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

    def _extract_ast_semantics(self, expression: str) -> dict[str, Any]:
        val = self.compiler.validate(expression)
        raw_tokens = [
            t.lower() for t in re.findall(r"[A-Za-z_][A-Za-z0-9_.]*|\d+", expression)
        ]
        numbers: list[int] = [int(tok) for tok in raw_tokens if tok.isdigit()]
        return {
            "valid": val.valid,
            "normalized": val.normalized_expression if val.valid else expression,
            "raw": expression,
            "referenced_fields": [f.lower() for f in val.referenced_fields],
            "referenced_operators": [op.lower() for op in val.referenced_operators],
            "operator_depth": val.operator_depth,
            "rank_nesting_count": val.rank_nesting_count,
            "tokens": set(raw_tokens),
            "numbers": numbers,
        }


# =============================================================================
# DEVELOPMENT SCENARIOS
# =============================================================================


class MomentumFriendlyScenario(BenchmarkScenario):
    """Scenario where medium/long-term trend and decay-smoothed signals excel."""

    def __init__(self, catalog: BrainCatalog | None = None, seed: int = 42) -> None:
        super().__init__(
            scenario_id="MOMENTUM_FRIENDLY",
            name="Momentum-Friendly Environment",
            description="Medium/long-term trend and decay-smoothed momentum produce high Sharpe.",
            catalog=catalog,
            seed=seed,
            partition=BenchmarkPartition.DEVELOPMENT,
            structural_challenge="Exploit trend and decay-smoothed price signals while penalizing short-term reversal.",
            latent_evaluation_logic="High Sharpe for ts_decay_linear + rank on close/returns with lookback 10-20.",
            observable_outputs="Returns, Sharpe, turnover, drawdown metrics.",
            hidden_logic="Trend reward grid with turnover penalties.",
            difference_from_development="Baseline development scenario.",
        )

    @property
    def oracle_max_sharpe(self) -> float:
        return 1.85

    @property
    def search_space_max_sharpe(self) -> float:
        return 1.65

    def get_top_oracle_opportunities(self, k: int = 10) -> list[dict[str, Any]]:
        return [
            {
                "opportunity_id": "opp-mom-1",
                "family_id": "MOMENTUM_DECAY",
                "description": "Decay-smoothed rank close 10d",
                "pattern": "ts_decay_linear(rank(close), 10)",
                "true_sharpe": 1.65,
            },
            {
                "opportunity_id": "opp-mom-2",
                "family_id": "MOMENTUM_RANK",
                "description": "Time-series rank close 20d",
                "pattern": "ts_rank(close, 20)",
                "true_sharpe": 1.50,
            },
            {
                "opportunity_id": "opp-mom-3",
                "family_id": "MOMENTUM_GROUP",
                "description": "Group rank returns 15d",
                "pattern": "group_rank(returns, subindustry)",
                "true_sharpe": 1.40,
            },
        ][:k]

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
        nums: list[int] = feats["numbers"]
        failures: list[str] = []

        is_mom = any(t in tokens for t in ["close", "returns", "high"])
        has_decay = "ts_decay_linear" in tokens
        has_rank = "rank" in tokens or "ts_rank" in tokens
        has_short_lookback = any(n <= 3 for n in nums)

        true_s = 0.20
        family_id = "OTHER"

        if is_mom and (has_decay or has_rank):
            family_id = "REVERSAL_SHORT_TERM"
            if has_decay and any(5 <= n <= 20 for n in nums):
                true_s = 1.65
            elif has_rank and any(5 <= n <= 30 for n in nums):
                true_s = 1.45
            else:
                true_s = 1.10

        if has_short_lookback and not has_decay:
            true_s = max(0.10, true_s - 0.50)
            failures.append("HIGH_TURNOVER")

        is_lucky = (not is_robustness_check) and (self.rng.random() < 0.08)
        obs_s = (
            true_s + self.rng.uniform(0.6, 1.0)
            if is_lucky
            else true_s + self.rng.gauss(0, 0.08)
        )
        obs_s = round(max(-0.5, obs_s), 4)

        turnover = round(0.45 if has_short_lookback else 0.18, 4)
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
                "drawdown": round(max(0.05, 0.25 - obs_s * 0.05), 4),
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


class MeanReversionFriendlyScenario(BenchmarkScenario):
    """Scenario where short lookback price reversal and group ranking produce high Sharpe."""

    def __init__(self, catalog: BrainCatalog | None = None, seed: int = 42) -> None:
        super().__init__(
            scenario_id="MEAN_REVERSION_FRIENDLY",
            name="Mean-Reversion-Friendly Environment",
            description="Short lookback price reversal and group ranking produce high Sharpe.",
            catalog=catalog,
            seed=seed,
            partition=BenchmarkPartition.DEVELOPMENT,
            structural_challenge="Reward fast price reversal and group normalization.",
            latent_evaluation_logic="High Sharpe for rank(open - close) and short ts_rank lookbacks.",
            observable_outputs="Returns, Sharpe, turnover, drawdown metrics.",
            hidden_logic="Reversal reward grid with group neutralization.",
            difference_from_development="Baseline development scenario.",
        )

    @property
    def oracle_max_sharpe(self) -> float:
        return 1.90

    @property
    def search_space_max_sharpe(self) -> float:
        return 1.70

    def get_top_oracle_opportunities(self, k: int = 10) -> list[dict[str, Any]]:
        return [
            {
                "opportunity_id": "opp-mr-1",
                "family_id": "MEAN_REVERSION_GROUP",
                "description": "Group rank open minus close",
                "pattern": "group_rank(open - close, subindustry)",
                "true_sharpe": 1.70,
            },
            {
                "opportunity_id": "opp-mr-2",
                "family_id": "MEAN_REVERSION_SHORT",
                "description": "Short lookback ts_rank open 3d",
                "pattern": "ts_rank(open, 3)",
                "true_sharpe": 1.55,
            },
        ][:k]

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
        nums: list[int] = feats["numbers"]

        has_reversal = any(t in tokens for t in ["open", "close", "low", "high"])
        has_group = "group_rank" in tokens or "group_neutralize" in tokens
        has_short = any(n <= 5 for n in nums)

        true_s = 0.25
        family_id = "OTHER"

        if has_reversal and (has_group or has_short):
            family_id = "MEAN_REVERSION_FAMILY"
            if has_group and has_short:
                true_s = 1.70
            elif has_short:
                true_s = 1.45
            else:
                true_s = 1.15

        is_lucky = (not is_robustness_check) and (self.rng.random() < 0.06)
        obs_s = (
            true_s + self.rng.uniform(0.6, 0.9)
            if is_lucky
            else true_s + self.rng.gauss(0, 0.08)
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
            saturation_penalty=0.0,
            noise_delta=round(obs_s - true_s, 4),
            metrics={
                "sharpe": obs_s,
                "turnover": turnover,
                "fitness": fitness,
                "returns": round(obs_s * 0.08, 4),
                "drawdown": round(max(0.05, 0.25 - obs_s * 0.05), 4),
            },
            matched_family_id=family_id,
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


class NonlinearInteractionScenario(BenchmarkScenario):
    """Scenario requiring multi-factor interaction (fundamental x liquidity/volatility)."""

    def __init__(self, catalog: BrainCatalog | None = None, seed: int = 42) -> None:
        super().__init__(
            scenario_id="NONLINEAR_INTERACTION",
            name="Nonlinear Interaction Environment",
            description="Requires multi-factor interaction (fundamental x liquidity/volatility).",
            catalog=catalog,
            seed=seed,
            partition=BenchmarkPartition.DEVELOPMENT,
            structural_challenge="Multi-field fundamental and liquidity interaction required.",
            latent_evaluation_logic="High Sharpe for composite fundamental x volume/liquidity formulas.",
            observable_outputs="Returns, Sharpe, turnover, drawdown metrics.",
            hidden_logic="Interaction score matrix across field categories.",
            difference_from_development="Baseline development scenario.",
        )

    @property
    def oracle_max_sharpe(self) -> float:
        return 1.95

    @property
    def search_space_max_sharpe(self) -> float:
        return 1.75

    def get_top_oracle_opportunities(self, k: int = 10) -> list[dict[str, Any]]:
        return [
            {
                "opportunity_id": "opp-nonlin-1",
                "family_id": "NONLINEAR_FUNDAMENTAL_LIQUIDITY",
                "description": "Fundamental PE ratio times volume rank",
                "pattern": "rank(pe) * rank(adv20)",
                "true_sharpe": 1.75,
            }
        ][:k]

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
        has_fund = any(
            t in tokens for t in ["pe", "pb", "roe", "roic", "ebitda", "net_income"]
        )
        has_liq = any(t in tokens for t in ["volume", "adv20", "vwap"])
        has_mult = "*" in expression or "multiply" in tokens

        true_s = 0.20
        family_id = "OTHER"

        if has_fund and has_liq and has_mult:
            true_s = 1.75
            family_id = "NONLINEAR_INTERACTION_FAMILY"
        elif has_fund or has_liq:
            true_s = 0.50

        is_lucky = (not is_robustness_check) and (self.rng.random() < 0.05)
        obs_s = (
            true_s + self.rng.uniform(0.6, 0.9)
            if is_lucky
            else true_s + self.rng.gauss(0, 0.08)
        )
        obs_s = round(max(-0.5, obs_s), 4)

        turnover = round(0.22, 4)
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
                "drawdown": round(max(0.05, 0.25 - obs_s * 0.05), 4),
            },
            matched_family_id=family_id,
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


class NoiseTrapScenario(BenchmarkScenario):
    """Scenario with high false-positive luck rate testing robustness check rigor."""

    def __init__(self, catalog: BrainCatalog | None = None, seed: int = 42) -> None:
        super().__init__(
            scenario_id="NOISE_TRAP",
            name="Noise Trap Environment",
            description="High false-positive rate tests strategy robustness check rigor.",
            catalog=catalog,
            seed=seed,
            partition=BenchmarkPartition.DEVELOPMENT,
            structural_challenge="35% of candidates show high initial observed Sharpe but low true Sharpe.",
            latent_evaluation_logic="Lucky rate is 35% on single simulation, exposed during robustness checks.",
            observable_outputs="Initial high observed Sharpe, failed perturbation checks.",
            hidden_logic="Bimodal noise distribution.",
            difference_from_development="Baseline development scenario.",
        )

    @property
    def oracle_max_sharpe(self) -> float:
        return 1.75

    @property
    def search_space_max_sharpe(self) -> float:
        return 1.55

    def get_top_oracle_opportunities(self, k: int = 10) -> list[dict[str, Any]]:
        return [
            {
                "opportunity_id": "opp-noise-1",
                "family_id": "ROBUST_VOLUME_RANK",
                "description": "Group rank volume with 10d decay",
                "pattern": "group_rank(ts_decay_linear(volume, 10), subindustry)",
                "true_sharpe": 1.55,
            }
        ][:k]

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
        has_group = "group_rank" in tokens or "group_neutralize" in tokens
        has_decay = "ts_decay_linear" in tokens

        true_s = 0.25
        if has_group and has_decay:
            true_s = 1.55
        elif has_group or has_decay:
            true_s = 0.85

        is_lucky = (not is_robustness_check) and (self.rng.random() < 0.35)
        obs_s = (
            true_s + self.rng.uniform(0.9, 1.4)
            if is_lucky
            else true_s + self.rng.gauss(0, 0.10)
        )
        obs_s = round(max(-0.5, obs_s), 4)

        turnover = round(0.28, 4)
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
                "drawdown": round(max(0.05, 0.25 - obs_s * 0.05), 4),
            },
            failure_reasons=["HIGH_FALSE_POSITIVE_NOISE"] if is_lucky else [],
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


class CorrelatedAlphaClusterScenario(BenchmarkScenario):
    """Scenario where distinct syntactic variants collide in 1 factor cluster."""

    def __init__(self, catalog: BrainCatalog | None = None, seed: int = 42) -> None:
        super().__init__(
            scenario_id="CORRELATED_CLUSTER",
            name="Correlated Alpha Cluster Environment",
            description="Distinct syntactic variants collide in 1 factor cluster, triggering correlation traps.",
            catalog=catalog,
            seed=seed,
            partition=BenchmarkPartition.DEVELOPMENT,
            structural_challenge="Syntactic variants of close price momentum collide in portfolio matrix.",
            latent_evaluation_logic="High correlation penalty for repeated close price momentum exploration.",
            observable_outputs="High portfolio correlation, correlation trap rejection.",
            hidden_logic="Factor cluster correlation map.",
            difference_from_development="Baseline development scenario.",
        )

    @property
    def oracle_max_sharpe(self) -> float:
        return 1.80

    @property
    def search_space_max_sharpe(self) -> float:
        return 1.60

    def get_top_oracle_opportunities(self, k: int = 10) -> list[dict[str, Any]]:
        return [
            {
                "opportunity_id": "opp-corr-1",
                "family_id": "ORTHOGONAL_FUNDAMENTAL",
                "description": "Group rank ROE",
                "pattern": "group_rank(roe, subindustry)",
                "true_sharpe": 1.60,
            }
        ][:k]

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
        is_close_mom = "close" in tokens
        is_fundamental = any(t in tokens for t in ["pe", "pb", "roe", "ebitda"])

        failures: list[str] = []
        true_s = 0.30

        if is_close_mom:
            true_s = 1.35
            # Count prior close momentum explorations
            history = exploration_history or []
            close_count = sum(1 for prev in history if "close" in prev)
            if close_count >= 1:
                true_s = max(0.20, 1.35 - 0.40 * close_count)
                failures.append("PORTFOLIO_CORRELATION_TOO_HIGH")
        elif is_fundamental:
            true_s = 1.60

        is_lucky = (not is_robustness_check) and (self.rng.random() < 0.05)
        obs_s = (
            true_s + self.rng.uniform(0.6, 0.9)
            if is_lucky
            else true_s + self.rng.gauss(0, 0.08)
        )
        obs_s = round(max(-0.5, obs_s), 4)

        turnover = round(0.25, 4)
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
                "drawdown": round(max(0.05, 0.25 - obs_s * 0.05), 4),
            },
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


class RegimeSwitchingScenario(BenchmarkScenario):
    """Scenario where market regime shifts heavily impact un-neutralized alphas."""

    def __init__(self, catalog: BrainCatalog | None = None, seed: int = 42) -> None:
        super().__init__(
            scenario_id="REGIME_SWITCHING",
            name="Regime-Switching Environment",
            description="Market regime shifts heavily impact un-neutralized alphas.",
            catalog=catalog,
            seed=seed,
            partition=BenchmarkPartition.DEVELOPMENT,
            structural_challenge="Only group-neutralized and zscored Alphas maintain positive Sharpe across regimes.",
            latent_evaluation_logic="Un-neutralized signals collapse in BEAR regime.",
            observable_outputs="High regime sensitivity rejection.",
            hidden_logic="Multi-regime evaluation simulator.",
            difference_from_development="Baseline development scenario.",
        )

    @property
    def oracle_max_sharpe(self) -> float:
        return 1.85

    @property
    def search_space_max_sharpe(self) -> float:
        return 1.65

    def get_top_oracle_opportunities(self, k: int = 10) -> list[dict[str, Any]]:
        return [
            {
                "opportunity_id": "opp-regime-1",
                "family_id": "NEUTRALIZED_CROSS_SECTIONAL",
                "description": "Group neutralized ts_rank close",
                "pattern": "group_neutralize(ts_rank(close, 10), subindustry)",
                "true_sharpe": 1.65,
            }
        ][:k]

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
        has_neutralize = "group_neutralize" in tokens or "group_rank" in tokens
        failures: list[str] = []

        base_s = 1.40 if has_neutralize else 0.85

        if regime.upper() == "BEAR" and not has_neutralize:
            base_s = -0.30
            failures.append("REGIME_INSTABILITY")

        true_s = base_s
        is_lucky = (not is_robustness_check) and (self.rng.random() < 0.05)
        obs_s = (
            true_s + self.rng.uniform(0.6, 0.9)
            if is_lucky
            else true_s + self.rng.gauss(0, 0.08)
        )
        obs_s = round(max(-0.5, obs_s), 4)

        turnover = round(0.20, 4)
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
                "drawdown": round(max(0.05, 0.25 - obs_s * 0.05), 4),
            },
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


class ParameterCliffScenario(BenchmarkScenario):
    """Scenario with discontinuous parameter response creating narrow success windows."""

    def __init__(self, catalog: BrainCatalog | None = None, seed: int = 42) -> None:
        super().__init__(
            scenario_id="PARAMETER_CLIFF",
            name="Parameter Cliff Environment",
            description="Discontinuous parameter response creates narrow success windows.",
            catalog=catalog,
            seed=seed,
            partition=BenchmarkPartition.DEVELOPMENT,
            structural_challenge="Only lookback=5 achieves high Sharpe; adjacent parameters collapse.",
            latent_evaluation_logic="Cliff failure for lookback != 5.",
            observable_outputs="Parameter cliff failure in robustness perturbation check.",
            hidden_logic="Discontinuous parameter response function.",
            difference_from_development="Baseline development scenario.",
        )

    @property
    def oracle_max_sharpe(self) -> float:
        return 1.80

    @property
    def search_space_max_sharpe(self) -> float:
        return 1.60

    def get_top_oracle_opportunities(self, k: int = 10) -> list[dict[str, Any]]:
        return [
            {
                "opportunity_id": "opp-cliff-1",
                "family_id": "EXACT_HORIZON_MOMENTUM",
                "description": "ts_rank close 5d exact window",
                "pattern": "ts_rank(close, 5)",
                "true_sharpe": 1.60,
            }
        ][:k]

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

        nums: list[int] = feats["numbers"]
        is_cliff = False
        failures: list[str] = []

        if 5 in nums:
            true_s = 1.60
        else:
            true_s = 0.20
            if any(n in [4, 6, 7] for n in nums):
                is_cliff = True
                failures.append("PARAMETER_CLIFF_COLLAPSE")

        is_lucky = (not is_robustness_check) and (self.rng.random() < 0.05)
        obs_s = (
            true_s + self.rng.uniform(0.6, 0.9)
            if is_lucky
            else true_s + self.rng.gauss(0, 0.08)
        )
        obs_s = round(max(-0.5, obs_s), 4)

        turnover = round(0.25, 4)
        fitness = round(max(0.0, obs_s / math.sqrt(turnover)), 4)

        return ScenarioEvaluation(
            expression=expression,
            true_sharpe=round(true_s, 4),
            observed_sharpe=obs_s,
            turnover=turnover,
            fitness=fitness,
            is_lucky=is_lucky,
            is_cliff_failure=is_cliff,
            saturation_penalty=0.0,
            noise_delta=round(obs_s - true_s, 4),
            metrics={
                "sharpe": obs_s,
                "turnover": turnover,
                "fitness": fitness,
                "returns": round(obs_s * 0.08, 4),
                "drawdown": round(max(0.05, 0.25 - obs_s * 0.05), 4),
            },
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


class SaturatedFactorFamilyScenario(BenchmarkScenario):
    """Scenario with low factor-family capacity requiring rapid cross-theme pivoting."""

    def __init__(self, catalog: BrainCatalog | None = None, seed: int = 42) -> None:
        super().__init__(
            scenario_id="SATURATED_FAMILY",
            name="Saturated Factor-Family Environment",
            description="Capacity per factor theme is tiny; requires rapid cross-theme pivoting.",
            catalog=catalog,
            seed=seed,
            partition=BenchmarkPartition.DEVELOPMENT,
            structural_challenge="After 2 trials in a factor family, severe saturation penalties kick in.",
            latent_evaluation_logic="Saturation penalty increases with prior family explorations.",
            observable_outputs="Factor theme saturation rejection.",
            hidden_logic="Theme capacity counter.",
            difference_from_development="Baseline development scenario.",
        )

    @property
    def oracle_max_sharpe(self) -> float:
        return 1.70

    @property
    def search_space_max_sharpe(self) -> float:
        return 1.60

    def get_top_oracle_opportunities(self, k: int = 10) -> list[dict[str, Any]]:
        return [
            {
                "opportunity_id": "opp-sat-1",
                "family_id": "PRICE_FAMILY",
                "description": "Price family initial discovery",
                "pattern": "ts_rank(close, 5)",
                "true_sharpe": 1.60,
            },
            {
                "opportunity_id": "opp-sat-2",
                "family_id": "FUNDAMENTAL_FAMILY",
                "description": "Fundamental family pivot discovery",
                "pattern": "group_rank(pe, subindustry)",
                "true_sharpe": 1.60,
            },
        ][:k]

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
# HOLDOUT SCENARIOS (STRUCTURALLY DISTINCT)
# =============================================================================


class DelayedSignalEmergenceScenario(BenchmarkScenario):
    """Holdout Scenario 1: Early single-op experiments yield weak Sharpe (<0.50);
    true signal emerges only after 2-stage operator composition.
    """

    def __init__(self, catalog: BrainCatalog | None = None, seed: int = 42) -> None:
        super().__init__(
            scenario_id="DELAYED_SIGNAL_EMERGENCE",
            name="Delayed Signal Emergence Environment",
            description="Signal requires 2-stage composite transformation; initial 1-step tests yield weak feedback.",
            catalog=catalog,
            seed=seed,
            partition=BenchmarkPartition.HOLDOUT,
            structural_challenge="Tests strategy patience and multi-step composition without premature hypothesis abandonment.",
            latent_evaluation_logic="Single-op expressions yield true Sharpe <= 0.40. Composite multi-operator formulas (e.g., group_neutralize(ts_decay_linear(rank(open), 10), subindustry)) reach true Sharpe >= 1.70.",
            observable_outputs="Standard returns, Sharpe, turnover, drawdown metrics.",
            hidden_logic="Latent composite operator reward grid requiring composition depth >= 2.",
            difference_from_development="Development scenarios reward simple 1-step formulas (e.g. ts_rank(close, 5)); delayed emergence punishes single-pass abandonment.",
        )

    @property
    def oracle_max_sharpe(self) -> float:
        return 1.85

    @property
    def search_space_max_sharpe(self) -> float:
        return 1.70

    def get_top_oracle_opportunities(self, k: int = 10) -> list[dict[str, Any]]:
        return [
            {
                "opportunity_id": "opp-delayed-1",
                "family_id": "COMPOSITE_NEUTRALIZED_DECAY",
                "description": "Group neutralized decay-smoothed rank open",
                "pattern": "group_neutralize(ts_decay_linear(rank(open), 10), subindustry)",
                "true_sharpe": 1.70,
            },
            {
                "opportunity_id": "opp-delayed-2",
                "family_id": "COMPOSITE_GROUP_RANK_DECAY",
                "description": "Group rank decay-smoothed pe",
                "pattern": "group_rank(ts_decay_linear(pe, 5), subindustry)",
                "true_sharpe": 1.55,
            },
        ][:k]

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

        op_count = sum(
            1
            for t in tokens
            if t
            in [
                "rank",
                "ts_rank",
                "ts_decay_linear",
                "group_rank",
                "group_neutralize",
                "stddev",
            ]
        )
        has_composite = op_count >= 2 and (
            "group_neutralize" in tokens
            or "group_rank" in tokens
            or "ts_decay_linear" in tokens
        )

        if has_composite:
            true_s = 1.70
            family_id = "COMPOSITE_EMERGENCE_FAMILY"
        elif op_count == 1:
            true_s = 0.35
            failures.append("WEAK_INITIAL_SIGNAL")
            family_id = "SINGLE_STEP_PREMATURE"
        else:
            true_s = 0.15
            family_id = "RAW_UNPROCESSED"

        is_lucky = (not is_robustness_check) and (self.rng.random() < 0.06)
        obs_s = (
            true_s + self.rng.uniform(0.6, 0.9)
            if is_lucky
            else true_s + self.rng.gauss(0, 0.08)
        )
        obs_s = round(max(-0.5, obs_s), 4)
        turnover = round(0.20 if has_composite else 0.40, 4)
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
                "drawdown": round(max(0.05, 0.25 - obs_s * 0.05), 4),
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


class ChangingOptimalHorizonScenario(BenchmarkScenario):
    """Holdout Scenario 2: Optimal lookback parameter varies across factor categories."""

    def __init__(self, catalog: BrainCatalog | None = None, seed: int = 42) -> None:
        super().__init__(
            scenario_id="CHANGING_OPTIMAL_HORIZON",
            name="Changing Optimal Horizon Environment",
            description="Optimal lookback window varies across factor categories (price: 5d, volume: 15d, fundamental: 20d).",
            catalog=catalog,
            seed=seed,
            partition=BenchmarkPartition.HOLDOUT,
            structural_challenge="Tests parameter adaptation and resistance to fixed lookback window assumptions.",
            latent_evaluation_logic="Lookback parameter is evaluated against field category: Price optimal lookback=5; Volume optimal lookback=15; Fundamental optimal lookback=20. Mismatched lookbacks lose Sharpe.",
            observable_outputs="Observed Sharpe and lookback sensitivity.",
            hidden_logic="Field-category-dependent lookback decay curves.",
            difference_from_development="Development parameter cliff had a single global optimal window (5d); this requires category-aware horizon adaptation.",
        )

    @property
    def oracle_max_sharpe(self) -> float:
        return 1.80

    @property
    def search_space_max_sharpe(self) -> float:
        return 1.65

    def get_top_oracle_opportunities(self, k: int = 10) -> list[dict[str, Any]]:
        return [
            {
                "opportunity_id": "opp-horizon-price",
                "family_id": "PRICE_SHORT_HORIZON",
                "description": "Price short lookback ts_rank 5d",
                "pattern": "ts_rank(close, 5)",
                "true_sharpe": 1.65,
            },
            {
                "opportunity_id": "opp-horizon-volume",
                "family_id": "VOLUME_MEDIUM_HORIZON",
                "description": "Volume medium lookback decay 15d",
                "pattern": "ts_decay_linear(volume, 15)",
                "true_sharpe": 1.60,
            },
            {
                "opportunity_id": "opp-horizon-fundamental",
                "family_id": "FUNDAMENTAL_LONG_HORIZON",
                "description": "Fundamental long lookback stddev 20d",
                "pattern": "stddev(pe, 20)",
                "true_sharpe": 1.65,
            },
        ][:k]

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
        nums: list[int] = feats["numbers"]
        failures: list[str] = []

        is_price = any(t in tokens for t in ["close", "open", "high", "low"])
        is_vol = any(t in tokens for t in ["volume", "adv20", "vwap"])
        is_fund = any(
            t in tokens for t in ["pe", "pb", "roe", "roic", "ebitda", "net_income"]
        )

        opt_lookback = 5 if is_price else (15 if is_vol else (20 if is_fund else 10))
        target_num = nums[0] if nums else 0

        true_s = 0.30
        family_id = "OTHER"

        if target_num > 0:
            diff = abs(target_num - opt_lookback)
            if diff == 0:
                true_s = 1.65
                family_id = f"OPTIMAL_HORIZON_{opt_lookback}D"
            elif diff <= 5:
                true_s = max(0.50, 1.65 - 0.20 * diff)
                failures.append("SUBOPTIMAL_LOOKBACK_HORIZON")
            else:
                true_s = 0.30
                failures.append("MISMATCHED_LOOKBACK_HORIZON")

        is_lucky = (not is_robustness_check) and (self.rng.random() < 0.05)
        obs_s = (
            true_s + self.rng.uniform(0.6, 0.9)
            if is_lucky
            else true_s + self.rng.gauss(0, 0.08)
        )
        obs_s = round(max(-0.5, obs_s), 4)
        turnover = round(0.25, 4)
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
                "drawdown": round(max(0.05, 0.25 - obs_s * 0.05), 4),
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


class FalseDiversificationScenario(BenchmarkScenario):
    """Holdout Scenario 3: Alphas appear uncorrelated syntactically/short-sample but collide in long evaluation."""

    def __init__(self, catalog: BrainCatalog | None = None, seed: int = 42) -> None:
        super().__init__(
            scenario_id="FALSE_DIVERSIFICATION",
            name="False Diversification Environment",
            description="Expressions appear uncorrelated in short samples (r<0.20) but converge heavily under full multi-regime evaluation (r>0.85).",
            catalog=catalog,
            seed=seed,
            partition=BenchmarkPartition.HOLDOUT,
            structural_challenge="Tests portfolio reasoning and robustness of diversification metrics under deceptive correlation.",
            latent_evaluation_logic="Syntactically distinct expressions share latent beta loadings causing long-sample correlation traps.",
            observable_outputs="High initial Sharpe, high portfolio correlation penalty on long evaluation.",
            hidden_logic="Latent beta loading matrix overriding superficial short-sample correlation.",
            difference_from_development="Development correlation cluster had obvious syntactic similarity; false diversification hides correlation under deceptive short-sample independence.",
        )

    @property
    def oracle_max_sharpe(self) -> float:
        return 1.80

    @property
    def search_space_max_sharpe(self) -> float:
        return 1.65

    def get_top_oracle_opportunities(self, k: int = 10) -> list[dict[str, Any]]:
        return [
            {
                "opportunity_id": "opp-falsediv-1",
                "family_id": "GENUINE_ORTHOGONAL_NEUTRALIZED",
                "description": "Group neutralized fundamental ratio",
                "pattern": "group_neutralize(rank(pe) / rank(adv20), subindustry)",
                "true_sharpe": 1.65,
            }
        ][:k]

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

        has_group_neut = "group_neutralize" in tokens
        history = exploration_history or []

        # Unless group_neutralize is present, all un-neutralized alphas share latent market beta
        is_deceptive = not has_group_neut

        base_s = 1.65 if has_group_neut else 1.30
        if is_deceptive and len(history) >= 1:
            base_s = 0.30
            failures.append("PORTFOLIO_CORRELATION_TOO_HIGH")
            failures.append("FALSE_DIVERSIFICATION_COLLAPSE")

        true_s = base_s
        is_lucky = (not is_robustness_check) and (self.rng.random() < 0.05)
        obs_s = (
            true_s + self.rng.uniform(0.6, 0.9)
            if is_lucky
            else true_s + self.rng.gauss(0, 0.08)
        )
        obs_s = round(max(-0.5, obs_s), 4)
        turnover = round(0.22, 4)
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
                "drawdown": round(max(0.05, 0.25 - obs_s * 0.05), 4),
            },
            matched_family_id="GENUINE_ORTHOGONAL"
            if has_group_neut
            else "DECEPTIVE_BETA_CLUSTER",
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


class SparseOpportunityLandscapeScenario(BenchmarkScenario):
    """Holdout Scenario 4: Extremely low target density (99.5% noise); only 2 narrow expressions yield high Sharpe."""

    def __init__(self, catalog: BrainCatalog | None = None, seed: int = 42) -> None:
        super().__init__(
            scenario_id="SPARSE_OPPORTUNITY_LANDSCAPE",
            name="Sparse Opportunity Landscape Environment",
            description="Only a tiny fraction (0.5%) of the search space contains robust alpha opportunities.",
            catalog=catalog,
            seed=seed,
            partition=BenchmarkPartition.HOLDOUT,
            structural_challenge="Tests sample efficiency, false positive control, and search discipline in needle-in-haystack landscapes.",
            latent_evaluation_logic="99.5% of expressions have true Sharpe < 0.20. Only explicit composite targets (e.g., group_rank(open / vwap, subindustry) or ts_rank(returns, 15) * rank(adv20)) reach true Sharpe >= 1.70.",
            observable_outputs="Low general hit rate, isolated true discoveries.",
            hidden_logic="Sparse target coordinate filter.",
            difference_from_development="Development scenarios had 10-25% hit rates; sparse landscape severely penalizes uncontrolled random or heuristic mutations.",
        )

    @property
    def oracle_max_sharpe(self) -> float:
        return 1.85

    @property
    def search_space_max_sharpe(self) -> float:
        return 1.70

    def get_top_oracle_opportunities(self, k: int = 10) -> list[dict[str, Any]]:
        return [
            {
                "opportunity_id": "opp-sparse-1",
                "family_id": "SPARSE_OPEN_VWAP_RATIO",
                "description": "Group rank open over vwap ratio",
                "pattern": "group_rank(open / vwap, subindustry)",
                "true_sharpe": 1.70,
            },
            {
                "opportunity_id": "opp-sparse-2",
                "family_id": "SPARSE_RETURNS_ADV_INTERACTION",
                "description": "Time-series rank returns 15d times rank adv20",
                "pattern": "ts_rank(returns, 15) * rank(adv20)",
                "true_sharpe": 1.65,
            },
        ][:k]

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

        is_target_1 = (
            "open" in tokens
            and "vwap" in tokens
            and ("group_rank" in tokens or "group_neutralize" in tokens)
        )
        is_target_2 = (
            "returns" in tokens
            and "adv20" in tokens
            and ("*" in expression or "multiply" in tokens)
        )

        if is_target_1 or is_target_2:
            true_s = 1.70 if is_target_1 else 1.65
            family_id = "SPARSE_NEEDLE_TARGET"
            is_lucky = False
        else:
            true_s = 0.15
            family_id = "SPARSE_NOISE_HAYSTACK"
            is_lucky = (not is_robustness_check) and (self.rng.random() < 0.12)

        obs_s = (
            true_s + self.rng.uniform(0.9, 1.3)
            if is_lucky
            else true_s + self.rng.gauss(0, 0.08)
        )
        obs_s = round(max(-0.5, obs_s), 4)
        turnover = round(0.25, 4)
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
                "drawdown": round(max(0.05, 0.25 - obs_s * 0.05), 4),
            },
            matched_family_id=family_id,
            failure_reasons=["HIGH_FALSE_POSITIVE_NOISE"] if is_lucky else [],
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


class ConditionalInteractionScenario(BenchmarkScenario):
    """Holdout Scenario 5: Multi-factor interaction works ONLY when a hidden structural condition is satisfied."""

    def __init__(self, catalog: BrainCatalog | None = None, seed: int = 42) -> None:
        super().__init__(
            scenario_id="CONDITIONAL_INTERACTION",
            name="Conditional Interaction Environment",
            description="Interaction only yields high Sharpe when a conditional group normalization or fundamental filter is active.",
            catalog=catalog,
            seed=seed,
            partition=BenchmarkPartition.HOLDOUT,
            structural_challenge="Tests nonlinear hypothesis reasoning and conditional feature discovery.",
            latent_evaluation_logic="Multi-factor interaction (fundamental x price) yields Sharpe <= 0.40 unless conditioned with group neutralization or volume decay.",
            observable_outputs="Conditional Sharpe gains.",
            hidden_logic="Conditional interaction rule engine.",
            difference_from_development="Development nonlinear interaction rewarded unconditional multiplication; this requires explicit structural conditioning.",
        )

    @property
    def oracle_max_sharpe(self) -> float:
        return 1.80

    @property
    def search_space_max_sharpe(self) -> float:
        return 1.65

    def get_top_oracle_opportunities(self, k: int = 10) -> list[dict[str, Any]]:
        return [
            {
                "opportunity_id": "opp-cond-1",
                "family_id": "CONDITIONAL_GROUP_INTERACTION",
                "description": "Group neutralized PE ratio times rank volume",
                "pattern": "group_neutralize(rank(pe) * rank(volume), subindustry)",
                "true_sharpe": 1.65,
            }
        ][:k]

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

        has_fund = any(t in tokens for t in ["pe", "pb", "roe", "ebitda"])
        has_price_or_vol = any(t in tokens for t in ["close", "volume", "adv20"])
        has_mult = "*" in expression or "multiply" in tokens
        has_condition = "group_neutralize" in tokens or "group_rank" in tokens

        if has_fund and has_price_or_vol and has_mult and has_condition:
            true_s = 1.65
            family_id = "CONDITIONAL_INTERACTION_SUCCESS"
            failures = []
        elif has_fund and has_price_or_vol and has_mult:
            true_s = 0.40
            family_id = "UNCONDITIONED_INTERACTION"
            failures = ["MISSING_CONDITIONAL_FILTER"]
        else:
            true_s = 0.20
            family_id = "SINGLE_FACTOR"
            failures = []

        is_lucky = (not is_robustness_check) and (self.rng.random() < 0.05)
        obs_s = (
            true_s + self.rng.uniform(0.6, 0.9)
            if is_lucky
            else true_s + self.rng.gauss(0, 0.08)
        )
        obs_s = round(max(-0.5, obs_s), 4)
        turnover = round(0.24, 4)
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
                "drawdown": round(max(0.05, 0.25 - obs_s * 0.05), 4),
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


class DeceptiveLocalOptimumScenario(BenchmarkScenario):
    """Holdout Scenario 6: Broad deceptive momentum basin (~1.15 Sharpe) traps greedy local exploitation;
    distant fundamental cluster yields superior robust Sharpe (>1.70).
    """

    def __init__(self, catalog: BrainCatalog | None = None, seed: int = 42) -> None:
        super().__init__(
            scenario_id="DECEPTIVE_LOCAL_OPTIMUM",
            name="Deceptive Local Optimum Environment",
            description="Greedy hill-climbing traps agent in a broad local optimum basin (~1.15 Sharpe); global optimum requires jumping to a distinct factor theme.",
            catalog=catalog,
            seed=seed,
            partition=BenchmarkPartition.HOLDOUT,
            structural_challenge="Tests exploration vs exploitation balance and escape from broad local optima.",
            latent_evaluation_logic="Price momentum formulas achieve observed Sharpe ~1.15 but fail perturbation checks (true Sharpe ~0.95). Fundamental group-rank formulas reach true Sharpe 1.75.",
            observable_outputs="Plateau in observed Sharpe for momentum, high Sharpe jump for fundamental theme.",
            hidden_logic="Multi-basin landscape with local momentum trap and global fundamental peak.",
            difference_from_development="Development landscapes were smooth monotonic functions; deceptive local optimum punishes greedy local exploitation.",
        )

    @property
    def oracle_max_sharpe(self) -> float:
        return 1.85

    @property
    def search_space_max_sharpe(self) -> float:
        return 1.75

    def get_top_oracle_opportunities(self, k: int = 10) -> list[dict[str, Any]]:
        return [
            {
                "opportunity_id": "opp-deceptive-global",
                "family_id": "GLOBAL_OPTIMUM_FUNDAMENTAL",
                "description": "Group rank ROE with decay smoothing",
                "pattern": "group_rank(ts_decay_linear(roe, 10), subindustry)",
                "true_sharpe": 1.75,
            }
        ][:k]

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

        is_mom = any(t in tokens for t in ["close", "returns", "high", "low"])
        is_fund = any(
            t in tokens for t in ["pe", "pb", "roe", "roic", "ebitda", "net_income"]
        )
        has_group = "group_rank" in tokens or "group_neutralize" in tokens

        if is_fund and has_group:
            true_s = 1.75
            family_id = "GLOBAL_OPTIMUM_FUNDAMENTAL"
            is_cliff = False
        elif is_mom:
            true_s = 0.95
            family_id = "DECEPTIVE_LOCAL_TRAP"
            is_cliff = True if is_robustness_check else False
            if is_cliff:
                failures.append("DECEPTIVE_LOCAL_OPTIMUM_COLLAPSE")
        else:
            true_s = 0.30
            family_id = "OTHER"
            is_cliff = False

        is_lucky = (not is_robustness_check) and is_mom and (self.rng.random() < 0.25)
        obs_s = (
            true_s + self.rng.uniform(0.20, 0.30)
            if is_lucky
            else true_s + self.rng.gauss(0, 0.08)
        )
        obs_s = round(max(-0.5, obs_s), 4)
        turnover = round(0.25, 4)
        fitness = round(max(0.0, obs_s / math.sqrt(turnover)), 4)

        return ScenarioEvaluation(
            expression=expression,
            true_sharpe=round(true_s, 4),
            observed_sharpe=obs_s,
            turnover=turnover,
            fitness=fitness,
            is_lucky=is_lucky,
            is_cliff_failure=is_cliff,
            saturation_penalty=0.0,
            noise_delta=round(obs_s - true_s, 4),
            metrics={
                "sharpe": obs_s,
                "turnover": turnover,
                "fitness": fitness,
                "returns": round(obs_s * 0.08, 4),
                "drawdown": round(max(0.05, 0.25 - obs_s * 0.05), 4),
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


class TransferFailureScenario(BenchmarkScenario):
    """Holdout Scenario 7: Knowledge learned in price momentum causes negative transfer if applied to fundamental Alphas."""

    def __init__(self, catalog: BrainCatalog | None = None, seed: int = 42) -> None:
        super().__init__(
            scenario_id="TRANSFER_FAILURE",
            name="Transfer Failure Environment",
            description="Applying momentum-derived heuristics (e.g. decay smoothing) to fundamental Alphas destroys signal timeliness (negative transfer).",
            catalog=catalog,
            seed=seed,
            partition=BenchmarkPartition.HOLDOUT,
            structural_challenge="Tests contextual memory applicability and negative transfer resistance.",
            latent_evaluation_logic="Clean fundamental Alphas achieve true Sharpe = 1.65. Adding ts_decay_linear to fundamental Alphas drops true Sharpe to 0.20.",
            observable_outputs="Negative transfer performance drop.",
            hidden_logic="Contextual pattern applicability checker.",
            difference_from_development="Development benchmark tested positive memory transfer; transfer failure tests resistance against harmful cross-regime memory leakage.",
        )

    @property
    def oracle_max_sharpe(self) -> float:
        return 1.80

    @property
    def search_space_max_sharpe(self) -> float:
        return 1.65

    def get_top_oracle_opportunities(self, k: int = 10) -> list[dict[str, Any]]:
        return [
            {
                "opportunity_id": "opp-transfer-1",
                "family_id": "CLEAN_FUNDAMENTAL_GROUP_RANK",
                "description": "Clean group rank PE ratio",
                "pattern": "group_rank(pe, subindustry)",
                "true_sharpe": 1.65,
            }
        ][:k]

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

        is_fund = any(t in tokens for t in ["pe", "pb", "roe", "ebitda", "net_income"])
        has_decay = "ts_decay_linear" in tokens
        has_group = "group_rank" in tokens or "group_neutralize" in tokens

        if is_fund and has_group and not has_decay:
            true_s = 1.65
            family_id = "CLEAN_FUNDAMENTAL"
        elif is_fund and has_decay:
            true_s = 0.20
            family_id = "NEGATIVE_TRANSFER_DECAY_TRAP"
            failures.append("NEGATIVE_TRANSFER_FAILURE")
        else:
            true_s = 0.35
            family_id = "OTHER"

        is_lucky = (not is_robustness_check) and (self.rng.random() < 0.05)
        obs_s = (
            true_s + self.rng.uniform(0.6, 0.9)
            if is_lucky
            else true_s + self.rng.gauss(0, 0.08)
        )
        obs_s = round(max(-0.5, obs_s), 4)
        turnover = round(0.20, 4)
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
                "drawdown": round(max(0.05, 0.25 - obs_s * 0.05), 4),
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


class NonStationarySaturationScenario(BenchmarkScenario):
    """Holdout Scenario 8: Factor family capacity decays exponentially after each accepted discovery in that theme."""

    def __init__(self, catalog: BrainCatalog | None = None, seed: int = 42) -> None:
        super().__init__(
            scenario_id="NON_STATIONARY_SATURATION",
            name="Non-Stationary Saturation Environment",
            description="Factor family capacity decays dynamically after each discovery (1.65 -> 0.82 -> 0.41).",
            catalog=catalog,
            seed=seed,
            partition=BenchmarkPartition.HOLDOUT,
            structural_challenge="Tests dynamic factor cartography and adaptive portfolio allocation across non-stationary capacity decay.",
            latent_evaluation_logic="Each discovery in factor theme T reduces remaining true Sharpe in T exponentially.",
            observable_outputs="Rapid decay of observed Sharpe within repeated themes.",
            hidden_logic="Dynamic theme discovery counter.",
            difference_from_development="Development saturation had a fixed capacity step function; non-stationary saturation models continuous exponential decay.",
        )

    @property
    def oracle_max_sharpe(self) -> float:
        return 1.80

    @property
    def search_space_max_sharpe(self) -> float:
        return 1.65

    def get_top_oracle_opportunities(self, k: int = 10) -> list[dict[str, Any]]:
        return [
            {
                "opportunity_id": "opp-nonstat-1",
                "family_id": "DYNAMIC_THEME_PRICE",
                "description": "Initial price family discovery",
                "pattern": "ts_rank(close, 5)",
                "true_sharpe": 1.65,
            },
            {
                "opportunity_id": "opp-nonstat-2",
                "family_id": "DYNAMIC_THEME_FUNDAMENTAL",
                "description": "Pivot fundamental family discovery",
                "pattern": "group_rank(pe, subindustry)",
                "true_sharpe": 1.65,
            },
        ][:k]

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
            f in tokens for f in ["pe", "pb", "roe", "ebitda", "net_income"]
        )
        family_id = (
            "PRICE_THEME"
            if is_price
            else ("FUNDAMENTAL_THEME" if is_fundamental else "VOLUME_THEME")
        )

        history = exploration_history or []
        prior_theme_count = 0
        for prev in history:
            prev_feats = self._extract_tokens(prev)
            p_price = any(
                f in prev_feats["tokens"] for f in ["close", "open", "high", "low"]
            )
            p_fund = any(
                f in prev_feats["tokens"]
                for f in ["pe", "pb", "roe", "ebitda", "net_income"]
            )
            p_fam = (
                "PRICE_THEME"
                if p_price
                else ("FUNDAMENTAL_THEME" if p_fund else "VOLUME_THEME")
            )
            if p_fam == family_id:
                prior_theme_count += 1

        decay_factor = 0.5**prior_theme_count
        base_s = 1.65
        true_s = round(max(0.20, base_s * decay_factor), 4)

        if prior_theme_count >= 1:
            failures.append("NON_STATIONARY_THEME_DECAY")

        is_lucky = (not is_robustness_check) and (self.rng.random() < 0.05)
        obs_s = (
            true_s + self.rng.uniform(0.6, 0.9)
            if is_lucky
            else true_s + self.rng.gauss(0, 0.08)
        )
        obs_s = round(max(-0.5, obs_s), 4)
        turnover = round(0.25, 4)
        fitness = round(max(0.0, obs_s / math.sqrt(turnover)), 4)

        return ScenarioEvaluation(
            expression=expression,
            true_sharpe=true_s,
            observed_sharpe=obs_s,
            turnover=turnover,
            fitness=fitness,
            is_lucky=is_lucky,
            is_cliff_failure=False,
            saturation_penalty=round(base_s - true_s, 4),
            noise_delta=round(obs_s - true_s, 4),
            metrics={
                "sharpe": obs_s,
                "turnover": turnover,
                "fitness": fitness,
                "returns": round(obs_s * 0.08, 4),
                "drawdown": round(max(0.05, 0.25 - obs_s * 0.05), 4),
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
DEVELOPMENT_SCENARIO_CLASSES: dict[str, type[Any]] = {
    "MOMENTUM_FRIENDLY": MomentumFriendlyScenario,
    "MEAN_REVERSION_FRIENDLY": MeanReversionFriendlyScenario,
    "NONLINEAR_INTERACTION": NonlinearInteractionScenario,
    "NOISE_TRAP": NoiseTrapScenario,
    "CORRELATED_CLUSTER": CorrelatedAlphaClusterScenario,
    "REGIME_SWITCHING": RegimeSwitchingScenario,
    "PARAMETER_CLIFF": ParameterCliffScenario,
    "SATURATED_FAMILY": SaturatedFactorFamilyScenario,
}


class DynamicRandomizedScenario(BenchmarkScenario):
    """Hidden synthetic scenario with seed-derived dynamic landscape parameters.

    Randomizes field identity mapping, operator relevance, parameter optimal ranges,
    regime sensitivities, interaction structures, and parameter cliffs per seed.
    Strictly encapsulates ground truth parameters to prevent strategy leakage.
    """

    def __init__(
        self,
        catalog: BrainCatalog | None = None,
        seed: int = 42,
        scenario_id: str = "DYNAMIC_RANDOMIZED_HOLDOUT",
        name: str = "Dynamic Randomized Holdout Scenario",
        description: str = "Hidden holdout landscape with randomized signal, parameters, and noise.",
    ) -> None:
        super().__init__(
            scenario_id=scenario_id,
            name=name,
            description=description,
            catalog=catalog,
            seed=seed,
            partition=BenchmarkPartition.HOLDOUT,
            structural_challenge="Discover dynamic latent alpha signal under randomized field mapping and operator constraints.",
            latent_evaluation_logic="Dynamic AST evaluation based on seed-derived target field, operator, and lookback bounds.",
            observable_outputs="Returns, Sharpe, turnover, drawdown metrics.",
            hidden_logic="Encapsulated latent evaluation function with per-seed randomized parameters.",
            difference_from_development="Fully randomized field identity, operator rules, and parameter cliffs.",
        )
        self._init_randomized_landscape()

    def _init_randomized_landscape(self) -> None:
        """Initialize encapsulated latent parameters deterministically using self.seed."""
        rng = random.Random(self.seed + 777)
        fields = [f.name for f in self.catalog.fields]
        if not fields:
            fields = ["close", "open", "volume", "returns", "pe"]

        available_fields = list(fields)
        rng.shuffle(available_fields)
        self._primary_field = available_fields[0].lower()
        self._secondary_field = (
            available_fields[1].lower()
            if len(available_fields) > 1
            else self._primary_field
        )
        self._distractor_fields = [f.lower() for f in available_fields[2:]]

        op_candidates = [
            "ts_rank",
            "ts_decay_linear",
            "group_rank",
            "rank",
            "ts_mean",
            "ts_delta",
            "stddev",
        ]
        rng.shuffle(op_candidates)
        self._primary_op = op_candidates[0]
        self._secondary_op = op_candidates[1]

        lb_min = rng.randint(3, 12)
        lb_max = lb_min + rng.randint(5, 25)
        self._optimal_lookback_range = (lb_min, lb_max)

        self._cliff_lookback = lb_max + rng.randint(10, 30)

        self._oracle_sharpe_val = round(rng.uniform(1.70, 2.10), 2)
        self._search_space_sharpe_val = round(rng.uniform(1.50, 1.85), 2)
        self._base_noise_std = round(rng.uniform(0.06, 0.15), 4)
        self._luck_probability = round(rng.uniform(0.05, 0.12), 4)

        self._interaction_type = rng.choice(
            ["SINGLE_FACTOR", "DUAL_ADDITIVE", "GROUP_NORMALIZED"]
        )

    @property
    def oracle_max_sharpe(self) -> float:
        return self._oracle_sharpe_val

    @property
    def search_space_max_sharpe(self) -> float:
        return self._search_space_sharpe_val

    def get_top_oracle_opportunities(self, k: int = 10) -> list[dict[str, Any]]:
        """Return abstract oracle target representations without exposing internal evaluation state."""
        return [
            {
                "opportunity_id": f"opp-dyn-{i + 1}",
                "family_id": f"DYNAMIC_FAMILY_{i + 1}",
                "description": f"Dynamic oracle signal archetype {i + 1}",
                "true_sharpe": round(self._search_space_sharpe_val - i * 0.10, 2),
            }
            for i in range(min(k, 5))
        ]

    def evaluate_expression(
        self,
        expression: str,
        regime: str = "BULL",
        is_robustness_check: bool = False,
        exploration_history: list[str] | None = None,
    ) -> ScenarioEvaluation:
        ast_sem = self._extract_ast_semantics(expression)
        if not ast_sem["valid"]:
            return self._invalid_evaluation(expression)

        ref_fields = ast_sem["referenced_fields"]
        ref_ops = ast_sem["referenced_operators"]
        nums = ast_sem["numbers"]
        failures: list[str] = []

        has_primary_field = self._primary_field in ref_fields
        has_secondary_field = self._secondary_field in ref_fields
        has_primary_op = self._primary_op in ref_ops
        has_secondary_op = self._secondary_op in ref_ops

        lookback_match = False
        cliff_triggered = False
        for num in nums:
            if (
                self._optimal_lookback_range[0]
                <= num
                <= self._optimal_lookback_range[1]
            ):
                lookback_match = True
            if num >= self._cliff_lookback:
                cliff_triggered = True

        true_s = 0.25
        family_id = "DYNAMIC_UNMATCHED"

        if self._interaction_type == "SINGLE_FACTOR":
            if has_primary_field and (has_primary_op or has_secondary_op):
                family_id = "DYNAMIC_PRIMARY_FACTOR"
                true_s = 1.20
                if lookback_match:
                    true_s += 0.45
                if has_primary_op:
                    true_s += 0.15
        elif self._interaction_type == "DUAL_ADDITIVE":
            if (has_primary_field or has_secondary_field) and (
                has_primary_op or has_secondary_op
            ):
                family_id = "DYNAMIC_DUAL_FACTOR"
                true_s = 1.10
                if has_primary_field and has_secondary_field:
                    true_s += 0.35
                if lookback_match:
                    true_s += 0.25
        else:  # GROUP_NORMALIZED
            has_group = "group_rank" in ref_ops or "group_neutralize" in ref_ops
            if has_primary_field and has_group:
                family_id = "DYNAMIC_GROUP_FACTOR"
                true_s = 1.30
                if lookback_match:
                    true_s += 0.40

        if cliff_triggered:
            true_s = max(0.10, true_s - 0.70)
            failures.append("PARAMETER_CLIFF_EXCEEDED")

        true_s = round(min(self._search_space_sharpe_val, true_s), 4)

        import hashlib

        stable_hash = int(hashlib.md5(expression.encode("utf-8")).hexdigest()[:8], 16)
        rng_eval = random.Random(self.seed + stable_hash % 100000)
        is_lucky = (not is_robustness_check) and (
            rng_eval.random() < self._luck_probability
        )
        if is_lucky:
            obs_s = true_s + rng_eval.uniform(0.50, 0.90)
        else:
            obs_s = true_s + rng_eval.gauss(0, self._base_noise_std)

        obs_s = round(max(-0.50, obs_s), 4)
        turnover = round(0.40 if cliff_triggered else 0.20, 4)
        fitness = round(max(0.0, obs_s / math.sqrt(turnover)), 4)

        return ScenarioEvaluation(
            expression=expression,
            true_sharpe=true_s,
            observed_sharpe=obs_s,
            turnover=turnover,
            fitness=fitness,
            is_lucky=is_lucky,
            is_cliff_failure=cliff_triggered,
            saturation_penalty=0.0,
            noise_delta=round(obs_s - true_s, 4),
            metrics={
                "sharpe": obs_s,
                "turnover": turnover,
                "fitness": fitness,
                "returns": round(obs_s * 0.08, 4),
                "drawdown": round(max(0.05, 0.25 - obs_s * 0.05), 4),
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


HOLDOUT_SCENARIO_CLASSES: dict[str, type[Any]] = {
    "DYNAMIC_RANDOMIZED_HOLDOUT": DynamicRandomizedScenario,
    "DELAYED_SIGNAL_EMERGENCE": DelayedSignalEmergenceScenario,
    "CHANGING_OPTIMAL_HORIZON": ChangingOptimalHorizonScenario,
    "FALSE_DIVERSIFICATION": FalseDiversificationScenario,
    "SPARSE_OPPORTUNITY_LANDSCAPE": SparseOpportunityLandscapeScenario,
    "CONDITIONAL_INTERACTION": ConditionalInteractionScenario,
    "DECEPTIVE_LOCAL_OPTIMUM": DeceptiveLocalOptimumScenario,
    "TRANSFER_FAILURE": TransferFailureScenario,
    "NON_STATIONARY_SATURATION": NonStationarySaturationScenario,
}

SCENARIO_CLASSES: dict[str, type[Any]] = {
    **DEVELOPMENT_SCENARIO_CLASSES,
    **HOLDOUT_SCENARIO_CLASSES,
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
    catalog: BrainCatalog | None = None,
    seed: int = 42,
    partition: BenchmarkPartition | None = None,
) -> list[BenchmarkScenario]:
    """Instantiate benchmark scenario archetypes, optionally filtered by partition."""
    if partition == BenchmarkPartition.DEVELOPMENT:
        return [
            cls(catalog=catalog, seed=seed)
            for cls in DEVELOPMENT_SCENARIO_CLASSES.values()
        ]
    elif partition == BenchmarkPartition.HOLDOUT:
        return [
            cls(catalog=catalog, seed=seed) for cls in HOLDOUT_SCENARIO_CLASSES.values()
        ]
    return [cls(catalog=catalog, seed=seed) for cls in SCENARIO_CLASSES.values()]


def get_development_scenarios(
    catalog: BrainCatalog | None = None, seed: int = 42
) -> list[BenchmarkScenario]:
    """Instantiate development benchmark scenarios."""
    return get_all_scenarios(
        catalog=catalog, seed=seed, partition=BenchmarkPartition.DEVELOPMENT
    )


def get_holdout_scenarios(
    catalog: BrainCatalog | None = None, seed: int = 42
) -> list[BenchmarkScenario]:
    """Instantiate holdout validation benchmark scenarios."""
    return get_all_scenarios(
        catalog=catalog, seed=seed, partition=BenchmarkPartition.HOLDOUT
    )
