"""Research Planner and Experiment Planner for autonomous closed-loop research.

Provides structured decision making, hypothesis lifecycle management, and
targeted experiment design based on evidence, failure patterns, and memory.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from pydantic import Field

from brain_research.application.exploration import select_cost_aware_candidates
from brain_research.application.planner_experiment import (
    _ExperimentPlanning,
)
from brain_research.application.universe_outcomes import profile_key
from brain_research.domain.alpha import ExpressionCompiler
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    Experiment,
    ExperimentDecision,
    ExperimentPlan,
    ExperimentType,
)
from brain_research.domain.models_core import (
    DEFAULT_SIMULATION_SETTINGS,
    FailureContext,
    StrictModel,
)
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    FieldIntentMap,
    ResearchFinding,
    ResearchHypothesis,
)
from brain_research.domain.policy_thresholds import resolve_policy_thresholds


def detect_stagnation(
    experiments: list[Experiment] | list[Any],
    min_generations: int = 3,
    min_improvement: float = 0.05,
) -> bool:
    """Detect if alpha optimization has stagnated in recent experiments.

    Returns True if at least `min_generations` experiments have completed and
    the Sharpe ratio improvement across the window is less than `min_improvement`.
    Filters out dummy/in-flight experiments without valid metrics.
    """
    if not experiments:
        return False

    completed: list[float] = []
    for exp in experiments:
        metrics = getattr(exp, "metrics", None)
        if metrics is None and isinstance(exp, dict):
            metrics = exp.get("metrics")
        if metrics and isinstance(metrics, dict):
            sharpe_val = metrics.get("sharpe")
            if sharpe_val is not None:
                try:
                    completed.append(float(sharpe_val))
                except ValueError, TypeError:
                    continue

    if len(completed) < min_generations:
        return False

    recent_sharpes = completed[-min_generations:]
    net_gain = recent_sharpes[-1] - recent_sharpes[0]
    total_spread = max(recent_sharpes) - min(recent_sharpes)
    return (net_gain < min_improvement) or (total_spread < min_improvement)


class PlannerConfig(StrictModel):
    """Configuration for dynamic target region and universe selection."""

    target_regions: list[str] = Field(default_factory=lambda: ["USA", "EUR", "ASI"])
    target_universes: list[str] = Field(
        default_factory=lambda: ["TOP3000", "TOP500", "TOP1200", "TOP1000"]
    )
    default_region: str = Field(default="USA")
    default_universe: str = Field(default="TOP3000")
    matrix_profiles: list[dict[str, Any]] | None = Field(default=None)
    cycle_index: int = Field(default=0, ge=0)

    def select_region_universe(
        self,
        hypothesis: ResearchHypothesis | None = None,
        matrix_profile: dict[str, Any] | None = None,
        step_index: int | None = None,
    ) -> tuple[str, str]:
        """Dynamically select or cycle target_region and target_universe."""
        profile = matrix_profile
        if profile is None and self.matrix_profiles and len(self.matrix_profiles) > 0:
            idx = (step_index if step_index is not None else self.cycle_index) % len(
                self.matrix_profiles
            )
            profile = self.matrix_profiles[idx]

        if profile and isinstance(profile, dict):
            reg = profile.get("region") or profile.get("target_region")
            univ = profile.get("universe") or profile.get("target_universe")
            if reg or univ:
                return (
                    str(reg) if reg else self.default_region,
                    str(univ) if univ else self.default_universe,
                )

        if hypothesis is not None:
            text = (
                f"{hypothesis.statement} {hypothesis.title} {hypothesis.rationale} "
                f"{' '.join(hypothesis.tags)}"
            ).upper()

            found_region = None
            found_universe = None

            for key, val in [
                ("EUR", "EUR"),
                ("EUROPE", "EUR"),
                ("ASI", "ASI"),
                ("ASIA", "ASI"),
                ("USA", "USA"),
                ("US", "USA"),
            ]:
                if re.search(rf"\b{key}\b", text):
                    found_region = val
                    break

            for u in ["TOP3000", "TOP1200", "TOP1000", "TOP500"]:
                if u in text:
                    found_universe = u
                    break

            if found_region or found_universe:
                return (
                    found_region or self.default_region,
                    found_universe or self.default_universe,
                )

        if step_index is not None:
            reg = (
                self.target_regions[step_index % len(self.target_regions)]
                if self.target_regions
                else self.default_region
            )
            univ = (
                self.target_universes[step_index % len(self.target_universes)]
                if self.target_universes
                else self.default_universe
            )
            return reg, univ

        return self.default_region, self.default_universe


def select_optimal_universe(
    matrix_profiles: list[dict[str, Any]],
    submitted_records: list[Any] | None = None,
    mode: str = "least_crowded",
    step_index: int | None = None,
    outcomes: Mapping[str, tuple[int, int]] | None = None,
) -> dict[str, Any]:
    """Select target simulation profile dynamically based on saturation or round-robin."""
    if not matrix_profiles:
        return dict(DEFAULT_SIMULATION_SETTINGS)

    if mode == "fixed":
        return dict(matrix_profiles[0])

    if mode == "round_robin":
        idx = (step_index or 0) % len(matrix_profiles)
        return dict(matrix_profiles[idx])

    if mode == "least_crowded":
        universe_counts: dict[str, int] = {}
        for rec in submitted_records or []:
            univ: str | None = None
            if isinstance(rec, dict):
                settings = rec.get("settings")
                if isinstance(settings, dict):
                    univ = settings.get("universe")
                if not univ:
                    univ = rec.get("universe")
            else:
                settings = getattr(rec, "settings", None)
                if isinstance(settings, dict):
                    univ = settings.get("universe")
                if not univ:
                    univ = getattr(rec, "universe", None)
            if univ:
                key = str(univ).strip().upper()
                universe_counts[key] = universe_counts.get(key, 0) + 1

        profile_counts = [
            universe_counts.get(str(p.get("universe") or "").strip().upper(), 0)
            for p in matrix_profiles
        ]
        candidate_indices = list(range(len(matrix_profiles)))
        if outcomes:
            # Feasibility outranks crowding. A research cycle runs for hours, so an
            # untried profile is not given free optimism: it starts from the pooled
            # share of simulations that cleared every WQ check (prior strength 2).
            pooled_total = sum(total for total, _ in outcomes.values())
            pooled_clean = sum(clean for _, clean in outcomes.values())
            prior = (pooled_clean + 1) / (pooled_total + 2)

            def clean_rate(i: int) -> float:
                total, clean = outcomes.get(
                    profile_key(
                        matrix_profiles[i].get("universe"),
                        matrix_profiles[i].get("decay"),
                    ),
                    (0, 0),
                )
                return (clean + 2 * prior) / (total + 2)

            best = max(clean_rate(i) for i in candidate_indices)
            candidate_indices = [
                i for i in candidate_indices if clean_rate(i) >= best - 1e-9
            ]
        min_count = min(profile_counts[i] for i in candidate_indices)
        candidate_indices = [
            i for i in candidate_indices if profile_counts[i] == min_count
        ]
        chosen_idx = candidate_indices[(step_index or 0) % len(candidate_indices)]
        return dict(matrix_profiles[chosen_idx])

    return dict(matrix_profiles[0])


class ResearchPlanner:
    """Manages high-level research direction and hypothesis formation."""

    def __init__(self, memory: ResearchMemory | None = None) -> None:
        self.memory = memory or ResearchMemory()


class ExperimentPlanner:
    """Designs targeted experiments based on hypothesis, metrics, and reasons."""

    def __init__(
        self,
        catalog: BrainCatalog,
        memory: ResearchMemory | None = None,
        config: PlannerConfig | None = None,
        *,
        max_turnover: float | None = None,
    ) -> None:
        self.catalog = catalog
        self.compiler = ExpressionCompiler(catalog)
        self.memory = memory or ResearchMemory()
        self.config = config or PlannerConfig()
        self.max_turnover = (
            max_turnover
            if max_turnover is not None
            else resolve_policy_thresholds().max_turnover
        )

    def select_best_branch(
        self,
        experiments: list[Experiment],
        *,
        hypothesis_id: str | None = None,
    ) -> Experiment | None:
        """Select the most promising leaf experiment across branches."""
        target_exps = (
            [e for e in experiments if e.hypothesis_id == hypothesis_id]
            if hypothesis_id
            else experiments
        )
        if not target_exps:
            return None

        scored: list[tuple[Experiment, float, float]] = []
        selection_records: list[dict[str, Any]] = []
        for e in target_exps:
            sharpe = e.metrics.get("sharpe", 0.0)
            turnover = e.metrics.get("turnover", 1.0)
            fitness = e.metrics.get("fitness", 0.0)
            penalty = 1.0 if turnover > self.max_turnover else 0.0
            base = float(sharpe) + 0.5 * float(fitness) - 0.8 * penalty
            config = (
                e.experiment_config if isinstance(e.experiment_config, dict) else {}
            )
            eig = config.get("expected_information_gain", max(base, 0.0))
            cost = config.get("expected_cost", 1.0)
            regime = config.get("regime", config.get("regime_scope"))
            selection_records.append(
                {
                    "candidate_id": e.experiment_id,
                    "expression": e.expression,
                    "expected_information_gain": eig,
                    "cost": cost,
                    **({"regime": regime} if regime is not None else {}),
                }
            )
            evidence = self.memory.score_candidate(
                e.expression,
                as_of=e.created_at,
                current_experiment_id=e.experiment_id,
            )
            scored.append((e, base, evidence.score))

        selected = select_cost_aware_candidates(selection_records, limit=1)
        selected_id = selected[0].get("candidate_id") if selected else None
        for experiment, _base, _evidence in scored:
            if experiment.experiment_id == selected_id:
                return experiment
        return max(scored, key=lambda item: (item[1], item[2], item[0].experiment_id))[
            0
        ]

    def plan_next_experiment(
        self,
        *,
        hypothesis: ResearchHypothesis,
        prior_experiments: list[Experiment],
        findings: list[ResearchFinding] | None = None,
        decision: ExperimentDecision = ExperimentDecision.CONTINUE_HYPOTHESIS,
        base_expression: str | None = None,
        cartography: Any | None = None,
        planner_config: PlannerConfig | None = None,
        matrix_profile: dict[str, Any] | None = None,
        step_index: int | None = None,
        target_region: str | None = None,
        target_universe: str | None = None,
        remediation_candidates: list[str] | None = None,
        reflection_directives: list[str] | None = None,
        diagnostic_culprits: list[str] | None = None,
        canonical_hypothesis_card: CanonicalHypothesisCard | None = None,
        field_intent_map: FieldIntentMap | None = None,
        prior_experiment_ids: list[str] | None = None,
        prior_fingerprints: list[str] | None = None,
        prior_findings: list[ResearchFinding] | None = None,
        active_failure_context: FailureContext | None = None,
        branch_directives: list[str] | None = None,
        allocation_contract: dict[str, Any] | None = None,
    ) -> ExperimentPlan:
        """Plan the next concrete experiment for the active hypothesis."""
        return _ExperimentPlanning(self).run(
            hypothesis=hypothesis,
            prior_experiments=prior_experiments,
            findings=findings,
            decision=decision,
            base_expression=base_expression,
            cartography=cartography,
            planner_config=planner_config,
            matrix_profile=matrix_profile,
            step_index=step_index,
            target_region=target_region,
            target_universe=target_universe,
            remediation_candidates=remediation_candidates,
            reflection_directives=reflection_directives,
            diagnostic_culprits=diagnostic_culprits,
            canonical_hypothesis_card=canonical_hypothesis_card,
            field_intent_map=field_intent_map,
            prior_experiment_ids=prior_experiment_ids,
            prior_fingerprints=prior_fingerprints,
            prior_findings=prior_findings,
            active_failure_context=active_failure_context,
            branch_directives=branch_directives,
            allocation_contract=allocation_contract,
        )

    def _plan_robustness_test(
        self,
        plan_id: str,
        hypothesis: ResearchHypothesis,
        latest_exp: Experiment | None,
        target_expr: str,
    ) -> ExperimentPlan:
        return ExperimentPlan(
            plan_id=plan_id,
            hypothesis_id=hypothesis.hypothesis_id,
            objective="Perform multi-decay robustness test on promising candidate",
            experiment_type=ExperimentType.ROBUSTNESS_TEST,
            proposed_expression=target_expr,
            parameters={"test_type": "DECAY", "windows": [3, 5, 8, 12]},
            rationale=(
                "Candidate passed primary checks; evaluating parameter stability."
            ),
            expected_information_gain=0.85,
            expected_cost=1.0,
            priority=1,
            parent_experiment_id=latest_exp.experiment_id if latest_exp else None,
        )

    def _plan_portfolio_test(
        self,
        plan_id: str,
        hypothesis: ResearchHypothesis,
        latest_exp: Experiment | None,
        target_expr: str,
    ) -> ExperimentPlan:
        return ExperimentPlan(
            plan_id=plan_id,
            hypothesis_id=hypothesis.hypothesis_id,
            objective="Evaluate cross-alpha novelty and portfolio impact",
            experiment_type=ExperimentType.PORTFOLIO_TEST,
            proposed_expression=target_expr,
            parameters={"test_type": "PORTFOLIO_NOVELTY"},
            rationale="Verifying that candidate provides orthogonal risk attribution.",
            expected_information_gain=0.80,
            expected_cost=1.0,
            priority=1,
            parent_experiment_id=latest_exp.experiment_id if latest_exp else None,
        )

    def _plan_mutation(
        self,
        plan_id: str,
        hypothesis: ResearchHypothesis,
        latest_exp: Experiment | None,
        target_expr: str,
    ) -> ExperimentPlan:
        pnl = (
            float(latest_exp.metrics.get("pnl", 0.0) or 0.0)
            if (latest_exp and latest_exp.metrics)
            else 0.0
        )
        turnover = (
            float(latest_exp.metrics.get("turnover", 1.0) or 1.0)
            if (latest_exp and latest_exp.metrics)
            else 1.0
        )

        reasons = (
            list(latest_exp.rejection_reasons)
            if (latest_exp and latest_exp.rejection_reasons)
            else []
        )
        has_concentrated = any("CONCENTRATED_WEIGHT" in str(r).upper() for r in reasons)
        # [GUARD:PURE_LLM] The planner issues a directive only; the LLM authors the expression.
        proposed = None

        plan_params: dict[str, Any] = {
            "decision": ExperimentDecision.MUTATE_CANDIDATE.value,
            "parent_expression": target_expr,
        }
        if pnl > 200000.0 or turnover < 0.10 or has_concentrated:
            plan_params["settings"] = {
                "universe": "TOP3000",
                "region": "USA",
                "decay": "4" if turnover < 0.10 or pnl > 200000.0 else "10",
            }
        req_intents = (
            getattr(hypothesis, "required_intents", None) if hypothesis else None
        )
        if req_intents:
            plan_params["required_intents"] = list(req_intents)

        return ExperimentPlan(
            plan_id=plan_id,
            hypothesis_id=hypothesis.hypothesis_id,
            objective=f"Execute evolutionary mutation refinement on parent alpha expression: '{target_expr}'",
            experiment_type=ExperimentType.MUTATION,
            proposed_expression=proposed,
            parameters=plan_params,
            rationale="Mutating parent candidate expression exceeding policy performance threshold to refine Sharpe/Fitness.",
            expected_information_gain=0.85,
            expected_cost=1.0,
            priority=1,
            parent_experiment_id=latest_exp.experiment_id if latest_exp else None,
        )

    def _plan_crossover(
        self,
        plan_id: str,
        hypothesis: ResearchHypothesis,
        latest_exp: Experiment | None,
        target_expr: str,
        prior_experiments: list[Experiment],
    ) -> ExperimentPlan:
        partner_expr: str | None = None
        for exp in reversed(prior_experiments):
            if exp.expression and exp.expression != target_expr:
                partner_expr = exp.expression
                break

        if partner_expr is None:
            partner_expr = target_expr

        return ExperimentPlan(
            plan_id=plan_id,
            hypothesis_id=hypothesis.hypothesis_id,
            objective="Combine complementary parent signals into a novel multi-factor expression",
            experiment_type=ExperimentType.CROSSOVER,
            proposed_expression=None,
            parameters={
                "decision": ExperimentDecision.CROSSOVER.value,
                "parent_a": target_expr,
                "parent_b": partner_expr,
            },
            rationale="Complementary parent alphas are supplied as context so the LLM can recombine them and escape local optima.",
            expected_information_gain=0.85,
            expected_cost=1.0,
            priority=1,
            parent_experiment_id=latest_exp.experiment_id if latest_exp else None,
        )

    def _plan_exploration_jump(
        self,
        plan_id: str,
        hypothesis: ResearchHypothesis,
        latest_exp: Experiment | None,
        target_expr: str,
    ) -> ExperimentPlan:
        return ExperimentPlan(
            plan_id=plan_id,
            hypothesis_id=hypothesis.hypothesis_id,
            objective="Execute Exploration Jump: introduce an orthogonal factor to escape local optima stagnation",
            experiment_type=ExperimentType.EXPLORATION_JUMP,
            proposed_expression=None,
            parameters={
                "decision": ExperimentDecision.EXPLORATION_JUMP.value,
                "stagnation_escaped": True,
            },
            rationale="Alpha Sharpe stagnated over consecutive mutations. The LLM is directed to introduce an orthogonal factor.",
            expected_information_gain=0.90,
            expected_cost=1.0,
            priority=1,
            parent_experiment_id=latest_exp.experiment_id if latest_exp else None,
        )
