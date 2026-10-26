"""Alpha Field Decorrelation & In-Memory Pre-Check.

FLOW:
  Candidate Alpha Fields + Submitted Alphas Memory
         │
         ▼
  Compute Pairwise Field Jaccard Similarity (candidate ∩ submitted / candidate ∪ submitted)
         │
         ├─► If max(Jaccard) > max_allowed_jaccard (0.60):
         │     Return DecorrelationPreCheckResult(passed=False, correlated_alpha_id, conflicting_fields)
         │
         └─► Else:
               Return DecorrelationPreCheckResult(passed=True)

Implements pre-check decorrelation to avoid self-correlation rejections on WorldQuant BRAIN.
ADR-215: Extracted into independent domain module.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from brain_research.domain.field_roles import GROUP_FIELDS
from brain_research.domain.models import DecorrelationPreCheckResult

GROUPING_FIELDS: frozenset[str] = frozenset(GROUP_FIELDS)


def _extract_fields_from_expr(expr: str) -> list[str]:
    """Safely extract factor datafields from an expression using AST evaluator."""
    if not expr or not isinstance(expr, str):
        return []
    try:
        from brain_research.domain.ast_evaluator import extract_field_nodes, parse_ast

        tree = parse_ast(expr)
        return [
            f.name
            for f in extract_field_nodes(tree)
            if f.name and f.name.lower() not in GROUPING_FIELDS
        ]
    except Exception:
        import re

        tokens = re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\b", expr)
        return [
            t for t in tokens if t.lower() not in GROUPING_FIELDS and not t.isdigit()
        ]


def _submitted_alpha_fields(submitted: Any) -> tuple[str, set[str]]:
    """Alpha id and non-grouping field names of a dict-, string- or object-shaped alpha."""
    if isinstance(submitted, dict):
        alpha_id = str(
            submitted.get("alpha_id")
            or submitted.get("id")
            or submitted.get("candidate_id")
            or "unknown"
        )
        raw_fields = (
            submitted.get("fields")
            or submitted.get("candidate_fields")
            or submitted.get("used_fields")
            or submitted.get("data_fields")
            or []
        )
        expr = submitted.get("expression")
    elif isinstance(submitted, str):
        alpha_id = "submitted_expr"
        raw_fields = []
        expr = submitted
    else:
        alpha_id = str(
            getattr(submitted, "alpha_id", None)
            or getattr(submitted, "external_id", None)
            or getattr(submitted, "candidate_id", None)
            or getattr(submitted, "id", None)
            or getattr(submitted, "operation_key", None)
            or "unknown"
        )
        raw_fields = (
            getattr(submitted, "fields", None)
            or getattr(submitted, "candidate_fields", None)
            or getattr(submitted, "used_fields", None)
            or getattr(submitted, "data_fields", None)
            or []
        )
        expr = getattr(submitted, "expression", None)

    if not raw_fields and expr and isinstance(expr, str):
        raw_fields = _extract_fields_from_expr(expr)

    submitted_set = {
        f.strip().lower()
        for f in raw_fields
        if isinstance(f, str) and f.strip() and f.strip().lower() not in GROUPING_FIELDS
    }
    return alpha_id, submitted_set


def check_in_memory_decorrelation(
    candidate_fields: list[str],
    submitted_alphas: Sequence[dict[str, Any] | Any],
    max_allowed_jaccard: float = 0.60,
) -> DecorrelationPreCheckResult:
    """Pre-check Jaccard field similarity against submitted alphas in memory.

    [GUARD:DECORRELATION_SAFETY_GATE] Prevents submitting alphas that duplicate data field usage
    of previously submitted alphas above threshold (default 0.60), protecting against
    self-correlation rejections on WorldQuant BRAIN platform.

    Args:
        candidate_fields: Data fields used by the candidate alpha.
        submitted_alphas: Historical submitted alphas with their field sets or expressions.
        max_allowed_jaccard: Maximum allowed Jaccard similarity threshold.

    Returns:
        DecorrelationPreCheckResult indicating passed status, maximum similarity,
        and conflict details if any.
    """
    candidate_set = {
        f.strip().lower()
        for f in candidate_fields
        if isinstance(f, str) and f.strip() and f.strip().lower() not in GROUPING_FIELDS
    }

    if not candidate_set or not submitted_alphas:
        return DecorrelationPreCheckResult(
            passed=True,
            max_jaccard_similarity=0.0,
            correlated_alpha_id=None,
            conflicting_fields=[],
            message="Decorrelation pre-check passed (no candidate fields or no submitted alphas).",
        )

    max_sim: float = 0.0
    worst_alpha_id: str | None = None
    worst_conflicts: list[str] = []

    for submitted in submitted_alphas:
        alpha_id, submitted_set = _submitted_alpha_fields(submitted)

        intersection = candidate_set & submitted_set
        union = candidate_set | submitted_set
        sim = len(intersection) / len(union) if union else 0.0

        if sim > max_sim:
            max_sim = sim
            worst_alpha_id = alpha_id
            worst_conflicts = list(intersection)

    rounded_sim = round(max_sim, 4)

    if rounded_sim > max_allowed_jaccard:
        return DecorrelationPreCheckResult(
            passed=False,
            max_jaccard_similarity=rounded_sim,
            correlated_alpha_id=worst_alpha_id,
            conflicting_fields=sorted(worst_conflicts),
            message=(
                f"Candidate field Jaccard similarity {rounded_sim:.2f} exceeds threshold "
                f"{max_allowed_jaccard:.2f} with submitted alpha '{worst_alpha_id}'. "
                f"Conflicting fields: {sorted(worst_conflicts)}"
            ),
        )

    return DecorrelationPreCheckResult(
        passed=True,
        max_jaccard_similarity=rounded_sim,
        correlated_alpha_id=worst_alpha_id if rounded_sim > 0 else None,
        conflicting_fields=sorted(worst_conflicts) if rounded_sim > 0 else [],
        message=(
            f"Decorrelation pre-check passed. Max Jaccard similarity {rounded_sim:.2f} "
            f"<= threshold {max_allowed_jaccard:.2f}."
        ),
    )
