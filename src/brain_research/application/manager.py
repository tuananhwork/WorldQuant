"""Autonomous Research Manager application service.

Decides WHERE to allocate research budget across hypotheses and branches,
enforcing hard budget gates, factor cartography, and multi-criteria opportunities.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from brain_research.application.manager_allocation import (
    _AllocationRun,
)
from brain_research.application.manager_discovery import (
    _OpportunityDiscovery,
)
from brain_research.domain.manager import (
    FactorCartography,
    HypothesisScoreCard,
    ResearchAllocation,
    ResearchBudget,
    ResearchOpportunity,
)
from brain_research.domain.memory import ResearchMemory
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
from brain_research.domain.robustness_analysis import RobustnessReport

logger = logging.getLogger(__name__)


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
