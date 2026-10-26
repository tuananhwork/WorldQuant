"""Simulation nodes (screening and browser execution)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, cast

from brain_research.application.ast_validator import StrictAstPreflightValidator
from brain_research.application.contracts import (
    BrowserAdapter,
    BrowserAuthenticationRequiredError,
    BrowserContractError,
    BrowserOperationTimeoutError,
)
from brain_research.application.orchestration_guards import (
    ActivityPreflight,
    FailureController,
)
from brain_research.application.pipeline_contracts import (
    ExpressionFeasibilityGate,
)
from brain_research.domain.alpha import (
    default_catalog,
    resolve_active_catalog,
)
from brain_research.domain.manager import ResearchBudget
from brain_research.domain.models import (
    DEFAULT_SIMULATION_SETTINGS,
    SCREENING_SIMULATION_SETTINGS,
    AlphaCandidate,
    CandidateStatus,
    ExecutionMode,
    ExternalOperation,
    ExternalOperationStatus,
    RunStatus,
    SimulationRequest,
    SimulationResult,
)
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
from brain_research.graph.nodes.common import (
    _field_intent_map_for_state,
    _with_event,
)
from brain_research.graph.nodes.hypothesis_nodes import _allocation_contract_mismatches
from brain_research.graph.nodes.persistence_nodes import (
    _route_after_simulation as _route_after_simulation,  # canonical router; re-exported
)
from brain_research.graph.state import (
    GraphState,
    GraphStateModel,
    bound_errors,
    make_failure_context,
    pipeline_mode_for_run,
)
from brain_research.graph.workflow import (
    _run_budget_expired,
    _simulation_operation_key,
    _simulation_request_hash,
)
from brain_research.persistence.runtime import (
    EmergencyStopError,
    QuotaExceededError,
    RunPausedError,
)


def _relaxed_gate_admission(
    current: GraphStateModel, cat: Any, candidate: AlphaCandidate, gate: Any
) -> bool:
    """ADR-162: admit partially covered or mutated candidates whose fields are valid."""
    gate_admitted = False
    is_mutation_variant = bool(
        any(
            isinstance(tok, str)
            and (
                tok.startswith("opt-s")
                or tok.startswith("refine")
                or tok in ("mutate", "llm_refinement")
                or "refinement" in tok
            )
            for tok in (candidate.lineage or [])
        )
        or "refine" in candidate.candidate_id
        or "mut" in candidate.candidate_id
        or (
            current.parent_candidate is not None
            or str(current.research_decision)
            in ("MUTATE_CANDIDATE", "REFINE", "DEEP_REFINE")
        )
    )
    if not gate_admitted:
        used_f = gate.coverage.used_fields if gate.coverage else []
        has_invalid_fields = any(
            f not in getattr(cat, "field_map", {})
            for f in used_f
            if f
            and f.lower()
            not in {
                "open",
                "close",
                "high",
                "low",
                "volume",
                "vwap",
                "returns",
                "cap",
                "market_cap",
                "adv20",
                "subindustry",
                "industry",
                "sector",
            }
        )
        has_excluded_fields = any(f in current.excluded_field_names for f in used_f)
        if (
            not has_invalid_fields
            and not has_excluded_fields
            and gate.blocking_gate
            in {
                "REQUIRED_INTENT_COVERAGE",
                "FIELD_COVERAGE",
                None,
            }
        ):
            # ADR-162: Admit candidate if it is a mutation/refinement OR if it has valid AST
            # and covered at least one intent (or did not miss all intents)
            if (
                is_mutation_variant
                or any(
                    str(r).startswith("PARTIAL_INTENT_COVERED:") for r in gate.reasons
                )
                or any(
                    str(r).startswith("REQUIRED_INTENT_COVERAGE_RELAXED")
                    for r in gate.reasons
                )
                or "EXPRESSION_MISSING_ALL_INTENTS" not in gate.reasons
            ):
                gate_admitted = True
    return gate_admitted


def _simulation_semantic_errors(current: GraphStateModel) -> list[str]:
    """Re-check the semantic contract immediately before any simulation call using StrictAstPreflightValidator."""
    validator = StrictAstPreflightValidator(current.catalog or default_catalog())
    candidates: list[AlphaCandidate] = (
        list(current.candidate_batch)
        if current.candidate_batch
        else ([current.candidate] if current.candidate is not None else [])
    )
    if not candidates:
        return ["no candidate available for simulation"]
    errors: list[str] = []
    effective_mode = pipeline_mode_for_run(current.run_id, current.pipeline_v2_mode)
    intent_map = _field_intent_map_for_state(current)
    for candidate in candidates:
        is_valid, errs = validator.validate_expression(candidate.expression)
        if not is_valid:
            errors.extend(errs)
        if current.hypothesis_card is not None:
            cat = resolve_active_catalog(current.catalog)
            gate = ExpressionFeasibilityGate(cat, mode=effective_mode.value).check(
                current.hypothesis_card,
                candidate.expression,
                field_intent_map=intent_map,
                structured_hypothesis=current.current_hypothesis,
                packet=current.research_packet,
                prior_experiments=current.experiments,
                prior_fingerprints=[
                    experiment.candidate.fingerprint
                    for experiment in current.experiments
                ],
                settings=current.simulation_settings,
            )
            gate_admitted = gate.simulation_allowed or gate.passed
            if not gate_admitted:
                gate_admitted = _relaxed_gate_admission(current, cat, candidate, gate)

            if not gate_admitted:
                errors.extend(
                    [
                        f"EXPRESSION_GATE:{gate.blocking_gate or 'BLOCKED'}",
                        *gate.reasons,
                    ]
                )
    return errors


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


class _BrowserSimulateStage:
    """Phase state for one `node` pass of `_browser_simulate` (method-object form)."""

    def __init__(self, browser: Any, failure_controller: Any) -> None:
        self.browser = browser
        self.failure_controller = failure_controller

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

    def _check_duration_budget(self) -> GraphState | None:
        """Block the node when the run duration budget is exhausted."""
        if _run_budget_expired(self.current):
            output = _with_event(
                self.current,
                "browser_simulate",
                "BUDGET_EXCEEDED",
                budget="duration",
            )
            output["status"] = RunStatus.BLOCKED.value
            output["errors"] = bound_errors(
                [*self.current.errors, "run duration budget exceeded"]
            )
            return output
        return None

    def _check_simulation_budget(self) -> GraphState | None:
        """Block the node when the experiment budget is exhausted."""
        self.completed_simulations = max(
            self.current.simulation_count,
            self.current.research_budget.experiments_consumed
            if self.current.research_budget
            else 0,
        )
        self.configured_budget = (
            self.current.research_budget.max_total_experiments
            if self.current.research_budget
            else 1
        )
        self.remaining_budget = max(
            0, self.configured_budget - self.completed_simulations
        )
        if self.remaining_budget <= 0:
            return _with_event(
                self.current,
                "browser_simulate",
                "FAIL_FAST",
                reason="SIMULATION_INVOCATION_BOUND",
            ) | {"status": RunStatus.COMPLETED_WITHOUT_SUBMISSION.value}
        return None

    def _check_activity_preflight(self) -> GraphState | None:
        """Block the node when paused, stopped or out of quota."""
        self.preflight = ActivityPreflight().check(
            {
                "paused": self.current.status == RunStatus.PAUSED,
                "emergency_stop": self.current.status == RunStatus.BLOCKED
                and any("EMERGENCY" in error.upper() for error in self.current.errors),
                "quota": self.remaining_budget,
            }
        )
        if not self.preflight.allowed:
            self.output = _with_event(
                self.current,
                "browser_simulate",
                "ACTIVITY_PREFLIGHT_BLOCKED",
                blocked_gate=self.preflight.blocked_gate,
                next_action=self.preflight.next_action,
            )
            self.output["status"] = (
                RunStatus.PAUSED.value
                if self.preflight.blocked_gate == "PAUSED"
                else RunStatus.BLOCKED.value
            )
            self.output["errors"] = bound_errors(
                [*self.current.errors, *self.preflight.reasons]
            )
            return self.output
        return None

    def _check_allocation_contract(self) -> GraphState | None:
        """Block candidates that violate the allocation contract."""
        self.allocation_mismatches = _allocation_contract_mismatches(self.current)
        if self.allocation_mismatches:
            self.output = _with_event(
                self.current,
                "browser_simulate",
                "ALLOCATION_CONTRACT_BLOCKED",
                reasons=self.allocation_mismatches,
            )
            self.cand_dump = (
                self.current.candidate.model_copy(
                    update={"status": CandidateStatus.BLOCKED}
                ).model_dump(mode="json")
                if self.current.candidate
                else None
            )
            self.output.update(
                {
                    "status": RunStatus.BLOCKED.value,
                    "candidate": self.cand_dump,
                    "candidate_batch": [],
                    "errors": bound_errors(
                        [*self.current.errors, *self.allocation_mismatches]
                    ),
                }
            )
            return self.output
        return None

    def _check_semantic_contract(self) -> GraphState | None:
        """Block candidates failing the pre-simulation semantic gate."""
        self.intent_map = _field_intent_map_for_state(self.current)
        self.semantic_errors = _simulation_semantic_errors(self.current)
        if self.semantic_errors:
            self.output = _with_event(
                self.current,
                "browser_simulate",
                "SEMANTIC_VALIDATION_FAILED",
                errors=self.semantic_errors,
            )
            self.cand_dump = (
                self.current.candidate.model_copy(
                    update={"status": CandidateStatus.REJECTED_PREFLIGHT}
                ).model_dump(mode="json")
                if self.current.candidate
                else None
            )
            self.output["candidate"] = self.cand_dump
            self.output["candidate_batch"] = []
            self.output["simulation"] = cast(Any, None)
            self.output["simulation_batch"] = []
            self.output["simulation_status"] = "FAILED"
            self.output["graph_status"] = RunStatus.FAILED.value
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

    def _build_simulation_requests(self) -> GraphState | None:
        """Build simulation requests for the candidates within budget."""
        self.candidates_to_simulate: list[AlphaCandidate] = (
            list(self.current.candidate_batch)
            if self.current.candidate_batch
            else (
                [self.current.candidate] if self.current.candidate is not None else []
            )
        )
        if not self.candidates_to_simulate:
            self.output = _with_event(
                self.current,
                "browser_simulate",
                "SIMULATION_BLOCKED",
                reason="MISSING_CANDIDATE",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            return self.output
        self.candidates_to_simulate = self.candidates_to_simulate[
            : self.remaining_budget
        ]
        self.sim_settings = self.current.simulation_settings or dict(
            DEFAULT_SIMULATION_SETTINGS
        )
        self.requests: list[SimulationRequest] = []
        for self.cand in self.candidates_to_simulate:
            self.clean_expr, self.clean_settings = (
                self.cand.expression,
                dict(self.sim_settings),
            )
            self.requests.append(
                SimulationRequest(
                    operation_key=_simulation_operation_key(
                        self.current.run_id,
                        self.current.iteration_id,
                        self.cand.candidate_id,
                    ),
                    candidate_id=self.cand.candidate_id,
                    expression=self.clean_expr,
                    settings=self.clean_settings,
                )
            )
        return None

    def _simulate_individually(self, exc: Any) -> GraphState | None:
        """Retry a failed batch request by request."""
        self.sim_results = []
        for req in self.requests:
            try:
                self.single_res = self.browser.simulate(req)
                self.sim_results.append(self.single_res)
            except BrowserOperationTimeoutError:
                self.sim_results.append(
                    SimulationResult(
                        operation_key=req.operation_key,
                        candidate_id=req.candidate_id,
                        status=ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
                        execution_mode=ExecutionMode.UNKNOWN_EXTERNAL_RESULT,
                        error_code="BROWSER_TIMEOUT",
                    )
                )
        if not any(
            r.status == ExternalOperationStatus.SUCCEEDED for r in self.sim_results
        ):
            self.operation = ExternalOperation(
                operation_key=exc.operation_key,
                operation_type="SIMULATE",
                status=ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
                request_hash=_simulation_request_hash(self.requests[0]),
            )
            self.output = _with_event(
                self.current,
                "browser_simulate",
                "EXTERNAL_RESULT_UNKNOWN",
                reason="BROWSER_TIMEOUT",
            )
            self.output.update(
                {
                    "simulation": {
                        "operation_key": exc.operation_key,
                        "candidate_id": (
                            self.current.candidate.candidate_id
                            if self.current.candidate
                            else self.candidates_to_simulate[0].candidate_id
                        ),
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
        return None

    def _record_unknown_result(self, exc: Any) -> GraphState:
        """Record an unknown external result and block the run."""
        self.operation = ExternalOperation(
            operation_key=exc.operation_key,
            operation_type="SIMULATE",
            status=ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
            request_hash=_simulation_request_hash(self.requests[0]),
        )
        self.output = _with_event(
            self.current,
            "browser_simulate",
            "EXTERNAL_RESULT_UNKNOWN",
            reason="BROWSER_TIMEOUT",
        )
        self.output.update(
            {
                "simulation": {
                    "operation_key": exc.operation_key,
                    "candidate_id": (
                        self.current.candidate.candidate_id
                        if self.current.candidate
                        else self.candidates_to_simulate[0].candidate_id
                    ),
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

    def _assess_simulation_results(self) -> GraphState | None:
        """Detect fail-fast and transient failures in the results."""
        self.fail_fast_observation = None
        self.is_transient_infra_error = (
            self.sim_results
            and all(
                result.status == ExternalOperationStatus.FAILED
                for result in self.sim_results
            )
            and any(
                "RATE_LIMITED" in str(r.error_code or "").upper()
                or "429" in str(r.error_code or "")
                or "503" in str(r.error_code or "")
                or "302" in str(r.error_code or "")
                or "TIMEOUT" in str(r.error_code or "").upper()
                or "CONNECTION" in str(r.error_code or "").upper()
                or "PROVIDER_UNAVAILABLE" in str(r.error_code or "").upper()
                or "SERVICE_UNAVAILABLE" in str(r.error_code or "").upper()
                for r in self.sim_results
            )
        )

        if self.sim_results and all(
            result.status == ExternalOperationStatus.FAILED
            for result in self.sim_results
        ):
            if not self.is_transient_infra_error:
                self.observation = self.failure_controller.observe("SIMULATION_FAILED")
                if self.observation.fail_fast:
                    # Preserve the external result below. Returning here used to
                    # discard simulation/error details and made telemetry report
                    # null metrics for the candidate that triggered fail-fast.
                    self.fail_fast_observation = self.observation
        if not self.sim_results:
            self.output = _with_event(
                self.current,
                "browser_simulate",
                "SIMULATION_BLOCKED",
                reason="EMPTY_SIMULATION_RESULTS",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            return self.output
        return None

    def _select_primary_simulation(self) -> None:
        """Pick the primary simulation, inverting when policy allows."""
        self.succeeded_sims = [
            r for r in self.sim_results if r.status == ExternalOperationStatus.SUCCEEDED
        ]
        if self.succeeded_sims:
            self.positive_sims = [
                r
                for r in self.succeeded_sims
                if float(r.metrics.get("sharpe", 0.0) or 0.0) >= 0.0
            ]
            if self.positive_sims:
                self.primary_sim = max(
                    self.positive_sims,
                    key=lambda r: float(r.metrics.get("sharpe", 0.0) or 0.0),
                )
            else:
                self.inversion_limits = resolve_policy_thresholds(
                    self.current.evaluation_policy
                )
                self.invertible_sims = [
                    r
                    for r in self.succeeded_sims
                    if float(r.metrics.get("sharpe", 0.0) or 0.0)
                    <= self.inversion_limits.inversion_max_sharpe
                    and float(r.metrics.get("longCount", 0.0) or 0.0) >= 300
                    and float(r.metrics.get("shortCount", 0.0) or 0.0) >= 300
                    and 0.0
                    < float(r.metrics.get("turnover", 1.0) or 1.0)
                    <= self.inversion_limits.max_turnover
                ]
                if self.invertible_sims:
                    self.primary_sim = min(
                        self.invertible_sims,
                        key=lambda r: float(r.metrics.get("sharpe", 0.0) or 0.0),
                    )
                else:
                    self.primary_sim = max(
                        self.succeeded_sims,
                        key=lambda r: float(r.metrics.get("sharpe", 0.0) or 0.0),
                    )
        else:
            self.primary_sim = self.sim_results[0]

    def _update_simulated_candidates(self) -> None:
        """Update candidate statuses from their simulation results."""
        self.updated_cands: list[AlphaCandidate] = []
        for self.cand in self.candidates_to_simulate:
            self.sim_match = next(
                (
                    r
                    for r in self.sim_results
                    if r.candidate_id == self.cand.candidate_id
                ),
                None,
            )
            if (
                self.sim_match
                and self.sim_match.status == ExternalOperationStatus.FAILED
            ):
                self.updated_cands.append(
                    self.cand.model_copy(
                        update={"status": CandidateStatus.REJECTED_EARLY}
                    )
                )
            elif (
                self.sim_match
                and self.sim_match.status == ExternalOperationStatus.SUCCEEDED
            ):
                self.updated_cands.append(
                    self.cand.model_copy(update={"status": CandidateStatus.SIMULATED})
                )
            else:
                self.updated_cands.append(self.cand)

        self.primary_cand: AlphaCandidate = next(
            (
                c
                for c in self.updated_cands
                if c.candidate_id == self.primary_sim.candidate_id
            ),
            self.updated_cands[0]
            if self.updated_cands
            else self.candidates_to_simulate[0],
        )
        self.primary_req = next(
            (
                r
                for r in self.requests
                if r.candidate_id == self.primary_sim.candidate_id
            ),
            self.requests[0],
        )

    def _build_simulation_operation(self) -> GraphState | None:
        """Build the external operation record and base output."""
        if (
            self.primary_sim.operation_key != self.primary_req.operation_key
            or self.primary_sim.candidate_id != self.primary_req.candidate_id
        ):
            self.output = _with_event(
                self.current,
                "browser_simulate",
                "SIMULATION_BLOCKED",
                reason="RESULT_IDENTITY_MISMATCH",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            return self.output

        self.operation = ExternalOperation(
            operation_key=self.primary_sim.operation_key,
            operation_type="SIMULATE",
            status=self.primary_sim.status,
            request_hash=_simulation_request_hash(self.primary_req),
            external_id=self.primary_sim.external_id,
            evidence_refs=self.primary_sim.evidence_refs,
            completed_at=self.primary_sim.observed_at,
        )
        self.event_type = (
            "FAIL_FAST"
            if self.fail_fast_observation is not None
            else "EXTERNAL_RESULT_RECONCILED"
        )
        self.event_payload: dict[str, Any] = {
            "status": self.primary_sim.status.value,
            "batch_count": len(self.sim_results),
            "succeeded_count": len(self.succeeded_sims),
        }
        if self.fail_fast_observation is not None:
            self.event_payload.update(
                {
                    "failure_class": self.fail_fast_observation.failure_class,
                    "count": self.fail_fast_observation.count,
                }
            )
        self.output = _with_event(
            self.current,
            "browser_simulate",
            self.event_type,
            **self.event_payload,
        )
        return None

    def _assemble_simulation_output(self) -> None:
        """Write the simulation results and budget into the output."""
        if self.current.research_budget:
            self.updated_budget: ResearchBudget | None = (
                self.current.research_budget.model_copy(
                    update={
                        "experiments_consumed": self.current.research_budget.experiments_consumed
                        + len(self.sim_results)
                    }
                )
            )
        else:
            self.updated_budget = None
        self.output.update(
            {
                "candidate": self.primary_cand.model_dump(mode="json"),
                "candidate_id": self.primary_cand.candidate_id,
                "candidate_batch": [
                    c.model_dump(mode="json") for c in self.updated_cands
                ]
                if self.current.candidate_batch
                else [],
                "simulation": self.primary_sim.model_dump(mode="json"),
                "simulation_batch": [
                    r.model_dump(mode="json") for r in self.sim_results
                ],
                "research_budget": self.updated_budget.model_dump(mode="json")
                if self.updated_budget is not None
                else (
                    self.current.research_budget.model_dump(mode="json")
                    if self.current.research_budget
                    else {}
                ),
                "simulation_count": self.current.simulation_count
                + len(self.sim_results),
                "last_external_operation": self.operation.model_dump(mode="json"),
                "graph_status": RunStatus.RATE_LIMITED.value
                if self.is_transient_infra_error
                else (
                    RunStatus.RUNNING.value
                    if self.primary_sim.status == ExternalOperationStatus.SUCCEEDED
                    else RunStatus.FAILED.value
                ),
                "simulation_status": self.primary_sim.status.value,
                "extraction_status": "COMPLETED"
                if self.primary_sim.status == ExternalOperationStatus.SUCCEEDED
                and (self.primary_sim.metrics or self.primary_sim.metric_sets)
                else "FAILED"
                if self.primary_sim.status == ExternalOperationStatus.FAILED
                else "UNKNOWN",
                "evaluation_status": "PENDING"
                if self.primary_sim.status == ExternalOperationStatus.SUCCEEDED
                else "SKIPPED",
                "status": RunStatus.RATE_LIMITED.value
                if self.is_transient_infra_error
                else RunStatus.RUNNING.value,
            }
        )

    def _finish_simulation_output(self) -> GraphState:
        """Update the queue and excluded expressions on the output."""
        self.simulated_ids = {c.candidate_id for c in self.candidates_to_simulate}
        self.remaining_queue: list[dict[str, Any]] = [
            c.model_dump(mode="json")
            if hasattr(c, "model_dump")
            else cast(dict[str, Any], c)
            for c in self.current.candidate_queue
            if (
                getattr(c, "candidate_id", None)
                or (c.get("candidate_id") if isinstance(c, dict) else None)
            )
            not in self.simulated_ids
        ]
        self.output["candidate_queue"] = self.remaining_queue
        self.output["next_candidate_queued"] = bool(self.remaining_queue)

        self.curr_excluded = list(self.current.excluded_expressions or [])
        for self.cand_item in self.candidates_to_simulate:
            if (
                self.cand_item.expression
                and self.cand_item.expression not in self.curr_excluded
            ):
                self.curr_excluded.append(self.cand_item.expression)
        self.output["excluded_expressions"] = self.curr_excluded[:50]
        if self.intent_map is not None:
            self.output["field_intent_map"] = self.intent_map.model_dump(mode="json")
        if self.primary_sim.status == ExternalOperationStatus.FAILED:
            self.output["failure_context"] = (
                self.primary_sim.failure_context
                or make_failure_context(
                    self.current, self.primary_sim.error_code or "SIMULATION_FAILED"
                )
            ).model_dump(mode="json")
        if self.fail_fast_observation is not None:
            self.output["graph_status"] = RunStatus.BLOCKED.value
            self.output["status"] = RunStatus.BLOCKED.value
            self.output["errors"] = bound_errors(
                [*self.current.errors, "SIMULATION_FAILED_FAIL_FAST"]
            )
        return self.output


def _browser_simulate(
    browser: BrowserAdapter,
) -> Callable[[GraphState], GraphState]:
    failure_controller = FailureController()

    def node(state: GraphState) -> GraphState:
        return _BrowserSimulateStage(browser, failure_controller).run(state)

    return node
