"""Full contract-first LangGraph pipeline used by the autonomous worker."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal, cast

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from brain_research.adapters.browser import InMemorySubmissionStore
from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.agents.evaluation_agent import EvaluationAgent
from brain_research.agents.research_agent import ResearchAgent
from brain_research.application.contracts import (
    BrowserAdapter,
    BrowserAuthenticationRequiredError,
    BrowserContractError,
    BrowserOperationTimeoutError,
    SubmissionStore,
)
from brain_research.application.generation import AlphaGenerator
from brain_research.application.llm import LLMContractError
from brain_research.application.submission import SubmissionService
from brain_research.application.tracing import traced_graph_node
from brain_research.domain.alpha import (
    BrainCatalog,
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.evaluation import evaluate_simulation
from brain_research.domain.models import (
    DEFAULT_SIMULATION_SETTINGS,
    CandidateExperiment,
    CandidateStatus,
    ExecutionMode,
    ExternalOperation,
    ExternalOperationStatus,
    ResearchPacket,
    RunStatus,
    SimulationRequest,
    SubmissionRequest,
    SubmissionStatus,
)
from brain_research.graph.state import GraphState, GraphStateModel
from brain_research.graph.workflow import (
    _load_policy,
    _reconcile,
    _run_budget_expired,
    _simulation_operation_key,
    _simulation_request_hash,
    _submission_operation_key,
    _with_event,
)
from brain_research.persistence.runtime import (
    EmergencyStopError,
    QuotaExceededError,
    RunPausedError,
)

ResearchProvider = Callable[[str], ResearchPacket]
PersistCallback = Callable[[GraphStateModel], None]
DuplicateCheck = Callable[[str, str], bool]


def _load_catalog(
    catalog: BrainCatalog,
) -> Callable[[GraphState], GraphState]:
    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        output = _with_event(
            current,
            "load_catalog",
            "CATALOG_LOADED",
            catalog_version=catalog.catalog_version,
            field_count=len(catalog.fields),
            operator_count=len(catalog.operators),
        )
        output["catalog"] = catalog.model_dump(mode="json")
        return output

    return node


def _research_agent(
    provider: ResearchProvider | None,
    seed_packet: ResearchPacket | None,
    research_agent: ResearchAgent | None = None,
) -> Callable[[GraphState], GraphState]:
    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        if research_agent is not None:
            packet = research_agent.resolve_packet(
                existing=current.research_packet,
                seed=seed_packet,
                topic=current.research_topic,
                provider=provider,
            )
        else:
            packet = current.research_packet or seed_packet
            if packet is None and provider is not None:
                packet = provider(current.research_topic)
        if packet is None:
            output = _with_event(
                current, "research_agent", "RESEARCH_BLOCKED", reason="NO_PACKET"
            )
            output["status"] = RunStatus.BLOCKED.value
            return output
        output = _with_event(
            current,
            "research_agent",
            "RESEARCH_PACKET_ACCEPTED",
            packet_id=packet.packet_id,
            source_count=len(packet.source_manifest),
        )
        output.update(
            {
                "research_packet": packet.model_dump(mode="json"),
                "source_manifest": packet.source_manifest,
            }
        )
        return output

    return node


def _hypothesis_agent(state: GraphState) -> GraphState:
    current = GraphStateModel.from_state(state)
    if current.research_packet is None:
        output = _with_event(
            current, "hypothesis_agent", "HYPOTHESIS_BLOCKED", reason="NO_PACKET"
        )
        output["status"] = RunStatus.BLOCKED.value
        return output
    output = _with_event(
        current,
        "hypothesis_agent",
        "HYPOTHESIS_ACCEPTED",
        hypothesis=current.research_packet.hypothesis,
    )
    return output


def _expression_agent(
    generator: AlphaGenerator | None,
    alpha_agent: AlphaAgent | None = None,
) -> Callable[[GraphState], GraphState]:
    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        if (
            alpha_agent is not None or generator is not None
        ) and current.research_packet is not None:
            try:
                generated = (
                    alpha_agent.generate(current.research_packet)
                    if alpha_agent is not None
                    else generator.generate(current.research_packet)  # type: ignore[union-attr]
                )
            except LLMContractError, ValueError, RuntimeError:
                output = _with_event(
                    current,
                    "expression_agent",
                    "GENERATION_BLOCKED",
                    reason="LLM_CONTRACT_OR_RUNTIME_ERROR",
                )
                output["status"] = RunStatus.BLOCKED.value
                output["candidate"] = current.candidate.model_copy(
                    update={"status": CandidateStatus.BLOCKED}
                ).model_dump(mode="json")
                output["errors"] = [
                    *current.errors,
                    "structured generation did not complete",
                ]
                return output
            candidates = generated.candidates
            prompt_model = f"{generated.prompt_version}:{generated.model_name}"
            prompt_hash = generated.prompt_hash
            rejected = generated.rejected_expressions
            budget_usage = dict(current.budget_usage)
            for name, value in generated.usage.items():
                budget_usage[f"llm_{name}"] = budget_usage.get(
                    f"llm_{name}", 0.0
                ) + float(value)
            token_budget = current.policy.limits.max_llm_tokens
            total_tokens = budget_usage.get("llm_total_tokens", 0.0)
            if token_budget > 0 and total_tokens > token_budget:
                output = _with_event(
                    current,
                    "expression_agent",
                    "BUDGET_EXCEEDED",
                    budget="llm_tokens",
                    used=total_tokens,
                    limit=token_budget,
                )
                output["status"] = RunStatus.BLOCKED.value
                output["budget_usage"] = budget_usage
                output["errors"] = [
                    *current.errors,
                    "llm token budget exceeded",
                ]
                return output
            cost_budget = current.policy.limits.max_llm_cost
            total_cost = budget_usage.get(
                "llm_total_cost",
                budget_usage.get("llm_cost", budget_usage.get("llm_cost_usd", 0.0)),
            )
            if cost_budget > 0 and total_cost > cost_budget:
                output = _with_event(
                    current,
                    "expression_agent",
                    "BUDGET_EXCEEDED",
                    budget="llm_cost",
                    used=total_cost,
                    limit=cost_budget,
                )
                output["status"] = RunStatus.BLOCKED.value
                output["budget_usage"] = budget_usage
                output["errors"] = [
                    *current.errors,
                    "llm cost budget exceeded",
                ]
                return output
        else:
            candidates = [current.candidate]
            prompt_model = current.prompt_model_version
            prompt_hash = current.prompt_hash
            rejected = []
        if not candidates:
            output = _with_event(
                current,
                "expression_agent",
                "GENERATION_BLOCKED",
                rejected_count=len(rejected),
            )
            output["status"] = RunStatus.BLOCKED.value
            output["errors"] = [*current.errors, "no valid candidate generated"]
            return output
        output = _with_event(
            current,
            "expression_agent",
            "CANDIDATES_GENERATED",
            candidate_count=len(candidates),
            rejected_count=len(rejected),
            prompt_hash=prompt_hash,
            prompt_model_version=prompt_model,
        )
        output.update(
            {
                "candidate": candidates[0].model_dump(mode="json"),
                "candidate_id": candidates[0].candidate_id,
                "candidate_queue": [
                    candidate.model_dump(mode="json") for candidate in candidates[1:]
                ],
                "prompt_model_version": prompt_model,
                "prompt_hash": prompt_hash,
            }
        )
        if (
            alpha_agent is not None or generator is not None
        ) and current.research_packet is not None:
            output["budget_usage"] = budget_usage
        return output

    return node


def _static_validate(state: GraphState) -> GraphState:
    current = GraphStateModel.from_state(state)
    catalog = current.catalog or default_catalog()
    validation = ExpressionCompiler(catalog).validate(current.candidate.expression)
    if not validation.valid:
        output = _with_event(
            current,
            "static_validate",
            "STATIC_VALIDATION_FAILED",
            errors=validation.errors,
        )
        output["status"] = RunStatus.BLOCKED.value
        output["candidate"] = current.candidate.model_copy(
            update={"status": CandidateStatus.BLOCKED}
        ).model_dump(mode="json")
        output["errors"] = [*current.errors, *validation.errors]
        return output
    candidate = current.candidate.model_copy(
        update={
            "expression": validation.normalized_expression,
            "status": CandidateStatus.STATIC_VALID,
        }
    )
    output = _with_event(current, "static_validate", "STATIC_VALIDATION_PASSED")
    output["candidate"] = candidate.model_dump(mode="json")
    return output


def _dedupe(
    duplicate_check: DuplicateCheck | None,
) -> Callable[[GraphState], GraphState]:
    seen: set[tuple[str, str]] = set()

    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        key = (current.run_id, current.candidate.fingerprint)
        duplicate = key in seen or (
            duplicate_check is not None
            and duplicate_check(current.run_id, current.candidate.fingerprint)
        )
        if duplicate:
            output = _with_event(
                current,
                "dedupe",
                "CANDIDATE_DUPLICATE",
                fingerprint=current.candidate.fingerprint,
            )
            output["status"] = RunStatus.BLOCKED.value
            output["candidate"] = current.candidate.model_copy(
                update={"status": CandidateStatus.DUPLICATE}
            ).model_dump(mode="json")
            return output
        seen.add(key)
        output = _with_event(
            current,
            "dedupe",
            "CANDIDATE_UNIQUE",
            fingerprint=current.candidate.fingerprint,
        )
        return output

    return node


def _browser_simulate(
    browser: BrowserAdapter,
) -> Callable[[GraphState], GraphState]:
    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        if _run_budget_expired(current):
            output = _with_event(
                current,
                "browser_simulate",
                "BUDGET_EXCEEDED",
                budget="duration",
            )
            output["status"] = RunStatus.BLOCKED.value
            output["errors"] = [*current.errors, "run duration budget exceeded"]
            return output
        request = SimulationRequest(
            operation_key=_simulation_operation_key(
                current.run_id,
                current.iteration_id,
                current.candidate.candidate_id,
            ),
            candidate_id=current.candidate.candidate_id,
            expression=current.candidate.expression,
            settings=current.simulation_settings or dict(DEFAULT_SIMULATION_SETTINGS),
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
                "browser_simulate",
                "EXTERNAL_RESULT_UNKNOWN",
                reason="BROWSER_TIMEOUT",
            )
            output.update(
                {
                    "simulation": {
                        "operation_key": exc.operation_key,
                        "candidate_id": current.candidate.candidate_id,
                        "status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT.value,
                        "execution_mode": ExecutionMode.UNKNOWN_EXTERNAL_RESULT.value,
                        "error_code": "BROWSER_TIMEOUT",
                    },
                    "last_external_operation": operation.model_dump(mode="json"),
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
            output["status"] = RunStatus.PAUSED.value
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
        if (
            result.operation_key != request.operation_key
            or result.candidate_id != request.candidate_id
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
            operation_key=result.operation_key,
            operation_type="SIMULATE",
            status=result.status,
            request_hash=_simulation_request_hash(request),
            external_id=result.external_id,
            evidence_refs=result.evidence_refs,
            completed_at=result.observed_at,
        )
        output = _with_event(
            current,
            "browser_simulate",
            "EXTERNAL_RESULT_RECONCILED",
            status=result.status.value,
        )
        output.update(
            {
                "simulation": result.model_dump(mode="json"),
                "last_external_operation": operation.model_dump(mode="json"),
                "status": (
                    RunStatus.RUNNING.value
                    if result.status == ExternalOperationStatus.SUCCEEDED
                    else RunStatus.FAILED.value
                ),
            }
        )
        return output

    return node


def _evaluate(
    state: GraphState, evaluation_agent: EvaluationAgent | None = None
) -> GraphState:
    current = GraphStateModel.from_state(state)
    if current.simulation is None:
        output = _with_event(
            current, "evaluate", "EVALUATION_BLOCKED", reason="NO_RESULT"
        )
        output["status"] = RunStatus.BLOCKED.value
        return output
    if current.simulation.status != ExternalOperationStatus.SUCCEEDED:
        return _with_event(
            current,
            "evaluate",
            "EVALUATION_SKIPPED",
            status=current.simulation.status.value,
        )
    decision = (
        evaluation_agent.evaluate(
            candidate_id=current.candidate.candidate_id,
            simulation=current.simulation,
        )
        if evaluation_agent is not None
        else evaluate_simulation(
            candidate_id=current.candidate.candidate_id,
            metrics=current.simulation.metrics,
            metric_sets=current.simulation.metric_sets,
            policy=current.evaluation_policy,
            metrics_source=current.simulation.metrics_source,
            quality_grade=current.simulation.quality_grade,
            checks=current.simulation.checks,
        )
    )
    output = _with_event(
        current,
        "evaluate",
        "EVALUATION_COMPLETED",
        passed=decision.passed,
        rejection_reasons=decision.rejection_reasons,
    )
    output["evaluation"] = decision.model_dump(mode="json")
    evaluated_candidate = current.candidate.model_copy(
        update={"status": CandidateStatus.EVALUATED}
    )
    output["candidate"] = evaluated_candidate.model_dump(mode="json")
    output["experiments"] = [
        *[experiment.model_dump(mode="json") for experiment in current.experiments],
        CandidateExperiment(
            candidate=evaluated_candidate,
            simulation=current.simulation,
            evaluation=decision,
        ).model_dump(mode="json"),
    ]
    output["status"] = (
        RunStatus.RUNNING.value if decision.passed else RunStatus.BLOCKED.value
    )
    return output


def _improve_or_queue(
    state: GraphState, alpha_agent: AlphaAgent | None = None
) -> GraphState:
    current = GraphStateModel.from_state(state)
    if current.evaluation is None or not current.evaluation.passed:
        if current.candidate_queue:
            next_candidate = current.candidate_queue[0]
            output = _with_event(
                current,
                "improve_or_queue",
                "NEXT_CANDIDATE_QUEUED",
                candidate_id=next_candidate.candidate_id,
            )
            output.update(
                {
                    "candidate": next_candidate.model_dump(mode="json"),
                    "candidate_id": next_candidate.candidate_id,
                    "candidate_queue": [
                        candidate.model_dump(mode="json")
                        for candidate in current.candidate_queue[1:]
                    ],
                    "simulation": cast(Any, None),
                    "evaluation": cast(Any, None),
                    "submission_request": cast(Any, None),
                    "next_candidate_queued": True,
                    "status": RunStatus.RUNNING.value,
                }
            )
            return output
        if alpha_agent is not None and current.evaluation is not None:
            mutations = alpha_agent.mutate(
                current.candidate,
                rejection_reasons=current.evaluation.rejection_reasons,
            )
            if mutations:
                next_candidate = mutations[0]
                output = _with_event(
                    current,
                    "improve_or_queue",
                    "CANDIDATE_MUTATIONS_QUEUED",
                    candidate_count=len(mutations),
                    rejection_reasons=current.evaluation.rejection_reasons,
                )
                output.update(
                    {
                        "candidate": next_candidate.model_dump(mode="json"),
                        "candidate_id": next_candidate.candidate_id,
                        "candidate_queue": [
                            candidate.model_dump(mode="json")
                            for candidate in mutations[1:]
                        ],
                        "simulation": cast(Any, None),
                        "evaluation": cast(Any, None),
                        "submission_request": cast(Any, None),
                        "next_candidate_queued": True,
                        "status": RunStatus.RUNNING.value,
                    }
                )
                return output
        output = _with_event(current, "improve_or_queue", "NO_IMPROVEMENT_QUEUED")
        output["next_candidate_queued"] = False
        return output
    output = _with_event(
        current,
        "improve_or_queue",
        "CANDIDATE_READY_FOR_SUBMISSION_GATE",
    )
    output["next_candidate_queued"] = False
    return output


def _submit_preflight_full(state: GraphState) -> GraphState:
    current = GraphStateModel.from_state(state)
    if not current.policy.submit_contract_verified:
        output = _with_event(
            current,
            "submit_preflight",
            "SUBMISSION_BLOCKED",
            reason="SUBMIT_CONTRACT_UNVERIFIED",
        )
        output["status"] = RunStatus.BLOCKED.value
        return output
    if not current.policy.autonomous_submit_enabled:
        output = _with_event(
            current, "submit_preflight", "SUBMISSION_BLOCKED", reason="POLICY_DISABLED"
        )
        output["status"] = RunStatus.BLOCKED.value
        return output
    if current.evaluation is None or not current.evaluation.passed:
        output = _with_event(
            current,
            "submit_preflight",
            "SUBMISSION_BLOCKED",
            reason="EVALUATION_FAILED",
        )
        output["status"] = RunStatus.BLOCKED.value
        return output
    if current.simulation is None or not current.simulation.evidence_refs:
        output = _with_event(
            current, "submit_preflight", "SUBMISSION_BLOCKED", reason="MISSING_EVIDENCE"
        )
        output["status"] = RunStatus.BLOCKED.value
        return output
    if current.simulation.alpha_id is None:
        output = _with_event(
            current,
            "submit_preflight",
            "SUBMISSION_BLOCKED",
            reason="MISSING_ALPHA_ID",
        )
        output["status"] = RunStatus.BLOCKED.value
        return output
    request = SubmissionRequest(
        operation_key=_submission_operation_key(
            current.run_id,
            current.iteration_id,
            current.candidate.candidate_id,
        ),
        candidate_id=current.candidate.candidate_id,
        candidate_fingerprint=current.candidate.fingerprint,
        policy_version=current.policy.version,
        evidence_refs=current.simulation.evidence_refs,
        autonomous_submit_enabled=True,
        expression=current.candidate.expression,
        settings=(
            current.simulation.settings
            or current.simulation_settings
            or dict(DEFAULT_SIMULATION_SETTINGS)
        ),
        alpha_id=current.simulation.alpha_id,
    )
    output = _with_event(
        current,
        "submit_preflight",
        "SUBMISSION_APPROVED",
        operation_key=request.operation_key,
    )
    output.update(
        {
            "submission_request": request.model_dump(mode="json"),
            "status": RunStatus.RUNNING.value,
        }
    )
    return output


def _browser_submit(
    browser: BrowserAdapter,
    store: SubmissionStore,
) -> Callable[[GraphState], GraphState]:
    service = SubmissionService(store, browser)

    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        if current.submission_request is None:
            output = _with_event(current, "browser_submit", "SUBMISSION_SKIPPED")
            output["status"] = RunStatus.BLOCKED.value
            return output
        if _run_budget_expired(current):
            output = _with_event(
                current,
                "browser_submit",
                "BUDGET_EXCEEDED",
                budget="duration",
            )
            output["status"] = RunStatus.BLOCKED.value
            output["errors"] = [*current.errors, "run duration budget exceeded"]
            return output
        try:
            result = service.submit(current.submission_request)
        except QuotaExceededError:
            output = _with_event(
                current,
                "browser_submit",
                "SUBMISSION_RATE_LIMITED",
                reason="DAILY_QUOTA_EXHAUSTED",
            )
            output["status"] = RunStatus.RATE_LIMITED.value
            return output
        except EmergencyStopError:
            output = _with_event(
                current,
                "browser_submit",
                "SUBMISSION_BLOCKED",
                reason="EMERGENCY_STOP",
            )
            output["status"] = RunStatus.BLOCKED.value
            return output
        except RunPausedError:
            output = _with_event(
                current,
                "browser_submit",
                "SUBMISSION_PAUSED",
            )
            output["status"] = RunStatus.PAUSED.value
            return output
        except BrowserAuthenticationRequiredError:
            output = _with_event(
                current,
                "browser_submit",
                "SUBMISSION_AUTH_REQUIRED",
            )
            output["status"] = RunStatus.AUTH_REQUIRED.value
            return output
        except BrowserContractError:
            output = _with_event(
                current,
                "browser_submit",
                "SUBMISSION_BLOCKED",
                reason="BROWSER_CONTRACT",
            )
            output["status"] = RunStatus.BLOCKED.value
            return output
        operation_status = (
            ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT
            if result.status == SubmissionStatus.UNKNOWN_EXTERNAL_RESULT
            else ExternalOperationStatus.SUCCEEDED
        )
        operation = ExternalOperation(
            operation_key=result.operation_key,
            operation_type="SUBMIT_ALPHA",
            status=operation_status,
            request_hash=result.request_hash,
            external_id=result.external_id,
            evidence_refs=result.evidence_refs,
        )
        output = _with_event(
            current,
            "browser_submit",
            "SUBMISSION_RECORDED",
            status=result.status.value,
        )
        output.update(
            {
                "submission": result.model_dump(mode="json"),
                "last_external_operation": operation.model_dump(mode="json"),
                "status": (
                    RunStatus.UNKNOWN_EXTERNAL_RESULT.value
                    if result.status == SubmissionStatus.UNKNOWN_EXTERNAL_RESULT
                    else RunStatus.RUNNING.value
                ),
            }
        )
        return output

    return node


def _route_after_policy(
    state: GraphState,
) -> Literal["load_catalog", "browser_simulate"]:
    return (
        "load_catalog"
        if state.get("workflow_mode") == "autonomous"
        else "browser_simulate"
    )


def _route_after_research(
    state: GraphState,
) -> Literal["hypothesis_agent", "persist_memory"]:
    return (
        "hypothesis_agent"
        if state.get("status") != RunStatus.BLOCKED.value
        else "persist_memory"
    )


def _route_after_expression(
    state: GraphState,
) -> Literal["static_validate", "persist_memory"]:
    return (
        "static_validate"
        if state.get("status") != RunStatus.BLOCKED.value
        else "persist_memory"
    )


def _route_after_static_validate(
    state: GraphState,
) -> Literal["dedupe", "persist_memory"]:
    return (
        "dedupe" if state.get("status") != RunStatus.BLOCKED.value else "persist_memory"
    )


def _route_after_dedupe(
    state: GraphState,
) -> Literal["browser_simulate", "persist_memory"]:
    return (
        "browser_simulate"
        if state.get("status") != RunStatus.BLOCKED.value
        else "persist_memory"
    )


def _route_after_simulation(
    state: GraphState,
) -> Literal["evaluate", "reconcile", "persist_memory"]:
    current = GraphStateModel.from_state(state)
    if current.simulation is None:
        return "persist_memory"
    if current.simulation.status == ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT:
        return "reconcile"
    if current.simulation.status == ExternalOperationStatus.SUCCEEDED:
        return "evaluate"
    return "persist_memory"


def _route_after_evaluation(
    state: GraphState,
) -> Literal["improve_or_queue", "persist_memory"]:
    return (
        "improve_or_queue" if state.get("evaluation") is not None else "persist_memory"
    )


def _route_after_improvement(
    state: GraphState,
) -> Literal["submit_preflight", "static_validate", "persist_memory"]:
    current = GraphStateModel.from_state(state)
    if current.next_candidate_queued:
        return "static_validate"
    return (
        "submit_preflight"
        if current.evaluation is not None and current.evaluation.passed
        else "persist_memory"
    )


def _route_after_preflight(
    state: GraphState,
) -> Literal["browser_submit", "persist_memory"]:
    return "browser_submit" if "submission_request" in state else "persist_memory"


def _persist_memory(
    persist: PersistCallback | None,
) -> Callable[[GraphState], GraphState]:
    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        status = (
            RunStatus.COMPLETED
            if current.submission is not None
            and current.submission.status == SubmissionStatus.SUCCEEDED
            else current.status
        )
        output = _with_event(
            current, "persist_memory", "MEMORY_PERSISTED", status=status.value
        )
        output["status"] = status.value
        if persist is not None:
            persisted_state = current.to_state()
            persisted_state.update(output)
            persist(GraphStateModel.from_state(persisted_state))
        return output

    return node


def build_autonomous_workflow(
    *,
    browser: BrowserAdapter,
    checkpointer: BaseCheckpointSaver[Any],
    submission_store: SubmissionStore | None = None,
    catalog: BrainCatalog | None = None,
    seed_packet: ResearchPacket | None = None,
    research_provider: ResearchProvider | None = None,
    generator: AlphaGenerator | None = None,
    research_agent: ResearchAgent | None = None,
    alpha_agent: AlphaAgent | None = None,
    evaluation_agent: EvaluationAgent | None = None,
    duplicate_check: DuplicateCheck | None = None,
    persist: PersistCallback | None = None,
) -> Any:
    """Compile the complete bounded workflow with injectable side effects."""

    store = submission_store or InMemorySubmissionStore()
    selected_catalog = catalog or default_catalog()
    builder: StateGraph[GraphState] = StateGraph(GraphState)
    builder.add_node(
        "load_policy",
        cast(Any, traced_graph_node("load_policy", "span")(_load_policy)),
    )
    builder.add_node(
        "load_catalog",
        cast(
            Any,
            traced_graph_node("load_catalog", "span")(_load_catalog(selected_catalog)),
        ),
    )
    builder.add_node(
        "research_agent",
        cast(
            Any,
            traced_graph_node("research_agent", "agent")(
                _research_agent(research_provider, seed_packet, research_agent)
            ),
        ),
    )
    builder.add_node(
        "hypothesis_agent",
        cast(Any, traced_graph_node("hypothesis_agent", "agent")(_hypothesis_agent)),
    )
    builder.add_node(
        "expression_agent",
        cast(
            Any,
            traced_graph_node("expression_agent", "agent")(
                _expression_agent(generator, alpha_agent)
            ),
        ),
    )
    builder.add_node(
        "static_validate",
        cast(Any, traced_graph_node("static_validate", "span")(_static_validate)),
    )
    builder.add_node(
        "dedupe",
        cast(Any, traced_graph_node("dedupe", "span")(_dedupe(duplicate_check))),
    )
    builder.add_node(
        "browser_simulate",
        cast(
            Any,
            traced_graph_node("browser_simulate", "agent")(_browser_simulate(browser)),
        ),
    )
    builder.add_node(
        "evaluate",
        cast(
            Any,
            traced_graph_node("evaluate", "agent")(
                lambda state: _evaluate(state, evaluation_agent)
            ),
        ),
    )
    builder.add_node(
        "improve_or_queue",
        cast(
            Any,
            traced_graph_node("improve_or_queue", "agent")(
                lambda state: _improve_or_queue(state, alpha_agent)
            ),
        ),
    )
    builder.add_node(
        "submit_preflight",
        cast(
            Any,
            traced_graph_node("submit_preflight", "span")(_submit_preflight_full),
        ),
    )
    builder.add_node(
        "browser_submit",
        cast(
            Any,
            traced_graph_node("browser_submit", "agent")(
                _browser_submit(browser, store)
            ),
        ),
    )
    builder.add_node(
        "reconcile",
        cast(Any, traced_graph_node("reconcile", "span")(_reconcile)),
    )
    builder.add_node(
        "persist_memory",
        cast(
            Any,
            traced_graph_node("persist_memory", "span")(_persist_memory(persist)),
        ),
    )
    builder.add_edge(START, "load_policy")
    builder.add_conditional_edges(
        "load_policy",
        _route_after_policy,
        {"load_catalog": "load_catalog", "browser_simulate": "browser_simulate"},
    )
    builder.add_edge("load_catalog", "research_agent")
    builder.add_conditional_edges(
        "research_agent",
        _route_after_research,
        {
            "hypothesis_agent": "hypothesis_agent",
            "persist_memory": "persist_memory",
        },
    )
    builder.add_edge("hypothesis_agent", "expression_agent")
    builder.add_conditional_edges(
        "expression_agent",
        _route_after_expression,
        {"static_validate": "static_validate", "persist_memory": "persist_memory"},
    )
    builder.add_conditional_edges(
        "static_validate",
        _route_after_static_validate,
        {"dedupe": "dedupe", "persist_memory": "persist_memory"},
    )
    builder.add_conditional_edges(
        "dedupe",
        _route_after_dedupe,
        {"browser_simulate": "browser_simulate", "persist_memory": "persist_memory"},
    )
    builder.add_conditional_edges(
        "browser_simulate",
        _route_after_simulation,
        {
            "evaluate": "evaluate",
            "reconcile": "reconcile",
            "persist_memory": "persist_memory",
        },
    )
    builder.add_conditional_edges(
        "evaluate",
        _route_after_evaluation,
        {
            "improve_or_queue": "improve_or_queue",
            "persist_memory": "persist_memory",
        },
    )
    builder.add_conditional_edges(
        "improve_or_queue",
        _route_after_improvement,
        {
            "submit_preflight": "submit_preflight",
            "static_validate": "static_validate",
            "persist_memory": "persist_memory",
        },
    )
    builder.add_conditional_edges(
        "submit_preflight",
        _route_after_preflight,
        {
            "browser_submit": "browser_submit",
            "persist_memory": "persist_memory",
        },
    )
    builder.add_edge("browser_submit", "reconcile")
    builder.add_edge("reconcile", "persist_memory")
    builder.add_edge("persist_memory", END)
    return builder.compile(checkpointer=checkpointer)
