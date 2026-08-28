"""Autonomous Research Manager application service.

Decides WHERE to allocate research budget across hypotheses and branches,
enforcing hard budget gates and multi-criteria research prioritization.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from brain_research.domain.manager import (
    HypothesisScoreCard,
    ResearchAction,
    ResearchAllocation,
    ResearchBudget,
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


class ResearchManager:
    """Strategic coordinator of autonomous quantitative research.

    Responsible for evaluating competing research hypotheses, tracking experiment
    budgets, and deciding the highest-value next research direction.
    """

    def __init__(
        self,
        *,
        memory: ResearchMemory | None = None,
        budget: ResearchBudget | None = None,
    ) -> None:
        self.memory = memory or ResearchMemory()
        self.budget = budget or ResearchBudget()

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
                e.metrics.get("sharpe", 0.0)
                for e in hyp_exps
                if "sharpe" in e.metrics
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
            # - High Sharpe & Fitness boost score
            # - Remaining budget & unexplored potential boost score
            # - High failure count & excessive turnover penalize score
            # - Exhausted / Abandoned heavily penalized
            score = 0.5  # baseline prior
            if exp_count == 0:
                # Unexplored hypothesis gets positive exploration bonus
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

        # Sort descending by score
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

        # 3. Evaluate and rank hypotheses
        per_hyp_limit = goal.max_experiments_per_hypothesis
        scorecards = self.evaluate_hypotheses(hypotheses, experiments, per_hyp_limit)

        # Filter actionable scorecards
        actionable_cards = [
            c for c in scorecards if not c.is_exhausted and not c.is_abandoned
        ]

        # 4. If no active hypothesis remains, explore new hypothesis
        if not actionable_cards:
            if (
                self.budget.can_create_hypothesis()
                and len(hypotheses) < goal.max_hypotheses
            ):
                return ResearchAllocation(
                    allocation_id=alloc_id,
                    action=ResearchAction.EXPLORE_NEW_HYPOTHESIS,
                    objective="Formulate a fresh orthogonal research hypothesis",
                    rationale=(
                        "Existing hypotheses are exhausted or abandoned; "
                        "pivoting to an unexplored market phenomenon."
                    ),
                    priority=7,
                    expected_value=0.75,
                    expected_information_gain=0.90,
                    estimated_cost=1.0,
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
                key=lambda e: e.metrics.get("sharpe", 0.0)
                - 0.5 * (1.0 if e.metrics.get("turnover", 0.0) > 0.70 else 0.0),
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
                f"'{selected_hyp.statement[:55]}'"
            ),
            rationale=(
                f"Selected top-ranked hypothesis (score={best_card.score:.2f}, "
                f"remaining budget={best_card.remaining_hypothesis_budget})."
            ),
            priority=6,
            expected_value=best_card.score,
            expected_information_gain=0.80,
            estimated_cost=1.0,
        )
