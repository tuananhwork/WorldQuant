"""Research Planner and Experiment Planner for autonomous closed-loop research.

Provides structured decision making, hypothesis lifecycle management, and
targeted experiment design based on evidence, failure patterns, and memory.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from typing import Any

from pydantic import Field

from brain_research.application.exploration import select_cost_aware_candidates
from brain_research.application.generation import _catalog_fallback_expressions
from brain_research.domain.alpha import BrainCatalog, ExpressionCompiler
from brain_research.domain.manager import ResearchOpportunity
from brain_research.domain.memory import (
    ResearchMemory,
    extract_expression_fields,
)
from brain_research.domain.models import (
    DEFAULT_SIMULATION_SETTINGS,
    CandidateGenerationRequest,
    CanonicalHypothesisCard,
    ExpectedDirection,
    Experiment,
    ExperimentDecision,
    ExperimentPlan,
    ExperimentType,
    FailureContext,
    FalsificationCriterion,
    FieldIntentMap,
    Horizon,
    HorizonUnit,
    HypothesisContract,
    HypothesisStatus,
    ResearchFinding,
    ResearchGoal,
    ResearchHypothesis,
    StrictModel,
    utc_now,
)
from brain_research.domain.transformations import (
    ast_crossover,
    exploration_jump,
)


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


def _is_overly_nested(expr: str | None, max_ops: int = 3) -> bool:
    """Return True if expression has excessive nested rank/multiply operations."""
    if not expr:
        return False
    low = expr.lower()
    rank_count = low.count("rank(") + low.count("rank ")
    multiply_count = low.count("multiply(") + low.count("multiply ")
    group_rank_count = low.count("group_rank")
    ts_rank_count = low.count("ts_rank")
    pure_rank_count = max(0, rank_count - group_rank_count - ts_rank_count)
    return (pure_rank_count + multiply_count) >= max_ops


def _select_decay_window(
    hypothesis: ResearchHypothesis | None = None,
    target_expr: str | None = None,
    is_high_turnover: bool = False,
) -> int:
    """Select dynamic decay window d based on signal horizon and failure feedback."""
    curr_w: int | None = None
    if target_expr:
        match = re.search(
            r"(?:ts_decay_linear|ts_mean|ts_decay_exp_window)\((.+?),\s*(\d+)",
            target_expr,
        )
        if match:
            curr_w = int(match.group(2))

    if curr_w is not None:
        higher = [w for w in [3, 5, 8, 10, 15, 20] if w > curr_w]
        if higher:
            return higher[0]
        return 20

    if hypothesis is not None:
        text = (
            f"{hypothesis.statement} {hypothesis.title} {hypothesis.rationale}"
        ).lower()
        if any(
            kw in text
            for kw in ["intraday", "reversal", "fast", "short-term", "high-frequency"]
        ):
            return 3 if "fast" in text else 5
        elif any(
            kw in text
            for kw in ["slow", "trend", "fundamental", "multi-day", "low-turnover"]
        ):
            return 15 if "trend" in text else 20
        elif "momentum" in text:
            return 8

    if is_high_turnover:
        return 5

    return 10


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
        min_count = min(profile_counts)
        candidate_indices = [
            i for i, cnt in enumerate(profile_counts) if cnt == min_count
        ]
        chosen_idx = candidate_indices[(step_index or 0) % len(candidate_indices)]
        return dict(matrix_profiles[chosen_idx])

    return dict(matrix_profiles[0])


class ResearchPlanner:
    """Manages high-level research direction and hypothesis formation."""

    def __init__(self, memory: ResearchMemory | None = None) -> None:
        self.memory = memory or ResearchMemory()

    def initialize_goal(
        self,
        *,
        goal_id: str | None = None,
        topic: str = "market-neutral price signal",
        target_universe: str = "TOP3000",
        target_region: str = "USA",
        max_hypotheses: int = 5,
        max_experiments_per_hypothesis: int = 4,
        planner_config: PlannerConfig | None = None,
        matrix_profile: dict[str, Any] | None = None,
        step_index: int | None = None,
    ) -> ResearchGoal:
        """Create a validated ResearchGoal."""
        reg = target_region
        univ = target_universe
        if planner_config or matrix_profile or step_index is not None:
            config = planner_config or PlannerConfig()
            dyn_reg, dyn_univ = config.select_region_universe(
                matrix_profile=matrix_profile,
                step_index=step_index,
            )
            if target_region == "USA":
                reg = dyn_reg
            if target_universe == "TOP3000":
                univ = dyn_univ

        return ResearchGoal(
            goal_id=goal_id or f"goal-{uuid.uuid4().hex[:8]}",
            description=(
                f"Discover robust, high-Sharpe (>1.25), low-turnover (<0.70) "
                f"alpha signals for {topic}"
            ),
            target_universe=univ,
            target_region=reg,
            max_hypotheses=max_hypotheses,
            max_experiments_per_hypothesis=max_experiments_per_hypothesis,
        )

    def formulate_hypothesis(
        self,
        *,
        goal: ResearchGoal,
        statement: str,
        title: str = "",
        rationale: str = "",
        tags: list[str] | None = None,
        parent_hypothesis_id: str | None = None,
        contract: HypothesisContract | None = None,
    ) -> ResearchHypothesis:
        """Formulate a fresh ResearchHypothesis with cross-run memory awareness."""
        hyp_id = f"hyp-{uuid.uuid4().hex[:8]}"
        hyp = ResearchHypothesis(
            hypothesis_id=hyp_id,
            goal_id=goal.goal_id,
            title=title or statement[:60],
            statement=statement,
            status=(
                HypothesisStatus.ACTIVE
                if contract and contract.falsification_criteria
                else HypothesisStatus.EXPLORATION_ONLY
            ),
            rationale=rationale,
            mechanism=contract.mechanism if contract else None,
            expected_direction=contract.expected_direction if contract else None,
            horizon=contract.horizon if contract else None,
            conditioning=list(contract.conditioning) if contract else [],
            falsification_criteria=list(contract.falsification_criteria)
            if contract
            else [],
            provenance_refs=list(contract.provenance_refs) if contract else [],
            tags=tags or [],
            parent_hypothesis_id=parent_hypothesis_id,
            created_at=utc_now(),
            updated_at=utc_now(),
        )
        self.memory.add_hypothesis(hyp)
        return hyp

    def formulate_hypothesis_from_opportunity(
        self,
        *,
        goal: ResearchGoal,
        opportunity: ResearchOpportunity,
        supporting_claim_ids: list[str] | None = None,
    ) -> ResearchHypothesis:
        """Formulate a structured ResearchHypothesis directly from an Opportunity."""
        statement = f"{opportunity.title}: {opportunity.economic_rationale}"
        opp_tag = str(getattr(opportunity, "category", "") or "general")
        hyp_id = f"hyp-{opp_tag.lower()[:8]}-{uuid.uuid4().hex[:6]}"
        falsif = [
            FalsificationCriterion(
                metric="sharpe",
                operator="<",
                threshold=1.25,
                window="in-sample",
            ),
            FalsificationCriterion(
                metric="turnover",
                operator=">",
                threshold=0.70,
                window="in-sample",
            ),
        ]
        # ADR-201: Derive opportunity categories directly from opportunity or candidate fields
        opp_cats = list(getattr(opportunity, "target_categories", None) or [])
        if not opp_cats and getattr(opportunity, "candidate_fields", None):
            # Extract categories from catalog metadata for the candidate fields
            cat_obj = getattr(self, "catalog", None)
            field_cats = {
                getattr(f, "category", "")
                for f in getattr(cat_obj, "fields", [])
                if getattr(f, "name", "") in opportunity.candidate_fields
                and getattr(f, "category", None)
            }
            opp_cats = [c for c in field_cats if c]
        if not opp_cats:
            opp_cats = ["Fundamental", "Analyst", "Price Volume"]
        opp_kws = getattr(opportunity, "target_keywords", None) or list(
            opportunity.candidate_fields[:10]
        )
        opp_descs = getattr(opportunity, "target_data_descriptions", None) or (
            [opportunity.economic_rationale[:256]]
            if opportunity.economic_rationale
            else [opportunity.title[:256]]
        )

        hyp = ResearchHypothesis(
            hypothesis_id=hyp_id,
            goal_id=goal.goal_id,
            title=opportunity.title[:60],
            statement=statement,
            status=HypothesisStatus.ACTIVE,
            rationale=opportunity.economic_rationale,
            mechanism=opportunity.economic_rationale[:8192],
            expected_direction=ExpectedDirection.POSITIVE,
            horizon=Horizon(value=20, unit=HorizonUnit.DAYS),
            conditioning=list(opportunity.candidate_fields[:64]),
            falsification_criteria=falsif,
            provenance_refs=[opportunity.opportunity_id],
            tags=[opp_tag, "autonomous_opportunity"],
            target_categories=opp_cats,
            target_field_keywords=opp_kws,
            target_data_descriptions=opp_descs,
            supporting_claim_ids=list(supporting_claim_ids or []),
            created_at=utc_now(),
            updated_at=utc_now(),
        )
        self.memory.add_hypothesis(hyp)
        return hyp

    def select_active_hypothesis(
        self,
        hypotheses: list[ResearchHypothesis],
        goal: ResearchGoal,
    ) -> ResearchHypothesis | None:
        """Select the next active hypothesis to investigate."""
        for hyp in hypotheses:
            if hyp.status in {HypothesisStatus.ACTIVE, HypothesisStatus.PROPOSED}:
                return hyp
        return None


class ExperimentPlanner:
    """Designs targeted experiments based on hypothesis, metrics, and reasons."""

    def __init__(
        self,
        catalog: BrainCatalog,
        memory: ResearchMemory | None = None,
        config: PlannerConfig | None = None,
        *,
        max_turnover: float = 0.70,
    ) -> None:
        self.catalog = catalog
        self.compiler = ExpressionCompiler(catalog)
        self.memory = memory or ResearchMemory()
        self.config = config or PlannerConfig()
        self.max_turnover = max_turnover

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
            penalty = 1.0 if turnover > 0.70 else 0.0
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
        if canonical_hypothesis_card is not None:
            if canonical_hypothesis_card.hypothesis_id != hypothesis.hypothesis_id:
                raise ValueError(
                    "canonical hypothesis card does not match planner hypothesis"
                )
            if (
                canonical_hypothesis_card.statement.strip()
                != hypothesis.statement.strip()
            ):
                raise ValueError(
                    "planner hypothesis statement diverges from canonical card"
                )
        prior_experiment_ids = prior_experiment_ids or [
            e.experiment_id for e in prior_experiments
        ]
        prior_fingerprints = prior_fingerprints or [
            e.candidate.fingerprint for e in prior_experiments
        ]
        prior_findings = prior_findings or findings or []
        cfg = planner_config or self.config
        if target_region is None or target_universe is None:
            dyn_reg, dyn_univ = cfg.select_region_universe(
                hypothesis=hypothesis,
                matrix_profile=matrix_profile,
                step_index=step_index,
            )
            reg = target_region or dyn_reg
            univ = target_universe or dyn_univ
        else:
            reg = target_region
            univ = target_universe

        # Keep the selected live simulation profile intact through planning.
        # The planner may still override the target region/universe explicitly,
        # but it must not silently replace profile fields such as neutralization,
        # truncation, or maxPosition/maxTrade with local defaults.
        sim_settings = {
            **DEFAULT_SIMULATION_SETTINGS,
            **(matrix_profile or {}),
            "region": reg,
            "universe": univ,
        }

        def _finalize(p: ExperimentPlan) -> ExperimentPlan:
            object.__setattr__(p, "target_region", reg)
            object.__setattr__(p, "target_universe", univ)
            merged = {
                **sim_settings,
                **getattr(p, "settings", {}),
                "region": reg,
                "universe": univ,
            }
            object.__setattr__(p, "settings", merged)
            if canonical_hypothesis_card is not None:
                object.__setattr__(p, "card_hash", canonical_hypothesis_card.card_hash)
                object.__setattr__(
                    p,
                    "required_intents",
                    list(canonical_hypothesis_card.required_intents),
                )
            if isinstance(p.parameters, dict):
                p.parameters["target_region"] = reg
                p.parameters["target_universe"] = univ
                p.parameters["settings"] = merged
                if canonical_hypothesis_card is not None:
                    p.parameters.update(
                        {
                            "hypothesis_id": canonical_hypothesis_card.hypothesis_id,
                            "card_hash": canonical_hypothesis_card.card_hash,
                            "required_intents": list(
                                canonical_hypothesis_card.required_intents
                            ),
                            "field_intent_map_status": field_intent_map.status.value
                            if field_intent_map
                            else None,
                            "prior_experiment_ids": list(prior_experiment_ids),
                            "prior_fingerprints": list(prior_fingerprints),
                            "prior_findings": [
                                item.finding_id
                                if isinstance(item, ResearchFinding)
                                else str(item)
                                for item in prior_findings
                            ],
                            "active_failure_code": active_failure_context.failure_code
                            if active_failure_context
                            else None,
                            "branch_directives": list(branch_directives or []),
                        }
                    )
            return p

        hyp_exps = [
            e for e in prior_experiments if e.hypothesis_id == hypothesis.hypothesis_id
        ]
        plan_id = f"plan-{uuid.uuid4().hex[:8]}"

        # Pick best branch leaf if branching occurred
        best_leaf = self.select_best_branch(
            hyp_exps, hypothesis_id=hypothesis.hypothesis_id
        )
        latest_exp = best_leaf or (hyp_exps[-1] if hyp_exps else None)
        if base_expression in ("PENDING_GENERATION", "", None) or (
            isinstance(base_expression, str) and base_expression.startswith("PENDING_")
        ):
            base_expression = None
        target_expr = (
            base_expression
            if base_expression is not None
            else (latest_exp.expression if latest_exp else None)
        )
        if target_expr in ("PENDING_GENERATION", "", None) or (
            isinstance(target_expr, str) and target_expr.startswith("PENDING_")
        ):
            target_expr = None

        # Explicit remediation candidates are the only permitted source when supplied.
        if remediation_candidates is not None:
            for candidate in remediation_candidates:
                validation = self.compiler.validate(candidate)
                if validation.valid and validation.normalized_expression != target_expr:
                    return _finalize(
                        ExperimentPlan(
                            plan_id=plan_id,
                            hypothesis_id=hypothesis.hypothesis_id,
                            objective="Evaluate explicit remediation candidate",
                            experiment_type=ExperimentType.MUTATION,
                            proposed_expression=validation.normalized_expression,
                            parameters={"source": "explicit_remediation"},
                            rationale="Candidate supplied explicitly and accepted by the active catalog.",
                            expected_information_gain=0.65,
                            expected_cost=1.0,
                            priority=1,
                            parent_experiment_id=latest_exp.experiment_id
                            if latest_exp
                            else None,
                        )
                    )
            raise ValueError(
                "no catalog-valid explicit remediation candidate is available"
            )

        # 1. Initial experiment if none exist
        if not hyp_exps and decision not in (
            ExperimentDecision.CROSSOVER,
            ExperimentDecision.EXPLORATION_JUMP,
            ExperimentDecision.ROBUSTNESS_TEST,
            ExperimentDecision.PORTFOLIO_TEST,
        ):
            # Apply learned intervention if prior findings warn of failure patterns
            if target_expr is not None:
                fields_in_expr = extract_expression_fields(target_expr)
                category_inferred = (
                    cartography.infer_category(target_expr)
                    if (cartography and hasattr(cartography, "infer_category"))
                    else None
                )
                category_str = str(category_inferred) if category_inferred else ""
                relevant_feedback = self.memory.query_relevant_feedback(
                    current_hypothesis=hypothesis.statement,
                    target_fields=fields_in_expr,
                    category=category_str,
                    top_k=5,
                )
                retrieved_items = self.memory.retrieve(
                    f"{hypothesis.statement} {target_expr}"
                )
                applicable_pats = self.memory.get_applicable_rejected_patterns(
                    target_category=category_inferred,
                    target_expression=target_expr,
                )
                has_turnover_failure = (
                    any(
                        "HIGH_TURNOVER" in item.summary
                        or "turnover" in item.summary.lower()
                        for item in retrieved_items
                    )
                    or any("HIGH_TURNOVER" in p for p in applicable_pats)
                    or any(
                        not r.is_positive
                        and (
                            r.turnover > 0.70
                            or "HIGH_TURNOVER" in " ".join(r.rejection_reasons).upper()
                            or "turnover" in r.lesson.lower()
                        )
                        for r in relevant_feedback
                    )
                )

                smoothing_ops = self._get_catalog_smoothing_operators()
                has_smoothing = any(op in target_expr for op in smoothing_ops)
                if has_turnover_failure and not has_smoothing:
                    smooth_ops = self._get_catalog_smoothing_operators()
                    h_seed = int(
                        hashlib.md5(
                            f"{target_expr}_{hypothesis.hypothesis_id}".encode()
                        ).hexdigest(),
                        16,
                    )
                    start_idx = h_seed % len(smooth_ops)
                    ordered_smooth = smooth_ops[start_idx:] + smooth_ops[:start_idx]
                    chosen_op = ordered_smooth[0]
                    prop = None
                    for op in ordered_smooth:
                        if op.startswith("group_"):
                            continue
                        cand = f"{op}({target_expr}, 5)"
                        val = self.compiler.validate(cand)
                        if val.valid:
                            chosen_op = op
                            prop = val.normalized_expression
                            break
                    if prop is None:
                        chosen_op = next(
                            (op for op in ordered_smooth if op.startswith("ts_")),
                            "ts_decay_linear",
                        )
                        prop = f"{chosen_op}({target_expr}, 5)"

                    return _finalize(
                        ExperimentPlan(
                            plan_id=plan_id,
                            hypothesis_id=hypothesis.hypothesis_id,
                            objective=(
                                f"Cross-run learned intervention: apply time-series {chosen_op} "
                                "smoothing to avoid known high-turnover failure"
                            ),
                            experiment_type=ExperimentType.SMOOTHING,
                            proposed_expression=prop,
                            parameters={
                                "operator": chosen_op,
                                "window": 5,
                                "source": "cross_run_memory",
                            },
                            rationale=(
                                "Cross-run memory indicates raw formulation suffers "
                                f"from excessive turnover. Proactively smoothed with {chosen_op}."
                            ),
                            expected_information_gain=0.85,
                            expected_cost=1.0,
                            priority=1,
                        )
                    )

            return _finalize(
                ExperimentPlan(
                    plan_id=plan_id,
                    hypothesis_id=hypothesis.hypothesis_id,
                    objective=(
                        f"Test initial baseline expression for hypothesis: "
                        f"'{hypothesis.statement}'"
                    ),
                    experiment_type=ExperimentType.INITIAL_ALPHA,
                    proposed_expression=None,
                    rationale=(
                        "Establish quantitative baseline signal strength "
                        "and execution profile."
                    ),
                    expected_information_gain=0.9,
                    expected_cost=1.0,
                    priority=1,
                )
            )

        if target_expr is None and latest_exp is not None:
            target_expr = latest_exp.expression

        # 2. Planning based on research decision and prior failures
        failures = latest_exp.rejection_reasons if latest_exp else []
        failure_str = " ".join(failures).upper()
        all_culprits = list(diagnostic_culprits or [])
        all_directives = list(reflection_directives or [])
        if findings:
            for f in findings:
                if f.failure_patterns:
                    all_culprits.extend(f.failure_patterns)
                if f.recommended_next_actions:
                    all_directives.extend(f.recommended_next_actions)
        culprit_str = " ".join(str(c) for c in all_culprits).upper()
        directive_str = " ".join(str(d) for d in all_directives).upper()
        combined_failure_str = f"{failure_str} {culprit_str} {directive_str}".strip()

        if decision in {
            ExperimentDecision.ROBUSTNESS_TEST,
            ExperimentDecision.PORTFOLIO_TEST,
            ExperimentDecision.CROSSOVER,
            ExperimentDecision.EXPLORATION_JUMP,
            ExperimentDecision.MUTATE_CANDIDATE,
        }:
            if target_expr is None:
                raise ValueError(
                    f"{decision.value} requires an explicit candidate expression; "
                    "planner will not invent a baseline expression"
                )
            if decision == ExperimentDecision.ROBUSTNESS_TEST:
                return _finalize(
                    self._plan_robustness_test(
                        plan_id, hypothesis, latest_exp, target_expr
                    )
                )

            if decision == ExperimentDecision.PORTFOLIO_TEST:
                return _finalize(
                    self._plan_portfolio_test(
                        plan_id, hypothesis, latest_exp, target_expr
                    )
                )

            if decision == ExperimentDecision.CROSSOVER:
                return _finalize(
                    self._plan_crossover(
                        plan_id, hypothesis, latest_exp, target_expr, prior_experiments
                    )
                )

            if decision == ExperimentDecision.MUTATE_CANDIDATE:
                return _finalize(
                    self._plan_mutation(plan_id, hypothesis, latest_exp, target_expr)
                )

            if decision == ExperimentDecision.EXPLORATION_JUMP:
                return _finalize(
                    self._plan_exploration_jump(
                        plan_id,
                        hypothesis,
                        latest_exp,
                        target_expr,
                        required_fields=[
                            field_name
                            for binding in (
                                field_intent_map.bindings if field_intent_map else []
                            )
                            for field_name in binding.selected_fields
                        ],
                        excluded_expressions=[e.expression for e in prior_experiments],
                    )
                )

        # Trigger evolutionary refinement when latest experiment passed evaluation or showed positive signal without blocking failures
        if latest_exp is not None and target_expr is not None:
            latest_passed = bool(latest_exp.passed)
            latest_sharpe = (
                float(latest_exp.metrics.get("sharpe", 0.0) or 0.0)
                if latest_exp.metrics
                else 0.0
            )
            latest_fitness = (
                float(latest_exp.metrics.get("fitness", 0.0) or 0.0)
                if latest_exp.metrics
                else 0.0
            )
            latest_pnl = (
                float(latest_exp.metrics.get("pnl", 0.0) or 0.0)
                if latest_exp.metrics
                else 0.0
            )
            if (latest_passed and not failures) or (
                not failures
                and (
                    latest_sharpe >= 0.40
                    or latest_pnl > 0.0
                    or (latest_sharpe >= 1.0 and latest_fitness >= 0.5)
                )
            ):
                prior_passed = [
                    e
                    for e in prior_experiments
                    if e.experiment_id != latest_exp.experiment_id
                    and (
                        e.passed
                        or (
                            e.metrics
                            and float(e.metrics.get("sharpe", 0.0) or 0.0) >= 1.0
                        )
                    )
                ]
                if prior_passed:
                    return _finalize(
                        self._plan_crossover(
                            plan_id,
                            hypothesis,
                            latest_exp,
                            target_expr,
                            prior_experiments,
                        )
                    )
                return _finalize(
                    self._plan_mutation(plan_id, hypothesis, latest_exp, target_expr)
                )

        # Portfolio redundancy & factor category saturation feedback loop
        is_saturated = False
        if cartography is not None and target_expr:
            cat_name = (
                cartography.infer_category(target_expr)
                if hasattr(cartography, "infer_category")
                else None
            )
            if cat_name and hasattr(cartography, "is_category_saturated"):
                is_saturated = cartography.is_category_saturated(cat_name)

        if (
            "PORTFOLIO_CORRELATION_TOO_HIGH" in failure_str
            or "FACTOR_CATEGORY_SATURATED" in failure_str
            or is_saturated
        ):
            if target_expr is None:
                raise ValueError(
                    "portfolio orthogonality planning requires an explicit candidate expression"
                )
            base_exp = target_expr
            supported_ortho = self._get_catalog_orthogonal_candidates(base_exp)
            fresh_ortho = [cand for cand in supported_ortho if cand[0] not in base_exp]
            pool = fresh_ortho or supported_ortho
            h_seed = int(
                hashlib.md5(
                    f"{base_exp}_{hypothesis.hypothesis_id}".encode()
                ).hexdigest(),
                16,
            )
            start_idx = h_seed % len(pool)
            ordered_pool = pool[start_idx:] + pool[:start_idx]

            chosen_op, prop_expr, extra_params = ordered_pool[0]
            for op, cand_expr, params in ordered_pool:
                val = self.compiler.validate(cand_expr)
                if val.valid:
                    chosen_op, prop_expr, extra_params = (
                        op,
                        val.normalized_expression,
                        params,
                    )
                    break

            return _finalize(
                ExperimentPlan(
                    plan_id=plan_id,
                    hypothesis_id=hypothesis.hypothesis_id,
                    objective=(
                        "Apply portfolio feedback: transform alpha to eliminate redundancy "
                        "and create a diversifying formulation"
                    ),
                    experiment_type=ExperimentType.NEUTRALIZATION,
                    proposed_expression=prop_expr,
                    parameters={
                        "portfolio_feedback_applied": True,
                        "source": "portfolio_cartography",
                        **extra_params,
                    },
                    rationale=(
                        "Prior experiment indicated high correlation redundancy "
                        f"or factor saturation. Refactoring with {chosen_op} for orthogonal alpha discovery."
                    ),
                    expected_information_gain=0.85,
                    expected_cost=1.0,
                    priority=1,
                    parent_experiment_id=latest_exp.experiment_id
                    if latest_exp
                    else None,
                )
            )

        # 3. Targeted adjustments for specific failure modes
        actual_turnover = (
            float(latest_exp.metrics.get("turnover", 0.0))
            if latest_exp and latest_exp.metrics
            else 0.0
        )
        has_high_turnover_failure = (
            any("HIGH_TURNOVER" in r or "TURNOVER_EXCEEDS" in r for r in failures)
            or actual_turnover > self.max_turnover
            or "HIGH_TURNOVER" in failure_str
        )
        if has_high_turnover_failure:
            decay_window = _select_decay_window(
                hypothesis=hypothesis,
                target_expr=target_expr,
                is_high_turnover=True,
            )
            available_smooth = self._get_catalog_smoothing_operators()
            fresh_smooth = [
                op for op in available_smooth if op not in (target_expr or "")
            ]
            smooth_pool = fresh_smooth or available_smooth
            h_seed = int(
                hashlib.md5(
                    f"{target_expr}_{hypothesis.hypothesis_id}".encode()
                ).hexdigest(),
                16,
            )
            start_idx = h_seed % len(smooth_pool)
            ordered_smooth = smooth_pool[start_idx:] + smooth_pool[:start_idx]

            chosen_smooth = next(
                (op for op in ordered_smooth if op.startswith("ts_")),
                ordered_smooth[0],
            )
            prop = None
            for op in ordered_smooth:
                if op.startswith("group_"):
                    continue
                cand_expr = f"{op}({target_expr}, {decay_window})"
                val = self.compiler.validate(cand_expr)
                if val.valid:
                    chosen_smooth = op
                    prop = val.normalized_expression
                    break
            if prop is None:
                for op in ordered_smooth:
                    if op.startswith("group_"):
                        continue
                    cand_expr = f"{op}(rank({target_expr}), {decay_window})"
                    val = self.compiler.validate(cand_expr)
                    if val.valid:
                        chosen_smooth = op
                        prop = val.normalized_expression
                        break
            if prop is None:
                chosen_smooth = next(
                    (op for op in ordered_smooth if op.startswith("ts_")),
                    "ts_decay_linear",
                )
                prop = f"{chosen_smooth}({target_expr}, {decay_window})"

            p_turnover = latest_exp.metrics.get("turnover", 0.0) if latest_exp else 0.0
            return _finalize(
                ExperimentPlan(
                    plan_id=plan_id,
                    hypothesis_id=hypothesis.hypothesis_id,
                    objective=(
                        f"Mitigate excessive turnover (< {self.max_turnover:.2f}) "
                        f"via time-series {chosen_smooth} smoothing"
                    ),
                    experiment_type=ExperimentType.SMOOTHING,
                    proposed_expression=prop,
                    parameters={"operator": chosen_smooth, "window": decay_window},
                    rationale=(
                        f"Prior turnover {p_turnover:.2f} exceeded threshold {self.max_turnover:.2f}. "
                        f"{chosen_smooth} smoothing reduces position churn."
                    ),
                    expected_information_gain=0.75,
                    expected_cost=1.0,
                    priority=2,
                    parent_experiment_id=latest_exp.experiment_id
                    if latest_exp
                    else None,
                )
            )

        latest_pnl_val = (
            float(latest_exp.metrics.get("pnl", 0.0) or 0.0)
            if (latest_exp and latest_exp.metrics)
            else 0.0
        )
        latest_sharpe_val = (
            float(latest_exp.metrics.get("sharpe", 0.0) or 0.0)
            if (latest_exp and latest_exp.metrics)
            else 0.0
        )
        latest_turnover_val = (
            float(latest_exp.metrics.get("turnover", 0.0) or 0.0)
            if (latest_exp and latest_exp.metrics)
            else 0.0
        )
        is_high_pnl_or_promising_low_turnover = (
            latest_pnl_val >= 200_000.0
            or (latest_turnover_val < 0.10 and latest_turnover_val > 0.0)
            or (
                latest_sharpe_val >= 0.40
                and latest_turnover_val < 0.15
                and latest_turnover_val > 0.0
            )
        )
        has_conc_weight_or_high_pnl = (
            "CONCENTRATED_WEIGHT" in combined_failure_str
            or "SUB_UNIVERSE" in combined_failure_str
            or "WEIGHT CONCENTRATION" in combined_failure_str
            or "WEIGHT_CONCENTRATION" in combined_failure_str
            or is_high_pnl_or_promising_low_turnover
            or (
                target_expr is not None
                and (latest_pnl_val > 200000.0 or latest_sharpe_val >= 1.0)
                and not any(
                    g_op in target_expr
                    for g_op in ("group_neutralize", "group_rank", "group_zscore")
                )
            )
        )
        if has_conc_weight_or_high_pnl:
            clean_target = (target_expr or "close").strip()
            pattern = r"(ts_mean|ts_decay_linear|ts_decay_exp_window|ts_zscore|ts_std_dev)\((.*),\s*\d+\)"
            reduced_2 = re.sub(pattern, r"\1(\2, 2)", clean_target)
            reduced_4 = re.sub(pattern, r"\1(\2, 4)", clean_target)
            reduced_5 = re.sub(pattern, r"\1(\2, 5)", clean_target)
            reduced_10 = re.sub(pattern, r"\1(\2, 10)", clean_target)
            subind_cands = []
            for r_expr in (reduced_2, reduced_4, reduced_5, reduced_10):
                if r_expr != clean_target:
                    subind_cands.append(f"group_neutralize({r_expr}, subindustry)")
                    subind_cands.append(f"group_rank({r_expr}, subindustry)")
            subind_cands.extend(
                [
                    f"group_neutralize({clean_target}, subindustry)",
                    f"group_rank({clean_target}, subindustry)",
                    f"group_zscore({clean_target}, subindustry)",
                    f"group_neutralize(ts_decay_linear({clean_target}, 2), subindustry)",
                    f"group_neutralize(ts_decay_linear({clean_target}, 4), subindustry)",
                    f"group_neutralize(ts_decay_linear({clean_target}, 5), subindustry)",
                ]
            )
            prop = None
            chosen_op = "group_neutralize"
            chosen_params = {"operator": "group_neutralize", "group": "subindustry"}
            for cand in subind_cands:
                val = self.compiler.validate(cand)
                if val.valid:
                    prop = val.normalized_expression
                    chosen_op = cand.split("(")[0]
                    break
            if prop is None:
                prop = f"group_neutralize({clean_target}, subindustry)"

            obj = (
                "Eliminate sub-universe concentration risk via winsorization"
                if chosen_op == "winsorize"
                else f"Eliminate sub-universe concentration risk via cross-sectional {chosen_op}"
            )
            return _finalize(
                ExperimentPlan(
                    plan_id=plan_id,
                    hypothesis_id=hypothesis.hypothesis_id,
                    objective=obj,
                    experiment_type=ExperimentType.NEUTRALIZATION,
                    proposed_expression=prop,
                    parameters=chosen_params,
                    rationale=(
                        f"Concentrated weight failed. Normalizing signal with {chosen_op} "
                        "distributes portfolio weights safely."
                    ),
                    expected_information_gain=0.70,
                    expected_cost=1.0,
                    priority=2,
                    parent_experiment_id=latest_exp.experiment_id
                    if latest_exp
                    else None,
                )
            )

        if (
            "LOW_SHARPE" in failure_str
            or "LOW_FITNESS" in failure_str
            or "THRESHOLD_FAILED:SHARPE" in failure_str
            or "THRESHOLD_FAILED:FITNESS" in failure_str
        ):
            p_sharpe = latest_exp.metrics.get("sharpe", 0.0) if latest_exp else 0.0
            if target_expr and _is_overly_nested(target_expr):
                flatten_candidates = self._get_catalog_orthogonal_candidates(
                    target_expr
                )
                if not flatten_candidates:
                    raise ValueError(
                        "no catalog-valid flattening intervention is available"
                    )
                chosen_op, chosen_expr, chosen_meta = flatten_candidates[0]
                prop = chosen_expr
                prop_params = {
                    "interaction": "catalog_structural_flattening",
                    **chosen_meta,
                }
                obj = "Enhance signal-to-noise ratio by simplifying overly nested alpha"
                rat = f"Prior Sharpe {p_sharpe:.2f} was weak with excessive nesting. Testing catalog-derived structural variation."
            else:
                clean_t = (target_expr or "close").strip()
                ranked_t = (
                    clean_t if clean_t.startswith("rank(") else f"rank({clean_t})"
                )

                interaction_candidates: list[
                    tuple[str, str, dict[str, Any], str, str]
                ] = []

                # 1. Volatility normalization
                if (
                    "returns" in self.catalog.field_names
                    and "ts_std_dev" in self.catalog.operator_map
                    and "divide" in self.catalog.operator_map
                ):
                    interaction_candidates.append(
                        (
                            "vol_normalization",
                            f"divide({ranked_t}, add(ts_std_dev(returns, 20), 0.001))",
                            {"interaction": "volatility_normalization"},
                            "Enhance signal-to-noise ratio and Sharpe ratio via volatility normalization",
                            f"Prior Sharpe {p_sharpe:.2f} was weak. Volatility normalization scales down high-volatility positions.",
                        )
                    )

                # 2. Time-series z-score scaling
                if "ts_zscore" in self.catalog.operator_map:
                    interaction_candidates.append(
                        (
                            "ts_zscore",
                            f"ts_zscore({clean_t}, 20)",
                            {"interaction": "ts_zscore"},
                            "Enhance signal-to-noise ratio and Sharpe ratio via time-series z-score normalization",
                            f"Prior Sharpe {p_sharpe:.2f} was weak. Time-series z-score standardizes signal magnitude.",
                        )
                    )

                # 3. Time-series rank persistence
                if "ts_rank" in self.catalog.operator_map:
                    interaction_candidates.append(
                        (
                            "ts_rank",
                            f"ts_rank({clean_t}, 20)",
                            {"interaction": "ts_rank"},
                            "Enhance signal-to-noise ratio and Sharpe ratio via time-series rank persistence",
                            f"Prior Sharpe {p_sharpe:.2f} was weak. Time-series ranking isolates persistent signals.",
                        )
                    )

                if not interaction_candidates:
                    raise ValueError(
                        "no catalog-valid low-performance intervention is available"
                    )

                h_seed = int(
                    hashlib.md5(
                        f"{clean_t}_{hypothesis.hypothesis_id}".encode()
                    ).hexdigest(),
                    16,
                )
                start_idx = h_seed % len(interaction_candidates)
                ordered_interactions = (
                    interaction_candidates[start_idx:]
                    + interaction_candidates[:start_idx]
                )

                prop = None
                prop_params = ordered_interactions[0][2]
                obj = ordered_interactions[0][3]
                rat = ordered_interactions[0][4]

                for name, expr_str, params, o_text, r_text in ordered_interactions:
                    val = self.compiler.validate(expr_str)
                    if val.valid:
                        prop = val.normalized_expression
                        prop_params = params
                        obj = o_text
                        rat = r_text
                        break

                if prop is None:
                    raise ValueError(
                        "no catalog-valid low-performance intervention is available"
                    )

            return _finalize(
                ExperimentPlan(
                    plan_id=plan_id,
                    hypothesis_id=hypothesis.hypothesis_id,
                    objective=obj,
                    experiment_type=ExperimentType.MUTATION,
                    proposed_expression=prop,
                    parameters=prop_params,
                    rationale=rat,
                    expected_information_gain=0.65,
                    expected_cost=1.0,
                    priority=3,
                    parent_experiment_id=latest_exp.experiment_id
                    if latest_exp
                    else None,
                )
            )

        # Fallback structural variant
        clean_target = (target_expr or "").strip()
        if not clean_target:
            fallbacks = _catalog_fallback_expressions(self.catalog, 1)
            fallback = (
                fallbacks[0]
                if fallbacks
                else (
                    next(iter(self.catalog.field_names))
                    if self.catalog.field_names
                    else "close"
                )
            )
        else:
            fallback = clean_target
        val = self.compiler.validate(fallback)
        if not val.valid:
            raise ValueError("no catalog-valid fallback expression is available")
        final_fallback = val.normalized_expression
        return _finalize(
            ExperimentPlan(
                plan_id=plan_id,
                hypothesis_id=hypothesis.hypothesis_id,
                objective="Explore normalized structural variation of alpha expression",
                experiment_type=ExperimentType.MUTATION,
                proposed_expression=final_fallback,
                parameters={"operator": "normalization"},
                rationale=(
                    "Testing structural variation to improve overall fitness and stability."
                ),
                expected_information_gain=0.50,
                expected_cost=1.0,
                priority=4,
                parent_experiment_id=latest_exp.experiment_id if latest_exp else None,
            )
        )

    def _get_catalog_smoothing_operators(self) -> list[str]:
        """Derive smoothing candidates from catalog metadata without named preference."""
        candidates: list[str] = []
        for op_name, op in sorted(self.catalog.operator_map.items()):
            if op.min_args > 2 or op.max_args < 2:
                continue
            cat_clean = str(op.category or "").lower().replace("_", " ")
            text = f"{op_name} {cat_clean} {op.description or ''}".lower()
            if (
                "time series" in cat_clean or op_name.lower().startswith("ts_")
            ) and op.min_args <= 2 <= op.max_args:
                if any(
                    term in text
                    for term in (
                        "moving average",
                        "weighted average",
                        "exponential average",
                        "rolling arithmetic average",
                        "rolling average",
                        "decay",
                        "mean",
                    )
                ):
                    candidates.append(op_name)
        if not candidates:
            for op_name, op in sorted(self.catalog.operator_map.items()):
                if op.min_args <= 2 <= op.max_args and op_name.lower().startswith(
                    "ts_"
                ):
                    candidates.append(op_name)
        return candidates or ["ts_decay_linear", "ts_mean"]

    def _get_catalog_orthogonal_candidates(
        self, base_exp: str
    ) -> list[tuple[str, str, dict[str, Any]]]:
        """Derive compatible orthogonalization/neutralization candidates from catalog."""
        candidates: list[tuple[str, str, dict[str, Any]]] = []
        group_ops = [
            op_name
            for op_name, op in sorted(self.catalog.operator_map.items())
            if op.min_args <= 2 <= op.max_args
            and "group"
            in f"{op_name} {op.category or ''} {op.description or ''}".lower()
        ]
        group_fields = sorted(
            list(
                dict.fromkeys(
                    [
                        "subindustry",
                        "industry",
                        "sector",
                        *[
                            field.name
                            for field in self.catalog.fields
                            if (field.data_type or "").lower()
                            in {"group", "classification"}
                            or (field.category or "").lower()
                            in {"group", "classification"}
                        ],
                    ]
                )
            ),
            key=lambda g: (
                0 if g == "subindustry" else (1 if g == "industry" else 2),
                g,
            ),
        )
        if not group_fields:
            return candidates
        for op in group_ops:
            for group in group_fields:
                candidate = f"{op}({base_exp}, {group})"
                if self.compiler.validate(candidate).valid:
                    candidates.append((op, candidate, {"operator": op, "group": group}))
        if "winsorize" in self.catalog.operator_map:
            candidates.append(
                (
                    "winsorize",
                    f"winsorize({base_exp})",
                    {"operator": "winsorize"},
                )
            )
        return candidates

    def _get_catalog_weight_candidates(
        self, clean_target: str
    ) -> list[tuple[str, str, str, dict[str, Any]]]:
        """Derive compatible cross-sectional weight/distribution candidates from catalog."""
        candidates: list[tuple[str, str, str, dict[str, Any]]] = []
        group_fields = sorted(
            list(
                dict.fromkeys(
                    [
                        "subindustry",
                        "industry",
                        "sector",
                        *[
                            field.name
                            for field in self.catalog.fields
                            if (field.data_type or "").lower()
                            in {"group", "classification"}
                            or (field.category or "").lower()
                            in {"group", "classification"}
                        ],
                    ]
                )
            ),
            key=lambda g: (
                0 if g == "subindustry" else (1 if g == "industry" else 2),
                g,
            ),
        )
        group_ops = [
            name
            for name, op in sorted(self.catalog.operator_map.items())
            if op.min_args <= 2 <= op.max_args
            and "group" in f"{name} {op.category or ''} {op.description or ''}".lower()
        ]
        group_ops.sort(
            key=lambda op: (
                0
                if op
                in ("group_neutralize", "group_rank", "group_zscore", "group_scale")
                else 1,
                op,
            )
        )
        for g_op in group_ops:
            for group in group_fields:
                raw = f"{g_op}({clean_target}, {group})"
                ranked = f"{g_op}(rank({clean_target}), {group})"
                if self.compiler.validate(raw).valid:
                    candidates.append(
                        (g_op, raw, ranked, {"operator": g_op, "group": group})
                    )
        for name, op_obj in sorted(self.catalog.operator_map.items()):
            if op_obj.min_args <= 2 <= op_obj.max_args and any(
                term
                in f"{name} {op_obj.category or ''} {op_obj.description or ''}".lower()
                for term in ("bound", "winsor", "clip")
            ):
                raw = f"{name}({clean_target}, 3)"
                ranked = f"{name}(rank({clean_target}), 3)"
                if self.compiler.validate(raw).valid:
                    candidates.append(
                        (name, raw, ranked, {"operator": name, "limit": 3})
                    )
        return candidates

    def _plan_robustness_test(
        self,
        plan_id: str,
        hypothesis: ResearchHypothesis,
        latest_exp: Experiment | None,
        target_expr: str,
    ) -> ExperimentPlan:
        decay_op = next(
            (
                op
                for op in ("ts_decay_linear", "ts_decay_exp_window")
                if op in self.catalog.operator_map
            ),
            None,
        )
        proposed = (
            f"{decay_op}({target_expr}, 8)"
            if decay_op and "decay" not in target_expr
            else target_expr
        )
        return ExperimentPlan(
            plan_id=plan_id,
            hypothesis_id=hypothesis.hypothesis_id,
            objective="Perform multi-decay robustness test on promising candidate",
            experiment_type=ExperimentType.ROBUSTNESS_TEST,
            proposed_expression=proposed,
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
        sharpe = (
            float(latest_exp.metrics.get("sharpe", 0.0) or 0.0)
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
        is_high_pnl_or_promising = (
            (pnl > 200000.0)
            or (turnover < 0.10 and turnover > 0.0)
            or (sharpe >= 0.20 and turnover < 0.15)
            or has_concentrated
        )

        proposed = None
        if is_high_pnl_or_promising and target_expr:
            pattern = r"(ts_mean|ts_decay_linear|ts_decay_exp_window|ts_zscore|ts_std_dev)\((.*),\s*\d+\)"
            for w in (2, 4, 5, 10):
                if re.search(pattern, target_expr):
                    reduced_expr = re.sub(
                        pattern, r"\g<1>(\g<2>, " + str(w) + ")", target_expr
                    )
                else:
                    reduced_expr = f"ts_decay_linear({target_expr}, {w})"

                cand_expr_rn = f"group_neutralize(group_rank({reduced_expr}, subindustry), subindustry)"
                val = self.compiler.validate(cand_expr_rn)
                if val.valid:
                    proposed = val.normalized_expression
                    break

                cand_expr = f"group_neutralize({reduced_expr}, subindustry)"
                val = self.compiler.validate(cand_expr)
                if val.valid:
                    proposed = val.normalized_expression
                    break

                cand_expr_z = f"group_zscore({reduced_expr}, subindustry)"
                val = self.compiler.validate(cand_expr_z)
                if val.valid:
                    proposed = val.normalized_expression
                    break

        if not proposed:
            mutation_expr = exploration_jump(target_expr, catalog=self.catalog)
            val = self.compiler.validate(mutation_expr)
            proposed = val.normalized_expression if val.valid else target_expr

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
            fallback_pool = _catalog_fallback_expressions(self.catalog, 8)
            fallback_pool = [expr for expr in fallback_pool if expr != target_expr]
            if fallback_pool:
                partner_expr = fallback_pool[0]
            else:
                partner_expr = target_expr

        offspring = ast_crossover(
            target_expr, partner_expr, catalog=self.catalog, max_offspring=3
        )
        proposed = (
            offspring[0]
            if offspring
            else exploration_jump(target_expr, catalog=self.catalog)
        )

        return ExperimentPlan(
            plan_id=plan_id,
            hypothesis_id=hypothesis.hypothesis_id,
            objective="Perform AST Subtree Crossover combining parent signals to generate novel multi-factor offspring",
            experiment_type=ExperimentType.CROSSOVER,
            proposed_expression=proposed,
            parameters={
                "decision": ExperimentDecision.CROSSOVER.value,
                "parent_a": target_expr,
                "parent_b": partner_expr,
            },
            rationale="Recombining subtrees from complementary parent alphas to escape local optima.",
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
        *,
        required_fields: list[str] | None = None,
        excluded_expressions: list[str] | None = None,
    ) -> ExperimentPlan:
        allowed = list(required_fields) if required_fields else None
        jump_expr = exploration_jump(
            target_expr, catalog=self.catalog, allowed_fields=allowed
        )
        if (not jump_expr or jump_expr == target_expr) and required_fields:
            all_excluded = list(
                dict.fromkeys([*(excluded_expressions or []), target_expr])
            )
            semantic_fallbacks = _catalog_fallback_expressions(
                self.catalog,
                limit=1,
                required_fields=required_fields,
                excluded_expressions=all_excluded,
            )
            if semantic_fallbacks:
                jump_expr = semantic_fallbacks[0]
        return ExperimentPlan(
            plan_id=plan_id,
            hypothesis_id=hypothesis.hypothesis_id,
            objective="Execute Exploration Jump: inject orthogonal factor to escape local optima stagnation",
            experiment_type=ExperimentType.EXPLORATION_JUMP,
            proposed_expression=jump_expr,
            parameters={
                "decision": ExperimentDecision.EXPLORATION_JUMP.value,
                "stagnation_escaped": True,
            },
            rationale="Alpha Sharpe stagnated over 3 consecutive mutations (< 0.05 gain). Injected orthogonal factor from catalog.",
            expected_information_gain=0.90,
            expected_cost=1.0,
            priority=1,
            parent_experiment_id=latest_exp.experiment_id if latest_exp else None,
        )

    def plan_decay_sweep(
        self,
        *,
        hypothesis: ResearchHypothesis,
        target_expression: str,
        windows: list[int] | None = None,
        planner_config: PlannerConfig | None = None,
        matrix_profile: dict[str, Any] | None = None,
        step_index: int | None = None,
        target_region: str | None = None,
        target_universe: str | None = None,
    ) -> list[ExperimentPlan]:
        """Sweep decay lookback windows d in {3, 5, 8, 10, 15, 20}."""
        cfg = planner_config or self.config
        if target_region is None or target_universe is None:
            dyn_reg, dyn_univ = cfg.select_region_universe(
                hypothesis=hypothesis,
                matrix_profile=matrix_profile,
                step_index=step_index,
            )
            reg = target_region or dyn_reg
            univ = target_universe or dyn_univ
        else:
            reg = target_region
            univ = target_universe

        sim_settings = {
            **DEFAULT_SIMULATION_SETTINGS,
            "region": reg,
            "universe": univ,
        }

        sweep_windows = windows or [3, 5, 8, 10, 15, 20]
        plans: list[ExperimentPlan] = []
        for w in sweep_windows:
            plan_id = f"plan-{uuid.uuid4().hex[:8]}"
            if "ts_decay_linear" in target_expression:
                expr_w = re.sub(
                    r"ts_decay_linear((.+),s*d+)",
                    f"ts_decay_linear(\1, {w})",
                    target_expression,
                )
            else:
                raise ValueError(
                    "decay sweep requires a target expression already using a catalog-supported temporal operator"
                )
            val = self.compiler.validate(expr_w)
            if not val.valid:
                raise ValueError(f"invalid robustness perturbation: {val.errors}")
            prop = val.normalized_expression
            p = ExperimentPlan(
                plan_id=plan_id,
                hypothesis_id=hypothesis.hypothesis_id,
                objective=f"Decay window parameter sweep for w={w}",
                experiment_type=ExperimentType.ROBUSTNESS_TEST,
                proposed_expression=prop,
                target_region=reg,
                target_universe=univ,
                settings=sim_settings,
                parameters={
                    "operator": "ts_decay_linear",
                    "window": w,
                    "target_region": reg,
                    "target_universe": univ,
                    "settings": sim_settings,
                },
                rationale=(f"Evaluating alpha stability across decay window d={w}."),
                expected_information_gain=0.80,
                expected_cost=1.0,
                priority=1,
            )
            plans.append(p)
        return plans


def create_research_plan(
    hypothesis: ResearchHypothesis,
    planner_config: PlannerConfig | None = None,
    matrix_profile: dict[str, Any] | None = None,
    step_index: int | None = None,
    target_region: str | None = None,
    target_universe: str | None = None,
    prior_experiments: list[Experiment] | None = None,
    decision: ExperimentDecision = ExperimentDecision.CONTINUE_HYPOTHESIS,
    base_expression: str | None = None,
    experiment_planner: ExperimentPlanner | None = None,
    catalog: BrainCatalog | None = None,
) -> ExperimentPlan:
    """Create a research plan with dynamically selected target_region and target_universe."""
    config = planner_config or PlannerConfig()

    if target_region is None or target_universe is None:
        dyn_region, dyn_universe = config.select_region_universe(
            hypothesis=hypothesis,
            matrix_profile=matrix_profile,
            step_index=step_index,
        )
        resolved_region = target_region or dyn_region
        resolved_universe = target_universe or dyn_universe
    else:
        resolved_region = target_region
        resolved_universe = target_universe

    exp_planner = experiment_planner
    if exp_planner is None and catalog is not None:
        exp_planner = ExperimentPlanner(catalog=catalog, config=config)

    if exp_planner is not None:
        plan = exp_planner.plan_next_experiment(
            hypothesis=hypothesis,
            prior_experiments=prior_experiments or [],
            decision=decision,
            base_expression=base_expression,
            target_region=resolved_region,
            target_universe=resolved_universe,
            planner_config=config,
            matrix_profile=matrix_profile,
            step_index=step_index,
        )
    else:
        plan_id = f"plan-{uuid.uuid4().hex[:8]}"
        sim_settings = {
            **DEFAULT_SIMULATION_SETTINGS,
            **(matrix_profile or {}),
            "region": resolved_region,
            "universe": resolved_universe,
        }
        plan = ExperimentPlan(
            plan_id=plan_id,
            hypothesis_id=hypothesis.hypothesis_id,
            objective=f"Test initial baseline expression for hypothesis: '{hypothesis.statement}'",
            experiment_type=ExperimentType.INITIAL_ALPHA,
            proposed_expression=base_expression,
            target_region=resolved_region,
            target_universe=resolved_universe,
            settings=sim_settings,
            parameters={
                "target_region": resolved_region,
                "target_universe": resolved_universe,
                "settings": sim_settings,
            },
            rationale="Establish quantitative baseline signal strength for selected region/universe.",
        )

    object.__setattr__(plan, "target_region", resolved_region)
    object.__setattr__(plan, "target_universe", resolved_universe)
    sim_settings = {
        **DEFAULT_SIMULATION_SETTINGS,
        **(matrix_profile or {}),
        **getattr(plan, "settings", {}),
        "region": resolved_region,
        "universe": resolved_universe,
    }
    object.__setattr__(plan, "settings", sim_settings)

    if hasattr(plan, "parameters") and isinstance(plan.parameters, dict):
        plan.parameters["target_region"] = resolved_region
        plan.parameters["target_universe"] = resolved_universe
        plan.parameters["settings"] = sim_settings

    return plan


def create_candidate_generation_request(
    plan: ExperimentPlan,
    hypothesis: ResearchHypothesis | None = None,
    planner_config: PlannerConfig | None = None,
    matrix_profile: dict[str, Any] | None = None,
    step_index: int | None = None,
    target_region: str | None = None,
    target_universe: str | None = None,
) -> CandidateGenerationRequest:
    """Create a candidate generation request passing target_region and target_universe into settings."""
    config = planner_config or PlannerConfig()

    reg = target_region or getattr(plan, "target_region", None)
    univ = target_universe or getattr(plan, "target_universe", None)

    if reg is None or univ is None:
        dyn_reg, dyn_univ = config.select_region_universe(
            hypothesis=hypothesis,
            matrix_profile=matrix_profile,
            step_index=step_index,
        )
        reg = reg or dyn_reg
        univ = univ or dyn_univ

    settings = {
        **DEFAULT_SIMULATION_SETTINGS,
        "region": reg,
        "universe": univ,
    }
    if hasattr(plan, "settings") and plan.settings:
        settings.update(plan.settings)
    settings["region"] = reg
    settings["universe"] = univ

    exp_type = (
        plan.experiment_type.value
        if hasattr(plan.experiment_type, "value")
        else str(plan.experiment_type)
    )

    return CandidateGenerationRequest(
        request_id=f"req-{uuid.uuid4().hex[:8]}",
        hypothesis_id=plan.hypothesis_id,
        plan_id=plan.plan_id,
        target_region=reg,
        target_universe=univ,
        settings=settings,
        base_expression=plan.proposed_expression,
        experiment_type=exp_type,
    )


class PlannerAgent:
    """Planner Agent managing dynamic target region/universe selection and experiment design."""

    def __init__(
        self,
        config: PlannerConfig | None = None,
        catalog: BrainCatalog | None = None,
        memory: ResearchMemory | None = None,
    ) -> None:
        self.config = config or PlannerConfig()
        self.research_planner = ResearchPlanner(memory=memory)
        self.experiment_planner = (
            ExperimentPlanner(catalog=catalog, memory=memory, config=self.config)
            if catalog is not None
            else None
        )

    def create_research_plan(
        self,
        hypothesis: ResearchHypothesis,
        matrix_profile: dict[str, Any] | None = None,
        step_index: int | None = None,
        target_region: str | None = None,
        target_universe: str | None = None,
        prior_experiments: list[Experiment] | None = None,
        decision: ExperimentDecision = ExperimentDecision.CONTINUE_HYPOTHESIS,
        base_expression: str | None = None,
    ) -> ExperimentPlan:
        return create_research_plan(
            hypothesis=hypothesis,
            planner_config=self.config,
            matrix_profile=matrix_profile,
            step_index=step_index,
            target_region=target_region,
            target_universe=target_universe,
            prior_experiments=prior_experiments,
            decision=decision,
            base_expression=base_expression,
            experiment_planner=self.experiment_planner,
        )

    def create_candidate_generation_request(
        self,
        plan: ExperimentPlan,
        hypothesis: ResearchHypothesis | None = None,
        matrix_profile: dict[str, Any] | None = None,
        step_index: int | None = None,
        target_region: str | None = None,
        target_universe: str | None = None,
    ) -> CandidateGenerationRequest:
        return create_candidate_generation_request(
            plan=plan,
            hypothesis=hypothesis,
            planner_config=self.config,
            matrix_profile=matrix_profile,
            step_index=step_index,
            target_region=target_region,
            target_universe=target_universe,
        )
