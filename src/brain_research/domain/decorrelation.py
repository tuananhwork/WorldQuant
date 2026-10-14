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
ADR-215: Extracted from legacy theme_diversification.py into independent domain module.
"""

from __future__ import annotations

from typing import Any

from brain_research.domain.models import DecorrelationPreCheckResult


def check_in_memory_decorrelation(
    candidate_fields: list[str],
    submitted_alphas: list[dict[str, Any]],
    max_allowed_jaccard: float = 0.60,
) -> DecorrelationPreCheckResult:
    """Pre-check Jaccard field similarity against submitted alphas in memory.

    [GUARD:DECORRELATION_SAFETY_GATE] Prevents submitting alphas that duplicate data field usage
    of previously submitted alphas above threshold (default 0.60), protecting against
    self-correlation rejections on WorldQuant BRAIN platform.

    Args:
        candidate_fields: Data fields used by the candidate alpha.
        submitted_alphas: Historical submitted alphas with their field sets.
        max_allowed_jaccard: Maximum allowed Jaccard similarity threshold.

    Returns:
        DecorrelationPreCheckResult indicating passed status, maximum similarity,
        and conflict details if any.
    """
    candidate_set = {
        f.strip().lower() for f in candidate_fields if isinstance(f, str) and f.strip()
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
        submitted_set = {
            f.strip().lower() for f in raw_fields if isinstance(f, str) and f.strip()
        }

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
