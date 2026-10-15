"""Global Experiment Ledger domain contracts, trial accounting, and search diagnostics.

Provides first-class domain concepts for tracking the complete adaptive search
lifecycle across research runs, hypotheses, candidate generations, simulations,
parameter/robustness variations, factor families, deduplications, and promotions.

Computes hierarchical trial accounting (N_raw, N_unique, N_sim, N_eff) and integrates
statistically valid multiple-testing evidence with Deflated Sharpe Ratio (DSR).
"""

from __future__ import annotations

import math
from collections import Counter
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import Field

from brain_research.domain.models import StrictModel, utc_now


class LedgerEventType(StrEnum):
    """Lifecycle search event categories recorded by the Global Experiment Ledger."""

    RUN_STARTED = "RUN_STARTED"
    RUN_COMPLETED = "RUN_COMPLETED"
    RUN_FAILED = "RUN_FAILED"

    HYPOTHESIS_GENERATED = "HYPOTHESIS_GENERATED"
    HYPOTHESIS_MODIFIED = "HYPOTHESIS_MODIFIED"
    HYPOTHESIS_ABANDONED = "HYPOTHESIS_ABANDONED"

    CANDIDATE_GENERATED = "CANDIDATE_GENERATED"
    CANDIDATE_REJECTED_BEFORE_SIMULATION = "CANDIDATE_REJECTED_BEFORE_SIMULATION"
    CANDIDATE_COMPILED = "CANDIDATE_COMPILED"
    CANDIDATE_DUPLICATE = "CANDIDATE_DUPLICATE"

    SIMULATION_ATTEMPTED = "SIMULATION_ATTEMPTED"
    SIMULATION_COMPLETED = "SIMULATION_COMPLETED"
    SIMULATION_FAILED = "SIMULATION_FAILED"

    PARAMETER_VARIATION_GENERATED = "PARAMETER_VARIATION_GENERATED"
    ROBUSTNESS_VARIANT_TESTED = "ROBUSTNESS_VARIANT_TESTED"
    UNIVERSE_REGION_CONFIGURED = "UNIVERSE_REGION_CONFIGURED"
    FACTOR_FAMILY_EXPLORED = "FACTOR_FAMILY_EXPLORED"

    CANDIDATE_PROMOTED = "CANDIDATE_PROMOTED"


class TrialAccountingMethod(StrEnum):
    """Methods for computing effective statistical trial count (N_eff)."""

    RAW_ATTEMPTS = "RAW_ATTEMPTS"
    UNIQUE_CANDIDATES = "UNIQUE_CANDIDATES"
    SIMULATED_TRIALS = "SIMULATED_TRIALS"
    FAMILY_CORRELATION = "FAMILY_CORRELATION"
    CONSERVATIVE_ADAPTIVE = "CONSERVATIVE_ADAPTIVE"


class TrialAccountingPolicy(StrictModel):
    """Configuration for multiple-testing trial count derivation."""

    method: TrialAccountingMethod = Field(
        default=TrialAccountingMethod.CONSERVATIVE_ADAPTIVE
    )
    default_intra_family_correlation: float = Field(default=0.35, ge=0.0, le=1.0)
    adaptive_search_penalty_multiplier: float = Field(default=1.25, ge=1.0, le=5.0)
    sample_length: int = Field(default=1260, ge=10)  # ~5 years daily returns
    skewness: float = Field(default=0.0)
    kurtosis: float = Field(default=3.0)
    min_effective_trials: int = Field(default=1, ge=1)


