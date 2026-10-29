"""Shared, deterministic routing predicates for the autonomous research graph.

Routers in ``graph/nodes/persistence_nodes.py``, the decision harness in
``graph/decision/service.py`` and the optimizer node in
``graph/nodes/decision_promotion.py`` must agree on three questions:

* does the current evaluation belong to the current candidate?
* has the current candidate already been through the optimizer?
* is a failed candidate close enough to the policy to deserve optimizer budget?

Keeping the answers here prevents the router from overriding the decision node
with different thresholds (the source of wasted strategist calls and repeated
optimizer passes).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Literal

from brain_research.domain.policy_thresholds import resolve_policy_thresholds
from brain_research.domain.run_state import GraphStateModel

OptimizerRoute = Literal["PASSED", "NEAR_PASS"]

WQ_CHECK_PREFIX = "WQ_CHECK_FAILED:"


def evaluation_belongs_to_candidate(current: GraphStateModel) -> bool:
    """True when ``current.evaluation`` was produced for ``current.candidate``."""
    if current.evaluation is None or current.candidate is None:
        return False
    eval_cid = current.evaluation.candidate_id
    return not eval_cid or eval_cid == current.candidate.candidate_id


def optimized_candidate_ids(report: Mapping[str, Any] | None) -> set[str]:
    """Candidate ids already covered by an optimization report.

    ``OptimizationResult.model_dump`` carries ``initial_candidate`` and
    ``best_candidate``; older reports may carry a flat ``candidate_id``.
    """
    if not isinstance(report, Mapping):
        return set()
    ids: set[str] = set()
    flat = report.get("candidate_id")
    if isinstance(flat, str) and flat:
        ids.add(flat)
    for key in ("initial_candidate", "best_candidate"):
        cand = report.get(key)
        if isinstance(cand, Mapping):
            cid = cand.get("candidate_id")
            if isinstance(cid, str) and cid:
                ids.add(cid)
    extra = report.get("optimized_candidate_ids")
    if isinstance(extra, Iterable) and not isinstance(extra, (str, bytes)):
        ids.update(str(x) for x in extra if x)
    return ids


def candidate_already_optimized(current: GraphStateModel) -> bool:
    """True when the current candidate is an optimizer input or output."""
    if current.candidate is None:
        return False
    cid = current.candidate.candidate_id
    if cid in optimized_candidate_ids(current.optimization_report):
        return True
    lineage = current.candidate.lineage or []
    return "-opt-" in cid or any(
        isinstance(item, str) and item.startswith("optimizer:") for item in lineage
    )


def _metric(current: GraphStateModel, name: str) -> float:
    if current.evaluation is not None:
        value = (current.evaluation.scorecard or {}).get(name)
        if value is not None:
            return float(value)
    if current.simulation is not None:
        value = (current.simulation.metrics or {}).get(name)
        if value is not None:
            return float(value)
    return 0.0


def is_near_pass(
    *,
    sharpe: float,
    fitness: float,
    min_sharpe: float,
    min_fitness: float,
    sharpe_ratio: float,
    fitness_ratio: float,
) -> bool:
    """Policy-relative near-pass test (no absolute PnL shortcuts).

    A candidate qualifies when both Sharpe and Fitness are within the configured
    ratios of the policy thresholds, or when it is a strong inverted signal
    (Sharpe at or below ``-sharpe_ratio * min_sharpe``) that sign inversion can fix.
    """
    sharpe_floor = sharpe_ratio * min_sharpe
    if sharpe >= sharpe_floor and fitness >= fitness_ratio * min_fitness:
        return True
    return sharpe <= -sharpe_floor


def optimizer_route(current: GraphStateModel, settings: Any) -> OptimizerRoute | None:
    """Return why the current candidate should go to the optimizer, or None.

    ``None`` when there is no evaluation for this candidate, when the candidate has
    already been optimized, or when it is neither passed nor near-pass.
    """
    if current.evaluation is None or current.candidate is None:
        return None
    if not evaluation_belongs_to_candidate(current):
        return None
    if candidate_already_optimized(current):
        return None
    if current.evaluation.passed:
        return "PASSED"
    if current_is_near_pass(current, settings):
        return "NEAR_PASS"
    return None


def current_is_near_pass(current: GraphStateModel, settings: Any) -> bool:
    """Policy-relative near-pass test of the current evaluation, optimized or not."""
    if current.evaluation is None or not evaluation_belongs_to_candidate(current):
        return False
    thresholds = resolve_policy_thresholds(current.evaluation_policy, settings)
    return is_near_pass(
        sharpe=_metric(current, "sharpe"),
        fitness=_metric(current, "fitness"),
        min_sharpe=thresholds.min_sharpe,
        min_fitness=thresholds.min_fitness,
        sharpe_ratio=float(getattr(settings, "near_pass_sharpe_ratio", 0.80)),
        fitness_ratio=float(getattr(settings, "near_pass_fitness_ratio", 0.50)),
    )


def only_wq_checks_failed(rejection_reasons: Iterable[str]) -> list[str]:
    """Names of failed WQ checks when they are the *only* rejection reasons."""
    reasons = [str(r) for r in rejection_reasons]
    names = [
        r[len(WQ_CHECK_PREFIX) :].split(" ")[0]
        for r in reasons
        if r.startswith(WQ_CHECK_PREFIX)
    ]
    # [GUARD:BARE_CHECK_ECHO] The evaluation also lists each failed check by its bare
    # name next to the prefixed reason; that echo is not a separate failure cause.
    echoes = {r for r in reasons if not r.startswith(WQ_CHECK_PREFIX)}
    if not names or not echoes <= set(names):
        return []
    return names


HARVESTED_DISPOSITION = "HARVESTED"


def harvested_candidate_ids(current: GraphStateModel) -> set[str]:
    """Passed candidates already harvested under a disabled submit policy.

    The id list lives only within one harvest cycle; the experiment disposition is what
    later cycles inherit through ``prior_experiments``.
    """
    ids = set(current.harvested_candidate_ids)
    ids.update(
        e.candidate.candidate_id
        for e in current.experiments
        if e.candidate is not None and e.candidate_disposition == HARVESTED_DISPOSITION
    )
    return ids
