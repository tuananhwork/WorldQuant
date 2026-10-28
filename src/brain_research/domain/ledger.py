"""Global Experiment Ledger domain contracts, trial accounting, and search diagnostics.

Provides first-class domain concepts for tracking the complete adaptive search
lifecycle across research runs, hypotheses, candidate generations, simulations,
parameter/robustness variations, factor families, deduplications, and promotions.

Computes hierarchical trial accounting (N_raw, N_unique, N_sim, N_eff) and integrates
statistically valid multiple-testing evidence with Deflated Sharpe Ratio (DSR).
"""

from __future__ import annotations

import hashlib
import math
from collections import Counter
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import Field

from brain_research.domain.models_core import StrictModel, utc_now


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


_ENTRY_ID_MAX = 128


def ledger_entry_id(run_id: str, experiment_id: str) -> str:
    """Ledger key for one experiment of a run, independent of the iteration that saves it.

    Every iteration re-persists the run's experiments, so the key must not change between
    iterations or the ledger would count the same trial again. Over-long keys are hashed
    instead of truncated so two experiments can never share one.
    """
    key = f"ledger-{run_id}-{experiment_id}"
    if len(key) <= _ENTRY_ID_MAX:
        return key
    return "ledger-" + hashlib.sha256(key.encode()).hexdigest()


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


class _TrialAccounting:
    """Method-object form of `GlobalExperimentLedger.compute_trial_accounting`: locals become attributes, phases become methods."""

    def __init__(self, owner: "GlobalExperimentLedger") -> None:
        self.owner = owner

    def run(
        self,
        policy: TrialAccountingPolicy | None = None,
        *,
        scope_run_id: str | None = None,
    ) -> TrialAccountingResult:
        self.policy = policy
        self.scope_run_id = scope_run_id
        self._count_trials()

        self.method = self.active_policy.method
        if self.method == TrialAccountingMethod.RAW_ATTEMPTS:
            self.n_eff = max(1, self.n_raw)
            self.assumptions.append(
                "Treating all raw attempts as statistically independent."
            )
        elif self.method == TrialAccountingMethod.UNIQUE_CANDIDATES:
            self.n_eff = max(1, self.n_unique)
            self.assumptions.append(
                "Treating all unique deduplicated candidates as independent."
            )
        elif self.method == TrialAccountingMethod.SIMULATED_TRIALS:
            self.n_eff = max(1, self.n_sim)
            self.assumptions.append("Counting only completed simulation trials.")
        elif self.method in {
            TrialAccountingMethod.FAMILY_CORRELATION,
            TrialAccountingMethod.CONSERVATIVE_ADAPTIVE,
        }:
            # Cluster by factor family
            self._family_adjusted_trials()
        else:
            self.n_eff = max(1, self.n_unique)

        # Region/Universe assumption
        self.universes = {e.universe for e in self.target_entries if e.universe}
        self.regions = {e.region for e in self.target_entries if e.region}
        self.sel_univ = f"{'/'.join(sorted(self.regions)) or 'USA'}:{'/'.join(sorted(self.universes)) or 'TOP3000'}"

        return TrialAccountingResult(
            raw_attempts=self.n_raw,
            unique_candidates=self.n_unique,
            simulation_trials=self.n_sim,
            effective_trials=self.n_eff,
            trial_method=self.method,
            selection_universe=self.sel_univ,
            average_family_correlation=self.active_policy.default_intra_family_correlation,
            assumptions=self.assumptions,
        )

    def _count_trials(self) -> None:
        """Count raw, unique and simulated trials for the scope."""
        self.active_policy = self.policy or TrialAccountingPolicy()
        self.target_entries = (
            [e for e in self.owner.entries if e.run_id == self.scope_run_id]
            if self.scope_run_id
            else self.owner.entries
        )

        # 1. N_raw: Candidate generations + parameter variations
        self.raw_gen_entries = [
            e
            for e in self.target_entries
            if e.event_type
            in {
                LedgerEventType.CANDIDATE_GENERATED,
                LedgerEventType.PARAMETER_VARIATION_GENERATED,
            }
        ]
        self.n_raw = (
            len(self.raw_gen_entries)
            if self.raw_gen_entries
            else len(self.target_entries)
        )

        # 2. N_unique: Distinct valid expressions / fingerprints
        self.unique_fps = {
            e.fingerprint or e.expression
            for e in self.target_entries
            if (e.fingerprint or e.expression)
            and e.event_type
            not in {
                LedgerEventType.CANDIDATE_DUPLICATE,
                LedgerEventType.CANDIDATE_REJECTED_BEFORE_SIMULATION,
            }
        }
        self.n_unique = max(1, len(self.unique_fps)) if self.target_entries else 0

        # 3. N_sim: Completed/Attempted simulations
        self.sim_entries = [
            e
            for e in self.target_entries
            if e.event_type == LedgerEventType.SIMULATION_COMPLETED
        ]
        self.n_sim = len(self.sim_entries)

        # 4. N_eff calculation based on policy method
        self.assumptions: list[str] = [
            f"Policy method: {self.active_policy.method.value}",
            "LLM-guided search is non-IID; candidate expressions cluster in factor categories.",
        ]

    def _family_adjusted_trials(self) -> None:
        """Discount trials within a family by the intra-family correlation."""
        self.family_counts: Counter[str] = Counter()
        for e in self.target_entries:
            if e.fingerprint or e.expression:
                self.fam = e.factor_family or "UNSPECIFIED"
                self.family_counts[self.fam] += 1

        self.rho = self.active_policy.default_intra_family_correlation
        self.n_eff_float = 0.0
        for self.fam, self.count in self.family_counts.items():
            if self.count > 0:
                # Breeden & López de Prado style effective trial reduction per cluster:
                # N_eff_cluster = 1 + (N - 1) * (1 - rho)
                self.cluster_eff = 1.0 + (self.count - 1.0) * (1.0 - self.rho)
                self.n_eff_float += self.cluster_eff

        if self.n_eff_float <= 0.0:
            self.n_eff_float = float(max(1, self.n_unique))

        if self.method == TrialAccountingMethod.CONSERVATIVE_ADAPTIVE:
            self.mult = self.active_policy.adaptive_search_penalty_multiplier
            self.n_eff_float *= self.mult
            self.assumptions.append(
                f"Applied adaptive LLM search exploitation penalty multiplier x{self.mult:.2f}."
            )

        self.n_eff = max(
            self.active_policy.min_effective_trials,
            int(math.ceil(self.n_eff_float)),
        )
        self.assumptions.append(
            f"Factored intra-family correlation (rho={self.rho:.2f}) across {len(self.family_counts)} factor categories."
        )


