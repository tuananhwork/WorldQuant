"""Promotion robustness: _all_wq_checks_passed, _candidate_rank_key, _RobustnessStage."""

from __future__ import annotations

import math
from typing import Any

from brain_research.application.contracts import (
    BrowserOperationTimeoutError,
)
from brain_research.application.optimizer_support import (
    calculate_composite_fitness_score,
)
from brain_research.application.tracing_core import LangfuseTracer
from brain_research.application.tracing_names import OBS_ROBUSTNESS_TEST
from brain_research.config import load_settings
from brain_research.domain.alpha import (
    default_catalog,
)
from brain_research.domain.evaluation_submission import evaluate_simulation
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_core import DEFAULT_SIMULATION_SETTINGS, RunStatus
from brain_research.domain.models_execution import EvaluationDecision, SimulationRequest
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
from brain_research.domain.robustness_analysis import RobustnessTestType
from brain_research.domain.run_state import (
    GraphState,
    GraphStateModel,
)
from brain_research.domain.unit_validation import expression_validation_errors
from brain_research.graph.nodes.common import (
    _with_event,
    logger,
)
from brain_research.graph.operation_keys import _simulation_operation_key


def _all_wq_checks_passed(exp: CandidateExperiment) -> bool:
    if not exp.simulation or not exp.simulation.checks:
        return True
    for c in exp.simulation.checks:
        if isinstance(c, dict):
            if c.get("result") not in ("PASS", None):
                return False
        elif hasattr(c, "result"):
            if getattr(c, "result") not in ("PASS", None):
                return False
    return True


def _candidate_rank_key(
    exp: CandidateExperiment,
) -> tuple[int, float, float, float]:
    m: dict[str, float] = {}
    if exp.simulation and exp.simulation.metrics:
        m.update(
            {
                k: float(v)
                for k, v in exp.simulation.metrics.items()
                if isinstance(v, (int, float))
            }
        )
    if exp.evaluation and exp.evaluation.scorecard:
        m.update(
            {
                k: float(v)
                for k, v in exp.evaluation.scorecard.items()
                if isinstance(v, (int, float))
            }
        )
    s = float(m.get("sharpe", 0.0))
    f = float(m.get("fitness", 0.0))
    t = float(m.get("turnover", 0.0))
    try:
        comp = calculate_composite_fitness_score(m)
    except Exception:
        comp = (s * (max(0.0, f) ** 0.5)) / (1.0 + 0.5 * max(0.0, t))
    wq_ok = 1 if _all_wq_checks_passed(exp) else 0
    return (wq_ok, comp, s, f)


# Platform timeouts tolerated in one robustness test before it stops.
ROBUSTNESS_MAX_TIMEOUTS = 2


