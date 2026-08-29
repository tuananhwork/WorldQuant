"""Pre-Registered Evaluation Protocol for Holdout Generalization Validation.

Defines immutable strategy fingerprints, evaluation seeds, budgets, metrics,
and benchmark dataset splits prior to holdout evaluation execution.
"""

from __future__ import annotations

from dataclasses import dataclass, field

FROZEN_STRATEGY_FINGERPRINT = "v1.2.0-frozen-20250220"


@dataclass(frozen=True)
class PreRegisteredProtocol:
    """Pre-registered evaluation protocol specification."""

    strategy_fingerprint: str = FROZEN_STRATEGY_FINGERPRINT
    strategies: list[str] = field(
        default_factory=lambda: [
            "RandomSearchAgent",
            "SimpleHeuristicAgent",
            "AutonomousResearchAgent",
        ]
    )
    budgets: list[int] = field(default_factory=lambda: [10, 15, 30, 50, 100])
    seeds: list[int] = field(default_factory=lambda: list(range(42, 52)))  # 10 fixed seeds

    development_scenarios: list[str] = field(
        default_factory=lambda: [
            "MOMENTUM_FRIENDLY",
            "MEAN_REVERSION_FRIENDLY",
            "NONLINEAR_INTERACTION",
            "NOISE_TRAP",
            "CORRELATED_CLUSTER",
            "REGIME_SWITCHING",
            "PARAMETER_CLIFF",
            "SATURATED_FAMILY",
        ]
    )

    holdout_scenarios: list[str] = field(
        default_factory=lambda: [
            "DELAYED_SIGNAL_EMERGENCE",
            "CHANGING_OPTIMAL_HORIZON",
            "FALSE_DIVERSIFICATION",
            "SPARSE_OPPORTUNITY_LANDSCAPE",
            "CONDITIONAL_INTERACTION",
            "DECEPTIVE_LOCAL_OPTIMUM",
            "TRANSFER_FAILURE",
            "NON_STATIONARY_SATURATION",
        ]
    )

    primary_metrics: list[str] = field(
        default_factory=lambda: [
            "robust_discoveries",
            "discovery_efficiency",
            "false_discovery_rate",
            "oracle_regret",
            "search_space_regret",
            "budget_constrained_regret",
            "experiments_per_robust_discovery",
        ]
    )

    secondary_metrics: list[str] = field(
        default_factory=lambda: [
            "exploration_diversity",
            "portfolio_diversity",
            "duplicate_exploration",
            "wasted_simulations",
            "hypothesis_entropy",
            "verification_overhead",
        ]
    )


PRE_REGISTERED_PROTOCOL = PreRegisteredProtocol()
