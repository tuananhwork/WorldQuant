"""Pre-Registered Evaluation Protocol for Benchmark Generalization & Superiority Evaluation.

Defines immutable strategy fingerprints, evaluation seeds, budgets, metrics,
hypothesis family structures, baseline taxonomy hierarchy, sample size evidence floor,
target sample sizes, explicit permutation statistics, experiment manifest, and fingerprinting prior to benchmark execution.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

FROZEN_STRATEGY_FINGERPRINT = "v1.2.0-frozen-20250220"


def utc_now_iso() -> str:
    """Return timezone-aware ISO format UTC timestamp string."""
    return datetime.now(timezone.utc).isoformat()


class BaselineLevel(str, Enum):
    """Hierarchy of baseline search strategies to prevent strawman comparisons."""

    LEVEL_0_SANITY = "LEVEL_0_SANITY"
    LEVEL_1_STATIC_HEURISTIC = "LEVEL_1_STATIC_HEURISTIC"
    LEVEL_2_NON_ADAPTIVE_PLANNER = "LEVEL_2_NON_ADAPTIVE_PLANNER"
    TREATMENT_ADAPTIVE = "TREATMENT_ADAPTIVE"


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
    seeds: list[int] = field(
        default_factory=lambda: list(range(42, 52))
    )  # 10 fixed seeds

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
            "DYNAMIC_RANDOMIZED_HOLDOUT",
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

    # 1. Single Primary Endpoint for Superiority Verdict
    primary_endpoint: str = "viable_alpha_discovery_rate"

    # 2. Supportive Confirmatory Metrics (Subject to Multiplicity Control)
    supportive_confirmatory_metrics: list[str] = field(
        default_factory=lambda: [
            "simulations_to_first_viable_alpha",
            "false_discovery_rate",
        ]
    )

    # 3. Exploratory Metric Family (Cannot trigger or alter PASS verdict)
    exploratory_metrics: list[str] = field(
        default_factory=lambda: [
            "oracle_regret",
            "holdout_degradation_gap",
            "robustness_effectiveness",
            "memory_learning_gain",
        ]
    )

    primary_metrics: list[str] = field(
        default_factory=lambda: [
            "viable_alpha_discovery_rate",
            "simulations_to_first_viable_alpha",
            "false_discovery_rate",
        ]
    )

    secondary_metrics: list[str] = field(
        default_factory=lambda: [
            "oracle_regret",
            "holdout_degradation_gap",
            "robustness_effectiveness",
            "memory_learning_gain",
        ]
    )

    phase2_core_metrics: list[str] = field(
        default_factory=lambda: [
            "simulations_to_first_viable_alpha",
            "viable_alpha_discovery_rate",
            "false_discovery_rate",
            "holdout_degradation_gap",
            "oracle_regret",
            "robustness_effectiveness",
            "memory_learning_gain",
        ]
    )

    # Pre-registered Baseline Taxonomy
    baseline_taxonomy: dict[str, str] = field(
        default_factory=lambda: {
            "RandomSearchAgent": BaselineLevel.LEVEL_0_SANITY.value,
            "Random Search Baseline": BaselineLevel.LEVEL_0_SANITY.value,
            "SimpleHeuristicAgent": BaselineLevel.LEVEL_1_STATIC_HEURISTIC.value,
            "Simple Heuristic Search": BaselineLevel.LEVEL_1_STATIC_HEURISTIC.value,
            "AutonomousResearchAgent": BaselineLevel.TREATMENT_ADAPTIVE.value,
            "Autonomous Research Agent": BaselineLevel.TREATMENT_ADAPTIVE.value,
        }
    )

    # Centralized Sample Discipline for Phase 4.1 Replication
    minimum_paired_samples: int = 10  # N < 10 paired runs -> INCONCLUSIVE
    target_paired_samples: int = 30  # N >= 30 target paired runs for replication power

    # Backwards compatibility aliases
    evidence_floor_sample_size: int = 10
    target_confirmatory_sample_size: int = 30
    min_confirmatory_sample_size: int = 30
    min_exploratory_sample_size: int = 10

    # Pre-registered Permutation Testing Specification
    permutation_statistic: str = "MEAN_PAIRED_DIFFERENCE"
    permutation_direction: str = "ONE_SIDED_GREATER"
    exact_monte_carlo_threshold: int = 16
    permutation_count: int = 2000
    rng_seed: int = 42
    permutation_null_distribution: str = "SYMMETRIC_SIGN_FLIP"

    # Pre-registered Effect Size & Significance Thresholds
    min_paired_rank_biserial: float = (
        0.30  # Paired rank-biserial r_rb >= 0.30 required for PASS
    )
    max_fdr_degradation_guardrail: float = 0.10  # Delta FDR <= 0.10
    alpha_significance_level: float = 0.05
    confidence_level: float = 0.95
    multiplicity_control: str = "HOCHBERG_FWER_0.05"

    @property
    def protocol_fingerprint(self) -> str:
        """SHA-256 digest of pre-registered experimental protocol specification."""
        payload = json.dumps(
            {
                "strategy_fingerprint": self.strategy_fingerprint,
                "primary_endpoint": self.primary_endpoint,
                "supportive_confirmatory_metrics": sorted(
                    self.supportive_confirmatory_metrics
                ),
                "exploratory_metrics": sorted(self.exploratory_metrics),
                "minimum_paired_samples": self.minimum_paired_samples,
                "target_paired_samples": self.target_paired_samples,
                "evidence_floor_sample_size": self.evidence_floor_sample_size,
                "target_confirmatory_sample_size": self.target_confirmatory_sample_size,
                "min_confirmatory_sample_size": self.min_confirmatory_sample_size,
                "min_exploratory_sample_size": self.min_exploratory_sample_size,
                "permutation_statistic": self.permutation_statistic,
                "permutation_direction": self.permutation_direction,
                "exact_monte_carlo_threshold": self.exact_monte_carlo_threshold,
                "permutation_count": self.permutation_count,
                "rng_seed": self.rng_seed,
                "permutation_null_distribution": self.permutation_null_distribution,
                "min_paired_rank_biserial": self.min_paired_rank_biserial,
                "max_fdr_degradation_guardrail": self.max_fdr_degradation_guardrail,
                "alpha_significance_level": self.alpha_significance_level,
                "multiplicity_control": self.multiplicity_control,
            },
            sort_keys=True,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


PRE_REGISTERED_PROTOCOL = PreRegisteredProtocol()


@dataclass
class ExperimentManifest:
    """Pre-registered immutable experiment manifest persisted prior to matrix execution."""

    manifest_id: str
    created_at: str
    protocol_fingerprint: str
    protocol: PreRegisteredProtocol
    scenarios: list[str]
    seeds: list[int]
    budgets: list[int]
    strategies: list[str]
    baseline_taxonomy: dict[str, str]
    primary_endpoint: str
    total_planned_runs: int
    is_pilot: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Convert manifest to dictionary representation."""
        return {
            "manifest_id": self.manifest_id,
            "created_at": self.created_at,
            "protocol_fingerprint": self.protocol_fingerprint,
            "protocol": asdict(self.protocol),
            "scenarios": self.scenarios,
            "seeds": self.seeds,
            "budgets": self.budgets,
            "strategies": self.strategies,
            "baseline_taxonomy": self.baseline_taxonomy,
            "primary_endpoint": self.primary_endpoint,
            "total_planned_runs": self.total_planned_runs,
            "is_pilot": self.is_pilot,
        }

    def to_json(self) -> str:
        """Serialize manifest to formatted JSON string."""
        return json.dumps(self.to_dict(), indent=2)

    @classmethod
    def create(
        cls,
        scenarios: list[str],
        seeds: list[int],
        budgets: list[int],
        strategies: list[str],
        protocol: PreRegisteredProtocol | None = None,
        is_pilot: bool = False,
    ) -> ExperimentManifest:
        """Create pre-registered immutable experiment manifest with SHA256 manifest ID."""
        proto = protocol or PRE_REGISTERED_PROTOCOL
        total_runs = len(scenarios) * len(seeds) * len(budgets) * len(strategies)
        payload = json.dumps(
            {
                "protocol_fingerprint": proto.protocol_fingerprint,
                "scenarios": sorted(scenarios),
                "seeds": sorted(seeds),
                "budgets": sorted(budgets),
                "strategies": sorted(strategies),
                "is_pilot": is_pilot,
            },
            sort_keys=True,
        )
        manifest_id = ("pilot-" if is_pilot else "manifest-") + hashlib.sha256(
            payload.encode("utf-8")
        ).hexdigest()[:16]

        return cls(
            manifest_id=manifest_id,
            created_at=utc_now_iso(),
            protocol_fingerprint=proto.protocol_fingerprint,
            protocol=proto,
            scenarios=list(scenarios),
            seeds=list(seeds),
            budgets=list(budgets),
            strategies=list(strategies),
            baseline_taxonomy=proto.baseline_taxonomy,
            primary_endpoint=proto.primary_endpoint,
            total_planned_runs=total_runs,
            is_pilot=is_pilot,
        )