class _RobustnessStage:
    """Phase state for one `node` pass of `_robustness_agent` (method-object form)."""

    def __init__(self, browser: Any, service: Any) -> None:
        self.browser = browser
        self.service = service
        self.settings = load_settings()
        self.base_sharpe: float = 0.0
        self.early_stopped = False
        self.timeouts = 0
        self.current_passed = False
        self.idx = 0
        self.variant: AlphaCandidate
        self.eval_dec: EvaluationDecision
        self.active_candidate: AlphaCandidate
        self.rob_experiments: list[CandidateExperiment] = []

    def run(self, state: GraphState) -> GraphState:
        self.state = state
        self.current = GraphStateModel.from_state(self.state)
        early = self._guard_robustness()
        if early is not None:
            return early
        self._collect_trial_statistics()
        self._resolve_robustness_settings()
        if self.use_progressive:
            self.report, self.rob_experiments = self.service.run_progressive_suite(
                candidate=self.active_candidate,
                browser=self.browser,
                base_sharpe=self.base_sharpe,
                base_settings=self.effective_base_settings,
                evaluation_policy=self.current.evaluation_policy,
                run_id=self.current.run_id,
                iteration_id=self.current.iteration_id,
                trial_sharpes=self.trial_sharpes if self.trial_sharpes else None,
                max_simulations=self.remaining_simulations,
            )
        else:
            self._run_full_suite()
            if self.early_stopped:
                self.report.details["early_stopped"] = True

        self._build_robustness_output()

        # ADR-111: If base candidate already passed, preserve it unconditionally (100% Formula Sovereignty).
        # Only update candidate to a passing variant if base candidate did NOT pass evaluation.
        if not self.current_passed and self.passing_variants:
            self.best_variant = max(self.passing_variants, key=_candidate_rank_key)
            self.output["candidate"] = self.best_variant.candidate.model_dump(
                mode="json"
            )
            self.output["candidate_id"] = self.best_variant.candidate.candidate_id
            if self.best_variant.simulation is not None:
                self.output["simulation"] = self.best_variant.simulation.model_dump(
                    mode="json"
                )
            if self.best_variant.evaluation is not None:
                self.output["evaluation"] = self.best_variant.evaluation.model_dump(
                    mode="json"
                )

        self.output["status"] = RunStatus.RUNNING.value
        return self.output

    def _run_robustness_variant(self) -> bool:
        """Simulate and score one robustness variant; True stops the suite early."""
        self.clean_var_expr, self.clean_var_settings = (
            self.variant.expression,
            dict(self.effective_base_settings),
        )
        if expression_validation_errors(
            self.clean_var_expr, self.current.catalog or default_catalog()
        ):
            return False
        self.req = SimulationRequest(
            operation_key=_simulation_operation_key(
                self.current.run_id,
                self.current.iteration_id,
                self.variant.candidate_id,
            ),
            candidate_id=self.variant.candidate_id,
            expression=self.clean_var_expr,
            settings=self.clean_var_settings,
        )
        # ADR-191: Emit compact, informative sub-span for each robustness configuration
        with LangfuseTracer.trace_span(
            OBS_ROBUSTNESS_TEST,
            input_data={
                "test_index": self.idx,
                "total_tests": len(self.robustness_variants),
                "configuration": self.variant.candidate_id,
                "expression": self.variant.expression,
                "settings": self.current.simulation_settings,
            },
            metadata={
                "run_id": self.current.run_id,
                "iteration_id": self.current.iteration_id,
                "test_index": self.idx,
                "candidate_id": self.active_candidate.candidate_id,
                "variant_id": self.variant.candidate_id,
            },
        ) as self.rob_test_obs:
            try:
                self.sim_res = self.browser.simulate(self.req)
            except BrowserOperationTimeoutError as exc:
                # [GUARD:ROBUSTNESS_TIMEOUT] One timeout skips this configuration (run60 lost
                # a whole robustness test to its first one); a second one ends the test.
                self.timeouts += 1
                if self.timeouts < ROBUSTNESS_MAX_TIMEOUTS:
                    logger.warning(
                        "[Robustness] Simulation timed out for variant %s: %s; skipping it",
                        self.variant.candidate_id,
                        exc,
                    )
                    return False
                logger.warning(
                    "[Robustness] Simulation timed out for variant %s: %s; early stopping robustness testing",
                    self.variant.candidate_id,
                    exc,
                )
                self.early_stopped = True
                if self.rob_test_obs is not None and hasattr(
                    self.rob_test_obs, "update"
                ):
                    try:
                        self.rob_test_obs.update(
                            level="WARNING",
                            status_message=f"TIMEOUT {self.variant.candidate_id}",
                            output={"status": "TIMEOUT", "error": str(exc)},
                        )
                    except Exception:
                        logger.debug("Suppressed exception in node()", exc_info=True)
                        pass
                return True
            self._score_robustness_variant()
            self._close_robustness_span()
        self._record_robustness_experiment()
        if (
            self.current.research_budget
            and self.current.simulation_count
            >= self.current.research_budget.max_total_experiments
        ):
            return True
        if self.service.early_stop_on_first_failure and not self.eval_dec.passed:
            self.early_stopped = True
            return True

        # ADR-196: Adaptive Robustness Early-Stopping
        # When mathematical threshold (pass rate below Settings.robustness_min_pass_rate) is no longer reachable,
        # stop early to avoid wasting WorldQuant API simulations (min_pass_rate from Settings).
        self.failed_tests = sum(
            1 for e in self.experiments if e.evaluation and not e.evaluation.passed
        )
        self.max_allowed_fails = math.floor(
            len(self.robustness_variants)
            * (1.0 - self.settings.robustness_min_pass_rate)
        )
        if (
            len(self.robustness_variants) >= 4
            and self.failed_tests > self.max_allowed_fails
        ):
            logger.info(
                "[Robustness] Mathematical failure reached (%d failures > max allowed %d/%d). Early stopping.",
                self.failed_tests,
                self.max_allowed_fails,
                len(self.robustness_variants),
            )
            self.early_stopped = True
            return True
        return False

    def _score_robustness_variant(self) -> None:
        """Evaluate the robustness variant simulation against the policy."""
        self.rob_eval_policy = self.current.evaluation_policy
        if self.current.evaluation_policy and self.base_sharpe > 0:
            self.rob_eval_policy = self.current.evaluation_policy.model_copy(
                update={
                    "min_sharpe": max(
                        self.settings.robustness_min_sharpe_floor,
                        self.base_sharpe * self.settings.robustness_sharpe_retention,
                    ),
                    "min_fitness": self.settings.robustness_min_fitness,
                }
            )
        self.eval_dec = evaluate_simulation(
            policy=self.rob_eval_policy,
            metrics=self.sim_res.metrics,
            metric_sets=self.sim_res.metric_sets,
            metrics_source=self.sim_res.metrics_source,
            quality_grade=self.sim_res.quality_grade,
            checks=self.sim_res.checks,
            candidate_id=self.variant.candidate_id,
            provenance=self.sim_res.provenance,
            fitness_mode=self.sim_res.fitness_mode,
            train_dataset_id=self.sim_res.train_dataset_id,
            test_dataset_id=self.sim_res.test_dataset_id,
        )

    def _close_robustness_span(self) -> None:
        """Update the robustness trace span with the variant verdict."""
        if self.rob_test_obs is not None and hasattr(self.rob_test_obs, "update"):
            try:
                self.rob_test_obs.update(
                    output={
                        "status": (
                            self.sim_res.status.value
                            if hasattr(self.sim_res.status, "value")
                            else str(self.sim_res.status)
                        ),
                        "passed": self.eval_dec.passed,
                        "sharpe": (self.sim_res.metrics or {}).get("sharpe"),
                        "fitness": (self.sim_res.metrics or {}).get("fitness"),
                        "turnover": (self.sim_res.metrics or {}).get("turnover"),
                        "returns": (self.sim_res.metrics or {}).get("returns"),
                        "rejection_reasons": self.eval_dec.rejection_reasons,
                    }
                )
            except Exception:
                logger.debug("Suppressed exception in node()", exc_info=True)
                pass

    def _record_robustness_experiment(self) -> None:
        """Record the variant experiment and consume budget."""
        exp = CandidateExperiment(
            candidate=self.variant,
            simulation=self.sim_res,
            evaluation=self.eval_dec,
            experiment_id=f"rob-{self.variant.candidate_id}",
            experiment_config={
                "configuration_name": self.variant.candidate_id,
                "variant_type": "robustness",
            },
        )
        self.experiments.append(exp)
        self.current = self.current.model_copy(
            update={"simulation_count": self.current.simulation_count + 1}
        )

    def _guard_robustness(self) -> GraphState | None:
        """Block robustness without a concrete candidate or remaining budget."""
        self.cand_expr = (
            getattr(self.current.candidate, "expression", None)
            if self.current.candidate
            else None
        )
        if (
            self.current.candidate is None
            or not self.cand_expr
            or self.cand_expr == "PENDING_GENERATION"
        ):
            self.output = _with_event(
                self.current,
                "robustness_agent",
                "ROBUSTNESS_SKIPPED",
                reason="NO_VALID_CANDIDATE",
            )
            self.output["status"] = RunStatus.RUNNING.value
            self.output["robustness_report"] = None
            return self.output
        self.consumed_simulations = max(
            self.current.simulation_count,
            self.current.research_budget.experiments_consumed
            if self.current.research_budget
            else 0,
        )
        self.max_total_sims = (
            self.current.research_budget.max_total_experiments
            if self.current.research_budget
            else getattr(
                getattr(self.current.policy, "limits", None), "max_simulations", 20
            )
        )
        self.remaining_simulations = max(
            0, self.max_total_sims - self.consumed_simulations
        )
        if self.current.research_budget and self.remaining_simulations <= 0:
            self.output = _with_event(
                self.current,
                "robustness_agent",
                "FAIL_FAST",
                reason="SIMULATION_INVOCATION_BOUND",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            return self.output
        return None

    def _collect_trial_statistics(self) -> None:
        """Collect prior trial Sharpes and the base Sharpe."""
        self.trial_sharpes: list[float] = []
        for self.exp_model in self.current.experiments:
            if self.exp_model.metrics and "sharpe" in self.exp_model.metrics:
                self.trial_sharpes.append(float(self.exp_model.metrics["sharpe"]))
        if self.current.research_memory:
            self.mem = ResearchMemory.from_payload(self.current.research_memory)
            for self.m_exp in self.mem.experiments:
                if self.m_exp.metrics and "sharpe" in self.m_exp.metrics:
                    self.trial_sharpes.append(float(self.m_exp.metrics["sharpe"]))

        self.base_sharpe = resolve_policy_thresholds(
            self.current.evaluation_policy
        ).min_sharpe
        if (
            self.current.evaluation
            and self.current.evaluation.scorecard.get("sharpe") is not None
        ):
            self.base_sharpe = float(self.current.evaluation.scorecard["sharpe"])
        elif (
            self.current.simulation
            and self.current.simulation.metrics.get("sharpe") is not None
        ):
            self.base_sharpe = float(self.current.simulation.metrics["sharpe"])

        # ADR-192: Synchronize Robustness Simulation Settings with Candidate / Optimizer
        # Prefer the candidate's actual simulation settings (decay=0, truncation=0.05) over stale defaults

    def _resolve_robustness_settings(self) -> None:
        """Resolve base simulation settings and suite mode."""
        self.effective_base_settings = dict(
            self.current.simulation_settings or DEFAULT_SIMULATION_SETTINGS
        )
        if self.current.simulation and self.current.simulation.settings:
            self.effective_base_settings.update(dict(self.current.simulation.settings))
        elif self.current.candidate:
            self.cand_settings = getattr(
                self.current.candidate, "simulation_settings", None
            )
            if self.cand_settings:
                self.effective_base_settings.update(dict(self.cand_settings))

        assert self.current.candidate is not None
        self.active_candidate = self.current.candidate
        self.use_progressive = (
            getattr(self.service, "include_universe_test", False)
            or self.current.workflow_mode in ("multi_fidelity", "screening")
            or getattr(self.current.policy, "enable_screening", False)
            or bool(self.state.get("enable_screening", False))
        )

    def _run_full_suite(self) -> None:
        """Simulate the full robustness suite variant by variant."""
        self.variants = self.service.generate_full_suite(
            self.active_candidate,
            windows=(3, 5, 10, 20),
            groups=("subindustry", "sector"),
        )
        if not self.variants:
            self.variants = self.service.generate_decay_suite(
                self.active_candidate, windows=(3, 5, 10, 20)
            ) + self.service.generate_neutralization_suite(
                self.active_candidate, groups=("subindustry", "sector")
            )
        self.robustness_variants = self.variants[: self.remaining_simulations]
        self.experiments: list[CandidateExperiment] = []
        self.early_stopped = False
        self.timeouts = 0
        for self.idx, self.variant in enumerate(self.robustness_variants, 1):
            if self._run_robustness_variant():
                break

        self.test_type = (
            RobustnessTestType.PARAMETER_PERTURBATION
            if any("p-" in v.candidate_id for v in self.variants)
            else RobustnessTestType.DECAY
        )
        self.rob_experiments = self.experiments
        self.report = self.service.evaluate_results(
            candidate_id=self.active_candidate.candidate_id,
            base_expression=self.active_candidate.expression,
            test_type=self.test_type,
            experiments=self.experiments,
            total_trials=max(len(self.trial_sharpes), len(self.experiments)),
            all_trial_sharpes=self.trial_sharpes if self.trial_sharpes else None,
            base_sharpe=self.base_sharpe,
        )

    def _build_robustness_output(self) -> None:
        """Build the robustness output and carry the base candidate over."""
        self.output = _with_event(
            self.current,
            "robustness_agent",
            "ROBUSTNESS_EVALUATED",
            status=self.report.status.value,
            passed=self.report.passed,
            pass_rate=self.report.pass_rate,
            dsr=self.report.deflated_sharpe_ratio,
            cliff_detected=self.report.parameter_cliff_detected,
            early_stopped=self.report.details.get("early_stopped", False),
        )
        self.output["robustness_report"] = self.report.model_dump(mode="json")
        self.output["simulation_count"] = max(
            self.current.simulation_count,
            self.current.research_budget.experiments_consumed
            if self.current.research_budget
            else 0,
        )
        if self.current.research_budget:
            self.output["research_budget"] = self.current.research_budget.model_copy(
                update={
                    "experiments_consumed": self.current.research_budget.experiments_consumed
                    + len(self.rob_experiments)
                }
            ).model_dump(mode="json")

        # Synchronize winning robust candidate to state when robustness passed or passing variants exist
        self.passing_variants: list[CandidateExperiment] = [
            exp
            for exp in self.rob_experiments
            if exp.evaluation and exp.evaluation.passed
        ]

        self.current_passed = bool(
            self.current.evaluation and self.current.evaluation.passed
        )
        if self.current.candidate is not None:
            self.output["candidate"] = self.current.candidate.model_dump(mode="json")
            self.output["candidate_id"] = self.current.candidate.candidate_id
            if self.current.simulation is not None:
                self.output["simulation"] = self.current.simulation.model_dump(
                    mode="json"
                )
            if self.current.evaluation is not None:
                self.output["evaluation"] = self.current.evaluation.model_dump(
                    mode="json"
                )
