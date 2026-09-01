"""Full contract-first LangGraph pipeline used by the autonomous worker."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Callable
from typing import Any, Literal, cast

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from brain_research.adapters.browser import InMemorySubmissionStore
from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.agents.evaluation_agent import EvaluationAgent
from brain_research.agents.research_agent import ResearchAgent
from brain_research.application.analysis import ExperimentAnalyzer, FindingSynthesizer
from brain_research.application.contracts import (
    BrowserAdapter,
    BrowserAuthenticationRequiredError,
    BrowserContractError,
    BrowserOperationTimeoutError,
    SubmissionStore,
)
from brain_research.application.generation import AlphaGenerator
from brain_research.application.llm import LLMContractError
from brain_research.application.manager import (
    ResearchManager,
    ResearchOpportunityEngine,
)
from brain_research.application.planner import ExperimentPlanner, ResearchPlanner
from brain_research.application.portfolio import PortfolioIntelligence
from brain_research.application.promotion import PromotionService
from brain_research.application.robustness import RobustnessService
from brain_research.application.submission import SubmissionService
from brain_research.application.tracing import traced_graph_node
from brain_research.domain.alpha import (
    BrainCatalog,
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.evaluation import evaluate_simulation
from brain_research.domain.manager import (
    FactorTheme,
    ResearchAction,
    ResearchBudget,
    ResearchOpportunity,
)
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    DEFAULT_SIMULATION_SETTINGS,
    AlphaCandidate,
    AuditEvent,
    CandidateExperiment,
    CandidateStatus,
    ExecutionMode,
    ExperimentDecision,
    ExperimentType,
    ExternalOperation,
    ExternalOperationStatus,
    HypothesisStatus,
    ResearchGoal,
    ResearchHypothesis,
    ResearchPacket,
    RunStatus,
    SimulationRequest,
    SubmissionRequest,
    SubmissionStatus,
)
from brain_research.domain.robustness import (
    RobustnessTestType,
)
from brain_research.graph.state import GraphState, GraphStateModel, bound_errors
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

        goal = current.research_goal or ResearchGoal(
            goal_id=f"goal-{current.run_id}",
            description=(
                f"Autonomous quantitative research for '{current.research_topic}'"
            ),
        )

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
                "research_goal": goal.model_dump(mode="json"),
            }
        )
        return output

    return node


def _research_manager(
    manager: ResearchManager | None = None,
) -> Callable[[GraphState], GraphState]:
    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        goal = current.research_goal or ResearchGoal(
            goal_id=f"goal-{current.run_id}",
            description=(
                f"Autonomous quantitative research for '{current.research_topic}'"
            ),
        )
        memory_exps_count = 0
        if current.research_memory and isinstance(current.research_memory, dict):
            raw_exps = current.research_memory.get("experiments", [])
            if isinstance(raw_exps, list):
                memory_exps_count = len(raw_exps)
        prior_consumed = (
            current.research_budget.experiments_consumed
            if current.research_budget
            else 0
        )
        consumed_exps = max(
            len(current.experiments),
            memory_exps_count,
            prior_consumed,
        )
        budget = current.research_budget or ResearchBudget(
            max_total_experiments=current.policy.limits.max_iterations * 4 or 20,
            experiments_consumed=consumed_exps,
            max_hypotheses=goal.max_hypotheses,
            per_hypothesis_budget=goal.max_experiments_per_hypothesis,
        )
        object.__setattr__(budget, "experiments_consumed", consumed_exps)

        active_manager = manager or ResearchManager(
            memory=ResearchMemory.model_validate(current.research_memory)
            if current.research_memory
            else None,
            budget=budget,
        )
        alloc = active_manager.allocate(
            goal=goal,
            hypotheses=current.hypotheses,
            experiments=current.experiments,
            findings=current.findings,
            latest_robustness=current.robustness_report,
            latest_portfolio=current.portfolio_assessment,
        )
        output = _with_event(
            current,
            "research_manager",
            "RESEARCH_ALLOCATED",
            action=alloc.action.value,
            priority=alloc.priority,
            objective=alloc.objective,
            hypothesis_id=alloc.selected_hypothesis_id,
            branch_id=alloc.selected_branch_id,
        )
        output.update(
            {
                "research_allocation": alloc.model_dump(mode="json"),
                "research_budget": budget.model_dump(mode="json"),
                "research_goal": goal.model_dump(mode="json"),
                "research_memory": active_manager.memory.model_dump(mode="json"),
            }
        )
        if alloc.action == ResearchAction.TERMINATE:
            output["status"] = (
                RunStatus.COMPLETED.value
                if current.submission
                and current.submission.status == SubmissionStatus.SUCCEEDED
                else RunStatus.BLOCKED.value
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

    goal = current.research_goal or ResearchGoal(
        goal_id=f"goal-{current.run_id}",
        description=f"Autonomous research for '{current.research_topic}'",
    )

    # If previous hypothesis was abandoned/rejected or new hypothesis requested
    if current.research_decision == ExperimentDecision.NEW_HYPOTHESIS or (
        current.current_hypothesis is not None
        and current.current_hypothesis.status
        in {
            HypothesisStatus.REJECTED,
            HypothesisStatus.ABANDONED,
        }
    ):
        # Look for proposed/active hypothesis in current.hypotheses
        next_hyp = next(
            (h for h in current.hypotheses if h.status == HypothesisStatus.PROPOSED),
            None,
        )
        alloc = current.research_allocation
        if alloc and (
            alloc.metadata.get("opportunity_id")
            or alloc.action == ResearchAction.EXPLORE_NEW_HYPOTHESIS
        ):
            memory = (
                ResearchMemory.model_validate(current.research_memory)
                if current.research_memory
                else ResearchMemory()
            )
            cartography = memory.cartography
            opp_engine = ResearchOpportunityEngine()
            opps = opp_engine.discover_and_rank(
                cartography=cartography,
                memory=memory,
                portfolio=current.portfolio_assessment,
            )
            opp_id = alloc.metadata.get("opportunity_id")
            matched_opp = next(
                (o for o in opps if o.opportunity_id == opp_id),
                None,
            )
            if not matched_opp and alloc.metadata:
                try:
                    matched_opp = ResearchOpportunity.model_validate(alloc.metadata)
                except Exception:
                    matched_opp = None
            if not matched_opp and opps:
                matched_opp = opps[0]
            if matched_opp:
                r_planner = ResearchPlanner(memory=memory)
                next_hyp = r_planner.formulate_hypothesis_from_opportunity(
                    goal=goal,
                    opportunity=matched_opp,
                )
            else:
                next_hyp = None
        else:
            next_hyp = None

        if next_hyp is None:
            claim_text = (
                current.research_packet.claims[1].text
                if len(current.research_packet.claims) > 1
                else f"Orthogonal volume pivot for '{current.research_topic}'"
            )
            hyp_id = f"hyp-{hashlib.sha256(f'{claim_text}-{len(current.hypotheses)}'.encode()).hexdigest()[:12]}"
            next_hyp = ResearchHypothesis(
                hypothesis_id=hyp_id,
                goal_id=goal.goal_id,
                title=claim_text[:60],
                statement=claim_text,
                status=HypothesisStatus.ACTIVE,
                tags=["pivoted_hypothesis"],
            )
        else:
            next_hyp = next_hyp.model_copy(update={"status": HypothesisStatus.ACTIVE})
        hyp = next_hyp
    else:
        statement = current.research_packet.hypothesis
        hyp_id = f"hyp-{hashlib.sha256(statement.encode()).hexdigest()[:12]}"
        hyp = current.current_hypothesis or ResearchHypothesis(
            hypothesis_id=hyp_id,
            goal_id=goal.goal_id,
            title=statement[:60],
            statement=statement,
            status=HypothesisStatus.ACTIVE,
            tags=["initial_hypothesis"],
        )

    existing_hyps = [
        *[h for h in current.hypotheses if h.hypothesis_id != hyp.hypothesis_id],
        hyp,
    ]

    output = _with_event(
        current,
        "hypothesis_agent",
        "HYPOTHESIS_ACCEPTED",
        hypothesis=hyp.statement,
        hypothesis_id=hyp.hypothesis_id,
    )
    output.update(
        {
            "current_hypothesis": hyp.model_dump(mode="json"),
            "hypotheses": [h.model_dump(mode="json") for h in existing_hyps],
            "research_decision": cast(Any, None),
        }
    )
    return output


def _planner_agent(
    planner: ExperimentPlanner | None = None,
) -> Callable[[GraphState], GraphState]:
    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        if current.current_hypothesis is None:
            return _with_event(
                current, "planner_agent", "PLANNER_SKIPPED", reason="NO_HYPOTHESIS"
            )

        active_planner = planner or ExperimentPlanner(
            catalog=current.catalog or default_catalog()
        )
        hyp_exps = [
            e
            for e in current.experiments
            if e.hypothesis_id == current.current_hypothesis.hypothesis_id
        ]
        plan = active_planner.plan_next_experiment(
            hypothesis=current.current_hypothesis,
            prior_experiments=current.experiments,
            findings=current.findings,
            decision=current.research_decision
            or ExperimentDecision.CONTINUE_HYPOTHESIS,
            base_expression=(current.candidate.expression if hyp_exps else None),
            matrix_profile=current.simulation_settings,
        )
        output = _with_event(
            current,
            "planner_agent",
            "EXPERIMENT_PLANNED",
            plan_id=plan.plan_id,
            experiment_type=plan.experiment_type.value,
            objective=plan.objective,
        )
        output["experiment_plan"] = plan.model_dump(mode="json")
        if getattr(plan, "settings", None):
            output["simulation_settings"] = plan.settings
        return output

    return node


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
                memory_obj = (
                    ResearchMemory.model_validate(current.research_memory)
                    if current.research_memory
                    else None
                )
                cartography_obj = memory_obj.cartography if memory_obj else None
                try:
                    generated = (
                        alpha_agent.generate(
                            current.research_packet,
                            prior_experiments=current.experiments,
                        )
                        if alpha_agent is not None
                        else generator.generate(  # type: ignore[union-attr]
                            current.research_packet,
                            prior_experiments=current.experiments,
                            cartography=cartography_obj,
                        )
                    )
                except TypeError:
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
                output["errors"] = bound_errors(
                    [
                        *current.errors,
                        "structured generation did not complete",
                    ]
                )
                return output

            candidates = list(generated.candidates)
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
                output["errors"] = bound_errors(
                    [
                        *current.errors,
                        "llm token budget exceeded",
                    ]
                )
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
                output["errors"] = bound_errors(
                    [
                        *current.errors,
                        "llm cost budget exceeded",
                    ]
                )
                return output
        else:
            candidate = current.candidate
            if current.current_hypothesis is not None:
                if candidate.hypothesis_id is None:
                    candidate = candidate.model_copy(
                        update={
                            "hypothesis_id": current.current_hypothesis.hypothesis_id
                        }
                    )
                elif (
                    candidate.hypothesis_id != current.current_hypothesis.hypothesis_id
                ):
                    compiler = ExpressionCompiler(current.catalog or default_catalog())
                    if (
                        current.experiment_plan is not None
                        and current.experiment_plan.proposed_expression
                    ):
                        val = compiler.validate(
                            current.experiment_plan.proposed_expression
                        )
                        expr = val.normalized_expression if val.valid else "rank(close)"
                    elif "volume" in current.current_hypothesis.statement.lower():
                        expr = "rank(volume)"
                    else:
                        expr = "rank(returns)"
                    candidate = compiler.compile(
                        candidate_id=f"cand-{current.current_hypothesis.hypothesis_id[:8]}",
                        expression=expr,
                        hypothesis_id=current.current_hypothesis.hypothesis_id,
                    )
            candidates = [candidate]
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
            output["errors"] = bound_errors(
                [*current.errors, "no valid candidate generated"]
            )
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
        queue_payload = (
            [c.model_dump(mode="json") for c in candidates[1:]]
            if (alpha_agent is not None or generator is not None) and current.research_packet is not None
            else [c.model_dump(mode="json") for c in current.candidate_queue]
        )
        output.update(
            {
                "candidate": candidates[0].model_dump(mode="json"),
                "candidate_id": candidates[0].candidate_id,
                "candidate_queue": queue_payload,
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
        output["candidate"] = current.candidate.model_copy(
            update={"status": CandidateStatus.BLOCKED}
        ).model_dump(mode="json")
        output["errors"] = bound_errors([*current.errors, *validation.errors])
        output["next_candidate_queued"] = False
        return output
    candidate = current.candidate.model_copy(
        update={
            "expression": validation.normalized_expression,
            "status": CandidateStatus.STATIC_VALID,
        }
    )
    output = _with_event(current, "static_validate", "STATIC_VALIDATION_PASSED")
    output["candidate"] = candidate.model_dump(mode="json")
    output["next_candidate_queued"] = False
    return output


def _dedupe(
    duplicate_check: DuplicateCheck | None,
) -> Callable[[GraphState], GraphState]:
    """Deduplicate candidate expressions.

    Deduplication scopes:
    1. Within-run dedupe:
       - Process-local `seen` set for fast intra-process lookup.
       - Completed `experiments` in current run state.
       - Typed `AuditEvent` records (`CANDIDATE_UNIQUE` or `CANDIDATE_DUPLICATE`)
         in `current.audit_events` (persisted across graph restarts/rebuilds).
    2. Cross-run research dedupe:
       - External `duplicate_check` callback inspecting persistent DB repository / memory.
    3. Submission idempotency:
       - Managed downstream at preflight/submission stage via `submission_request`
         and DB submission idempotency keys.
    """
    seen: set[tuple[str, str]] = set()

    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        key = (current.run_id, current.candidate.fingerprint)

        in_audit = False
        for e in current.audit_events:
            ev_type = e.event_type if isinstance(e, AuditEvent) else (e.get("event_type") if isinstance(e, dict) else None)
            if ev_type in ("CANDIDATE_UNIQUE", "CANDIDATE_DUPLICATE"):
                payload = e.payload if isinstance(e, AuditEvent) else (e.get("payload") if isinstance(e, dict) else None)
                if isinstance(payload, dict) and payload.get("fingerprint") == current.candidate.fingerprint:
                    in_audit = True
                    break

        duplicate = (
            key in seen
            or any(
                exp.candidate.fingerprint == current.candidate.fingerprint
                for exp in current.experiments
            )
            or in_audit
            or (
                duplicate_check is not None
                and duplicate_check(current.run_id, current.candidate.fingerprint)
            )
        )
        if duplicate:
            output = _with_event(
                current,
                "dedupe",
                "CANDIDATE_DUPLICATE",
                fingerprint=current.candidate.fingerprint,
            )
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
            output["errors"] = bound_errors(
                [*current.errors, "run duration budget exceeded"]
            )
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
                    if result.status in (ExternalOperationStatus.SUCCEEDED, ExternalOperationStatus.FAILED)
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

    hyp_id = (
        current.current_hypothesis.hypothesis_id
        if current.current_hypothesis
        else "default-hypothesis"
    )
    parent_exp_id = (
        current.experiment_plan.parent_experiment_id
        if current.experiment_plan and current.experiment_plan.parent_experiment_id
        else (current.experiments[-1].experiment_id if current.experiments else None)
    )
    exp_type = (
        current.experiment_plan.experiment_type
        if current.experiment_plan
        else ExperimentType.INITIAL_ALPHA
    )

    new_experiment = CandidateExperiment(
        candidate=evaluated_candidate,
        simulation=current.simulation,
        evaluation=decision,
        experiment_id=f"exp-{uuid.uuid4().hex[:12]}",
        parent_experiment_id=parent_exp_id,
        hypothesis_id=hyp_id,
        experiment_type=exp_type,
        metrics=dict(current.simulation.metrics),
        rejection_reasons=list(decision.rejection_reasons),
        lineage=list(evaluated_candidate.lineage),
    )

    output["experiments"] = [
        *[experiment.model_dump(mode="json") for experiment in current.experiments],
        new_experiment.model_dump(mode="json"),
    ]
    output["current_experiment"] = new_experiment.model_dump(mode="json")
    output["status"] = (
        RunStatus.RUNNING.value if decision.passed else RunStatus.BLOCKED.value
    )
    return output


def _analyze(state: GraphState) -> GraphState:
    current = GraphStateModel.from_state(state)
    if not current.experiments:
        return _with_event(
            current, "analyze", "ANALYSIS_SKIPPED", reason="NO_EXPERIMENTS"
        )

    latest_exp = current.experiments[-1]
    analyzer = ExperimentAnalyzer()
    analysis_res = analyzer.analyze(
        latest_exp,
        prior_experiments=current.experiments[:-1],
        hypothesis=current.current_hypothesis,
    )

    findings = list(current.findings)
    if current.current_hypothesis:
        synthesizer = FindingSynthesizer()
        new_finding = synthesizer.synthesize(
            hypothesis=current.current_hypothesis,
            experiments=current.experiments,
            prior_findings=findings,
        )
        if new_finding:
            existing_idx = next(
                (
                    i
                    for i, f in enumerate(findings)
                    if f.hypothesis_id == new_finding.hypothesis_id
                ),
                None,
            )
            if existing_idx is not None:
                findings[existing_idx] = new_finding
            else:
                findings.append(new_finding)

    output = _with_event(
        current,
        "analyze",
        "EXPERIMENT_ANALYZED",
        experiment_id=latest_exp.experiment_id,
        analysis=analysis_res.analysis_summary,
        trend=analysis_res.trend_vs_parent,
    )
    updated_exp = latest_exp.model_copy(
        update={"analysis": analysis_res.analysis_summary}
    )
    output["experiments"] = [
        *[e.model_dump(mode="json") for e in current.experiments[:-1]],
        updated_exp.model_dump(mode="json"),
    ]
    output["current_experiment"] = updated_exp.model_dump(mode="json")
    output["findings"] = [f.model_dump(mode="json") for f in findings]
    return output


def _research_decision(
    state: GraphState,
    alpha_agent: AlphaAgent | None = None,
    planner: ExperimentPlanner | None = None,
) -> GraphState:
    current = GraphStateModel.from_state(state)
    active_planner = planner or ExperimentPlanner(
        catalog=current.catalog or default_catalog()
    )

    # 1. Evaluation passed -> PROMOTE, ROBUSTNESS_TEST, or PORTFOLIO_TEST
    if current.evaluation is not None and current.evaluation.passed:
        is_robustness_mode = current.workflow_mode == "robustness_test"
        is_already_robustness_tested = (
            current.current_experiment is not None
            and current.current_experiment.experiment_type
            == ExperimentType.ROBUSTNESS_TEST
        )
        if (
            is_robustness_mode
            and not is_already_robustness_tested
            and current.current_hypothesis is not None
        ):
            decision = ExperimentDecision.ROBUSTNESS_TEST
            plan = active_planner.plan_next_experiment(
                hypothesis=current.current_hypothesis,
                prior_experiments=current.experiments,
                findings=current.findings,
                decision=decision,
                base_expression=current.candidate.expression,
            )
            if plan.proposed_expression:
                compiler = ExpressionCompiler(current.catalog or default_catalog())
                val = compiler.validate(plan.proposed_expression)
                if val.valid:
                    compiled = compiler.compile(
                        candidate_id=f"{current.candidate.candidate_id}-rob-{plan.plan_id[:8]}",
                        expression=val.normalized_expression,
                        lineage=[
                            *current.candidate.lineage,
                            current.candidate.candidate_id,
                            "robustness",
                        ],
                        hypothesis_id=current.current_hypothesis.hypothesis_id,
                    )
                    output = _with_event(
                        current,
                        "research_decision",
                        "DECISION_MADE",
                        decision=decision.value,
                        reason="ROBUSTNESS_TEST_REQUESTED",
                        plan_id=plan.plan_id,
                    )
                    output.update(
                        {
                            "research_decision": decision.value,
                            "experiment_plan": plan.model_dump(mode="json"),
                            "candidate": compiled.model_dump(mode="json"),
                            "candidate_id": compiled.candidate_id,
                            "candidate_queue": [],
                            "simulation": cast(Any, None),
                            "evaluation": cast(Any, None),
                            "submission_request": cast(Any, None),
                            "next_candidate_queued": True,
                            "status": RunStatus.RUNNING.value,
                        }
                    )
                    return output

        if current.workflow_mode == "portfolio_test":
            decision = ExperimentDecision.PORTFOLIO_TEST
        else:
            decision = ExperimentDecision.PROMOTE

        output = _with_event(
            current,
            "research_decision",
            "DECISION_MADE",
            decision=decision.value,
            reason="EVALUATION_PASSED",
        )
        output["research_decision"] = decision.value
        output["next_candidate_queued"] = False
        output["status"] = RunStatus.RUNNING.value
        return output

    # 2. Evaluation failed -> check existing candidate queue
    if current.candidate_queue:
        next_candidate = current.candidate_queue[0]
        output = _with_event(
            current,
            "research_decision",
            "DECISION_MADE",
            decision=ExperimentDecision.CONTINUE_HYPOTHESIS.value,
            reason="NEXT_CANDIDATE_FROM_QUEUE",
            candidate_id=next_candidate.candidate_id,
        )
        output.update(
            {
                "research_decision": ExperimentDecision.CONTINUE_HYPOTHESIS.value,
                "candidate": next_candidate.model_dump(mode="json"),
                "candidate_id": next_candidate.candidate_id,
                "candidate_queue": [
                    c.model_dump(mode="json") for c in current.candidate_queue[1:]
                ],
                "simulation": cast(Any, None),
                "evaluation": cast(Any, None),
                "submission_request": cast(Any, None),
                "next_candidate_queued": True,
                "status": RunStatus.RUNNING.value,
            }
        )
        return output

    # 2.5 Promising candidate diagnostic-guided local refinement loop
    metrics = current.simulation.metrics if current.simulation else {}
    sharpe = float(metrics.get("sharpe") or 0.0)
    fitness = float(metrics.get("fitness") or 0.0)
    turnover = float(metrics.get("turnover") or 0.0)
    rejection_reasons = (
        current.evaluation.rejection_reasons if current.evaluation else []
    )

    is_promising = (sharpe >= 1.25 and fitness < 1.00 and turnover <= 0.70) or (
        sharpe >= 1.00 and fitness >= 0.70
    )
    max_exps = (
        current.research_goal.max_experiments_per_hypothesis
        if current.research_goal
        else 4
    )

    if (
        is_promising
        and current.current_hypothesis
        and len(current.experiments) < max_exps
    ):
        from brain_research.domain.transformations import TransformationLibrary

        trans_lib = TransformationLibrary(current.catalog or default_catalog())
        suggestions = trans_lib.suggest_transformations(
            current.candidate.expression,
            metrics=metrics,
            failure_modes=rejection_reasons,
        )
        if suggestions:
            best_transform = suggestions[0]
            compiler = ExpressionCompiler(current.catalog or default_catalog())
            val = compiler.validate(best_transform.transformed_expression)
            if val.valid:
                compiled_opt = compiler.compile(
                    candidate_id=f"{current.candidate.candidate_id}-opt-{uuid.uuid4().hex[:8]}",
                    expression=val.normalized_expression,
                    lineage=[
                        *current.candidate.lineage,
                        current.candidate.candidate_id,
                        best_transform.transformation_name,
                    ],
                    hypothesis_id=current.current_hypothesis.hypothesis_id,
                    version=current.candidate.version + 1,
                )
                if compiled_opt.fingerprint != current.candidate.fingerprint:
                    output = _with_event(
                        current,
                        "research_decision",
                        "DECISION_MADE",
                        decision=ExperimentDecision.MUTATE_CANDIDATE.value,
                        reason=f"LOCAL_OPTIMIZATION_{best_transform.transformation_name}",
                        rationale=best_transform.rationale,
                        original_expression=current.candidate.expression,
                        transformed_expression=compiled_opt.expression,
                    )
                    output.update(
                        {
                            "research_decision": (
                                ExperimentDecision.MUTATE_CANDIDATE.value
                            ),
                            "candidate": compiled_opt.model_dump(mode="json"),
                            "candidate_id": compiled_opt.candidate_id,
                            "candidate_queue": [],
                            "simulation": cast(Any, None),
                            "evaluation": cast(Any, None),
                            "submission_request": cast(Any, None),
                            "next_candidate_queued": True,
                            "status": RunStatus.RUNNING.value,
                        }
                    )
                    return output

    # 3. Dynamic experiment planning based on failure evidence & findings
    if current.current_hypothesis and len(current.experiments) < max_exps:
        plan = active_planner.plan_next_experiment(
            hypothesis=current.current_hypothesis,
            prior_experiments=current.experiments,
            findings=current.findings,
            decision=ExperimentDecision.MODIFY_HYPOTHESIS,
        )
        if plan.proposed_expression:
            refined_hyp = ResearchHypothesis(
                hypothesis_id=f"hyp-mod-{plan.plan_id[:8]}",
                goal_id=current.current_hypothesis.goal_id,
                parent_hypothesis_id=current.current_hypothesis.hypothesis_id,
                title=f"Refined: {current.current_hypothesis.title[:45]}",
                statement=(
                    f"{current.current_hypothesis.statement} "
                    f"[Refined: {plan.objective}]"
                ),
                status=HypothesisStatus.ACTIVE,
                rationale=plan.rationale,
                tags=[*current.current_hypothesis.tags, "modified_hypothesis"],
            )
            updated_hyps = [
                *[
                    h
                    for h in current.hypotheses
                    if h.hypothesis_id != refined_hyp.hypothesis_id
                ],
                refined_hyp,
            ]

            mod_compiled: AlphaCandidate | None = None
            if alpha_agent is not None:
                mod_compiled = alpha_agent.compile_plan(
                    plan, base_candidate=current.candidate
                )
            if mod_compiled is None:
                compiler = ExpressionCompiler(current.catalog or default_catalog())
                val = compiler.validate(plan.proposed_expression)
                if val.valid:
                    mod_compiled = compiler.compile(
                        candidate_id=f"{current.candidate.candidate_id}-plan-{plan.plan_id[:8]}",
                        expression=val.normalized_expression,
                        lineage=[
                            *current.candidate.lineage,
                            current.candidate.candidate_id,
                            plan.plan_id,
                        ],
                        hypothesis_id=refined_hyp.hypothesis_id,
                        version=current.candidate.version + 1,
                    )

            if (
                mod_compiled is not None
                and mod_compiled.fingerprint != current.candidate.fingerprint
            ):
                output = _with_event(
                    current,
                    "research_decision",
                    "DECISION_MADE",
                    decision=ExperimentDecision.MODIFY_HYPOTHESIS.value,
                    reason="PLANNER_PROPOSED_EXPERIMENT",
                    plan_id=plan.plan_id,
                )
                output.update(
                    {
                        "research_decision": (
                            ExperimentDecision.MODIFY_HYPOTHESIS.value
                        ),
                        "current_hypothesis": refined_hyp.model_dump(mode="json"),
                        "hypotheses": [h.model_dump(mode="json") for h in updated_hyps],
                        "experiment_plan": plan.model_dump(mode="json"),
                        "candidate": mod_compiled.model_dump(mode="json"),
                        "candidate_id": mod_compiled.candidate_id,
                        "candidate_queue": [],
                        "simulation": cast(Any, None),
                        "evaluation": cast(Any, None),
                        "submission_request": cast(Any, None),
                        "next_candidate_queued": True,
                        "status": RunStatus.RUNNING.value,
                    }
                )
                return output

    # 4. Fallback to candidate mutation if planner produced no variant
    decision_is_mutate = (
        current.research_decision in {ExperimentDecision.MUTATE_CANDIDATE, ExperimentDecision.MUTATE_CANDIDATE.value}
    )
    if alpha_agent is not None and (current.evaluation is not None or decision_is_mutate):
        reasons = current.evaluation.rejection_reasons if current.evaluation else []
        mutations = alpha_agent.mutate(
            current.candidate,
            rejection_reasons=reasons,
        )
        if mutations:
            next_candidate = mutations[0]
            output = _with_event(
                current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.MUTATE_CANDIDATE.value,
                reason="CANDIDATE_MUTATIONS_QUEUED",
                candidate_count=len(mutations),
                rejection_reasons=reasons,
            )
            output.update(
                {
                    "research_decision": ExperimentDecision.MUTATE_CANDIDATE.value,
                    "candidate": next_candidate.model_dump(mode="json"),
                    "candidate_id": next_candidate.candidate_id,
                    "candidate_queue": [
                        c.model_dump(mode="json") for c in mutations[1:]
                    ],
                    "simulation": cast(Any, None),
                    "evaluation": cast(Any, None),
                    "submission_request": cast(Any, None),
                    "next_candidate_queued": True,
                    "status": RunStatus.RUNNING.value,
                }
            )
            return output

    if decision_is_mutate or (alpha_agent is not None and current.evaluation is not None):
        output_empty = _with_event(
            current,
            "research_decision",
            "MUTATION_EMPTY",
            reason="MUTATION_PRODUCED_NO_CANDIDATE",
            candidate_id=current.candidate.candidate_id,
        )
        current = GraphStateModel.from_state(cast(GraphState, {**state, **output_empty}))

    # 5. Check if we should formulate a NEW_HYPOTHESIS or ABANDON
    max_hyps = current.research_goal.max_hypotheses if current.research_goal else 3
    if current.current_hypothesis is not None and len(current.hypotheses) < max_hyps:
        abandoned_hyp = current.current_hypothesis.model_copy(
            update={"status": HypothesisStatus.ABANDONED}
        )
        updated_hyps = [
            *[
                h
                for h in current.hypotheses
                if h.hypothesis_id != abandoned_hyp.hypothesis_id
            ],
            abandoned_hyp,
        ]
        output = _with_event(
            current,
            "research_decision",
            "DECISION_MADE",
            decision=ExperimentDecision.NEW_HYPOTHESIS.value,
            reason="HYPOTHESIS_EXHAUSTED_CREATING_NEW",
        )
        output.update(
            {
                "research_decision": ExperimentDecision.NEW_HYPOTHESIS.value,
                "current_hypothesis": abandoned_hyp.model_dump(mode="json"),
                "hypotheses": [h.model_dump(mode="json") for h in updated_hyps],
                "next_candidate_queued": False,
                "simulation": cast(Any, None),
                "evaluation": cast(Any, None),
                "status": RunStatus.RUNNING.value,
            }
        )
        return output

    # 6. Final Abandon: terminate cleanly
    output = _with_event(
        current,
        "research_decision",
        "DECISION_MADE",
        decision=ExperimentDecision.ABANDON.value,
        reason="NO_VIABLE_EXPERIMENT_OR_HYPOTHESIS_REMAINING",
    )
    output["research_decision"] = ExperimentDecision.ABANDON.value
    output["next_candidate_queued"] = False
    return output


def _improve_or_queue(
    state: GraphState,
    alpha_agent: AlphaAgent | None = None,
    planner: ExperimentPlanner | None = None,
) -> GraphState:
    """Backward-compatible wrapper executing analysis and research decision."""
    state_after_analysis = _analyze(state)
    merged = cast(GraphState, {**state, **state_after_analysis})
    return _research_decision(merged, alpha_agent=alpha_agent, planner=planner)


def _robustness_agent(
    browser: BrowserAdapter,
    robustness_service: RobustnessService | None = None,
    catalog: BrainCatalog | None = None,
) -> Callable[[GraphState], GraphState]:
    service = robustness_service or RobustnessService(catalog or default_catalog())

    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        variants = service.generate_full_suite(current.candidate)
        if not variants:
            variants = service.generate_decay_suite(
                current.candidate
            ) + service.generate_neutralization_suite(current.candidate)

        experiments: list[CandidateExperiment] = []
        trial_sharpes: list[float] = []
        for exp_model in current.experiments:
            if exp_model.metrics and "sharpe" in exp_model.metrics:
                trial_sharpes.append(float(exp_model.metrics["sharpe"]))
        if current.research_memory:
            mem = ResearchMemory.model_validate(current.research_memory)
            for m_exp in mem.experiments:
                if m_exp.metrics and "sharpe" in m_exp.metrics:
                    trial_sharpes.append(float(m_exp.metrics["sharpe"]))

        robustness_variants = variants[:4]
        requests = [
            SimulationRequest(
                operation_key=_simulation_operation_key(
                    current.run_id, current.iteration_id, variant.candidate_id
                ),
                candidate_id=variant.candidate_id,
                expression=variant.expression,
                settings=current.simulation_settings,
            )
            for variant in robustness_variants
        ]
        sim_results = browser.simulate_batch(requests) if requests else []
        if sim_results is None:
            sim_results = [browser.simulate(req) for req in requests]
        for variant, sim_res in zip(robustness_variants, sim_results):
            eval_dec = evaluate_simulation(
                policy=current.evaluation_policy,
                metrics=sim_res.metrics,
                metric_sets=sim_res.metric_sets,
                metrics_source=sim_res.metrics_source,
                quality_grade=sim_res.quality_grade,
                checks=sim_res.checks,
                candidate_id=variant.candidate_id,
            )
            exp = CandidateExperiment(
                candidate=variant,
                simulation=sim_res,
                evaluation=eval_dec,
                experiment_id=f"rob-{variant.candidate_id}",
                experiment_config={
                    "configuration_name": variant.candidate_id,
                    "variant_type": "robustness",
                },
            )
            experiments.append(exp)

        report = service.evaluate_results(
            candidate_id=current.candidate.candidate_id,
            base_expression=current.candidate.expression,
            test_type=(
                RobustnessTestType.PARAMETER_PERTURBATION
                if any("p-" in v.candidate_id for v in variants)
                else RobustnessTestType.DECAY
            ),
            experiments=experiments,
            total_trials=max(len(trial_sharpes), len(experiments)),
            all_trial_sharpes=trial_sharpes if trial_sharpes else None,
        )

        output = _with_event(
            current,
            "robustness_agent",
            "ROBUSTNESS_EVALUATED",
            status=report.status.value,
            passed=report.passed,
            pass_rate=report.pass_rate,
            dsr=report.deflated_sharpe_ratio,
            cliff_detected=report.parameter_cliff_detected,
        )
        output["robustness_report"] = report.model_dump(mode="json")
        output["status"] = RunStatus.RUNNING.value
        return output

    return node


def _promotion_agent(
    portfolio_intelligence: PortfolioIntelligence | None = None,
    promotion_service: PromotionService | None = None,
) -> Callable[[GraphState], GraphState]:
    port_intel = portfolio_intelligence or PortfolioIntelligence()
    promo_svc = promotion_service or PromotionService()

    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        existing_portfolio: list[str] = []
        if current.research_memory:
            mem = ResearchMemory.model_validate(current.research_memory)
            existing_portfolio = [
                e.expression
                for e in mem.experiments
                if e.metrics.get("sharpe", 0) >= 1.25
            ]

        candidate_sharpe = (
            current.evaluation.scorecard.get("sharpe", 0.0)
            if current.evaluation
            else 0.0
        )
        port_assessment = port_intel.assess_candidate(
            candidate=current.candidate,
            existing_portfolio=existing_portfolio,
            candidate_sharpe=candidate_sharpe,
        )

        promo_decision = promo_svc.certify_candidate(
            candidate=current.candidate,
            evaluation=current.evaluation,
            robustness=current.robustness_report,
            portfolio=port_assessment,
        )

        output = _with_event(
            current,
            "promotion_agent",
            "PROMOTION_EVALUATED",
            stage=promo_decision.stage.value,
            promoted=promo_decision.promoted,
            passed_gates=promo_decision.passed_gates,
            rejection_reasons=promo_decision.rejection_reasons,
        )
        output["portfolio_assessment"] = port_assessment.model_dump(mode="json")
        output["promotion_decision"] = promo_decision.model_dump(mode="json")
        output["status"] = RunStatus.RUNNING.value
        return output

    return node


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
    if current.simulation is None:
        output = _with_event(
            current, "submit_preflight", "SUBMISSION_BLOCKED", reason="NO_SIMULATION"
        )
        output["status"] = RunStatus.BLOCKED.value
        return output
    if current.research_memory:
        memory = ResearchMemory.model_validate(current.research_memory)
        is_corr, max_corr, corr_id = memory.is_known_correlated(
            current.candidate.expression, threshold=0.70
        )
        if is_corr:
            output = _with_event(
                current,
                "submit_preflight",
                "SUBMISSION_BLOCKED",
                reason="KNOWN_SELF_CORRELATION_PRECHECK",
                max_correlation=max_corr,
                correlated_alpha_id=corr_id,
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
        evidence_refs=current.simulation.evidence_refs
        or [current.candidate.candidate_id],
        autonomous_submit_enabled=current.policy.autonomous_submit_enabled,
        expression=current.candidate.expression,
        settings=current.simulation_settings or dict(DEFAULT_SIMULATION_SETTINGS),
        alpha_id=current.simulation.alpha_id or current.simulation.external_id,
    )
    output = _with_event(
        current,
        "submit_preflight",
        "SUBMISSION_PREFLIGHT_PASSED",
        operation_key=request.operation_key,
    )
    output["submission_request"] = request.model_dump(mode="json")
    output["status"] = RunStatus.RUNNING.value
    return output


def _browser_submit(
    browser: BrowserAdapter,
    store: SubmissionStore,
) -> Callable[[GraphState], GraphState]:
    service = SubmissionService(store, browser)

    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        if current.submission_request is None:
            output = _with_event(
                current,
                "browser_submit",
                "SUBMISSION_BLOCKED",
                reason="NO_SUBMISSION_REQUEST",
            )
            output["status"] = RunStatus.BLOCKED.value
            return output
        request = current.submission_request
        try:
            result = service.submit(request)
        except BrowserOperationTimeoutError as exc:
            operation = ExternalOperation(
                operation_key=exc.operation_key,
                operation_type="SUBMIT_ALPHA",
                status=ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
                request_hash=request.candidate_fingerprint,
            )
            output = _with_event(
                current,
                "browser_submit",
                "EXTERNAL_RESULT_UNKNOWN",
                reason="BROWSER_TIMEOUT",
            )
            output.update(
                {
                    "submission": {
                        "operation_key": exc.operation_key,
                        "candidate_id": current.candidate.candidate_id,
                        "candidate_fingerprint": current.candidate.fingerprint,
                        "request_hash": request.candidate_fingerprint,
                        "status": SubmissionStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    },
                    "last_external_operation": operation.model_dump(mode="json"),
                    "status": RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
                }
            )
            return output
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
        if state.get("workflow_mode")
        in {"autonomous", "robustness_test", "portfolio_test"}
        else "browser_simulate"
    )


def _route_after_research(
    state: GraphState,
) -> Literal["research_manager", "persist_memory"]:
    return (
        "research_manager"
        if state.get("status") != RunStatus.BLOCKED.value
        else "persist_memory"
    )


def _route_after_manager(
    state: GraphState,
) -> Literal[
    "hypothesis_agent",
    "robustness_agent",
    "submit_preflight",
    "persist_memory",
]:
    alloc_dict = state.get("research_allocation")
    if not alloc_dict:
        return "hypothesis_agent"
    action = alloc_dict.get("action")
    if (
        action in {ResearchAction.TERMINATE.value, ResearchAction.ABANDON_BRANCH.value}
        and state.get("status") == RunStatus.BLOCKED.value
    ):
        return "persist_memory"
    if action == ResearchAction.RUN_ROBUSTNESS.value:
        return "robustness_agent"
    if action == ResearchAction.PROMOTE_ALPHA.value:
        return "submit_preflight"
    return "hypothesis_agent"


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
    current = GraphStateModel.from_state(state)
    if current.candidate.status == CandidateStatus.BLOCKED:
        return "persist_memory"
    terminal_statuses = {
        RunStatus.PAUSED.value,
        RunStatus.BLOCKED.value,
        RunStatus.NEEDS_REVIEW.value,
        RunStatus.FAILED.value,
        RunStatus.RATE_LIMITED.value,
        RunStatus.AUTH_REQUIRED.value,
        RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
        RunStatus.COMPLETED.value,
    }
    if current.status in terminal_statuses:
        return "persist_memory"
    return "dedupe"


def _route_after_dedupe(
    state: GraphState,
) -> Literal["browser_simulate", "persist_memory"]:
    current = GraphStateModel.from_state(state)
    if current.candidate.status == CandidateStatus.DUPLICATE:
        return "persist_memory"
    terminal_statuses = {
        RunStatus.PAUSED.value,
        RunStatus.BLOCKED.value,
        RunStatus.NEEDS_REVIEW.value,
        RunStatus.FAILED.value,
        RunStatus.RATE_LIMITED.value,
        RunStatus.AUTH_REQUIRED.value,
        RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
        RunStatus.COMPLETED.value,
    }
    if current.status in terminal_statuses:
        return "persist_memory"
    return "browser_simulate"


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
) -> Literal["analyze", "persist_memory"]:
    return "analyze" if state.get("evaluation") is not None else "persist_memory"


def _route_after_analyze(
    state: GraphState,
) -> Literal["research_decision"]:
    return "research_decision"


def _route_after_research_decision(
    state: GraphState,
) -> Literal[
    "robustness_agent",
    "promotion_agent",
    "static_validate",
    "hypothesis_agent",
    "persist_memory",
]:
    current = GraphStateModel.from_state(state)
    if current.research_decision == ExperimentDecision.PROMOTE or (
        current.evaluation is not None and current.evaluation.passed
    ):
        return "robustness_agent"
    return "persist_memory"


def _route_after_persist(
    state: GraphState,
) -> str:
    current = GraphStateModel.from_state(state)
    terminal_statuses = {
        RunStatus.PAUSED.value,
        RunStatus.BLOCKED.value,
        RunStatus.NEEDS_REVIEW.value,
        RunStatus.FAILED.value,
        RunStatus.RATE_LIMITED.value,
        RunStatus.AUTH_REQUIRED.value,
        RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
        RunStatus.COMPLETED.value,
    }
    if current.status in terminal_statuses:
        return END

    exps_count = len(current.experiments)
    if current.research_budget and current.research_budget.max_total_experiments > 0:
        max_exps = current.research_budget.max_total_experiments
    elif current.policy.limits.max_iterations > 1:
        max_exps = current.policy.limits.max_iterations
    else:
        max_exps = max(current.policy.limits.max_iterations * 4, 4)

    if exps_count >= max_exps:
        return END

    if _run_budget_expired(current):
        return END

    if current.next_candidate_queued:
        return "static_validate"

    decision_val = (
        current.research_decision.value
        if isinstance(current.research_decision, ExperimentDecision)
        else current.research_decision
    )

    if decision_val == ExperimentDecision.NEW_HYPOTHESIS.value:
        return "hypothesis_agent"

    if decision_val in {
        ExperimentDecision.PROMOTE.value,
        ExperimentDecision.PORTFOLIO_TEST.value,
        ExperimentDecision.ABANDON.value,
    }:
        return END

    cand_status = current.candidate.status if current.candidate else None
    sim_status = current.simulation.status if current.simulation else None
    is_cand_done = (
        cand_status in {CandidateStatus.BLOCKED, CandidateStatus.DUPLICATE, CandidateStatus.EVALUATED}
        or sim_status == ExternalOperationStatus.FAILED
    )

    if is_cand_done and not current.candidate_queue and decision_val is None:
        return "research_decision"

    if decision_val == ExperimentDecision.MODIFY_HYPOTHESIS.value:
        return "hypothesis_agent"

    if decision_val == ExperimentDecision.CONTINUE_HYPOTHESIS.value:
        return "expression_agent"

    if decision_val == ExperimentDecision.MUTATE_CANDIDATE.value:
        return "research_decision"

    return END


def _route_after_robustness(
    state: GraphState,
) -> Literal["promotion_agent", "persist_memory"]:
    rob_dict = state.get("robustness_report")
    if rob_dict and rob_dict.get("passed"):
        return "promotion_agent"
    return "persist_memory"


def _route_after_promotion(
    state: GraphState,
) -> Literal["submit_preflight", "persist_memory"]:
    promo_dict = state.get("promotion_decision")
    if promo_dict and promo_dict.get("promoted"):
        return "submit_preflight"
    return "persist_memory"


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
        memory = (
            ResearchMemory.model_validate(current.research_memory)
            if current.research_memory
            else ResearchMemory()
        )
        for exp in current.experiments:
            if not any(
                e.experiment_id == exp.experiment_id for e in memory.experiments
            ):
                memory.add_experiment(exp)

        if (
            current.promotion_decision is not None
            and current.promotion_decision.promoted
        ):
            theme_val = None
            if current.current_hypothesis:
                theme_val = getattr(current.current_hypothesis, "theme", None)
            if not theme_val and current.research_allocation:
                theme_val = current.research_allocation.metadata.get("theme")
            if not theme_val:
                theme_val = FactorTheme.PRICE_MOMENTUM_REVERSAL
            expr = current.candidate.expression if current.candidate else None
            memory.cartography.record_promoted_alpha(theme_val, expression=expr)

        if (
            current.submission is not None
            and current.submission.status == SubmissionStatus.FAILED
        ):
            evidence_refs = current.submission.evidence_refs or []
            refs_str = " ".join(evidence_refs)
            if "selfCorrelation" in refs_str or "SELF_CORRELATION" in refs_str:
                c_expr = current.candidate.expression if current.candidate else None
                c_fp = current.candidate.fingerprint if current.candidate else None
                if c_expr:
                    memory.record_actual_correlation(
                        expression=c_expr,
                        max_correlation=0.9855,
                        correlated_alpha_id=current.submission.external_id,
                        fingerprint=c_fp,
                    )

        cand_status = current.candidate.status if current.candidate else None
        sim_status = current.simulation.status if current.simulation else None
        is_cand_done = (
            cand_status in {CandidateStatus.BLOCKED, CandidateStatus.DUPLICATE, CandidateStatus.EVALUATED}
            or sim_status == ExternalOperationStatus.FAILED
        )

        output = _with_event(
            current, "persist_memory", "MEMORY_PERSISTED", status=status.value
        )
        output["status"] = status.value
        output["research_memory"] = memory.model_dump(mode="json")

        terminal_statuses = {
            RunStatus.PAUSED.value,
            RunStatus.BLOCKED.value,
            RunStatus.NEEDS_REVIEW.value,
            RunStatus.FAILED.value,
            RunStatus.RATE_LIMITED.value,
            RunStatus.AUTH_REQUIRED.value,
            RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
            RunStatus.COMPLETED.value,
        }

        if is_cand_done and not current.next_candidate_queued and current.candidate_queue and status.value not in terminal_statuses:
            next_cand = current.candidate_queue[0]
            remaining_queue = current.candidate_queue[1:]
            output.update(
                {
                    "candidate": next_cand.model_dump(mode="json"),
                    "candidate_id": next_cand.candidate_id,
                    "candidate_queue": [
                        c.model_dump(mode="json") for c in remaining_queue
                    ],
                    "next_candidate_queued": True,
                    "simulation": cast(Any, None),
                    "evaluation": cast(Any, None),
                    "submission_request": cast(Any, None),
                }
            )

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
    research_planner: ResearchPlanner | None = None,
    experiment_planner: ExperimentPlanner | None = None,
    research_manager: ResearchManager | None = None,
    portfolio_intelligence: PortfolioIntelligence | None = None,
    promotion_service: PromotionService | None = None,
    robustness_service: RobustnessService | None = None,
) -> Any:
    """Compile the complete closed-loop autonomous alpha research workflow."""
    store = submission_store or InMemorySubmissionStore()
    selected_catalog = catalog or default_catalog()
    active_exp_planner = experiment_planner or ExperimentPlanner(
        catalog=selected_catalog
    )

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
        "research_manager",
        cast(
            Any,
            traced_graph_node("research_manager", "agent")(
                _research_manager(research_manager)
            ),
        ),
    )
    builder.add_node(
        "hypothesis_agent",
        cast(Any, traced_graph_node("hypothesis_agent", "agent")(_hypothesis_agent)),
    )
    builder.add_node(
        "planner_agent",
        cast(
            Any,
            traced_graph_node("planner_agent", "agent")(
                _planner_agent(active_exp_planner)
            ),
        ),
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
        "analyze",
        cast(Any, traced_graph_node("analyze", "agent")(_analyze)),
    )
    builder.add_node(
        "research_decision",
        cast(
            Any,
            traced_graph_node("research_decision", "agent")(
                lambda state: _research_decision(
                    state, alpha_agent=alpha_agent, planner=active_exp_planner
                )
            ),
        ),
    )
    builder.add_node(
        "improve_or_queue",
        cast(
            Any,
            traced_graph_node("improve_or_queue", "agent")(
                lambda state: _improve_or_queue(
                    state, alpha_agent=alpha_agent, planner=active_exp_planner
                )
            ),
        ),
    )
    builder.add_node(
        "robustness_agent",
        cast(
            Any,
            traced_graph_node("robustness_agent", "agent")(
                _robustness_agent(browser, robustness_service, selected_catalog)
            ),
        ),
    )
    builder.add_node(
        "promotion_agent",
        cast(
            Any,
            traced_graph_node("promotion_agent", "agent")(
                _promotion_agent(portfolio_intelligence, promotion_service)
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
            "research_manager": "research_manager",
            "persist_memory": "persist_memory",
        },
    )
    builder.add_conditional_edges(
        "research_manager",
        _route_after_manager,
        {
            "hypothesis_agent": "hypothesis_agent",
            "robustness_agent": "robustness_agent",
            "submit_preflight": "submit_preflight",
            "persist_memory": "persist_memory",
        },
    )
    builder.add_edge("hypothesis_agent", "planner_agent")
    builder.add_edge("planner_agent", "expression_agent")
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
            "analyze": "analyze",
            "persist_memory": "persist_memory",
        },
    )
    builder.add_conditional_edges(
        "analyze",
        _route_after_analyze,
        {
            "research_decision": "research_decision",
        },
    )
    builder.add_conditional_edges(
        "research_decision",
        _route_after_research_decision,
        {
            "robustness_agent": "robustness_agent",
            "promotion_agent": "promotion_agent",
            "static_validate": "static_validate",
            "hypothesis_agent": "hypothesis_agent",
            "persist_memory": "persist_memory",
        },
    )
    builder.add_conditional_edges(
        "robustness_agent",
        _route_after_robustness,
        {
            "promotion_agent": "promotion_agent",
            "persist_memory": "persist_memory",
        },
    )
    builder.add_conditional_edges(
        "promotion_agent",
        _route_after_promotion,
        {
            "submit_preflight": "submit_preflight",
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
    builder.add_conditional_edges(
        "persist_memory",
        _route_after_persist,
        {
            "static_validate": "static_validate",
            "hypothesis_agent": "hypothesis_agent",
            "expression_agent": "expression_agent",
            "research_decision": "research_decision",
            END: END,
        },
    )

    return builder.compile(checkpointer=checkpointer)