@dataclass(frozen=True)
class AblationVariantSpec:
    """Pre-registered specification for an architecture ablation variant."""

    variant_id: str
    name: str
    description: str
    target_hypothesis: str
    kwargs: dict[str, Any]


PHASE5_ABLATION_VARIANTS: dict[str, AblationVariantSpec] = {
    "A0": AblationVariantSpec(
        variant_id="A0",
        name="Full System (Control)",
        description="Full Autonomous System with all orchestration & intelligence modules active.",
        target_hypothesis="Baseline control benchmark of full autonomous research architecture.",
        kwargs={
            "enable_memory": True,
            "enable_contextual_memory": True,
            "enable_portfolio_awareness": True,
            "mask_planner_influence": False,
            "delayed_portfolio_filtering": True,
            "enable_adaptive_exploration": True,
            "enable_evidence_compression": True,
        },
    ),
    "A1": AblationVariantSpec(
        variant_id="A1",
        name="No Portfolio Filtering",
        description="Autonomous System with Portfolio Awareness disabled.",
        target_hypothesis="Portfolio Over-Filtering Hypothesis: Tests if correlation/saturation checks reject viable single alphas.",
        kwargs={
            "enable_memory": True,
            "enable_contextual_memory": True,
            "enable_portfolio_awareness": False,
            "mask_planner_influence": False,
            "delayed_portfolio_filtering": True,
            "enable_adaptive_exploration": True,
            "enable_evidence_compression": True,
        },
    ),
    "A2": AblationVariantSpec(
        variant_id="A2",
        name="Unconstrained Planner",
        description="Autonomous System with Planner Influence masked.",
        target_hypothesis="Planner Lock-In Hypothesis: Tests if planner feedback locks agent into narrow/suboptimal themes.",
        kwargs={
            "enable_memory": True,
            "enable_contextual_memory": True,
            "enable_portfolio_awareness": True,
            "mask_planner_influence": True,
            "delayed_portfolio_filtering": True,
            "enable_adaptive_exploration": True,
            "enable_evidence_compression": True,
        },
    ),
    "A3": AblationVariantSpec(
        variant_id="A3",
        name="No Staged Delay",
        description="Autonomous System with Delayed Portfolio Verification disabled (Inline Portfolio Selection).",
        target_hypothesis="Execution Latency Hypothesis: Tests if delayed verification creates artificial search latency compared to inline filtering.",
        kwargs={
            "enable_memory": True,
            "enable_contextual_memory": True,
            "enable_portfolio_awareness": True,
            "mask_planner_influence": False,
            "delayed_portfolio_filtering": False,
            "enable_adaptive_exploration": True,
            "enable_evidence_compression": True,
        },
    ),
    "A4": AblationVariantSpec(
        variant_id="A4",
        name="Zero Overhead Minimal",
        description="Minimal Autonomous Agent with Memory & Portfolio modules stripped.",
        target_hypothesis="Pure Overhead Hypothesis: Measures raw search efficiency with memory and portfolio overhead removed.",
        kwargs={
            "enable_memory": False,
            "enable_contextual_memory": False,
            "enable_portfolio_awareness": False,
            "mask_planner_influence": False,
            "delayed_portfolio_filtering": False,
            "enable_adaptive_exploration": False,
            "enable_evidence_compression": False,
        },
    ),
    "A5": AblationVariantSpec(
        variant_id="A5",
        name="Objective-Aligned Agent",
        description="Agent optimized strictly for Single Alpha Discovery Rate.",
        target_hypothesis="Objective Mismatch Hypothesis: Aligns agent optimization strictly with benchmark endpoint.",
        kwargs={
            "enable_memory": False,
            "enable_contextual_memory": False,
            "enable_portfolio_awareness": False,
            "mask_planner_influence": True,
            "delayed_portfolio_filtering": False,
            "enable_adaptive_exploration": False,
            "enable_evidence_compression": False,
        },
    ),
}