class _LedgerDiagnostics:
    """Method-object form of `GlobalExperimentLedger.compute_diagnostics`: locals become attributes, phases become methods."""

    def __init__(self, owner: "GlobalExperimentLedger") -> None:
        self.owner = owner

    def run(self, scope_run_id: str | None = None) -> LedgerDiagnostics:
        self.scope_run_id = scope_run_id
        self._count_funnel()

        self._compute_rates()

        # Explore vs Exploit ratio:
        # Explore = new hypothesis generation, new factor family
        # Exploit = parameter variation, mutation, sweep
        self._compute_explore_exploit()

        return LedgerDiagnostics(
            total_runs=len(self.runs),
            funnel_counts={
                "raw_generated": self.n_raw,
                "rejected_before_simulation": self.n_rejected_pre_sim,
                "compiled_valid": self.n_compiled,
                "duplicates": self.n_dup,
                "simulations_attempted": self.n_sim_attempt,
                "simulations_completed": self.n_sim_complete,
                "simulations_failed": self.n_sim_fail,
                "promoted": self.n_promoted,
            },
            stage_acceptance_rates=self.rates,
            hypothesis_to_alpha_conversion_rate=self.hyp_conversion,
            duplicate_rate=self.duplicate_rate,
            simulation_failure_rate=self.sim_fail_rate,
            exploration_vs_exploitation_ratio=self.ratio,
            factor_family_saturation=dict(self.family_counts),
            budget_consumption={
                "events_recorded": float(len(self.target)),
                "unique_expressions": float(
                    len({e.expression for e in self.target if e.expression})
                ),
            },
        )

    def _count_funnel(self) -> None:
        """Count ledger events per funnel stage for the scope."""
        self.target = (
            [e for e in self.owner.entries if e.run_id == self.scope_run_id]
            if self.scope_run_id
            else self.owner.entries
        )

        self.runs = {e.run_id for e in self.target}

        self.counts: Counter[str] = Counter()
        for e in self.target:
            self.counts[e.event_type.value] += 1

        self.n_raw = (
            self.counts[LedgerEventType.CANDIDATE_GENERATED.value]
            + self.counts[LedgerEventType.PARAMETER_VARIATION_GENERATED.value]
        )
        self.n_compiled = self.counts[LedgerEventType.CANDIDATE_COMPILED.value]
        self.n_dup = self.counts[LedgerEventType.CANDIDATE_DUPLICATE.value]
        self.n_sim_attempt = self.counts[LedgerEventType.SIMULATION_ATTEMPTED.value]
        self.n_sim_complete = self.counts[LedgerEventType.SIMULATION_COMPLETED.value]
        self.n_sim_fail = self.counts[LedgerEventType.SIMULATION_FAILED.value]
        self.n_promoted = self.counts[LedgerEventType.CANDIDATE_PROMOTED.value]
        self.n_hyp_gen = self.counts[LedgerEventType.HYPOTHESIS_GENERATED.value]
        self.n_rejected_pre_sim = self.counts[
            LedgerEventType.CANDIDATE_REJECTED_BEFORE_SIMULATION.value
        ]

        self.n_unique = max(0, self.n_compiled - self.n_dup)

    def _compute_rates(self) -> None:
        """Compute stage conversion, duplicate and simulation-failure rates."""
        self.rates: dict[str, float] = {
            "generation_to_compilation": (
                round(self.n_compiled / self.n_raw, 4) if self.n_raw > 0 else 1.0
            ),
            "compilation_to_unique": (
                round(self.n_unique / self.n_compiled, 4)
                if self.n_compiled > 0
                else 1.0
            ),
            "unique_to_simulation": (
                round(self.n_sim_complete / self.n_unique, 4)
                if self.n_unique > 0
                else 1.0
            ),
            "simulation_success": (
                round(self.n_sim_complete / (self.n_sim_complete + self.n_sim_fail), 4)
                if (self.n_sim_complete + self.n_sim_fail) > 0
                else 1.0
            ),
            "promotion_rate": (
                round(self.n_promoted / self.n_sim_complete, 4)
                if self.n_sim_complete > 0
                else 0.0
            ),
        }

        self.hyp_conversion = (
            round(self.n_promoted / self.n_hyp_gen, 4) if self.n_hyp_gen > 0 else 0.0
        )
        self.duplicate_rate = (
            round(self.n_dup / (self.n_compiled + self.n_dup), 4)
            if (self.n_compiled + self.n_dup) > 0
            else 0.0
        )
        self.sim_fail_rate = (
            round(self.n_sim_fail / (self.n_sim_complete + self.n_sim_fail), 4)
            if (self.n_sim_complete + self.n_sim_fail) > 0
            else 0.0
        )

    def _compute_explore_exploit(self) -> None:
        """Compute the explore/exploit ratio and per-family attempt counts."""
        self.n_explore = (
            self.counts[LedgerEventType.HYPOTHESIS_GENERATED.value]
            + self.counts[LedgerEventType.FACTOR_FAMILY_EXPLORED.value]
        )
        self.n_exploit = (
            self.counts[LedgerEventType.PARAMETER_VARIATION_GENERATED.value]
            + self.counts[LedgerEventType.ROBUSTNESS_VARIANT_TESTED.value]
        )
        self.ratio = round(self.n_explore / max(1, self.n_exploit), 3)

        # Factor family saturation
        self.family_counts: Counter[str] = Counter()
        for e in self.target:
            if e.factor_family:
                self.family_counts[e.factor_family] += 1