class LedgerEntry(StrictModel):
    """A immutable audit record of a single search step in the research lifecycle."""

    entry_id: str = Field(min_length=1, max_length=128)
    run_id: str = Field(min_length=1, max_length=128)
    event_type: LedgerEventType
    timestamp: datetime = Field(default_factory=utc_now)
    hypothesis_id: str | None = Field(default=None, max_length=128)
    parent_hypothesis_id: str | None = Field(default=None, max_length=128)
    candidate_id: str | None = Field(default=None, max_length=128)
    parent_candidate_id: str | None = Field(default=None, max_length=128)
    expression: str | None = Field(default=None, max_length=16_384)
    fingerprint: str | None = Field(default=None, max_length=128)
    factor_family: str | None = Field(default=None, max_length=64)
    universe: str = Field(default="TOP3000", max_length=32)
    region: str = Field(default="USA", max_length=32)
    delay: str = Field(default="1", max_length=8)
    status: str = Field(default="RECORDED", max_length=64)
    parameters: dict[str, Any] = Field(default_factory=dict)
    metrics: dict[str, float] = Field(default_factory=dict)
    rejection_reasons: list[str] = Field(default_factory=list)
    lineage: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class TrialAccountingResult(StrictModel):
    """Hierarchical breakdown of trial counts and effective multiple-testing trials."""

    raw_attempts: int = Field(default=0, ge=0)
    unique_candidates: int = Field(default=0, ge=0)
    simulation_trials: int = Field(default=0, ge=0)
    effective_trials: int = Field(default=1, ge=1)
    trial_method: TrialAccountingMethod = TrialAccountingMethod.CONSERVATIVE_ADAPTIVE
    selection_universe: str = "USA:TOP3000:delay1"
    average_family_correlation: float = Field(default=0.35, ge=0.0, le=1.0)
    assumptions: list[str] = Field(default_factory=list)


class LedgerDiagnostics(StrictModel):
    """Search process analytics and budget/stage funnel diagnostics."""

    total_runs: int = Field(default=0, ge=0)
    funnel_counts: dict[str, int] = Field(default_factory=dict)
    stage_acceptance_rates: dict[str, float] = Field(default_factory=dict)
    hypothesis_to_alpha_conversion_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    duplicate_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    simulation_failure_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    exploration_vs_exploitation_ratio: float = Field(default=0.0, ge=0.0)
    factor_family_saturation: dict[str, int] = Field(default_factory=dict)
    budget_consumption: dict[str, float] = Field(default_factory=dict)


class GlobalLedgerReport(StrictModel):
    """Authoritative statistical search report consuming global experiment ledger evidence."""

    candidate_id: str | None = None
    observed_metric: float = Field(default=0.0)
    trial_accounting: TrialAccountingResult = Field(
        default_factory=TrialAccountingResult
    )
    deflated_sharpe_ratio: float = Field(default=1.0, ge=0.0, le=1.0)
    expected_max_sharpe: float = Field(default=0.0, ge=0.0)
    historical_sharpe_count: int = Field(default=0, ge=0)
    historical_sharpe_mean: float = Field(default=0.0)
    historical_sharpe_variance: float = Field(default=0.0, ge=0.0)
    diagnostics: LedgerDiagnostics = Field(default_factory=LedgerDiagnostics)
    statistical_limitations: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)


