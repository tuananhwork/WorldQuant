"""Planner experiment helpers split from planner."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

from brain_research.domain.memory_semantic import extract_expression_fields
from brain_research.domain.models import (
    Experiment,
    ExperimentDecision,
    ExperimentPlan,
    ExperimentType,
)
from brain_research.domain.models_core import (
    DEFAULT_SIMULATION_SETTINGS,
    FailureContext,
)
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    FieldIntentMap,
    ResearchFinding,
    ResearchHypothesis,
)

if TYPE_CHECKING:
    from brain_research.application.planner import ExperimentPlanner, PlannerConfig


class _ExperimentPlanning:
    """Method-object form of `ExperimentPlanner.plan_next_experiment`: locals become attributes, phases become methods."""

    def __init__(self, owner: "ExperimentPlanner") -> None:
        self.owner = owner

    def _plan_structural_variation(self) -> ExperimentPlan:
        """Fallback: explore a structural variation of the target expression."""
        if not (self.target_expr or "").strip():
            raise ValueError("no target expression available for structural variant")
        return self._finalize(
            ExperimentPlan(
                plan_id=self.plan_id,
                hypothesis_id=self.hypothesis.hypothesis_id,
                objective="Explore structural variation of the alpha expression",
                experiment_type=ExperimentType.MUTATION,
                proposed_expression=None,
                parameters={},
                rationale="No specific failure mode was identified; explore a structural variation.",
                expected_information_gain=0.50,
                expected_cost=1.0,
                priority=4,
                parent_experiment_id=self.latest_exp.experiment_id
                if self.latest_exp
                else None,
            )
        )

    def run(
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
        self.hypothesis = hypothesis
        self.prior_experiments = prior_experiments
        self.findings = findings
        self.decision = decision
        self.base_expression = base_expression
        self.cartography = cartography
        self.planner_config = planner_config
        self.matrix_profile = matrix_profile
        self.step_index = step_index
        self.target_region = target_region
        self.target_universe = target_universe
        self.remediation_candidates = remediation_candidates
        self.reflection_directives = reflection_directives
        self.diagnostic_culprits = diagnostic_culprits
        self.canonical_hypothesis_card = canonical_hypothesis_card
        self.field_intent_map = field_intent_map
        self.prior_experiment_ids = prior_experiment_ids
        self.prior_fingerprints = prior_fingerprints
        self.prior_findings = prior_findings
        self.active_failure_context = active_failure_context
        self.branch_directives = branch_directives
        self.allocation_contract = allocation_contract
        self._reconcile_inputs()
        self._resolve_simulation_settings()

        self._select_target()

        # Explicit remediation candidates are the only permitted source when supplied.
        early = self._plan_explicit_remediation()
        if early is not None:
            return early

        # 1. Initial experiment if none exist
        early = self._plan_first_experiment()
        if early is not None:
            return early

        self._diagnose_failures()

        early = self._plan_directed_decision()
        if early is not None:
            return early

        # Trigger evolutionary refinement when latest experiment passed evaluation or showed positive signal without blocking failures
        early = self._plan_after_pass()
        if early is not None:
            return early

        # Portfolio redundancy & factor category saturation feedback loop
        early = self._plan_saturation_pivot()
        if early is not None:
            return early

        # 3. Targeted adjustments for specific failure modes
        early = self._plan_turnover_repair()
        if early is not None:
            return early

        early = self._plan_concentration_repair()
        if early is not None:
            return early

        early = self._plan_signal_strength_repair()
        if early is not None:
            return early

        # Fallback: structural variation directive
        return self._plan_structural_variation()

    def _finalize(self, p: ExperimentPlan) -> ExperimentPlan:
        object.__setattr__(p, "target_region", self.reg)
        object.__setattr__(p, "target_universe", self.univ)
        merged = {
            **self.sim_settings,
            **getattr(p, "settings", {}),
            "region": self.reg,
            "universe": self.univ,
        }
        object.__setattr__(p, "settings", merged)
        if self.canonical_hypothesis_card is not None:
            object.__setattr__(p, "card_hash", self.canonical_hypothesis_card.card_hash)
            object.__setattr__(
                p,
                "required_intents",
                list(self.canonical_hypothesis_card.required_intents),
            )
        if isinstance(p.parameters, dict):
            p.parameters["target_region"] = self.reg
            p.parameters["target_universe"] = self.univ
            p.parameters["settings"] = merged
            if self.canonical_hypothesis_card is not None:
                p.parameters.update(
                    {
                        "hypothesis_id": self.canonical_hypothesis_card.hypothesis_id,
                        "card_hash": self.canonical_hypothesis_card.card_hash,
                        "required_intents": list(
                            self.canonical_hypothesis_card.required_intents
                        ),
                        "field_intent_map_status": self.field_intent_map.status.value
                        if self.field_intent_map
                        else None,
                        "prior_experiment_ids": list(self.prior_experiment_ids or []),
                        "prior_fingerprints": list(self.prior_fingerprints or []),
                        "prior_findings": [
                            item.finding_id
                            if isinstance(item, ResearchFinding)
                            else str(item)
                            for item in self.prior_findings or []
                        ],
                        "active_failure_code": self.active_failure_context.failure_code
                        if self.active_failure_context
                        else None,
                        "branch_directives": list(self.branch_directives or []),
                    }
                )
        return p

    def _reconcile_inputs(self) -> None:
        """Validate the hypothesis card and default the prior lineage lists."""
        if self.canonical_hypothesis_card is not None:
            if (
                self.canonical_hypothesis_card.hypothesis_id
                != self.hypothesis.hypothesis_id
            ):
                raise ValueError(
                    "canonical hypothesis card does not match planner hypothesis"
                )
            if (
                self.canonical_hypothesis_card.statement.strip()
                != self.hypothesis.statement.strip()
            ):
                raise ValueError(
                    "planner hypothesis statement diverges from canonical card"
                )
        self.prior_experiment_ids = self.prior_experiment_ids or [
            e.experiment_id for e in self.prior_experiments
        ]
        self.prior_fingerprints = self.prior_fingerprints or [
            e.candidate.fingerprint for e in self.prior_experiments
        ]
        self.prior_findings = self.prior_findings or self.findings or []

    def _resolve_simulation_settings(self) -> None:
        """Resolve region, universe and the simulation profile for planning."""
        self.cfg = self.planner_config or self.owner.config
        if self.target_region is None or self.target_universe is None:
            self.dyn_reg, self.dyn_univ = self.cfg.select_region_universe(
                hypothesis=self.hypothesis,
                matrix_profile=self.matrix_profile,
                step_index=self.step_index,
            )
            self.reg = self.target_region or self.dyn_reg
            self.univ = self.target_universe or self.dyn_univ
        else:
            self.reg = self.target_region
            self.univ = self.target_universe

        # Keep the selected live simulation profile intact through planning.
        # The planner may still override the target region/universe explicitly,
        # but it must not silently replace profile fields such as neutralization,
        # truncation, or maxPosition/maxTrade with local defaults.
        self.sim_settings = {
            **DEFAULT_SIMULATION_SETTINGS,
            **(self.matrix_profile or {}),
            "region": self.reg,
            "universe": self.univ,
        }

    def _select_target(self) -> None:
        """Select the best branch leaf and the target expression."""
        self.hyp_exps = [
            e
            for e in self.prior_experiments
            if e.hypothesis_id == self.hypothesis.hypothesis_id
        ]
        self.plan_id = f"plan-{uuid.uuid4().hex[:8]}"

        # Pick best branch leaf if branching occurred
        self.best_leaf = self.owner.select_best_branch(
            self.hyp_exps, hypothesis_id=self.hypothesis.hypothesis_id
        )
        self.latest_exp = self.best_leaf or (
            self.hyp_exps[-1] if self.hyp_exps else None
        )
        if self.base_expression in ("PENDING_GENERATION", "", None) or (
            isinstance(self.base_expression, str)
            and self.base_expression.startswith("PENDING_")
        ):
            self.base_expression = None
        self.target_expr = (
            self.base_expression
            if self.base_expression is not None
            else (self.latest_exp.expression if self.latest_exp else None)
        )
        if self.target_expr in ("PENDING_GENERATION", "", None) or (
            isinstance(self.target_expr, str)
            and self.target_expr.startswith("PENDING_")
        ):
            self.target_expr = None

    def _plan_explicit_remediation(self) -> ExperimentPlan | None:
        """Plan from explicit remediation candidates when supplied."""
        if self.remediation_candidates is not None:
            for self.candidate in self.remediation_candidates:
                self.validation = self.owner.compiler.validate(self.candidate)
                if (
                    self.validation.valid
                    and self.validation.normalized_expression != self.target_expr
                ):
                    return self._finalize(
                        ExperimentPlan(
                            plan_id=self.plan_id,
                            hypothesis_id=self.hypothesis.hypothesis_id,
                            objective="Evaluate explicit remediation candidate",
                            experiment_type=ExperimentType.MUTATION,
                            proposed_expression=self.validation.normalized_expression,
                            parameters={"source": "explicit_remediation"},
                            rationale="Candidate supplied explicitly and accepted by the active catalog.",
                            expected_information_gain=0.65,
                            expected_cost=1.0,
                            priority=1,
                            parent_experiment_id=self.latest_exp.experiment_id
                            if self.latest_exp
                            else None,
                        )
                    )
            raise ValueError(
                "no catalog-valid explicit remediation candidate is available"
            )
        return None

    def _plan_first_experiment(self) -> ExperimentPlan | None:
        """Plan the first experiment for a hypothesis with no history."""
        if not self.hyp_exps and self.decision not in (
            ExperimentDecision.CROSSOVER,
            ExperimentDecision.EXPLORATION_JUMP,
            ExperimentDecision.ROBUSTNESS_TEST,
            ExperimentDecision.PORTFOLIO_TEST,
        ):
            # Apply learned intervention if prior findings warn of failure patterns
            if self.target_expr is not None:
                self.fields_in_expr = extract_expression_fields(self.target_expr)
                self.category_inferred = (
                    self.cartography.infer_category(self.target_expr)
                    if (
                        self.cartography and hasattr(self.cartography, "infer_category")
                    )
                    else None
                )
                self.category_str = (
                    str(self.category_inferred) if self.category_inferred else ""
                )
                self.relevant_feedback = self.owner.memory.query_relevant_feedback(
                    current_hypothesis=self.hypothesis.statement,
                    target_fields=self.fields_in_expr,
                    category=self.category_str,
                    top_k=5,
                )
                self.retrieved_items = self.owner.memory.retrieve(
                    f"{self.hypothesis.statement} {self.target_expr}"
                )
                self.applicable_pats = (
                    self.owner.memory.get_applicable_rejected_patterns(
                        target_category=self.category_inferred,
                        target_expression=self.target_expr,
                    )
                )
                self.has_turnover_failure = (
                    any(
                        "HIGH_TURNOVER" in item.summary
                        or "turnover" in item.summary.lower()
                        for item in self.retrieved_items
                    )
                    or any("HIGH_TURNOVER" in p for p in self.applicable_pats)
                    or any(
                        not r.is_positive
                        and (
                            r.turnover > self.owner.max_turnover
                            or "HIGH_TURNOVER" in " ".join(r.rejection_reasons).upper()
                            or "turnover" in r.lesson.lower()
                        )
                        for r in self.relevant_feedback
                    )
                )

                if self.has_turnover_failure:
                    return self._finalize(
                        ExperimentPlan(
                            plan_id=self.plan_id,
                            hypothesis_id=self.hypothesis.hypothesis_id,
                            objective=(
                                "Cross-run memory: formulations of this kind previously "
                                "exceeded the turnover policy limit"
                            ),
                            experiment_type=ExperimentType.SMOOTHING,
                            proposed_expression=None,
                            parameters={"source": "cross_run_memory"},
                            rationale=(
                                "Cross-run memory records excessive turnover for this "
                                f"formulation family (limit {self.owner.max_turnover:.2f}). "
                                "The LLM authors the expression."
                            ),
                            expected_information_gain=0.85,
                            expected_cost=1.0,
                            priority=1,
                        )
                    )

            return self._finalize(
                ExperimentPlan(
                    plan_id=self.plan_id,
                    hypothesis_id=self.hypothesis.hypothesis_id,
                    objective=(
                        f"Test initial baseline expression for hypothesis: "
                        f"'{self.hypothesis.statement}'"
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
        return None

    def _diagnose_failures(self) -> None:
        """Build the combined failure text from reasons, culprits and findings."""
        if self.target_expr is None and self.latest_exp is not None:
            self.target_expr = self.latest_exp.expression

        # 2. Planning based on research decision and prior failures
        self.failures = self.latest_exp.rejection_reasons if self.latest_exp else []
        self.failure_str = " ".join(self.failures).upper()
        self.all_culprits = list(self.diagnostic_culprits or [])
        self.all_directives = list(self.reflection_directives or [])
        if self.findings:
            for self.f in self.findings:
                if self.f.failure_patterns:
                    self.all_culprits.extend(self.f.failure_patterns)
                if self.f.recommended_next_actions:
                    self.all_directives.extend(self.f.recommended_next_actions)
        self.culprit_str = " ".join(str(c) for c in self.all_culprits).upper()
        self.directive_str = " ".join(str(d) for d in self.all_directives).upper()
        self.combined_failure_str = (
            f"{self.failure_str} {self.culprit_str} {self.directive_str}".strip()
        )

    def _plan_directed_decision(self) -> ExperimentPlan | None:
        """Plan the experiment type requested by the strategic decision."""
        if self.decision in {
            ExperimentDecision.ROBUSTNESS_TEST,
            ExperimentDecision.PORTFOLIO_TEST,
            ExperimentDecision.CROSSOVER,
            ExperimentDecision.EXPLORATION_JUMP,
            ExperimentDecision.MUTATE_CANDIDATE,
        }:
            if self.target_expr is None:
                raise ValueError(
                    f"{self.decision.value} requires an explicit candidate expression; "
                    "planner will not invent a baseline expression"
                )
            if self.decision == ExperimentDecision.ROBUSTNESS_TEST:
                return self._finalize(
                    self.owner._plan_robustness_test(
                        self.plan_id, self.hypothesis, self.latest_exp, self.target_expr
                    )
                )

            if self.decision == ExperimentDecision.PORTFOLIO_TEST:
                return self._finalize(
                    self.owner._plan_portfolio_test(
                        self.plan_id, self.hypothesis, self.latest_exp, self.target_expr
                    )
                )

            if self.decision == ExperimentDecision.CROSSOVER:
                return self._finalize(
                    self.owner._plan_crossover(
                        self.plan_id,
                        self.hypothesis,
                        self.latest_exp,
                        self.target_expr,
                        self.prior_experiments,
                    )
                )

            if self.decision == ExperimentDecision.MUTATE_CANDIDATE:
                return self._finalize(
                    self.owner._plan_mutation(
                        self.plan_id, self.hypothesis, self.latest_exp, self.target_expr
                    )
                )

            if self.decision == ExperimentDecision.EXPLORATION_JUMP:
                return self._finalize(
                    self.owner._plan_exploration_jump(
                        self.plan_id, self.hypothesis, self.latest_exp, self.target_expr
                    )
                )
        return None

    def _plan_after_pass(self) -> ExperimentPlan | None:
        """Plan follow-up work for a passing latest experiment."""
        if self.latest_exp is not None and self.target_expr is not None:
            self.latest_passed = bool(self.latest_exp.passed)
            self.latest_sharpe = (
                float(self.latest_exp.metrics.get("sharpe", 0.0) or 0.0)
                if self.latest_exp.metrics
                else 0.0
            )
            self.latest_fitness = (
                float(self.latest_exp.metrics.get("fitness", 0.0) or 0.0)
                if self.latest_exp.metrics
                else 0.0
            )
            self.latest_pnl = (
                float(self.latest_exp.metrics.get("pnl", 0.0) or 0.0)
                if self.latest_exp.metrics
                else 0.0
            )
            if (self.latest_passed and not self.failures) or (
                not self.failures
                and (
                    self.latest_sharpe >= 0.40
                    or self.latest_pnl > 0.0
                    or (self.latest_sharpe >= 1.0 and self.latest_fitness >= 0.5)
                )
            ):
                self.prior_passed = [
                    e
                    for e in self.prior_experiments
                    if e.experiment_id != self.latest_exp.experiment_id
                    and (
                        e.passed
                        or (
                            e.metrics
                            and float(e.metrics.get("sharpe", 0.0) or 0.0) >= 1.0
                        )
                    )
                ]
                if self.prior_passed:
                    return self._finalize(
                        self.owner._plan_crossover(
                            self.plan_id,
                            self.hypothesis,
                            self.latest_exp,
                            self.target_expr,
                            self.prior_experiments,
                        )
                    )
                return self._finalize(
                    self.owner._plan_mutation(
                        self.plan_id, self.hypothesis, self.latest_exp, self.target_expr
                    )
                )
        return None

    def _plan_saturation_pivot(self) -> ExperimentPlan | None:
        """Pivot when the factor category is saturated or correlated."""
        self.is_saturated = False
        if self.cartography is not None and self.target_expr:
            self.cat_name = (
                self.cartography.infer_category(self.target_expr)
                if hasattr(self.cartography, "infer_category")
                else None
            )
            if self.cat_name and hasattr(self.cartography, "is_category_saturated"):
                self.is_saturated = self.cartography.is_category_saturated(
                    self.cat_name
                )

        if (
            "PORTFOLIO_CORRELATION_TOO_HIGH" in self.failure_str
            or "FACTOR_CATEGORY_SATURATED" in self.failure_str
            or self.is_saturated
        ):
            if self.target_expr is None:
                raise ValueError(
                    "portfolio orthogonality planning requires an explicit candidate expression"
                )
            return self._finalize(
                ExperimentPlan(
                    plan_id=self.plan_id,
                    hypothesis_id=self.hypothesis.hypothesis_id,
                    objective=(
                        "Portfolio feedback: the alpha is redundant with the "
                        "existing portfolio"
                    ),
                    experiment_type=ExperimentType.NEUTRALIZATION,
                    proposed_expression=None,
                    parameters={
                        "portfolio_feedback_applied": True,
                        "source": "portfolio_cartography",
                    },
                    rationale=(
                        "Prior experiment indicated high correlation redundancy "
                        "or factor saturation."
                    ),
                    expected_information_gain=0.85,
                    expected_cost=1.0,
                    priority=1,
                    parent_experiment_id=self.latest_exp.experiment_id
                    if self.latest_exp
                    else None,
                )
            )
        return None

    def _plan_turnover_repair(self) -> ExperimentPlan | None:
        """Plan a turnover repair for high-turnover failures."""
        self.actual_turnover = (
            float(self.latest_exp.metrics.get("turnover", 0.0))
            if self.latest_exp and self.latest_exp.metrics
            else 0.0
        )
        self.has_high_turnover_failure = (
            any("HIGH_TURNOVER" in r or "TURNOVER_EXCEEDS" in r for r in self.failures)
            or self.actual_turnover > self.owner.max_turnover
            or "HIGH_TURNOVER" in self.failure_str
        )
        if self.has_high_turnover_failure:
            self.p_turnover = (
                self.latest_exp.metrics.get("turnover", 0.0) if self.latest_exp else 0.0
            )
            return self._finalize(
                ExperimentPlan(
                    plan_id=self.plan_id,
                    hypothesis_id=self.hypothesis.hypothesis_id,
                    objective=f"Bring turnover under the policy limit ({self.owner.max_turnover:.2f})",
                    experiment_type=ExperimentType.SMOOTHING,
                    proposed_expression=None,
                    parameters={"observed_turnover": self.p_turnover},
                    rationale=(
                        f"Prior turnover {self.p_turnover:.2f} exceeded threshold {self.owner.max_turnover:.2f}."
                    ),
                    expected_information_gain=0.75,
                    expected_cost=1.0,
                    priority=2,
                    parent_experiment_id=self.latest_exp.experiment_id
                    if self.latest_exp
                    else None,
                )
            )
        return None

    def _plan_concentration_repair(self) -> ExperimentPlan | None:
        """Plan a sub-universe repair for concentration failures."""
        if (
            "CONCENTRATED_WEIGHT" in self.combined_failure_str
            or "SUB_UNIVERSE" in self.combined_failure_str
            or "WEIGHT CONCENTRATION" in self.combined_failure_str
            or "WEIGHT_CONCENTRATION" in self.combined_failure_str
        ):
            return self._finalize(
                ExperimentPlan(
                    plan_id=self.plan_id,
                    hypothesis_id=self.hypothesis.hypothesis_id,
                    objective="Resolve the concentrated-weight / sub-universe failure",
                    experiment_type=ExperimentType.NEUTRALIZATION,
                    proposed_expression=None,
                    parameters={"failure_mode": "CONCENTRATED_WEIGHT"},
                    rationale="Concentrated weight or sub-universe Sharpe failed the policy check.",
                    expected_information_gain=0.70,
                    expected_cost=1.0,
                    priority=2,
                    parent_experiment_id=self.latest_exp.experiment_id
                    if self.latest_exp
                    else None,
                )
            )
        return None

    def _plan_signal_strength_repair(self) -> ExperimentPlan | None:
        """Plan a signal-strength repair for low Sharpe/fitness failures."""
        if (
            "LOW_SHARPE" in self.failure_str
            or "LOW_FITNESS" in self.failure_str
            or "THRESHOLD_FAILED:SHARPE" in self.failure_str
            or "THRESHOLD_FAILED:FITNESS" in self.failure_str
        ):
            self.p_sharpe = (
                self.latest_exp.metrics.get("sharpe", 0.0) if self.latest_exp else 0.0
            )
            return self._finalize(
                ExperimentPlan(
                    plan_id=self.plan_id,
                    hypothesis_id=self.hypothesis.hypothesis_id,
                    objective="Lift Sharpe/Fitness to the policy requirement",
                    experiment_type=ExperimentType.MUTATION,
                    proposed_expression=None,
                    parameters={"observed_sharpe": self.p_sharpe},
                    rationale=f"Prior Sharpe {self.p_sharpe:.2f} was below the policy requirement.",
                    expected_information_gain=0.65,
                    expected_cost=1.0,
                    priority=3,
                    parent_experiment_id=self.latest_exp.experiment_id
                    if self.latest_exp
                    else None,
                )
            )
        return None
