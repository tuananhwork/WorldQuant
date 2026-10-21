"""Simulation nodes (screening and browser execution)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal, cast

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
from brain_research.graph.nodes.common import (
    _field_intent_map_for_state,
    _with_event,
)
from brain_research.graph.nodes.hypothesis_nodes import _allocation_contract_mismatches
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
                has_excluded_fields = any(
                    f in current.excluded_field_names for f in used_f
                )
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
                            str(r).startswith("PARTIAL_INTENT_COVERED:")
                            for r in gate.reasons
                        )
                        or any(
                            str(r).startswith("REQUIRED_INTENT_COVERAGE_RELAXED")
                            for r in gate.reasons
                        )
                        or "EXPRESSION_MISSING_ALL_INTENTS" not in gate.reasons
                    ):
                        gate_admitted = True

            if not gate_admitted:
                errors.extend(
                    [
                        f"EXPRESSION_GATE:{gate.blocking_gate or 'BLOCKED'}",
                        *gate.reasons,
                    ]
                )
    return errors


def _screening_simulate(
    browser: BrowserAdapter,
) -> Callable[[GraphState], GraphState]:
    """Stage 1: Fast, cheap screening simulation on short window and smaller universe."""

    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        if current.candidate is None:
            output = _with_event(
                current,
                "screening_simulate",
                "SIMULATION_BLOCKED",
                reason="MISSING_CANDIDATE",
            )
            output["status"] = RunStatus.BLOCKED.value
            return output
        active_candidate = current.candidate
        configured_budget = (
            current.research_budget.max_total_experiments
            if current.research_budget
            else 1
        )
        if current.simulation_count >= configured_budget:
            return _with_event(
                current,
                "screening_simulate",
                "FAIL_FAST",
                reason="SIMULATION_INVOCATION_BOUND",
            ) | {"status": RunStatus.BLOCKED.value}
        intent_map = _field_intent_map_for_state(current)
        semantic_errors = _simulation_semantic_errors(current)
        if semantic_errors:
            output = _with_event(
                current,
                "screening_simulate",
                "SEMANTIC_VALIDATION_FAILED",
                errors=semantic_errors,
            )
            output["candidate"] = active_candidate.model_copy(
                update={"status": CandidateStatus.REJECTED_PREFLIGHT}
            ).model_dump(mode="json")
            output["candidate_batch"] = []
            output["status"] = current.status.value
            output["errors"] = bound_errors([*current.errors, *semantic_errors])
            output["field_intent_map"] = (
                intent_map.model_dump(mode="json") if intent_map is not None else None
            )
            return output
        if _run_budget_expired(current):
            output = _with_event(
                current,
                "screening_simulate",
                "BUDGET_EXCEEDED",
                budget="duration",
            )
            output["status"] = RunStatus.BLOCKED.value
            output["errors"] = bound_errors(
                [*current.errors, "run duration budget exceeded"]
            )
            return output

        screening_settings = dict(SCREENING_SIMULATION_SETTINGS)
        if current.simulation_settings:
            if "region" in current.simulation_settings:
                screening_settings["region"] = current.simulation_settings["region"]
            if "instrumentType" in current.simulation_settings:
                screening_settings["instrumentType"] = current.simulation_settings[
                    "instrumentType"
                ]

        clean_expr, clean_settings = (
            active_candidate.expression,
            dict(screening_settings),
        )

        request = SimulationRequest(
            operation_key=_simulation_operation_key(
                current.run_id,
                f"{current.iteration_id}-screen",
                active_candidate.candidate_id,
            ),
            candidate_id=active_candidate.candidate_id,
            expression=clean_expr,
            settings=clean_settings,
        )

        try:
            result = browser.simulate(request)
        except BrowserOperationTimeoutError as exc:
            operation = ExternalOperation(
                operation_key=exc.operation_key,
                operation_type="SIMULATE",
                status=ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
                request_hash=_simulation_request_hash(request),
            )
            output = _with_event(
                current,
                "screening_simulate",
                "EXTERNAL_RESULT_UNKNOWN",
                reason="BROWSER_TIMEOUT",
            )
            output.update(
                {
                    "screening_simulation": {
                        "operation_key": exc.operation_key,
                        "candidate_id": active_candidate.candidate_id,
                        "status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT.value,
                        "execution_mode": ExecutionMode.UNKNOWN_EXTERNAL_RESULT.value,
                        "error_code": "BROWSER_TIMEOUT",
                    },
                    "last_external_operation": operation.model_dump(mode="json"),
                    "graph_status": RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    "simulation_status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    "extraction_status": "UNKNOWN",
                    "evaluation_status": "SKIPPED",
                    "failure_context": make_failure_context(
                        current, "BROWSER_TIMEOUT"
                    ).model_dump(mode="json"),
                    "status": RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
                }
            )
            return output
        except QuotaExceededError:
            output = _with_event(
                current,
                "screening_simulate",
                "SIMULATION_RATE_LIMITED",
                reason="DAILY_QUOTA_EXHAUSTED",
            )
            output["status"] = RunStatus.RATE_LIMITED.value
            return output
        except EmergencyStopError:
            output = _with_event(
                current,
                "screening_simulate",
                "SIMULATION_BLOCKED",
                reason="EMERGENCY_STOP",
            )
            output["status"] = RunStatus.BLOCKED.value
            return output
        except RunPausedError:
            output = _with_event(
                current,
                "screening_simulate",
                "SIMULATION_PAUSED",
            )
            output["simulation"] = cast(Any, None)
            output["simulation_batch"] = []
            output["status"] = RunStatus.PAUSED.value
            output["graph_status"] = RunStatus.PAUSED.value
            return output
        except BrowserAuthenticationRequiredError:
            output = _with_event(
                current,
                "screening_simulate",
                "SIMULATION_AUTH_REQUIRED",
            )
            output["status"] = RunStatus.AUTH_REQUIRED.value
            return output
        except BrowserContractError:
            output = _with_event(
                current,
                "screening_simulate",
                "SIMULATION_BLOCKED",
                reason="BROWSER_CONTRACT",
            )
            output["status"] = RunStatus.BLOCKED.value
            return output

        output = _with_event(
            current,
            "screening_simulate",
            "SCREENING_SIMULATION_COMPLETED",
            status=result.status.value,
        )
        output.update(
            {
                "screening_simulation": result.model_dump(mode="json"),
                "simulation_count": current.simulation_count + 1,
                "status": (
                    RunStatus.RUNNING.value
                    if result.status
                    in (
                        ExternalOperationStatus.SUCCEEDED,
                        ExternalOperationStatus.FAILED,
                    )
                    else RunStatus.FAILED.value
                ),
            }
        )
        curr_excluded = list(current.excluded_expressions or [])
        if (
            active_candidate.expression
            and active_candidate.expression not in curr_excluded
        ):
            curr_excluded.append(active_candidate.expression)
        output["excluded_expressions"] = curr_excluded[:50]
        if intent_map is not None:
            output["field_intent_map"] = intent_map.model_dump(mode="json")
        return output

    return node


def _browser_simulate(
    browser: BrowserAdapter,
) -> Callable[[GraphState], GraphState]:
    failure_controller = FailureController()

    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        completed_simulations = max(
            current.simulation_count,
            current.research_budget.experiments_consumed
            if current.research_budget
            else 0,
        )
        configured_budget = (
            current.research_budget.max_total_experiments
            if current.research_budget
            else 1
        )
        remaining_budget = max(0, configured_budget - completed_simulations)
        if remaining_budget <= 0:
            return _with_event(
                current,
                "browser_simulate",
                "FAIL_FAST",
                reason="SIMULATION_INVOCATION_BOUND",
            ) | {"status": RunStatus.COMPLETED_WITHOUT_SUBMISSION.value}
        preflight = ActivityPreflight().check(
            {
                "paused": current.status == RunStatus.PAUSED,
                "emergency_stop": current.status == RunStatus.BLOCKED
                and any("EMERGENCY" in error.upper() for error in current.errors),
                "quota": remaining_budget,
            }
        )
        if not preflight.allowed:
            output = _with_event(
                current,
                "browser_simulate",
                "ACTIVITY_PREFLIGHT_BLOCKED",
                blocked_gate=preflight.blocked_gate,
                next_action=preflight.next_action,
            )
            output["status"] = (
                RunStatus.PAUSED.value
                if preflight.blocked_gate == "PAUSED"
                else RunStatus.BLOCKED.value
            )
            output["errors"] = bound_errors([*current.errors, *preflight.reasons])
            return output
        allocation_mismatches = _allocation_contract_mismatches(current)
        if allocation_mismatches:
            output = _with_event(
                current,
                "browser_simulate",
                "ALLOCATION_CONTRACT_BLOCKED",
                reasons=allocation_mismatches,
            )
            cand_dump = (
                current.candidate.model_copy(
                    update={"status": CandidateStatus.BLOCKED}
                ).model_dump(mode="json")
                if current.candidate
                else None
            )
            output.update(
                {
                    "status": RunStatus.BLOCKED.value,
                    "candidate": cand_dump,
                    "candidate_batch": [],
                    "errors": bound_errors([*current.errors, *allocation_mismatches]),
                }
            )
            return output
        intent_map = _field_intent_map_for_state(current)
        semantic_errors = _simulation_semantic_errors(current)
        if semantic_errors:
            output = _with_event(
                current,
                "browser_simulate",
                "SEMANTIC_VALIDATION_FAILED",
                errors=semantic_errors,
            )
            cand_dump = (
                current.candidate.model_copy(
                    update={"status": CandidateStatus.REJECTED_PREFLIGHT}
                ).model_dump(mode="json")
                if current.candidate
                else None
            )
            output["candidate"] = cand_dump
            output["candidate_batch"] = []
            output["simulation"] = cast(Any, None)
            output["simulation_batch"] = []
            output["simulation_status"] = "FAILED"
            output["graph_status"] = RunStatus.FAILED.value
            output["status"] = current.status.value
            output["errors"] = bound_errors([*current.errors, *semantic_errors])
            output["field_intent_map"] = (
                intent_map.model_dump(mode="json") if intent_map is not None else None
            )
            return output
        if _run_budget_expired(current):
            output = _with_event(
                current,
                "browser_simulate",
                "BUDGET_EXCEEDED",
                budget="duration",
            )
            output["status"] = RunStatus.BLOCKED.value
            output["errors"] = bound_errors(
                [*current.errors, "run duration budget exceeded"]
            )
            return output

        candidates_to_simulate: list[AlphaCandidate] = (
            list(current.candidate_batch)
            if current.candidate_batch
            else ([current.candidate] if current.candidate is not None else [])
        )
        if not candidates_to_simulate:
            output = _with_event(
                current,
                "browser_simulate",
                "SIMULATION_BLOCKED",
                reason="MISSING_CANDIDATE",
            )
            output["status"] = RunStatus.BLOCKED.value
            return output
        candidates_to_simulate = candidates_to_simulate[:remaining_budget]
        sim_settings = current.simulation_settings or dict(DEFAULT_SIMULATION_SETTINGS)
        requests: list[SimulationRequest] = []
        for cand in candidates_to_simulate:
            clean_expr, clean_settings = cand.expression, dict(sim_settings)
            requests.append(
                SimulationRequest(
                    operation_key=_simulation_operation_key(
                        current.run_id,
                        current.iteration_id,
                        cand.candidate_id,
                    ),
                    candidate_id=cand.candidate_id,
                    expression=clean_expr,
                    settings=clean_settings,
                )
            )

        try:
            sim_results = (
                browser.simulate_batch(requests)
                if hasattr(browser, "simulate_batch")
                else None
            )
            if not sim_results:
                sim_results = [browser.simulate(req) for req in requests]
        except BrowserOperationTimeoutError as exc:
            if len(requests) > 1:
                sim_results = []
                for req in requests:
                    try:
                        single_res = browser.simulate(req)
                        sim_results.append(single_res)
                    except BrowserOperationTimeoutError:
                        sim_results.append(
                            SimulationResult(
                                operation_key=req.operation_key,
                                candidate_id=req.candidate_id,
                                status=ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
                                execution_mode=ExecutionMode.UNKNOWN_EXTERNAL_RESULT,
                                error_code="BROWSER_TIMEOUT",
                            )
                        )
                if not any(
                    r.status == ExternalOperationStatus.SUCCEEDED for r in sim_results
                ):
                    operation = ExternalOperation(
                        operation_key=exc.operation_key,
                        operation_type="SIMULATE",
                        status=ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
                        request_hash=_simulation_request_hash(requests[0]),
                    )
                    output = _with_event(
                        current,
                        "browser_simulate",
                        "EXTERNAL_RESULT_UNKNOWN",
                        reason="BROWSER_TIMEOUT",
                    )
                    output.update(
                        {
                            "simulation": {
                                "operation_key": exc.operation_key,
                                "candidate_id": (
                                    current.candidate.candidate_id
                                    if current.candidate
                                    else candidates_to_simulate[0].candidate_id
                                ),
                                "status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT.value,
                                "execution_mode": ExecutionMode.UNKNOWN_EXTERNAL_RESULT.value,
                                "error_code": "BROWSER_TIMEOUT",
                            },
                            "last_external_operation": operation.model_dump(
                                mode="json"
                            ),
                            "graph_status": RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
                            "simulation_status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT.value,
                            "extraction_status": "UNKNOWN",
                            "evaluation_status": "SKIPPED",
                            "failure_context": make_failure_context(
                                current, "BROWSER_TIMEOUT"
                            ).model_dump(mode="json"),
                            "status": RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
                        }
                    )
                    return output
            else:
                operation = ExternalOperation(
                    operation_key=exc.operation_key,
                    operation_type="SIMULATE",
                    status=ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
                    request_hash=_simulation_request_hash(requests[0]),
                )
                output = _with_event(
                    current,
                    "browser_simulate",
                    "EXTERNAL_RESULT_UNKNOWN",
                    reason="BROWSER_TIMEOUT",
                )
                output.update(
                    {
                        "simulation": {
                            "operation_key": exc.operation_key,
                            "candidate_id": (
                                current.candidate.candidate_id
                                if current.candidate
                                else candidates_to_simulate[0].candidate_id
                            ),
                            "status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT.value,
                            "execution_mode": ExecutionMode.UNKNOWN_EXTERNAL_RESULT.value,
                            "error_code": "BROWSER_TIMEOUT",
                        },
                        "last_external_operation": operation.model_dump(mode="json"),
                        "graph_status": RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
                        "simulation_status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT.value,
                        "extraction_status": "UNKNOWN",
                        "evaluation_status": "SKIPPED",
                        "failure_context": make_failure_context(
                            current, "BROWSER_TIMEOUT"
                        ).model_dump(mode="json"),
                        "status": RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    }
                )
                return output
        except QuotaExceededError:
            output = _with_event(
                current,
                "browser_simulate",
                "SIMULATION_RATE_LIMITED",
                reason="DAILY_QUOTA_EXHAUSTED",
            )
            output["status"] = RunStatus.RATE_LIMITED.value
            return output
        except EmergencyStopError:
            output = _with_event(
                current,
                "browser_simulate",
                "SIMULATION_BLOCKED",
                reason="EMERGENCY_STOP",
            )
            output["status"] = RunStatus.BLOCKED.value
            return output
        except RunPausedError:
            output = _with_event(
                current,
                "browser_simulate",
                "SIMULATION_PAUSED",
            )
            output["simulation"] = cast(Any, None)
            output["simulation_batch"] = []
            output["status"] = RunStatus.PAUSED.value
            output["graph_status"] = RunStatus.PAUSED.value
            return output
        except BrowserAuthenticationRequiredError:
            output = _with_event(
                current,
                "browser_simulate",
                "SIMULATION_AUTH_REQUIRED",
            )
            output["status"] = RunStatus.AUTH_REQUIRED.value
            return output
        except BrowserContractError:
            output = _with_event(
                current,
                "browser_simulate",
                "SIMULATION_BLOCKED",
                reason="BROWSER_CONTRACT",
            )
            output["status"] = RunStatus.BLOCKED.value
            return output

        fail_fast_observation = None
        is_transient_infra_error = (
            sim_results
            and all(
                result.status == ExternalOperationStatus.FAILED
                for result in sim_results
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
                for r in sim_results
            )
        )

        if sim_results and all(
            result.status == ExternalOperationStatus.FAILED for result in sim_results
        ):
            if not is_transient_infra_error:
                observation = failure_controller.observe("SIMULATION_FAILED")
                if observation.fail_fast:
                    # Preserve the external result below. Returning here used to
                    # discard simulation/error details and made telemetry report
                    # null metrics for the candidate that triggered fail-fast.
                    fail_fast_observation = observation
        if not sim_results:
            output = _with_event(
                current,
                "browser_simulate",
                "SIMULATION_BLOCKED",
                reason="EMPTY_SIMULATION_RESULTS",
            )
            output["status"] = RunStatus.BLOCKED.value
            return output

        succeeded_sims = [
            r for r in sim_results if r.status == ExternalOperationStatus.SUCCEEDED
        ]
        if succeeded_sims:
            positive_sims = [
                r
                for r in succeeded_sims
                if float(r.metrics.get("sharpe", 0.0) or 0.0) >= 0.0
            ]
            if positive_sims:
                primary_sim = max(
                    positive_sims,
                    key=lambda r: float(r.metrics.get("sharpe", 0.0) or 0.0),
                )
            else:
                invertible_sims = [
                    r
                    for r in succeeded_sims
                    if float(r.metrics.get("sharpe", 0.0) or 0.0) <= -0.75
                    and float(r.metrics.get("longCount", 0.0) or 0.0) >= 300
                    and float(r.metrics.get("shortCount", 0.0) or 0.0) >= 300
                    and 0.0 < float(r.metrics.get("turnover", 1.0) or 1.0) <= 0.70
                ]
                if invertible_sims:
                    primary_sim = min(
                        invertible_sims,
                        key=lambda r: float(r.metrics.get("sharpe", 0.0) or 0.0),
                    )
                else:
                    primary_sim = max(
                        succeeded_sims,
                        key=lambda r: float(r.metrics.get("sharpe", 0.0) or 0.0),
                    )
        else:
            primary_sim = sim_results[0]

        updated_cands: list[AlphaCandidate] = []
        for cand in candidates_to_simulate:
            sim_match = next(
                (r for r in sim_results if r.candidate_id == cand.candidate_id), None
            )
            if sim_match and sim_match.status == ExternalOperationStatus.FAILED:
                updated_cands.append(
                    cand.model_copy(update={"status": CandidateStatus.REJECTED_EARLY})
                )
            elif sim_match and sim_match.status == ExternalOperationStatus.SUCCEEDED:
                updated_cands.append(
                    cand.model_copy(update={"status": CandidateStatus.SIMULATED})
                )
            else:
                updated_cands.append(cand)

        primary_cand: AlphaCandidate = next(
            (c for c in updated_cands if c.candidate_id == primary_sim.candidate_id),
            updated_cands[0] if updated_cands else candidates_to_simulate[0],
        )
        primary_req = next(
            (r for r in requests if r.candidate_id == primary_sim.candidate_id),
            requests[0],
        )

        if (
            primary_sim.operation_key != primary_req.operation_key
            or primary_sim.candidate_id != primary_req.candidate_id
        ):
            output = _with_event(
                current,
                "browser_simulate",
                "SIMULATION_BLOCKED",
                reason="RESULT_IDENTITY_MISMATCH",
            )
            output["status"] = RunStatus.BLOCKED.value
            return output

        operation = ExternalOperation(
            operation_key=primary_sim.operation_key,
            operation_type="SIMULATE",
            status=primary_sim.status,
            request_hash=_simulation_request_hash(primary_req),
            external_id=primary_sim.external_id,
            evidence_refs=primary_sim.evidence_refs,
            completed_at=primary_sim.observed_at,
        )
        event_type = (
            "FAIL_FAST"
            if fail_fast_observation is not None
            else "EXTERNAL_RESULT_RECONCILED"
        )
        event_payload: dict[str, Any] = {
            "status": primary_sim.status.value,
            "batch_count": len(sim_results),
            "succeeded_count": len(succeeded_sims),
        }
        if fail_fast_observation is not None:
            event_payload.update(
                {
                    "failure_class": fail_fast_observation.failure_class,
                    "count": fail_fast_observation.count,
                }
            )
        output = _with_event(
            current,
            "browser_simulate",
            event_type,
            **event_payload,
        )
        if current.research_budget:
            updated_budget = current.research_budget.model_copy(
                update={
                    "experiments_consumed": current.research_budget.experiments_consumed
                    + len(sim_results)
                }
            )
        else:
            updated_budget = None
        output.update(
            {
                "candidate": primary_cand.model_dump(mode="json"),
                "candidate_id": primary_cand.candidate_id,
                "candidate_batch": [c.model_dump(mode="json") for c in updated_cands]
                if current.candidate_batch
                else [],
                "simulation": primary_sim.model_dump(mode="json"),
                "simulation_batch": [r.model_dump(mode="json") for r in sim_results],
                "research_budget": updated_budget.model_dump(mode="json")
                if updated_budget is not None
                else (
                    current.research_budget.model_dump(mode="json")
                    if current.research_budget
                    else {}
                ),
                "simulation_count": current.simulation_count + len(sim_results),
                "last_external_operation": operation.model_dump(mode="json"),
                "graph_status": RunStatus.RATE_LIMITED.value
                if is_transient_infra_error
                else (
                    RunStatus.RUNNING.value
                    if primary_sim.status == ExternalOperationStatus.SUCCEEDED
                    else RunStatus.FAILED.value
                ),
                "simulation_status": primary_sim.status.value,
                "extraction_status": "COMPLETED"
                if primary_sim.status == ExternalOperationStatus.SUCCEEDED
                and (primary_sim.metrics or primary_sim.metric_sets)
                else "FAILED"
                if primary_sim.status == ExternalOperationStatus.FAILED
                else "UNKNOWN",
                "evaluation_status": "PENDING"
                if primary_sim.status == ExternalOperationStatus.SUCCEEDED
                else "SKIPPED",
                "status": RunStatus.RATE_LIMITED.value
                if is_transient_infra_error
                else RunStatus.RUNNING.value,
            }
        )
        simulated_ids = {c.candidate_id for c in candidates_to_simulate}
        remaining_queue: list[dict[str, Any]] = [
            c.model_dump(mode="json")
            if hasattr(c, "model_dump")
            else cast(dict[str, Any], c)
            for c in current.candidate_queue
            if (
                getattr(c, "candidate_id", None)
                or (c.get("candidate_id") if isinstance(c, dict) else None)
            )
            not in simulated_ids
        ]
        output["candidate_queue"] = remaining_queue
        output["next_candidate_queued"] = bool(remaining_queue)

        curr_excluded = list(current.excluded_expressions or [])
        for cand_item in candidates_to_simulate:
            if cand_item.expression and cand_item.expression not in curr_excluded:
                curr_excluded.append(cand_item.expression)
        output["excluded_expressions"] = curr_excluded[:50]
        if intent_map is not None:
            output["field_intent_map"] = intent_map.model_dump(mode="json")
        if primary_sim.status == ExternalOperationStatus.FAILED:
            output["failure_context"] = (
                primary_sim.failure_context
                or make_failure_context(
                    current, primary_sim.error_code or "SIMULATION_FAILED"
                )
            ).model_dump(mode="json")
        if fail_fast_observation is not None:
            output["graph_status"] = RunStatus.BLOCKED.value
            output["status"] = RunStatus.BLOCKED.value
            output["errors"] = bound_errors(
                [*current.errors, "SIMULATION_FAILED_FAIL_FAST"]
            )
        return output

    return node


def _route_after_simulation(
    state: GraphState,
) -> Literal["evaluate", "reconcile", "persist_memory"]:
    """Route after simulation execution: prioritize PAUSED status before checking candidates/results."""
    current = GraphStateModel.from_state(state)
    if current.status in {
        RunStatus.PAUSED,
        RunStatus.PAUSED.value,
        "PAUSED",
    } or state.get("status") in {RunStatus.PAUSED, RunStatus.PAUSED.value, "PAUSED"}:
        return "persist_memory"
    cand_st = current.candidate.status if current.candidate else None
    if cand_st in {
        CandidateStatus.REJECTED_PREFLIGHT,
        CandidateStatus.BLOCKED,
        CandidateStatus.BLOCKED.value,
    }:
        return "persist_memory"
    sim_st = current.simulation.status if current.simulation else None
    if (
        sim_st
        in {
            ExternalOperationStatus.FAILED,
            ExternalOperationStatus.FAILED.value,
            "FAILED",
        }
        or state.get("simulation_status") == "FAILED"
        or state.get("graph_status") == "FAILED"
    ):
        return "persist_memory"
    if current.simulation is None and not current.simulation_batch:
        return "persist_memory"
    if current.simulation is not None or bool(current.simulation_batch):
        return "evaluate"
    return "persist_memory"