class GlobalExperimentLedger(StrictModel):
    """Domain aggregate managing cross-run search evidence and accounting."""

    entries: list[LedgerEntry] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=utc_now)

    def record_event(self, entry: LedgerEntry) -> None:
        """Add an immutable search entry to the ledger."""
        self.entries.append(entry)
        self.updated_at = utc_now()

    def get_entries_by_type(self, event_type: LedgerEventType) -> list[LedgerEntry]:
        """Filter entries matching event_type."""
        return [e for e in self.entries if e.event_type == event_type]

    def compute_trial_accounting(
        self,
        policy: TrialAccountingPolicy | None = None,
        *,
        scope_run_id: str | None = None,
    ) -> TrialAccountingResult:
        """Derive hierarchical trial counts (N_raw, N_unique, N_sim, N_eff)."""
        active_policy = policy or TrialAccountingPolicy()
        target_entries = (
            [e for e in self.entries if e.run_id == scope_run_id]
            if scope_run_id
            else self.entries
        )

        # 1. N_raw: Candidate generations + parameter variations
        raw_gen_entries = [
            e
            for e in target_entries
            if e.event_type
            in {
                LedgerEventType.CANDIDATE_GENERATED,
                LedgerEventType.PARAMETER_VARIATION_GENERATED,
            }
        ]
        n_raw = len(raw_gen_entries) if raw_gen_entries else len(target_entries)

        # 2. N_unique: Distinct valid expressions / fingerprints
        unique_fps = {
            e.fingerprint or e.expression
            for e in target_entries
            if (e.fingerprint or e.expression)
            and e.event_type
            not in {
                LedgerEventType.CANDIDATE_DUPLICATE,
                LedgerEventType.CANDIDATE_REJECTED_BEFORE_SIMULATION,
            }
        }
        n_unique = max(1, len(unique_fps)) if target_entries else 0

        # 3. N_sim: Completed/Attempted simulations
        sim_entries = [
            e
            for e in target_entries
            if e.event_type == LedgerEventType.SIMULATION_COMPLETED
        ]
        n_sim = len(sim_entries)

        # 4. N_eff calculation based on policy method
        assumptions: list[str] = [
            f"Policy method: {active_policy.method.value}",
            "LLM-guided search is non-IID; candidate expressions cluster in factor categories.",
        ]

        method = active_policy.method
        if method == TrialAccountingMethod.RAW_ATTEMPTS:
            n_eff = max(1, n_raw)
            assumptions.append(
                "Treating all raw attempts as statistically independent."
            )
        elif method == TrialAccountingMethod.UNIQUE_CANDIDATES:
            n_eff = max(1, n_unique)
            assumptions.append(
                "Treating all unique deduplicated candidates as independent."
            )
        elif method == TrialAccountingMethod.SIMULATED_TRIALS:
            n_eff = max(1, n_sim)
            assumptions.append("Counting only completed simulation trials.")
        elif method in {
            TrialAccountingMethod.FAMILY_CORRELATION,
            TrialAccountingMethod.CONSERVATIVE_ADAPTIVE,
        }:
            # Cluster by factor family
            family_counts: Counter[str] = Counter()
            for e in target_entries:
                if e.fingerprint or e.expression:
                    fam = e.factor_family or "UNSPECIFIED"
                    family_counts[fam] += 1

            rho = active_policy.default_intra_family_correlation
            n_eff_float = 0.0
            for fam, count in family_counts.items():
                if count > 0:
                    # Breeden & López de Prado style effective trial reduction per cluster:
                    # N_eff_cluster = 1 + (N - 1) * (1 - rho)
                    cluster_eff = 1.0 + (count - 1.0) * (1.0 - rho)
                    n_eff_float += cluster_eff

            if n_eff_float <= 0.0:
                n_eff_float = float(max(1, n_unique))

            if method == TrialAccountingMethod.CONSERVATIVE_ADAPTIVE:
                mult = active_policy.adaptive_search_penalty_multiplier
                n_eff_float *= mult
                assumptions.append(
                    f"Applied adaptive LLM search exploitation penalty multiplier x{mult:.2f}."
                )

            n_eff = max(active_policy.min_effective_trials, int(math.ceil(n_eff_float)))
            assumptions.append(
                f"Factored intra-family correlation (rho={rho:.2f}) across {len(family_counts)} factor categories."
            )
        else:
            n_eff = max(1, n_unique)

        # Region/Universe assumption
        universes = {e.universe for e in target_entries if e.universe}
        regions = {e.region for e in target_entries if e.region}
        sel_univ = f"{'/'.join(sorted(regions)) or 'USA'}:{'/'.join(sorted(universes)) or 'TOP3000'}"

        return TrialAccountingResult(
            raw_attempts=n_raw,
            unique_candidates=n_unique,
            simulation_trials=n_sim,
            effective_trials=n_eff,
            trial_method=method,
            selection_universe=sel_univ,
            average_family_correlation=active_policy.default_intra_family_correlation,
            assumptions=assumptions,
        )

    def compute_diagnostics(self, scope_run_id: str | None = None) -> LedgerDiagnostics:
        """Calculate search process diagnostics and stage conversion rates."""
        target = (
            [e for e in self.entries if e.run_id == scope_run_id]
            if scope_run_id
            else self.entries
        )

        runs = {e.run_id for e in target}

        counts: Counter[str] = Counter()
        for e in target:
            counts[e.event_type.value] += 1

        n_raw = (
            counts[LedgerEventType.CANDIDATE_GENERATED.value]
            + counts[LedgerEventType.PARAMETER_VARIATION_GENERATED.value]
        )
        n_compiled = counts[LedgerEventType.CANDIDATE_COMPILED.value]
        n_dup = counts[LedgerEventType.CANDIDATE_DUPLICATE.value]
        n_sim_attempt = counts[LedgerEventType.SIMULATION_ATTEMPTED.value]
        n_sim_complete = counts[LedgerEventType.SIMULATION_COMPLETED.value]
        n_sim_fail = counts[LedgerEventType.SIMULATION_FAILED.value]
        n_promoted = counts[LedgerEventType.CANDIDATE_PROMOTED.value]
        n_hyp_gen = counts[LedgerEventType.HYPOTHESIS_GENERATED.value]
        n_rejected_pre_sim = counts[
            LedgerEventType.CANDIDATE_REJECTED_BEFORE_SIMULATION.value
        ]

        n_unique = max(0, n_compiled - n_dup)

        rates: dict[str, float] = {
            "generation_to_compilation": (
                round(n_compiled / n_raw, 4) if n_raw > 0 else 1.0
            ),
            "compilation_to_unique": (
                round(n_unique / n_compiled, 4) if n_compiled > 0 else 1.0
            ),
            "unique_to_simulation": (
                round(n_sim_complete / n_unique, 4) if n_unique > 0 else 1.0
            ),
            "simulation_success": (
                round(n_sim_complete / (n_sim_complete + n_sim_fail), 4)
                if (n_sim_complete + n_sim_fail) > 0
                else 1.0
            ),
            "promotion_rate": (
                round(n_promoted / n_sim_complete, 4) if n_sim_complete > 0 else 0.0
            ),
        }

        hyp_conversion = round(n_promoted / n_hyp_gen, 4) if n_hyp_gen > 0 else 0.0
        duplicate_rate = (
            round(n_dup / (n_compiled + n_dup), 4) if (n_compiled + n_dup) > 0 else 0.0
        )
        sim_fail_rate = (
            round(n_sim_fail / (n_sim_complete + n_sim_fail), 4)
            if (n_sim_complete + n_sim_fail) > 0
            else 0.0
        )

        # Explore vs Exploit ratio:
        # Explore = new hypothesis generation, new factor family
        # Exploit = parameter variation, mutation, sweep
        n_explore = (
            counts[LedgerEventType.HYPOTHESIS_GENERATED.value]
            + counts[LedgerEventType.FACTOR_FAMILY_EXPLORED.value]
        )
        n_exploit = (
            counts[LedgerEventType.PARAMETER_VARIATION_GENERATED.value]
            + counts[LedgerEventType.ROBUSTNESS_VARIANT_TESTED.value]
        )
        ratio = round(n_explore / max(1, n_exploit), 3)

        # Factor family saturation
        family_counts: Counter[str] = Counter()
        for e in target:
            if e.factor_family:
                family_counts[e.factor_family] += 1

        return LedgerDiagnostics(
            total_runs=len(runs),
            funnel_counts={
                "raw_generated": n_raw,
                "rejected_before_simulation": n_rejected_pre_sim,
                "compiled_valid": n_compiled,
                "duplicates": n_dup,
                "simulations_attempted": n_sim_attempt,
                "simulations_completed": n_sim_complete,
                "simulations_failed": n_sim_fail,
                "promoted": n_promoted,
            },
            stage_acceptance_rates=rates,
            hypothesis_to_alpha_conversion_rate=hyp_conversion,
            duplicate_rate=duplicate_rate,
            simulation_failure_rate=sim_fail_rate,
            exploration_vs_exploitation_ratio=ratio,
            factor_family_saturation=dict(family_counts),
            budget_consumption={
                "events_recorded": float(len(target)),
                "unique_expressions": float(
                    len({e.expression for e in target if e.expression})
                ),
            },
        )

    def extract_historical_sharpes(self) -> list[float]:
        """Extract finite Sharpe ratios from all completed simulations."""
        sharpes: list[float] = []
        for e in self.entries:
            if e.event_type == LedgerEventType.SIMULATION_COMPLETED:
                s = e.metrics.get("sharpe")
                if s is not None and isinstance(s, (int, float)) and math.isfinite(s):
                    sharpes.append(float(s))
        return sharpes
