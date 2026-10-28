"""Robustness Intelligence application service.

Coordinates the planning, variant generation, simulation execution, and
multi-evidence synthesis for alpha candidate robustness testing.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from brain_research.application.tracing_core import LangfuseTracer
from brain_research.application.tracing_names import OBS_ROBUSTNESS_TEST
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.evaluation_submission import (
    EvaluationPolicy,
    evaluate_simulation,
)
from brain_research.domain.models import AlphaCandidate, CandidateExperiment, Experiment
from brain_research.domain.models_core import DEFAULT_SIMULATION_SETTINGS
from brain_research.domain.models_execution import SimulationRequest
from brain_research.domain.robustness import RobustnessAnalyzer, RobustnessSuite
from brain_research.domain.robustness_analysis import (
    RobustnessEvidence,
    RobustnessReport,
    RobustnessStatus,
    RobustnessTestType,
)
from brain_research.domain.unit_validation import expression_validation_errors

logger = logging.getLogger(__name__)


class _ProgressiveSuite:
    """Method-object form of `RobustnessService.run_progressive_suite`: locals become attributes, phases become methods."""

    def __init__(self, owner: "RobustnessService") -> None:
        self.owner = owner

    def run(
        self,
        candidate: AlphaCandidate,
        browser: Any,
        base_sharpe: float,
        *,
        base_settings: dict[str, Any] | None = None,
        evaluation_policy: EvaluationPolicy | None = None,
        early_stop_on_first_failure: bool | None = None,
        run_id: str = "run-0",
        iteration_id: str = "iteration-1",
        trial_sharpes: list[float] | None = None,
        universe_target: str = "TOP1000",
        decay_windows: Sequence[int] | None = None,
        max_simulations: int | None = None,
    ) -> tuple[RobustnessReport, list[CandidateExperiment]]:
        self.candidate = candidate
        self.browser = browser
        self.base_sharpe = base_sharpe
        self.base_settings = base_settings
        self.evaluation_policy = evaluation_policy
        self.early_stop_on_first_failure = early_stop_on_first_failure
        self.run_id = run_id
        self.iteration_id = iteration_id
        self.trial_sharpes = trial_sharpes
        self.universe_target = universe_target
        self.decay_windows = decay_windows
        self.max_simulations = max_simulations
        self.should_early_stop = (
            self.owner.early_stop_on_first_failure
            if self.early_stop_on_first_failure is None
            else self.early_stop_on_first_failure
        )
        self.settings = dict(self.base_settings or DEFAULT_SIMULATION_SETTINGS)
        self.eval_policy = self.evaluation_policy or EvaluationPolicy(
            version="robustness-policy"
        )
        self.experiments: list[CandidateExperiment] = []
        self.base_errors = expression_validation_errors(
            self.candidate.expression, self.owner.catalog
        )
        early = self._reject_invalid_base()
        if early is not None:
            return early

        # Stage 1: Universe Sensitivity Test
        early = self._skip_without_budget()
        if early is not None:
            return early
        self._run_universe_test()

        early = self._stop_after_universe_failure()
        if early is not None:
            return early

        # Stage 2 & 3: test variants in stage order. Do not pre-build or queue
        # later stages before an early-stop decision is known.
        self.early_stopped_variant = False
        self.stop_reason = ""
        self.subsequent_stages = [
            self.owner.generate_decay_suite(self.candidate, windows=self.decay_windows)[
                :2
            ],
            self.owner.generate_perturbation_suite(self.candidate)[:2],
        ]
        for self.stage_variants in self.subsequent_stages:
            self.stop_variants = False
            for self.var in self.stage_variants:
                early = self._run_variant()
                if early is not None:
                    return early
                if self.stop_variants:
                    break
            if self.early_stopped_variant:
                break

        self.test_type = (
            RobustnessTestType.PARAMETER_PERTURBATION
            if any("p-" in exp.candidate.candidate_id for exp in self.experiments)
            else RobustnessTestType.DECAY
        )
        self.report = self.owner.evaluate_results(
            candidate_id=self.candidate.candidate_id,
            base_expression=self.candidate.expression,
            test_type=self.test_type,
            experiments=self.experiments,
            total_trials=max(len(self.trial_sharpes or []), len(self.experiments)),
            all_trial_sharpes=self.trial_sharpes,
            base_sharpe=self.base_sharpe,
        )
        if self.early_stopped_variant:
            self.report.details["early_stopped"] = True
            self.report.details["stop_reason"] = self.stop_reason
            self.report.summary += f" [Early-stopped: {self.stop_reason}]"

        return self.report, self.experiments

    def _reject_invalid_base(
        self,
    ) -> tuple[RobustnessReport, list[CandidateExperiment]] | None:
        """Return a failed report when the base expression is invalid."""
        if self.base_errors:
            self.evidence = RobustnessEvidence(
                configuration_name="base_expression",
                expression=self.candidate.expression,
                passed=False,
                rejection_reasons=self.base_errors,
            )
            return (
                RobustnessReport(
                    candidate_id=self.candidate.candidate_id,
                    test_type=RobustnessTestType.UNIVERSE_SPLIT,
                    base_expression=self.candidate.expression,
                    passed=False,
                    status=RobustnessStatus.NOT_TESTED,
                    configurations_tested=0,
                    failed_count=1,
                    failure_patterns=self.base_errors,
                    confidence=0.0,
                    evidences=[self.evidence],
                    summary="Robustness blocked by static expression validation.",
                ),
                self.experiments,
            )
        return None

    def _skip_without_budget(
        self,
    ) -> tuple[RobustnessReport, list[CandidateExperiment]] | None:
        """Evaluate the base alone when no simulation budget remains."""
        if self.max_simulations is not None and self.max_simulations <= 0:
            return self.owner.evaluate_results(
                candidate_id=self.candidate.candidate_id,
                base_expression=self.candidate.expression,
                experiments=[],
                total_trials=0,
            ), []
        return None

    def _run_universe_test(self) -> None:
        """Simulate the alternate universe and record its experiment."""
        self.remaining = self.max_simulations
        self.univ_settings = dict(self.settings)
        self.univ_settings["universe"] = self.universe_target
        self.univ_cand = self.candidate.model_copy(
            update={
                "candidate_id": f"{self.candidate.candidate_id}-univ-{self.universe_target}"
            }
        )
        self.clean_univ_expr, self.clean_univ_settings = (
            self.univ_cand.expression,
            dict(self.univ_settings),
        )
        self.univ_req = SimulationRequest(
            operation_key=f"op-rob-univ-{self.run_id}-{self.iteration_id}-{self.candidate.candidate_id}",
            candidate_id=self.univ_cand.candidate_id,
            expression=self.clean_univ_expr,
            settings=self.clean_univ_settings,
        )
        with LangfuseTracer.trace_span(
            OBS_ROBUSTNESS_TEST,
            input_data={
                "test_type": "universe_sensitivity",
                "universe": self.universe_target,
                "candidate_id": self.univ_cand.candidate_id,
                "expression": self.clean_univ_expr,
                "settings": self.clean_univ_settings,
            },
            metadata={
                "run_id": self.run_id,
                "iteration_id": self.iteration_id,
                "candidate_id": self.candidate.candidate_id,
                "test_type": "universe_sensitivity",
                "universe": self.universe_target,
            },
        ) as self.univ_obs:
            self.univ_sim = self.browser.simulate(self.univ_req)
            if self.remaining is not None:
                self.remaining -= 1
            self.univ_eval = evaluate_simulation(
                candidate_id=self.univ_cand.candidate_id,
                metrics=self.univ_sim.metrics,
                metric_sets=self.univ_sim.metric_sets,
                policy=self.eval_policy,
                metrics_source=self.univ_sim.metrics_source,
                quality_grade=self.univ_sim.quality_grade,
                checks=self.univ_sim.checks,
                holdout_is_derived=self.univ_sim.holdout_is_derived,
            )
            if self.univ_obs is not None and hasattr(self.univ_obs, "update"):
                try:
                    self.univ_obs.update(
                        output={
                            "status": self.univ_sim.status.value
                            if hasattr(self.univ_sim.status, "value")
                            else str(self.univ_sim.status),
                            "passed": self.univ_eval.passed,
                            "sharpe": (self.univ_sim.metrics or {}).get("sharpe"),
                            "fitness": (self.univ_sim.metrics or {}).get("fitness"),
                            "turnover": (self.univ_sim.metrics or {}).get("turnover"),
                            "rejections": self.univ_eval.rejection_reasons,
                        }
                    )
                except Exception:
                    logger.debug(
                        "Suppressed exception in run_progressive_suite()", exc_info=True
                    )
                    pass

        self.univ_sharpe = float(self.univ_sim.metrics.get("sharpe", 0.0))
        self.is_univ_pass, self.univ_reason = self.owner.check_universe_sensitivity(
            base_sharpe=self.base_sharpe, universe_sharpe=self.univ_sharpe
        )

        self.univ_rejections = list(self.univ_eval.rejection_reasons)
        if not self.is_univ_pass and self.univ_reason:
            self.univ_rejections.append(self.univ_reason)
            self.univ_eval = self.univ_eval.model_copy(
                update={"passed": False, "rejection_reasons": self.univ_rejections}
            )

        self.univ_exp = CandidateExperiment(
            candidate=self.univ_cand,
            simulation=self.univ_sim,
            evaluation=self.univ_eval,
            experiment_id=f"rob-{self.univ_cand.candidate_id}",
            experiment_config={
                "configuration_name": f"universe_{self.universe_target.lower()}",
                "variant_type": "universe_sensitivity",
                "parameter_key": "universe",
                "parameter_value": self.universe_target,
            },
        )
        self.experiments.append(self.univ_exp)

    def _stop_after_universe_failure(
        self,
    ) -> tuple[RobustnessReport, list[CandidateExperiment]] | None:
        """Stop early when the universe test fails."""
        if not self.is_univ_pass and self.should_early_stop:
            # Early stop at universe test
            self.evidence = RobustnessEvidence(
                configuration_name=f"universe_{self.universe_target.lower()}",
                parameter_key="universe",
                parameter_value=self.universe_target,
                expression=self.univ_cand.expression,
                metrics=dict(self.univ_sim.metrics),
                passed=False,
                rejection_reasons=[self.univ_reason or "OVERFITTED_UNIVERSE"],
            )
            self.report = RobustnessReport(
                candidate_id=self.candidate.candidate_id,
                test_type=RobustnessTestType.UNIVERSE_SPLIT,
                base_expression=self.candidate.expression,
                passed=False,
                status=RobustnessStatus.FRAGILE,
                configurations_tested=1,
                passed_count=0,
                failed_count=1,
                pass_rate=0.0,
                failure_patterns=[self.univ_reason or "OVERFITTED_UNIVERSE"],
                confidence=0.20,
                evidences=[self.evidence],
                details={
                    "early_stopped": True,
                    "early_stop_stage": "UNIVERSE_SENSITIVITY",
                    "stop_reason": self.univ_reason or "OVERFITTED_UNIVERSE",
                    "base_sharpe": self.base_sharpe,
                    "universe_sharpe": self.univ_sharpe,
                },
                summary=(
                    f"Robustness early-stopped at Universe sensitivity test: "
                    f"Sharpe dropped from {self.base_sharpe:.2f} to {self.univ_sharpe:.2f} "
                    f"({self.univ_reason or 'OVERFITTED_UNIVERSE'})."
                ),
            )
            return self.report, self.experiments
        return None

    def _record_invalid_variant(
        self,
    ) -> tuple[RobustnessReport, list[CandidateExperiment]] | None:
        """Record an invalid variant; stop the suite when early stopping is on."""
        self.evidence = RobustnessEvidence(
            configuration_name=self.var.candidate_id,
            expression=self.clean_var_expr,
            passed=False,
            rejection_reasons=self.variant_errors,
        )
        self.experiments.append(
            CandidateExperiment(
                candidate=self.var,
                simulation=None,
                evaluation=None,
                experiment_id=f"rob-{self.var.candidate_id}",
                experiment_config={"validation_errors": self.variant_errors},
            )
        )
        if self.should_early_stop:
            return (
                RobustnessReport(
                    candidate_id=self.candidate.candidate_id,
                    test_type=RobustnessTestType.PARAMETER_PERTURBATION,
                    base_expression=self.candidate.expression,
                    passed=False,
                    status=RobustnessStatus.FRAGILE,
                    configurations_tested=len(self.experiments),
                    failed_count=1,
                    failure_patterns=self.variant_errors,
                    confidence=0.0,
                    evidences=[self.evidence],
                    summary="Robustness stopped on invalid variant.",
                ),
                self.experiments,
            )
        return None

    def _simulate_variant(self) -> None:
        """Simulate the variant, evaluate it and record the experiment."""
        self.var_req = SimulationRequest(
            operation_key=f"op-rob-var-{self.run_id}-{self.iteration_id}-{self.var.candidate_id}",
            candidate_id=self.var.candidate_id,
            expression=self.clean_var_expr,
            settings=self.clean_var_settings,
        )
        with LangfuseTracer.trace_span(
            OBS_ROBUSTNESS_TEST,
            input_data={
                "test_type": "parameter_variation",
                "candidate_id": self.var.candidate_id,
                "expression": self.clean_var_expr,
                "settings": self.clean_var_settings,
            },
            metadata={
                "run_id": self.run_id,
                "iteration_id": self.iteration_id,
                "candidate_id": self.var.candidate_id,
                "base_candidate_id": self.candidate.candidate_id,
                "test_type": "parameter_variation",
            },
        ) as self.var_obs:
            self.var_sim = self.browser.simulate(self.var_req)
            if self.remaining is not None:
                self.remaining -= 1
            self.rob_eval_policy = self.eval_policy
            if self.base_sharpe > 0:
                self.rob_eval_policy = self.eval_policy.model_copy(
                    update={
                        "min_sharpe": max(0.60, self.base_sharpe * (1.0 - 0.30)),
                        "min_fitness": 0.50,
                    }
                )
            self.var_eval = evaluate_simulation(
                candidate_id=self.var.candidate_id,
                metrics=self.var_sim.metrics,
                metric_sets=self.var_sim.metric_sets,
                policy=self.rob_eval_policy,
                metrics_source=self.var_sim.metrics_source,
                quality_grade=self.var_sim.quality_grade,
                checks=self.var_sim.checks,
                holdout_is_derived=self.var_sim.holdout_is_derived,
            )
            if self.var_obs is not None and hasattr(self.var_obs, "update"):
                try:
                    self.var_obs.update(
                        output={
                            "status": self.var_sim.status.value
                            if hasattr(self.var_sim.status, "value")
                            else str(self.var_sim.status),
                            "passed": self.var_eval.passed,
                            "sharpe": (self.var_sim.metrics or {}).get("sharpe"),
                            "fitness": (self.var_sim.metrics or {}).get("fitness"),
                            "turnover": (self.var_sim.metrics or {}).get("turnover"),
                            "rejections": self.var_eval.rejection_reasons,
                        }
                    )
                except Exception:
                    logger.debug(
                        "Suppressed exception in run_progressive_suite()",
                        exc_info=True,
                    )
                    pass
        self.var_exp = CandidateExperiment(
            candidate=self.var,
            simulation=self.var_sim,
            evaluation=self.var_eval,
            experiment_id=f"rob-{self.var.candidate_id}",
            experiment_config={
                "configuration_name": self.var.candidate_id,
                "variant_type": "robustness_variant",
            },
        )
        self.experiments.append(self.var_exp)

    def _run_variant(
        self,
    ) -> tuple[RobustnessReport, list[CandidateExperiment]] | None:
        """Simulate one variant; a returned tuple ends the whole suite early."""
        if self.remaining is not None and self.remaining <= 0:
            self.stop_variants = True
            return None
        self.clean_var_expr, self.clean_var_settings = (
            self.var.expression,
            dict(self.settings),
        )
        self.variant_errors = expression_validation_errors(
            self.clean_var_expr, self.owner.catalog
        )
        if self.variant_errors:
            early = self._record_invalid_variant()
            if early is not None:
                return early
            return None
        self._simulate_variant()

        if self.should_early_stop and not self.var_eval.passed:
            self.early_stopped_variant = True
            self.stop_reason = "VARIANT_FAILED"
            self.stop_variants = True
        return None


class RobustnessService:
    """End-to-end service for managing alpha robustness evaluations."""

    def __init__(
        self,
        catalog: BrainCatalog,
        analyzer: RobustnessAnalyzer | None = None,
        early_stop_on_first_failure: bool = False,
    ) -> None:
        self.catalog = catalog
        self.suite = RobustnessSuite(catalog)
        self.analyzer = analyzer or RobustnessAnalyzer()
        self.early_stop_on_first_failure = early_stop_on_first_failure

    def check_universe_sensitivity(
        self,
        base_sharpe: float,
        universe_sharpe: float,
        max_allowed_drop_ratio: float = 0.50,
    ) -> tuple[bool, str | None]:
        """Check whether candidate retains performance when testing across universes.

        If universe Sharpe drops by more than 50% relative to base Sharpe,
        or turns non-positive, flags as OVERFITTED_UNIVERSE.
        """
        if universe_sharpe <= 0.0:
            return False, "OVERFITTED_UNIVERSE"
        if base_sharpe > 0.0:
            drop_ratio = (base_sharpe - universe_sharpe) / base_sharpe
            if drop_ratio > max_allowed_drop_ratio:
                return False, "OVERFITTED_UNIVERSE"
        return True, None

    def generate_decay_suite(
        self,
        candidate: AlphaCandidate,
        windows: Sequence[int] | None = None,
    ) -> list[AlphaCandidate]:
        """Generate time-series decay variations for explicit windows.

        Fails closed and returns an empty list when windows are omitted,
        preventing implicit candidate priors.
        """
        if not windows:
            return []
        return self.suite.generate_decay_variants(candidate, windows=windows)

    def generate_neutralization_suite(
        self,
        candidate: AlphaCandidate,
        groups: Sequence[str] | str | None = None,
    ) -> list[AlphaCandidate]:
        """Generate group neutralization variations for explicit groups.

        Fails closed and returns an empty list when groups are omitted,
        preventing implicit candidate priors.
        """
        if not groups:
            return []
        return self.suite.generate_neutralization_variants(candidate, groups=groups)

    def generate_perturbation_suite(
        self, candidate: AlphaCandidate
    ) -> list[AlphaCandidate]:
        """Generate lookback/constant parameter perturbation variations."""
        return self.suite.generate_parameter_perturbations(
            candidate, perturbation_factors=(0.8, 1.2)
        )

    def generate_full_suite(
        self,
        candidate: AlphaCandidate,
        windows: Sequence[int] | None = None,
        groups: Sequence[str] | str | None = None,
    ) -> list[AlphaCandidate]:
        """Generate comprehensive multi-dimensional robustness candidates."""
        variants: list[AlphaCandidate] = []
        # 1. Decay variations
        variants.extend(self.generate_decay_suite(candidate, windows=windows)[:2])
        # 2. Neutralization variations
        variants.extend(
            self.generate_neutralization_suite(candidate, groups=groups)[:2]
        )
        # 3. Parameter perturbations
        variants.extend(self.generate_perturbation_suite(candidate)[:2])
        return variants

    def run_progressive_suite(
        self,
        candidate: AlphaCandidate,
        browser: Any,
        base_sharpe: float,
        *,
        base_settings: dict[str, Any] | None = None,
        evaluation_policy: EvaluationPolicy | None = None,
        early_stop_on_first_failure: bool | None = None,
        run_id: str = "run-0",
        iteration_id: str = "iteration-1",
        trial_sharpes: list[float] | None = None,
        universe_target: str = "TOP1000",
        decay_windows: Sequence[int] | None = None,
        max_simulations: int | None = None,
    ) -> tuple[RobustnessReport, list[CandidateExperiment]]:
        """Progressive robustness testing with early stopping.

        Stages:
        1. Universe sensitivity test (e.g. Top3000 -> Top1000).
           If Sharpe drops > 50% or becomes <= 0, marks OVERFITTED_UNIVERSE and
           stops immediately if early stopping is enabled.
        2. Time-series decay variations.
           Stops on first failure if early stopping is enabled.
        3. Parameter perturbation variations.
        """
        return _ProgressiveSuite(self).run(
            candidate=candidate,
            browser=browser,
            base_sharpe=base_sharpe,
            base_settings=base_settings,
            evaluation_policy=evaluation_policy,
            early_stop_on_first_failure=early_stop_on_first_failure,
            run_id=run_id,
            iteration_id=iteration_id,
            trial_sharpes=trial_sharpes,
            universe_target=universe_target,
            decay_windows=decay_windows,
            max_simulations=max_simulations,
        )

    def evaluate_results(
        self,
        *,
        candidate_id: str,
        base_expression: str,
        test_type: RobustnessTestType = RobustnessTestType.DECAY,
        experiments: list[CandidateExperiment] | list[Experiment] | Any,
        total_trials: int = 1,
        all_trial_sharpes: list[float] | None = None,
        base_sharpe: float | None = None,
        max_drop_tolerance: float = 0.30,
    ) -> RobustnessReport:
        """Synthesize multi-configuration evidence into an authoritative report."""
        return self.analyzer.analyze(
            candidate_id=candidate_id,
            base_expression=base_expression,
            test_type=test_type,
            experiments=experiments,
            total_trials=total_trials,
            all_trial_sharpes=all_trial_sharpes,
            base_sharpe=base_sharpe,
            max_drop_tolerance=max_drop_tolerance,
        )
