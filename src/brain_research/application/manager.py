"""Autonomous Research Manager application service.

Decides WHERE to allocate research budget across hypotheses and branches,
enforcing hard budget gates, factor cartography, and multi-criteria opportunities.
"""

from __future__ import annotations

import logging
import math
import uuid
from collections.abc import Sequence
from typing import Any

from brain_research.domain.manager import (
    FactorCartography,
    HypothesisScoreCard,
    ResearchAction,
    ResearchAllocation,
    ResearchBudget,
    ResearchOpportunity,
)
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    Experiment,
    HypothesisStatus,
    ResearchFinding,
    ResearchGoal,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
from brain_research.domain.portfolio_fit import PortfolioAssessment
from brain_research.domain.robustness import RobustnessReport, RobustnessStatus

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

    def _append_opportunity(self) -> None:
        """Append the scored opportunity."""
        self.target_cats = list(dict.fromkeys(d.category for d in self.cat_datasets))
        # target_keywords: dataset IDs as allocation routing tokens
        self.target_dataset_ids = [d.dataset_id for d in self.cat_datasets[:3]]

        self.opp_id = f"opp-{self.cat.lower()[:8]}-{uuid.uuid4().hex[:6]}"
        self.balanced_fields = (
            enforce_non_price_field_quota(self.cand_fields, min_ratio=0.50)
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


class ResearchOpportunityEngine:
    """Discovers, scores, and ranks quantitative research opportunities.

    Replaces the former static dictionary approach
    with a dataset-driven, novelty-weighted sampling strategy.

    Key design:
    - Reads live dataset metadata from data/datasets/datasets.json
    - Uses DatasetReservoirSampler to produce orthogonal (primary, auxiliary) pairs
    - UCB1 + Novelty Score drives exploration of under-explored datasets
    - No hardcoded titles, rationales, or target_keywords
    """

    def __init__(self, datasets_path: str = "data/datasets/datasets.json") -> None:
        from brain_research.application.dataset_sampler import DatasetReservoirSampler

        self._sampler = DatasetReservoirSampler(datasets_path=datasets_path)

    def discover_and_rank(
        self,
        *,
        cartography: FactorCartography,
        memory: ResearchMemory | None = None,
        portfolio: PortfolioAssessment | None = None,
        catalog: Any | None = None,
    ) -> list[ResearchOpportunity]:
        """Score dataset pairs and return ranked ResearchOpportunity list.

        Strategy:
        1. Load available datasets from datasets.json via DatasetReservoirSampler.
        2. Score each dataset by Novelty Score + UCB1 exploration per category.
        3. Generate ResearchOpportunity instances from dataset metadata (no templates).
        4. Return sorted by composite score (descending).
        """
        return _OpportunityDiscovery(self).run(
            cartography=cartography, memory=memory, portfolio=portfolio, catalog=catalog
        )


class _AllocationRun:
    """Method-object form of `ResearchManager.allocate`: locals become attributes, phases become methods."""

    def __init__(self, owner: "ResearchManager") -> None:
        self.owner = owner

    def _hard_budget_gate(self) -> ResearchAllocation | None:
        """Stop allocating when the total budget or experiment cap is exhausted."""
        if (
            not self.owner.budget.can_allocate_experiment(1.0)
            or self.owner.budget.is_exhausted
        ):
            return ResearchAllocation(
                allocation_id=self.alloc_id,
                action=ResearchAction.TERMINATE,
                objective="Terminate research run: total experiment budget exhausted.",
                rationale=(
                    f"Total experiments consumed ({self.owner.budget.experiments_consumed}) "
                    f"reached hard ceiling ({self.owner.budget.max_total_experiments})."
                ),
                priority=10,
                expected_value=0.0,
                expected_information_gain=0.0,
                estimated_cost=0.0,
            )
        return None

    def _identify_passing_candidate(self) -> None:
        """Identify the passing candidate and whether it is a ghost entry."""
        self.cand_id = (
            self.latest_exp.candidate.candidate_id
            if self.latest_exp.candidate
            else None
        )
        self.cand_expr = (
            self.latest_exp.expression if self.latest_exp.candidate else None
        )
        # Ghost Candidate Guard: Skip robustness for pending/ghost candidates.
        # When a new iteration starts, the candidate expression may be
        # "PENDING_GENERATION" or start with "PENDING_" — these are ghost
        # candidates that were never truly generated. Triggering robustness on
        # them causes the Ghost Robustness Loop (infinite RUN_ROBUSTNESS cycles).
        self._is_ghost_candidate = (
            not self.cand_id
            or not self.cand_expr
            or self.cand_expr == "PENDING_GENERATION"
            or (
                isinstance(self.cand_expr, str)
                and self.cand_expr.startswith("PENDING_")
            )
        )

    def _allocate_robustness_step(self) -> ResearchAllocation | None:
        """Allocate a robustness test for an untested passing candidate."""
        if not self._is_ghost_candidate:
            # Check Robustness: only allocate if this specific candidate was not yet tested
            # and has not already yielded FRAGILE or FAILED (preventing Ghost Robustness Loop)
            self.is_same_candidate = (
                self.latest_robustness is not None
                and getattr(self.latest_robustness, "candidate_id", None)
                == self.cand_id
            )
            self.rob_status = (
                getattr(self.latest_robustness, "status", None)
                if self.is_same_candidate
                else None
            )
            # ADR-193: Check if this candidate was already tested in experiments history or memory
            self.already_tested_in_history = bool(
                self.cand_id
                and any(
                    (getattr(e, "experiment_id", "") or "").startswith(
                        f"rob-{self.cand_id}"
                    )
                    or (
                        getattr(e, "candidate", None)
                        and getattr(e.candidate, "candidate_id", "").startswith(
                            f"rob-{self.cand_id}"
                        )
                    )
                    or (
                        isinstance(getattr(e, "experiment_config", None), dict)
                        and getattr(e, "experiment_config", {}).get("variant_type")
                        == "robustness"
                        and self.cand_id in (getattr(e, "experiment_id", "") or "")
                    )
                    for e in (
                        list(self.experiments or [])
                        + list(getattr(self.owner.memory, "experiments", []) or [])
                    )
                )
            )
            if (
                not self.already_tested_in_history
                and (
                    self.latest_robustness is None
                    or not self.is_same_candidate
                    or self.rob_status == RobustnessStatus.NOT_TESTED
                )
                and self.rob_status
                not in (
                    RobustnessStatus.ROBUST,
                    RobustnessStatus.FRAGILE,
                    RobustnessStatus.INCONCLUSIVE,
                    RobustnessStatus.INCOMPLETE_EVIDENCE,
                )
            ):
                return ResearchAllocation(
                    allocation_id=self.alloc_id,
                    action=ResearchAction.RUN_ROBUSTNESS,
                    selected_hypothesis_id=self.latest_exp.hypothesis_id,
                    selected_branch_id=self.latest_exp.experiment_id,
                    candidate_id=self.latest_exp.candidate.candidate_id,
                    objective=(
                        "Conduct multi-configuration decay and neutralization "
                        f"robustness evaluation for '{self.latest_exp.expression}'"
                    ),
                    rationale=(
                        "Alpha passed base evaluation; multi-evidence "
                        "robustness required before promotion."
                    ),
                    priority=9,
                    expected_value=0.90,
                    expected_information_gain=0.85,
                    estimated_cost=1.0,
                )
        return None

    def _allocate_portfolio_step(self) -> ResearchAllocation | None:
        """Allocate portfolio testing or promotion after robustness."""
        if (
            not self._is_ghost_candidate
            and self.latest_robustness is not None
            and self.latest_robustness.status == RobustnessStatus.ROBUST
        ):
            if self.latest_portfolio is None:
                return ResearchAllocation(
                    allocation_id=self.alloc_id,
                    action=ResearchAction.RUN_PORTFOLIO_TEST,
                    selected_hypothesis_id=self.latest_exp.hypothesis_id,
                    selected_branch_id=self.latest_exp.experiment_id,
                    candidate_id=self.latest_exp.candidate.candidate_id,
                    objective=(
                        "Evaluate structural novelty and portfolio fit "
                        f"for robust alpha '{self.latest_exp.expression}'"
                    ),
                    rationale=(
                        "Robustness test passed; verifying portfolio "
                        "novelty before final promotion."
                    ),
                    priority=9,
                    expected_value=0.92,
                    expected_information_gain=0.80,
                    estimated_cost=1.0,
                )
            if self.latest_portfolio.is_structurally_novel:
                return ResearchAllocation(
                    allocation_id=self.alloc_id,
                    action=ResearchAction.PROMOTE_ALPHA,
                    selected_hypothesis_id=self.latest_exp.hypothesis_id,
                    selected_branch_id=self.latest_exp.experiment_id,
                    candidate_id=self.latest_exp.candidate.candidate_id,
                    objective=(
                        f"Promote certified alpha '{self.latest_exp.expression}' "
                        "to submission preflight"
                    ),
                    rationale=(
                        "All quality, robustness, and portfolio novelty "
                        "gates successfully validated."
                    ),
                    priority=10,
                    expected_value=0.98,
                    expected_information_gain=0.10,
                    estimated_cost=0.0,
                )
        return None

    def _allocate_from_latest_experiment(self) -> ResearchAllocation | None:
        """Allocate the next step from the latest experiment's outcome."""
        if self.experiments:
            self.latest_exp = self.experiments[-1]
            if self.latest_exp.evaluation and self.latest_exp.evaluation.passed:
                self._identify_passing_candidate()
                early = self._allocate_robustness_step()
                if early is not None:
                    return early

                # Check Portfolio fit (only for non-ghost candidates)
                early = self._allocate_portfolio_step()
                if early is not None:
                    return early
        return None

    def _rank_hypotheses(self) -> None:
        """Rank hypotheses and detect whether a fresh packet should be explored."""
        # 3. Evaluate and rank existing hypotheses
        # If a fresh packet is provided (e.g. from research_agent during NEW_HYPOTHESIS),
        # prioritize exploring the new packet over continuing old existing hypotheses.
        # [POLICY:HYPOTHESIS_LIFECYCLE] When Strategist requests NEW_HYPOTHESIS, do not continue old hypotheses
        self.is_new_hypothesis_decision = (
            str(
                getattr(self.research_decision, "value", self.research_decision) or ""
            ).upper()
            == "NEW_HYPOTHESIS"
        )
        self.is_fresh_packet_exploration = self.is_new_hypothesis_decision
        if (
            not self.is_fresh_packet_exploration
            and self.packet is not None
            and getattr(self.packet, "packet_id", None)
        ):
            self.known_packet_ids = {
                getattr(h, "packet_id", None)
                for h in self.hypotheses
                if getattr(h, "packet_id", None)
            }
            if self.packet.packet_id not in self.known_packet_ids:
                self.is_fresh_packet_exploration = True

        self.per_hyp_limit = self.goal.max_experiments_per_hypothesis
        self.scorecards = self.owner.evaluate_hypotheses(
            self.hypotheses, self.experiments, self.per_hyp_limit
        )

        self.actionable_cards = (
            [c for c in self.scorecards if not c.is_exhausted and not c.is_abandoned]
            if not self.is_fresh_packet_exploration
            else []
        )

        # 4. If no active hypothesis remains, discover and explore new opportunity
        self.active_hyp_count = len(
            [
                h
                for h in self.hypotheses
                if getattr(h, "status", None)
                in (HypothesisStatus.ACTIVE, HypothesisStatus.PROPOSED)
            ]
        )

    def _rank_opportunities(self) -> None:
        """Rank discoverable opportunities and honour the preferred category."""
        self.ranked_opps = self.owner.opportunity_engine.discover_and_rank(
            cartography=self.owner.memory.cartography,
            memory=self.owner.memory,
            portfolio=self.latest_portfolio,
            catalog=self.catalog,
        )
        self.target_pref = (
            self.preferred_category
            or (getattr(self.packet, "category", None) if self.packet else None)
            or self.topic
        )
        if self.target_pref:
            self.preferred_key = str(self.target_pref).strip().upper()
            self.matched_opps = [
                opportunity
                for opportunity in self.ranked_opps
                if getattr(opportunity, "category", "").upper() == self.preferred_key
            ]
            if self.matched_opps:
                self.ranked_opps = self.matched_opps
            elif self.is_fresh_packet_exploration and self.packet is not None:
                self.packet_title = (
                    getattr(self.packet, "title", None)
                    or getattr(self.packet, "hypothesis", None)
                    or "Research packet allocation"
                )
                self.pref_cat = self.target_pref
                self.ranked_opps = [
                    ResearchOpportunity(
                        category=str(self.pref_cat),
                        title=str(self.packet_title)[:512],
                        economic_rationale=(
                            getattr(self.packet, "mechanism", None)
                            or getattr(self.packet, "hypothesis", None)
                            or "Packet-derived research hypothesis."
                        ),
                        target_categories=list(
                            getattr(self.packet, "target_categories", [])
                        ),
                        target_keywords=list(
                            getattr(self.packet, "target_field_keywords", [])
                        ),
                        expected_value=0.5,
                        expected_information_gain=0.5,
                        score=0.5,
                    )
                ]
        elif not self.preferred_category and not self.topic and self.hypotheses:
            # Category saturation penalty - actively diversify across recent categories
            self.recent_categories = {
                str(
                    getattr(h, "target_categories", [""])[0]
                    if getattr(h, "target_categories", None)
                    else ""
                )
                .strip()
                .upper()
                for h in self.hypotheses[-2:]
                if getattr(h, "target_categories", None)
            }
            if self.recent_categories:
                self.unrepresented = [
                    o
                    for o in self.ranked_opps
                    if str(getattr(o, "category", "")).upper()
                    not in self.recent_categories
                ]
                if self.unrepresented:
                    self.ranked_opps = self.unrepresented

    def _summarize_top_opportunity(self) -> None:
        """Summarize the top-ranked opportunity for the allocation."""
        self.top_opp = self.ranked_opps[0] if self.ranked_opps else None
        self.top_opp_id = self.top_opp.opportunity_id if self.top_opp else None
        self.top_category = (
            getattr(self.top_opp, "category", None)
            or (
                getattr(self.top_opp, "target_categories", [None])[0]
                if getattr(self.top_opp, "target_categories", None)
                else None
            )
            or "general"
        )
        self.opp_title = self.top_opp.title if self.top_opp else "Autonomous Discovery"
        self.exp_val = self.top_opp.expected_value if self.top_opp else 0.75
        self.info_gain = (
            self.top_opp.expected_information_gain if self.top_opp else 0.90
        )
        self.score_val = self.top_opp.score if self.top_opp else 0.80

        self.opp_metadata: dict[str, Any] = (
            self.top_opp.model_dump(mode="json") if self.top_opp else {}
        )

    def _apply_packet_metadata(self) -> None:
        """Merge the research packet's identity and categories into the metadata."""
        if self.packet is not None:
            self.pkt_title = getattr(self.packet, "title", None) or getattr(
                self.packet, "hypothesis", None
            )
            if self.pkt_title:
                self.opp_title = str(self.pkt_title)[:80]
            if getattr(self.packet, "packet_id", None):
                self.opp_metadata["packet_id"] = self.packet.packet_id
            if getattr(self.packet, "title", None):
                self.opp_metadata["title"] = self.packet.title
            if getattr(self.packet, "hypothesis", None):
                self.opp_metadata["hypothesis"] = self.packet.hypothesis

            # ADR-130 / ADR-137 / ADR-173: Dynamic Opportunity Enrichment
            self.pkt_cats = getattr(self.packet, "target_categories", None)
            self.pkt_kws = getattr(self.packet, "target_field_keywords", None)
            self.pkt_category_explicit = bool(getattr(self.packet, "category", None))
            if self.top_opp is not None:
                self.opp_updates: dict[str, Any] = {}
                # Always preserve dataset allocation tokens from top_opp
                if self.top_opp.target_datasets:
                    self.opp_updates["target_datasets"] = list(
                        self.top_opp.target_datasets
                    )
                if self.top_opp.dataset_capabilities_brief:
                    self.opp_updates["dataset_capabilities_brief"] = (
                        self.top_opp.dataset_capabilities_brief
                    )
                if self.pkt_cats:
                    self.combined_cats = (
                        list(dict.fromkeys(list(self.pkt_cats)))
                        if self.pkt_category_explicit
                        else list(
                            dict.fromkeys(
                                list(self.pkt_cats)
                                + list(self.top_opp.target_categories)
                            )
                        )
                    )
                    self.opp_updates["target_categories"] = self.combined_cats
                if self.pkt_kws:
                    self.combined_kws = (
                        list(dict.fromkeys(list(self.pkt_kws)))
                        if self.pkt_category_explicit
                        else list(
                            dict.fromkeys(
                                list(self.pkt_kws) + list(self.top_opp.target_keywords)
                            )
                        )
                    )
                    self.opp_updates["target_keywords"] = self.combined_kws
                if self.opp_updates:
                    self.top_opp = self.top_opp.model_copy(update=self.opp_updates)
                    self.opp_metadata.update(self.opp_updates)

    def _allocate_new_hypothesis(self) -> ResearchAllocation:
        """Allocate exploration of a new hypothesis for the selected category."""
        self.selected_cat = self.target_pref or (
            self.top_category if self.top_category != "general" else None
        )
        return ResearchAllocation(
            allocation_id=self.alloc_id,
            action=ResearchAction.EXPLORE_NEW_HYPOTHESIS,
            selected_opportunity_id=self.top_opp_id,
            category=self.selected_cat,
            objective=f"Explore fresh research opportunity in {self.opp_title}",
            rationale=(
                f"Selected opportunity '{self.opp_title}' (score: "
                f"{self.score_val:.2f}) from dynamic discovery."
            ),
            priority=7,
            expected_value=self.exp_val,
            expected_information_gain=self.info_gain,
            estimated_cost=1.0,
            metadata=self.opp_metadata,
        )

    def _allocate_without_actionable_cards(self) -> ResearchAllocation | None:
        """Allocate when no existing hypothesis is actionable."""
        if not self.actionable_cards:
            if self.is_fresh_packet_exploration or (
                self.owner.budget.can_create_hypothesis()
                and self.active_hyp_count < self.goal.max_hypotheses
            ):
                self._rank_opportunities()

                self._summarize_top_opportunity()
                self._apply_packet_metadata()

                return self._allocate_new_hypothesis()

            return ResearchAllocation(
                allocation_id=self.alloc_id,
                action=ResearchAction.TERMINATE,
                objective=(
                    "Terminate research: no viable active hypotheses "
                    "or remaining hypothesis capacity."
                ),
                rationale="All tested research directions reached failure limit.",
                priority=10,
                expected_value=0.0,
                expected_information_gain=0.0,
                estimated_cost=0.0,
            )
        return None

    def _allocate_best_card(self) -> ResearchAllocation:
        """Allocate on the best-ranked actionable hypothesis."""
        self.best_card = self.actionable_cards[0]
        self.selected_hyp = next(
            h
            for h in self.hypotheses
            if h.hypothesis_id == self.best_card.hypothesis_id
        )
        self.hyp_exps = [
            e
            for e in self.experiments
            if e.hypothesis_id == self.best_card.hypothesis_id
        ]

        # 5. If best hypothesis has promising leaf branch, deepen it
        if self.best_card.is_promising and self.hyp_exps:
            self.best_leaf = max(
                self.hyp_exps,
                key=lambda e: (
                    e.metrics.get("sharpe", 0.0)
                    - 0.5
                    * (
                        1.0
                        if e.metrics.get("turnover", 0.0)
                        > resolve_policy_thresholds().max_turnover
                        else 0.0
                    )
                ),
            )
            return ResearchAllocation(
                allocation_id=self.alloc_id,
                action=ResearchAction.DEEPEN_PROMISING_BRANCH,
                selected_hypothesis_id=self.selected_hyp.hypothesis_id,
                selected_branch_id=self.best_leaf.experiment_id,
                candidate_id=self.best_leaf.candidate.candidate_id,
                objective=(
                    f"Deepen promising branch for '{self.selected_hyp.statement[:45]}' "
                    f"from parent experiment '{self.best_leaf.expression}'"
                ),
                rationale=(
                    f"Observed peak Sharpe {self.best_card.best_sharpe:.2f} shows signal. "
                    "Refining expression parameters and structure."
                ),
                priority=8,
                expected_value=0.85,
                expected_information_gain=0.75,
                estimated_cost=1.0,
            )

        # 6. If best hypothesis is fresh (0 experiments) or active
        return ResearchAllocation(
            allocation_id=self.alloc_id,
            action=ResearchAction.CONTINUE,
            selected_hypothesis_id=self.selected_hyp.hypothesis_id,
            selected_branch_id=self.hyp_exps[-1].experiment_id
            if self.hyp_exps
            else None,
            objective=(
                f"Execute next experiment for hypothesis: "
                f"'{self.selected_hyp.statement[:60]}'"
            ),
            rationale=(
                f"Hypothesis active with {self.best_card.experiments_count} experiments "
                f"and {self.best_card.remaining_hypothesis_budget} budget remaining."
            ),
            priority=7,
            expected_value=0.70,
            expected_information_gain=0.60,
            estimated_cost=1.0,
        )

    def run(
        self,
        *,
        goal: ResearchGoal,
        hypotheses: list[ResearchHypothesis],
        experiments: list[Experiment],
        findings: list[ResearchFinding] | None = None,
        latest_robustness: RobustnessReport | None = None,
        latest_portfolio: PortfolioAssessment | None = None,
        preferred_category: str | None = None,
        topic: str | None = None,
        packet: ResearchPacket | None = None,
        catalog: Any | None = None,
        research_decision: str | Any | None = None,
    ) -> ResearchAllocation:
        self.goal = goal
        self.hypotheses = hypotheses
        self.experiments = experiments
        self.findings = findings
        self.latest_robustness = latest_robustness
        self.latest_portfolio = latest_portfolio
        self.preferred_category = preferred_category
        self.topic = topic
        self.packet = packet
        self.catalog = catalog
        self.research_decision = research_decision
        self.alloc_id = f"alloc-{uuid.uuid4().hex[:8]}"

        # 1. HARD GATE: Total budget check
        early = self._hard_budget_gate()
        if early is not None:
            return early

        # 2. Check if candidate passed evaluation & needs Robustness/Portfolio/Promotion (ADR-166)
        early = self._allocate_from_latest_experiment()
        if early is not None:
            return early

        self._rank_hypotheses()
        early = self._allocate_without_actionable_cards()
        if early is not None:
            return early

        return self._allocate_best_card()


class ResearchManager:
    """Strategic coordinator of autonomous quantitative research.

    Responsible for evaluating competing hypotheses, tracking budgets,
    discovering opportunities, and deciding high-value research allocations.
    """

    def __init__(
        self,
        *,
        memory: ResearchMemory | None = None,
        budget: ResearchBudget | None = None,
        opportunity_engine: ResearchOpportunityEngine | None = None,
    ) -> None:
        self.memory = memory or ResearchMemory()
        self.budget = budget or ResearchBudget()
        self.opportunity_engine = opportunity_engine or ResearchOpportunityEngine()

    def evaluate_hypotheses(
        self,
        hypotheses: Sequence[ResearchHypothesis],
        experiments: Sequence[Experiment],
        per_hypothesis_limit: int = 4,
    ) -> list[HypothesisScoreCard]:
        """Score each hypothesis based on empirical evidence and remaining potential."""
        scorecards: list[HypothesisScoreCard] = []

        for hyp in hypotheses:
            hyp_exps = [e for e in experiments if e.hypothesis_id == hyp.hypothesis_id]
            exp_count = len(hyp_exps)
            passed_count = sum(
                1 for e in hyp_exps if e.evaluation and e.evaluation.passed
            )
            sharpes = [
                e.metrics.get("sharpe", 0.0) for e in hyp_exps if "sharpe" in e.metrics
            ]
            best_sharpe = max(sharpes) if sharpes else 0.0
            fitnesses = [
                e.metrics.get("fitness", 0.0)
                for e in hyp_exps
                if "fitness" in e.metrics
            ]
            best_fitness = max(fitnesses) if fitnesses else 0.0
            turnovers = [
                e.metrics.get("turnover", 0.0)
                for e in hyp_exps
                if "turnover" in e.metrics
            ]
            avg_turnover = sum(turnovers) / len(turnovers) if turnovers else 0.0

            all_failures: list[str] = []
            for e in hyp_exps:
                all_failures.extend(e.rejection_reasons)

            rem_budget = max(0, per_hypothesis_limit - exp_count)
            is_exhausted = rem_budget <= 0 and passed_count == 0
            is_abandoned = hyp.status == HypothesisStatus.ABANDONED
            limits = resolve_policy_thresholds()
            is_promising = (
                best_sharpe >= limits.promising_sharpe
                and avg_turnover <= limits.promising_turnover
            )

            # Multi-criteria scoring:
            score = 0.5
            if exp_count == 0:
                score = 0.80
            else:
                score += 0.35 * (best_sharpe / 2.0)
                score += 0.20 * (best_fitness / 2.0)
                if avg_turnover > resolve_policy_thresholds().max_turnover:
                    score -= 0.25
                score += 0.15 * (rem_budget / max(1, per_hypothesis_limit))
                score -= 0.08 * len(all_failures)

            if is_exhausted or is_abandoned:
                score = 0.05
            elif is_promising:
                score = min(1.0, score + 0.30)

            scorecards.append(
                HypothesisScoreCard(
                    hypothesis_id=hyp.hypothesis_id,
                    statement=hyp.statement,
                    experiments_count=exp_count,
                    passed_count=passed_count,
                    best_sharpe=round(best_sharpe, 3),
                    best_fitness=round(best_fitness, 3),
                    average_turnover=round(avg_turnover, 3),
                    failure_count=len(all_failures),
                    failure_patterns=list(set(all_failures)),
                    remaining_hypothesis_budget=rem_budget,
                    score=round(max(0.01, min(1.0, score)), 3),
                    is_exhausted=is_exhausted,
                    is_promising=is_promising,
                    is_abandoned=is_abandoned,
                )
            )

        scorecards.sort(key=lambda s: s.score, reverse=True)
        return scorecards

    def allocate(
        self,
        *,
        goal: ResearchGoal,
        hypotheses: list[ResearchHypothesis],
        experiments: list[Experiment],
        findings: list[ResearchFinding] | None = None,
        latest_robustness: RobustnessReport | None = None,
        latest_portfolio: PortfolioAssessment | None = None,
        preferred_category: str | None = None,
        topic: str | None = None,
        packet: ResearchPacket | None = None,
        catalog: Any | None = None,
        research_decision: str | Any | None = None,
    ) -> ResearchAllocation:
        """Determine next strategic allocation with deterministic hard gates."""
        return _AllocationRun(self).run(
            goal=goal,
            hypotheses=hypotheses,
            experiments=experiments,
            findings=findings,
            latest_robustness=latest_robustness,
            latest_portfolio=latest_portfolio,
            preferred_category=preferred_category,
            topic=topic,
            packet=packet,
            catalog=catalog,
            research_decision=research_decision,
        )


PRICE_VOLUME_FIELDS: set[str] = {
    "close",
    "open",
    "high",
    "low",
    "volume",
    "vwap",
    "returns",
    "adv20",
    "turnover",
    "volume_usd",
}


def enforce_non_price_field_quota(
    fields: Sequence[Any],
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
        if fname in PRICE_VOLUME_FIELDS:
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
