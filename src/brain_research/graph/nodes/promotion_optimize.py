"""Promotion optimize: _skip_optimization, _optimized_ids, _OptimizeStage."""

from __future__ import annotations

from datetime import timedelta
from typing import Any, cast

from brain_research.application import routing_policy
from brain_research.application.alpha_pass_report import self_correlation_limit
from brain_research.application.contracts import (
    BrowserOperationTimeoutError,
)
from brain_research.application.self_correlation import gate_self_correlation
from brain_research.domain.models_core import DEFAULT_SIMULATION_SETTINGS, RunStatus
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
from brain_research.domain.run_state import (
    GraphState,
    GraphStateModel,
    bound_errors,
    make_terminal_summary,
)
from brain_research.graph.nodes.common import _with_event, logger
from brain_research.graph.nodes.common_contract_binding import (
    _bind_candidate_to_current_contract,
)


def _skip_optimization(current: GraphStateModel, reason: str) -> GraphState:
    """Write a marker report so routers never loop back into the optimizer."""

    cid = current.candidate.candidate_id if current.candidate is not None else None
    output = _with_event(
        current, "optimize_agent", "OPTIMIZATION_SKIPPED", reason=reason
    )
    output["optimization_report"] = {
        "candidate_id": cid,
        "optimized_candidate_ids": [cid] if cid else [],
        "improved": False,
        "termination_reason": reason,
    }
    output["status"] = RunStatus.RUNNING.value
    return output


_MAX_OPTIMIZER_TRIALS = 64


def _merged_trials(current: GraphStateModel, result: Any) -> list[dict[str, Any]]:
    """Append this run's simulated variants to the bounded trial log."""
    keys = ("candidate_id", "expression", "fingerprint", "lineage", "hypothesis_id")
    initial = getattr(getattr(result, "initial_candidate", None), "candidate_id", None)
    new = [
        {k: row.get(k) for k in keys}
        for row in (getattr(result, "history", None) or [])
        if isinstance(row, dict)
        and row.get("candidate_id") not in (None, initial)
        and row.get("expression")
    ]
    return [*current.optimizer_trials, *new][-_MAX_OPTIMIZER_TRIALS:]


def _optimized_ids(result: Any, input_id: str) -> list[str]:
    ids: list[str] = [input_id]
    best = getattr(result, "best_candidate", None)
    if best is not None and best.candidate_id not in ids:
        ids.append(best.candidate_id)
    for row in getattr(result, "history", None) or []:
        vid = row.get("candidate_id") if isinstance(row, dict) else None
        if isinstance(vid, str) and vid and vid not in ids:
            ids.append(vid)
    return ids


