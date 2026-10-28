"""Outcome KPIs shown at the top of iteration and run-summary traces."""

from __future__ import annotations

from collections import Counter
from typing import Any, Iterable, Sequence

from brain_research.domain.models import CandidateExperiment

_TOP_REJECTIONS = 3


def _experiment_id(experiment: CandidateExperiment | dict[str, Any]) -> str | None:
    if isinstance(experiment, CandidateExperiment):
        return experiment.experiment_id
    value = experiment.get("experiment_id")
    return str(value) if value is not None else None


def new_experiments(
    experiments: Sequence[CandidateExperiment],
    prior: Iterable[CandidateExperiment | dict[str, Any]] | None,
) -> list[CandidateExperiment]:
    """Experiments that were not already known before the cycle started."""
    prior_ids = {pid for pid in (_experiment_id(p) for p in prior or ()) if pid}
    return [e for e in experiments if e.experiment_id not in prior_ids]


def experiment_kpis(experiments: Sequence[CandidateExperiment]) -> dict[str, Any]:
    """Experiment count, IS passes, best Sharpe and the dominant rejection reasons."""
    passes = [e for e in experiments if e.passed is True]
    best: CandidateExperiment | None = None
    best_sharpe: float | None = None
    rejections: Counter[str] = Counter()
    for experiment in experiments:
        sharpe = experiment.metrics.get("sharpe")
        if sharpe is not None and (best_sharpe is None or sharpe > best_sharpe):
            best, best_sharpe = experiment, float(sharpe)
        if experiment.passed is not True and experiment.rejection_reasons:
            rejections[str(experiment.rejection_reasons[0])] += 1
    kpis: dict[str, Any] = {
        "experiments": len(experiments),
        "is_passes": len(passes),
        "best_sharpe": round(best_sharpe, 4) if best_sharpe is not None else None,
        "best_candidate_id": best.candidate.candidate_id if best is not None else None,
        "top_rejection_reasons": dict(rejections.most_common(_TOP_REJECTIONS)),
    }
    if best is not None:
        kpis["best_fitness"] = best.metrics.get("fitness")
        kpis["best_turnover"] = best.metrics.get("turnover")
    return kpis


def kpi_headline(status: str, kpis: dict[str, Any]) -> str:
    """One readable line for the Langfuse preview, e.g. ``COMPLETED 6 exp, 1 IS pass, best sharpe 1.75``."""
    parts = [status, f"{kpis.get('experiments', 0)} exp"]
    passes = int(kpis.get("is_passes") or 0)
    parts.append(f"{passes} IS pass" + ("es" if passes != 1 else ""))
    best = kpis.get("best_sharpe")
    if best is not None:
        parts.append(f"best sharpe {best:.2f}")
    return " | ".join(parts)
