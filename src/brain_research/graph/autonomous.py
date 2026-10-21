"""Full contract-first LangGraph pipeline used by the autonomous worker."""

from __future__ import annotations

from typing import Any, cast

from langgraph.checkpoint.base import BaseCheckpointSaver as BaseCheckpointSaver
from langgraph.graph import END as END
from langgraph.graph import START as START
from langgraph.graph import StateGraph as StateGraph

from brain_research.adapters.browser import (
    InMemorySubmissionStore as InMemorySubmissionStore,
)
from brain_research.agents.alpha_agent import AlphaAgent as AlphaAgent
from brain_research.agents.evaluation_agent import EvaluationAgent as EvaluationAgent
from brain_research.agents.research_agent import ResearchAgent as ResearchAgent
from brain_research.application.analysis import ExperimentAnalyzer as ExperimentAnalyzer
from brain_research.application.analysis import FindingSynthesizer as FindingSynthesizer
from brain_research.application.ast_validator import (
    StrictAstPreflightValidator as StrictAstPreflightValidator,
)
from brain_research.application.contracts import (
    BrowserAdapter as BrowserAdapter,
)
from brain_research.application.contracts import (
    BrowserAuthenticationRequiredError as BrowserAuthenticationRequiredError,
)
from brain_research.application.contracts import (
    BrowserContractError as BrowserContractError,
)
from brain_research.application.contracts import (
    BrowserOperationTimeoutError as BrowserOperationTimeoutError,
)
from brain_research.application.contracts import (
    SubmissionStore as SubmissionStore,
)
from brain_research.application.dynamic_diagnostic import (
    build_simulation_diagnostics as build_simulation_diagnostics,
)
from brain_research.application.experiment_controller import (
    ExperimentController as ExperimentController,
)
from brain_research.application.generation import AlphaGenerator as AlphaGenerator
from brain_research.application.generation import (
    GenerationScopeUnsupportedError as GenerationScopeUnsupportedError,
)
from brain_research.application.hypothesis_planning import (
    build_evidence_dossier as build_evidence_dossier,
)
from brain_research.application.hypothesis_planning import (
    normalize_expected_direction as normalize_expected_direction,
)
from brain_research.application.hypothesis_planning import (
    normalize_hypothesis_formulation as normalize_hypothesis_formulation,
)
from brain_research.application.hypothesis_planning import (
    sanitize_english_context as sanitize_english_context,
)
from brain_research.application.llm import LLMContractError as LLMContractError
from brain_research.application.llm import (
    OpenAICompatibleClient as OpenAICompatibleClient,
)
from brain_research.application.manager import ResearchManager as ResearchManager
from brain_research.application.manager import (
    ResearchOpportunityEngine as ResearchOpportunityEngine,
)
from brain_research.application.optimizer import (
    AlphaOptimizerEngine as AlphaOptimizerEngine,
)
from brain_research.application.orchestration_guards import (
    ActivityPreflight as ActivityPreflight,
)
from brain_research.application.orchestration_guards import (
    FailureController as FailureController,
)
from brain_research.application.pipeline_contracts import (
    ExpressionFeasibilityGate as ExpressionFeasibilityGate,
)
from brain_research.application.pipeline_contracts import (
    FieldIntentMapper as FieldIntentMapper,
)
from brain_research.application.pipeline_contracts import (
    ResearchSourceGate as ResearchSourceGate,
)
from brain_research.application.pipeline_contracts import (
    semantic_signature as semantic_signature,
)
from brain_research.application.pipeline_contracts import (
    set_card_transferability as set_card_transferability,
)
from brain_research.application.pipeline_contracts import (
    validate_card_parity as validate_card_parity,
)
from brain_research.application.planner import (
    ExperimentPlanner as ExperimentPlanner,
)
from brain_research.application.planner import (
    ResearchPlanner as ResearchPlanner,
)
from brain_research.application.planner import (
    detect_stagnation as detect_stagnation,
)
from brain_research.application.portfolio import (
    PortfolioIntelligence as PortfolioIntelligence,
)
from brain_research.application.promotion import PromotionService as PromotionService
from brain_research.application.robustness import RobustnessService as RobustnessService
from brain_research.application.submission import SubmissionService as SubmissionService
from brain_research.application.tracing import (
    LangfuseTracer as LangfuseTracer,
)
from brain_research.application.tracing import (
    traced_graph_node as traced_graph_node,
)
from brain_research.application.tracing import (
    traced_graph_route as traced_graph_route,
)
from brain_research.config import Settings as Settings
from brain_research.domain.alpha import (
    BrainCatalog as BrainCatalog,
)
from brain_research.domain.alpha import (
    ExpressionCompiler as ExpressionCompiler,
)
from brain_research.domain.alpha import (
    default_catalog as default_catalog,
)
from brain_research.domain.alpha import (
    resolve_active_catalog as resolve_active_catalog,
)
from brain_research.domain.ast_evaluator import (
    extract_field_nodes as extract_field_nodes,
)
from brain_research.domain.ast_evaluator import parse_ast as parse_ast
from brain_research.domain.catalog_data import (
    normalize_category_alias as normalize_category_alias,
)
from brain_research.domain.catalog_data import (
    normalize_category_list as normalize_category_list,
)
from brain_research.domain.decorrelation import (
    check_in_memory_decorrelation as check_in_memory_decorrelation,
)
from brain_research.domain.evaluation import (
    ScreeningEvaluationPolicy as ScreeningEvaluationPolicy,
)
from brain_research.domain.evaluation import evaluate_simulation as evaluate_simulation
from brain_research.domain.manager import (
    ResearchAction as ResearchAction,
)
from brain_research.domain.manager import (
    ResearchBudget as ResearchBudget,
)
from brain_research.domain.manager import (
    ResearchOpportunity as ResearchOpportunity,
)
from brain_research.domain.memory import ResearchMemory as ResearchMemory
from brain_research.domain.models import (
    DEFAULT_SIMULATION_SETTINGS as DEFAULT_SIMULATION_SETTINGS,
)
from brain_research.domain.models import (
    SCREENING_SIMULATION_SETTINGS as SCREENING_SIMULATION_SETTINGS,
)
from brain_research.domain.models import (
    AlphaCandidate as AlphaCandidate,
)
from brain_research.domain.models import (
    AuditEvent as AuditEvent,
)
from brain_research.domain.models import (
    CandidateExperiment as CandidateExperiment,
)
from brain_research.domain.models import (
    CandidateStatus as CandidateStatus,
)
from brain_research.domain.models import (
    CanonicalHypothesisCard as CanonicalHypothesisCard,
)
from brain_research.domain.models import (
    EvaluationDecision as EvaluationDecision,
)
from brain_research.domain.models import (
    ExecutionMode as ExecutionMode,
)
from brain_research.domain.models import (
    ExpectedDirection as ExpectedDirection,
)
from brain_research.domain.models import (
    ExperimentDecision as ExperimentDecision,
)
from brain_research.domain.models import (
    ExperimentType as ExperimentType,
)
from brain_research.domain.models import (
    ExternalOperation as ExternalOperation,
)
from brain_research.domain.models import (
    ExternalOperationStatus as ExternalOperationStatus,
)
from brain_research.domain.models import (
    FalsificationCriterion as FalsificationCriterion,
)
from brain_research.domain.models import (
    Horizon as Horizon,
)
from brain_research.domain.models import (
    HorizonUnit as HorizonUnit,
)
from brain_research.domain.models import (
    HypothesisFormulation as HypothesisFormulation,
)
from brain_research.domain.models import (
    HypothesisStatus as HypothesisStatus,
)
from brain_research.domain.models import (
    IntentMapStatus as IntentMapStatus,
)
from brain_research.domain.models import (
    MappingKind as MappingKind,
)
from brain_research.domain.models import (
    PipelineV2Mode as PipelineV2Mode,
)
from brain_research.domain.models import (
    ResearchDecision as ResearchDecision,
)
from brain_research.domain.models import (
    ResearchFinding as ResearchFinding,
)
from brain_research.domain.models import (
    ResearchGoal as ResearchGoal,
)
from brain_research.domain.models import (
    ResearchHypothesis as ResearchHypothesis,
)
from brain_research.domain.models import (
    ResearchHypothesisBatch as ResearchHypothesisBatch,
)
from brain_research.domain.models import (
    ResearchPacket as ResearchPacket,
)
from brain_research.domain.models import (
    RunStatus as RunStatus,
)
from brain_research.domain.models import (
    SimulationRequest as SimulationRequest,
)
from brain_research.domain.models import (
    SimulationResult as SimulationResult,
)
from brain_research.domain.models import (
    SubmissionRequest as SubmissionRequest,
)
from brain_research.domain.models import (
    SubmissionStatus as SubmissionStatus,
)
from brain_research.domain.portfolio import (
    ASTDistanceCalculator as ASTDistanceCalculator,
)
from brain_research.domain.readiness import (
    CandidateReadiness as CandidateReadiness,
)
from brain_research.domain.readiness import (
    CandidateReadinessDecision as CandidateReadinessDecision,
)
from brain_research.domain.readiness import (
    CandidateReadinessService as CandidateReadinessService,
)
from brain_research.domain.robustness import RobustnessTestType as RobustnessTestType
from brain_research.domain.transformations import (
    ASTGeneticEngine as ASTGeneticEngine,
)
from brain_research.domain.transformations import (
    has_division_operator as has_division_operator,
)
from brain_research.domain.transformations import (
    is_noop_simulation_request as is_noop_simulation_request,
)
from brain_research.domain.transformations import (
    sanitize_ast_root_wrappers as sanitize_ast_root_wrappers,
)
from brain_research.domain.unit_validation import (
    expression_validation_errors as expression_validation_errors,
)
from brain_research.graph.nodes import (
    _CATALOG_INTENT_FALLBACKS as _CATALOG_INTENT_FALLBACKS,
)
from brain_research.graph.nodes import (
    _INTENT_GENERALIZATIONS as _INTENT_GENERALIZATIONS,
)
from brain_research.graph.nodes import (
    DuplicateCheck as DuplicateCheck,
)
from brain_research.graph.nodes import (
    PersistCallback as PersistCallback,
)
from brain_research.graph.nodes import (
    ResearchProvider as ResearchProvider,
)
from brain_research.graph.nodes import (
    _align_hypothesis_to_allocation as _align_hypothesis_to_allocation,
)
from brain_research.graph.nodes import (
    _allocation_candidate_fields as _allocation_candidate_fields,
)
from brain_research.graph.nodes import (
    _allocation_contract_mismatches as _allocation_contract_mismatches,
)
from brain_research.graph.nodes import (
    _allocation_contract_targets as _allocation_contract_targets,
)
from brain_research.graph.nodes import (
    _analyze as _analyze,
)
from brain_research.graph.nodes import (
    _analyze_node as _analyze_node,
)
from brain_research.graph.nodes import (
    _bind_candidate_to_current_contract as _bind_candidate_to_current_contract,
)
from brain_research.graph.nodes import (
    _bounded_mutation_feedback_payload as _bounded_mutation_feedback_payload,
)
from brain_research.graph.nodes import (
    _browser_simulate as _browser_simulate,
)
from brain_research.graph.nodes import (
    _browser_submit as _browser_submit,
)
from brain_research.graph.nodes import (
    _build_hypothesis_from_formulation as _build_hypothesis_from_formulation,
)
from brain_research.graph.nodes import (
    _candidate_is_noop_for_current_request as _candidate_is_noop_for_current_request,
)
from brain_research.graph.nodes import (
    _catalog_backed_intents as _catalog_backed_intents,
)
from brain_research.graph.nodes import (
    _clean_boundary_truncate as _clean_boundary_truncate,
)
from brain_research.graph.nodes import (
    _dedupe as _dedupe,
)
from brain_research.graph.nodes import (
    _ensure_research_memory_loaded as _ensure_research_memory_loaded,
)
from brain_research.graph.nodes import (
    _evaluate as _evaluate,
)
from brain_research.graph.nodes import (
    _evaluate_impl as _evaluate_impl,
)
from brain_research.graph.nodes import (
    _expression_agent as _expression_agent,
)
from brain_research.graph.nodes import (
    _extract_available_catalog_categories as _extract_available_catalog_categories,
)
from brain_research.graph.nodes import (
    _fallback_intents_for_packet as _fallback_intents_for_packet,
)
from brain_research.graph.nodes import (
    _fallback_packet_claim as _fallback_packet_claim,
)
from brain_research.graph.nodes import (
    _field_intent_map_for_state as _field_intent_map_for_state,
)
from brain_research.graph.nodes import (
    _graph_lineage_payload as _graph_lineage_payload,
)
from brain_research.graph.nodes import (
    _handle_hypothesis_queue_fallback as _handle_hypothesis_queue_fallback,
)
from brain_research.graph.nodes import (
    _hypothesis_agent as _hypothesis_agent,
)
from brain_research.graph.nodes import (
    _hypothesis_statement_consistent as _hypothesis_statement_consistent,
)
from brain_research.graph.nodes import (
    _improve_or_queue as _improve_or_queue,
)
from brain_research.graph.nodes import (
    _inject_memory_lessons_into_packet as _inject_memory_lessons_into_packet,
)
from brain_research.graph.nodes import (
    _load_catalog as _load_catalog,
)
from brain_research.graph.nodes import (
    _make_submit_preflight_node as _make_submit_preflight_node,
)
from brain_research.graph.nodes import (
    _materialize_allocation_contract as _materialize_allocation_contract,
)
from brain_research.graph.nodes import (
    _metric_quality_issue as _metric_quality_issue,
)
from brain_research.graph.nodes import (
    _mutation_field_replacements as _mutation_field_replacements,
)
from brain_research.graph.nodes import (
    _optimize_agent as _optimize_agent,
)
from brain_research.graph.nodes import (
    _persist_memory as _persist_memory,
)
from brain_research.graph.nodes import (
    _planner_agent as _planner_agent,
)
from brain_research.graph.nodes import (
    _pop_next_supported_hypothesis as _pop_next_supported_hypothesis,
)
from brain_research.graph.nodes import (
    _promotion_agent as _promotion_agent,
)
from brain_research.graph.nodes import (
    _rank_candidate_variant as _rank_candidate_variant,
)
from brain_research.graph.nodes import (
    _rank_stabilization_is_warranted as _rank_stabilization_is_warranted,
)
from brain_research.graph.nodes import (
    _reconcile_formulation_intents as _reconcile_formulation_intents,
)
from brain_research.graph.nodes import (
    _research_agent as _research_agent,
)
from brain_research.graph.nodes import (
    _research_decision as _research_decision,
)
from brain_research.graph.nodes import (
    _research_decision_impl as _research_decision_impl,
)
from brain_research.graph.nodes import (
    _research_manager as _research_manager,
)
from brain_research.graph.nodes import (
    _research_memory_from_payload as _research_memory_from_payload,
)
from brain_research.graph.nodes import (
    _retain_supported_target_categories as _retain_supported_target_categories,
)
from brain_research.graph.nodes import (
    _robustness_agent as _robustness_agent,
)
from brain_research.graph.nodes import (
    _route_after_analyze as _route_after_analyze,
)
from brain_research.graph.nodes import (
    _route_after_dedupe as _route_after_dedupe,
)
from brain_research.graph.nodes import (
    _route_after_evaluation as _route_after_evaluation,
)
from brain_research.graph.nodes import (
    _route_after_expression as _route_after_expression,
)
from brain_research.graph.nodes import (
    _route_after_manager as _route_after_manager,
)
from brain_research.graph.nodes import (
    _route_after_optimize as _route_after_optimize,
)
from brain_research.graph.nodes import (
    _route_after_persist as _route_after_persist,
)
from brain_research.graph.nodes import (
    _route_after_policy as _route_after_policy,
)
from brain_research.graph.nodes import (
    _route_after_preflight as _route_after_preflight,
)
from brain_research.graph.nodes import (
    _route_after_promotion as _route_after_promotion,
)
from brain_research.graph.nodes import (
    _route_after_research as _route_after_research,
)
from brain_research.graph.nodes import (
    _route_after_research_decision as _route_after_research_decision,
)
from brain_research.graph.nodes import (
    _route_after_robustness as _route_after_robustness,
)
from brain_research.graph.nodes import (
    _route_after_screening_evaluate as _route_after_screening_evaluate,
)
from brain_research.graph.nodes import (
    _route_after_simulation as _route_after_simulation,
)
from brain_research.graph.nodes import (
    _route_after_static_validate as _route_after_static_validate,
)
from brain_research.graph.nodes import (
    _sanitize_fallback_hypothesis_statement as _sanitize_fallback_hypothesis_statement,
)
from brain_research.graph.nodes import (
    _scope_hypothesis_to_run as _scope_hypothesis_to_run,
)
from brain_research.graph.nodes import (
    _screening_evaluate as _screening_evaluate,
)
from brain_research.graph.nodes import (
    _screening_simulate as _screening_simulate,
)
from brain_research.graph.nodes import (
    _simulation_semantic_errors as _simulation_semantic_errors,
)
from brain_research.graph.nodes import (
    _static_validate as _static_validate,
)
from brain_research.graph.nodes import (
    _strip_backtest_numeric_anchors as _strip_backtest_numeric_anchors,
)
from brain_research.graph.nodes import (
    _submit_preflight_full as _submit_preflight_full,
)
from brain_research.graph.nodes import (
    _supply_reflection_next_actions as _supply_reflection_next_actions,
)
from brain_research.graph.nodes import (
    _sync_allocation_contract_with_hypothesis as _sync_allocation_contract_with_hypothesis,
)
from brain_research.graph.nodes import (
    _with_event as _with_event,
)
from brain_research.graph.nodes import (
    build_evaluation_reflection_feedback as build_evaluation_reflection_feedback,
)
from brain_research.graph.nodes import (
    logger as logger,
)
from brain_research.graph.nodes import (
    safe_candidate_id as safe_candidate_id,
)
from brain_research.graph.state import (
    GraphState as GraphState,
)
from brain_research.graph.state import (
    GraphStateModel as GraphStateModel,
)
from brain_research.graph.state import (
    bound_errors as bound_errors,
)
from brain_research.graph.state import (
    make_failure_context as make_failure_context,
)
from brain_research.graph.state import (
    make_terminal_summary as make_terminal_summary,
)
from brain_research.graph.state import (
    pipeline_mode_for_run as pipeline_mode_for_run,
)
from brain_research.graph.workflow import (
    _load_policy as _load_policy,
)
from brain_research.graph.workflow import (
    _reconcile as _reconcile,
)
from brain_research.graph.workflow import (
    _run_budget_expired as _run_budget_expired,
)
from brain_research.graph.workflow import (
    _simulation_operation_key as _simulation_operation_key,
)
from brain_research.graph.workflow import (
    _simulation_request_hash as _simulation_request_hash,
)
from brain_research.graph.workflow import (
    _submission_operation_key as _submission_operation_key,
)
from brain_research.persistence.runtime import (
    EmergencyStopError as EmergencyStopError,
)
from brain_research.persistence.runtime import (
    QuotaExceededError as QuotaExceededError,
)
from brain_research.persistence.runtime import (
    RunPausedError as RunPausedError,
)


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
    optimizer_engine: AlphaOptimizerEngine | None = None,
    enable_screening: bool = False,
    screening_policy: ScreeningEvaluationPolicy | None = None,
    llm_client: Any | None = None,
) -> Any:
    """Compile the complete closed-loop autonomous alpha research workflow."""
    store = submission_store or InMemorySubmissionStore()
    selected_catalog = resolve_active_catalog(catalog)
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
        cast(
            Any,
            traced_graph_node("hypothesis_agent", "agent")(
                lambda s: _hypothesis_agent(s, llm_client=llm_client)
            ),
        ),
    )
    from brain_research.graph.nodes.cartography_nodes import _data_cartographer_agent

    builder.add_node(
        "data_cartographer_agent",
        cast(
            Any,
            traced_graph_node("data_cartographer_agent", "agent")(
                lambda s: _data_cartographer_agent(llm_client=llm_client)(s)
            ),
        ),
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
        cast(
            Any,
            traced_graph_node("dedupe", "span")(
                _dedupe(duplicate_check, persist=persist)
            ),
        ),
    )
    builder.add_node(
        "screening_simulate",
        cast(
            Any,
            traced_graph_node("screening_simulate", "agent")(
                _screening_simulate(browser)
            ),
        ),
    )
    builder.add_node(
        "screening_evaluate",
        cast(
            Any,
            traced_graph_node("screening_evaluate", "agent")(
                _screening_evaluate(screening_policy)
            ),
        ),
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
                lambda state: _evaluate(state, evaluation_agent, browser=browser)
            ),
        ),
    )
    builder.add_node(
        "analyze",
        cast(Any, traced_graph_node("analyze", "agent")(_analyze_node(generator))),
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
        "optimize_agent",
        cast(
            Any,
            traced_graph_node("optimize_agent", "agent")(
                _optimize_agent(
                    browser,
                    optimizer_engine,
                    selected_catalog,
                    modeler=getattr(alpha_agent, "modeler", None)
                    if alpha_agent
                    else None,
                    alpha_agent=alpha_agent,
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
                _promotion_agent(portfolio_intelligence, promotion_service, store)
            ),
        ),
    )
    builder.add_node(
        "submit_preflight",
        cast(
            Any,
            traced_graph_node("submit_preflight", "span")(
                _make_submit_preflight_node(store)
            ),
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
            "expression_agent": "expression_agent",
            "hypothesis_agent": "hypothesis_agent",
            "robustness_agent": "robustness_agent",
            "submit_preflight": "submit_preflight",
            "static_validate": "static_validate",
            "persist_memory": "persist_memory",
        },
    )
    builder.add_edge("hypothesis_agent", "data_cartographer_agent")
    builder.add_conditional_edges(
        "data_cartographer_agent",
        lambda state: (
            "persist_memory" if state.get("status") == "BLOCKED" else "planner_agent"
        ),
        {"persist_memory": "persist_memory", "planner_agent": "planner_agent"},
    )
    from brain_research.application.cartography_context import (
        cartography_context_identity,
    )

    def route_after_planner(state: GraphState) -> str:
        current = GraphStateModel.from_state(state)
        if current.status.value == "BLOCKED":
            return "persist_memory"
        if current.cartography_context_hash and current.current_hypothesis is not None:
            expected = cartography_context_identity(
                current.current_hypothesis,
                current.hypothesis_card,
                resolve_active_catalog(current.catalog),
                current.simulation_settings,
                [*current.excluded_field_names, *current.quarantined_fields],
            )
            if expected != current.cartography_context_hash:
                return "data_cartographer_agent"
        return "expression_agent"

    builder.add_conditional_edges(
        "planner_agent",
        route_after_planner,
        {
            "persist_memory": "persist_memory",
            "expression_agent": "expression_agent",
            "data_cartographer_agent": "data_cartographer_agent",
        },
    )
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
        lambda state: _route_after_dedupe(state, force_screening=enable_screening),
        {
            "screening_simulate": "screening_simulate",
            "browser_simulate": "browser_simulate",
            "persist_memory": "persist_memory",
        },
    )
    builder.add_edge("screening_simulate", "screening_evaluate")
    builder.add_conditional_edges(
        "screening_evaluate",
        _route_after_screening_evaluate,
        {
            "browser_simulate": "browser_simulate",
            "persist_memory": "persist_memory",
        },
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
            "persist_memory": "persist_memory",
        },
    )
    builder.add_conditional_edges(
        "research_decision",
        _route_after_research_decision,
        {
            "expression_agent": "expression_agent",
            "optimize_agent": "optimize_agent",
            "robustness_agent": "robustness_agent",
            "promotion_agent": "promotion_agent",
            "submit_preflight": "submit_preflight",
            "static_validate": "static_validate",
            "hypothesis_agent": "hypothesis_agent",
            "research_agent": "research_agent",
            "data_cartographer_agent": "data_cartographer_agent",
            "persist_memory": "persist_memory",
        },
    )
    builder.add_conditional_edges(
        "optimize_agent",
        _route_after_optimize,
        {
            "robustness_agent": "robustness_agent",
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
            "research_agent": "research_agent",
            "expression_agent": "expression_agent",
            "research_decision": "research_decision",
            END: END,
        },
    )

    return builder.compile(checkpointer=checkpointer)
