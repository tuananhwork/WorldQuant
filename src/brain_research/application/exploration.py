"""Adaptive Exploration Policy for autonomous closed-loop research.

Provides scenario-agnostic candidate selection, hierarchical structural
similarity calculation, graph connected-components evidence compression,
dynamic Expected Information Gain (EIG) tracking, and Empirical Bayes EQI
shrinkage to mitigate Winner's Curse in noisy benchmark environments.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

from brain_research.domain.alpha import BrainCatalog, default_catalog


@dataclass
class DynamicInformationGainTrace:
    """Recorded trace of information gain for a simulation step."""

    expression: str
    observed_sharpe: float
    turnover: float
    novelty_score: float
    uncertainty_score: float
    marginal_information_gain: float
    evidence_quality_index: float


class PortfolioOrthogonalityFilter:
    """Filter and rank candidates against the existing OS expression portfolio."""

    def __init__(self, catalog: BrainCatalog | None = None) -> None:
        self.catalog = catalog

    def portfolio_distance(self, expression: str, os_expressions: list[str]) -> float:
        """Return one minus the closest portfolio structural similarity."""
        if not os_expressions:
            return 1.0
        similarity = calculate_hierarchical_similarity(
            expression, os_expressions, catalog=self.catalog
        )
        return max(0.0, min(1.0, 1.0 - similarity))

    def filter_structural_duplicates(
        self,
        candidates: list[Any],
        os_expressions: list[str],
        max_similarity_threshold: float = 0.80,
    ) -> list[Any]:
        """Drop candidates structurally too close to any known OS expression."""
        if not os_expressions:
            return list(candidates)
        result: list[Any] = []
        for candidate in candidates:
            if hasattr(candidate, "expression"):
                expression = candidate.expression
            elif isinstance(candidate, dict):
                expression = str(candidate.get("expression", ""))
            else:
                expression = str(candidate)
            similarity = calculate_hierarchical_similarity(
                expression, os_expressions, catalog=self.catalog
            )
            if similarity < max_similarity_threshold:
                result.append(candidate)
        return result


def extract_fields(expr: str, catalog: BrainCatalog | None = None) -> list[str]:
    """Extract dataset fields present in expression dynamically."""
    cat = catalog or default_catalog()
    known_fields = [f.name for f in cat.fields]
    low = expr.lower()
    found = [
        f for f in known_fields if re.search(r"\b" + re.escape(f.lower()) + r"\b", low)
    ]
    return found


def extract_operators(expr: str, catalog: BrainCatalog | None = None) -> list[str]:
    """Extract functional operators present in expression dynamically."""
    cat = catalog or default_catalog()
    known_ops = [op.name for op in cat.operators]
    low = expr.lower()
    found = [op for op in known_ops if op.lower() in low]
    return found


def calculate_hierarchical_similarity(
    expr1: str,
    expr2: str | list[str] | list[Any] | set[Any] | tuple[Any, ...],
    catalog: BrainCatalog | None = None,
) -> float:
    """Calculate hierarchical structural similarity between expressions or against a pool.

    If expr2 is a collection of expressions (e.g. submitted alpha pool), returns the
    maximum similarity score between expr1 and any expression in expr2.

    Hierarchy:
    - Tier 1: AST near-duplicate (token Jaccard >= 0.80) -> sim >= 0.85.
    - Tier 2: Same primary dataset field & operator match -> sim >= 0.75.
    - Tier 3: Same primary dataset field -> sim >= 0.65.
    - Tier 4: Same operator archetype across fields -> sim >= 0.35.
    - Distinct fields and operators -> sim = 0.05.
    """
    if isinstance(expr2, (list, tuple, set)):
        if not expr2:
            return 0.0
        scores: list[float] = []
        for item in expr2:
            s_expr = (
                item["cand"].expression
                if isinstance(item, dict)
                and "cand" in item
                and hasattr(item["cand"], "expression")
                else (
                    item["expression"]
                    if isinstance(item, dict) and "expression" in item
                    else getattr(item, "expression", str(item))
                )
            )
            scores.append(
                calculate_hierarchical_similarity(expr1, str(s_expr), catalog=catalog)
            )
        return max(scores, default=0.0)

    low1, low2 = expr1.lower(), str(expr2).lower()
    t1 = set(re.findall(r"\w+", low1))
    t2 = set(re.findall(r"\w+", low2))
    jaccard = len(t1 & t2) / max(1, len(t1 | t2)) if (t1 and t2) else 0.0

    f1 = set(extract_fields(expr1, catalog))
    f2 = set(extract_fields(str(expr2), catalog))
    op1 = set(extract_operators(expr1, catalog))
    op2 = set(extract_operators(str(expr2), catalog))

    same_fields = len(f1 & f2) > 0
    same_ops = len(op1 & op2) > 0

    if jaccard >= 0.80:
        return max(jaccard, 0.85)
    if same_fields:
        if same_ops:
            return max(jaccard, 0.75)
        return max(jaccard, 0.65)
    if same_ops:
        return max(jaccard, 0.35)
    return max(jaccard, 0.05)


def compress_evidence(
    discovery_pool: list[dict[str, Any]],
    similarity_threshold: float = 0.80,
    max_per_cluster: int = 2,
    catalog: BrainCatalog | None = None,
    submitted_pool: list[str] | list[dict[str, Any]] | list[Any] | None = None,
    submitted_similarity_threshold: float = 0.70,
) -> list[dict[str, Any]]:
    """Clusters raw discoveries by graph connected-components of similarity
    and selects top representative candidate(s) per cluster.

    If submitted_pool is provided, filters candidate expressions whose similarity
    against any submitted expression in the pool is >= submitted_similarity_threshold (0.70).
    """
    if not discovery_pool:
        return []

    # Filter out candidate expressions that match existing submitted pool (similarity >= 0.70)
    if submitted_pool:
        filtered_pool: list[dict[str, Any]] = []
        for item in discovery_pool:
            expr = (
                item["cand"].expression
                if "cand" in item and hasattr(item["cand"], "expression")
                else item.get("expression", "")
            )
            if expr:
                sim = calculate_hierarchical_similarity(
                    expr, submitted_pool, catalog=catalog
                )
                if sim >= submitted_similarity_threshold:
                    continue
            filtered_pool.append(item)
        discovery_pool = filtered_pool

    if not discovery_pool:
        return []

    def score(item: dict[str, Any]) -> float:
        return float(item.get("sharpe", 0.0))

    sorted_pool = sorted(discovery_pool, key=score, reverse=True)
    n = len(sorted_pool)

    # Disjoint Set Union (Union-Find) for order-independent component clustering
    parent = list(range(n))

    def find(i: int) -> int:
        path = []
        while parent[i] != i:
            path.append(i)
            i = parent[i]
        for node in path:
            parent[node] = i
        return i

    for i in range(n):
        expr_i = (
            sorted_pool[i]["cand"].expression
            if "cand" in sorted_pool[i]
            else sorted_pool[i].get("expression", "")
        )
        for j in range(i + 1, n):
            expr_j = (
                sorted_pool[j]["cand"].expression
                if "cand" in sorted_pool[j]
                else sorted_pool[j].get("expression", "")
            )
            sim = calculate_hierarchical_similarity(expr_i, expr_j, catalog=catalog)
            if sim >= similarity_threshold:
                root_i, root_j = find(i), find(j)
                if root_i != root_j:
                    parent[root_j] = root_i

    # Group items into clusters by connected component root
    component_map: dict[int, list[dict[str, Any]]] = {}
    for i in range(n):
        root = find(i)
        if root not in component_map:
            component_map[root] = []
        component_map[root].append(sorted_pool[i])

    compressed: list[dict[str, Any]] = []
    for cluster in component_map.values():
        compressed.extend(cluster[:max_per_cluster])
    return compressed


def score_expected_information_gain_per_cost(
    item: dict[str, Any],
    *,
    default_cost: float = 1.0,
) -> float:
    """Return deterministic exploration EIG per evaluation cost.

    Cost is an exploration budget signal only; missing/non-positive costs use a
    documented neutral unit cost and are never treated as evidence.
    """
    eig = item.get(
        "expected_information_gain",
        item.get(
            "information_gain",
            item.get("eig", item.get("marginal_information_gain", 0.0)),
        ),
    )
    raw_cost = item.get(
        "cost", item.get("evaluation_cost", item.get("simulation_cost", default_cost))
    )
    try:
        eig_value = float(eig)
        cost = float(raw_cost)
    except TypeError, ValueError:
        eig_value, cost = 0.0, default_cost
    if not math.isfinite(eig_value):
        eig_value = 0.0
    if not math.isfinite(cost) or cost <= 0.0:
        cost = default_cost
    return eig_value / cost


def select_cost_aware_candidates(
    candidates: list[dict[str, Any]],
    *,
    limit: int | None = None,
    existing_expressions: list[str] | None = None,
    regime: str | None = None,
    catalog: BrainCatalog | None = None,
) -> list[dict[str, Any]]:
    """Select candidates deterministically using EIG/cost and diversity.

    Explicit regime metadata is a scope filter when both sides provide it.
    Missing regime labels remain eligible and receive no fabricated label.
    """
    pool = list(candidates)
    if regime is not None:

        def in_regime_scope(item: dict[str, Any]) -> bool:
            label = item.get("regime", item.get("regime_scope"))
            return label is None or str(label) == str(regime)

        pool = [x for x in pool if in_regime_scope(x)]
    refs = list(existing_expressions or [])
    # Structural duplicates are removed before any expensive downstream evaluation.
    if refs:
        pool = [
            item
            for item in pool
            if calculate_hierarchical_similarity(
                str(item.get("expression", "")), refs, catalog=catalog
            )
            < 0.80
        ]
    selected: list[dict[str, Any]] = []
    remaining = list(enumerate(pool))
    while remaining and (limit is None or len(selected) < limit):

        def key(
            pair: tuple[int, dict[str, Any]],
        ) -> tuple[float, float, float, str, int]:
            index, item = pair
            expr = str(item.get("expression", ""))
            novelty = (
                1.0
                - calculate_hierarchical_similarity(
                    expr,
                    refs + [str(x.get("expression", "")) for x in selected],
                    catalog=catalog,
                )
                if refs or selected
                else 1.0
            )
            portfolio_distance = max(0.0, min(1.0, novelty))
            uncertainty = float(
                item.get("uncertainty", item.get("uncertainty_score", 0.0)) or 0.0
            )
            return (
                score_expected_information_gain_per_cost(item)
                + 0.20 * portfolio_distance
                + 0.05 * uncertainty,
                portfolio_distance,
                uncertainty,
                str(item.get("candidate_id", expr)),
                -index,
            )

        chosen_index, chosen = max(remaining, key=key)
        selected.append(chosen)
        remaining = [(i, x) for i, x in remaining if i != chosen_index]
    return selected
