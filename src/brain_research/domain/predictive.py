"""Deterministic, leakage-safe predictive evidence for candidate prioritization."""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable


@dataclass(frozen=True)
class PredictiveEvidence:
    """Historical probability estimate and auditable feature snapshot."""

    probability: float
    uncertainty: float
    successes: int
    failures: int
    features: tuple[str, ...]
    provenance: dict[str, Any]

    @property
    def score(self) -> float:
        """Conservative prioritization score (mean shrunk by uncertainty)."""
        return max(0.0, min(1.0, self.probability - 0.25 * self.uncertainty))


def expression_features(expression: str) -> tuple[str, ...]:
    """Return stable structural tokens used as observable predictive features."""
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", expression.lower())
    return tuple(sorted(set(tokens)))


def _value(item: Any, name: str, default: Any = None) -> Any:
    if isinstance(item, dict):
        return item.get(name, default)
    return getattr(item, name, default)


def _outcome(item: Any) -> bool | None:
    passed = _value(item, "passed")
    if isinstance(passed, bool):
        return passed
    evaluation = _value(item, "evaluation")
    evaluated = _value(evaluation, "passed")
    return evaluated if isinstance(evaluated, bool) else None


def _to_utc(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError, TypeError:
            return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    return None


def _timestamp(item: Any) -> datetime | None:
    value = _value(item, "created_at")
    return _to_utc(value)


def _feature_weight(candidate: set[str], historical: set[str]) -> float:
    if not candidate or not historical:
        return 0.0
    return len(candidate & historical) / len(candidate | historical)


def score_candidate(
    expression: str,
    history: Iterable[Any] = (),
    *,
    as_of: datetime | None = None,
    current_experiment_id: str | None = None,
    prior_strength: float = 1.0,
) -> PredictiveEvidence:
    """Estimate P(pass) from strictly prior observable experiment outcomes.

    Uses a Beta(1, 1) prior and Jaccard-weighted historical outcomes. Records a
    feature snapshot and source IDs so callers can audit exactly what was used.
    ``as_of`` is a hard temporal boundary; entries at or after it are excluded.
    """
    features = expression_features(expression)
    feature_set = set(features)
    successes = failures = 0
    weighted_success = weighted_failure = 0.0
    source_ids: list[str] = []
    excluded_ids: list[str] = []
    as_of_utc = _to_utc(as_of)
    for item in history:
        item_id = str(
            _value(item, "experiment_id", _value(item, "candidate_id", "unknown"))
        )
        if current_experiment_id and item_id == current_experiment_id:
            excluded_ids.append(item_id)
            continue
        created = _timestamp(item)
        if as_of_utc is not None and (created is None or created >= as_of_utc):
            excluded_ids.append(item_id)
            continue
        outcome = _outcome(item)
        if outcome is None:
            continue
        similarity = _feature_weight(
            feature_set, set(expression_features(str(_value(item, "expression", ""))))
        )
        weight = max(0.05, similarity) * max(0.0, float(prior_strength))
        source_ids.append(item_id)
        if outcome:
            successes += 1
            weighted_success += weight
        else:
            failures += 1
            weighted_failure += weight

    alpha = 1.0 + weighted_success
    beta = 1.0 + weighted_failure
    probability = alpha / (alpha + beta)
    # Posterior standard deviation, normalized to [0, 1]. Cold start is 0.289.
    variance = (alpha * beta) / ((alpha + beta) ** 2 * (alpha + beta + 1.0))
    uncertainty = min(1.0, math.sqrt(max(0.0, variance)))
    snapshot = {
        "expression_sha256": hashlib.sha256(expression.encode("utf-8")).hexdigest(),
        "features": list(features),
        "history_count": len(source_ids),
        "weighted_successes": round(weighted_success, 8),
        "weighted_failures": round(weighted_failure, 8),
        "as_of": as_of.isoformat() if as_of else None,
        "excluded_history_ids": sorted(set(excluded_ids)),
        "source_experiment_ids": list(source_ids),
        "method": "beta-jaccard-v1",
    }
    return PredictiveEvidence(
        probability=probability,
        uncertainty=uncertainty,
        successes=successes,
        failures=failures,
        features=features,
        provenance=snapshot,
    )
