"""Pure orchestration boundary guards for lineage, novelty, duplicates, and fail-fast."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from hashlib import sha256
from typing import Any

from brain_research.application.exploration import calculate_hierarchical_similarity


@dataclass(frozen=True)
class LineageCheck:
    decision: str
    admitted: bool
    reasons: tuple[str, ...] = ()


def validate_hypothesis_lineage(
    hypothesis: dict[str, Any], candidate: dict[str, Any]
) -> LineageCheck:
    """Require candidate provenance and matching mechanism/direction when declared."""
    reasons: list[str] = []
    hypothesis_id = str(hypothesis.get("hypothesis_id", ""))
    candidate_id = candidate.get("hypothesis_id")
    if not hypothesis_id or not candidate_id:
        reasons.append("HYPOTHESIS_ID_MISSING")
    elif str(candidate_id) != hypothesis_id and hypothesis_id not in [
        str(x) for x in candidate.get("lineage", [])
    ]:
        reasons.append("HYPOTHESIS_ID_MISMATCH")
    for key in ("mechanism", "expected_direction"):
        expected = hypothesis.get(key)
        actual = candidate.get(key)
        if (
            expected
            and actual
            and str(expected).strip().lower() != str(actual).strip().lower()
        ):
            reasons.append(f"{key.upper()}_MISMATCH")
    if not candidate.get("expression"):
        reasons.append("EXPRESSION_MISSING")
    return LineageCheck(
        "LINEAGE_MISMATCH" if reasons else "LINEAGE_PASS", not reasons, tuple(reasons)
    )


class ExplorationClass(StrEnum):
    MUTATION = "MUTATION"
    PARAMETER_PERTURBATION = "PARAMETER_PERTURBATION"
    MECHANISM_VARIANT = "MECHANISM_VARIANT"
    NEW_EXPLORATION = "NEW_EXPLORATION"


@dataclass(frozen=True)
class ExplorationClassification:
    classification: ExplorationClass
    is_new_exploration: bool
    parent_fingerprint: str
    structural_distance: float


def _fingerprint(expression: str) -> str:
    return sha256(" ".join(expression.lower().split()).encode()).hexdigest()


def classify_exploration(
    parent_expression: str,
    expression: str,
    *,
    mechanism: str | None = None,
    parent_mechanism: str | None = None,
) -> ExplorationClassification:
    similarity = calculate_hierarchical_similarity(parent_expression, expression)
    distance = max(0.0, 1.0 - similarity)
    parent_tokens = set(
        parent_expression.lower()
        .replace("(", " ")
        .replace(")", " ")
        .replace(",", " ")
        .split()
    )
    child_tokens = set(
        expression.lower().replace("(", " ").replace(")", " ").replace(",", " ").split()
    )
    wrapper_mutation = (
        parent_tokens.issubset(child_tokens) and len(child_tokens - parent_tokens) <= 3
    )
    if similarity >= 0.8 or wrapper_mutation:
        classification = ExplorationClass.MUTATION
    elif (
        mechanism
        and parent_mechanism
        and mechanism.strip().lower() == parent_mechanism.strip().lower()
    ):
        classification = ExplorationClass.PARAMETER_PERTURBATION
    elif mechanism and parent_mechanism:
        classification = ExplorationClass.MECHANISM_VARIANT
    else:
        classification = ExplorationClass.NEW_EXPLORATION
    return ExplorationClassification(
        classification,
        classification is ExplorationClass.NEW_EXPLORATION,
        _fingerprint(parent_expression),
        distance,
    )


@dataclass(frozen=True)
class DuplicateDisposition:
    code: str
    similarity: float = 0.0
    reason: str = ""


def duplicate_disposition(
    expression: str, reference: str, *, semantic_threshold: float = 0.8
) -> DuplicateDisposition:
    if " ".join(expression.lower().split()) == " ".join(reference.lower().split()):
        return DuplicateDisposition(
            "EXACT_DUPLICATE", 1.0, "canonical_expression_match"
        )
    similarity = calculate_hierarchical_similarity(expression, reference)
    if similarity >= semantic_threshold or similarity >= 0.65:
        return DuplicateDisposition(
            "SEMANTIC_DUPLICATE",
            max(similarity, semantic_threshold),
            "structural_similarity",
        )
    return DuplicateDisposition("UNIQUE", similarity, "below_semantic_threshold")


@dataclass(frozen=True)
class FailureObservation:
    failure_class: str
    count: int
    fail_fast: bool


@dataclass
class FailureController:
    max_consecutive_failures: int = 3
    max_semantic_duplicates: int = 3
    counts: dict[str, int] = field(default_factory=dict)

    def observe(self, failure_class: str) -> FailureObservation:
        count = self.counts.get(failure_class, 0) + 1
        self.counts[failure_class] = count
        limit = (
            self.max_semantic_duplicates
            if failure_class == "SEMANTIC_DUPLICATE"
            else self.max_consecutive_failures
        )
        return FailureObservation(failure_class, count, count >= limit)

    def reset_on_novelty(self, *, improved: bool) -> None:
        if improved:
            self.counts.clear()


@dataclass(frozen=True)
class ActivityPreflightResult:
    allowed: bool
    blocked_gate: str | None = None
    reasons: tuple[str, ...] = ()
    next_action: str = "PROCEED"


class ActivityPreflight:
    """Single fail-closed check used before iteration and external activity."""

    def check(self, activity: dict[str, Any]) -> ActivityPreflightResult:
        checks = (
            ("paused", "PAUSED", "RESUME"),
            ("emergency_stop", "EMERGENCY_STOP", "CLEAR_EMERGENCY_STOP"),
            ("authenticated", "AUTH_REQUIRED", "AUTHENTICATE"),
            ("policy_enabled", "POLICY_DISABLED", "ENABLE_POLICY"),
        )
        for key, gate, action in checks:
            value = activity.get(key)
            if (key in {"paused", "emergency_stop"} and value is True) or (
                key in {"authenticated", "policy_enabled"} and value is False
            ):
                return ActivityPreflightResult(False, gate, (gate,), action)
        if activity.get("quota", 1) <= 0:
            return ActivityPreflightResult(
                False, "QUOTA_EXHAUSTED", ("QUOTA_EXHAUSTED",), "WAIT_FOR_QUOTA"
            )
        return ActivityPreflightResult(True)


__all__ = [
    "ActivityPreflight",
    "ActivityPreflightResult",
    "DuplicateDisposition",
    "ExplorationClass",
    "ExplorationClassification",
    "FailureController",
    "FailureObservation",
    "LineageCheck",
    "classify_exploration",
    "duplicate_disposition",
    "validate_hypothesis_lineage",
]
