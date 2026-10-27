"""Manager discovery: _OpportunityDiscovery, enforce_non_price_field_quota."""

from __future__ import annotations

import logging
import math
import re
import uuid
from collections.abc import Collection, Sequence
from typing import TYPE_CHECKING, Any

from brain_research.domain.manager import (
    FactorCartography,
    ResearchOpportunity,
)
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.portfolio_fit import PortfolioAssessment

if TYPE_CHECKING:
    from brain_research.application.manager import ResearchOpportunityEngine

logger = logging.getLogger(__name__)


class _OpportunityDiscovery:
    """Method-object form of `ResearchOpportunityEngine.discover_and_rank`: locals become attributes, phases become methods."""

    def __init__(self, owner: "ResearchOpportunityEngine") -> None:
        self.owner = owner

    def _read_category_stats(self) -> None:
        """Read experiment, failure and portfolio statistics for the category."""
        self.exp_count = self.cartography.get_experiment_count(self.cat)
        self.failure_rate = self.cartography.get_failure_rate(self.cat)
        self.rejection_patterns = self.cartography.category_failure_patterns.get(
            self.cat, []
        )
        self.portfolio_count = self.cartography.get_effective_portfolio_count(self.cat)

        # Select datasets for this category
        self.cat_datasets = [d for d in self.datasets if d.category == self.cat]
        if not self.cat_datasets:
            self.cat_datasets = list(self.datasets)

    def _select_candidate_fields(self) -> bool | None:
        """Select candidate fields for the category; skip it when none exist."""
        self.cand_fields: list[str] = []
        self.matched_descriptors: list[Any] = []

        if self.catalog is not None and self.avail_fields:
            self.cat_norms = {self.cat.lower()}
            for self.f_obj in self.field_objs:
                self.f_name = getattr(self.f_obj, "name", None) or (
                    self.f_obj.get("name") if isinstance(self.f_obj, dict) else None
                )
                if not self.f_name:
                    continue
                self.f_cat_raw = (
                    getattr(self.f_obj, "category", None)
                    or (
                        self.f_obj.get("category")
                        if isinstance(self.f_obj, dict)
                        else None
                    )
                    or ""
                )
                self.f_cat = (
                    str(
                        self.f_cat_raw.value
                        if hasattr(self.f_cat_raw, "value")
                        else self.f_cat_raw
                    )
                    .lower()
                    .replace("-", "_")
                    .replace(" ", "_")
                )
                if any(tc in self.f_cat for tc in self.cat_norms) or not self.cat_norms:
                    if self.f_name not in self.cand_fields:
                        self.cand_fields.append(str(self.f_name))
                        self.matched_descriptors.append(self.f_obj)

            if self.cand_fields:
                self.cand_fields = [
                    f for f in self.cand_fields if f in self.avail_fields
                ]

        if not self.cand_fields and self.avail_fields:
            self.cand_fields = sorted(self.avail_fields)[:20]

        if not self.cand_fields:
            self.cand_fields = [d.dataset_id for d in self.cat_datasets[:2]]

        if not self.cand_fields:
            return False
        return None

    def _compute_penalties(self) -> None:
        """Penalize categories with failure history or portfolio satiation."""
        self.failure_penalty = 0.0
        if self.exp_count > 0:
            self.failure_penalty = min(1.0, self.failure_rate * 0.50)
            if self.exp_count >= 3 and self.failure_rate >= 0.80:
                self.failure_penalty = min(
                    1.0, self.failure_penalty + 0.35 + 0.10 * (self.exp_count - 3)
                )
            if "HIGH_TURNOVER" in self.rejection_patterns and self.exp_count >= 2:
                self.failure_penalty = min(1.0, self.failure_penalty + 0.15)

        # Satiation Penalty: Prevent over-concentration
        self.satiation_penalty = 0.0
        if self.portfolio_count > 0:
            self.satiation_penalty = min(0.70, self.portfolio_count * 0.35)

    def _compute_orthogonality(self) -> None:
        """Discount categories already represented in the portfolio."""
        self.portfolio_orthogonality = 1.0
        if self.portfolio is not None:
            self.existing_expressions = [
                a.expression.lower()
                for a in getattr(self.portfolio, "portfolio_alphas", [])
            ]
            self.cat_fields = [f.lower() for f in self.cand_fields]
            self.cat_represented = any(
                any(tf in expr for tf in self.cat_fields)
                for expr in self.existing_expressions
            )
            if self.cat_represented or self.portfolio_count > 0:
                self.sat_factor = max(1, self.portfolio_count)
                self.portfolio_orthogonality = max(0.20, 1.0 - 0.35 * self.sat_factor)

    def _score_opportunity(self) -> None:
        """Combine value, information gain, exploration bonus and penalties."""
        self.expected_value = 0.70
        if self.exp_count > 0 and self.failure_rate < 0.50:
            self.expected_value = 0.90
        elif self.failure_penalty > 0.40:
            self.expected_value = max(0.10, 0.40 - 0.20 * self.failure_penalty)

        self.expected_info_gain = (
            0.95 if self.exp_count == 0 else max(0.10, 0.70 - 0.15 * self.exp_count)
        )

        # UCB Exploration Term: sqrt(ln(N+2) / (n_i + 1))
        self.log_n = math.log(max(2, self.total_exps + 2))
        self.ucb_term = (0.35 if self.exp_count == 0 else 0.25) * math.sqrt(
            self.log_n / (self.exp_count + 1)
        )

        # Dataset Novelty Bonus: boost under-explored datasets (up to +0.10)
        self.dataset_novelty_bonus = 0.0
        if self.cat_datasets:
            self.avg_alpha_count = sum(d.alpha_count for d in self.cat_datasets) / len(
                self.cat_datasets
            )
            self.novelty_score = self.owner._sampler.compute_novelty_score(
                self.cat, alpha_count=int(self.avg_alpha_count)
            )
            self.dataset_novelty_bonus = self.novelty_score * 0.10

        # Multi-criteria score with dataset novelty
        self.raw_score = (
            (0.30 * self.expected_value)
            + (0.25 * self.expected_info_gain)
            + (0.20 * self.portfolio_orthogonality)
            + self.ucb_term
            + self.dataset_novelty_bonus
            - (0.40 * self.failure_penalty)
            - (0.35 * self.satiation_penalty)
        )
        self.final_score = round(max(0.01, min(1.0, self.raw_score)), 3)

    def _suggest_operators(self) -> None:
        """Collect recommended operators from the matched field descriptors."""
        self.sugg_ops: list[str] = []
        if self.catalog is not None:
            for self.f_desc in self.matched_descriptors:
                self.rec_ops = (
                    getattr(self.f_desc, "recommended_operators", None)
                    or (
                        self.f_desc.get("recommended_operators")
                        if isinstance(self.f_desc, dict)
                        else None
                    )
                    or []
                )
                for self.op in self.rec_ops:
                    if (
                        not self.avail_ops or self.op in self.avail_ops
                    ) and self.op not in self.sugg_ops:
                        self.sugg_ops.append(self.op)

    def _describe_opportunity(self) -> None:
        """Name the opportunity and write its economic rationale."""
        self.primary_dataset = self.cat_datasets[0] if self.cat_datasets else None
        self.aux_dataset = self.cat_datasets[1] if len(self.cat_datasets) > 1 else None

        if self.primary_dataset:
            self.title = (
                f"{self.primary_dataset.name} + {self.aux_dataset.name} Signal"
                if self.aux_dataset
                else f"{self.primary_dataset.name} Signal"
            )
            self.economic_rationale = (
                self.owner._sampler.get_dataset_capabilities_brief(self.primary_dataset)
            )
            if self.aux_dataset:
                self.economic_rationale += (
                    " | "
                    + self.owner._sampler.get_dataset_capabilities_brief(
                        self.aux_dataset
                    )
                )
        else:
            self.title = f"{self.cat.upper()} Research Opportunity"
            self.economic_rationale = (
                f"Cross-sectional factor research in {self.cat} domain."
            )

    def _price_volume_field_names(self) -> set[str]:
        """Catalog fields in the Price/Volume category (never a hardcoded name list)."""
        if self.catalog is None:
            return set()
        return {
            str(getattr(f, "name", "")).lower()
            for f in getattr(self.catalog, "fields", [])
            if re.sub(r"[\s-]+", "_", str(getattr(f, "category", "")).strip().lower())
            == "price_volume"
        }

    def _append_opportunity(self) -> None:
        """Append the scored opportunity."""
        self.target_cats = list(dict.fromkeys(d.category for d in self.cat_datasets))
        # target_keywords: dataset IDs as allocation routing tokens
        self.target_dataset_ids = [d.dataset_id for d in self.cat_datasets[:3]]

        self.opp_id = f"opp-{self.cat.lower()[:8]}-{uuid.uuid4().hex[:6]}"
        self.balanced_fields = (
            enforce_non_price_field_quota(
                self.cand_fields, self._price_volume_field_names(), min_ratio=0.50
            )
            if self.cand_fields
            else self.cand_fields
        )
        self.opportunities.append(
            ResearchOpportunity(
                opportunity_id=self.opp_id,
                category=self.cat,
                title=self.title[:512],
                economic_rationale=self.economic_rationale[:2048],
                candidate_fields=self.balanced_fields,
                target_categories=self.target_cats,
                target_keywords=self.target_dataset_ids,
                target_datasets=self.target_dataset_ids,
                dataset_capabilities_brief=self.economic_rationale[:2048],
                suggested_operators=self.sugg_ops,
                expected_value=round(self.expected_value, 2),
                expected_information_gain=round(self.expected_info_gain, 2),
                portfolio_orthogonality=round(self.portfolio_orthogonality, 2),
                failure_penalty=round(self.failure_penalty, 2),
                satiation_penalty=round(self.satiation_penalty, 2),
                score=self.final_score,
                status="OPEN",
            )
        )

    def _score_category(self) -> bool:
        """Run one loop iteration; True stops the loop (former ``break``)."""
        self._read_category_stats()

        # Derive candidate fields from catalog filtered by category-relevant fields
        early = self._select_candidate_fields()
        if early is not None:
            return early

        # --- UCB1 + Novelty Scoring ---

        # Failure Penalty: Penalize repeated structural failures
        self._compute_penalties()

        # Portfolio Orthogonality: Favor unrepresented categories
        self._compute_orthogonality()

        # Expected Value & Information Gain
        self._score_opportunity()

        # Collect suggested operators from catalog (evidence-based, never hardcoded)
        self._suggest_operators()

        # Generate title and rationale dynamically from dataset metadata
        self._describe_opportunity()

        # target_categories from actual dataset categories (not hardcoded)
        self._append_opportunity()
        return False

    def run(
        self,
        *,
        cartography: FactorCartography,
        memory: ResearchMemory | None = None,
        portfolio: PortfolioAssessment | None = None,
        catalog: Any | None = None,
    ) -> list[ResearchOpportunity]:
        self.cartography = cartography
        self.memory = memory
        self.portfolio = portfolio
        self.catalog = catalog
        self.opportunities: list[ResearchOpportunity] = []
        self.total_exps = sum(self.cartography.category_experiment_counts.values())

        # Load available catalog fields for candidate_fields resolution
        self.avail_fields: set[str] = set()
        self.avail_ops: set[str] = set()
        self.field_objs: list[Any] = []

        if self.catalog is not None:
            self.raw_field_names: Any = getattr(self.catalog, "field_names", None)
            if callable(self.raw_field_names):
                self.avail_fields = set(self.raw_field_names())
            elif isinstance(self.raw_field_names, (set, list, tuple, frozenset)):
                self.avail_fields = set(self.raw_field_names)
            elif self.raw_field_names is not None:
                try:
                    self.avail_fields = set(self.raw_field_names)
                except TypeError:
                    pass

            self.catalog_fields = getattr(self.catalog, "fields", None)
            if callable(self.catalog_fields):
                self.catalog_fields = self.catalog_fields()
            if self.catalog_fields:
                if isinstance(self.catalog_fields, dict):
                    self.field_objs = list(self.catalog_fields.values())
                elif isinstance(self.catalog_fields, (list, tuple, set)):
                    self.field_objs = list(self.catalog_fields)
                for f in self.field_objs:
                    self.name = getattr(f, "name", None) or (
                        f.get("name") if isinstance(f, dict) else None
                    )
                    if self.name:
                        self.avail_fields.add(str(self.name))

            self.raw_ops: Any = getattr(self.catalog, "operator_map", {})
            if callable(self.raw_ops):
                self.raw_ops = self.raw_ops()
            self.avail_ops = set(
                self.raw_ops.keys() if isinstance(self.raw_ops, dict) else self.raw_ops
            )

            if not self.avail_fields:
                return []

        # Load all available datasets from datasets.json
        self.datasets = self.owner._sampler.load_datasets()
        if not self.datasets:
            logger.warning(
                "ResearchOpportunityEngine: no datasets loaded from datasets.json; "
                "returning empty opportunities list."
            )
            return []

        # ADR-201: Discover opportunities directly from actual dataset categories.
        # ADR-215: Discover opportunities directly from actual dataset categories
        self.dataset_categories = sorted(list({d.category for d in self.datasets}))

        for self.cat in self.dataset_categories:
            if self._score_category():
                break

        self.opportunities.sort(key=lambda o: o.score, reverse=True)
        return self.opportunities


