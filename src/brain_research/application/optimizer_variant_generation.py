"""Optimizer variant generation: _VariantGeneration."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from brain_research.domain.ast.coverage_backfill import (
    COVERAGE_GAP_CHECK,
    coverage_backfill,
)
from brain_research.domain.ast.liquidity_tilt import (
    LIQUIDITY_TILT_CHECK,
    liquidity_tilt_variants,
)
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_execution import (
    EvaluationDecision,
    SimulationResult,
)
from brain_research.domain.policy_thresholds import resolve_policy_thresholds

if TYPE_CHECKING:
    from brain_research.application.optimizer import AlphaOptimizerEngine

logger = logging.getLogger(__name__)


# [POLICY:ADR-207] Turnover above which a policy-passing Sharpe is reported as fitness-suppressed.
TURNOVER_FITNESS_SUPPRESSION_THRESHOLD = 0.20


class _VariantGeneration:
    """Method-object form of `AlphaOptimizerEngine.generate_optimization_variants`: locals become attributes, phases become methods."""

    def __init__(self, owner: "AlphaOptimizerEngine") -> None:
        self.owner = owner

    def _collect_diagnostic_metrics(self) -> None:
        """Merge simulation, observed and scorecard metrics for diagnostics."""
        from brain_research.config import load_settings

        self.app_settings = load_settings()
        self.limit_val: int = int(
            self.max_variants or self.app_settings.optimizer_max_variants_per_step
        )

        self.unique_variants: list[str] = []
        self.seen = {self.val.normalized_expression, self.expression}

        # Extract observed metrics for diagnostic-informed allocation
        self.sim_metrics: dict[str, Any] = {}
        if self.simulation is not None and self.simulation.metrics:
            self.sim_metrics.update(self.simulation.metrics)
        if self.observed_sharpe is not None:
            self.sim_metrics["sharpe"] = self.observed_sharpe
        if self.observed_turnover is not None:
            self.sim_metrics["turnover"] = self.observed_turnover
        if self.evaluation is not None and self.evaluation.scorecard:
            self.sim_metrics.update(self.evaluation.scorecard)
        self.cur_sh = float(self.sim_metrics.get("sharpe", 0.0) or 0.0)
        self.cur_to = float(self.sim_metrics.get("turnover", 0.0) or 0.0)

    def _failed_check_names(self) -> list[str]:
        """Upper-cased failed check names and rejection reasons from every reported channel."""
        named = [str(c) for c in (self.failing_checks or [])]
        named += [str(r) for r in (self.rejection_reasons or [])]
        if self.evaluation is not None:
            named += [str(r) for r in self.evaluation.rejection_reasons]
        checks = self.simulation.checks if self.simulation is not None else None
        if isinstance(checks, list):
            named += [
                str(c.get("name"))
                for c in checks
                if isinstance(c, dict) and "FAIL" in str(c.get("result", "")).upper()
            ]
        elif isinstance(checks, dict):
            named += [str(k) for k, v in checks.items() if "FAIL" in str(v).upper()]
        return [n.upper() for n in named]

    def _fails(self, check: str) -> bool:
        return any(check in n for n in self._failed_check_names())

    def _add_variant(self, expr: str) -> bool:
        """Validate and queue ``expr``; True once the variant limit is reached."""
        checked = self.owner.compiler.validate(expr)
        if checked.valid and checked.normalized_expression not in self.seen:
            self.seen.add(checked.normalized_expression)
            self.unique_variants.append(checked.normalized_expression)
        return len(self.unique_variants) >= self.limit_val

    def _prepend_check_repairs(self) -> None:
        """[POLICY:CHECK_REPAIRS] Try check-targeted copies before the LLM's variants.

        CONCENTRATED_WEIGHT gets a coverage-gap backfill; LOW_SUB_UNIVERSE_SHARPE gets
        liquidity tilts, of the backfilled signal when both fail.
        """
        base = self.val.normalized_expression
        if self._fails(COVERAGE_GAP_CHECK):
            base = coverage_backfill(base)
            if self._add_variant(base):
                return
        if not self._fails(LIQUIDITY_TILT_CHECK):
            return
        fields = {f.name for f in self.owner.catalog.fields}
        for expr in liquidity_tilt_variants(base, fields):
            if self._add_variant(expr):
                return

    def _prepare_candidate_and_checks(self) -> None:
        """Resolve the candidate and normalize its failing checks."""
        if self.candidate is not None:
            self.cand = self.candidate
        else:
            self.cand = self.owner.compiler.compile(
                candidate_id="cand-opt",
                expression=self.val.normalized_expression,
                hypothesis_id=getattr(self.hypothesis, "hypothesis_id", "hyp-opt")
                if self.hypothesis
                else "hyp-opt",
                lineage=["opt"],
            )

        # Prepare checks list
        self.checks_list: list[dict[str, Any]] = []
        if self.simulation is not None and self.simulation.checks:
            if isinstance(self.simulation.checks, list):
                self.checks_list = [
                    dict(c) for c in self.simulation.checks if isinstance(c, dict)
                ]
            elif isinstance(self.simulation.checks, dict):
                self.checks_list = [
                    {
                        "name": str(k),
                        "result": "FAIL" if "FAIL" in str(v).upper() else "PASS",
                    }
                    for k, v in self.simulation.checks.items()
                ]
        else:
            for self.fc in self.failing_checks or []:
                self.checks_list.append({"name": str(self.fc), "result": "FAIL"})

    def _collect_rejection_reasons(self) -> None:
        """Collect evaluation rejection reasons and the turnover/fitness observation."""
        self.eval_reasons: list[str] = []
        if self.evaluation is not None:
            self.eval_reasons = list(self.evaluation.rejection_reasons or [])
        if self.rejection_reasons:
            for self.rr in self.rejection_reasons:
                if self.rr not in self.eval_reasons:
                    self.eval_reasons.append(self.rr)

        # ADR-207: report turnover-driven fitness suppression for policy-passing Sharpe
        if (
            self.cur_sh >= resolve_policy_thresholds().min_sharpe
            and self.cur_to > TURNOVER_FITNESS_SUPPRESSION_THRESHOLD
        ):
            self.compression_hint = (
                f"HIGH_TURNOVER_FITNESS_SUPPRESSION: Sharpe {self.cur_sh:.2f} meets the policy "
                f"minimum but turnover {self.cur_to:.2f} exceeds {TURNOVER_FITNESS_SUPPRESSION_THRESHOLD:.2f}, "
                "which suppresses Fitness."
            )
            if self.compression_hint not in self.eval_reasons:
                self.eval_reasons.append(self.compression_hint)

    def _build_diagnostic_objects(self) -> None:
        """Build the simulation/evaluation diagnostics passed to the modeler."""
        from brain_research.domain.models import (
            CandidateEvaluation,
            CandidateSimulation,
        )
        from brain_research.domain.models_core import (
            ExecutionMode,
            ExternalOperationStatus,
        )

        self.float_metrics: dict[str, float] = {}
        for k, v in self.sim_metrics.items():
            if isinstance(v, (int, float)):
                self.float_metrics[k] = float(v)
            elif isinstance(v, str):
                try:
                    self.float_metrics[k] = float(v)
                except ValueError:
                    pass

        self.sim_obj = CandidateSimulation(
            operation_key="op-opt-diag",
            candidate_id=self.cand.candidate_id,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.SIMULATED,
            metrics=self.float_metrics,
            checks=self.checks_list,
        )
        self.eval_obj = CandidateEvaluation(
            candidate_id=self.cand.candidate_id,
            policy_version=getattr(self.policy, "version", "default")
            if self.policy
            else "default",
            passed=bool(self.evaluation.passed if self.evaluation else False),
            scorecard=self.float_metrics,
            rejection_reasons=self.eval_reasons,
        )

    def _refine_with_modeler(self) -> None:
        """Ask the modeler for refinements and keep valid, unseen variants."""
        self.remaining_slots = self.limit_val - len(self.unique_variants)
        assert self.active_modeler is not None
        if self.remaining_slots <= 0:
            self.refined = []
            return
        try:
            self.refined = self.active_modeler.refine_candidate_with_llm(
                candidate=self.cand,
                simulation=self.sim_obj,
                evaluation=self.eval_obj,
                failed_checks=self.checks_list,
                rejection_reasons=self.eval_reasons,
                hypothesis=self.hypothesis,
                packet=self.packet,
                policy=self.policy,
                limit=self.remaining_slots,
            )
        except Exception as exc:
            logger.warning(
                "[Optimizer] Modeler refinement failed (%s); falling back to deterministic parameter grid sweep",
                exc,
            )
            self.refined = []

        for c in self.refined:
            # [GUARD:PURE_LLM] Validate refined expression without mechanical AST depth pruning (ADR-212)
            self.expr_to_validate = c.expression
            self.val_res = self.owner.compiler.validate(self.expr_to_validate)
            if not self.val_res.valid or self.val_res.operator_depth > 9:
                continue
            self.clean_var = self.val_res.normalized_expression
            if self.clean_var not in self.seen:
                self.seen.add(self.clean_var)
                self.unique_variants.append(self.clean_var)
                if len(self.unique_variants) >= self.limit_val:
                    break

    def _append_grid_variants(self) -> None:
        """Supplement with the deterministic parameter grid sweep (ADR-216)."""
        from brain_research.domain.transformations import (
            generate_near_miss_parameter_variants,
        )

        if not self.unique_variants:
            self.grid_variants = generate_near_miss_parameter_variants(
                self.val.normalized_expression,
                catalog=self.owner.catalog,
                decays=(3, 5, 8, 10, 12, 15, 20),
                groups=("subindustry", "industry"),
            )
            for self.gv in self.grid_variants:
                self.val_gv = self.owner.compiler.validate(self.gv)
                if not self.val_gv.valid or self.val_gv.operator_depth > 9:
                    continue
                self.clean_gv = self.val_gv.normalized_expression
                if self.clean_gv not in self.seen:
                    self.seen.add(self.clean_gv)
                    self.unique_variants.append(self.clean_gv)
                    if len(self.unique_variants) >= self.limit_val:
                        break

    def run(
        self,
        expression: str,
        failing_checks: list[str] | None = None,
        rejection_reasons: list[str] | None = None,
        observed_turnover: float | None = None,
        max_variants: int | None = None,
        observed_sharpe: float | None = None,
        *,
        candidate: AlphaCandidate | None = None,
        simulation: SimulationResult | None = None,
        evaluation: EvaluationDecision | None = None,
        hypothesis: Any | None = None,
        packet: Any | None = None,
        policy: Any | None = None,
        modeler: Any | None = None,
    ) -> list[str]:
        self.expression = expression
        self.failing_checks = failing_checks
        self.rejection_reasons = rejection_reasons
        self.observed_turnover = observed_turnover
        self.max_variants = max_variants
        self.observed_sharpe = observed_sharpe
        self.candidate = candidate
        self.simulation = simulation
        self.evaluation = evaluation
        self.hypothesis = hypothesis
        self.packet = packet
        self.policy = policy
        self.modeler = modeler
        self.val = self.owner.compiler.validate(self.expression)
        if not self.val.valid:
            return []

        self._collect_diagnostic_metrics()
        self._prepend_check_repairs()

        # ADR-158 & ADR-212: Prioritize 100% LLM structural refinement variants when Modeler is active
        self.active_modeler = self.modeler or self.owner.modeler
        if self.active_modeler is not None and hasattr(
            self.active_modeler, "refine_candidate_with_llm"
        ):
            # Prepare Candidate object
            self._prepare_candidate_and_checks()

            # Prepare evaluation reasons
            self._collect_rejection_reasons()

            self._build_diagnostic_objects()

            self._refine_with_modeler()

        # ADR-216: Deterministic AST Parameter Grid Sweep (Zero Hallucination, 100% Valid AST)
        # When modeler is omitted or produced zero variants, supplement with parameter sweep
        self._append_grid_variants()

        return self.unique_variants
