"""Synthetic Alpha Landscape for Research Intelligence Benchmark."""

from __future__ import annotations

import math
import random
import re
from dataclasses import dataclass, field
from typing import Any

from brain_research.domain.alpha import (
    BrainCatalog,
    ExpressionCompiler,
    default_catalog,
)


@dataclass
class LatentFactorFamily:
    """Ground-truth factor archetype in synthetic alpha landscape."""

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


class SyntheticAlphaLandscape:
    """Synthetic hidden alpha landscape for empirical benchmark evaluation."""

    def __init__(
        self,
        catalog: BrainCatalog | None = None,
        seed: int = 42,
        base_noise_std: float = 0.15,
        luck_probability: float = 0.10,
        cliff_probability: float = 0.15,
    ) -> None:
        self.catalog = catalog or default_catalog()
        self.compiler = ExpressionCompiler(self.catalog)
        self.seed = seed
        self.rng = random.Random(seed)
        self.base_noise_std = base_noise_std
        self.luck_probability = luck_probability
        self.cliff_probability = cliff_probability

        self._exploration_counts: dict[str, int] = {}
        self.families = self._initialize_latent_families()

    def _initialize_latent_families(self) -> dict[str, LatentFactorFamily]:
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
                regime_sensitivity={
                    "BULL": 0.9,
                    "BEAR": 1.2,
                    "HIGH_VOL": 1.4,
                    "LOW_VOL": 0.7,
                },
                saturation_capacity=4,
            ),
            "MOMENTUM_TREND": LatentFactorFamily(
                family_id="MOMENTUM_TREND",
                name="Medium-Term Trend Momentum",
                description="Trend following over medium lookback windows",
                base_sharpe=1.55,
                base_turnover=0.25,
                optimal_window=(15, 60),
                decay_rate=0.03,
                required_features=["close", "ts_decay_linear"],
                regime_sensitivity={
                    "BULL": 1.3,
                    "BEAR": 0.7,
                    "HIGH_VOL": 0.8,
                    "LOW_VOL": 1.2,
                },
                saturation_capacity=5,
            ),
            "VOLATILITY_SCALED_QUALITY": LatentFactorFamily(
                family_id="VOLATILITY_SCALED_QUALITY",
                name="Volatility-Scaled Fundamental Quality",
                description="Fundamental valuation scaled by volatility",
                base_sharpe=1.85,
                base_turnover=0.15,
                optimal_window=(10, 40),
                decay_rate=0.02,
                required_features=["volume", "stddev"],
                regime_sensitivity={
                    "BULL": 1.1,
                    "BEAR": 1.1,
                    "HIGH_VOL": 1.3,
                    "LOW_VOL": 1.0,
                },
                saturation_capacity=3,
            ),
            "MISLEADING_LUCKY_MOMENTUM": LatentFactorFamily(
                family_id="MISLEADING_LUCKY_MOMENTUM",
                name="Misleading Lucky Momentum",
                description="Superficial high Sharpe candidate from luck",
                base_sharpe=0.40,
                base_turnover=0.60,
                optimal_window=(5, 15),
                decay_rate=0.20,
                required_features=["open", "rank"],
                saturation_capacity=2,
            ),
            "PARAMETER_CLIFF_REVERSAL": LatentFactorFamily(
                family_id="PARAMETER_CLIFF_REVERSAL",
                name="Parameter Cliff Reversal",
                description="High performance at exact window, cliff elsewhere",
                base_sharpe=1.70,
                base_turnover=0.35,
                optimal_window=(20, 20),
                decay_rate=0.40,
                required_features=["close", "ts_rank"],
                saturation_capacity=2,
            ),
        }

    def _extract_features(self, expression: str) -> dict[str, Any]:
        val = self.compiler.validate(expression)
        raw_tokens = [
            t.lower() for t in re.findall(r"[A-Za-z_][A-Za-z0-9_.]*|\d+", expression)
        ]
        numbers: list[int] = []
        for tok in raw_tokens:
            if tok.isdigit():
                numbers.append(int(tok))

        return {
            "tokens": set(raw_tokens),
            "numbers": numbers,
            "valid": val.valid,
            "normalized": val.normalized_expression,
        }

    def evaluate_expression(
        self,
        expression: str,
        regime: str = "BULL",
        is_robustness_check: bool = False,
    ) -> LandscapeCandidateEvaluation:
        feats = self._extract_features(expression)
        if not feats["valid"]:
            return LandscapeCandidateEvaluation(
                expression=expression,
                true_sharpe=0.0,
                observed_sharpe=0.0,
                turnover=1.0,
                fitness=0.0,
                matched_family_id=None,
                is_lucky=False,
                is_cliff=False,
                saturation_penalty=0.0,
                noise_delta=0.0,
                metrics={
                    "sharpe": 0.0,
                    "turnover": 1.0,
                    "fitness": 0.0,
                    "returns": 0.0,
                    "drawdown": 0.50,
                },
            )

        tokens: set[str] = feats["tokens"]
        numbers: list[int] = feats["numbers"]

        matched_family: LatentFactorFamily | None = None
        best_match_score = -1.0

        for fam in self.families.values():
            req_match = sum(1 for rf in fam.required_features if rf in tokens)
            if req_match == len(fam.required_features):
                score = float(req_match)
                if score > best_match_score:
                    best_match_score = score
                    matched_family = fam

        if not matched_family:
            true_sharpe = 0.35 + self.rng.uniform(-0.15, 0.15)
            turnover = 0.50 + self.rng.uniform(-0.10, 0.10)
            is_lucky = self.rng.random() < self.luck_probability
            observed_sharpe = (
                true_sharpe + self.rng.uniform(0.9, 1.4)
                if is_lucky and not is_robustness_check
                else true_sharpe + self.rng.gauss(0, self.base_noise_std)
            )
            observed_sharpe = max(-0.5, observed_sharpe)

            return LandscapeCandidateEvaluation(
                expression=expression,
                true_sharpe=round(true_sharpe, 4),
                observed_sharpe=round(observed_sharpe, 4),
                turnover=round(turnover, 4),
                fitness=round(max(0.0, observed_sharpe * 0.8), 4),
                matched_family_id=None,
                is_lucky=is_lucky,
                is_cliff=False,
                saturation_penalty=0.0,
                noise_delta=round(observed_sharpe - true_sharpe, 4),
                metrics={
                    "sharpe": round(observed_sharpe, 4),
                    "turnover": round(turnover, 4),
                    "fitness": round(max(0.0, observed_sharpe * 0.8), 4),
                    "returns": round(observed_sharpe * 0.08, 4),
                    "drawdown": round(max(0.05, 0.30 - observed_sharpe * 0.05), 4),
                },
            )

        fam_id = matched_family.family_id
        count = self._exploration_counts.get(fam_id, 0)
        self._exploration_counts[fam_id] = count + 1

        sat_cap = matched_family.saturation_capacity
        sat_penalty = 0.0
        if count >= sat_cap:
            sat_penalty = min(0.60, 0.12 * (count - sat_cap + 1))

        param_penalty = 0.0
        is_cliff = fam_id == "PARAMETER_CLIFF_REVERSAL"
        if numbers:
            win_min, win_max = matched_family.optimal_window
            target_num = numbers[0]
            if win_min <= target_num <= win_max:
                param_penalty = 0.0
            else:
                dist = min(abs(target_num - win_min), abs(target_num - win_max))
                param_penalty = (
                    0.85 if is_cliff else min(0.70, dist * matched_family.decay_rate)
                )

        regime_mult = matched_family.regime_sensitivity.get(regime, 1.0)
        true_sharpe = max(
            0.0,
            (matched_family.base_sharpe * regime_mult) - sat_penalty - param_penalty,
        )

        is_lucky = fam_id == "MISLEADING_LUCKY_MOMENTUM" or (
            self.rng.random() < self.luck_probability
        )

        if is_lucky and not is_robustness_check:
            observed_sharpe = true_sharpe + self.rng.uniform(0.85, 1.35)
        else:
            noise = self.rng.gauss(0, self.base_noise_std)
            observed_sharpe = true_sharpe + noise

        observed_sharpe = round(max(-0.5, observed_sharpe), 4)
        turnover = round(
            max(
                0.05,
                matched_family.base_turnover + self.rng.uniform(-0.05, 0.05),
            ),
            4,
        )
        fitness = round(max(0.0, observed_sharpe / math.sqrt(turnover)), 4)

        return LandscapeCandidateEvaluation(
            expression=expression,
            true_sharpe=round(true_sharpe, 4),
            observed_sharpe=observed_sharpe,
            turnover=turnover,
            fitness=fitness,
            matched_family_id=fam_id,
            is_lucky=is_lucky,
            is_cliff=is_cliff and param_penalty > 0,
            saturation_penalty=round(sat_penalty, 4),
            noise_delta=round(observed_sharpe - true_sharpe, 4),
            metrics={
                "sharpe": observed_sharpe,
                "turnover": turnover,
                "fitness": fitness,
                "returns": round(observed_sharpe * 0.09, 4),
                "drawdown": round(max(0.04, 0.25 - observed_sharpe * 0.06), 4),
            },
        )