class GlobalExperimentLedger(StrictModel):
    """Domain aggregate managing cross-run search evidence and accounting."""

    entries: list[LedgerEntry] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=utc_now)

    def record_event(self, entry: LedgerEntry) -> None:
        """Add an immutable search entry to the ledger."""
        self.entries.append(entry)
        self.updated_at = utc_now()

    def compute_trial_accounting(
        self,
        policy: TrialAccountingPolicy | None = None,
        *,
        scope_run_id: str | None = None,
    ) -> TrialAccountingResult:
        """Derive hierarchical trial counts (N_raw, N_unique, N_sim, N_eff)."""
        return _TrialAccounting(self).run(policy=policy, scope_run_id=scope_run_id)

    def compute_diagnostics(self, scope_run_id: str | None = None) -> LedgerDiagnostics:
        """Calculate search process diagnostics and stage conversion rates."""
        return _LedgerDiagnostics(self).run(scope_run_id=scope_run_id)

    def extract_historical_sharpes(self) -> list[float]:
        """Extract finite Sharpe ratios from all completed simulations."""
        sharpes: list[float] = []
        for e in self.entries:
            if e.event_type == LedgerEventType.SIMULATION_COMPLETED:
                s = e.metrics.get("sharpe")
                if s is not None and isinstance(s, (int, float)) and math.isfinite(s):
                    sharpes.append(float(s))
        return sharpes