def enforce_non_price_field_quota(
    fields: Sequence[Any],
    price_volume_fields: Collection[str],
    sample_size: int | None = None,
    min_ratio: float = 0.50,
) -> list[Any]:
    """Enforce that at least min_ratio (default 50%) of selected fields are outside Price/Volume.

    Accepts fields as strings or objects with a 'name' or 'id' attribute.
    """

    def _field_name(f: Any) -> str:
        if isinstance(f, str):
            return f
        if hasattr(f, "name") and isinstance(f.name, str):
            return f.name
        if hasattr(f, "id") and isinstance(f.id, str):
            return f.id
        if isinstance(f, dict):
            return str(f.get("name") or f.get("id") or "")
        return str(f)

    price_fields = []
    non_price_fields = []

    for f in fields:
        fname = _field_name(f).lower().strip()
        if fname in price_volume_fields:
            price_fields.append(f)
        else:
            non_price_fields.append(f)

    target_size = sample_size if sample_size is not None else len(fields)
    min_non_price = math.ceil(target_size * min_ratio)

    chosen_non_price = (
        non_price_fields[:min_non_price]
        if len(non_price_fields) >= min_non_price
        else non_price_fields
    )
    if (
        sample_size is None
        and len(non_price_fields) < min_non_price
        and chosen_non_price
    ):
        max_allowed_price = math.floor(
            len(chosen_non_price) * (1.0 - min_ratio) / min_ratio
        )
        chosen_price = price_fields[:max_allowed_price]
    else:
        remaining_needed = target_size - len(chosen_non_price)
        chosen_price = price_fields[:remaining_needed]

    result = list(chosen_non_price) + list(chosen_price)

    if len(result) < target_size:
        leftover_non_price = non_price_fields[len(chosen_non_price) :]
        result.extend(leftover_non_price[: target_size - len(result)])

    return result
