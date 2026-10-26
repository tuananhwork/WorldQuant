"""Robustness Intelligence application service.

Coordinates the planning, variant generation, simulation execution, and
multi-evidence synthesis for alpha candidate robustness testing.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from brain_research.application.tracing import LangfuseTracer
from brain_research.domain.alpha import BrainCatalog
from brain_research.domain.evaluation import EvaluationPolicy, evaluate_simulation
from brain_research.domain.models import (
    DEFAULT_SIMULATION_SETTINGS,
    AlphaCandidate,
    CandidateExperiment,
    Experiment,
    SimulationRequest,
)
from brain_research.domain.robustness import (
    RobustnessAnalyzer,
    RobustnessEvidence,
    RobustnessReport,
    RobustnessStatus,
    RobustnessSuite,
    RobustnessTestType,
)
from brain_research.domain.unit_validation import expression_validation_errors

logger = logging.getLogger(__name__)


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
        should_early_stop = (
            self.early_stop_on_first_failure
            if early_stop_on_first_failure is None
            else early_stop_on_first_failure
        )
        settings = dict(base_settings or DEFAULT_SIMULATION_SETTINGS)
        eval_policy = evaluation_policy or EvaluationPolicy(version="robustness-policy")
        experiments: list[CandidateExperiment] = []
        base_errors = expression_validation_errors(candidate.expression, self.catalog)
        if base_errors:
            evidence = RobustnessEvidence(
                configuration_name="base_expression",
                expression=candidate.expression,
                passed=False,
                rejection_reasons=base_errors,
            )
            return (
                RobustnessReport(
                    candidate_id=candidate.candidate_id,
                    test_type=RobustnessTestType.UNIVERSE_SPLIT,
                    base_expression=candidate.expression,
                    passed=False,
                    status=RobustnessStatus.NOT_TESTED,
                    configurations_tested=0,
                    failed_count=1,
                    failure_patterns=base_errors,
                    confidence=0.0,
                    evidences=[evidence],
                    summary="Robustness blocked by static expression validation.",
                ),
                experiments,
            )

        # Stage 1: Universe Sensitivity Test
        if max_simulations is not None and max_simulations <= 0:
            return self.evaluate_results(
                candidate_id=candidate.candidate_id,
                base_expression=candidate.expression,
                experiments=[],
                total_trials=0,
            ), []
        remaining = max_simulations
        univ_settings = dict(settings)
        univ_settings["universe"] = universe_target
        univ_cand = candidate.model_copy(
            update={"candidate_id": f"{candidate.candidate_id}-univ-{universe_target}"}
        )
        clean_univ_expr, clean_univ_settings = univ_cand.expression, dict(univ_settings)
        univ_req = SimulationRequest(
            operation_key=f"op-rob-univ-{run_id}-{iteration_id}-{candidate.candidate_id}",
            candidate_id=univ_cand.candidate_id,
            expression=clean_univ_expr,
            settings=clean_univ_settings,
        )
        with LangfuseTracer.trace_span(
            f"robustness:test:univ_{universe_target.lower()}",
            input_data={
                "test_type": "universe_sensitivity",
                "universe": universe_target,
                "candidate_id": univ_cand.candidate_id,
                "expression": clean_univ_expr,
                "settings": clean_univ_settings,
            },
            metadata={
                "run_id": run_id,
                "iteration_id": iteration_id,
                "candidate_id": candidate.candidate_id,
            },
        ) as univ_obs:
            univ_sim = browser.simulate(univ_req)
            if remaining is not None:
                remaining -= 1
            univ_eval = evaluate_simulation(
                candidate_id=univ_cand.candidate_id,
                metrics=univ_sim.metrics,
                metric_sets=univ_sim.metric_sets,
                policy=eval_policy,
                metrics_source=univ_sim.metrics_source,
                quality_grade=univ_sim.quality_grade,
                checks=univ_sim.checks,
                holdout_is_derived=univ_sim.holdout_is_derived,
            )
            if univ_obs is not None and hasattr(univ_obs, "update"):
                try:
                    univ_obs.update(
                        output={
                            "status": univ_sim.status.value
                            if hasattr(univ_sim.status, "value")
                            else str(univ_sim.status),
                            "passed": univ_eval.passed,
                            "sharpe": (univ_sim.metrics or {}).get("sharpe"),
                            "fitness": (univ_sim.metrics or {}).get("fitness"),
                            "turnover": (univ_sim.metrics or {}).get("turnover"),
                            "rejections": univ_eval.rejection_reasons,
                        }
                    )
                except Exception:
                    logger.debug(
                        "Suppressed exception in run_progressive_suite()", exc_info=True
                    )
                    pass

        univ_sharpe = float(univ_sim.metrics.get("sharpe", 0.0))
        is_univ_pass, univ_reason = self.check_universe_sensitivity(
            base_sharpe=base_sharpe, universe_sharpe=univ_sharpe
        )

        univ_rejections = list(univ_eval.rejection_reasons)
        if not is_univ_pass and univ_reason:
            univ_rejections.append(univ_reason)
            univ_eval = univ_eval.model_copy(
                update={"passed": False, "rejection_reasons": univ_rejections}
            )

        univ_exp = CandidateExperiment(
            candidate=univ_cand,
            simulation=univ_sim,
            evaluation=univ_eval,
            experiment_id=f"rob-{univ_cand.candidate_id}",
            experiment_config={
                "configuration_name": f"universe_{universe_target.lower()}",
                "variant_type": "universe_sensitivity",
                "parameter_key": "universe",
                "parameter_value": universe_target,
            },
        )
        experiments.append(univ_exp)

        if not is_univ_pass and should_early_stop:
            # Early stop at universe test
            evidence = RobustnessEvidence(
                configuration_name=f"universe_{universe_target.lower()}",
                parameter_key="universe",
                parameter_value=universe_target,
                expression=univ_cand.expression,
                metrics=dict(univ_sim.metrics),
                passed=False,
                rejection_reasons=[univ_reason or "OVERFITTED_UNIVERSE"],
            )
            report = RobustnessReport(
                candidate_id=candidate.candidate_id,
                test_type=RobustnessTestType.UNIVERSE_SPLIT,
                base_expression=candidate.expression,
                passed=False,
                status=RobustnessStatus.FRAGILE,
                configurations_tested=1,
                passed_count=0,
                failed_count=1,
                pass_rate=0.0,
                failure_patterns=[univ_reason or "OVERFITTED_UNIVERSE"],
                confidence=0.20,
                evidences=[evidence],
                details={
                    "early_stopped": True,
                    "early_stop_stage": "UNIVERSE_SENSITIVITY",
                    "stop_reason": univ_reason or "OVERFITTED_UNIVERSE",
                    "base_sharpe": base_sharpe,
                    "universe_sharpe": univ_sharpe,
                },
                summary=(
                    f"Robustness early-stopped at Universe sensitivity test: "
                    f"Sharpe dropped from {base_sharpe:.2f} to {univ_sharpe:.2f} "
                    f"({univ_reason or 'OVERFITTED_UNIVERSE'})."
                ),
            )
            return report, experiments

        # Stage 2 & 3: test variants in stage order. Do not pre-build or queue
        # later stages before an early-stop decision is known.
        early_stopped_variant = False
        stop_reason = ""
        subsequent_stages = [
            self.generate_decay_suite(candidate, windows=decay_windows)[:2],
            self.generate_perturbation_suite(candidate)[:2],
        ]
        for stage_variants in subsequent_stages:
            for var in stage_variants:
                if remaining is not None and remaining <= 0:
                    break
                clean_var_expr, clean_var_settings = var.expression, dict(settings)
                variant_errors = expression_validation_errors(
                    clean_var_expr, self.catalog
                )
                if variant_errors:
                    evidence = RobustnessEvidence(
                        configuration_name=var.candidate_id,
                        expression=clean_var_expr,
                        passed=False,
                        rejection_reasons=variant_errors,
                    )
                    experiments.append(
                        CandidateExperiment(
                            candidate=var,
                            simulation=None,
                            evaluation=None,
                            experiment_id=f"rob-{var.candidate_id}",
                            experiment_config={"validation_errors": variant_errors},
                        )
                    )
                    if should_early_stop:
                        return (
                            RobustnessReport(
                                candidate_id=candidate.candidate_id,
                                test_type=RobustnessTestType.PARAMETER_PERTURBATION,
                                base_expression=candidate.expression,
                                passed=False,
                                status=RobustnessStatus.FRAGILE,
                                configurations_tested=len(experiments),
                                failed_count=1,
                                failure_patterns=variant_errors,
                                confidence=0.0,
                                evidences=[evidence],
                                summary="Robustness stopped on invalid variant.",
                            ),
                            experiments,
                        )
                    continue
                var_req = SimulationRequest(
                    operation_key=f"op-rob-var-{run_id}-{iteration_id}-{var.candidate_id}",
                    candidate_id=var.candidate_id,
                    expression=clean_var_expr,
                    settings=clean_var_settings,
                )
                with LangfuseTracer.trace_span(
                    f"robustness:test:{var.candidate_id}",
                    input_data={
                        "test_type": "parameter_variation",
                        "candidate_id": var.candidate_id,
                        "expression": clean_var_expr,
                        "settings": clean_var_settings,
                    },
                    metadata={
                        "run_id": run_id,
                        "iteration_id": iteration_id,
                        "base_candidate_id": candidate.candidate_id,
                    },
                ) as var_obs:
                    var_sim = browser.simulate(var_req)
                    if remaining is not None:
                        remaining -= 1
                    rob_eval_policy = eval_policy
                    if base_sharpe > 0:
                        rob_eval_policy = eval_policy.model_copy(
                            update={
                                "min_sharpe": max(0.60, base_sharpe * (1.0 - 0.30)),
                                "min_fitness": 0.50,
                            }
                        )
                    var_eval = evaluate_simulation(
                        candidate_id=var.candidate_id,
                        metrics=var_sim.metrics,
                        metric_sets=var_sim.metric_sets,
                        policy=rob_eval_policy,
                        metrics_source=var_sim.metrics_source,
                        quality_grade=var_sim.quality_grade,
                        checks=var_sim.checks,
                        holdout_is_derived=var_sim.holdout_is_derived,
                    )
                    if var_obs is not None and hasattr(var_obs, "update"):
                        try:
                            var_obs.update(
                                output={
                                    "status": var_sim.status.value
                                    if hasattr(var_sim.status, "value")
                                    else str(var_sim.status),
                                    "passed": var_eval.passed,
                                    "sharpe": (var_sim.metrics or {}).get("sharpe"),
                                    "fitness": (var_sim.metrics or {}).get("fitness"),
                                    "turnover": (var_sim.metrics or {}).get("turnover"),
                                    "rejections": var_eval.rejection_reasons,
                                }
                            )
                        except Exception:
                            logger.debug(
                                "Suppressed exception in run_progressive_suite()",
                                exc_info=True,
                            )
                            pass
                var_exp = CandidateExperiment(
                    candidate=var,
                    simulation=var_sim,
                    evaluation=var_eval,
                    experiment_id=f"rob-{var.candidate_id}",
                    experiment_config={
                        "configuration_name": var.candidate_id,
                        "variant_type": "robustness_variant",
                    },
                )
                experiments.append(var_exp)

                if should_early_stop and not var_eval.passed:
                    early_stopped_variant = True
                    stop_reason = "VARIANT_FAILED"
                    break
            if early_stopped_variant:
                break

        test_type = (
            RobustnessTestType.PARAMETER_PERTURBATION
            if any("p-" in exp.candidate.candidate_id for exp in experiments)
            else RobustnessTestType.DECAY
        )
        report = self.evaluate_results(
            candidate_id=candidate.candidate_id,
            base_expression=candidate.expression,
            test_type=test_type,
            experiments=experiments,
            total_trials=max(len(trial_sharpes or []), len(experiments)),
            all_trial_sharpes=trial_sharpes,
            base_sharpe=base_sharpe,
        )
        if early_stopped_variant:
            report.details["early_stopped"] = True
            report.details["stop_reason"] = stop_reason
            report.summary += f" [Early-stopped: {stop_reason}]"

        return report, experiments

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
