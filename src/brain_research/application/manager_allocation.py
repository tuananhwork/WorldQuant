"""Manager allocation helpers split from manager."""

from __future__ import annotations

import logging
import uuid
from typing import TYPE_CHECKING, Any

from brain_research.domain.manager import (
    ResearchAction,
    ResearchAllocation,
    ResearchOpportunity,
)
from brain_research.domain.models import Experiment
from brain_research.domain.models_research import (
    HypothesisStatus,
    ResearchFinding,
    ResearchGoal,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
from brain_research.domain.portfolio_fit import PortfolioAssessment
from brain_research.domain.robustness_analysis import RobustnessReport, RobustnessStatus

if TYPE_CHECKING:
    from brain_research.application.manager import ResearchManager

logger = logging.getLogger(__name__)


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