class _OptimizeStage:
    """Phase state for one `node` pass of `_optimize_agent` (method-object form)."""

    def __init__(self, browser: Any, engine: Any, settings: Any) -> None:
        self.browser = browser
        self.engine = engine
        self.settings = settings
        self.opt_variant_pool: list[Any] = []

    def run(self, state: GraphState) -> GraphState:
        self.state = state
        self.current = GraphStateModel.from_state(self.state)
        early = self._guard_optimization()
        if early is not None:
            return early

        self._build_optimizer_settings()

        self.deadline_at = self.current.started_at + timedelta(
            seconds=self.current.policy.limits.max_duration_seconds
        )
        self.opt_initial_variants = self._unsimulated_initial_variants()
        try:
            self.result = self.engine.optimize(
                candidate=self.current.candidate,
                initial_evaluation=self.current.evaluation,
                initial_simulation=self.current.simulation,
                browser=self.browser,
                evaluation_policy=self.current.evaluation_policy,
                base_settings=self.opt_settings,
                run_id=self.current.run_id,
                iteration_id=self.current.iteration_id,
                max_simulations=self.remaining_budget,
                candidate_gate=lambda candidate: _bind_candidate_to_current_contract(
                    self.current, candidate
                ),
                deadline_at=self.deadline_at,
                parallel_workers=self.settings.optimizer_parallel_simulations,
                hypothesis=(
                    getattr(self.current, "current_hypothesis", None)
                    or (
                        self.current.hypotheses[0]
                        if getattr(self.current, "hypotheses", None)
                        else None
                    )
                ),
                packet=getattr(self.current, "seed_packet", None),
                initial_variants=self.opt_initial_variants,
            )
        except BrowserOperationTimeoutError as exc:
            logger.warning(
                "[Optimizer] Simulation timed out: %s; proceeding with base candidate",
                exc,
            )
            self.output = _with_event(
                self.current,
                "optimize_agent",
                "EXTERNAL_RESULT_TIMEOUT_SKIPPED",
                reason="BROWSER_TIMEOUT",
                operation_key=exc.operation_key,
            )
            self.output.update(
                {
                    "optimization_report": None,
                    "status": RunStatus.RUNNING.value,
                }
            )
            return self.output
        except Exception as exc:
            logger.warning(
                "[Optimizer] Unexpected error during optimization: %s; proceeding with current state",
                exc,
            )
            self.output = _with_event(
                self.current,
                "optimize_agent",
                "OPTIMIZATION_ERROR_SKIPPED",
                reason=str(exc)[:500],
            )
            self.output.update(
                {
                    "optimization_report": None,
                    "status": RunStatus.RUNNING.value,
                }
            )
            return self.output

        self._gate_winner_self_correlation()
        early = self._deadline_exceeded_output()
        if early is not None:
            return early

        return self._optimized_output()

    def _gate_winner_self_correlation(self) -> None:
        """[GUARD:OPTIMIZER_SELF_CORRELATION] Gate a passing winner like any evaluation.

        Variants are scored by evaluate_simulation alone; without this a winner above the
        limit was promoted and harvested (run59: E56aRL2P, platform value 0.729 > 0.70).
        """
        best, sim = self.result.best_evaluation, self.result.best_simulation
        if not self.result.improved or best is None or not best.passed or sim is None:
            return
        gated, _ = gate_self_correlation(
            best,
            self.browser,
            sim.alpha_id,
            self_correlation_limit(self.current.evaluation_policy),
        )
        if gated is not best:
            self.result = self.result.model_copy(update={"best_evaluation": gated})

    def _report_with_ids(self, res: Any, cur: GraphStateModel) -> dict[str, Any]:
        self.report = cast(dict[str, Any], res.model_dump(mode="json"))
        self.input_id = cur.candidate.candidate_id if cur.candidate is not None else ""
        self.report["candidate_id"] = self.input_id
        self.report["optimized_candidate_ids"] = _optimized_ids(res, self.input_id)
        return self.report

    def _apply_improved_candidate(self, out: Any) -> None:
        if not self.result.improved or self.result.best_candidate is None:
            return
        from brain_research.domain.models import CandidateExperiment
        from brain_research.domain.models_core import CandidateStatus

        self.eval_status = (
            CandidateStatus.EVALUATED
            if self.result.best_evaluation is not None
            else getattr(
                self.result.best_candidate, "status", CandidateStatus.STATIC_VALID
            )
        )
        self.best_cand = self.result.best_candidate.model_copy(
            update={"status": self.eval_status}
        )
        out["candidate"] = self.best_cand.model_dump(mode="json")
        out["candidate_id"] = self.best_cand.candidate_id
        if self.result.best_simulation is not None:
            out["simulation"] = self.result.best_simulation.model_dump(mode="json")
        if self.result.best_evaluation is not None:
            out["evaluation"] = self.result.best_evaluation.model_dump(mode="json")

        self.opt_exp = CandidateExperiment(
            candidate=self.best_cand,
            simulation=self.result.best_simulation,
            evaluation=self.result.best_evaluation,
        )
        self.existing_exps = list(self.current.experiments or [])
        self.exps_list: list[dict[str, Any]] = [
            e.model_dump(mode="json")
            if hasattr(e, "model_dump")
            else cast(dict[str, Any], e)
            for e in self.existing_exps
        ]
        self.exps_list.append(self.opt_exp.model_dump(mode="json"))
        out["experiments"] = self.exps_list

    def _unsimulated_initial_variants(self) -> list[Any] | None:
        """Refined variants the optimizer may inherit, minus anything already simulated.

        [GUARD:NO_RESIMULATION] On near-pass routing ``candidate_batch`` is the batch that was
        just simulated (the candidate and its siblings); inheriting it spent optimizer step 1
        re-proposing known results (run33, alpha 88RqopJX).
        """
        pool = list(self.current.candidate_batch or self.current.candidate_queue or [])
        # The whole pool is handed to the optimizer (and pruned from the queue afterwards);
        # only the simulation of already-known expressions is skipped.
        self.opt_variant_pool = pool

        def key(expression: str) -> str:
            return "".join(expression.split())

        seen_ids = {
            e.candidate.candidate_id
            for e in self.current.experiments
            if e.simulation is not None
        }
        seen_exprs = {
            key(e.candidate.expression)
            for e in self.current.experiments
            if e.simulation is not None
        }
        if self.current.candidate is not None:
            seen_ids.add(self.current.candidate.candidate_id)
            seen_exprs.add(key(self.current.candidate.expression))
        fresh = [
            c
            for c in pool
            if c.candidate_id not in seen_ids and key(c.expression) not in seen_exprs
        ]
        return fresh or None

    def _guard_optimization(self) -> GraphState | None:
        """Skip optimization when the budget, routing or inputs rule it out."""
        self.configured_budget = (
            self.current.research_budget.max_total_experiments
            if self.current.research_budget
            else 5
        )
        # Optimization evaluates multiple variants per step; reserve the
        # run-wide budget rather than allowing an unbounded direct browser loop.
        self.remaining_budget = max(
            0, self.configured_budget - self.current.simulation_count
        )
        if self.remaining_budget <= 0:
            return _skip_optimization(self.current, "SKIPPED_NO_BUDGET")
        self.eval_metrics_map = (
            self.current.simulation.metrics if self.current.simulation else {}
        )
        self.cand_pnl = float(self.eval_metrics_map.get("pnl", 0.0) or 0.0)
        self.cand_turnover = float(self.eval_metrics_map.get("turnover", 1.0) or 1.0)
        self.eval_sharpe = (
            float(self.current.evaluation.scorecard.get("sharpe", 0.0) or 0.0)
            if self.current.evaluation
            else 0.0
        )

        # [GUARD:OPTIMIZER_ROUTE] Single shared viability policy (passed or policy-relative
        # near-pass, never optimized before). No absolute PnL shortcuts.
        if self.current.candidate is None or self.current.evaluation is None:
            return _skip_optimization(self.current, "SKIPPED_MISSING_DATA")
        if routing_policy.optimizer_route(self.current, self.settings) is None:
            return _skip_optimization(self.current, "SKIPPED_NOT_VIABLE")
        if self.current.simulation is None:
            return _skip_optimization(self.current, "SKIPPED_MISSING_DATA")
        return None

    def _build_optimizer_settings(self) -> None:
        """Derive the optimizer simulation settings from the policy and settings."""
        self.opt_settings = dict(
            self.current.simulation_settings or DEFAULT_SIMULATION_SETTINGS
        )
        if self.current.simulation and self.current.simulation.settings:
            self.opt_settings.update(dict(self.current.simulation.settings))
        elif self.current.candidate:
            self.cand_settings = getattr(
                self.current.candidate, "simulation_settings", None
            )
            if isinstance(self.cand_settings, dict):
                self.opt_settings.update(dict(self.cand_settings))

        # [GUARD:PRESERVE_SIMULATION_SETTINGS] Preserve candidate's verified universe and decay!
        # Do not override candidate's universe (e.g. TOP200, TOP1000) with settings.optimized_universe (TOP3000),
        # as cross-universe transfer dilutes factor effectiveness and breaks targeted anomalies.
        if (
            self.eval_sharpe
            >= resolve_policy_thresholds(None, self.settings).min_sharpe
            or self.cand_pnl > self.settings.elite_alpha_pnl_threshold
            or self.cand_pnl > self.settings.viable_alpha_pnl_threshold
            or (
                self.cand_pnl > self.settings.elite_alpha_pnl_threshold
                and self.cand_turnover < self.settings.churn_turnover_tier2_threshold
            )
        ):
            if not self.opt_settings.get("universe"):
                self.opt_settings["universe"] = self.settings.optimized_universe
            if "decay" not in self.opt_settings:
                self.opt_settings["decay"] = self.settings.optimized_decay
            if self.settings.optimized_truncation:
                self.opt_settings["truncation"] = str(
                    self.settings.optimized_truncation
                )
            self.opt_settings["pasteurization"] = "ON"
            self.opt_settings["nan_handling"] = "OFF"
            self.opt_settings["nanHandling"] = "OFF"
            if self.settings.optimized_neutralization and not self.opt_settings.get(
                "neutralization"
            ):
                self.opt_settings["neutralization"] = (
                    self.settings.optimized_neutralization
                )

    def _deadline_exceeded_output(self) -> GraphState | None:
        """Build the output for an optimizer run that hit its deadline."""
        if self.result.deadline_exceeded:
            self.output = _with_event(
                self.current,
                "optimize_agent",
                "OPTIMIZATION_DEADLINE_EXCEEDED",
                deadline_at=self.deadline_at.isoformat(),
                simulations_run=self.result.simulations_run,
                variants_skipped=self.result.variants_skipped,
                queue_remaining=len(self.current.candidate_queue),
            )
            self.output["optimization_report"] = self._report_with_ids(
                self.result, self.current
            )
            self.output["simulation_count"] = self.current.simulation_count + max(
                0, self.result.simulations_run
            )
            self._apply_improved_candidate(self.output)
            self.best_eval = (
                self.result.best_evaluation
                if self.result.improved and self.result.best_evaluation is not None
                else self.current.evaluation
            )
            if self.best_eval is not None and self.best_eval.passed:
                # Passed best candidate: keep going to robustness/promotion.
                self.output["status"] = RunStatus.RUNNING.value
                return self.output
            self.output["graph_status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
            self.output["status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
            self.output["errors"] = bound_errors(
                [*self.current.errors, "OPTIMIZER_DEADLINE_EXCEEDED"]
            )
            self.output["terminal_summary"] = make_terminal_summary(
                self.current,
                terminal_gate="optimize_agent",
                terminal_reason="OPTIMIZER_DEADLINE_EXCEEDED",
                simulation_attempted=True,
                submission_attempted=False,
                submission_status="NOT_SUBMITTED",
                queue_remaining=len(self.current.candidate_queue),
                resumable=bool(self.current.candidate_queue),
            ).model_dump(mode="json")
            return self.output
        return None

    def _optimized_output(self) -> GraphState:
        """Build the output for a completed optimizer run."""
        self.output = _with_event(
            self.current,
            "optimize_agent",
            "ALPHA_OPTIMIZED",
            improved=self.result.improved,
            initial_score=self.result.initial_score,
            best_score=self.result.best_score,
            initial_sharpe=self.result.initial_metrics.get("sharpe", 0.0),
            best_sharpe=self.result.best_metrics.get("sharpe", 0.0),
            iterations_run=self.result.iterations_run,
            simulations_run=self.result.simulations_run,
        )

        self.output["optimization_report"] = self._report_with_ids(
            self.result, self.current
        )
        self.output["optimizer_trials"] = _merged_trials(self.current, self.result)
        self.output["simulation_count"] = self.current.simulation_count + max(
            0, self.result.simulations_run
        )
        self.passed_backlog_ids = {
            e.candidate.candidate_id
            for e in (self.current.experiments or [])
            if getattr(e, "evaluation", None) is not None
            and e.evaluation is not None
            and e.evaluation.passed
        }
        self.consumed_variant_ids = {
            getattr(v, "candidate_id", None)
            or (v.get("candidate_id") if isinstance(v, dict) else None)
            for v in self.opt_variant_pool
        }
        self.output["candidate_batch"] = []
        self.output["candidate_queue"] = [
            q.model_dump(mode="json")
            if hasattr(q, "model_dump")
            else cast(dict[str, Any], q)
            for q in (self.current.candidate_queue or [])
            if (
                getattr(q, "candidate_id", None)
                or (q.get("candidate_id") if isinstance(q, dict) else None)
            )
            not in (self.consumed_variant_ids - self.passed_backlog_ids)
        ]
        self._apply_improved_candidate(self.output)
        self.output["status"] = RunStatus.RUNNING.value
        return self.output
