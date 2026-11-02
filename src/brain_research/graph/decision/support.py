"""Shared helpers for the decision_service split modules."""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from brain_research.config import Settings
from brain_research.application.planner import (
    detect_stagnation,
)
from brain_research.application.routing_policy import (
    evaluation_belongs_to_candidate,
)
from brain_research.domain.alpha_diagnostics import (
    _extract_failed_checks_and_cues as _extract_failed_checks_and_cues,
)
from brain_research.domain.alpha_diagnostics import (
    normalize_failure_check_key as normalize_failure_check_key,
)
from brain_research.domain.models import CandidateExperiment
from brain_research.domain.models_core import RunStatus
from brain_research.domain.run_state import (
    GraphStateModel,
)

logger = logging.getLogger(__name__)


TERMINAL_STATUSES: set[str] = {
    RunStatus.PAUSED.value,
    RunStatus.BLOCKED.value,
    RunStatus.NEEDS_REVIEW.value,
    RunStatus.FAILED.value,
    RunStatus.RATE_LIMITED.value,
    RunStatus.AUTH_REQUIRED.value,
    RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
    RunStatus.COMPLETED.value,
    RunStatus.COMPLETED_WITHOUT_SUBMISSION.value,
}


def _resolve_status_for_running(current: GraphStateModel) -> str:
    """Preserve terminal or paused status instead of overwriting with RUNNING."""
    status_val = (
        current.status.value
        if hasattr(current.status, "value")
        else str(current.status)
    )
    if status_val in TERMINAL_STATUSES:
        return status_val
    return RunStatus.RUNNING.value


def compute_motif_signature(expression: str) -> str:
    """ADR-196: Compute structural signature of expression by normalizing numeric parameters."""
    if not expression:
        return ""
    normalized = re.sub(r"[0-9]+(.[0-9]+)?", "N", expression)
    normalized = re.sub(r"s+", "", normalized)
    return normalized


def compute_adaptive_rollback_ceiling(
    peak_exp: CandidateExperiment | dict[str, Any] | None,
    settings: Settings | None = None,
) -> int:
    """Compute dynamic rollback attempt ceiling based on peak candidate performance tier (7-5-4-3).

    Tiers:
    - Tier 1 (Near-Pass / High-Conviction): Peak Sharpe >= 1.20 OR PnL > $2,000,000 -> ceiling = 7
    - Tier 2 (Moderate Potential): 1.00 <= Peak Sharpe < 1.20 OR PnL > $1,000,000 -> ceiling = 5
    - Tier 3 (Standard Signal): 0.80 <= Peak Sharpe < 1.00 -> ceiling = 4
    - Tier 4 (Degraded / Low Signal): Peak Sharpe < 0.80 -> ceiling = 3
    """
    if settings is None:
        from brain_research.config import load_settings

        settings = load_settings()

    low_ceiling = getattr(settings, "circuit_breaker_rollback_ceiling_low", 3)
    standard_ceiling = getattr(settings, "circuit_breaker_rollback_ceiling_standard", 4)
    moderate_ceiling = getattr(settings, "circuit_breaker_rollback_ceiling_moderate", 5)
    near_pass_ceiling = getattr(
        settings, "circuit_breaker_rollback_ceiling_near_pass", 7
    )

    if peak_exp is None:
        return low_ceiling

    metrics: dict[str, Any] = {}
    if isinstance(peak_exp, dict):
        metrics = dict(peak_exp.get("metrics") or {})
        if not metrics and peak_exp.get("simulation"):
            sim = peak_exp["simulation"]
            if isinstance(sim, dict):
                metrics = dict(sim.get("metrics") or {})
            elif hasattr(sim, "metrics"):
                metrics = dict(sim.metrics or {})
    else:
        metrics = dict(getattr(peak_exp, "metrics", {}) or {})
        if not metrics and getattr(peak_exp, "simulation", None) is not None:
            sim = getattr(peak_exp, "simulation")
            if isinstance(sim, dict):
                metrics = dict(sim.get("metrics") or {})
            elif hasattr(sim, "metrics"):
                metrics = dict(sim.metrics or {})

    try:
        raw_sharpe = metrics.get("sharpe")
        sharpe = float(raw_sharpe if raw_sharpe is not None else -999.0)
    except TypeError, ValueError:
        sharpe = -999.0

    try:
        raw_pnl = metrics.get("pnl")
        pnl = float(raw_pnl if raw_pnl is not None else 0.0)
    except TypeError, ValueError:
        pnl = 0.0

    if sharpe >= 1.20 or pnl > 2_000_000.0:
        return near_pass_ceiling
    if (1.00 <= sharpe < 1.20) or pnl > 1_000_000.0:
        return moderate_ceiling
    if 0.80 <= sharpe < 1.00:
        return standard_ceiling
    return low_ceiling


