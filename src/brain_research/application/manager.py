"""Autonomous Research Manager application service.

Decides WHERE to allocate research budget across hypotheses and branches,
enforcing hard budget gates, factor cartography, and multi-criteria opportunities.
"""

from __future__ import annotations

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
)
from brain_research.domain.portfolio import PortfolioAssessment
from brain_research.domain.robustness import RobustnessReport, RobustnessStatus


class ResearchOpportunityEngine:
    """Discovers, scores, and ranks quantitative research opportunities."""

    THEME_TEMPLATES: dict[FactorTheme, dict[str, Any]] = {
        FactorTheme.PRICE_MOMENTUM_REVERSAL: {
            "title": "Short-to-Medium Term Price Momentum & Mean Reversion",
            "rationale": (
                "Exploiting investor overreaction and momentum cascades across "
                "multi-day price intervals with decay smoothing."
            ),
            "candidate_fields": ["close", "open", "high", "low", "returns", "vwap"],
            "suggested_operators": [
                "ts_decay_linear",
                "ts_mean",
                "rank",
                "ts_delta",
            ],
        },
        FactorTheme.VOLUME_LIQUIDITY: {
            "title": "Volume-Weighted Liquidity Imbalance & Order Flow",
            "rationale": (
                "Capturing informed institutional flow and abnormal turnover "
                "divergences normalized by volume and market activity."
            ),
            "candidate_fields": ["volume", "adv20", "turnover", "vwap", "close"],
            "suggested_operators": [
                "multiply",
                "divide",
                "ts_decay_linear",
                "rank",
                "group_rank",
            ],
        },
        FactorTheme.FUNDAMENTAL_VALUATION: {
            "title": "Cross-Sectional Fundamental Valuation & Yield Disparities",
            "rationale": (
                "Exploiting cash-flow, book value, and earnings mispricings "
                "relative to industry peers with low portfolio turnover."
            ),
            "candidate_fields": [
                "pe",
                "pb",
                "ev_ebitda",
                "book_value",
                "roe",
                "fcf",
            ],
            "suggested_operators": [
                "group_rank",
                "group_neutralize",
                "rank",
                "divide",
            ],
        },
        FactorTheme.QUALITY_PROFITABILITY: {
            "title": "High-Quality Capital Efficiency & Profitability Spread",
            "rationale": (
                "High ROIC, margin expansion, and asset turnover compounding "
                "over distressed and low-quality sector peers."
            ),
            "candidate_fields": [
                "gross_margin",
                "net_income_growth",
                "roic",
                "asset_turnover",
                "roe",
            ],
            "suggested_operators": [
                "group_rank",
                "group_zscore",
                "rank",
                "ts_decay_linear",
            ],
        },
        FactorTheme.ANALYST_SENTIMENT: {
            "title": "Analyst Consensus Revisions & Estimate Drift",
            "rationale": (
                "Post-earnings announcement drift and revision momentum from "
                "institutional analyst consensus updates."
            ),
            "candidate_fields": [
                "target_price",
                "eps_est_revisions",
                "recommendation",
                "earnings",
            ],
            "suggested_operators": [
                "ts_delta",
                "divide",
                "rank",
                "group_neutralize",
            ],
        },
        FactorTheme.VOLATILITY_RISK: {
            "title": "Idiosyncratic Volatility Anomalies & Tail Hedging",
            "rationale": (
                "Risk-premium capture from market demand for lottery-like high "
                "volatility stocks versus stable quality equities."
            ),
            "candidate_fields": [
                "historical_volatility",
                "iv_skew",
                "atr",
                "beta",
                "volume",
            ],
            "suggested_operators": ["ts_std_dev", "ts_rank", "rank", "multiply"],
        },
        FactorTheme.MACRO_CROSS_ASSET: {
            "title": "Intermarket Macro Shifts & Sector Rotation",
            "rationale": (
                "Cross-asset spillover and economic regime shifts driving industry "
                "leadership and sector return differentials."
            ),
            "candidate_fields": [
                "yield_spread",
                "crude_oil",
                "sector_etf_flows",
                "returns",
            ],
            "suggested_operators": [
                "ts_delta",
                "rank",
                "group_neutralize",
                "ts_decay_linear",
            ],
        },
    }

    def discover_and_rank(
        self,
        *,
        cartography: FactorCartography,
        memory: ResearchMemory,
        portfolio: PortfolioAssessment | None = None,
        catalog: Any | None = None,
    ) -> list[ResearchOpportunity]:
        """Score all Factor Themes and return ranked opportunities."""
        opportunities: list[ResearchOpportunity] = []

        total_exps = sum(cartography.theme_experiment_counts.values())

        for theme, meta in self.THEME_TEMPLATES.items():
            exp_count = cartography.get_experiment_count(theme)
            failure_rate = cartography.get_failure_rate(theme)
            rejection_patterns = cartography.theme_failure_patterns.get(theme.value, [])
            portfolio_count = cartography.get_effective_portfolio_count(theme)

            # 1. Failure Penalty: Penalize repeated structural failures
            failure_penalty = 0.0
            if exp_count > 0:
                failure_penalty = min(0.60, failure_rate * 0.40)
                if exp_count >= 3 and failure_rate >= 0.99:
                    failure_penalty = min(0.80, failure_penalty + 0.30)
                if "HIGH_TURNOVER" in rejection_patterns and exp_count >= 2:
                    failure_penalty += 0.10

            # 2. Satiation Penalty: Prevent over-concentration
            satiation_penalty = 0.0
            if portfolio_count > 0:
                satiation_penalty = min(0.70, portfolio_count * 0.35)

            # 3. Portfolio Orthogonality: Favor unrepresented themes
            portfolio_orthogonality = 1.0
            if portfolio is not None:
                existing_expressions = [
                    a.expression.lower()
                    for a in getattr(portfolio, "portfolio_alphas", [])
                ]
                theme_fields = [f.lower() for f in meta["candidate_fields"]]
                theme_represented = any(
                    any(tf in expr for tf in theme_fields)
                    for expr in existing_expressions
                )
                if theme_represented or portfolio_count > 0:
                    sat_factor = max(1, portfolio_count)
                    portfolio_orthogonality = max(0.20, 1.0 - 0.35 * sat_factor)

            # 4. Expected Value & Information Gain
            expected_value = 0.70
            if exp_count > 0 and failure_rate < 0.50:
                expected_value = 0.90
            elif failure_penalty > 0.40:
                expected_value = 0.35

            expected_info_gain = (
                0.85 if exp_count == 0 else max(0.20, 0.70 - 0.10 * exp_count)
            )

            # 5. UCB Exploration Term: sqrt(ln(N+2) / (n_i + 1))
            log_n = math.log(max(2, total_exps + 2))
            ucb_term = 0.25 * math.sqrt(log_n / (exp_count + 1))

            # Multi-criteria score computation with UCB and anti-satiation
            raw_score = (
                (0.30 * expected_value)
                + (0.20 * expected_info_gain)
                + (0.25 * portfolio_orthogonality)
                + ucb_term
                - (0.20 * failure_penalty)
                - (0.35 * satiation_penalty)
            )
            final_score = round(max(0.01, min(1.0, raw_score)), 3)

            cand_fields = list(meta["candidate_fields"])
            # Recommendations are evidence/catalog derived, never theme hardcoded.
            sugg_ops: list[str] = []
            if catalog is not None:
                raw_field_names: Any = getattr(catalog, "field_names", set())
                avail_fields = set(raw_field_names() if callable(raw_field_names) else raw_field_names)
                raw_ops: Any = getattr(catalog, "operator_map", {})
                avail_ops = set(raw_ops.keys() if isinstance(raw_ops, dict) else [])
                if avail_fields:
                    cand_fields = [f for f in cand_fields if f in avail_fields]
                if avail_ops:
                    sugg_ops = [op for op in sugg_ops if op in avail_ops]

            if not cand_fields:
                continue

            opp_id = f"opp-{theme.value.lower()[:8]}-{uuid.uuid4().hex[:6]}"
            opportunities.append(
                ResearchOpportunity(
                    opportunity_id=opp_id,
                    theme=theme,
                    title=meta["title"],
                    economic_rationale=meta["rationale"],
                    candidate_fields=cand_fields,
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

    def allocate(
        self,
        *,
        goal: ResearchGoal,
        hypotheses: list[ResearchHypothesis],
        experiments: list[Experiment],
        findings: list[ResearchFinding] | None = None,
        latest_robustness: RobustnessReport | None = None,
        latest_portfolio: PortfolioAssessment | None = None,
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

        # 2. Check if candidate passed evaluation & needs Robustness/Portfolio/Promotion
        if experiments:
            latest_exp = experiments[-1]
            if latest_exp.evaluation and latest_exp.evaluation.passed:
                # Check Robustness
                if (
                    latest_robustness is None
                    or latest_robustness.status == RobustnessStatus.NOT_TESTED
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

                # Check Portfolio fit
                if latest_robustness.status == RobustnessStatus.ROBUST:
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

        # 3. Evaluate and rank existing hypotheses
        per_hyp_limit = goal.max_experiments_per_hypothesis
        scorecards = self.evaluate_hypotheses(hypotheses, experiments, per_hyp_limit)

        # Filter actionable scorecards
        actionable_cards = [
            c for c in scorecards if not c.is_exhausted and not c.is_abandoned
        ]

        # 4. If no active hypothesis remains, discover and explore new opportunity
        if not actionable_cards:
            if (
                self.budget.can_create_hypothesis()
                and len(hypotheses) < goal.max_hypotheses
            ):
                ranked_opps = self.opportunity_engine.discover_and_rank(
                    cartography=self.memory.cartography,
                    memory=self.memory,
                    portfolio=latest_portfolio,
                )
                top_opp = ranked_opps[0] if ranked_opps else None
                top_opp_id = top_opp.opportunity_id if top_opp else None
                top_theme = (
                    top_opp.theme.value if top_opp else "PRICE_MOMENTUM_REVERSAL"
                )
                theme_title = top_opp.title if top_opp else "Factor Research"
                exp_val = top_opp.expected_value if top_opp else 0.75
                info_gain = top_opp.expected_information_gain if top_opp else 0.90
                score_val = top_opp.score if top_opp else 0.80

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
                    metadata=top_opp.model_dump(mode="json") if top_opp else {},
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
