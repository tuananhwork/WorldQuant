"""Simulation nodes (screening and browser execution)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, cast

from brain_research.application.contracts import (
    BrowserAdapter,
    BrowserAuthenticationRequiredError,
    BrowserContractError,
    BrowserOperationTimeoutError,
)
from brain_research.application.orchestration_guards import (
    FailureController,
)
from brain_research.domain.models_core import (
    SCREENING_SIMULATION_SETTINGS,
    CandidateStatus,
    ExecutionMode,
    ExternalOperationStatus,
    RunStatus,
)
from brain_research.domain.models_execution import (
    ExternalOperation,
    SimulationRequest,
    SimulationResult,
)
from brain_research.graph.nodes.common import (
    _field_intent_map_for_state,
    _with_event,
)
from brain_research.graph.nodes.persistence_nodes import (
    _route_after_simulation as _route_after_simulation,  # canonical router; re-exported
)
from brain_research.graph.nodes.simulation_nodes_assembly import (
    _BrowserSimulateStageAssembly,
)
from brain_research.graph.nodes.simulation_nodes_support import (
    _simulation_semantic_errors,
)
from brain_research.graph.state import (
    GraphState,
    GraphStateModel,
    bound_errors,
    make_failure_context,
)
from brain_research.graph.workflow_legacy_nodes import (
    _run_budget_expired,
    _simulation_operation_key,
    _simulation_request_hash,
)
from brain_research.persistence.runtime import (
    EmergencyStopError,
    QuotaExceededError,
    RunPausedError,
)


class _ScreeningSimulateStage:
    """Phase state for one `node` pass of `_screening_simulate` (method-object form)."""

    def __init__(self, browser: Any) -> None:
        self.browser = browser

    def run(self, state: GraphState) -> GraphState:
        self.state = state
        self.current = GraphStateModel.from_state(self.state)
        if self.current.candidate is None:
            self.output = _with_event(
                self.current,
                "screening_simulate",
                "SIMULATION_BLOCKED",
                reason="MISSING_CANDIDATE",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            return self.output
        self.active_candidate = self.current.candidate
        early = self._check_screening_budget()
        if early is not None:
            return early
        early = self._check_screening_semantics()
        if early is not None:
            return early
        if _run_budget_expired(self.current):
            self.output = _with_event(
                self.current,
                "screening_simulate",
                "BUDGET_EXCEEDED",
                budget="duration",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            self.output["errors"] = bound_errors(
                [*self.current.errors, "run duration budget exceeded"]
            )
            return self.output

        self._build_screening_request()

        try:
            self.result = self.browser.simulate(self.request)
        except BrowserOperationTimeoutError as exc:
            return self._record_screening_timeout(exc)
        except QuotaExceededError:
            self.output = _with_event(
                self.current,
                "screening_simulate",
                "SIMULATION_RATE_LIMITED",
                reason="DAILY_QUOTA_EXHAUSTED",
            )
            self.output["status"] = RunStatus.RATE_LIMITED.value
            return self.output
        except EmergencyStopError:
            self.output = _with_event(
                self.current,
                "screening_simulate",
                "SIMULATION_BLOCKED",
                reason="EMERGENCY_STOP",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            return self.output
        except RunPausedError:
            self.output = _with_event(
                self.current,
                "screening_simulate",
                "SIMULATION_PAUSED",
            )
            self.output["simulation"] = cast(Any, None)
            self.output["simulation_batch"] = []
            self.output["status"] = RunStatus.PAUSED.value
            self.output["graph_status"] = RunStatus.PAUSED.value
            return self.output
        except BrowserAuthenticationRequiredError:
            self.output = _with_event(
                self.current,
                "screening_simulate",
                "SIMULATION_AUTH_REQUIRED",
            )
            self.output["status"] = RunStatus.AUTH_REQUIRED.value
            return self.output
        except BrowserContractError:
            self.output = _with_event(
                self.current,
                "screening_simulate",
                "SIMULATION_BLOCKED",
                reason="BROWSER_CONTRACT",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            return self.output

        return self._finish_screening_output()

    def _check_screening_budget(self) -> GraphState | None:
        """Fail fast when the screening invocation bound is reached."""
        self.configured_budget = (
            self.current.research_budget.max_total_experiments
            if self.current.research_budget
            else 1
        )
        if self.current.simulation_count >= self.configured_budget:
            return _with_event(
                self.current,
                "screening_simulate",
                "FAIL_FAST",
                reason="SIMULATION_INVOCATION_BOUND",
            ) | {"status": RunStatus.BLOCKED.value}
        return None

    def _check_screening_semantics(self) -> GraphState | None:
        """Reject candidates failing the pre-simulation semantic gate."""
        self.intent_map = _field_intent_map_for_state(self.current)
        self.semantic_errors = _simulation_semantic_errors(self.current)
        if self.semantic_errors:
            self.output = _with_event(
                self.current,
                "screening_simulate",
                "SEMANTIC_VALIDATION_FAILED",
                errors=self.semantic_errors,
            )
            self.output["candidate"] = self.active_candidate.model_copy(
                update={"status": CandidateStatus.REJECTED_PREFLIGHT}
            ).model_dump(mode="json")
            self.output["candidate_batch"] = []
            self.output["status"] = self.current.status.value
            self.output["errors"] = bound_errors(
                [*self.current.errors, *self.semantic_errors]
            )
            self.output["field_intent_map"] = (
                self.intent_map.model_dump(mode="json")
                if self.intent_map is not None
                else None
            )
            return self.output
        return None

    def _build_screening_request(self) -> None:
        """Build the screening simulation request with reduced settings."""
        self.screening_settings = dict(SCREENING_SIMULATION_SETTINGS)
        if self.current.simulation_settings:
            if "region" in self.current.simulation_settings:
                self.screening_settings["region"] = self.current.simulation_settings[
                    "region"
                ]
            if "instrumentType" in self.current.simulation_settings:
                self.screening_settings["instrumentType"] = (
                    self.current.simulation_settings["instrumentType"]
                )

        self.clean_expr, self.clean_settings = (
            self.active_candidate.expression,
            dict(self.screening_settings),
        )

        self.request = SimulationRequest(
            operation_key=_simulation_operation_key(
                self.current.run_id,
                f"{self.current.iteration_id}-screen",
                self.active_candidate.candidate_id,
            ),
            candidate_id=self.active_candidate.candidate_id,
            expression=self.clean_expr,
            settings=self.clean_settings,
        )

    def _record_screening_timeout(self, exc: Any) -> GraphState:
        """Record an unknown external result after a browser timeout."""
        self.operation = ExternalOperation(
            operation_key=exc.operation_key,
            operation_type="SIMULATE",
            status=ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
            request_hash=_simulation_request_hash(self.request),
        )
        self.output = _with_event(
            self.current,
            "screening_simulate",
            "EXTERNAL_RESULT_UNKNOWN",
            reason="BROWSER_TIMEOUT",
        )
        self.output.update(
            {
                "screening_simulation": {
                    "operation_key": exc.operation_key,
                    "candidate_id": self.active_candidate.candidate_id,
                    "status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    "execution_mode": ExecutionMode.UNKNOWN_EXTERNAL_RESULT.value,
                    "error_code": "BROWSER_TIMEOUT",
                },
                "last_external_operation": self.operation.model_dump(mode="json"),
                "graph_status": RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
                "simulation_status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT.value,
                "extraction_status": "UNKNOWN",
                "evaluation_status": "SKIPPED",
                "failure_context": make_failure_context(
                    self.current, "BROWSER_TIMEOUT"
                ).model_dump(mode="json"),
                "status": RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
            }
        )
        return self.output

    def _finish_screening_output(self) -> GraphState:
        """Build the completed screening output and track the excluded expression."""
        self.output = _with_event(
            self.current,
            "screening_simulate",
            "SCREENING_SIMULATION_COMPLETED",
            status=self.result.status.value,
        )
        self.output.update(
            {
                "screening_simulation": self.result.model_dump(mode="json"),
                "simulation_count": self.current.simulation_count + 1,
                "status": (
                    RunStatus.RUNNING.value
                    if self.result.status
                    in (
                        ExternalOperationStatus.SUCCEEDED,
                        ExternalOperationStatus.FAILED,
                    )
                    else RunStatus.FAILED.value
                ),
            }
        )
        self.curr_excluded = list(self.current.excluded_expressions or [])
        if (
            self.active_candidate.expression
            and self.active_candidate.expression not in self.curr_excluded
        ):
            self.curr_excluded.append(self.active_candidate.expression)
        self.output["excluded_expressions"] = self.curr_excluded[:50]
        if self.intent_map is not None:
            self.output["field_intent_map"] = self.intent_map.model_dump(mode="json")
        return self.output


def _screening_simulate(
    browser: BrowserAdapter,
) -> Callable[[GraphState], GraphState]:
    """Stage 1: Fast, cheap screening simulation on short window and smaller universe."""

    def node(state: GraphState) -> GraphState:
        return _ScreeningSimulateStage(browser).run(state)

    return node


class _BrowserSimulateStage(_BrowserSimulateStageAssembly):
    """Phase state for one `node` pass of `_browser_simulate` (method-object form)."""

    def run(self, state: GraphState) -> GraphState:
        self.state = state
        self.current = GraphStateModel.from_state(self.state)
        for guard in (
            self._check_simulation_budget,
            self._check_activity_preflight,
            self._check_allocation_contract,
            self._check_semantic_contract,
            self._check_duration_budget,
        ):
            early = guard()
            if early is not None:
                return early

        early = self._build_simulation_requests()
        if early is not None:
            return early

        try:
            batch_results = (
                self.browser.simulate_batch(self.requests)
                if hasattr(self.browser, "simulate_batch")
                else None
            )
            self.sim_results: list[SimulationResult] = batch_results or [
                self.browser.simulate(req) for req in self.requests
            ]
        except BrowserOperationTimeoutError as exc:
            if len(self.requests) > 1:
                early = self._simulate_individually(exc)
                if early is not None:
                    return early
            else:
                return self._record_unknown_result(exc)
        except QuotaExceededError:
            self.output = _with_event(
                self.current,
                "browser_simulate",
                "SIMULATION_RATE_LIMITED",
                reason="DAILY_QUOTA_EXHAUSTED",
            )
            self.output["status"] = RunStatus.RATE_LIMITED.value
            return self.output
        except EmergencyStopError:
            self.output = _with_event(
                self.current,
                "browser_simulate",
                "SIMULATION_BLOCKED",
                reason="EMERGENCY_STOP",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            return self.output
        except RunPausedError:
            self.output = _with_event(
                self.current,
                "browser_simulate",
                "SIMULATION_PAUSED",
            )
            self.output["simulation"] = cast(Any, None)
            self.output["simulation_batch"] = []
            self.output["status"] = RunStatus.PAUSED.value
            self.output["graph_status"] = RunStatus.PAUSED.value
            return self.output
        except BrowserAuthenticationRequiredError:
            self.output = _with_event(
                self.current,
                "browser_simulate",
                "SIMULATION_AUTH_REQUIRED",
            )
            self.output["status"] = RunStatus.AUTH_REQUIRED.value
            return self.output
        except BrowserContractError:
            self.output = _with_event(
                self.current,
                "browser_simulate",
                "SIMULATION_BLOCKED",
                reason="BROWSER_CONTRACT",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            return self.output

        early = self._assess_simulation_results()
        if early is not None:
            return early

        self._select_primary_simulation()

        self._update_simulated_candidates()

        early = self._build_simulation_operation()
        if early is not None:
            return early
        self._assemble_simulation_output()
        return self._finish_simulation_output()


def _browser_simulate(
    browser: BrowserAdapter,
) -> Callable[[GraphState], GraphState]:
    failure_controller = FailureController()

    def node(state: GraphState) -> GraphState:
        return _BrowserSimulateStage(browser, failure_controller).run(state)

    return node
