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
    FactorTheme,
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
from brain_research.domain.portfolio import PortfolioAssessment
from brain_research.domain.robustness import RobustnessReport, RobustnessStatus

logger = logging.getLogger(__name__)


class ResearchOpportunityEngine:
    """Discovers, scores, and ranks quantitative research opportunities.

    Replaces the former DYNAMIC_THEME_TEMPLATES static dictionary approach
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
        memory: ResearchMemory,
        portfolio: PortfolioAssessment | None = None,
        catalog: Any | None = None,
    ) -> list[ResearchOpportunity]:
        """Score dataset pairs and return ranked ResearchOpportunity list.

        Strategy:
        1. Load available datasets from datasets.json via DatasetReservoirSampler.
        2. Score each dataset by Novelty Score + UCB1 exploration per FactorTheme.
        3. Generate ResearchOpportunity instances from dataset metadata (no templates).
        4. Return sorted by composite score (descending).
        """
        opportunities: list[ResearchOpportunity] = []
        total_exps = sum(cartography.theme_experiment_counts.values())

        # Load available catalog fields for candidate_fields resolution
        avail_fields: set[str] = set()
        avail_ops: set[str] = set()
        field_objs: list[Any] = []

        if catalog is not None:
            raw_field_names: Any = getattr(catalog, "field_names", None)
            if callable(raw_field_names):
                avail_fields = set(raw_field_names())
            elif isinstance(raw_field_names, (set, list, tuple, frozenset)):
                avail_fields = set(raw_field_names)
            elif raw_field_names is not None:
                try:
                    avail_fields = set(raw_field_names)
                except TypeError:
                    pass

            catalog_fields = getattr(catalog, "fields", None)
            if callable(catalog_fields):
                catalog_fields = catalog_fields()
            if catalog_fields:
                if isinstance(catalog_fields, dict):
                    field_objs = list(catalog_fields.values())
                elif isinstance(catalog_fields, (list, tuple, set)):
                    field_objs = list(catalog_fields)
                for f in field_objs:
                    name = getattr(f, "name", None) or (
                        f.get("name") if isinstance(f, dict) else None
                    )
                    if name:
                        avail_fields.add(str(name))

            raw_ops: Any = getattr(catalog, "operator_map", {})
            if callable(raw_ops):
                raw_ops = raw_ops()
            avail_ops = set(raw_ops.keys() if isinstance(raw_ops, dict) else raw_ops)

            if not avail_fields:
                return []

        # Load all available datasets from datasets.json
        datasets = self._sampler.load_datasets()
        if not datasets:
            logger.warning(
                "ResearchOpportunityEngine: no datasets loaded from datasets.json; "
                "returning empty opportunities list."
            )
            return []

        # Map FactorTheme to dataset categories for opportunity generation.
        # This is structural (category -> theme), not keyword-based.
        theme_category_map: dict[FactorTheme, list[str]] = {
            FactorTheme.PRICE_MOMENTUM_REVERSAL: ["pv"],
            FactorTheme.VOLUME_LIQUIDITY: ["pv"],
            FactorTheme.FUNDAMENTAL_VALUATION: ["fundamental"],
            FactorTheme.QUALITY_PROFITABILITY: ["fundamental"],
            FactorTheme.ANALYST_SENTIMENT: ["analyst", "news", "socialmedia"],
            FactorTheme.VOLATILITY_RISK: ["option", "pv"],
        }

        for theme in theme_category_map:
            exp_count = cartography.get_experiment_count(theme)
            failure_rate = cartography.get_failure_rate(theme)
            rejection_patterns = cartography.theme_failure_patterns.get(theme.value, [])
            portfolio_count = cartography.get_effective_portfolio_count(theme)

            # Select datasets for this theme based on category mapping
            theme_cats = theme_category_map.get(theme, [])
            theme_datasets = [d for d in datasets if d.category in theme_cats]
            if not theme_datasets:
                theme_datasets = list(datasets)

            # Derive candidate fields from catalog filtered by theme-relevant categories
            cand_fields: list[str] = []
            matched_descriptors: list[Any] = []

            if catalog is not None and avail_fields:
                theme_cat_norms = {c.lower() for c in theme_cats}
                for f_obj in field_objs:
                    f_name = getattr(f_obj, "name", None) or (
                        f_obj.get("name") if isinstance(f_obj, dict) else None
                    )
                    if not f_name:
                        continue
                    f_cat_raw = (
                        getattr(f_obj, "category", None)
                        or (f_obj.get("category") if isinstance(f_obj, dict) else None)
                        or ""
                    )
                    f_cat = str(
                        f_cat_raw.value if hasattr(f_cat_raw, "value") else f_cat_raw
                    ).lower().replace("-", "_").replace(" ", "_")
                    if any(tc in f_cat for tc in theme_cat_norms) or not theme_cat_norms:
                        if f_name not in cand_fields:
                            cand_fields.append(str(f_name))
                            matched_descriptors.append(f_obj)

                if cand_fields:
                    cand_fields = [f for f in cand_fields if f in avail_fields]

            if not cand_fields and avail_fields:
                cand_fields = sorted(avail_fields)[:20]

            if not cand_fields:
                cand_fields = [d.dataset_id for d in theme_datasets[:2]]

            if not cand_fields:
                continue

            # --- UCB1 + Novelty Scoring ---

            # Failure Penalty: Penalize repeated structural failures
            failure_penalty = 0.0
            if exp_count > 0:
                failure_penalty = min(1.0, failure_rate * 0.50)
                if exp_count >= 3 and failure_rate >= 0.80:
                    failure_penalty = min(
                        1.0, failure_penalty + 0.35 + 0.10 * (exp_count - 3)
                    )
                if "HIGH_TURNOVER" in rejection_patterns and exp_count >= 2:
                    failure_penalty = min(1.0, failure_penalty + 0.15)

            # Satiation Penalty: Prevent over-concentration
            satiation_penalty = 0.0
            if portfolio_count > 0:
                satiation_penalty = min(0.70, portfolio_count * 0.35)

            # Portfolio Orthogonality: Favor unrepresented themes
            portfolio_orthogonality = 1.0
            if portfolio is not None:
                existing_expressions = [
                    a.expression.lower()
                    for a in getattr(portfolio, "portfolio_alphas", [])
                ]
                theme_fields = [f.lower() for f in cand_fields]
                theme_represented = any(
                    any(tf in expr for tf in theme_fields)
                    for expr in existing_expressions
                )
                if theme_represented or portfolio_count > 0:
                    sat_factor = max(1, portfolio_count)
                    portfolio_orthogonality = max(0.20, 1.0 - 0.35 * sat_factor)

            # Expected Value & Information Gain
            expected_value = 0.70
            if exp_count > 0 and failure_rate < 0.50:
                expected_value = 0.90
            elif failure_penalty > 0.40:
                expected_value = max(0.10, 0.40 - 0.20 * failure_penalty)

            expected_info_gain = (
                0.95 if exp_count == 0 else max(0.10, 0.70 - 0.15 * exp_count)
            )

            # UCB Exploration Term: sqrt(ln(N+2) / (n_i + 1))
            log_n = math.log(max(2, total_exps + 2))
            ucb_term = (0.35 if exp_count == 0 else 0.25) * math.sqrt(
                log_n / (exp_count + 1)
            )

            # Dataset Novelty Bonus: boost under-explored datasets (up to +0.10)
            dataset_novelty_bonus = 0.0
            if theme_datasets:
                avg_alpha_count = sum(d.alpha_count for d in theme_datasets) / len(theme_datasets)
                novelty_score = self._sampler.compute_novelty_score(
                    theme.value, alpha_count=int(avg_alpha_count)
                )
                dataset_novelty_bonus = novelty_score * 0.10

            # Multi-criteria score with dataset novelty
            raw_score = (
                (0.30 * expected_value)
                + (0.25 * expected_info_gain)
                + (0.20 * portfolio_orthogonality)
                + ucb_term
                + dataset_novelty_bonus
                - (0.40 * failure_penalty)
                - (0.35 * satiation_penalty)
            )
            final_score = round(max(0.01, min(1.0, raw_score)), 3)

            # Collect suggested operators from catalog (evidence-based, never hardcoded)
            sugg_ops: list[str] = []
            if catalog is not None:
                for f_desc in matched_descriptors:
                    rec_ops = (
                        getattr(f_desc, "recommended_operators", None)
                        or (
                            f_desc.get("recommended_operators")
                            if isinstance(f_desc, dict)
                            else None
                        )
                        or []
                    )
                    for op in rec_ops:
                        if (not avail_ops or op in avail_ops) and op not in sugg_ops:
                            sugg_ops.append(op)

            # Generate title and rationale dynamically from dataset metadata
            primary_dataset = theme_datasets[0] if theme_datasets else None
            aux_dataset = theme_datasets[1] if len(theme_datasets) > 1 else None

            if primary_dataset:
                title = (
                    f"{primary_dataset.name} + {aux_dataset.name} Signal"
                    if aux_dataset
                    else f"{primary_dataset.name} Signal"
                )
                economic_rationale = self._sampler.get_dataset_capabilities_brief(primary_dataset)
                if aux_dataset:
                    economic_rationale += " | " + self._sampler.get_dataset_capabilities_brief(aux_dataset)
            else:
                title = f"{theme.value} Research Opportunity"
                economic_rationale = f"Cross-sectional factor research in {theme.value} domain."

            # target_categories from actual dataset categories (not hardcoded)
            target_cats = list(dict.fromkeys(d.category for d in theme_datasets))
            # target_keywords: dataset IDs as allocation routing tokens
            target_dataset_ids = [d.dataset_id for d in theme_datasets[:3]]

            opp_id = f"opp-{theme.value.lower()[:8]}-{uuid.uuid4().hex[:6]}"
            balanced_fields = (
                enforce_non_price_field_quota(cand_fields, min_ratio=0.50)
                if cand_fields
                else cand_fields
            )
            opportunities.append(
                ResearchOpportunity(
                    opportunity_id=opp_id,
                    theme=theme,
                    title=title[:512],
                    economic_rationale=economic_rationale[:2048],
                    candidate_fields=balanced_fields,
                    target_categories=target_cats,
                    target_keywords=target_dataset_ids,
                    target_datasets=target_dataset_ids,
                    dataset_capabilities_brief=economic_rationale[:2048],
                    suggested_operators=sugg_ops,
                    expected_value=round(expected_value, 2),
                    expected_information_gain=round(expected_info_gain, 2),
                    portfolio_orthogonality=round(portfolio_orthogonality, 2),
                    failure_penalty=round(failure_penalty, 2),
                    satiation_penalty=round(satiation_penalty, 2),
                    score=final_score,
                    status="OPEN",
                )
            )

        opportunities.sort(key=lambda o: o.score, reverse=True)
        return opportunities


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
            is_promising = best_sharpe >= 1.20 and avg_turnover <= 0.75

            # Multi-criteria scoring:
            score = 0.5
            if exp_count == 0:
                score = 0.80
            else:
                score += 0.35 * (best_sharpe / 2.0)
                score += 0.20 * (best_fitness / 2.0)
                if avg_turnover > 0.70:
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

    def should_pivot_theme(
        self,
        theme_key: str,
        experiments: list[Experiment],
        hypotheses: list[ResearchHypothesis],
    ) -> bool:
        """Determine if a theme has stalled and should trigger an Adaptive Theme Pivot (Phương án B)."""
        theme_upper = str(theme_key or "").strip().upper()
        if not theme_upper:
            return False

        # 1. Structural failure check: count recent experiments with CONCENTRATED_WEIGHT or SUB_UNIVERSE
        conc_failures = 0
        recent_exps = list(reversed(experiments))[:10]
        for exp in recent_exps:
            reasons = [
                str(r).upper() for r in (getattr(exp, "rejection_reasons", []) or [])
            ]
            if any("CONCENTRATED_WEIGHT" in r or "SUB_UNIVERSE" in r for r in reasons):
                conc_failures += 1
        if conc_failures >= 3:
            return True

        # 2. Hypothesis stagnation check: if 2+ hypotheses tried in this run without passing alphas
        theme_hyps = [
            h
            for h in hypotheses
            if str(getattr(h, "theme", "") or getattr(h, "title", "")).upper()
            == theme_upper
            or any(theme_upper in str(tag).upper() for tag in getattr(h, "tags", []))
        ]
        if len(theme_hyps) >= 2:
            theme_hyp_ids = {h.hypothesis_id for h in theme_hyps}
            has_passed_alpha = any(
                getattr(e, "hypothesis_id", None) in theme_hyp_ids
                and getattr(e, "decision", None) is not None
                and getattr(e.decision, "passed", False)
                for e in experiments
            )
            if not has_passed_alpha:
                return True

        # 3. High failure rate in cartography for this theme
        if self.memory and getattr(self.memory, "cartography", None):
            exp_count = self.memory.cartography.get_experiment_count(theme_upper)
            fail_rate = self.memory.cartography.get_failure_rate(theme_upper)
            if exp_count >= 4 and fail_rate >= 0.85:
                return True

        return False

    def allocate(
        self,
        *,
        goal: ResearchGoal,
        hypotheses: list[ResearchHypothesis],
        experiments: list[Experiment],
        findings: list[ResearchFinding] | None = None,
        latest_robustness: RobustnessReport | None = None,
        latest_portfolio: PortfolioAssessment | None = None,
        preferred_theme: str | None = None,
        packet: ResearchPacket | None = None,
        catalog: Any | None = None,
    ) -> ResearchAllocation:
        """Determine next strategic allocation with deterministic hard gates."""
        alloc_id = f"alloc-{uuid.uuid4().hex[:8]}"

        # 1. HARD GATE: Total budget check
        if not self.budget.can_allocate_experiment(1.0) or self.budget.is_exhausted:
            return ResearchAllocation(
                allocation_id=alloc_id,
                action=ResearchAction.TERMINATE,
                objective="Terminate research run: total experiment budget exhausted.",
                rationale=(
                    f"Total experiments consumed ({self.budget.experiments_consumed}) "
                    f"reached hard ceiling ({self.budget.max_total_experiments})."
                ),
                priority=10,
                expected_value=0.0,
                expected_information_gain=0.0,
                estimated_cost=0.0,
            )

        # 2. Check if candidate passed evaluation & needs Robustness/Portfolio/Promotion (ADR-166)
        if experiments:
            latest_exp = experiments[-1]
            if latest_exp.evaluation and latest_exp.evaluation.passed:
                cand_id = latest_exp.candidate.candidate_id if latest_exp.candidate else None
                cand_expr = latest_exp.expression if latest_exp.candidate else None
                # Ghost Candidate Guard: Skip robustness for pending/ghost candidates.
                # When a new iteration starts, the candidate expression may be
                # "PENDING_GENERATION" or start with "PENDING_" — these are ghost
                # candidates that were never truly generated. Triggering robustness on
                # them causes the Ghost Robustness Loop (infinite RUN_ROBUSTNESS cycles).
                _is_ghost_candidate = (
                    not cand_id
                    or not cand_expr
                    or cand_expr == "PENDING_GENERATION"
                    or (isinstance(cand_expr, str) and cand_expr.startswith("PENDING_"))
                )
                if not _is_ghost_candidate:
                    # Check Robustness: only allocate if this specific candidate was not yet tested
                    # and has not already yielded FRAGILE or FAILED (preventing Ghost Robustness Loop)
                    is_same_candidate = (
                        latest_robustness is not None
                        and getattr(latest_robustness, "candidate_id", None) == cand_id
                    )
                    rob_status = getattr(latest_robustness, "status", None) if is_same_candidate else None
                    # ADR-193: Check if this candidate was already tested in experiments history or memory
                    already_tested_in_history = bool(
                        cand_id
                        and any(
                            (getattr(e, "experiment_id", "") or "").startswith(f"rob-{cand_id}")
                            or (getattr(e, "candidate", None) and getattr(e.candidate, "candidate_id", "").startswith(f"rob-{cand_id}"))
                            or (isinstance(getattr(e, "experiment_config", None), dict) and getattr(e, "experiment_config", {}).get("variant_type") == "robustness" and cand_id in (getattr(e, "experiment_id", "") or ""))
                            for e in (list(experiments or []) + list(getattr(self.memory, "experiments", []) or []))
                        )
                    )
                    if (
                        not already_tested_in_history
                        and (
                            latest_robustness is None
                            or not is_same_candidate
                            or rob_status == RobustnessStatus.NOT_TESTED
                        )
                        and rob_status not in (
                            RobustnessStatus.ROBUST,
                            RobustnessStatus.FRAGILE,
                            RobustnessStatus.INCONCLUSIVE,
                            RobustnessStatus.INCOMPLETE_EVIDENCE,
                        )
                    ):
                        return ResearchAllocation(
                            allocation_id=alloc_id,
                            action=ResearchAction.RUN_ROBUSTNESS,
                            selected_hypothesis_id=latest_exp.hypothesis_id,
                            selected_branch_id=latest_exp.experiment_id,
                            candidate_id=latest_exp.candidate.candidate_id,
                            objective=(
                                "Conduct multi-configuration decay and neutralization "
                                f"robustness evaluation for '{latest_exp.expression}'"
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

                # Check Portfolio fit (only for non-ghost candidates)
                if not _is_ghost_candidate and latest_robustness is not None and latest_robustness.status == RobustnessStatus.ROBUST:
                    if latest_portfolio is None:
                        return ResearchAllocation(
                            allocation_id=alloc_id,
                            action=ResearchAction.RUN_PORTFOLIO_TEST,
                            selected_hypothesis_id=latest_exp.hypothesis_id,
                            selected_branch_id=latest_exp.experiment_id,
                            candidate_id=latest_exp.candidate.candidate_id,
                            objective=(
                                "Evaluate structural novelty and portfolio fit "
                                f"for robust alpha '{latest_exp.expression}'"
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
                    if latest_portfolio.is_structurally_novel:
                        return ResearchAllocation(
                            allocation_id=alloc_id,
                            action=ResearchAction.PROMOTE_ALPHA,
                            selected_hypothesis_id=latest_exp.hypothesis_id,
                            selected_branch_id=latest_exp.experiment_id,
                            candidate_id=latest_exp.candidate.candidate_id,
                            objective=(
                                f"Promote certified alpha '{latest_exp.expression}' "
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

        # Check if active or preferred theme has stalled (Adaptive Theme Pivot)
        current_theme_key = None
        if preferred_theme:
            current_theme_key = str(preferred_theme).strip().upper()
        elif hypotheses:
            latest_h = hypotheses[-1]
            current_theme_key = str(
                getattr(latest_h, "theme", "") or getattr(latest_h, "title", "")
            ).upper()
            if not current_theme_key and getattr(latest_h, "tags", []):
                current_theme_key = str(latest_h.tags[0]).upper()

        current_theme_normalized = {
            "PRICE_VOLUME_REVERSION": "PRICE_MOMENTUM_REVERSAL",
            "PRICE_MOMENTUM_REVERSAL": "PRICE_MOMENTUM_REVERSAL",
            "FUNDAMENTAL_QUALITY": "QUALITY_PROFITABILITY",
            "QUALITY_PROFITABILITY": "QUALITY_PROFITABILITY",
            "SHORT_INTEREST": "VOLATILITY_RISK",
            "VOLATILITY_RISK": "VOLATILITY_RISK",
        }.get(current_theme_key or "", current_theme_key)

        theme_stalled = False
        if current_theme_normalized:
            theme_stalled = self.should_pivot_theme(
                current_theme_normalized, experiments, hypotheses
            )

        # 3. Evaluate and rank existing hypotheses
        # If a fresh packet is provided (e.g. from research_agent during NEW_HYPOTHESIS),
        # prioritize exploring the new packet over continuing old existing hypotheses.
        is_fresh_packet_exploration = False
        if packet is not None and getattr(packet, "packet_id", None):
            known_packet_ids = {
                getattr(h, "packet_id", None)
                for h in hypotheses
                if getattr(h, "packet_id", None)
            }
            if packet.packet_id not in known_packet_ids:
                is_fresh_packet_exploration = True

        per_hyp_limit = goal.max_experiments_per_hypothesis
        scorecards = self.evaluate_hypotheses(hypotheses, experiments, per_hyp_limit)

        # Filter actionable scorecards. If theme is stalled, do not continue in the stalled theme!
        actionable_cards = (
            [c for c in scorecards if not c.is_exhausted and not c.is_abandoned]
            if (not is_fresh_packet_exploration and not theme_stalled)
            else []
        )

        # 4. If no active hypothesis remains, discover and explore new opportunity
        active_hyp_count = len(
            [
                h
                for h in hypotheses
                if getattr(h, "status", None)
                in (HypothesisStatus.ACTIVE, HypothesisStatus.PROPOSED)
            ]
        )
        if not actionable_cards:
            if is_fresh_packet_exploration or (
                self.budget.can_create_hypothesis()
                and active_hyp_count < goal.max_hypotheses
            ):
                ranked_opps = self.opportunity_engine.discover_and_rank(
                    cartography=self.memory.cartography,
                    memory=self.memory,
                    portfolio=latest_portfolio,
                    catalog=catalog,
                )
                target_theme_source = preferred_theme or (
                    getattr(packet, "theme", None) if packet else None
                )
                if target_theme_source and (
                    not theme_stalled
                    or is_fresh_packet_exploration
                ):
                    preferred_key = str(target_theme_source).strip().upper()
                    preferred_key = {
                        "PRICE_VOLUME_REVERSION": "PRICE_MOMENTUM_REVERSAL",
                        "PRICE_MOMENTUM_REVERSAL": "PRICE_MOMENTUM_REVERSAL",
                        "FUNDAMENTAL_QUALITY": "QUALITY_PROFITABILITY",
                        "QUALITY_PROFITABILITY": "QUALITY_PROFITABILITY",
                        "SHORT_INTEREST": "VOLATILITY_RISK",
                        "VOLATILITY_RISK": "VOLATILITY_RISK",
                    }.get(preferred_key, preferred_key)
                    themed_opps = [
                        opportunity
                        for opportunity in ranked_opps
                        if opportunity.theme.value == preferred_key
                    ]
                    if themed_opps:
                        ranked_opps = themed_opps
                    elif is_fresh_packet_exploration and packet is not None:
                        try:
                            packet_theme = FactorTheme(preferred_key)
                        except ValueError:
                            ranked_opps = []
                        else:
                            packet_title = (
                                getattr(packet, "title", None)
                                or getattr(packet, "hypothesis", None)
                                or "Research packet allocation"
                            )
                            ranked_opps = [
                                ResearchOpportunity(
                                    theme=packet_theme,
                                    title=str(packet_title)[:512],
                                    economic_rationale=(
                                        getattr(packet, "mechanism", None)
                                        or getattr(packet, "hypothesis", None)
                                        or "Packet-derived research hypothesis."
                                    ),
                                    target_categories=list(
                                        getattr(packet, "target_categories", [])
                                    ),
                                    target_keywords=list(
                                        getattr(packet, "target_field_keywords", [])
                                    ),
                                    expected_value=0.5,
                                    expected_information_gain=0.5,
                                    score=0.5,
                                )
                            ]
                elif theme_stalled and current_theme_normalized:
                    logger.info(
                        "Adaptive Theme Pivot: Theme '%s' stalled with repeated structural failures. Rotating to fresh theme.",
                        current_theme_normalized,
                    )
                    # Exclude the stalled theme from opportunities to ensure true diversification
                    diversified_opps = [
                        opportunity
                        for opportunity in ranked_opps
                        if opportunity.theme.value != current_theme_normalized
                    ]
                    if diversified_opps:
                        ranked_opps = diversified_opps
                elif not preferred_theme and hypotheses:
                    # ADR-200: Theme Saturation Penalty - actively diversify across iterations
                    recent_themes = {
                        str(getattr(h, "theme", "") or "").strip().upper()
                        for h in hypotheses[-2:]
                        if getattr(h, "theme", None)
                    }
                    if recent_themes:
                        unrepresented = [
                            o for o in ranked_opps if o.theme.value not in recent_themes
                        ]
                        if unrepresented:
                            ranked_opps = unrepresented

                top_opp = ranked_opps[0] if ranked_opps else None
                top_opp_id = top_opp.opportunity_id if top_opp else None
                if top_opp:
                    top_theme = top_opp.theme.value
                else:
                    recent_themes = {
                        str(getattr(h, "theme", "") or "").strip().upper()
                        for h in hypotheses[-2:]
                        if getattr(h, "theme", None)
                    }
                    all_theme_vals = [
                        t.value for t in FactorTheme if t.value not in recent_themes
                    ] or [t.value for t in FactorTheme]
                    idx_seed = len(hypotheses)
                    top_theme = all_theme_vals[idx_seed % len(all_theme_vals)]
                theme_title = top_opp.title if top_opp else "Factor Research"
                exp_val = top_opp.expected_value if top_opp else 0.75
                info_gain = top_opp.expected_information_gain if top_opp else 0.90
                score_val = top_opp.score if top_opp else 0.80

                opp_metadata: dict[str, Any] = (
                    top_opp.model_dump(mode="json") if top_opp else {}
                )
                if packet is not None:
                    pkt_title = getattr(packet, "title", None) or getattr(
                        packet, "hypothesis", None
                    )
                    if pkt_title:
                        theme_title = str(pkt_title)[:80]
                    if getattr(packet, "packet_id", None):
                        opp_metadata["packet_id"] = packet.packet_id
                    if getattr(packet, "title", None):
                        opp_metadata["title"] = packet.title
                    if getattr(packet, "hypothesis", None):
                        opp_metadata["hypothesis"] = packet.hypothesis

                    # ADR-130 / ADR-137 / ADR-173: Dynamic Opportunity Enrichment
                    pkt_cats = getattr(packet, "target_categories", None)
                    pkt_kws = getattr(packet, "target_field_keywords", None)
                    pkt_theme_explicit = bool(getattr(packet, "theme", None))
                    if top_opp is not None:
                        opp_updates: dict[str, Any] = {}
                        # Always preserve dataset allocation tokens from top_opp
                        if top_opp.target_datasets:
                            opp_updates["target_datasets"] = list(top_opp.target_datasets)
                        if top_opp.dataset_capabilities_brief:
                            opp_updates["dataset_capabilities_brief"] = top_opp.dataset_capabilities_brief
                        if pkt_cats:
                            combined_cats = (
                                list(dict.fromkeys(list(pkt_cats)))
                                if pkt_theme_explicit
                                else list(dict.fromkeys(list(pkt_cats) + list(top_opp.target_categories)))
                            )
                            opp_updates["target_categories"] = combined_cats
                        if pkt_kws:
                            combined_kws = (
                                list(dict.fromkeys(list(pkt_kws)))
                                if pkt_theme_explicit
                                else list(dict.fromkeys(list(pkt_kws) + list(top_opp.target_keywords)))
                            )
                            opp_updates["target_keywords"] = combined_kws
                        if opp_updates:
                            top_opp = top_opp.model_copy(update=opp_updates)
                            opp_metadata.update(opp_updates)

                return ResearchAllocation(
                    allocation_id=alloc_id,
                    action=ResearchAction.EXPLORE_NEW_HYPOTHESIS,
                    selected_opportunity_id=top_opp_id,
                    selected_theme=top_theme,
                    objective=f"Explore fresh research opportunity in {theme_title}",
                    rationale=(
                        f"Discovered top-ranked opportunity {top_theme} (score: "
                        f"{score_val:.2f}) from factor cartography."
                    ),
                    priority=7,
                    expected_value=exp_val,
                    expected_information_gain=info_gain,
                    estimated_cost=1.0,
                    metadata=opp_metadata,
                )

            return ResearchAllocation(
                allocation_id=alloc_id,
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

        best_card = actionable_cards[0]
        selected_hyp = next(
            h for h in hypotheses if h.hypothesis_id == best_card.hypothesis_id
        )
        hyp_exps = [
            e for e in experiments if e.hypothesis_id == best_card.hypothesis_id
        ]

        # 5. If best hypothesis has promising leaf branch, deepen it
        if best_card.is_promising and hyp_exps:
            best_leaf = max(
                hyp_exps,
                key=lambda e: (
                    e.metrics.get("sharpe", 0.0)
                    - 0.5 * (1.0 if e.metrics.get("turnover", 0.0) > 0.70 else 0.0)
                ),
            )
            return ResearchAllocation(
                allocation_id=alloc_id,
                action=ResearchAction.DEEPEN_PROMISING_BRANCH,
                selected_hypothesis_id=selected_hyp.hypothesis_id,
                selected_branch_id=best_leaf.experiment_id,
                candidate_id=best_leaf.candidate.candidate_id,
                objective=(
                    f"Deepen promising branch for '{selected_hyp.statement[:45]}' "
                    f"from parent experiment '{best_leaf.expression}'"
                ),
                rationale=(
                    f"Observed peak Sharpe {best_card.best_sharpe:.2f} shows signal. "
                    "Refining expression parameters and structure."
                ),
                priority=8,
                expected_value=0.85,
                expected_information_gain=0.75,
                estimated_cost=1.0,
            )

        # 6. If best hypothesis is fresh (0 experiments) or active
        return ResearchAllocation(
            allocation_id=alloc_id,
            action=ResearchAction.CONTINUE,
            selected_hypothesis_id=selected_hyp.hypothesis_id,
            selected_branch_id=hyp_exps[-1].experiment_id if hyp_exps else None,
            objective=(
                f"Execute next experiment for hypothesis: "
                f"'{selected_hyp.statement[:60]}'"
            ),
            rationale=(
                f"Hypothesis active with {best_card.experiments_count} experiments "
                f"and {best_card.remaining_hypothesis_budget} budget remaining."
            ),
            priority=7,
            expected_value=0.70,
            expected_information_gain=0.60,
            estimated_cost=1.0,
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
    if sample_size is None and len(non_price_fields) < min_non_price and chosen_non_price:
        max_allowed_price = math.floor(len(chosen_non_price) * (1.0 - min_ratio) / min_ratio)
        chosen_price = price_fields[:max_allowed_price]
    else:
        remaining_needed = target_size - len(chosen_non_price)
        chosen_price = price_fields[:remaining_needed]

    result = list(chosen_non_price) + list(chosen_price)

    if len(result) < target_size:
        leftover_non_price = non_price_fields[len(chosen_non_price) :]
        result.extend(leftover_non_price[: target_size - len(result)])

    return result


class ThemeSelector:
    """Selects the next research FactorTheme using Round-Robin or Multi-Armed Bandit (MAB)."""

    DEFAULT_THEME_CYCLE: list[FactorTheme] = [
        FactorTheme.ANALYST_SENTIMENT,
        FactorTheme.QUALITY_PROFITABILITY,
        FactorTheme.VOLATILITY_RISK,
        FactorTheme.FUNDAMENTAL_VALUATION,
        FactorTheme.VOLUME_LIQUIDITY,
        FactorTheme.PRICE_MOMENTUM_REVERSAL,
    ]

    def __init__(
        self,
        strategy: str = "round_robin",
        themes: list[FactorTheme] | None = None,
        exploration_constant: float = 1.414,
    ) -> None:
        self.strategy = strategy.lower()
        self.themes = themes or list(self.DEFAULT_THEME_CYCLE)
        self.exploration_constant = exploration_constant

    def select_next_theme(
        self,
        cartography: FactorCartography | None = None,
        iteration_index: int | str | None = None,
    ) -> FactorTheme:
        """Select next theme based on configured strategy."""
        idx_num = 0
        if iteration_index is not None:
            if isinstance(iteration_index, int):
                idx_num = iteration_index
            elif isinstance(iteration_index, str):
                if "-" in iteration_index and iteration_index.split("-")[-1].isdigit():
                    idx_num = int(iteration_index.split("-")[-1])
                elif iteration_index.isdigit():
                    idx_num = int(iteration_index)
                else:
                    import hashlib

                    idx_num = int(
                        hashlib.md5(iteration_index.encode()).hexdigest()[:6], 16
                    )

        if not self.themes:
            all_themes = [
                FactorTheme.ANALYST_SENTIMENT,
                FactorTheme.QUALITY_PROFITABILITY,
                FactorTheme.VOLATILITY_RISK,
                FactorTheme.FUNDAMENTAL_VALUATION,
                FactorTheme.VOLUME_LIQUIDITY,
                FactorTheme.PRICE_MOMENTUM_REVERSAL,
            ]
            idx = idx_num % len(all_themes)
            return all_themes[idx]
            if isinstance(iteration_index, int):
                idx_num = iteration_index
            elif isinstance(iteration_index, str):
                if "-" in iteration_index and iteration_index.split("-")[-1].isdigit():
                    idx_num = int(iteration_index.split("-")[-1])
                elif iteration_index.isdigit():
                    idx_num = int(iteration_index)
                else:
                    import hashlib

                    idx_num = int(
                        hashlib.md5(iteration_index.encode()).hexdigest()[:6], 16
                    )

        if self.strategy == "round_robin" or cartography is None:
            idx = idx_num % len(self.themes)
            return self.themes[idx]

        # Multi-Armed Bandit (UCB1)
        total_trials = sum(cartography.get_experiment_count(t) for t in self.themes)
        unexplored = [
            t for t in self.themes if cartography.get_experiment_count(t) == 0
        ]
        if unexplored:
            idx = idx_num % len(unexplored)
            return unexplored[idx]

        best_theme = self.themes[0]
        best_score = -float("inf")
        log_total = math.log(max(1, total_trials))

        for theme in self.themes:
            n_t = max(1, cartography.get_experiment_count(theme))
            success_rate = 1.0 - cartography.get_failure_rate(theme)
            saturation = cartography.get_theme_saturation_score(theme)
            avg_reward = max(0.0, success_rate - saturation)
            exploration = self.exploration_constant * math.sqrt(log_total / n_t)
            score = avg_reward + exploration
            if score > best_score:
                best_score = score
                best_theme = theme

        return best_theme