def _beats_optimized_parent(current: GraphStateModel, parent_ids: list[str]) -> bool:
    """[POLICY:REOPTIMIZE_IMPROVED_REFINEMENT] The candidate's Sharpe beats every known
    optimized ancestor, so the optimizer sees a new signal rather than looping.

    Runs 45-66: 10 of 50 refinements of optimizer outputs beat the optimized parent and 8
    reached |Sharpe| >= 1.25, but the lineage block kept all of them out of the optimizer.
    An ancestor without a recorded simulation keeps the block (no evidence of progress).
    """
    if current.simulation is None:
        return False
    sharpe = (current.simulation.metrics or {}).get("sharpe")
    if not isinstance(sharpe, (int, float)):
        return False
    known: dict[str, float] = {}
    for exp in current.experiments:
        value = exp.metrics.get("sharpe")
        if (
            exp.candidate is not None
            and exp.candidate.candidate_id in parent_ids
            and isinstance(value, (int, float))
        ):
            known[exp.candidate.candidate_id] = float(value)
    if set(known) != set(parent_ids):
        return False
    return float(sharpe) > max(known.values())


def _near_pass_shortcut_blocked(current: GraphStateModel) -> bool:
    """[GUARD:CIRCUIT_BREAKERS] Cases where existing breakers/crossover must decide first."""
    candidate = current.candidate
    if candidate is None:
        return False
    # Motif attempted >= 2 times without passing: the motif circuit breaker pivots.
    motif_sig = compute_motif_signature(candidate.expression)
    if motif_sig and (current.motif_attempts or {}).get(motif_sig, 0) >= 2:
        return True
    # Local optimization already tried: crossover / strategist handle escape.
    lineage = [item for item in (candidate.lineage or []) if isinstance(item, str)]
    if any("LOCAL_OPTIMIZATION" in item or "mutation" in item for item in lineage):
        return True
    optimized_parents = [item for item in lineage if "-opt-" in item]
    if optimized_parents and not _beats_optimized_parent(current, optimized_parents):
        return True
    # Severe negative drift on a stagnant history: pivot instead of sign inversion.
    sharpe = float(
        ((current.simulation.metrics if current.simulation else {}) or {}).get(
            "sharpe", 0.0
        )
        or 0.0
    )
    return sharpe < 0.0 and detect_stagnation(current.experiments)


def _promote_experiment(
    current: GraphStateModel, candidate_id: str | None
) -> CandidateExperiment | None:
    """Experiment of ``candidate_id`` whose evaluation passed (None otherwise)."""
    if not candidate_id:
        return None
    for exp in current.experiments:
        if (
            exp.candidate.candidate_id == candidate_id
            and exp.evaluation is not None
            and exp.evaluation.passed
        ):
            return exp
    return None


def _is_valid_promote_target(
    current: GraphStateModel, candidate_id: str | None
) -> bool:
    """[GUARD:PROMOTE_TARGET] Only candidates with a passed, belonging evaluation."""
    if not candidate_id:
        return False
    if (
        current.candidate is not None
        and current.candidate.candidate_id == candidate_id
        and current.evaluation is not None
        and current.evaluation.passed
        and evaluation_belongs_to_candidate(current)
    ):
        return True
    return _promote_experiment(current, candidate_id) is not None
