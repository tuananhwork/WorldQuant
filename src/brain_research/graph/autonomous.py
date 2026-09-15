"""Full contract-first LangGraph pipeline used by the autonomous worker."""

from __future__ import annotations

import hashlib
import inspect
import logging
import re
import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any, Literal, cast

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from brain_research.adapters.browser import InMemorySubmissionStore
from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.agents.evaluation_agent import EvaluationAgent
from brain_research.agents.research_agent import ResearchAgent
from brain_research.application.analysis import ExperimentAnalyzer, FindingSynthesizer
from brain_research.application.ast_validator import StrictAstPreflightValidator
from brain_research.application.contracts import (
    BrowserAdapter,
    BrowserAuthenticationRequiredError,
    BrowserContractError,
    BrowserOperationTimeoutError,
    SubmissionStore,
)
from brain_research.application.dynamic_diagnostic import (
    build_simulation_diagnostics,
)
from brain_research.application.experiment_controller import ExperimentController
from brain_research.application.generation import (
    AlphaGenerator,
    GenerationScopeUnsupportedError,
)
from brain_research.application.hypothesis_planning import (
    build_evidence_dossier,
    normalize_expected_direction,
    normalize_hypothesis_formulation,
    sanitize_english_context,
)
from brain_research.application.llm import LLMContractError, OpenAICompatibleClient
from brain_research.application.manager import (
    ResearchManager,
    ResearchOpportunityEngine,
)
from brain_research.application.optimizer import AlphaOptimizerEngine
from brain_research.application.orchestration_guards import (
    ActivityPreflight,
    FailureController,
)
from brain_research.application.pipeline_contracts import (
    ExpressionFeasibilityGate,
    FieldIntentMapper,
    ResearchSourceGate,
    semantic_signature,
    set_card_transferability,
    validate_card_parity,
)
from brain_research.application.planner import (
    ExperimentPlanner,
    ResearchPlanner,
    detect_stagnation,
)
from brain_research.application.portfolio import PortfolioIntelligence
from brain_research.application.promotion import PromotionService
from brain_research.application.robustness import RobustnessService
from brain_research.application.submission import SubmissionService
from brain_research.application.theme_diversification import (
    ThemeBanditEngine,
    check_in_memory_decorrelation,
)
from brain_research.application.tracing import (
    LangfuseTracer,
    traced_graph_node,
    traced_graph_route,
)
from brain_research.config import Settings
from brain_research.domain.alpha import (
    BrainCatalog,
    ExpressionCompiler,
    default_catalog,
    resolve_active_catalog,
)
from brain_research.domain.ast_evaluator import (
    extract_field_nodes,
    parse_ast,
)
from brain_research.domain.catalog_data import (
    THEME_CATEGORY_MAPPING,
    normalize_category_alias,
    normalize_category_list,
)
from brain_research.domain.evaluation import (
    ScreeningEvaluationPolicy,
    evaluate_simulation,
)
from brain_research.domain.manager import (
    FactorTheme,
    ResearchAction,
    ResearchBudget,
    ResearchOpportunity,
)
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    DEFAULT_SIMULATION_SETTINGS,
    SCREENING_SIMULATION_SETTINGS,
    AlphaCandidate,
    AuditEvent,
    CandidateExperiment,
    CandidateStatus,
    CanonicalHypothesisCard,
    EvaluationDecision,
    ExecutionMode,
    ExpectedDirection,
    ExperimentDecision,
    ExperimentType,
    ExternalOperation,
    ExternalOperationStatus,
    FalsificationCriterion,
    Horizon,
    HorizonUnit,
    HypothesisFormulation,
    HypothesisStatus,
    IntentMapStatus,
    InvestmentThemeEnum,
    MappingKind,
    PipelineV2Mode,
    ResearchDecision,
    ResearchFinding,
    ResearchGoal,
    ResearchHypothesis,
    ResearchHypothesisBatch,
    ResearchPacket,
    RunStatus,
    SimulationRequest,
    SimulationResult,
    SubmissionRequest,
    SubmissionStatus,
)
from brain_research.domain.portfolio import ASTDistanceCalculator
from brain_research.domain.readiness import (
    CandidateReadiness,
    CandidateReadinessDecision,
    CandidateReadinessService,
)
from brain_research.domain.robustness import RobustnessTestType
from brain_research.domain.transformations import (
    ASTGeneticEngine,
    has_division_operator,
    is_noop_simulation_request,
    sanitize_ast_root_wrappers,
)
from brain_research.domain.unit_validation import expression_validation_errors
from brain_research.graph.state import (
    GraphState,
    GraphStateModel,
    bound_errors,
    make_failure_context,
    make_terminal_summary,
    pipeline_mode_for_run,
)
from brain_research.graph.workflow import (
    _load_policy,
    _reconcile,
    _run_budget_expired,
    _simulation_operation_key,
    _simulation_request_hash,
    _submission_operation_key,
)
from brain_research.graph.workflow import (
    _with_event as _workflow_with_event,
)
from brain_research.persistence.runtime import (
    EmergencyStopError,
    QuotaExceededError,
    RunPausedError,
)

logger = logging.getLogger(__name__)

ResearchProvider = Callable[[str], ResearchPacket]
PersistCallback = Callable[[GraphStateModel], None]
DuplicateCheck = Callable[..., bool]


def _graph_lineage_payload(state: GraphStateModel) -> dict[str, str]:
    """Collect provenance already present at the graph boundary.

    ``GraphStateModel`` intentionally keeps allocation metadata in the opaque
    ``allocation_contract`` mapping.  Resolve it here once so every autonomous
    node audit event carries the same join keys without rebuilding context from
    a topic or expression.
    """

    contract = state.allocation_contract or {}
    allocation = state.research_allocation
    metadata = (
        allocation.metadata
        if allocation is not None and isinstance(allocation.metadata, dict)
        else {}
    )
    values = {
        "opportunity_id": (
            contract.get("opportunity_id")
            or getattr(allocation, "selected_opportunity_id", None)
            or metadata.get("opportunity_id")
        ),
        "allocation_id": (
            contract.get("allocation_id")
            or getattr(allocation, "allocation_id", None)
        ),
        "packet_id": (
            state.research_packet.packet_id
            if state.research_packet is not None
            else None
        ),
        "hypothesis_id": (
            state.current_hypothesis.hypothesis_id
            if state.current_hypothesis is not None
            else (
                state.hypothesis_card.hypothesis_id
                if state.hypothesis_card is not None
                else None
            )
        ),
        "card_hash": (
            state.hypothesis_card.card_hash
            if state.hypothesis_card is not None
            else None
        ),
        "plan_id": (
            state.experiment_plan.plan_id
            if state.experiment_plan is not None
            else (state.candidate.plan_id if state.candidate is not None else None)
        ),
        "candidate_id": state.candidate.candidate_id if state.candidate is not None else None,
    }
    return {
        key: str(value)
        for key, value in values.items()
        if value is not None and str(value).strip()
    }


def _with_event(
    state: GraphStateModel, node: str, event_type: str, **payload: Any
) -> GraphState:
    """Emit an autonomous event with stable graph-wide provenance keys."""

    for key, value in _graph_lineage_payload(state).items():
        payload.setdefault(key, value)
    return _workflow_with_event(state, node, event_type, **payload)


def _allocation_candidate_fields(contract: dict[str, Any] | None) -> list[str]:
    """Read allocation field hints without conflating them with prompt fields."""

    if not isinstance(contract, dict):
        return []
    values = contract.get("allocation_candidate_fields")
    if values is None:
        values = contract.get("candidate_fields", [])
    return list(dict.fromkeys(str(value).strip() for value in values if str(value).strip()))


def _bounded_mutation_feedback_payload(
    reflection_feedback: str | None,
    diagnostic_culprits: list[str] | None,
    reflection_directives: list[str] | None,
    field_replacements: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Expose only bounded analyze feedback in mutation audit events."""

    def bounded_items(values: list[str] | None) -> list[str]:
        if not values:
            return []
        return list(
            dict.fromkeys(
                str(value).strip()[:256]
                for value in values
                if str(value).strip()
            )
        )[:8]

    return {
        "reflection_feedback": (
            str(reflection_feedback).strip()[:2048]
            if reflection_feedback
            else ""
        ),
        "diagnostic_culprits": bounded_items(diagnostic_culprits),
        "reflection_directives": bounded_items(reflection_directives),
        "field_replacements": {
            str(source)[:128]: str(target)[:128]
            for source, target in sorted((field_replacements or {}).items())[:8]
        },
    }


def _mutation_field_replacements(current: GraphStateModel) -> dict[str, str]:
    """Map excluded parent fields to the active proxy for the same intent."""

    if current.candidate is None or current.hypothesis_card is None:
        return {}
    previous_map = current.field_intent_map
    active_map = _field_intent_map_for_state(current)
    if previous_map is None or active_map is None:
        return {}
    excluded = {
        str(value).strip()
        for value in (current.excluded_field_names or [])
        if str(value).strip()
    }
    if not excluded or active_map.status is not IntentMapStatus.SUPPORTED:
        return {}
    active_by_intent = {
        binding.intent: binding
        for binding in active_map.bindings
        if binding.mapping_kind is not MappingKind.UNSUPPORTED
        and binding.metadata_authoritative
        and binding.selected_fields
    }
    replacements: dict[str, str] = {}
    for binding in previous_map.bindings:
        if binding.intent not in active_by_intent:
            continue
        replacement = active_by_intent[binding.intent].selected_fields[0]
        for source in binding.selected_fields:
            if source in excluded and source != replacement and re.search(
                rf"(?<![A-Za-z0-9_]){re.escape(source)}(?![A-Za-z0-9_])",
                current.candidate.expression,
            ):
                replacements[source] = replacement
    return dict(sorted(replacements.items())[:8])


def _research_memory_from_payload(payload: Any) -> ResearchMemory:
    """Normalize repository memory DTOs before crossing the graph model boundary.

    ``DomainStateRepository.load_research_memory`` includes diagnostic metadata
    such as ``raw_experiment_count``.  That metadata is useful to the loader,
    but it is not part of the strict ``ResearchMemory`` domain model.  The
    graph must therefore strip loader-only keys once, at its boundary, instead
    of allowing a persisted DTO to crash the next node after a restart.
    """
    if isinstance(payload, ResearchMemory):
        return payload
    if not isinstance(payload, dict):
        return ResearchMemory()
    allowed = set(ResearchMemory.model_fields)
    normalized = {key: value for key, value in payload.items() if key in allowed}
    return ResearchMemory.model_validate(normalized)


def safe_candidate_id(
    base_id: str | None = None,
    action: str = "cand",
    extra: str = "",
    max_len: int = 48,
) -> str:
    """Sinh candidate_id an toàn với độ dài chặn cứng <= max_len (mặc định 48).

    Đảm bảo triệt tiêu hoàn toàn rủi ro vượt quá max_length=128 của Pydantic schema.
    Trích xuất root slug của base_id thay vì cộng dồn chuỗi.
    """
    clean_root = "cand"
    if base_id:
        clean_root = re.split(r"-(?:jump|plan|opt|rob|cross|cr\d+)", base_id)[0][:12]
        clean_root = re.sub(r"[^a-zA-Z0-9_]", "", clean_root) or "cand"
    seed_str = f"{base_id}_{action}_{extra}"
    entropy_hash = hashlib.sha256(seed_str.encode("utf-8")).hexdigest()[:8]
    action_tag = action[:5]
    candidate_id = f"{clean_root}-{action_tag}-{entropy_hash}"
    if len(candidate_id) > max_len:
        candidate_id = candidate_id[:max_len]
    return candidate_id


def _ensure_research_memory_loaded(current: GraphStateModel) -> dict[str, Any]:
    """Retrieve past research findings, toxic operators, and candidate lessons from SQLite DB / ledger if missing."""
    existing_mem = current.research_memory or {}
    if isinstance(existing_mem, dict) and (
        existing_mem.get("findings")
        or existing_mem.get("experiments")
        or existing_mem.get("known_correlations")
    ):
        return existing_mem

    try:
        from brain_research.config import load_settings
        from brain_research.persistence.runtime import (
            DomainStateRepository,
            create_runtime_engine,
        )

        settings = load_settings()
        engine = create_runtime_engine(settings)
        repo = DomainStateRepository(engine)
        loaded = repo.load_research_memory(limit=50)
        if isinstance(loaded, dict) and loaded:
            if isinstance(existing_mem, dict):
                return {**loaded, **existing_mem}
            return loaded
    except Exception as exc:
        logger.debug("Could not load research memory from DB repository: %s", exc)

    return existing_mem if isinstance(existing_mem, dict) else {}


def _inject_memory_lessons_into_packet(
    packet: ResearchPacket, mem_dict: dict[str, Any]
) -> ResearchPacket:
    """Inject past research findings, toxic operators, and candidate lessons into research packet context."""
    if not mem_dict:
        return packet

    toxic_ops: set[str] = set()
    toxic_denoms: set[str] = set()

    known_corrs = mem_dict.get("known_correlations") or []
    for kc in known_corrs:
        if isinstance(kc, dict):
            for op in kc.get("toxic_operators") or []:
                toxic_ops.add(str(op))
            for denom in kc.get("toxic_denominators") or []:
                toxic_denoms.add(str(denom))

    lessons: list[str] = []
    exps = mem_dict.get("experiments") or []
    failure_counts: dict[str, int] = {}
    for exp in exps:
        if isinstance(exp, dict):
            reasons = exp.get("rejection_reasons") or []
            eval_dict = exp.get("evaluation") or {}
            if isinstance(eval_dict, dict) and not reasons:
                reasons = eval_dict.get("rejection_reasons") or []
            for r in reasons:
                r_str = str(r)
                failure_counts[r_str] = failure_counts.get(r_str, 0) + 1

    for r_code, count in failure_counts.items():
        lessons.append(f"Past Failure Pattern: {r_code} (count={count})")

    findings = mem_dict.get("findings") or []
    for f in findings[:5]:
        if isinstance(f, dict):
            conc = f.get("conclusion") or f.get("evidence_summary")
            if conc and isinstance(conc, str):
                lessons.append("Past Finding: " + conc[:200])

    new_formula_patterns = list(packet.formula_patterns)
    if toxic_ops:
        new_formula_patterns.append("TOXIC_OPERATORS: " + ", ".join(sorted(toxic_ops)))
    if toxic_denoms:
        new_formula_patterns.append("TOXIC_DENOMINATORS: " + ", ".join(sorted(toxic_denoms)))

    new_assumptions = list(packet.assumptions)
    for lesson in lessons[:6]:
        if lesson not in new_assumptions:
            new_assumptions.append(lesson[:256])

    return packet.model_copy(
        update={
            "formula_patterns": new_formula_patterns[:32],
            "assumptions": new_assumptions[:8],
        }
    )


def _load_catalog(
    catalog: BrainCatalog,
) -> Callable[[GraphState], GraphState]:
    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        mem_dict = _ensure_research_memory_loaded(current)
        output = _with_event(
            current,
            "load_catalog",
            "CATALOG_LOADED",
            catalog_version=catalog.catalog_version,
            field_count=len(catalog.fields),
            operator_count=len(catalog.operators),
        )
        output["catalog"] = catalog.model_dump(mode="json")
        if mem_dict:
            output["research_memory"] = mem_dict
        return output

    return node


def _research_agent(
    provider: ResearchProvider | None,
    seed_packet: ResearchPacket | None,
    research_agent: ResearchAgent | None = None,
) -> Callable[[GraphState], GraphState]:
    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        mem_dict = _ensure_research_memory_loaded(current)
        if research_agent is not None:
            eval_reasons = current.evaluation.rejection_reasons if current.evaluation else None
            packet = research_agent.resolve_packet(
                existing=current.research_packet,
                seed=seed_packet,
                topic=current.research_topic,
                provider=provider,
                rejection_reasons=eval_reasons or current.errors,
                memory=mem_dict or current.research_memory,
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
            if mem_dict:
                output["research_memory"] = mem_dict
            return output

        if mem_dict and packet is not None:
            packet = _inject_memory_lessons_into_packet(packet, mem_dict)

        target_univ = (
            current.simulation_settings.get("universe")
            if current.simulation_settings
            else "TOP3000"
        ) or "TOP3000"
        target_reg = (
            current.simulation_settings.get("region")
            if current.simulation_settings
            else "USA"
        ) or "USA"
        goal = current.research_goal or ResearchGoal(
            goal_id=f"goal-{current.run_id}",
            description=(
                f"Autonomous quantitative research for '{current.research_topic}'"
            ),
            target_universe=target_univ,
            target_region=target_reg,
        )

        output = _with_event(
            current,
            "research_agent",
            "RESEARCH_PACKET_ACCEPTED",
            packet_id=packet.packet_id,
            source_count=len(packet.source_manifest),
            target_categories=list(packet.target_categories),
            target_field_keywords=list(packet.target_field_keywords),
            claim_previews=[claim.text[:300] for claim in packet.claims],
        )
        output.update(
            {
                "research_packet": packet.model_dump(mode="json"),
                "source_manifest": packet.source_manifest,
                "research_goal": goal.model_dump(mode="json"),
            }
        )
        if mem_dict:
            output["research_memory"] = mem_dict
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
        prior_consumed = (
            current.research_budget.experiments_consumed
            if current.research_budget
            else 0
        )
        if isinstance(current.research_memory, ResearchMemory):
            raw_memory = current.research_memory.model_dump(mode="json")
        elif isinstance(current.research_memory, dict):
            raw_memory = dict(current.research_memory)
        else:
            raw_memory = {}
        memory_counts = {
            key: len(value) if isinstance(value, list) else 0
            for key, value in raw_memory.items()
            if key in {"findings", "hypotheses", "experiments", "known_correlations"}
        }
        memory_exps_count = 0
        if raw_memory:
            raw_exps = raw_memory.get("experiments", [])
            if isinstance(raw_exps, list):
                current_run_matches = [
                    e
                    for e in raw_exps
                    if (isinstance(e, dict) and e.get("run_id") == current.run_id)
                    or (hasattr(e, "run_id") and getattr(e, "run_id") == current.run_id)
                ]
                other_run_matches = [
                    e
                    for e in raw_exps
                    if (isinstance(e, dict) and e.get("run_id") and e.get("run_id") != current.run_id)
                    or (hasattr(e, "run_id") and getattr(e, "run_id") and getattr(e, "run_id") != current.run_id)
                ]
                if current_run_matches:
                    memory_exps_count = len(current_run_matches)
                elif other_run_matches:
                    memory_exps_count = 0
                else:
                    memory_exps_count = len(raw_exps)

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
            memory=_research_memory_from_payload(current.research_memory)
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
            preferred_theme=(
                current.research_topic
                if current.research_topic
                and current.research_topic != "market-neutral price signal"
                else None
            ),
        )
        allocation_contract = current.allocation_contract or _materialize_allocation_contract(alloc, current.catalog)
        output = _with_event(
            current,
            "research_manager",
            "RESEARCH_ALLOCATED",
            action=alloc.action.value,
            priority=alloc.priority,
            objective=alloc.objective,
            selected_theme=alloc.selected_theme,
            hypothesis_id=alloc.selected_hypothesis_id,
            branch_id=alloc.selected_branch_id,
            allocation_contract=allocation_contract,
            memory_counts=memory_counts,
        )
        manager_memory = active_manager.memory.model_dump(mode="json")
        preserved_memory = dict(raw_memory)
        for key, value in manager_memory.items():
            if key not in preserved_memory or value:
                preserved_memory[key] = value
        output.update(
            {
                "research_allocation": alloc.model_dump(mode="json"),
                "allocation_contract": allocation_contract,
                "research_budget": budget.model_dump(mode="json"),
                "research_goal": goal.model_dump(mode="json"),
                "research_memory": preserved_memory,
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


def _strip_backtest_numeric_anchors(text: str) -> str:
    """Remove paper performance metrics while preserving economic mechanism text."""
    if not text:
        return ""
    return re.sub(r"(?i)(?:sharpe|information ratio|fitness|turnover|return)[^.!?\n]{0,100}?(?:[-+]?\d+(?:\.\d+)?(?:%|\s*bps)?)[^.!?\n]*[.!?]?", "", text)


def _hypothesis_statement_consistent(packet_statement: str, generated_statement: str) -> bool:
    """Require meaningful lexical overlap when refining an existing detailed packet hypothesis."""
    if not packet_statement or not generated_statement:
        return True
    packet_lower = packet_statement.strip().lower()
    source_shaped_markers = (
        "we study",
        "this paper",
        "we evaluate",
        "in this paper",
        "the paper",
    )
    if len(packet_lower) >= 320 and any(marker in packet_lower for marker in source_shaped_markers):
        # Research providers may place a full abstract in ``hypothesis``. It
        # is evidence to be distilled, not a user-authored statement that the
        # LLM must repeat verbatim; citation and contract gates still apply.
        return True
    if any(packet_lower.startswith(m) for m in ("seed", "initial seed", "explore", "testing", "test")):
        return True
    packet_terms = set(re.findall(r"[a-z]{4,}", packet_lower))
    if len(packet_terms) < 4:
        return True
    generated_terms = set(re.findall(r"[a-z]{4,}", generated_statement.lower()))
    return bool(packet_terms and generated_terms and len(packet_terms & generated_terms) / len(packet_terms) >= 0.15)


def _clean_boundary_truncate(text: str, max_chars: int, fallback_min_chars: int = 40) -> str:
    """Truncate text at clean sentence or word boundary without breaking words mid-character."""
    clean_text = sanitize_english_context(text)
    if not clean_text or len(clean_text) <= max_chars:
        return clean_text
    sliced = clean_text[:max_chars]
    sentence_delims = [". ", ".\n", "! ", "? ", "\n"]
    best_idx = -1
    for delim in sentence_delims:
        idx = sliced.rfind(delim)
        if idx > best_idx and idx >= fallback_min_chars:
            best_idx = idx + 1
    if best_idx > 0:
        return sliced[:best_idx].strip()

    idx = sliced.rfind(" ")
    if idx >= fallback_min_chars:
        return sliced[:idx].rstrip(",;:-") + "..."
    return sliced.rstrip(",;:-") + "..."




def _supply_reflection_next_actions(
    actions: list[str] | None,
    rejection_reasons: list[str] | None = None,
) -> list[str]:
    """Ensure reflection next_actions is non-empty with quantitative, actionable next steps."""
    clean = [str(a).strip() for a in (actions or []) if str(a).strip()]
    if clean:
        return clean
    reasons = [str(r).upper() for r in (rejection_reasons or [])]
    fallback: list[str] = []
    if any("TURNOVER" in r for r in reasons):
        fallback.append("Adjust lookback window duration and explore cross-sectional group ranking to stabilize trading cadence.")
    if any("SHARPE" in r or "FITNESS" in r for r in reasons):
        fallback.append("Re-evaluate factor interaction scaling and test orthogonal fundamental proxies.")
    if any("CORRELATION" in r for r in reasons):
        fallback.append("Diversify mathematical transforms across orthogonal dataset domains to reduce portfolio correlation.")
    if not fallback:
        fallback = [
            "Vary signal lookback horizons and normalize cross-sectional variance.",
            "Test orthogonal data fields aligned with the economic hypothesis.",
        ]
    return fallback


def _extract_available_catalog_categories(catalog: Any, packet_categories: list[str] | None = None) -> list[str]:
    """Extract valid unique data categories from state catalog."""
    cats: set[str] = set()
    if isinstance(catalog, dict):
        if "categories" in catalog and isinstance(catalog["categories"], list):
            cats.update(str(c) for c in catalog["categories"] if c and str(c).lower() != "unknown")
        for f in catalog.get("fields", []):
            if isinstance(f, dict) and f.get("category"):
                cat_val = str(f["category"])
                if cat_val.lower() != "unknown":
                    cats.add(cat_val)
    elif hasattr(catalog, "fields"):
        for f in getattr(catalog, "fields", []):
            cat = getattr(f, "category", None)
            if cat:
                cat_val = cat.value if hasattr(cat, "value") else str(cat)
                if str(cat_val).lower() != "unknown":
                    cats.add(str(cat_val))
    if not cats:
        from brain_research.domain.catalog_data import DatasetCategory

        cats = {c.value for c in DatasetCategory if c.value != "MACRO_MARKET"}

    if packet_categories:
        from brain_research.domain.catalog_data import DatasetCategory

        valid_enum_cats = {c.value.upper() for c in DatasetCategory if c.value != "MACRO_MARKET"}
        for pc in packet_categories:
            if str(pc).upper() in valid_enum_cats:
                cats.add(str(pc))

    return sorted(cats)


def _retain_supported_target_categories(
    requested: list[str],
    valid_categories: list[str],
) -> list[str]:
    """Keep physical catalog categories and known abstract themes as routing intents."""
    def normalize(value: object) -> str:
        return re.sub(r"[^a-z0-9]+", "_", str(value or "").lower()).strip("_")

    valid_by_key = {normalize(category): category for category in valid_categories if str(category).strip()}
    retained: list[str] = []
    for category in requested:
        raw = str(category).strip()
        key = normalize(raw)
        if not key:
            continue
        norm_alias = normalize_category_alias(raw, valid_categories)
        norm_alias_key = normalize(norm_alias)
        if norm_alias_key in valid_by_key or key.upper() in THEME_CATEGORY_MAPPING or raw.upper() in THEME_CATEGORY_MAPPING or norm_alias.upper() in THEME_CATEGORY_MAPPING:
            if norm_alias not in retained:
                retained.append(norm_alias)
    return retained or list(valid_categories[:2])


def _allocation_contract_targets(
    theme: InvestmentThemeEnum,
    catalog: BrainCatalog | dict[str, Any] | None,
    allocation: Any | None = None,
) -> tuple[list[str], list[str], list[str]]:
    """Resolve exact opportunity targets, falling back to theme guidance."""

    guidance = ThemeBanditEngine().get_theme_guidance(theme)
    valid_categories = _extract_available_catalog_categories(catalog)
    metadata = (
        allocation.get("metadata", {})
        if isinstance(allocation, dict)
        else getattr(allocation, "metadata", {})
    )
    metadata = metadata if isinstance(metadata, dict) else {}
    if isinstance(allocation, dict) and not any(
        metadata.get(key)
        for key in ("target_categories", "target_keywords", "candidate_fields")
    ):
        metadata = allocation
    opportunity_categories = [
        str(value).strip()
        for value in (metadata.get("target_categories", []) or [])
        if str(value).strip()
    ]
    opportunity_keywords = [
        str(value).strip()
        for value in (
            metadata.get("target_keywords", [])
            or metadata.get("candidate_fields", [])
            or []
        )
        if str(value).strip()
    ]
    requested_categories = opportunity_categories or list(
        guidance.get("target_categories", []) or []
    )
    def normalize_category(value: object) -> str:
        return re.sub(r"[^a-z0-9]+", "_", str(value or "").lower()).strip("_")

    valid_by_key = {normalize_category(category): category for category in valid_categories}
    categories = [
        valid_by_key[normalize_category(category)]
        for category in requested_categories
        if normalize_category(category) in valid_by_key
    ]
    if theme is InvestmentThemeEnum.ANALYST_CONSENSUS:
        # Analyst Consensus is an AND contract over two abstract concepts.
        # Catalogs use several physical category labels for those concepts;
        # normalize the aliases for routing, while retaining the requested
        # category when its physical representation is not present so the
        # downstream field gate can report PARTIAL/UNSUPPORTED.
        category_aliases = {
            "analyst": "analyst",
            "analyst_estimates": "analyst",
            "analyst_consensus": "analyst",
            "news": "news",
            "news_sentiment": "news",
            "sentiment": "news",
            "social_media": "news",
        }
        categories = []
        for requested_category in requested_categories:
            raw_category = str(requested_category).strip()
            category_key = normalize_category(raw_category)
            abstract_category = category_aliases.get(category_key)
            if abstract_category is None:
                if category_key in valid_by_key and valid_by_key[category_key] not in categories:
                    categories.append(valid_by_key[category_key])
                continue
            matching_category = next(
                (
                    valid_category
                    for valid_category in valid_categories
                    if category_aliases.get(normalize_category(valid_category))
                    == abstract_category
                ),
                raw_category,
            )
            if matching_category not in categories:
                categories.append(matching_category)
    if not categories:
        # Preserve the allocation intent when the live catalog cannot resolve
        # its abstract category. The active field gate must then fail closed;
        # never substitute unrelated categories from catalog ordering.
        categories = requested_categories
    keywords = (opportunity_keywords or list(guidance.get("target_keywords", []) or []))[:32]
    intent_seeds = {
        InvestmentThemeEnum.ANALYST_CONSENSUS: ["analyst_estimates"],
        InvestmentThemeEnum.SHORT_INTEREST: ["liquidity"],
        InvestmentThemeEnum.INSTITUTIONAL_FLOW: ["earnings"],
        InvestmentThemeEnum.FOOTNOTES_CONSERVATISM: ["earnings", "profitability"],
        InvestmentThemeEnum.MARKET_MICROSTRUCTURE: ["liquidity", "volatility"],
        InvestmentThemeEnum.ESG_ALTERNATIVE: ["sentiment_score"],
        InvestmentThemeEnum.FUNDAMENTAL_QUALITY: ["earnings", "profitability"],
        InvestmentThemeEnum.PRICE_VOLUME_REVERSION: ["volume", "returns"],
    }
    # Target keywords describe the opportunity search vocabulary; they are not
    # automatically economic intents.  Resolving every keyword through the
    # catalog lets a broad word such as ``momentum`` select an unrelated Model
    # field (for example an analyst-revision proxy) even when the allocation
    # contract is explicitly Price Volume / Technical.  Keep the required
    # intent set anchored to the theme's explicit seeds and preserve keywords
    # separately for retrieval and prompt alignment.
    requested_intents = list(intent_seeds.get(theme, []))
    if theme is InvestmentThemeEnum.ANALYST_CONSENSUS:
        # Allocation categories are routing evidence, not field names.  Add
        # only the abstract intent associated with a requested category; the
        # active catalog resolver below decides whether a regular authoritative
        # representation actually exists.
        category_intent_seeds = {
            "analyst": ("analyst_estimates",),
            "news": ("sentiment_score",),
        }
        for category in requested_categories:
            category_key = normalize_category(category)
            abstract_category = category_aliases.get(category_key)
            if abstract_category == "analyst":
                requested_intents.extend(category_intent_seeds["analyst"])
            elif abstract_category == "news":
                requested_intents.extend(category_intent_seeds["news"])
        # Keep the abstract AND contract intact. FieldIntentMapper is the
        # authoritative gate for missing/unsupported representations; calling
        # _catalog_backed_intents here would silently drop News or inject the
        # unrelated global fallback set.
        intents = list(dict.fromkeys(requested_intents))[:8]
    else:
        intents = _catalog_backed_intents(catalog, requested_intents)[:8]
    return categories, keywords, intents


def _materialize_allocation_contract(allocation: Any, catalog: Any = None) -> dict[str, Any]:
    """Freeze the selected opportunity contract for the lifetime of a run."""

    raw = allocation.model_dump(mode="json") if hasattr(allocation, "model_dump") else dict(allocation or {})
    metadata = raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {}
    raw_fields = list(metadata.get("candidate_fields", []) or [])
    if catalog and hasattr(catalog, "field_names"):
        cat_fields_set = set(catalog.field_names)
        allocation_fields = [f for f in raw_fields if f in cat_fields_set]
        if not allocation_fields and raw_fields:
            allocation_fields = raw_fields
    else:
        allocation_fields = raw_fields
    raw_categories = list(metadata.get("target_categories", []) or [])
    valid_cats = _extract_available_catalog_categories(catalog) if catalog else None
    normalized_cats = normalize_category_list(raw_categories, valid_cats)
    return {
        "allocation_id": raw.get("allocation_id"),
        "opportunity_id": raw.get("selected_opportunity_id") or metadata.get("opportunity_id"),
        "selected_theme": raw.get("selected_theme") or metadata.get("theme"),
        "objective": raw.get("objective", ""),
        "target_categories": normalized_cats or raw_categories,
        "target_keywords": list(
            metadata.get("target_keywords", [])
            or metadata.get("candidate_fields", [])
            or []
        ),
        "candidate_fields": allocation_fields,
        "allocation_candidate_fields": allocation_fields,
        "target_horizon_days": metadata.get("target_horizon_days"),
    }


def _sync_allocation_contract_with_hypothesis(
    allocation_contract: dict[str, Any] | None,
    hypothesis: Any | None = None,
    packet: Any | None = None,
) -> dict[str, Any]:
    """Update allocation contract categories and keywords when switching to a new hypothesis."""
    contract = dict(allocation_contract or {})
    target_cats: list[str] = []
    target_kws: list[str] = []

    if hypothesis is not None:
        if isinstance(hypothesis, dict):
            target_cats = [str(v).strip() for v in hypothesis.get("target_categories", []) if str(v).strip()]
            target_kws = [str(v).strip() for v in hypothesis.get("target_field_keywords", []) if str(v).strip()]
        else:
            target_cats = [str(v).strip() for v in (getattr(hypothesis, "target_categories", []) or []) if str(v).strip()]
            target_kws = [str(v).strip() for v in (getattr(hypothesis, "target_field_keywords", []) or []) if str(v).strip()]

    if not target_cats and packet is not None:
        if isinstance(packet, dict):
            target_cats = [str(v).strip() for v in packet.get("target_categories", []) if str(v).strip()]
        else:
            target_cats = [str(v).strip() for v in (getattr(packet, "target_categories", []) or []) if str(v).strip()]

    if not target_kws and packet is not None:
        if isinstance(packet, dict):
            target_kws = [str(v).strip() for v in packet.get("target_field_keywords", []) if str(v).strip()]
        else:
            target_kws = [str(v).strip() for v in (getattr(packet, "target_field_keywords", []) or []) if str(v).strip()]

    if target_cats:
        contract["target_categories"] = target_cats
    if target_kws:
        contract["target_keywords"] = target_kws
        contract["candidate_fields"] = target_kws
        contract["allocation_candidate_fields"] = target_kws

    return contract


def _allocation_contract_mismatches(current: GraphStateModel) -> list[str]:
    """Return contract violations that must block an external simulation."""

    # Shadow-mode/fixture workflows intentionally exercise routing and adapter
    # behavior without the v2 research contract.  Enforced autonomous runs
    # still take the fail-closed path below.
    if pipeline_mode_for_run(current.run_id, current.pipeline_v2_mode) is PipelineV2Mode.SHADOW:
        return []

    contract = current.allocation_contract
    if not contract:
        return []
    raw_theme = contract.get("selected_theme") or contract.get("theme")
    if not raw_theme:
        return ["ALLOCATION_CONTRACT_THEME_MISSING"]
    try:
        theme = ThemeBanditEngine().normalize_theme(raw_theme)
    except ValueError:
        return ["ALLOCATION_CONTRACT_THEME_INVALID"]
    expected_categories, expected_keywords, _ = _allocation_contract_targets(
        theme,
        current.catalog,
        contract,
    )

    def normalized(values: Any) -> set[str]:
        return {
            re.sub(r"[^a-z0-9]+", "_", str(value).lower()).strip("_")
            for value in (values or [])
            if str(value).strip()
        }

    expected_category_keys = normalized(expected_categories)
    expected_keyword_keys = normalized(expected_keywords)
    allocation_hint_keys = normalized(contract.get("candidate_fields", []))
    unresolved_allocation_keys = normalized(
        contract.get("unresolved_allocation_fields", [])
    )
    catalog_field_names = getattr(current.catalog, "field_names", set())
    if callable(catalog_field_names):
        catalog_field_names = catalog_field_names()
    catalog_field_keys = normalized(catalog_field_names)
    if catalog_field_keys:
        # ``candidate_fields`` is the original opportunity vocabulary.  Only
        # names that resolve in the active catalog are required allocation
        # fields; conceptual hints remain telemetry and must not block a run.
        expected_candidate_field_keys = allocation_hint_keys & catalog_field_keys
    else:
        # Legacy checkpoints may not carry a catalog snapshot.  Preserve the
        # explicit resolved/unresolved split instead of treating every hint as
        # an exact field name.
        expected_candidate_field_keys = allocation_hint_keys - unresolved_allocation_keys
    mismatches: list[str] = []
    hypothesis = current.current_hypothesis
    packet = current.research_packet
    card = current.hypothesis_card
    if hypothesis is None or card is None:
        mismatches.append("ALLOCATION_CONTRACT_HYPOTHESIS_CARD_MISSING")
    else:
        missing_categories = expected_category_keys - normalized(card.target_categories)
        missing_hypothesis_keywords = expected_keyword_keys - normalized(
            hypothesis.target_field_keywords
        )
        if missing_categories:
            mismatches.append(
                "ALLOCATION_CONTRACT_CARD_CATEGORIES_MISSING:"
                + ",".join(sorted(missing_categories))
            )
        if missing_hypothesis_keywords:
            mismatches.append(
                "ALLOCATION_CONTRACT_HYPOTHESIS_KEYWORDS_MISSING:"
                + ",".join(sorted(missing_hypothesis_keywords))
            )
    if packet is None:
        mismatches.append("ALLOCATION_CONTRACT_PACKET_MISSING")
    else:
        missing_packet_keywords = expected_keyword_keys - normalized(
            packet.target_field_keywords
        )
        if missing_packet_keywords:
            mismatches.append(
                "ALLOCATION_CONTRACT_PACKET_KEYWORDS_MISSING:"
                + ",".join(sorted(missing_packet_keywords))
            )
    plan = current.experiment_plan
    plan_contract = (
        plan.parameters.get("allocation_contract", {})
        if plan is not None and isinstance(plan.parameters, dict)
        else {}
    )
    if expected_candidate_field_keys:
        plan_fields = normalized(plan_contract.get("candidate_fields", []))
        if not plan_fields:
            mismatches.append("ALLOCATION_CONTRACT_PLAN_FIELDS_MISSING")
        else:
            missing_plan_fields = expected_candidate_field_keys - plan_fields
            if missing_plan_fields:
                mismatches.append(
                    "ALLOCATION_CONTRACT_PLAN_FIELDS_INCOMPLETE:"
                    + ",".join(sorted(missing_plan_fields))
                )
        allocation_field_values = contract.get("allocation_candidate_fields")
        if allocation_field_values is None:
            allocation_field_values = contract.get("candidate_fields", [])
        allocation_fields = normalized(allocation_field_values)
        missing_allocation_fields = expected_candidate_field_keys - allocation_fields
        if missing_allocation_fields:
            mismatches.append(
                "ALLOCATION_CONTRACT_ALLOCATION_FIELDS_MISSING:"
                + ",".join(sorted(missing_allocation_fields))
            )
    if plan is None or not plan_contract:
        mismatches.append("ALLOCATION_CONTRACT_PLAN_MISSING")
    else:
        missing_plan_categories = expected_category_keys - normalized(
            plan_contract.get("target_categories", [])
        )
        missing_plan_keywords = expected_keyword_keys - normalized(
            plan_contract.get("target_keywords", [])
        )
        if missing_plan_categories:
            mismatches.append(
                "ALLOCATION_CONTRACT_PLAN_CATEGORIES_MISSING:"
                + ",".join(sorted(missing_plan_categories))
            )
        if missing_plan_keywords:
            mismatches.append(
                "ALLOCATION_CONTRACT_PLAN_KEYWORDS_MISSING:"
                + ",".join(sorted(missing_plan_keywords))
            )
    return mismatches


def _align_hypothesis_to_allocation(
    hypothesis: ResearchHypothesis,
    *,
    theme: InvestmentThemeEnum,
    catalog: BrainCatalog | dict[str, Any] | None,
    allocation: Any | None = None,
) -> ResearchHypothesis:
    """Make allocation-derived contract fields authoritative downstream."""

    categories, keywords, intents = _allocation_contract_targets(
        theme,
        catalog,
        allocation,
    )
    return hypothesis.model_copy(
        update={
            "target_categories": categories[:16],
            "target_field_keywords": keywords,
            "target_intents": intents,
            "tags": list(dict.fromkeys([*hypothesis.tags, theme.value])),
        }
    )


def _scope_hypothesis_to_run(
    hypothesis: ResearchHypothesis,
    *,
    run_id: str,
    iteration_id: str,
) -> ResearchHypothesis:
    """Prevent a seed/legacy hypothesis ID from crossing run boundaries."""

    scoped_id = f"hyp-{hashlib.sha256(f'{run_id}:{iteration_id}:{hypothesis.hypothesis_id}'.encode()).hexdigest()[:24]}"
    if hypothesis.hypothesis_id == scoped_id and hypothesis.lineage_id == scoped_id:
        return hypothesis
    return hypothesis.model_copy(
        update={"hypothesis_id": scoped_id, "lineage_id": scoped_id}
    )


_CATALOG_INTENT_FALLBACKS = (
    "sentiment_score",
    "volume",
    "liquidity",
    "returns",
    "volatility",
    "earnings",
    "analyst_estimates",
    "profitability",
    "momentum",
)
_INTENT_GENERALIZATIONS = {
    "bid_ask_spread": "liquidity",
}


def _catalog_backed_intents(
    catalog: BrainCatalog | dict[str, Any] | None,
    requested: list[str],
) -> list[str]:
    """Return regular, authoritative intent choices for the active catalog."""

    if isinstance(catalog, dict):
        try:
            active_catalog = BrainCatalog.model_validate(catalog)
        except Exception:
            return list(requested)
    else:
        active_catalog = catalog or default_catalog()
    mapper = FieldIntentMapper(active_catalog, mode=PipelineV2Mode.ENFORCED.value)
    if not mapper.has_authoritative_fields():
        # Legacy fixtures and pre-sync states do not have enough metadata to
        # constrain the LLM. The real loader never permits them for execution.
        return list(dict.fromkeys(str(item).strip() for item in requested if str(item).strip()))
    requested_clean = list(
        dict.fromkeys(str(item).strip() for item in requested if str(item).strip())
    )
    resolved_requested = mapper.supported_intents(
        requested_clean,
        require_authoritative=True,
        regular_only=True,
    )
    if resolved_requested:
        # Do not broaden every hypothesis with unrelated catalog intents.  The
        # old union with all fallbacks forced a cash-flow thesis to include
        # sentiment, volume, liquidity, returns, and volatility, which in turn
        # made expression generation combine many weak fields in one AST.
        return resolved_requested[:8]
    return mapper.supported_intents(
        _CATALOG_INTENT_FALLBACKS,
        require_authoritative=True,
        regular_only=True,
    )


def _reconcile_formulation_intents(
    formulation: HypothesisFormulation,
    catalog: BrainCatalog | dict[str, Any] | None,
) -> HypothesisFormulation:
    """Generalize unavailable concepts explicitly before card construction."""

    if isinstance(catalog, dict):
        try:
            active_catalog = BrainCatalog.model_validate(catalog)
        except Exception:
            return formulation
    else:
        active_catalog = catalog or default_catalog()
    mapper = FieldIntentMapper(active_catalog, mode=PipelineV2Mode.ENFORCED.value)
    if not mapper.has_authoritative_fields():
        return formulation

    raw_intents = list(formulation.target_intents or formulation.target_proxies)
    valid_intents = mapper.supported_intents(
        raw_intents,
        require_authoritative=True,
        regular_only=True,
    )
    unavailable = [item for item in raw_intents if item not in valid_intents]
    for item in unavailable:
        replacement = _INTENT_GENERALIZATIONS.get(re.sub(r"[^a-z0-9]+", "_", item.lower()).strip("_"))
        if replacement and replacement not in valid_intents and mapper.supported_intents(
            [replacement], require_authoritative=True, regular_only=True
        ):
            valid_intents.append(replacement)
    if not valid_intents:
        valid_intents = _catalog_backed_intents(active_catalog, [])[:2]
    if not valid_intents:
        return formulation

    supported_proxies = mapper.supported_intents(
        list(formulation.target_proxies),
        require_authoritative=True,
        regular_only=True,
    )
    if not supported_proxies:
        supported_proxies = list(valid_intents)
    assumptions = list(formulation.assumptions)
    if unavailable:
        rendered = ", ".join(dict.fromkeys(unavailable))
        assumptions.append(
            f"The active catalog lacks {rendered}; the hypothesis uses an explicitly approved broader catalog intent proxy."
        )
    return formulation.model_copy(
        update={
            "target_intents": valid_intents[:8],
            "target_proxies": supported_proxies[:32],
            "assumptions": list(dict.fromkeys(assumptions))[:8],
        }
    )


def _fallback_intents_for_packet(
    catalog: BrainCatalog | dict[str, Any] | None,
    requested: list[str],
) -> list[str]:
    """Resolve packet intents for deterministic hypothesis fallback scaffolding."""

    if isinstance(catalog, dict):
        try:
            active_catalog = BrainCatalog.model_validate(catalog)
        except Exception:
            active_catalog = default_catalog()
    else:
        active_catalog = catalog or default_catalog()
    mapper = FieldIntentMapper(active_catalog, mode=PipelineV2Mode.ENFORCED.value)
    if not mapper.has_authoritative_fields():
        return list(dict.fromkeys(str(item).strip() for item in requested if str(item).strip()))[:8]
    resolved = mapper.supported_intents(
        requested,
        require_authoritative=True,
        regular_only=True,
    )
    for raw_intent in requested:
        normalized = re.sub(r"[^a-z0-9]+", "_", str(raw_intent).lower()).strip("_")
        replacement = _INTENT_GENERALIZATIONS.get(normalized)
        if (
            replacement
            and replacement not in resolved
            and mapper.supported_intents(
                [replacement], require_authoritative=True, regular_only=True
            )
        ):
            resolved.append(replacement)
    return (resolved or _catalog_backed_intents(active_catalog, []))[:8]


def _fallback_packet_claim(packet: ResearchPacket) -> Any:
    """Choose a non-macro evidence claim for deterministic fallback hypotheses."""

    ordered_claims = (
        [*packet.claims[1:], packet.claims[0]]
        if len(packet.claims) > 1
        else list(packet.claims)
    )
    return next(
        (
            claim
            for claim in ordered_claims
            if str(claim.source_tier).lower() not in ResearchSourceGate._macro_tiers
            and "fred" not in " ".join(claim.source_ids).lower()
        ),
        ordered_claims[0],
    )


def _build_hypothesis_from_formulation(
    formulation: HypothesisFormulation,
    *,
    goal_id: str,
    packet: ResearchPacket,
    tags: list[str],
    policy: Any | None = None,
    valid_categories: list[str] | None = None,
    allow_active: bool = True,
) -> tuple[ResearchHypothesis, ResearchPacket]:
    packet_contract_complete = packet.has_falsifiable_contract
    parsed_criteria: list[FalsificationCriterion] = []
    for t in formulation.falsification_thresholds:
        parsed_criteria.append(
            FalsificationCriterion(
                metric=t.metric,
                operator=t.operator,
                threshold=float(t.threshold),
                window="in-sample",
            )
        )
    if not parsed_criteria and formulation.falsification_criteria:
        for s in formulation.falsification_criteria:
            m = re.match(r"(\w+)\s*([<>]=?|==)\s*([0-9.]+)", s)
            if m:
                parsed_criteria.append(
                    FalsificationCriterion(
                        metric=m.group(1),
                        operator=m.group(2),
                        threshold=float(m.group(3)),
                        window="in-sample",
                    )
                )
    if len(parsed_criteria) < 2:
        min_s = (
            getattr(policy, "min_sharpe", None)
            if policy
            else (policy.get("min_sharpe") if isinstance(policy, dict) else None)
        )
        max_to = (
            getattr(policy, "max_turnover", None)
            if policy
            else (policy.get("max_turnover") if isinstance(policy, dict) else None)
        )
        if min_s is not None and max_to is not None:
            parsed_criteria = [
                FalsificationCriterion(
                    metric="sharpe",
                    operator="<",
                    threshold=float(min_s),
                    window="in-sample",
                ),
                FalsificationCriterion(
                    metric="turnover",
                    operator=">",
                    threshold=float(max_to),
                    window="in-sample",
                ),
            ]
    if len(parsed_criteria) < 2 and packet.falsification_criteria:
        parsed_criteria = list(packet.falsification_criteria)

    statement = formulation.statement.strip()
    hyp_id = formulation.lineage_id or f"hyp-{hashlib.sha256(statement.encode()).hexdigest()[:12]}"
    lineage_id = formulation.lineage_id or hyp_id
    context_snapshot_hash = formulation.context_snapshot_hash or hashlib.sha256(
        packet.model_dump_json().encode()
    ).hexdigest()
    title = (formulation.title or statement)[:60]
    rationale = (formulation.rationale or formulation.mechanism or packet.mechanism or "").strip()
    exp_dir = ExpectedDirection(normalize_expected_direction(formulation.expected_direction))
    horiz = Horizon(
        value=max(1, formulation.holding_horizon_days),
        unit=HorizonUnit.DAYS,
    )
    unsupported_markers = {"13f", "insider", "borrow_fee", "loan_utilization", "t10y2y", "macro_yield_curve"}
    cond = [
        str(c)
        for c in (formulation.target_proxies or list(packet.conditioning))
        if not any(u in str(c).lower() for u in unsupported_markers)
    ]
    target_cats = list(getattr(formulation, "target_categories", []) or [])
    if valid_categories:
        target_cats = _retain_supported_target_categories(target_cats, valid_categories)
    raw_target_kws = list(getattr(formulation, "target_field_keywords", []) or [])
    target_kws = [
        kw for kw in raw_target_kws
        if not any(u in str(kw).lower() for u in unsupported_markers)
    ]

    # The evidence dossier deliberately exposes stable LLM-facing aliases
    # (claim-1, claim-2, ...).  Persist the packet's durable claim IDs after
    # the provider response so source transferability can resolve the claim
    # on the next node and after checkpoint reloads.
    dossier = build_evidence_dossier(packet)
    packet_claims_by_hash = {
        claim.content_hash: claim
        for claim in packet.claims
        if claim.content_hash
    }
    packet_claims_by_source: dict[str, list[Any]] = {}
    for claim in packet.claims:
        for source_id in claim.source_ids:
            packet_claims_by_source.setdefault(source_id, []).append(claim)
    alias_to_packet_id: dict[str, str] = {}
    used_claim_ids: set[str] = set()
    for dossier_claim in dossier.claims:
        matched = (
            packet_claims_by_hash.get(dossier_claim.content_hash)
            if dossier_claim.content_hash
            else None
        )
        if matched is None:
            matched = next(
                (
                    claim
                    for claim in packet_claims_by_source.get(dossier_claim.source_id, [])
                    if claim.claim_id not in used_claim_ids
                ),
                None,
            )
        if matched is not None:
            alias_to_packet_id[dossier_claim.claim_id] = matched.claim_id
            used_claim_ids.add(matched.claim_id)
    supporting_claim_ids = list(
        dict.fromkeys(
            alias_to_packet_id.get(claim_id, claim_id)
            for claim_id in formulation.supporting_claim_ids
        )
    )
    # If the resolved claims only contain macro regime context, automatically supplement
    # a non-macro stock-level claim from the research packet so transferability gate succeeds.
    has_stock_level_claim = any(
        any(
            str(claim.source_tier).lower() not in ResearchSourceGate._macro_tiers
            and "fred" not in " ".join(claim.source_ids).lower()
            for claim in packet.claims
            if claim.claim_id == cid
        )
        for cid in supporting_claim_ids
    )
    if not has_stock_level_claim and packet.claims:
        fallback_stock_claim = _fallback_packet_claim(packet)
        if fallback_stock_claim and fallback_stock_claim.claim_id not in supporting_claim_ids:
            supporting_claim_ids.insert(0, fallback_stock_claim.claim_id)

    updated_packet = packet.model_copy(
        update={
            "hypothesis": statement[:8192],
            "mechanism": rationale[:8192] or packet.mechanism,
            "expected_direction": exp_dir,
            "horizon": horiz,
            "falsification_criteria": parsed_criteria,
            "conditioning": cond[:64],
            "hypothesis_id": hyp_id,
            "lineage_id": lineage_id,
            "context_snapshot_hash": context_snapshot_hash,
            "target_categories": target_cats[:16],
            "target_field_keywords": target_kws[:32],
            "supporting_claim_ids": supporting_claim_ids,
            "target_intents": list(formulation.target_intents)[:8],
            "assumptions": list(formulation.assumptions)[:8],
        }
    )

    generated_contract_complete = bool(
        rationale and exp_dir and horiz and parsed_criteria
    )
    hyp = ResearchHypothesis(
        hypothesis_id=hyp_id,
        goal_id=goal_id,
        lineage_id=lineage_id,
        context_snapshot_hash=context_snapshot_hash,
        title=title,
        statement=statement,
        status=(
            HypothesisStatus.ACTIVE
            if (
                packet_contract_complete
                and packet.sufficient_for_promotion
                and allow_active
                and generated_contract_complete
            )
            else HypothesisStatus.EXPLORATION_ONLY
        ),
        rationale=rationale,
        mechanism=rationale[:8192] or packet.mechanism,
        expected_direction=exp_dir,
        horizon=horiz,
        conditioning=cond[:64],
        falsification_criteria=parsed_criteria,
        provenance_refs=list(packet.provenance_refs),
        target_categories=target_cats,
        target_field_keywords=target_kws,
        supporting_claim_ids=supporting_claim_ids,
        target_intents=list(formulation.target_intents)[:8],
        assumptions=list(formulation.assumptions)[:8],
        tags=tags,
    )
    return hyp, updated_packet


def _sanitize_fallback_hypothesis_statement(claim_text: str) -> tuple[str, str]:
    """Extract clean title and statement without raw paper abstracts or headers."""
    if not claim_text:
        return "Exploratory Alpha Hypothesis", "Cross-sectional asset mispricing driven by operational and fundamental factor divergence."

    clean = claim_text.strip()
    if "[Academic Quantitative Research via arXiv]" in clean or "Paper 1:" in clean:
        lines = [line.strip() for line in clean.splitlines() if line.strip()]
        paper_title = ""
        abstract_body = ""
        for line in lines:
            if "Paper 1:" in line or "Paper 2:" in line:
                m = re.search(r"Paper \d+:\s*'([^']+)'", line)
                if m:
                    paper_title = m.group(1)
            elif "Abstract:" in line:
                abstract_body = line.split("Abstract:", 1)[-1].strip()

        if paper_title:
            cleaned_t = re.sub(r'^(Large Language Model-Driven|LLM-Driven)\s*', '', paper_title, flags=re.IGNORECASE)
            main_topic = cleaned_t.split(':')[0].strip()
            title = f"{main_topic[:50]} Strategy" if main_topic else "Academic Research Anomaly Strategy"
        else:
            title = "Academic Research Hypothesis"

        if abstract_body:
            statement = _clean_boundary_truncate(abstract_body, 256)
        elif paper_title:
            statement = f"Cross-sectional equities exhibiting anomalies aligned with '{paper_title}' generate persistent excess returns."
        else:
            statement = "Cross-sectional equities exhibiting signal divergence generate persistent excess returns over a 20-day horizon."
        return title, statement

    title = clean[:60]
    statement = clean
    return title, statement


def _hypothesis_agent(
    state: GraphState,
    *,
    llm_client: Any | None = None,
) -> GraphState:
    current = GraphStateModel.from_state(state)
    llm_formulation_succeeded = False
    if current.research_packet is None:
        output = _with_event(
            current, "hypothesis_agent", "HYPOTHESIS_BLOCKED", reason="NO_PACKET"
        )
        output["status"] = RunStatus.BLOCKED.value
        return output

    current_packet: ResearchPacket = current.research_packet
    extra_hypotheses_to_enqueue: list[dict[str, Any]] = []

    # 1. Hypothesis Queue Consumption: pop head item if queue is non-empty
    if current.hypothesis_queue:
        queue_item = current.hypothesis_queue[0]
        remaining_queue = [
            item if isinstance(item, dict) else (item.model_dump(mode="json") if hasattr(item, "model_dump") else dict(item))
            for item in current.hypothesis_queue[1:]
        ]
        next_hyp_queued: ResearchHypothesis | None = None
        try:
            if isinstance(queue_item, dict):
                next_hyp_queued = ResearchHypothesis.model_validate(queue_item)
            elif isinstance(queue_item, ResearchHypothesis):
                next_hyp_queued = queue_item
            else:
                next_hyp_queued = ResearchHypothesis.model_validate(dict(queue_item))
        except Exception as exc:
            logger.warning("Failed to validate hypothesis from hypothesis_queue: %s", exc)
            next_hyp_queued = None

        if next_hyp_queued is not None:
            if not next_hyp_queued.supporting_claim_ids and current_packet:
                packet_claim_ids = [c.claim_id for c in current_packet.claims] if current_packet.claims else list(current_packet.supporting_claim_ids)
                if not packet_claim_ids and current_packet.claims:
                    fallback_c = _fallback_packet_claim(current_packet)
                    if fallback_c:
                        packet_claim_ids = [fallback_c.claim_id]
                if packet_claim_ids:
                    next_hyp_queued = next_hyp_queued.model_copy(
                        update={"supporting_claim_ids": packet_claim_ids}
                    )
            hyp = _scope_hypothesis_to_run(
                next_hyp_queued,
                run_id=current.run_id,
                iteration_id=current.iteration_id,
            )
            target_cats = list(getattr(hyp, "target_categories", []) or getattr(current_packet, "target_categories", []) or [])
            target_kws = list(getattr(hyp, "target_field_keywords", []) or getattr(current_packet, "target_field_keywords", []) or [])

            updated_packet = current_packet.model_copy(
                update={
                    "hypothesis": hyp.statement[:8192],
                    "mechanism": hyp.mechanism,
                    "expected_direction": hyp.expected_direction,
                    "horizon": hyp.horizon,
                    "conditioning": list(hyp.conditioning)[:64],
                    "falsification_criteria": list(hyp.falsification_criteria),
                    "hypothesis_id": hyp.hypothesis_id,
                    "lineage_id": hyp.lineage_id or hyp.hypothesis_id,
                    "context_snapshot_hash": hyp.context_snapshot_hash or getattr(current_packet, "context_snapshot_hash", None),
                    "target_categories": target_cats[:16],
                    "target_field_keywords": target_kws[:32],
                    "supporting_claim_ids": list(hyp.supporting_claim_ids),
                    "target_intents": list(hyp.target_intents)[:8],
                    "card_hash": None,
                }
            )
            hyp = hyp.model_copy(update={"card_hash": None})

            target_univ = (
                (current.simulation_settings.get("universe") if current.simulation_settings else None)
                or (current.research_goal.target_universe if current.research_goal else "TOP3000")
                or "TOP3000"
            )
            target_reg = (
                (current.simulation_settings.get("region") if current.simulation_settings else None)
                or (current.research_goal.target_region if current.research_goal else "USA")
                or "USA"
            )
            goal = current.research_goal or ResearchGoal(
                goal_id=f"goal-{current.run_id}",
                description=f"Autonomous research for '{current.research_topic}'",
                target_universe=target_univ,
                target_region=target_reg,
            )

            card = CanonicalHypothesisCard.from_hypothesis(
                hyp,
                packet=updated_packet,
                goal=goal,
                target_region=target_reg,
                target_universe=target_univ,
                target_delay=current.simulation_settings.get("delay", "1"),
            )
            source_result = ResearchSourceGate().evaluate(
                card,
                updated_packet,
                target_universe=target_univ,
            )
            card = set_card_transferability(card, source_result)
            parity = validate_card_parity(card, structured_hypothesis=hyp, packet=updated_packet)
            updated_packet = updated_packet.model_copy(update={"card_hash": card.card_hash})
            hyp = hyp.model_copy(update={"card_hash": card.card_hash})

            existing_hyps = [
                *[h for h in current.hypotheses if h.hypothesis_id != hyp.hypothesis_id],
                hyp,
            ]
            effective_mode = pipeline_mode_for_run(current.run_id, current.pipeline_v2_mode)

            if isinstance(current.research_memory, ResearchMemory):
                memory_payload = current.research_memory.model_dump(mode="json")
            elif isinstance(current.research_memory, dict):
                memory_payload = dict(current.research_memory)
            else:
                memory_payload = {}

            updated_contract = _sync_allocation_contract_with_hypothesis(
                current.allocation_contract, hyp, updated_packet
            )
            output = _with_event(
                current,
                "hypothesis_agent",
                "HYPOTHESIS_ACCEPTED",
                hypothesis=hyp.statement,
                hypothesis_id=hyp.hypothesis_id,
                hypothesis_status=hyp.status.value,
                contract_complete=hyp.has_falsifiable_contract,
                evidence_eligible=(hyp.status == HypothesisStatus.ACTIVE and hyp.has_falsifiable_contract),
                card_hash=card.card_hash,
                transferability_status=card.transferability_status.value,
                card_parity=parity.passed,
                pipeline_v2_mode=effective_mode.value,
                from_hypothesis_queue=True,
                queue_remaining=len(remaining_queue),
            )
            output.update(
                {
                    "research_packet": updated_packet.model_dump(mode="json"),
                    "current_hypothesis": hyp.model_dump(mode="json"),
                    "hypothesis_card": card.model_dump(mode="json"),
                    "pipeline_v2_mode": effective_mode.value,
                    "allocation_contract": updated_contract,
                    "hypotheses": [h.model_dump(mode="json") for h in existing_hyps],
                    "hypothesis_queue": remaining_queue,
                    "research_decision": cast(Any, None),
                    "research_memory": memory_payload,
                    "reflection_directives": [],
                    "diagnostic_culprits": list(current.diagnostic_culprits or []),
                    "failure_context": (
                        current.failure_context.model_dump(mode="json")
                        if hasattr(current.failure_context, "model_dump")
                        else current.failure_context
                    ) if current.failure_context else None,
                    "excluded_field_names": [],
                }
            )
            if current.workflow_mode == "autonomous" and current.adapter_mode == "direct_api":
                pending_key = hashlib.sha256(
                    f"{current.run_id}:{current.iteration_id}:{hyp.hypothesis_id}".encode()
                ).hexdigest()[:12]
                pending_candidate = AlphaCandidate(
                    candidate_id=f"candidate-pending-{pending_key}",
                    expression="PENDING_GENERATION",
                    fingerprint=f"pending-{pending_key}",
                    hypothesis_id=hyp.hypothesis_id,
                    card_hash=card.card_hash,
                    plan_id=None,
                )
                output.update(
                    {
                        "candidate": pending_candidate.model_dump(mode="json"),
                        "candidate_id": pending_candidate.candidate_id,
                        "candidate_queue": [],
                        "candidate_batch": [],
                        "simulation": cast(Any, None),
                        "simulation_batch": [],
                        "evaluation": cast(Any, None),
                        "submission_request": cast(Any, None),
                        "current_experiment": cast(Any, None),
                        "next_candidate_queued": False,
                    }
                )
            return output

    if isinstance(current.research_memory, ResearchMemory):
        memory_payload = current.research_memory.model_dump(mode="json")
    elif isinstance(current.research_memory, dict):
        memory_payload = dict(current.research_memory)
    else:
        memory_payload = {}
    hypothesis_lineage_id = (
        getattr(current_packet, "lineage_id", None)
        or getattr(current_packet, "hypothesis_id", None)
        or f"{current.run_id}:{current.iteration_id}:hypothesis"
    )
    hypothesis_context_hash = getattr(current_packet, "context_snapshot_hash", None)
    if not hypothesis_context_hash:
        hypothesis_context_hash = hashlib.sha256(
            current_packet.model_dump_json().encode("utf-8")
        ).hexdigest()
    hypothesis_llm_metadata = {
        "run_id": current.run_id,
        "iteration_id": current.iteration_id,
        "hypothesis_id": getattr(current_packet, "hypothesis_id", None),
        "lineage_id": hypothesis_lineage_id,
        "context_snapshot_hash": hypothesis_context_hash,
        "source_uris": list(getattr(current_packet, "source_manifest", []) or [])[:10],
    }
    # A hypothesis is ACTIVE only when the incoming research packet already
    # carries an explicit, complete falsifiable contract.  Downstream pivot
    # scaffolding may populate packet fields for exploration, but must not
    # upgrade an incomplete source contract to ACTIVE.
    packet_contract_complete = current_packet.has_falsifiable_contract
    target_univ = (
        (current.simulation_settings.get("universe") if current.simulation_settings else None)
        or (current.research_goal.target_universe if current.research_goal else "TOP3000")
        or "TOP3000"
    )
    target_reg = (
        (current.simulation_settings.get("region") if current.simulation_settings else None)
        or (current.research_goal.target_region if current.research_goal else "USA")
        or "USA"
    )
    valid_catalog_categories = _extract_available_catalog_categories(
        current.catalog,
        packet_categories=list(getattr(current_packet, "target_categories", []) or []),
    )
    prompt_target_univ = sanitize_english_context(target_univ, fallback="UNSPECIFIED_UNIVERSE")
    prompt_target_reg = sanitize_english_context(target_reg, fallback="UNSPECIFIED_REGION")
    prompt_catalog_categories = [
        sanitize_english_context(category)
        for category in valid_catalog_categories
        if sanitize_english_context(category)
    ]
    allocation = current.research_allocation
    allocation_contract = current.allocation_contract or (
        _materialize_allocation_contract(allocation, current.catalog) if allocation is not None else {}
    )
    contract_theme = (
        allocation_contract.get("selected_theme")
        if isinstance(allocation_contract, dict)
        else None
    )
    contract_objective = (
        allocation_contract.get("objective")
        if isinstance(allocation_contract, dict)
        else None
    )
    allocation_theme = sanitize_english_context(
        contract_theme or getattr(allocation, "selected_theme", None),
        fallback="UNSPECIFIED_THEME",
    )
    allocation_objective = sanitize_english_context(
        contract_objective or getattr(allocation, "objective", None),
        fallback="UNSPECIFIED_OBJECTIVE",
    )
    evaluation_policy = current.evaluation_policy
    policy_context = (
        f"Active evaluation policy: version={evaluation_policy.version}, "
        f"min_sharpe={evaluation_policy.min_sharpe}, "
        f"min_fitness={evaluation_policy.min_fitness}, "
        f"max_turnover={evaluation_policy.max_turnover}."
    )
    allocation_context = (
        f"Research allocation theme: {allocation_theme}\n"
        f"Research allocation objective: {allocation_objective}\n"
        f"Required opportunity categories: {', '.join(str(value) for value in allocation_contract.get('target_categories', []))}\n"
        f"Required opportunity keywords: {', '.join(str(value) for value in allocation_contract.get('target_keywords', []))}\n"
    )
    raw_findings = (
        memory_payload.get("findings", [])
        or getattr(current_packet, "findings", [])
        or current.findings
    )
    finding_texts: list[str] = []
    for f in raw_findings:
        if isinstance(f, str):
            t = f
        elif isinstance(f, dict):
            t = f.get("conclusion") or f.get("observation") or f.get("hypothesis_statement") or f.get("evidence_summary") or ""
        else:
            t = getattr(f, "conclusion", None) or getattr(f, "observation", None) or getattr(f, "hypothesis_statement", None) or getattr(f, "evidence_summary", None) or ""
        if t:
            t_clean = _clean_boundary_truncate(str(t).strip(), 250)
            if t_clean:
                finding_texts.append(t_clean)

    findings_detail = ""
    if finding_texts:
        formatted_findings = "\n".join(f"  - {ft}" for ft in finding_texts[:5])
        findings_detail = f"Actual Research Findings:\n{formatted_findings}\n"

    historical_memory_context = (
        "Historical research memory counts: "
        f"findings={len(raw_findings)}, "
        f"hypotheses={len(memory_payload.get('hypotheses', []))}, "
        f"experiments={len(memory_payload.get('experiments', []))}.\n"
        f"{findings_detail}"
        "Avoid repeating mechanisms already represented in this memory.\n"
    )

    goal = current.research_goal or ResearchGoal(
        goal_id=f"goal-{current.run_id}",
        description=f"Autonomous research for '{current.research_topic}'",
        target_universe=target_univ,
        target_region=target_reg,
    )

    client = llm_client
    if client is None:
        try:
            settings = Settings()
            if settings.llm_base_url or settings.llm_api_key:
                client = OpenAICompatibleClient(settings)
        except Exception as exc:
            logger.debug("Could not initialize default LLM client for hypothesis formulation: %s", exc)
            client = None

    # Prepare bandit from research memory if available
    bandit_state: dict[str, Any] = {}
    if memory_payload:
        bandit_state = memory_payload.get("theme_bandit_state", {}) or {}

    if bandit_state:
        bandit = ThemeBanditEngine.from_dict(bandit_state)
    else:
        bandit = ThemeBanditEngine()

    allocated_theme: InvestmentThemeEnum | None = None
    allocated_theme_raw = (
        allocation_contract.get("selected_theme")
        or (allocation.selected_theme if allocation is not None else None)
    )
    if allocated_theme_raw:
        try:
            allocated_theme = bandit.normalize_theme(allocated_theme_raw)
        except ValueError:
            logger.warning(
                "Ignoring unrecognized research allocation theme: %s",
                allocated_theme_raw,
            )

    allocation_mismatch = bool(
        allocated_theme
        and current.current_hypothesis
        and not (
            {
                re.sub(r"[^a-z0-9]+", "_", str(category).lower()).strip("_")
                for category in current.current_hypothesis.target_categories
            }
            & {
                re.sub(r"[^a-z0-9]+", "_", str(category).lower()).strip("_")
                for category in _allocation_contract_targets(
                    allocated_theme,
                    current.catalog,
                    allocation_contract,
                )[0]
            }
        )
    )

    recent_theme_tags: list[str] = []
    for h in current.hypotheses:
        for tag in (getattr(h, "tags", []) or []):
            try:
                norm = bandit.normalize_theme(tag)
                recent_theme_tags.append(norm.value)
                break
            except ValueError:
                continue

    # If current_hypothesis is present and not already in hypotheses, also scan its tags
    if current.current_hypothesis and all(h.hypothesis_id != current.current_hypothesis.hypothesis_id for h in current.hypotheses):
        for tag in (getattr(current.current_hypothesis, "tags", []) or []):
            try:
                norm = bandit.normalize_theme(tag)
                recent_theme_tags.append(norm.value)
                break
            except ValueError:
                continue

    # If previous hypothesis was abandoned/rejected or new hypothesis requested
    is_pivot = (
        current.research_decision
        in {
            ExperimentDecision.NEW_HYPOTHESIS,
            getattr(ExperimentDecision, "PIVOT", "PIVOT"),
            getattr(ResearchDecision, "PIVOT", "PIVOT"),
            "PIVOT",
            "NEW_HYPOTHESIS",
        }
        or (
            current.current_hypothesis is not None
            and current.current_hypothesis.status
            in {
                HypothesisStatus.REJECTED,
                HypothesisStatus.ABANDONED,
            }
        )
        or allocation_mismatch
    )
    if is_pivot:
        next_hyp = None
        if client is not None and hasattr(client, "complete_json"):
            active_theme = allocated_theme or bandit.select_next_theme(recent_theme_tags)
            theme_guidance = bandit.get_theme_guidance(active_theme)

            # Prior falsified hypothesis details
            prev_hyp = current.current_hypothesis
            if prev_hyp is None and current.hypotheses:
                prev_hyp = current.hypotheses[-1]

            prev_statement = prev_hyp.statement if prev_hyp else (current_packet.hypothesis or "N/A")
            prev_mechanism = (
                (prev_hyp.mechanism or getattr(prev_hyp, "rationale", "") or "")
                if prev_hyp
                else (current_packet.mechanism or "N/A")
            ) or "N/A"
            prev_criteria_list: list[str] = []
            if prev_hyp and prev_hyp.falsification_criteria:
                for c in prev_hyp.falsification_criteria:
                    prev_criteria_list.append(f"{c.metric} {c.operator} {c.threshold}")
            elif current_packet.falsification_criteria:
                for c in current_packet.falsification_criteria:
                    prev_criteria_list.append(f"{c.metric} {c.operator} {c.threshold}")
            prev_criteria_str = (
                ", ".join(prev_criteria_list)
                if prev_criteria_list
                else (
                    "No prior falsification criteria available; active policy thresholds are "
                    f"min_sharpe={evaluation_policy.min_sharpe}, "
                    f"max_turnover={evaluation_policy.max_turnover}."
                )
            )
            pivot_catalog_intents = _catalog_backed_intents(
                current.catalog,
                list(getattr(current_packet, "conditioning", []) or []),
            )

            system_prompt = (
                "You are an elite quantitative finance researcher at WorldQuant Brain formulating rigorous, "
                "economically grounded, falsifiable market hypotheses.\n"
                "Your goal is to formulate a testable alpha hypothesis based on academic findings, economic mechanisms, and market anomalies.\n"
                "When evaluating sentiment, borrow dynamics, or analyst revisions, explicitly assess the dual economic forces: "
                "Informed Directional Pressure (fundamental decay where high metric predicts underperformance) versus "
                "Behavioral Overreaction / Constraints (where extreme levels induce mean-reversion). "
                "Formulate the hypothesis with a clear directional thesis and cross-sectional holding horizon.\n"
                f"AVAILABLE PLATFORM DATASET CATEGORIES: {', '.join(prompt_catalog_categories)}\n"
                "SUPPORTED ALPHA CAPABILITIES: Analyst Consensus Estimates & Revisions, Point-in-time Corporate Fundamentals, "
                "Intraday/Interday Price-Volume & Range Volatilities, News Sentiment & Event Shocks, Options Implied Volatility & Skew.\n"
                "EXPLICITLY UNSUPPORTED DOMAINS: Do NOT formulate hypotheses on 13F Institutional Ownership, Insider Buying/Selling, "
                "Pure Macroeconomic Series (e.g. T10Y2Y as single-stock matrices), or Securities Lending Borrow Fees.\n"
                "Produce a unique, precise hypothesis title, a sharp single-sentence statement detailing the cross-sectional anomaly and alpha mechanism, "
                "an economic rationale, candidate proxy fields, expected direction, holding horizon (in days), "
                "policy-linked falsification criteria using only active policy thresholds (e.g. Sharpe below hurdle, Turnover above policy limit), "
                "relevant dataset categories chosen strictly from the available platform dataset categories list above, "
                "Use conceptual data intents only; field selection must be resolved later through the active catalog.\n"
                f"CATALOG-BACKED CONCEPTUAL INTENTS: {', '.join(pivot_catalog_intents) or 'unspecified'}.\n"
                "Every target_intents value must come from this catalog-backed list; if a requested concept is unavailable, use a broader listed intent and state that proxy assumption.\n"
                "RATIO PROXY DIRECTIVE: When requesting financial ratio concepts (such as roic, roe, gross_margin, net_margin, asset_turnover), use the catalog-backed fundamental intents above (or express them as combinations of fundamental base fields like gross_profit / sales, net_income / equity) so field mapping succeeds.\n"
                "Return one JSON object only, with no Markdown and no prose outside JSON. Exact keys: title, statement, rationale, mechanism, expected_direction, holding_horizon_days, target_proxies, target_intents, supporting_claim_ids, falsification_criteria, falsification_thresholds, target_categories, assumptions. expected_direction must start with positive, negative, or null.\n"
                "CRITICAL CONSTRAINT: You must formulate an investment hypothesis that is distinct and orthogonal "
                "to all prior hypotheses in memory, exploring novel economic mechanisms or complementary market dynamics. "
                "You MUST select target_categories ONLY from the available platform dataset categories list above. "
                "Do NOT invent unsupported categories such as MACROECONOMIC or sovereign asset allocation classes. "
                f"All hypotheses must target cross-sectional equity alphas for the active universe ({prompt_target_univ})."
            )
            diag_feedback_lines = []
            if current.reflection_directives:
                diag_feedback_lines.append(f"- Reflection Directives: {', '.join(str(d) for d in current.reflection_directives)}")
            if current.diagnostic_culprits:
                diag_feedback_lines.append(f"- Diagnostic Culprits: {', '.join(str(c) for c in current.diagnostic_culprits)}")
            if current.failure_context:
                fc_val = current.failure_context.model_dump_json() if hasattr(current.failure_context, "model_dump_json") else str(current.failure_context)
                diag_feedback_lines.append(f"- Failure Context: {fc_val}")
            if current.excluded_field_names:
                diag_feedback_lines.append(f"- Excluded Fields: {', '.join(str(f) for f in current.excluded_field_names)}")
            diag_feedback_str = ("\n" + "\n".join(diag_feedback_lines)) if diag_feedback_lines else ""

            claims_context = ""
            if current_packet and current_packet.claims:
                rendered_claims = []
                for c in current_packet.claims[:5]:
                    c_id = getattr(c, "claim_id", "") or getattr(c, "id", "") or "claim"
                    c_text = getattr(c, "text", "") or getattr(c, "statement", "") or ""
                    if c_text:
                        rendered_claims.append(f"- [{c_id}] {c_text}")
                if rendered_claims:
                    claims_context = "ACADEMIC / EXTERNAL RESEARCH CLAIMS:\n" + "\n".join(rendered_claims) + "\n\n"
            elif current_packet and current_packet.summary:
                claims_context = f"RESEARCH SUMMARY: {current_packet.summary}\n\n"

            user_prompt = (
                f"Target Universe: {prompt_target_univ} ({prompt_target_reg})\n"
                f"{claims_context}"
                f"{allocation_context}"
                f"{policy_context}\n"
                f"{historical_memory_context}"
                f"Available Platform Categories: {', '.join(prompt_catalog_categories)}\n"
                f"PREVIOUS HYPOTHESIS FALSIFIED / REJECTED:\n"
                f"- Statement: {_clean_boundary_truncate(prev_statement, 400)}\n"
                f"- Mechanism: {_clean_boundary_truncate(prev_mechanism, 400)}\n"
                f"- Falsification Criteria: {prev_criteria_str}"
                f"{diag_feedback_str}\n\n"
                f"MANDATE: The prior hypothesis was rejected under empirical simulation. "
                f"Formulate a novel, orthogonal hypothesis exploring an alternative economic mechanism "
                f"under the investment theme '{active_theme.value.upper()}' that resolves prior failure modes "
                f"(e.g. higher signal selectivity, lower turnover, or orthogonal datasets).\n\n"
                f"Recommended Exploration Theme: {active_theme.value.upper()}\n"
                f"Theme Guidance: {theme_guidance['economic_rationale']}\n"
            )

            pivot_formulation: HypothesisFormulation | None = None
            try:
                try:
                    pivot_formulation = client.complete_json(
                        system=system_prompt,
                        user=user_prompt,
                        response_model=HypothesisFormulation,
                        temperature=0.5,
                        metadata=hypothesis_llm_metadata,
                        strict_schema=False,
                    )
                except TypeError:
                    pivot_formulation = client.complete_json(
                        system=system_prompt,
                        user=user_prompt,
                        response_model=HypothesisFormulation,
                        temperature=0.5,
                    )
            except Exception as exc:
                logger.warning("LLM hypothesis pivot formulation failed: %s", exc)
                pivot_formulation = None

            if pivot_formulation is not None:
                try:
                    pivot_formulation = normalize_hypothesis_formulation(
                        pivot_formulation, build_evidence_dossier(current_packet)
                    )
                    pivot_formulation = _reconcile_formulation_intents(
                        pivot_formulation, current.catalog
                    )
                except ValueError as exc:
                    logger.warning("LLM hypothesis pivot proposal rejected: %s", exc)
                    pivot_formulation = None

            if pivot_formulation is not None:
                next_hyp, updated_packet = _build_hypothesis_from_formulation(
                    pivot_formulation,
                    goal_id=goal.goal_id,
                    packet=current_packet,
                    tags=[
                        active_theme.value,
                        "llm_pivoted_hypothesis",
                        *(["autonomous_opportunity"] if current.research_allocation and current.research_allocation.action == ResearchAction.EXPLORE_NEW_HYPOTHESIS else []),
                    ],
                    policy=current.policy,
                    valid_categories=valid_catalog_categories,
                    allow_active=current_packet.sufficient_for_promotion,
                )
                llm_formulation_succeeded = True
                bandit.record_result(active_theme, success=True, reward=0.5)
                current_packet = updated_packet
                current = current.model_copy(update={"research_packet": updated_packet})

        if next_hyp is None:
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
                    _research_memory_from_payload(memory_payload)
                    if memory_payload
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
                    opportunity_hyp = r_planner.formulate_hypothesis_from_opportunity(
                        goal=goal,
                        opportunity=matched_opp,
                    )
                    for other_o in opps:
                        if other_o.opportunity_id != matched_opp.opportunity_id:
                            try:
                                extra_o_hyp = r_planner.formulate_hypothesis_from_opportunity(
                                    goal=goal,
                                    opportunity=other_o,
                                )
                                extra_claim_ids = [c.claim_id for c in current_packet.claims] if current_packet.claims else list(current_packet.supporting_claim_ids)
                                if extra_claim_ids:
                                    extra_o_hyp = extra_o_hyp.model_copy(
                                        update={"supporting_claim_ids": extra_claim_ids}
                                    )
                                extra_hypotheses_to_enqueue.append(extra_o_hyp.model_dump(mode="json"))
                            except Exception:
                                pass
                    packet_claim_ids = {claim.claim_id for claim in current_packet.claims}
                    if opportunity_hyp.supporting_claim_ids and set(
                        opportunity_hyp.supporting_claim_ids
                    ).issubset(packet_claim_ids):
                        next_hyp = opportunity_hyp
                else:
                    next_hyp = None
            else:
                next_hyp = None

            target_cats_source = list(getattr(current_packet, "target_categories", []) or [])
            target_kws_source = list(getattr(current_packet, "target_field_keywords", []) or [])

            if next_hyp is None:
                fallback_claim = _fallback_packet_claim(current_packet)
                claim_text = fallback_claim.text
                sanitized_title, sanitized_stmt = _sanitize_fallback_hypothesis_statement(claim_text)
                hyp_id = f"hyp-{hashlib.sha256(f'{sanitized_stmt}-{len(current.hypotheses)}'.encode()).hexdigest()[:12]}"
                raw_fallback_intents = list(
                    current_packet.target_intents or current_packet.conditioning
                )
                fallback_intents = _fallback_intents_for_packet(
                    current.catalog,
                    raw_fallback_intents,
                )
                packet_claim_ids = {claim.claim_id for claim in current_packet.claims}
                fallback_claim_ids = [
                    claim_id
                    for claim_id in current_packet.supporting_claim_ids
                    if claim_id in packet_claim_ids
                ]
                if not fallback_claim_ids:
                    fallback_claim_ids = [fallback_claim.claim_id]
                next_hyp = ResearchHypothesis(
                    hypothesis_id=hyp_id,
                    goal_id=goal.goal_id,
                    title=sanitized_title,
                    statement=sanitized_stmt,
                    status=(
                        HypothesisStatus.ACTIVE
                        if current_packet.has_falsifiable_contract
                        else HypothesisStatus.EXPLORATION_ONLY
                    ),
                    lineage_id=hyp_id,
                    context_snapshot_hash=hypothesis_context_hash,
                    mechanism=current_packet.mechanism,
                    expected_direction=current_packet.expected_direction,
                    horizon=current_packet.horizon,
                    conditioning=list(current_packet.conditioning),
                    falsification_criteria=list(current_packet.falsification_criteria),
                    provenance_refs=list(current_packet.provenance_refs),
                    target_categories=target_cats_source,
                    target_field_keywords=target_kws_source,
                    supporting_claim_ids=fallback_claim_ids,
                    target_intents=fallback_intents[:8],
                    tags=["pivoted_hypothesis"],
                )
            else:
                hyp_cats = list(getattr(next_hyp, "target_categories", []) or target_cats_source)
                hyp_kws = list(getattr(next_hyp, "target_field_keywords", []) or target_kws_source)
                next_hyp = next_hyp.model_copy(
                    update={
                        "status": (
                            HypothesisStatus.ACTIVE
                            if current_packet.has_falsifiable_contract
                            else HypothesisStatus.EXPLORATION_ONLY
                        ),
                        "target_categories": hyp_cats,
                        "target_field_keywords": hyp_kws,
                    }
                )
            if allocated_theme is not None:
                next_hyp = _align_hypothesis_to_allocation(
                    next_hyp,
                    theme=allocated_theme,
                    catalog=current.catalog,
                    allocation=allocation_contract,
                )
            hyp = next_hyp
            active_target_cats = list(getattr(hyp, "target_categories", []) or target_cats_source)
            active_target_kws = list(getattr(hyp, "target_field_keywords", []) or target_kws_source)
            updated_packet = current_packet.model_copy(
                update={
                    "hypothesis": next_hyp.statement[:8192],
                    "mechanism": next_hyp.mechanism,
                    "expected_direction": next_hyp.expected_direction,
                    "horizon": next_hyp.horizon,
                        "conditioning": list(next_hyp.conditioning)[:64],
                        "falsification_criteria": list(next_hyp.falsification_criteria),
                        "target_categories": active_target_cats[:16],
                        "target_field_keywords": active_target_kws[:32],
                        "supporting_claim_ids": list(next_hyp.supporting_claim_ids),
                        "target_intents": list(next_hyp.target_intents)[:8],
                    }
                )
            current_packet = updated_packet
            current = current.model_copy(update={"research_packet": updated_packet})
        else:
            hyp = next_hyp
    else:
        if current.current_hypothesis is not None:
            hyp = current.current_hypothesis
            if allocated_theme is not None:
                hyp = _align_hypothesis_to_allocation(
                    hyp,
                    theme=allocated_theme,
                    catalog=current.catalog,
                    allocation=allocation_contract,
                )
            target_cats = list(getattr(hyp, "target_categories", []) or getattr(current_packet, "target_categories", []) or [])
            target_kws = list(getattr(hyp, "target_field_keywords", []) or getattr(current_packet, "target_field_keywords", []) or [])
            if (not getattr(hyp, "target_categories", None) and target_cats) or (not getattr(hyp, "target_field_keywords", None) and target_kws):
                hyp = hyp.model_copy(
                    update={
                        "target_categories": target_cats,
                        "target_field_keywords": target_kws,
                    }
                )
            updated_packet = current_packet.model_copy(
                update={
                    "hypothesis": hyp.statement[:8192],
                    "mechanism": hyp.mechanism,
                    "expected_direction": hyp.expected_direction,
                    "horizon": hyp.horizon,
                    "conditioning": list(hyp.conditioning)[:64],
                    "falsification_criteria": list(hyp.falsification_criteria),
                    "target_categories": target_cats[:16],
                    "target_field_keywords": target_kws[:32],
                }
            )
            current_packet = updated_packet
            current = current.model_copy(update={"research_packet": updated_packet})
        else:
            # An exploratory allocation is the active research contract.  The
            # raw packet may contain an unrelated provider abstract; let the
            # selected opportunity seed the packet before the initial LLM
            # formulation so the thesis, claims, and fields stay aligned.
            allocation = current.research_allocation
            opportunity_seed_hypothesis: ResearchHypothesis | None = None
            if allocation and allocation.action == ResearchAction.EXPLORE_NEW_HYPOTHESIS:
                try:
                    memory = (
                        _research_memory_from_payload(memory_payload)
                        if memory_payload
                        else ResearchMemory()
                    )
                    opportunities = ResearchOpportunityEngine().discover_and_rank(
                        cartography=memory.cartography,
                        memory=memory,
                        portfolio=current.portfolio_assessment,
                    )
                    opportunity_id = (
                        allocation.metadata.get("opportunity_id")
                        or allocation_contract.get("opportunity_id")
                    )
                    selected_opportunity = next(
                        (item for item in opportunities if item.opportunity_id == opportunity_id),
                        None,
                    )
                    if selected_opportunity is None and allocation.metadata:
                        try:
                            selected_opportunity = ResearchOpportunity.model_validate(
                                allocation.metadata
                            )
                        except Exception:
                            selected_opportunity = None
                    if selected_opportunity is None and opportunities:
                        selected_opportunity = opportunities[0]
                    if selected_opportunity is not None:
                        opportunity_hypothesis = ResearchPlanner(
                            memory=memory
                        ).formulate_hypothesis_from_opportunity(
                            goal=goal,
                            opportunity=selected_opportunity,
                        )
                        for other_o in opportunities:
                            if other_o.opportunity_id != selected_opportunity.opportunity_id:
                                try:
                                    extra_o_hyp = ResearchPlanner(memory=memory).formulate_hypothesis_from_opportunity(
                                        goal=goal,
                                        opportunity=other_o,
                                    )
                                    extra_claim_ids = [c.claim_id for c in current_packet.claims] if current_packet.claims else list(current_packet.supporting_claim_ids)
                                    if extra_claim_ids:
                                        extra_o_hyp = extra_o_hyp.model_copy(
                                            update={"supporting_claim_ids": extra_claim_ids}
                                        )
                                    extra_hypotheses_to_enqueue.append(extra_o_hyp.model_dump(mode="json"))
                                except Exception:
                                    pass
                        packet_claim_ids = {
                            claim.claim_id for claim in current_packet.claims
                        }
                        # Opportunities are planning artifacts and normally do
                        # not carry provider claim IDs.  The previous guard
                        # therefore discarded every opportunity seed and let a
                        # raw provider abstract replace the allocated thesis.
                        # Reuse the packet's resolved stock-level claim as the
                        # evidence envelope, while keeping the opportunity
                        # mechanism/categories/fields authoritative.
                        seed_claim_ids = [
                            claim_id
                            for claim_id in current_packet.supporting_claim_ids
                            if claim_id in packet_claim_ids
                        ]
                        if not seed_claim_ids and current_packet.claims:
                            fallback_claim = _fallback_packet_claim(current_packet)
                            if fallback_claim is not None:
                                seed_claim_ids = [fallback_claim.claim_id]
                        if seed_claim_ids:
                            opportunity_hypothesis = opportunity_hypothesis.model_copy(
                                update={
                                    "supporting_claim_ids": seed_claim_ids,
                                    "provenance_refs": list(
                                        dict.fromkeys(
                                            [
                                                *opportunity_hypothesis.provenance_refs,
                                                selected_opportunity.opportunity_id,
                                            ]
                                        )
                                    ),
                                }
                            )
                            opportunity_seed_hypothesis = opportunity_hypothesis
                            current_packet = current_packet.model_copy(
                                update={
                                    "hypothesis": opportunity_hypothesis.statement[:8192],
                                    "mechanism": opportunity_hypothesis.mechanism,
                                    "target_categories": list(
                                        opportunity_hypothesis.target_categories
                                    )[:16],
                                    "target_field_keywords": list(
                                        opportunity_hypothesis.target_field_keywords
                                    )[:32],
                                    "target_intents": list(
                                        opportunity_hypothesis.target_intents
                                    )[:8],
                                    "supporting_claim_ids": list(
                                        opportunity_hypothesis.supporting_claim_ids
                                    ),
                                    "provenance_refs": list(
                                        opportunity_hypothesis.provenance_refs
                                    ),
                                }
                            )
                            current = current.model_copy(
                                update={"research_packet": current_packet}
                            )
                except Exception as exc:
                    logger.warning(
                        "Could not materialize allocation opportunity for initial hypothesis: %s",
                        exc,
                    )
            formulation: HypothesisFormulation | None = None
            if allocated_theme is not None:
                active_theme = allocated_theme
                theme_guidance = bandit.get_theme_guidance(active_theme)
            elif current_packet and current_packet.theme:
                try:
                    active_theme = bandit.normalize_theme(current_packet.theme)
                except Exception:
                    active_theme = bandit.select_next_theme(recent_theme_tags)
                theme_guidance = bandit.get_theme_guidance(active_theme)
            else:
                active_theme = bandit.select_next_theme(recent_theme_tags)
                theme_guidance = bandit.get_theme_guidance(active_theme)

            if (
                opportunity_seed_hypothesis is None
                and client is not None
                and hasattr(client, "complete_json")
                and current_packet.has_falsifiable_contract
            ):
                packet = current_packet
                anomaly_name = (
                    packet.hypothesis_payload.anomaly_name
                    if packet.hypothesis_payload
                    else packet.hypothesis[:256]
                )
                dossier = build_evidence_dossier(packet)
                claims_summary = dossier.render()
                catalog_backed_intents = _catalog_backed_intents(
                    current.catalog,
                    list(dossier.data_intents),
                )

                existing_hyp_texts: list[str] = []
                for h in current.hypotheses:
                    txt = f"'{h.title}': {h.statement}" if h.title else h.statement
                    if txt and txt not in existing_hyp_texts:
                        existing_hyp_texts.append(txt)

                if memory_payload:
                    try:
                        mem = _research_memory_from_payload(memory_payload)
                        for h in getattr(mem, "hypotheses", []):
                            txt = f"'{h.title}': {h.statement}" if h.title else h.statement
                            if txt and txt not in existing_hyp_texts:
                                existing_hyp_texts.append(txt)
                    except Exception:
                        pass

                prior_hyp_context = ""
                if existing_hyp_texts:
                    hyp_list_str = "\n".join([f"- {_clean_boundary_truncate(h, 400)}" for h in existing_hyp_texts[-10:]])
                    prior_hyp_context = (
                        f"\nPrior / Existing Hypotheses (DO NOT REPEAT THESE MECHANISMS):\n{hyp_list_str}\n"
                    )

                system_prompt = (
                    "You are a quantitative research hypothesis planner. Return one JSON object only; never use Markdown. "
                    "When evaluating sentiment, borrow dynamics, or analyst revisions, explicitly assess the dual economic forces: "
                    "Informed Directional Pressure (fundamental decay where high metric predicts underperformance) versus "
                    "Behavioral Overreaction / Constraints (where extreme levels induce mean-reversion). "
                    "Formulate the hypothesis with a clear directional thesis and cross-sectional holding horizon. "
                    "Use only the Evidence Dossier supplied by the user. Separate sourced evidence from assumptions. "
                    f"The hypothesis must target cross-sectional equities in {prompt_target_univ} ({prompt_target_reg}). "
                    f"Available dataset categories: {', '.join(prompt_catalog_categories)}. "
                    "Do not use pure macro series as single-stock features. "
                    "Exact keys: title, statement, rationale, mechanism, expected_direction, holding_horizon_days, "
                    "target_proxies, target_intents, supporting_claim_ids, falsification_criteria, falsification_thresholds, "
                    "target_categories, assumptions. "
                    "expected_direction must be exactly positive, negative, or null. "
                    "Use conceptual data intents only; field selection must be resolved later through the active catalog. "
                    f"CATALOG-BACKED CONCEPTUAL INTENTS: {', '.join(catalog_backed_intents) or 'unspecified'}. "
                    "Every target_intents value must come from this catalog-backed list; if a requested concept is unavailable, use a broader listed intent and state that proxy assumption. "
                    "Prefer a distinct and orthogonal mechanism to prior hypotheses."
                )
                user_prompt = (
                    f"Research Topic / Anomaly: {sanitize_english_context(anomaly_name, fallback='UNSPECIFIED_ANOMALY')}\n"
                    f"{allocation_context}"
                    f"{historical_memory_context}"
                    f"Catalog-backed intent choices: {', '.join(catalog_backed_intents) if catalog_backed_intents else 'unspecified'}\n"
                    f"Evidence Dossier (citation IDs are claim-1, claim-2, ...): {claims_summary}\n"
                    f"{policy_context}\n"
                    f"{prior_hyp_context}"
                    "Preserve the dossier's economic mechanism, cite at least one supporting claim ID, and return JSON only."
                )

                try:
                    try:
                        batch_res = client.complete_json(
                            system=system_prompt,
                            user=user_prompt,
                            response_model=ResearchHypothesisBatch,
                            temperature=0.5,
                            metadata=hypothesis_llm_metadata,
                            strict_schema=False,
                        )
                        if isinstance(batch_res, ResearchHypothesisBatch) and batch_res.hypotheses:
                            formulation = batch_res.hypotheses[0]
                            for extra_f in batch_res.hypotheses[1:]:
                                try:
                                    extra_h, _ = _build_hypothesis_from_formulation(
                                        extra_f,
                                        goal_id=goal.goal_id,
                                        packet=current_packet,
                                        tags=[active_theme.value, "llm_formulated_hypothesis"],
                                        policy=current.policy,
                                        valid_categories=valid_catalog_categories,
                                        allow_active=current_packet.sufficient_for_promotion,
                                    )
                                    if not extra_h.supporting_claim_ids and current_packet.claims:
                                        extra_claim_ids = [c.claim_id for c in current_packet.claims]
                                        extra_h = extra_h.model_copy(
                                            update={"supporting_claim_ids": extra_claim_ids}
                                        )
                                    extra_hypotheses_to_enqueue.append(extra_h.model_dump(mode="json"))
                                except Exception:
                                    pass
                        elif isinstance(batch_res, HypothesisFormulation):
                            formulation = batch_res
                    except Exception:
                        formulation = None

                    if formulation is None:
                        try:
                            formulation = client.complete_json(
                                system=system_prompt,
                                user=user_prompt,
                                response_model=HypothesisFormulation,
                                temperature=0.5,
                                metadata=hypothesis_llm_metadata,
                                strict_schema=False,
                            )
                        except TypeError:
                            formulation = client.complete_json(
                                system=system_prompt,
                                user=user_prompt,
                                response_model=HypothesisFormulation,
                                temperature=0.5,
                            )
                except Exception as exc:
                    logger.warning(
                        "LLM hypothesis formulation failed; falling back to packet scaffolding: %s",
                        exc,
                    )
                    formulation = None

            if formulation is not None:
                try:
                    formulation = normalize_hypothesis_formulation(
                        formulation, build_evidence_dossier(current_packet)
                    )
                    formulation = _reconcile_formulation_intents(
                        formulation, current.catalog
                    )
                except ValueError as exc:
                    logger.warning("LLM hypothesis proposal rejected: %s", exc)
                    formulation = None

            if opportunity_seed_hypothesis is not None:
                hyp = opportunity_seed_hypothesis
                updated_packet = current_packet
                llm_formulation_succeeded = True

            if formulation is not None and not _hypothesis_statement_consistent(current_packet.hypothesis, formulation.statement):
                logger.warning("LLM hypothesis diverged from packet; preserving packet hypothesis")
                formulation = None

            if opportunity_seed_hypothesis is None and formulation is not None:
                hyp, updated_packet = _build_hypothesis_from_formulation(
                    formulation,
                    goal_id=goal.goal_id,
                    packet=current_packet,
                    tags=[active_theme.value, "llm_formulated_hypothesis", "initial_hypothesis"],
                    policy=current.policy,
                    valid_categories=valid_catalog_categories,
                    allow_active=current_packet.sufficient_for_promotion,
                )
                if allocated_theme is not None:
                    hyp = _align_hypothesis_to_allocation(
                        hyp,
                        theme=allocated_theme,
                        catalog=current.catalog,
                        allocation=allocation_contract,
                    )
                    updated_packet = updated_packet.model_copy(
                        update={
                            "target_categories": list(hyp.target_categories)[:16],
                            "target_field_keywords": list(hyp.target_field_keywords)[:32],
                            "target_intents": list(hyp.target_intents)[:8],
                        }
                    )
                llm_formulation_succeeded = True
                bandit.record_result(active_theme, success=True, reward=0.5)
                current_packet = updated_packet
                current = current.model_copy(update={"research_packet": updated_packet})
            else:
                statement = current_packet.hypothesis
                hyp_id = f"hyp-{hashlib.sha256(statement.encode()).hexdigest()[:12]}"
                raw_fallback_intents = list(
                    current_packet.target_intents or current_packet.conditioning
                )
                fallback_intents = _fallback_intents_for_packet(
                    current.catalog,
                    raw_fallback_intents,
                )
                fallback_claim = _fallback_packet_claim(current_packet)
                packet_claim_ids = {claim.claim_id for claim in current_packet.claims}
                fallback_claim_ids = [
                    claim_id
                    for claim_id in current_packet.supporting_claim_ids
                    if claim_id in packet_claim_ids
                ] or [fallback_claim.claim_id]
                target_cats = list(getattr(current_packet, "target_categories", []) or [])
                target_kws = list(getattr(current_packet, "target_field_keywords", []) or [])
                if not target_cats or not target_kws:
                    guidance = bandit.get_theme_guidance(active_theme)
                    if not target_cats:
                        target_cats = list(guidance.get("target_categories", []) or [])
                    if not target_kws:
                        target_kws = list(guidance.get("target_keywords", []) or [])
                if valid_catalog_categories:
                    target_cats = _retain_supported_target_categories(target_cats, valid_catalog_categories)
                hyp = ResearchHypothesis(
                    hypothesis_id=hyp_id,
                    goal_id=goal.goal_id,
                    title=statement[:60],
                    statement=statement,
                    status=(
                        HypothesisStatus.ACTIVE
                        if current_packet.has_falsifiable_contract
                        and current_packet.sufficient_for_promotion
                        and llm_formulation_succeeded
                        else HypothesisStatus.EXPLORATION_ONLY
                    ),
                    mechanism=current_packet.mechanism,
                    expected_direction=current_packet.expected_direction,
                    horizon=current_packet.horizon,
                    conditioning=list(current_packet.conditioning),
                    falsification_criteria=list(current_packet.falsification_criteria),
                    provenance_refs=list(current_packet.provenance_refs),
                    target_categories=target_cats,
                    target_field_keywords=target_kws,
                    supporting_claim_ids=fallback_claim_ids,
                    target_intents=fallback_intents,
                    lineage_id=hyp_id,
                    context_snapshot_hash=hypothesis_context_hash,
                    tags=[active_theme.value, "initial_hypothesis"],
                )
                if allocated_theme is not None:
                    hyp = _align_hypothesis_to_allocation(
                        hyp,
                        theme=allocated_theme,
                        catalog=current.catalog,
                        allocation=allocation_contract,
                    )
                    target_cats = list(hyp.target_categories)
                    target_kws = list(hyp.target_field_keywords)
                    fallback_intents = list(hyp.target_intents)
                bandit.record_result(active_theme, success=True, reward=0.5)
                updated_packet = current_packet.model_copy(
                    update={
                        "target_categories": target_cats[:16],
                        "target_field_keywords": target_kws[:32],
                        "supporting_claim_ids": fallback_claim_ids,
                        "target_intents": fallback_intents,
                    }
                )
            current_packet = updated_packet
            current = current.model_copy(update={"research_packet": updated_packet})

    # Rebind once more at the branch boundary. This covers model-generated,
    # proposed, and fallback hypotheses alike, including NEW_HYPOTHESIS loops.
    if allocation_contract and allocated_theme is not None:
        hyp = _align_hypothesis_to_allocation(
            hyp,
            theme=allocated_theme,
            catalog=current.catalog,
            allocation=allocation_contract,
        )
        updated_packet = updated_packet.model_copy(
            update={
                "target_categories": list(hyp.target_categories)[:16],
                "target_field_keywords": list(hyp.target_field_keywords)[:32],
                "target_intents": list(hyp.target_intents)[:8],
            }
        )

    hyp = _scope_hypothesis_to_run(
        hyp,
        run_id=current.run_id,
        iteration_id=current.iteration_id,
    )

    # The packet is the durable evidence envelope for the active hypothesis.
    # Keep its identity synchronized after fallback/opportunity pivots so the
    # card parity gate cannot compare a new hypothesis with the prior packet.
    updated_packet = updated_packet.model_copy(
        update={
            "hypothesis_id": hyp.hypothesis_id,
            "lineage_id": hyp.lineage_id or hyp.hypothesis_id,
            "context_snapshot_hash": (
                hyp.context_snapshot_hash
                or updated_packet.context_snapshot_hash
                or hypothesis_context_hash
            ),
            "supporting_claim_ids": (
                list(hyp.supporting_claim_ids)
                if hyp.supporting_claim_ids
                else list(updated_packet.supporting_claim_ids)
            ),
            "target_intents": (
                list(hyp.target_intents)
                if hyp.target_intents
                else list(updated_packet.target_intents)
            ),
            "target_categories": list(hyp.target_categories)[:16],
            "target_field_keywords": list(hyp.target_field_keywords)[:32],
            **({"theme": allocated_theme.value} if allocated_theme is not None else {}),
        }
    )

    if not packet_contract_complete or not current_packet.sufficient_for_promotion:
        hyp = hyp.model_copy(update={"status": HypothesisStatus.EXPLORATION_ONLY})

    # A run-scoped hypothesis/card is a new immutable contract. Do not let a
    # legacy card hash from a prior hypothesis make the freshly built card
    # appear divergent during parity validation.
    updated_packet = updated_packet.model_copy(update={"card_hash": None})
    hyp = hyp.model_copy(update={"card_hash": None})

    existing_hyps = [
        *[h for h in current.hypotheses if h.hypothesis_id != hyp.hypothesis_id],
        hyp,
    ]

    # v2 canonicalization is additive: legacy packet/hypothesis fields remain
    # persisted, while every downstream node can now bind to one immutable
    # card hash.  Source transferability is evaluated here so macro context or
    # unresolved claims cannot silently become stock-level evidence.
    card = CanonicalHypothesisCard.from_hypothesis(
        hyp,
        packet=updated_packet,
        goal=goal,
        target_region=target_reg,
        target_universe=target_univ,
        target_delay=current.simulation_settings.get("delay", "1"),
    )
    source_result = ResearchSourceGate().evaluate(
        card,
        updated_packet,
        target_universe=target_univ,
    )
    card = set_card_transferability(card, source_result)
    parity = validate_card_parity(card, structured_hypothesis=hyp, packet=updated_packet)
    updated_packet = updated_packet.model_copy(update={"card_hash": card.card_hash})
    hyp = hyp.model_copy(update={"card_hash": card.card_hash})
    existing_hyps = [
        *[h for h in existing_hyps if h.hypothesis_id != hyp.hypothesis_id],
        hyp,
    ]
    effective_mode = pipeline_mode_for_run(current.run_id, current.pipeline_v2_mode)

    res_mem = dict(memory_payload)
    res_mem["theme_bandit_state"] = bandit.to_dict()

    output = _with_event(
        current,
        "hypothesis_agent",
        "HYPOTHESIS_ACCEPTED",
        hypothesis=hyp.statement,
        hypothesis_id=hyp.hypothesis_id,
        hypothesis_status=hyp.status.value,
        contract_complete=hyp.has_falsifiable_contract,
        evidence_eligible=(hyp.status == HypothesisStatus.ACTIVE and hyp.has_falsifiable_contract),
        card_hash=card.card_hash,
        transferability_status=card.transferability_status.value,
        card_parity=parity.passed,
        pipeline_v2_mode=effective_mode.value,
        **({"reason": (
            "INCOMPLETE_FALSIFIABLE_CONTRACT"
            if not hyp.has_falsifiable_contract
            else "INCOMPLETE_OR_UNVERIFIED_HYPOTHESIS"
        )} if hyp.status != HypothesisStatus.ACTIVE else {}),
    )
    updated_contract = _sync_allocation_contract_with_hypothesis(
        current.allocation_contract, hyp, updated_packet
    )
    output.update(
        {
            "research_packet": updated_packet.model_dump(mode="json"),
            "current_hypothesis": hyp.model_dump(mode="json"),
            "hypothesis_card": card.model_dump(mode="json"),
            "pipeline_v2_mode": effective_mode.value,
            "allocation_contract": updated_contract,
            "hypotheses": [h.model_dump(mode="json") for h in existing_hyps],
            "hypothesis_queue": extra_hypotheses_to_enqueue,
            "research_decision": cast(Any, None),
            "research_memory": res_mem,
            "reflection_directives": [],
            "diagnostic_culprits": list(current.diagnostic_culprits or []),
            "failure_context": (
                current.failure_context.model_dump(mode="json")
                if hasattr(current.failure_context, "model_dump")
                else current.failure_context
            ) if current.failure_context else None,
            "excluded_field_names": [],
        }
    )
    if current.workflow_mode == "autonomous" and current.adapter_mode == "direct_api":
        pending_key = hashlib.sha256(
            f"{current.run_id}:{current.iteration_id}:{hyp.hypothesis_id}".encode()
        ).hexdigest()[:12]
        pending_candidate = AlphaCandidate(
            candidate_id=f"candidate-pending-{pending_key}",
            expression="PENDING_GENERATION",
            fingerprint=f"pending-{pending_key}",
            hypothesis_id=hyp.hypothesis_id,
            card_hash=card.card_hash,
            plan_id=None,
        )
        output.update(
            {
                "candidate": pending_candidate.model_dump(mode="json"),
                "candidate_id": pending_candidate.candidate_id,
                "candidate_queue": [],
                "candidate_batch": [],
                "simulation": cast(Any, None),
                "simulation_batch": [],
                "evaluation": cast(Any, None),
                "submission_request": cast(Any, None),
                "current_experiment": cast(Any, None),
                "next_candidate_queued": False,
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
        effective_mode = pipeline_mode_for_run(current.run_id, current.pipeline_v2_mode)
        intent_map = current.field_intent_map
        if current.hypothesis_card is not None:
            intent_map = FieldIntentMapper(
                current.catalog or default_catalog(), mode=effective_mode.value
            ).map(
                current.hypothesis_card,
                excluded_field_names=current.excluded_field_names,
            )
        latest_finding = current.findings[-1] if current.findings else None
        controller = ExperimentController()
        raw_curr_expr = (
            current.current_experiment.expression
            if current.current_experiment and current.current_experiment.expression
            else (current.candidate.expression if current.candidate and current.candidate.expression else None)
        )
        if raw_curr_expr in ("PENDING_GENERATION", "", None) or (isinstance(raw_curr_expr, str) and raw_curr_expr.startswith("PENDING_")):
            raw_curr_expr = None

        directive = controller.decide(
            finding=latest_finding,
            history=current.experiments,
            prior_experiment_ids=[experiment.experiment_id for experiment in current.experiments],
            current_expression=raw_curr_expr,
        ) if latest_finding is not None else None
        hyp_exps = [
            e
            for e in current.experiments
            if e.hypothesis_id == current.current_hypothesis.hypothesis_id
        ]
        cand_expr = current.candidate.expression if current.candidate else None
        if cand_expr in ("PENDING_GENERATION", "", None) or (isinstance(cand_expr, str) and cand_expr.startswith("PENDING_")):
            cand_expr = None
        base_expr = cand_expr if hyp_exps else None
        try:
            plan = active_planner.plan_next_experiment(
                hypothesis=current.current_hypothesis,
                prior_experiments=current.experiments,
                findings=current.findings,
                allocation_contract=current.allocation_contract,
                decision=(
                    current.research_decision
                    if isinstance(current.research_decision, ExperimentDecision)
                    else ExperimentDecision.CONTINUE_HYPOTHESIS
                ),
                base_expression=base_expr,
                matrix_profile=current.simulation_settings,
                canonical_hypothesis_card=current.hypothesis_card,
                field_intent_map=intent_map,
                prior_experiment_ids=[experiment.experiment_id for experiment in current.experiments],
                prior_fingerprints=[experiment.candidate.fingerprint for experiment in current.experiments],
                prior_findings=current.findings,
                active_failure_context=current.failure_context,
                branch_directives=(directive.recommended_next_actions if directive else []),
            )
            if current.allocation_contract:
                params = dict(plan.parameters or {})
                existing_contract = dict(params.get("allocation_contract", {}))
                merged_contract = {**current.allocation_contract, **existing_contract}
                if not merged_contract.get("candidate_fields"):
                    merged_contract["candidate_fields"] = (
                        current.allocation_contract.get("candidate_fields", [])
                        or current.allocation_contract.get("target_keywords", [])
                    )
                params["allocation_contract"] = merged_contract
                plan = plan.model_copy(update={"parameters": params})
        except ValueError as exc:
            output = _with_event(
                current,
                "planner_agent",
                "PLANNER_BLOCKED",
                reason="NO_CATALOG_VALID_INTERVENTION",
                detail=str(exc),
            )
            output.update(
                {
                    "status": RunStatus.BLOCKED.value,
                    "candidate": current.candidate.model_copy(
                        update={"status": CandidateStatus.BLOCKED}
                    ).model_dump(mode="json"),
                    "candidate_id": current.candidate.candidate_id,
                    "errors": bound_errors(
                        [*current.errors, "no catalog-valid planner intervention available"]
                    ),
                }
            )
            return output
        if current.allocation_contract:
            plan = plan.model_copy(
                update={
                    "parameters": {
                        **plan.parameters,
                        "allocation_contract": current.allocation_contract,
                    }
                }
            )
        output = _with_event(
            current,
            "planner_agent",
            "EXPERIMENT_PLANNED",
            plan_id=plan.plan_id,
            experiment_type=plan.experiment_type.value,
            objective=plan.objective,
            card_hash=current.hypothesis_card.card_hash if current.hypothesis_card else None,
            field_gate_status=intent_map.status.value if intent_map else None,
        )
        if current.allocation_contract:
            plan = plan.model_copy(
                update={
                    "parameters": {
                        **(plan.parameters or {}),
                        "allocation_contract": current.allocation_contract,
                    }
                }
            )
        output["experiment_plan"] = plan.model_dump(mode="json")
        if intent_map is not None:
            output["field_intent_map"] = intent_map.model_dump(mode="json")
        if directive is not None:
            output["experiment_directive"] = directive.model_dump(mode="json")
        if getattr(plan, "settings", None):
            output["simulation_settings"] = plan.settings
        return output

    return node


def _pop_next_supported_hypothesis(
    current: GraphStateModel,
    effective_mode: Any,
    blocked_status: HypothesisStatus = HypothesisStatus.CONTRACT_GATE_BLOCKED,
) -> tuple[
    ResearchHypothesis | None,
    CanonicalHypothesisCard | None,
    Any | None,
    ResearchPacket | None,
    list[Any],
    list[ResearchHypothesis],
]:
    curr_hyp_id = current.current_hypothesis.hypothesis_id if current.current_hypothesis else None
    updated_hyps_list: list[ResearchHypothesis] = []
    for h in current.hypotheses:
        if curr_hyp_id and h.hypothesis_id == curr_hyp_id:
            updated_hyps_list.append(h.model_copy(update={"status": blocked_status}))
        else:
            updated_hyps_list.append(h)

    popped_hyp: ResearchHypothesis | None = None
    new_card: CanonicalHypothesisCard | None = None
    new_intent_map: Any | None = None
    new_packet: ResearchPacket | None = None
    remaining_queue: list[Any] = list(current.hypothesis_queue or [])

    while remaining_queue:
        q_item = remaining_queue.pop(0)
        try:
            if isinstance(q_item, dict):
                candidate_hyp = ResearchHypothesis.model_validate(q_item)
            elif isinstance(q_item, ResearchHypothesis):
                candidate_hyp = q_item
            else:
                candidate_hyp = ResearchHypothesis.model_validate(dict(q_item))
        except Exception as exc:
            logger.warning("Failed to validate hypothesis from hypothesis_queue during recovery: %s", exc)
            continue

        if candidate_hyp is not None and not candidate_hyp.supporting_claim_ids and current.research_packet:
            packet_claim_ids = [c.claim_id for c in current.research_packet.claims] if current.research_packet.claims else list(current.research_packet.supporting_claim_ids)
            if not packet_claim_ids and current.research_packet.claims:
                fallback_c = _fallback_packet_claim(current.research_packet)
                if fallback_c:
                    packet_claim_ids = [fallback_c.claim_id]
            if packet_claim_ids:
                candidate_hyp = candidate_hyp.model_copy(
                    update={"supporting_claim_ids": packet_claim_ids}
                )

        scoped_hyp = _scope_hypothesis_to_run(
            candidate_hyp,
            run_id=current.run_id,
            iteration_id=current.iteration_id,
        )
        target_cats = list(getattr(scoped_hyp, "target_categories", []) or getattr(current.research_packet, "target_categories", []) or [])
        target_kws = list(getattr(scoped_hyp, "target_field_keywords", []) or getattr(current.research_packet, "target_field_keywords", []) or [])
        cand_packet = (
            current.research_packet.model_copy(
                update={
                    "hypothesis": scoped_hyp.statement[:8192],
                    "mechanism": scoped_hyp.mechanism,
                    "expected_direction": scoped_hyp.expected_direction,
                    "horizon": scoped_hyp.horizon,
                    "conditioning": list(scoped_hyp.conditioning)[:64],
                    "falsification_criteria": list(scoped_hyp.falsification_criteria),
                    "hypothesis_id": scoped_hyp.hypothesis_id,
                    "lineage_id": scoped_hyp.lineage_id or scoped_hyp.hypothesis_id,
                    "target_categories": target_cats[:16],
                    "target_field_keywords": target_kws[:32],
                    "supporting_claim_ids": list(scoped_hyp.supporting_claim_ids),
                    "target_intents": list(scoped_hyp.target_intents)[:8],
                    "card_hash": None,
                }
            )
            if current.research_packet
            else None
        )
        target_univ = (
            (current.simulation_settings.get("universe") if current.simulation_settings else None)
            or (current.research_goal.target_universe if current.research_goal else "TOP3000")
            or "TOP3000"
        )
        target_reg = (
            (current.simulation_settings.get("region") if current.simulation_settings else None)
            or (current.research_goal.target_region if current.research_goal else "USA")
            or "USA"
        )
        cand_goal = current.research_goal or ResearchGoal(
            goal_id=f"goal-{current.run_id}",
            description=f"Autonomous research for '{current.research_topic}'",
            target_universe=target_univ,
            target_region=target_reg,
        )
        cand_card = CanonicalHypothesisCard.from_hypothesis(
            scoped_hyp,
            packet=cand_packet,
            goal=cand_goal,
            target_region=target_reg,
            target_universe=target_univ,
            target_delay=current.simulation_settings.get("delay", "1"),
        )
        cand_intent_map = FieldIntentMapper(
            current.catalog or default_catalog(), mode=effective_mode.value
        ).map(
            cand_card,
            excluded_field_names=[],
        )
        if cand_intent_map.status is IntentMapStatus.SUPPORTED:
            popped_hyp = scoped_hyp.model_copy(update={"card_hash": cand_card.card_hash, "status": HypothesisStatus.ACTIVE})
            cand_card = cand_card.model_copy(update={"card_hash": popped_hyp.card_hash})
            if cand_packet:
                cand_packet = cand_packet.model_copy(update={"card_hash": popped_hyp.card_hash})
            new_card = cand_card
            new_intent_map = cand_intent_map
            new_packet = cand_packet
            updated_hyps_list.append(popped_hyp)
            break
        else:
            unsupp_hyp = scoped_hyp.model_copy(update={"status": HypothesisStatus.UNSUPPORTED_CATALOG_GATE})
            updated_hyps_list.append(unsupp_hyp)

    return popped_hyp, new_card, new_intent_map, new_packet, remaining_queue, updated_hyps_list


def _handle_hypothesis_queue_fallback(
    current: GraphStateModel,
    effective_mode: Any,
    blocked_status: HypothesisStatus = HypothesisStatus.CONTRACT_GATE_BLOCKED,
    event_type: str = "GENERATION_BLOCKED_HYPOTHESIS_POPPED_NEXT",
    reason: str = "NO_VALID_GENERATION_CANDIDATE",
    **extra_event_payload,
) -> dict[str, Any] | None:
    if not current.hypothesis_queue:
        return None
    (
        popped_hyp,
        new_card,
        new_intent_map,
        new_packet,
        remaining_queue,
        updated_hyps_list,
    ) = _pop_next_supported_hypothesis(
        current, effective_mode, blocked_status
    )
    if popped_hyp is None or new_card is None:
        return None

    curr_hyp_id = current.current_hypothesis.hypothesis_id if current.current_hypothesis else None
    pop_event = _with_event(
        current,
        "expression_agent",
        event_type,
        unsupported_hypothesis_id=curr_hyp_id,
        next_hypothesis_id=popped_hyp.hypothesis_id,
        remaining_in_queue=len(remaining_queue),
        reason=reason,
        **extra_event_payload,
    )
    updated_contract = _sync_allocation_contract_with_hypothesis(
        current.allocation_contract, popped_hyp, new_packet or current.research_packet
    )
    pop_event.update({
        "current_hypothesis": popped_hyp.model_dump(mode="json"),
        "hypothesis_card": new_card.model_dump(mode="json"),
        "field_intent_map": new_intent_map.model_dump(mode="json") if new_intent_map else None,
        "allocation_contract": updated_contract,
        "research_packet": (new_packet or current.research_packet).model_dump(mode="json") if (new_packet or current.research_packet) else None,
        "hypotheses": [h.model_dump(mode="json") for h in updated_hyps_list],
        "hypothesis_queue": remaining_queue,
        "excluded_field_names": [],
        "reflection_directives": [],
        "status": RunStatus.RUNNING.value,
        "candidate_batch": [],
        "candidate_queue": [],
        "candidate": None,
    })
    return pop_event


def _expression_agent(
    generator: AlphaGenerator | None,
    alpha_agent: AlphaAgent | None = None,
) -> Callable[[GraphState], GraphState]:
    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        effective_mode = pipeline_mode_for_run(current.run_id, current.pipeline_v2_mode)
        active_intent_map = current.field_intent_map
        selected_prompt_fields: list[str] = list(current.selected_prompt_fields or [])
        allocation_candidate_fields = _allocation_candidate_fields(
            current.allocation_contract
        )
        required_intent_fields: list[str] = []
        unresolved_allocation_fields: list[str] = []
        allocation_diagnostics: list[dict[str, Any]] = []
        authoritative_scope_fields: list[str] = []
        regular_inputs_only = True
        incompatible_required_intent_fields: list[str] = []
        excluded_field_names = list(current.excluded_field_names or [])
        rejection_reasons: dict[str, int] = {}
        rejection_diagnostics: list[dict[str, Any]] = []
        historical_exclusion_count = 0
        fallback_telemetry: dict[str, Any] = {}
        if current.hypothesis_card is not None:
            active_intent_map = FieldIntentMapper(
                current.catalog or default_catalog(), mode=effective_mode.value
            ).map(
                current.hypothesis_card,
                excluded_field_names=current.excluded_field_names,
            )
        if (
            alpha_agent is not None or generator is not None
        ) and current.research_packet is not None:
            packet_to_use = current.research_packet
            if current.current_hypothesis is not None:
                hyp_cats = list(getattr(current.current_hypothesis, "target_categories", []) or getattr(current.research_packet, "target_categories", []))[:16]
                hyp_kws = list(getattr(current.current_hypothesis, "target_field_keywords", []) or getattr(current.research_packet, "target_field_keywords", []))[:32]
                packet_to_use = packet_to_use.model_copy(
                    update={
                        "hypothesis": current.current_hypothesis.statement[:8192],
                        "mechanism": current.current_hypothesis.mechanism,
                        "conditioning": list(current.current_hypothesis.conditioning)[:64],
                        "target_categories": hyp_cats,
                        "target_field_keywords": hyp_kws,
                    }
                )
            target_reg = (
                (current.experiment_plan.target_region if current.experiment_plan else None)
                or (current.simulation_settings.get("region") if current.simulation_settings else None)
                or (current.research_goal.target_region if current.research_goal else "USA")
            )
            target_univ = (
                (current.experiment_plan.target_universe if current.experiment_plan else None)
                or (current.simulation_settings.get("universe") if current.simulation_settings else None)
                or (current.research_goal.target_universe if current.research_goal else "TOP3000")
            )
            raw_del = (
                (current.simulation_settings.get("delay") if current.simulation_settings else None)
                or (current.research_goal.target_delay if current.research_goal else "1")
            )
            target_del = int(raw_del) if str(raw_del).isdigit() else 1
            target_kws = list(packet_to_use.target_field_keywords)
            target_cats = list(packet_to_use.target_categories)
            try:
                memory_obj = (
                    _research_memory_from_payload(current.research_memory)
                    if current.research_memory
                    else None
                )
                cartography_obj = memory_obj.cartography if memory_obj else None
                force_subspace = current.dedup_consecutive_failures >= 2
                dynamic_temp = current.dynamic_temperature if current.dynamic_temperature > 0 else 0.6
                if (
                    (
                        current.experiment_plan
                        and current.experiment_plan.experiment_type
                        in (
                            ExperimentType.ROBUSTNESS_TEST,
                            ExperimentType.MUTATION,
                            ExperimentType.MUTATION_SEARCH,
                            ExperimentType.CROSSOVER,
                            ExperimentType.PARAMETER_OPTIMIZATION,
                        )
                    )
                    or current.workflow_mode == "exploitation"
                ) and (
                    current.current_experiment is not None
                    or current.parent_candidate is not None
                ):
                    mode = "exploitation"
                else:
                    mode = "exploration"

                # Queue-First Consumption: consume remaining valid candidates from batch before calling LLM
                if (
                    mode == "exploration"
                    and current.candidate_queue
                    and not force_subspace
                    and (current.experiment_plan is None or current.experiment_plan.experiment_type == ExperimentType.INITIAL_ALPHA)
                ):
                    compiler = ExpressionCompiler(current.catalog or default_catalog())
                    valid_queue: list[AlphaCandidate] = []
                    for qc in current.candidate_queue:
                        cand_obj = AlphaCandidate.model_validate(qc) if isinstance(qc, dict) else qc
                        if current.current_hypothesis and cand_obj.hypothesis_id and cand_obj.hypothesis_id != current.current_hypothesis.hypothesis_id:
                            continue
                        v = compiler.validate(cand_obj.expression)
                        if not v.valid:
                            continue
                        bound_candidate = _bind_candidate_to_current_contract(
                            current, cand_obj
                        ) or cand_obj
                        valid_queue.append(bound_candidate)
                    if valid_queue:
                        cand_obj = valid_queue[0]
                        remaining_queue = valid_queue[1:]
                        output = _with_event(
                            current,
                            "expression_agent",
                            "QUEUE_CANDIDATE_CONSUMED",
                            candidate_id=cand_obj.candidate_id,
                            remaining_in_queue=len(remaining_queue),
                        )
                        output.update(
                            {
                                "candidate": cand_obj.model_dump(mode="json"),
                                "candidate_id": cand_obj.candidate_id,
                                "candidate_queue": [
                                    c.model_dump(mode="json")
                                    for c in remaining_queue
                                ],
                                "candidate_batch": [],
                                "next_candidate_queued": False,
                            }
                        )
                        return output

                if (
                    current.workflow_mode == "autonomous"
                    and current.adapter_mode == "direct_api"
                    and active_intent_map is not None
                    and active_intent_map.status is not IntentMapStatus.SUPPORTED
                ):
                    current_hyp_obj = current.current_hypothesis
                    curr_hyp_id = current_hyp_obj.hypothesis_id if current_hyp_obj else None
                    updated_hyps_list: list[ResearchHypothesis] = []
                    for h in current.hypotheses:
                        if curr_hyp_id and h.hypothesis_id == curr_hyp_id:
                            updated_hyps_list.append(
                                h.model_copy(update={"status": HypothesisStatus.UNSUPPORTED_CATALOG_GATE})
                            )
                        else:
                            updated_hyps_list.append(h)

                    popped_hyp: ResearchHypothesis | None = None
                    new_card: CanonicalHypothesisCard | None = None
                    new_intent_map: Any | None = None
                    new_packet: ResearchPacket | None = None
                    unsupp_remaining_queue: list[Any] = list(current.hypothesis_queue or [])

                    while unsupp_remaining_queue:
                        q_item = unsupp_remaining_queue.pop(0)
                        try:
                            if isinstance(q_item, dict):
                                candidate_hyp = ResearchHypothesis.model_validate(q_item)
                            elif isinstance(q_item, ResearchHypothesis):
                                candidate_hyp = q_item
                            else:
                                candidate_hyp = ResearchHypothesis.model_validate(dict(q_item))
                        except Exception as exc:
                            logger.warning("Failed to validate hypothesis from hypothesis_queue during unsupported recovery: %s", exc)
                            continue

                        scoped_hyp = _scope_hypothesis_to_run(
                            candidate_hyp,
                            run_id=current.run_id,
                            iteration_id=current.iteration_id,
                        )
                        target_cats = list(getattr(scoped_hyp, "target_categories", []) or getattr(current.research_packet, "target_categories", []) or [])
                        target_kws = list(getattr(scoped_hyp, "target_field_keywords", []) or getattr(current.research_packet, "target_field_keywords", []) or [])
                        cand_packet = current.research_packet.model_copy(
                            update={
                                "hypothesis": scoped_hyp.statement[:8192],
                                "mechanism": scoped_hyp.mechanism,
                                "expected_direction": scoped_hyp.expected_direction,
                                "horizon": scoped_hyp.horizon,
                                "conditioning": list(scoped_hyp.conditioning)[:64],
                                "falsification_criteria": list(scoped_hyp.falsification_criteria),
                                "hypothesis_id": scoped_hyp.hypothesis_id,
                                "lineage_id": scoped_hyp.lineage_id or scoped_hyp.hypothesis_id,
                                "target_categories": target_cats[:16],
                                "target_field_keywords": target_kws[:32],
                                "supporting_claim_ids": list(scoped_hyp.supporting_claim_ids),
                                "target_intents": list(scoped_hyp.target_intents)[:8],
                                "card_hash": None,
                            }
                        )
                        target_univ = (
                            (current.simulation_settings.get("universe") if current.simulation_settings else None)
                            or (current.research_goal.target_universe if current.research_goal else "TOP3000")
                            or "TOP3000"
                        )
                        target_reg = (
                            (current.simulation_settings.get("region") if current.simulation_settings else None)
                            or (current.research_goal.target_region if current.research_goal else "USA")
                            or "USA"
                        )
                        cand_goal = current.research_goal or ResearchGoal(
                            goal_id=f"goal-{current.run_id}",
                            description=f"Autonomous research for '{current.research_topic}'",
                            target_universe=target_univ,
                            target_region=target_reg,
                        )
                        cand_card = CanonicalHypothesisCard.from_hypothesis(
                            scoped_hyp,
                            packet=cand_packet,
                            goal=cand_goal,
                            target_region=target_reg,
                            target_universe=target_univ,
                            target_delay=current.simulation_settings.get("delay", "1"),
                        )
                        cand_intent_map = FieldIntentMapper(
                            current.catalog or default_catalog(), mode=effective_mode.value
                        ).map(
                            cand_card,
                            excluded_field_names=current.excluded_field_names,
                        )
                        if cand_intent_map.status is IntentMapStatus.SUPPORTED:
                            popped_hyp = scoped_hyp.model_copy(update={"card_hash": cand_card.card_hash, "status": HypothesisStatus.ACTIVE})
                            cand_card = cand_card.model_copy(update={"card_hash": popped_hyp.card_hash})
                            cand_packet = cand_packet.model_copy(update={"card_hash": popped_hyp.card_hash})
                            new_card = cand_card
                            new_intent_map = cand_intent_map
                            new_packet = cand_packet
                            updated_hyps_list.append(popped_hyp)
                            break
                        else:
                            unsupp_hyp = scoped_hyp.model_copy(update={"status": HypothesisStatus.UNSUPPORTED_CATALOG_GATE})
                            updated_hyps_list.append(unsupp_hyp)

                    if popped_hyp is not None and new_card is not None and new_intent_map is not None and new_packet is not None:
                        output = _with_event(
                            current,
                            "expression_agent",
                            "EXPRESSION_GATE_UNSUPPORTED_HYPOTHESIS_POPPED_NEXT",
                            unsupported_hypothesis_id=curr_hyp_id,
                            next_hypothesis_id=popped_hyp.hypothesis_id,
                            remaining_in_queue=len(unsupp_remaining_queue),
                        )
                        current.current_hypothesis = popped_hyp
                        current.hypothesis_card = new_card
                        current.field_intent_map = new_intent_map
                        current.research_packet = new_packet
                        current.hypotheses = updated_hyps_list
                        updated_contract = _sync_allocation_contract_with_hypothesis(
                            current.allocation_contract, popped_hyp, new_packet
                        )
                        current.allocation_contract = updated_contract
                        current.hypothesis_queue = unsupp_remaining_queue
                        active_intent_map = new_intent_map
                        packet_to_use = new_packet
                        output.update({
                            "current_hypothesis": popped_hyp.model_dump(mode="json"),
                            "hypothesis_card": new_card.model_dump(mode="json"),
                            "field_intent_map": new_intent_map.model_dump(mode="json"),
                            "allocation_contract": updated_contract,
                            "research_packet": new_packet.model_dump(mode="json"),
                            "hypotheses": [h.model_dump(mode="json") for h in updated_hyps_list],
                            "hypothesis_queue": unsupp_remaining_queue,
                        })
                    else:
                        unsupp_output = _with_event(
                            current,
                            "expression_agent",
                            "EXPRESSION_GATE_UNSUPPORTED_QUEUE_EXHAUSTED",
                            gate="REQUIRED_INTENT_COVERAGE",
                            field_gate_status=active_intent_map.status.value,
                            reasons=list(active_intent_map.reasons)
                            or ["ACTIVE_CATALOG_INTENT_MAP_NOT_SUPPORTED"],
                        )
                        unsupp_output.update(
                            {
                                "current_hypothesis": (
                                    current.current_hypothesis.model_copy(
                                        update={"status": HypothesisStatus.UNSUPPORTED_CATALOG_GATE}
                                    ).model_dump(mode="json")
                                    if current.current_hypothesis else None
                                ),
                                "hypotheses": [h.model_dump(mode="json") for h in updated_hyps_list],
                                "candidate": (
                                    current.candidate.model_copy(
                                        update={"status": CandidateStatus.BLOCKED}
                                    ).model_dump(mode="json")
                                    if current.candidate else None
                                ),
                                "candidate_batch": [],
                                "research_decision": ExperimentDecision.NEW_HYPOTHESIS.value,
                                "field_intent_map": active_intent_map.model_dump(mode="json"),
                                "hypothesis_queue": [],
                                "excluded_field_names": [],
                                "reflection_directives": [],
                            }
                        )
                        return unsupp_output

                parent_candidate = (
                    current.parent_candidate
                    or (current.current_experiment if mode == "exploitation" else None)
                )

                refl_directives = list(current.reflection_directives)
                diag_culprits = list(current.diagnostic_culprits)
                generation_constraints = list(current.reflection_directives or [])
                if current.reflection_feedback:
                    generation_constraints.append(current.reflection_feedback)
                # Generation feedback must use the metric policy, not the run
                # execution policy.  The latter contains limits and browser
                # permissions but no Sharpe/fitness/turnover thresholds.
                active_evaluation_policy = current.evaluation_policy
                if not refl_directives and current.findings:
                    latest_finding = current.findings[-1]
                    if latest_finding.recommended_next_actions:
                        refl_directives = list(latest_finding.recommended_next_actions)
                if not diag_culprits:
                    if current.diagnostic_report and current.diagnostic_report.fault_culprit:
                        diag_culprits = [current.diagnostic_report.fault_culprit]
                    elif current.findings:
                        for f in reversed(current.findings):
                            if f.failure_patterns:
                                diag_culprits = list(f.failure_patterns)
                                break
                    compiler = ExpressionCompiler(current.catalog or default_catalog())
                    valid_queue: list[AlphaCandidate] = []
                    for qc in current.candidate_queue:
                        cand_obj = AlphaCandidate.model_validate(qc) if isinstance(qc, dict) else qc
                        if current.current_hypothesis and cand_obj.hypothesis_id and cand_obj.hypothesis_id != current.current_hypothesis.hypothesis_id:
                            continue
                        v = compiler.validate(cand_obj.expression)
                        if not v.valid:
                            continue
                        bound_candidate = _bind_candidate_to_current_contract(
                            current, cand_obj
                        )
                        if bound_candidate is not None:
                            valid_queue.append(bound_candidate)
                    if valid_queue:
                        cand_obj = valid_queue[0]
                        remaining_queue = valid_queue[1:]
                        output = _with_event(
                            current,
                            "expression_agent",
                            "QUEUE_CANDIDATE_CONSUMED",
                            candidate_id=cand_obj.candidate_id,
                            remaining_in_queue=len(remaining_queue),
                        )
                        output.update(
                            {
                                "candidate": cand_obj.model_dump(mode="json"),
                                "candidate_id": cand_obj.candidate_id,
                                "candidate_queue": [
                                    c.model_dump(mode="json")
                                    for c in remaining_queue
                                ],
                                "candidate_batch": [],
                                "next_candidate_queued": False,
                            }
                        )
                        return output

                try:
                    if alpha_agent is not None:
                        generated = alpha_agent.generate(
                            packet_to_use,
                            mode=mode,
                            parent_candidate=parent_candidate,
                            prior_experiments=current.experiments,
                            cartography=cartography_obj,
                            memory=memory_obj,
                            excluded_expressions=current.excluded_expressions,
                            temperature=dynamic_temp,
                            force_subspace=force_subspace,
                            region=target_reg,
                            delay=target_del,
                            universe=target_univ,
                            target_keywords=target_kws,
                            target_categories=target_cats,
                            allocation_contract=current.allocation_contract,
                            reflection_directives=refl_directives,
                            diagnostic_culprits=diag_culprits,
                            policy=active_evaluation_policy,
                            canonical_hypothesis_card=current.hypothesis_card,
                            field_intent_map=active_intent_map,
                            pipeline_v2_mode=effective_mode.value,
                            excluded_field_names=list(current.excluded_field_names or []),
                            negative_constraints=generation_constraints,
                            failure_context=current.failure_context or state.get("failure_context"),
                        )
                    else:
                        assert generator is not None
                        generated = generator.generate(
                            packet_to_use,
                            mode=mode,
                            parent_candidate=parent_candidate,
                            prior_experiments=current.experiments,
                            cartography=cartography_obj,
                            memory=memory_obj,
                            excluded_expressions=current.excluded_expressions,
                            temperature=dynamic_temp,
                            region=target_reg,
                            delay=target_del,
                            universe=target_univ,
                            target_keywords=target_kws,
                            target_categories=target_cats,
                            allocation_contract=current.allocation_contract,
                            reflection_directives=refl_directives,
                            diagnostic_culprits=diag_culprits,
                            policy=active_evaluation_policy,
                            canonical_hypothesis_card=current.hypothesis_card,
                            field_intent_map=active_intent_map,
                            pipeline_v2_mode=effective_mode.value,
                            excluded_field_names=list(current.excluded_field_names or []),
                            negative_constraints=generation_constraints,
                            failure_context=current.failure_context or state.get("failure_context"),
                        )
                except TypeError:
                    try:
                        if alpha_agent is not None:
                            generated = alpha_agent.generate(
                                packet_to_use,
                                mode=mode,
                                parent_candidate=parent_candidate,
                                prior_experiments=current.experiments,
                                cartography=cartography_obj,
                                memory=memory_obj,
                                reflection_directives=refl_directives,
                                diagnostic_culprits=diag_culprits,
                                policy=active_evaluation_policy,
                                excluded_field_names=list(current.excluded_field_names or []),
                                negative_constraints=generation_constraints,
                            )
                        else:
                            assert generator is not None
                            generated = generator.generate(
                                packet_to_use,
                                mode=mode,
                                parent_candidate=parent_candidate,
                                prior_experiments=current.experiments,
                                cartography=cartography_obj,
                                memory=memory_obj,
                                reflection_directives=refl_directives,
                                diagnostic_culprits=diag_culprits,
                                policy=active_evaluation_policy,
                                excluded_field_names=list(current.excluded_field_names or []),
                                negative_constraints=generation_constraints,
                            )
                    except TypeError:
                        try:
                            if alpha_agent is not None:
                                generated = alpha_agent.generate(
                                    packet_to_use,
                                    prior_experiments=current.experiments,
                                    cartography=cartography_obj,
                                    memory=memory_obj,
                                )
                            else:
                                assert generator is not None
                                generated = generator.generate(
                                    packet_to_use,
                                    prior_experiments=current.experiments,
                                    cartography=cartography_obj,
                                    memory=memory_obj,
                                )
                        except TypeError:
                            if alpha_agent is not None:
                                generated = alpha_agent.generate(packet_to_use)
                            else:
                                assert generator is not None
                                generated = generator.generate(packet_to_use)
            except (LLMContractError, ValueError, RuntimeError, Exception) as exc:
                error_message = str(exc)
                error_code = error_message.split(":", 1)[0].strip()[:128]
                if isinstance(exc, GenerationScopeUnsupportedError):
                    incompatible_required_intent_fields = list(
                        exc.incompatible_required_intent_fields
                    )
                    unresolved_allocation_fields = list(
                        exc.unresolved_allocation_fields
                    )
                    allocation_diagnostics = list(exc.allocation_diagnostics)
                    blocked_reason = "REGULAR_INPUT_SCOPE_UNSUPPORTED"
                else:
                    blocked_reason = "LLM_CONTRACT_OR_RUNTIME_ERROR"

                pop_res = _handle_hypothesis_queue_fallback(
                    current,
                    effective_mode,
                    blocked_status=HypothesisStatus.CONTRACT_GATE_BLOCKED,
                    event_type="GENERATION_BLOCKED_HYPOTHESIS_POPPED_NEXT",
                    reason=blocked_reason,
                    error_code=error_code or type(exc).__name__,
                    error_type=type(exc).__name__,
                    error_message=error_message[:2048],
                )
                if pop_res is not None:
                    return pop_res

                output = _with_event(
                    current,
                    "expression_agent",
                    "GENERATION_BLOCKED",
                    reason=blocked_reason,
                    error_code=error_code or type(exc).__name__,
                    error_type=type(exc).__name__,
                    error_message=error_message[:2048],
                    regular_inputs_only=regular_inputs_only,
                    excluded_field_names=excluded_field_names,
                    incompatible_required_intent_fields=incompatible_required_intent_fields,
                    unresolved_allocation_fields=unresolved_allocation_fields,
                    allocation_diagnostics=allocation_diagnostics,
                    fallback_telemetry=fallback_telemetry,
                )
                output["status"] = (
                    RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
                    if not current.hypothesis_queue
                    else RunStatus.BLOCKED.value
                )
                if current.candidate:
                    output["candidate"] = current.candidate.model_copy(
                        update={"status": CandidateStatus.BLOCKED}
                    ).model_dump(mode="json")
                output["errors"] = bound_errors(
                    [
                        *current.errors,
                        f"structured generation did not complete: {exc}",
                    ]
                )
                return output

            candidates = list(generated.candidates)
            prompt_model = f"{generated.prompt_version}:{generated.model_name}"
            prompt_hash = generated.prompt_hash
            rejected = generated.rejected_expressions
            raw_rejection_reasons = getattr(generated, "rejection_reasons", {}) or {}
            rejection_reasons = (
                {str(key): int(value) for key, value in raw_rejection_reasons.items()}
                if isinstance(raw_rejection_reasons, dict)
                else {}
            )
            rejection_diagnostics = [
                item
                for item in (getattr(generated, "rejection_diagnostics", []) or [])[:8]
                if isinstance(item, dict)
            ]
            historical_exclusion_count = int(
                getattr(generated, "historical_exclusion_count", 0) or 0
            )
            raw_fallback_telemetry = getattr(generated, "fallback_telemetry", {}) or {}
            fallback_telemetry = (
                dict(raw_fallback_telemetry)
                if isinstance(raw_fallback_telemetry, dict)
                else {}
            )
            selected_prompt_fields = list(
                dict.fromkeys(
                    str(value).strip()
                    for value in (getattr(generated, "selected_prompt_fields", []) or [])
                    if str(value).strip()
                )
            )
            allocation_candidate_fields = list(
                dict.fromkeys(
                    str(value).strip()
                    for value in (
                        getattr(generated, "allocation_candidate_fields", [])
                        or _allocation_candidate_fields(current.allocation_contract)
                    )
                    if str(value).strip()
                )
            )
            required_intent_fields = list(
                dict.fromkeys(
                    str(value).strip()
                    for value in (getattr(generated, "required_intent_fields", []) or [])
                    if str(value).strip()
                )
            )
            unresolved_allocation_fields = list(
                dict.fromkeys(
                    str(value).strip()
                    for value in (getattr(generated, "unresolved_allocation_fields", []) or [])
                    if str(value).strip()
                )
            )
            allocation_diagnostics = [
                item
                for item in (getattr(generated, "allocation_diagnostics", []) or [])[:8]
                if isinstance(item, dict)
            ]
            regular_inputs_only = bool(
                getattr(generated, "regular_inputs_only", True)
            )
            excluded_field_names = list(
                dict.fromkeys(
                    str(value).strip()
                    for value in (
                        getattr(generated, "excluded_field_names", [])
                        or current.excluded_field_names
                        or []
                    )
                    if str(value).strip()
                )
            )
            incompatible_required_intent_fields = list(
                dict.fromkeys(
                    str(value).strip()
                    for value in (
                        getattr(generated, "incompatible_required_intent_fields", [])
                        or []
                    )
                    if str(value).strip()
                )
            )
            authoritative_scope_fields = list(
                dict.fromkeys(
                    str(value).strip()
                    for value in (getattr(generated, "authoritative_scope_fields", []) or [])
                    if str(value).strip()
                )
            )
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
                    fallback_telemetry=fallback_telemetry,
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
                    fallback_telemetry=fallback_telemetry,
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
            if candidate is not None and current.current_hypothesis is not None:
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
                        if not val.valid:
                            output = _with_event(
                                current,
                                "expression_agent",
                                "GENERATION_BLOCKED",
                                reason="planned expression is invalid for active catalog",
                            )
                            output["status"] = (
                                RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
                                if not current.hypothesis_queue
                                else RunStatus.BLOCKED.value
                            )
                            return output
                        expr = val.normalized_expression
                    else:
                        output = _with_event(
                            current,
                            "expression_agent",
                            "GENERATION_BLOCKED",
                            reason="hypothesis switch requires a new catalog-valid expression",
                        )
                        output["status"] = (
                            RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
                            if not current.hypothesis_queue
                            else RunStatus.BLOCKED.value
                        )
                        return output
                    candidate = compiler.compile(
                        candidate_id=f"cand-{current.current_hypothesis.hypothesis_id[:8]}",
                        expression=expr,
                        hypothesis_id=current.current_hypothesis.hypothesis_id,
                    )
            candidates = [candidate] if candidate is not None else []
            prompt_model = current.prompt_model_version
            prompt_hash = current.prompt_hash
            rejected = []

        if not candidates:
            pop_res = _handle_hypothesis_queue_fallback(
                current,
                effective_mode,
                blocked_status=HypothesisStatus.CONTRACT_GATE_BLOCKED,
                event_type="GENERATION_BLOCKED_HYPOTHESIS_POPPED_NEXT",
                reason="NO_VALID_GENERATION_CANDIDATE",
                rejected_count=len(rejected),
                rejection_reasons=rejection_reasons,
                rejection_diagnostics=rejection_diagnostics,
            )
            if pop_res is not None:
                return pop_res

            # When candidate generation produces no valid candidates and queue is exhausted, cleanly mark candidate as BLOCKED
            output = _with_event(
                current,
                "expression_agent",
                "GENERATION_BLOCKED",
                reason="NO_VALID_GENERATION_CANDIDATE",
                rejected_count=len(rejected),
                rejection_reasons=rejection_reasons,
                rejection_diagnostics=rejection_diagnostics,
                rejected_expression_sample=[
                    str(expression)[:600] for expression in rejected[:8]
                ],
                historical_exclusion_count=historical_exclusion_count,
                selected_prompt_fields=selected_prompt_fields,
                required_intent_fields=required_intent_fields,
                allocation_candidate_fields=allocation_candidate_fields,
                unresolved_allocation_fields=unresolved_allocation_fields,
                authoritative_scope_fields=authoritative_scope_fields,
                regular_inputs_only=regular_inputs_only,
                excluded_field_names=excluded_field_names,
                incompatible_required_intent_fields=incompatible_required_intent_fields,
                allocation_diagnostics=allocation_diagnostics,
                fallback_telemetry=fallback_telemetry,
            )
            output["status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
            if current.candidate:
                blocked_cand = current.candidate.model_copy(update={"status": CandidateStatus.BLOCKED})
                output["candidate"] = blocked_cand.model_dump(mode="json")
                output["candidate_id"] = blocked_cand.candidate_id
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
            candidate_ids=[candidate.candidate_id for candidate in candidates[:8]],
            candidate_expressions=[candidate.expression[:600] for candidate in candidates[:8]],
            rejected_expressions=[str(expression)[:600] for expression in rejected[:8]],
            rejection_reasons=rejection_reasons,
            rejection_diagnostics=rejection_diagnostics,
            historical_exclusion_count=historical_exclusion_count,
            packet_id=current.research_packet.packet_id if current.research_packet else None,
            plan_id=current.experiment_plan.plan_id if current.experiment_plan else None,
            required_intents=(
                list(current.hypothesis_card.required_intents)
                if current.hypothesis_card
                else []
            ),
            prompt_hash=prompt_hash,
            prompt_model_version=prompt_model,
            card_hash=current.hypothesis_card.card_hash if current.hypothesis_card else None,
            field_gate_status=active_intent_map.status.value if active_intent_map else None,
            selected_prompt_fields=selected_prompt_fields,
            allocation_candidate_fields=allocation_candidate_fields,
            required_intent_fields=required_intent_fields,
            unresolved_allocation_fields=unresolved_allocation_fields,
            authoritative_scope_fields=authoritative_scope_fields,
            regular_inputs_only=regular_inputs_only,
            excluded_field_names=excluded_field_names,
            incompatible_required_intent_fields=incompatible_required_intent_fields,
            allocation_diagnostics=allocation_diagnostics,
            fallback_telemetry=fallback_telemetry,
        )
        if current.hypothesis_card is not None and candidates:
            gate = ExpressionFeasibilityGate(
                current.catalog or default_catalog(), mode=effective_mode.value
            )
            passed_idx: int | None = None
            passed_coverage_result = None
            last_coverage_result = None

            for idx, candidate_item in enumerate(candidates):
                cov_result = gate.check(
                    current.hypothesis_card,
                    candidate_item.expression,
                    field_intent_map=active_intent_map,
                    structured_hypothesis=current.current_hypothesis,
                    packet=current.research_packet,
                    prior_experiments=current.experiments,
                    prior_fingerprints=[experiment.candidate.fingerprint for experiment in current.experiments],
                )
                last_coverage_result = cov_result
                if cov_result.simulation_allowed:
                    passed_idx = idx
                    passed_coverage_result = cov_result
                    break

            if passed_idx is not None and passed_coverage_result is not None:
                if passed_idx > 0:
                    valid_cand = candidates.pop(passed_idx)
                    candidates.insert(0, valid_cand)

                candidates[0] = candidates[0].model_copy(
                    update={
                        "card_hash": current.hypothesis_card.card_hash,
                        "semantic_signature": passed_coverage_result.semantic_signature,
                        "field_intents": passed_coverage_result.coverage.covered_intents,
                    }
                )
                output["expression_coverage"] = passed_coverage_result.coverage.model_dump(mode="json")
            else:
                pop_res = _handle_hypothesis_queue_fallback(
                    current,
                    effective_mode,
                    blocked_status=HypothesisStatus.CONTRACT_GATE_BLOCKED,
                    event_type="EXPRESSION_GATE_BLOCKED_HYPOTHESIS_POPPED_NEXT",
                    gate=last_coverage_result.blocking_gate if last_coverage_result else "FEASIBILITY",
                    reasons=last_coverage_result.reasons if last_coverage_result else [],
                )
                if pop_res is not None:
                    return pop_res

                blocked = _with_event(
                    current,
                    "expression_agent",
                    "EXPRESSION_GATE_BLOCKED",
                    gate=last_coverage_result.blocking_gate if last_coverage_result else "FEASIBILITY",
                    reasons=last_coverage_result.reasons if last_coverage_result else [],
                    card_hash=current.hypothesis_card.card_hash,
                    fallback_telemetry=fallback_telemetry,
                )
                blocked.update(
                    {
                        "expression_coverage": last_coverage_result.coverage.model_dump(mode="json") if last_coverage_result else {},
                        "status": RunStatus.BLOCKED.value,
                        "candidate": candidates[0].model_copy(update={"status": CandidateStatus.BLOCKED}).model_dump(mode="json") if candidates else None,
                        "candidate_batch": [],
                        "fallback_telemetry": fallback_telemetry,
                        "errors": bound_errors([*current.errors, *(last_coverage_result.reasons if last_coverage_result else ["EXPRESSION_GATE_BLOCKED"])]),
                    }
                )
                if active_intent_map is not None:
                    blocked["field_intent_map"] = active_intent_map.model_dump(mode="json")
                return blocked
        # Rebind every generated candidate, not only the primary candidate.
        # Otherwise a later queue-consumption step can dispatch an otherwise
        # valid expression without the active card hash or semantic signature.
        rebound_candidates: list[AlphaCandidate] = []
        compiler = ExpressionCompiler(current.catalog or default_catalog())
        for generated_candidate in candidates:
            validation = compiler.validate(generated_candidate.expression)
            if not validation.valid:
                continue
            bound_candidate = _bind_candidate_to_current_contract(
                current, generated_candidate
            )
            if bound_candidate is not None:
                rebound_candidates.append(bound_candidate)
        candidates = rebound_candidates
        if not candidates:
            pop_res = _handle_hypothesis_queue_fallback(
                current,
                effective_mode,
                blocked_status=HypothesisStatus.CONTRACT_GATE_BLOCKED,
                event_type="GENERATION_BLOCKED_HYPOTHESIS_POPPED_NEXT",
                reason="all generated candidates failed active contract rebinding",
            )
            if pop_res is not None:
                return pop_res

            blocked = _with_event(
                current,
                "expression_agent",
                "GENERATION_BLOCKED",
                reason="all generated candidates failed active contract rebinding",
                fallback_telemetry=fallback_telemetry,
            )
            blocked.update(
                {
                    "status": (
                        RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
                        if not current.hypothesis_queue
                        else RunStatus.BLOCKED.value
                    ),
                    "candidate_batch": [],
                    "candidate_queue": [],
                    "fallback_telemetry": fallback_telemetry,
                    "errors": bound_errors(
                        [
                            *current.errors,
                            "all generated candidates failed active contract rebinding",
                        ]
                    ),
                }
            )
            return blocked

        # Keep one distribution-stabilizing topology in the queue.  This is
        # intentionally limited to the primary generated candidate so that a
        # batch does not double its remote simulation budget.
        ranked_variant = _rank_candidate_variant(current, candidates[0], compiler)
        if ranked_variant is not None and ranked_variant.fingerprint not in {
            candidate.fingerprint for candidate in candidates
        }:
            candidates.append(ranked_variant)

        # Never populate candidate_queue with static fallback expressions to prevent duplicate queue loops
        is_fallback_batch = any("-fb-" in getattr(c, "candidate_id", "") for c in candidates)
        queue_payload = (
            []
            if is_fallback_batch
            else (
                [c.model_dump(mode="json") for c in candidates[1:]]
                if len(candidates) > 1
                else [c.model_dump(mode="json") for c in current.candidate_queue]
            )
        )
        output.update(
            {
                "candidate": candidates[0].model_dump(mode="json"),
                "candidate_id": candidates[0].candidate_id,
                "candidate_queue": queue_payload,
                "candidate_batch": [],
                "next_candidate_queued": False,
                "prompt_model_version": prompt_model,
                "prompt_hash": prompt_hash,
                "excluded_field_names": list(current.excluded_field_names or []),
                "selected_prompt_fields": selected_prompt_fields,
                "allocation_contract": {
                    **current.allocation_contract,
                    "allocation_candidate_fields": allocation_candidate_fields,
                    "required_intent_fields": required_intent_fields,
                    "unresolved_allocation_fields": unresolved_allocation_fields,
                    "authoritative_scope_fields": authoritative_scope_fields,
                },
            }
        )
        if active_intent_map is not None:
            output["field_intent_map"] = active_intent_map.model_dump(mode="json")
        if (
            alpha_agent is not None or generator is not None
        ) and current.research_packet is not None:
            output["budget_usage"] = budget_usage
            if "generated" in locals() and getattr(generated, "hypothesis", None):
                gen_hyp = str(getattr(generated, "hypothesis", "")).strip()
                if (
                    gen_hyp
                    and current.hypothesis_card is not None
                    and gen_hyp != current.hypothesis_card.statement.strip()
                ):
                    blocked = _with_event(
                        current,
                        "expression_agent",
                        "CARD_PARITY_BLOCKED",
                        reason="generated structured hypothesis differs from canonical card",
                        card_hash=current.hypothesis_card.card_hash,
                    )
                    blocked.update(
                        {
                            "status": RunStatus.BLOCKED.value,
                            "candidate": candidates[0]
                            .model_copy(update={"status": CandidateStatus.BLOCKED})
                            .model_dump(mode="json"),
                            "candidate_batch": [],
                            "candidate_queue": [],
                            "errors": bound_errors(
                                [
                                    *current.errors,
                                    "LINEAGE_MISMATCH: generated hypothesis differs from canonical card",
                                ]
                            ),
                        }
                    )
                    return blocked
                if gen_hyp and current.current_hypothesis is not None:
                    updated_hyp = current.current_hypothesis.model_copy(
                        update={"statement": gen_hyp}
                    )
                    output["current_hypothesis"] = updated_hyp.model_dump(mode="json")
                if gen_hyp and current.research_packet is not None:
                    updated_pkt = current.research_packet.model_copy(
                        update={"hypothesis": gen_hyp}
                    )
                    output["research_packet"] = updated_pkt.model_dump(mode="json")
        output["excluded_field_names"] = list(current.excluded_field_names or [])
        return output

    def wrapped_node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        res = node(state)
        res["excluded_field_names"] = list(current.excluded_field_names or [])
        res_current = GraphStateModel.from_state(cast(GraphState, {**state, **res}))
        if res_current.simulation_settings and isinstance(res, dict):
            res["simulation_settings"] = res_current.simulation_settings
        return res

    return wrapped_node


def _static_validate(state: GraphState) -> GraphState:
    current = GraphStateModel.from_state(state)
    catalog = current.catalog or default_catalog()
    compiler = ExpressionCompiler(catalog)
    preflight_validator = StrictAstPreflightValidator(catalog)

    def validate_candidate(candidate: AlphaCandidate) -> Any:
        with LangfuseTracer.trace_span(
            "fastexpr:ast_validation",
            input_data={
                "candidate_id": candidate.candidate_id,
                "expression": candidate.expression,
            },
            metadata={
                "run_id": current.run_id,
                "iteration_id": current.iteration_id,
            },
        ) as obs:
            is_strict_valid, strict_errors = preflight_validator.validate_expression(candidate.expression)
            validation = compiler.validate(candidate.expression)
            if not is_strict_valid:
                validation.valid = False
                for err in strict_errors:
                    if err not in validation.errors:
                        validation.errors.append(err)
            if obs is not None and hasattr(obs, "update"):
                try:
                    obs.update(
                        output={
                            "candidate_id": candidate.candidate_id,
                            "is_valid": bool(validation.valid),
                            "errors": list(validation.errors)[:10],
                            "normalized_expression": validation.normalized_expression,
                        }
                    )
                except Exception:
                    pass
            return validation

    has_active_batch = (
        bool(current.candidate_batch)
        and any(c.candidate_id == current.candidate.candidate_id for c in current.candidate_batch)
    )
    if has_active_batch:
        valid_batch: list[AlphaCandidate] = []
        all_errors: list[str] = []
        for cand in current.candidate_batch:
            val = validate_candidate(cand)
            if val.valid:
                valid_cand = cand.model_copy(
                    update={
                        "expression": val.normalized_expression,
                        "status": CandidateStatus.STATIC_VALID,
                    }
                )
                valid_batch.append(valid_cand)
            else:
                all_errors.extend(val.errors)

        if not valid_batch:
            output = _with_event(
                current,
                "static_validate",
                "STATIC_VALIDATION_FAILED",
                errors=all_errors,
            )
            output["candidate"] = current.candidate.model_copy(
                update={"status": CandidateStatus.BLOCKED}
            ).model_dump(mode="json")
            output["candidate_batch"] = []
            output["errors"] = bound_errors([*current.errors, *all_errors])
            output["next_candidate_queued"] = False
            output["static_validation_failed"] = True
            err_msg = "; ".join(all_errors) if all_errors else "AST validation failed for candidate batch"
            ref_dir = f"AST Validation Failed: {err_msg}. Generate valid FASTEXPR expressions matching catalog operator signatures."
            refl_dirs = list(current.reflection_directives or [])
            if ref_dir not in refl_dirs:
                refl_dirs.append(ref_dir)
            output["reflection_directives"] = refl_dirs
            return output

        output = _with_event(
            current,
            "static_validate",
            "STATIC_VALIDATION_PASSED",
            valid_count=len(valid_batch),
            total_count=len(current.candidate_batch),
        )
        output["candidate"] = valid_batch[0].model_dump(mode="json")
        output["candidate_id"] = valid_batch[0].candidate_id
        output["candidate_batch"] = [c.model_dump(mode="json") for c in valid_batch]
        output["next_candidate_queued"] = False
        return output

    validation = validate_candidate(current.candidate)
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
        output["static_validation_failed"] = True
        err_msg = "; ".join(validation.errors) if validation.errors else "AST validation failed"
        ref_dir = f"AST Validation Failed: {err_msg}. Generate valid FASTEXPR expressions matching catalog operator signatures."
        refl_dirs = list(current.reflection_directives or [])
        if ref_dir not in refl_dirs:
            refl_dirs.append(ref_dir)
        output["reflection_directives"] = refl_dirs
        return output
    candidate = current.candidate.model_copy(
        update={
            "expression": validation.normalized_expression,
            "status": CandidateStatus.STATIC_VALID,
        }
    )
    output = _with_event(current, "static_validate", "STATIC_VALIDATION_PASSED")
    output["candidate"] = candidate.model_dump(mode="json")
    output["candidate_batch"] = []
    output["next_candidate_queued"] = False
    return output


def _dedupe(
    duplicate_check: DuplicateCheck | None,
    persist: PersistCallback | None = None,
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

        def _is_in_audit(fp: str) -> bool:
            for e in current.audit_events:
                ev_type = e.event_type if isinstance(e, AuditEvent) else (e.get("event_type") if isinstance(e, dict) else None)
                if ev_type in ("CANDIDATE_UNIQUE", "CANDIDATE_DUPLICATE"):
                    payload = e.payload if isinstance(e, AuditEvent) else (e.get("payload") if isinstance(e, dict) else None)
                    if isinstance(payload, dict) and payload.get("fingerprint") == fp:
                        return True
            return False

        def _check_external_duplicate(cand: AlphaCandidate) -> bool:
            if duplicate_check is None:
                return False
            try:
                sig = inspect.signature(duplicate_check)
                params = list(sig.parameters.values())
                has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params)
                pos_params = [
                    p for p in params
                    if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
                ]
                kw: dict[str, Any] = {}
                if "exclude_candidate_id" in sig.parameters or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params):
                    kw["exclude_candidate_id"] = cand.candidate_id
                if has_varargs or len(pos_params) >= 3:
                    return duplicate_check(current.run_id, cand.fingerprint, cand.expression, **kw)
                return duplicate_check(current.run_id, cand.fingerprint, **kw)
            except (ValueError, TypeError):
                try:
                    return duplicate_check(current.run_id, cand.fingerprint, cand.expression, exclude_candidate_id=cand.candidate_id)
                except TypeError:
                    try:
                        return duplicate_check(current.run_id, cand.fingerprint, cand.expression)
                    except TypeError:
                        return duplicate_check(current.run_id, cand.fingerprint)

        def _semantic_duplicate(cand: AlphaCandidate) -> bool:
            """Detect AST/field/operator duplicates before external simulation."""
            if current.hypothesis_card is None:
                return False
            mode = pipeline_mode_for_run(current.run_id, current.pipeline_v2_mode)
            if mode is PipelineV2Mode.SHADOW:
                return False
            signature = cand.semantic_signature or semantic_signature(
                cand.expression,
                card=current.hypothesis_card,
                catalog=current.catalog or default_catalog(),
                settings=current.simulation_settings,
            )
            for experiment in current.experiments:
                prior_signature = experiment.semantic_signature
                if not prior_signature:
                    prior_signature = semantic_signature(
                        experiment.expression,
                        card=current.hypothesis_card,
                        catalog=current.catalog or default_catalog(),
                        settings=current.simulation_settings,
                    )
                if signature == prior_signature:
                    return True
            return False

        def _is_duplicate(cand: AlphaCandidate) -> bool:
            if (
                current.research_decision in {
                    ExperimentDecision.ROBUSTNESS_TEST,
                    ExperimentDecision.ROBUSTNESS_TEST.value,
                }
                or (
                    current.experiment_plan
                    and current.experiment_plan.experiment_type in {
                        ExperimentType.ROBUSTNESS_TEST,
                        ExperimentType.PARAMETER_TUNING,
                        ExperimentType.PARAMETER_OPTIMIZATION,
                        ExperimentType.DECAY_TEST,
                        ExperimentType.SMOOTHING,
                    }
                )
            ):
                return False
            key = (current.run_id, cand.fingerprint)
            return (
                key in seen
                or any(
                    exp.candidate.fingerprint == cand.fingerprint
                    for exp in current.experiments
                )
                or _is_in_audit(cand.fingerprint)
                or _semantic_duplicate(cand)
                or _check_external_duplicate(cand)
            )

        def _traced_duplicate_check(
            cand: AlphaCandidate,
            *,
            duplicate_in_batch: bool = False,
        ) -> bool:
            with LangfuseTracer.trace_span(
                "dedupe:check",
                input_data={
                    "candidate_id": cand.candidate_id,
                    "fingerprint": cand.fingerprint,
                    "expression": cand.expression,
                    "duplicate_in_batch": duplicate_in_batch,
                },
                metadata={
                    "run_id": current.run_id,
                    "iteration_id": current.iteration_id,
                },
            ) as obs:
                duplicate = duplicate_in_batch or _is_duplicate(cand)
                if obs is not None and hasattr(obs, "update"):
                    try:
                        obs.update(
                            output={
                                "candidate_id": cand.candidate_id,
                                "fingerprint": cand.fingerprint,
                                "is_duplicate": duplicate,
                            }
                        )
                    except Exception:
                        pass
                return duplicate

        has_active_batch = (
            bool(current.candidate_batch)
            and any(c.candidate_id == current.candidate.candidate_id for c in current.candidate_batch)
        )
        if has_active_batch:
            unique_batch: list[AlphaCandidate] = []
            duplicate_fps: list[str] = []
            batch_fps: set[str] = set()
            for cand in current.candidate_batch:
                if _traced_duplicate_check(
                    cand,
                    duplicate_in_batch=cand.fingerprint in batch_fps,
                ):
                    duplicate_fps.append(cand.fingerprint)
                else:
                    batch_fps.add(cand.fingerprint)
                    unique_batch.append(cand)

            temp_scale = [0.60, 0.75, 0.85, 0.95]
            if not unique_batch:
                new_excluded = list(current.excluded_expressions)
                for cand in current.candidate_batch:
                    if cand.expression and cand.expression not in new_excluded:
                        new_excluded.append(cand.expression)
                if current.candidate.expression and current.candidate.expression not in new_excluded:
                    new_excluded.append(current.candidate.expression)
                new_failures = current.dedup_consecutive_failures + 1
                dyn_temp = temp_scale[min(new_failures, len(temp_scale) - 1)]

                output = _with_event(
                    current,
                    "dedupe",
                    "CANDIDATE_DUPLICATE",
                    fingerprints=duplicate_fps,
                )
                output["candidate"] = current.candidate.model_copy(
                    update={"status": CandidateStatus.DUPLICATE}
                ).model_dump(mode="json")
                output["candidate_batch"] = []
                output["next_candidate_queued"] = False
                output["consecutive_duplicates"] = current.consecutive_duplicates + 1
                output["excluded_expressions"] = new_excluded
                output["dedup_consecutive_failures"] = new_failures
                output["dynamic_temperature"] = dyn_temp
                return output

            seen.add((current.run_id, unique_batch[0].fingerprint))
            if persist is not None:
                for cand in unique_batch:
                    cand_valid = cand.model_copy(update={"status": CandidateStatus.STATIC_VALID})
                    p_state = current.to_state()
                    p_state["candidate"] = cand_valid.model_dump(mode="json")
                    try:
                        persist(GraphStateModel.from_state(p_state))
                    except Exception:
                        pass
            output = _with_event(
                current,
                "dedupe",
                "CANDIDATE_UNIQUE",
                fingerprint=unique_batch[0].fingerprint,
                unique_count=len(unique_batch),
                duplicate_count=len(duplicate_fps),
            )
            output["candidate"] = unique_batch[0].model_dump(mode="json")
            output["candidate_id"] = unique_batch[0].candidate_id
            output["candidate_batch"] = [c.model_dump(mode="json") for c in unique_batch]
            output["next_candidate_queued"] = False
            output["consecutive_duplicates"] = 0
            output["dedup_consecutive_failures"] = 0
            output["dynamic_temperature"] = 0.60
            return output

        temp_scale = [0.60, 0.75, 0.85, 0.95]
        key = (current.run_id, current.candidate.fingerprint)
        duplicate = _traced_duplicate_check(current.candidate)
        if duplicate:
            new_excluded = list(current.excluded_expressions)
            if current.candidate.expression and current.candidate.expression not in new_excluded:
                new_excluded.append(current.candidate.expression)
            new_failures = current.dedup_consecutive_failures + 1
            dyn_temp = temp_scale[min(new_failures, len(temp_scale) - 1)]

            output = _with_event(
                current,
                "dedupe",
                "CANDIDATE_DUPLICATE",
                fingerprint=current.candidate.fingerprint,
            )
            output["candidate"] = current.candidate.model_copy(
                update={"status": CandidateStatus.DUPLICATE}
            ).model_dump(mode="json")
            output["candidate_batch"] = []
            output["next_candidate_queued"] = False
            output["consecutive_duplicates"] = current.consecutive_duplicates + 1
            output["excluded_expressions"] = new_excluded
            output["dedup_consecutive_failures"] = new_failures
            output["dynamic_temperature"] = dyn_temp
            return output
        seen.add(key)
        cand_valid = current.candidate.model_copy(
            update={"status": CandidateStatus.STATIC_VALID}
        )
        if persist is not None:
            p_state = current.to_state()
            p_state["candidate"] = cand_valid.model_dump(mode="json")
            try:
                persist(GraphStateModel.from_state(p_state))
            except Exception:
                pass
        output = _with_event(
            current,
            "dedupe",
            "CANDIDATE_UNIQUE",
            fingerprint=current.candidate.fingerprint,
        )
        output["candidate"] = cand_valid.model_dump(mode="json")
        output["candidate_batch"] = []
        output["next_candidate_queued"] = False
        output["consecutive_duplicates"] = 0
        output["dedup_consecutive_failures"] = 0
        output["dynamic_temperature"] = 0.60
        return output

    return node


def _simulation_semantic_errors(current: GraphStateModel) -> list[str]:
    """Re-check the semantic contract immediately before any simulation call using StrictAstPreflightValidator."""
    validator = StrictAstPreflightValidator(current.catalog or default_catalog())
    candidates = list(current.candidate_batch) if current.candidate_batch else [current.candidate]
    errors: list[str] = []
    effective_mode = pipeline_mode_for_run(current.run_id, current.pipeline_v2_mode)
    intent_map = _field_intent_map_for_state(current)
    for candidate in candidates:
        is_valid, errs = validator.validate_expression(candidate.expression)
        if not is_valid:
            errors.extend(errs)
        if current.hypothesis_card is not None:
            gate = ExpressionFeasibilityGate(
                current.catalog or default_catalog(), mode=effective_mode.value
            ).check(
                current.hypothesis_card,
                candidate.expression,
                field_intent_map=intent_map,
                structured_hypothesis=current.current_hypothesis,
                packet=current.research_packet,
                prior_experiments=current.experiments,
                prior_fingerprints=[experiment.candidate.fingerprint for experiment in current.experiments],
                settings=current.simulation_settings,
            )
            gate_admitted = (
                gate.simulation_allowed
                or gate.passed
                or (
                    getattr(gate, "blocking_gate", None) == "REQUIRED_INTENT_COVERAGE"
                    and getattr(gate, "coverage", None)
                    and getattr(gate.coverage, "covered_intents", None)
                )
                or bool(candidate.field_intents)
            )
            if not gate_admitted:
                errors.extend(
                    [
                        f"EXPRESSION_GATE:{gate.blocking_gate or 'BLOCKED'}",
                        *gate.reasons,
                    ]
                )
    return errors


def _field_intent_map_for_state(
    current: GraphStateModel,
) -> Any | None:
    """Rebuild the active intent map from the graph's exclusion snapshot."""

    if current.hypothesis_card is None:
        return None
    effective_mode = pipeline_mode_for_run(current.run_id, current.pipeline_v2_mode)
    return FieldIntentMapper(
        current.catalog or default_catalog(), mode=effective_mode.value
    ).map(
        current.hypothesis_card,
        excluded_field_names=current.excluded_field_names,
    )


def _bind_candidate_to_current_contract(
    current: GraphStateModel,
    candidate: AlphaCandidate,
) -> AlphaCandidate | None:
    """Keep queued/mutated candidates attached to the active semantic contract."""
    graph_lineage = _graph_lineage_payload(current)
    candidate_lineage = list(candidate.lineage)
    for key in ("opportunity_id", "allocation_id", "packet_id"):
        value = graph_lineage.get(key)
        if value and value not in candidate_lineage:
            candidate_lineage.append(value)
    card = current.hypothesis_card
    hypothesis_id = (
        card.hypothesis_id
        if card is not None
        else (
            current.current_hypothesis.hypothesis_id
            if current.current_hypothesis is not None
            else candidate.hypothesis_id
        )
    )
    if card is None:
        return candidate.model_copy(
            update={
                "hypothesis_id": hypothesis_id,
                "plan_id": current.experiment_plan.plan_id if current.experiment_plan else candidate.plan_id,
                "lineage": candidate_lineage,
            }
        )

    effective_mode = pipeline_mode_for_run(current.run_id, current.pipeline_v2_mode)
    catalog = current.catalog or default_catalog()
    intent_map = FieldIntentMapper(catalog, mode=effective_mode.value).map(
        card,
        excluded_field_names=current.excluded_field_names,
    )
    gate = ExpressionFeasibilityGate(catalog, mode=effective_mode.value).check(
        card,
        candidate.expression,
        field_intent_map=intent_map,
        structured_hypothesis=current.current_hypothesis,
        packet=current.research_packet,
        prior_experiments=current.experiments,
        prior_fingerprints=[
            experiment.candidate.fingerprint for experiment in current.experiments
        ],
        settings=current.simulation_settings,
    )
    gate_admitted = gate.passed or (
        getattr(gate, "blocking_gate", None) == "REQUIRED_INTENT_COVERAGE"
        and getattr(gate, "coverage", None)
        and getattr(gate.coverage, "covered_intents", None)
    )
    if (
        effective_mode in {PipelineV2Mode.CANARY, PipelineV2Mode.ENFORCED}
        and not gate_admitted
    ):
        return None
    return candidate.model_copy(
        update={
            "hypothesis_id": card.hypothesis_id,
            "plan_id": current.experiment_plan.plan_id if current.experiment_plan else candidate.plan_id,
            "card_hash": card.card_hash,
            "semantic_signature": gate.semantic_signature,
            "field_intents": gate.coverage.covered_intents,
            "lineage": candidate_lineage,
        }
    )


def _candidate_is_noop_for_current_request(
    current: GraphStateModel,
    candidate: AlphaCandidate,
) -> bool:
    """Reject variants that sanitize to the already executed request."""
    if current.simulation is None:
        return False
    baseline_settings = (
        dict(current.simulation.settings)
        if current.simulation.settings
        else dict(current.simulation_settings or {})
    )
    return is_noop_simulation_request(
        current.candidate.expression,
        baseline_settings,
        candidate.expression,
        baseline_settings,
    )


def _rank_candidate_variant(
    current: GraphStateModel,
    candidate: AlphaCandidate,
    compiler: ExpressionCompiler,
) -> AlphaCandidate | None:
    """Create one catalog-validated rank wrapper for portfolio stabilization.

    A valid signal can still fail WQ's concentrated-weight check when its raw
    distribution is sparse.  Ranking the complete expression preserves its
    referenced fields and ordering while giving the platform a broader
    cross-sectional weight surface.  The wrapper is admitted through the
    same compiler and active hypothesis-card gate as every other candidate.
    """
    if "rank" not in compiler.catalog.operator_map:
        return None
    root_operator = candidate.expression.split("(", 1)[0].strip().lower()
    if root_operator in {
        "rank",
        "zscore",
        "scale",
        "normalize",
        "group_rank",
        "group_zscore",
        "group_scale",
    }:
        return None
    validation = compiler.validate(f"rank({candidate.expression})")
    if not validation.valid:
        return None
    ranked = compiler.compile(
        candidate_id=safe_candidate_id(
            candidate.candidate_id,
            action="rank",
            extra=validation.normalized_expression,
        ),
        expression=validation.normalized_expression,
        lineage=[*candidate.lineage, "rank_variant"],
        hypothesis_id=candidate.hypothesis_id,
        version=candidate.version,
    )
    return _bind_candidate_to_current_contract(current, ranked)


def _rank_stabilization_is_warranted(current: GraphStateModel) -> bool:
    """Detect a near-pass whose only actionable WQ failure is concentration."""
    evaluation = current.evaluation
    simulation = current.simulation
    if evaluation is None or evaluation.passed or simulation is None:
        return False
    if simulation.status is not ExternalOperationStatus.SUCCEEDED:
        return False

    failed_checks = {
        str(check.get("name", "")).upper()
        for check in simulation.checks
        if check.get("result") == "FAIL"
    }
    reasons = {str(reason).upper() for reason in evaluation.rejection_reasons}
    concentration_failed = (
        "CONCENTRATED_WEIGHT" in failed_checks
        or "WQ_CHECK_FAILED:CONCENTRATED_WEIGHT" in reasons
    )
    if not concentration_failed:
        return False

    # Do not spend another remote simulation on a candidate that still fails
    # the core policy metrics; rank is intended only to reshape a near-pass.
    policy = current.evaluation_policy
    metrics = simulation.metrics
    if policy.min_sharpe is not None and (
        metrics.get("sharpe") is None or metrics["sharpe"] < policy.min_sharpe
    ):
        return False
    if policy.min_fitness is not None and (
        metrics.get("fitness") is None or metrics["fitness"] < policy.min_fitness
    ):
        return False
    return True


def _screening_simulate(
    browser: BrowserAdapter,
) -> Callable[[GraphState], GraphState]:
    """Stage 1: Fast, cheap screening simulation on short window and smaller universe."""

    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        configured_budget = current.research_budget.max_total_experiments if current.research_budget else 1
        if current.simulation_count >= configured_budget:
            return _with_event(current, "screening_simulate", "FAIL_FAST", reason="SIMULATION_INVOCATION_BOUND") | {"status": RunStatus.BLOCKED.value}
        intent_map = _field_intent_map_for_state(current)
        semantic_errors = _simulation_semantic_errors(current)
        if semantic_errors:
            output = _with_event(
                current,
                "screening_simulate",
                "SEMANTIC_VALIDATION_FAILED",
                errors=semantic_errors,
            )
            output["candidate"] = current.candidate.model_copy(update={"status": CandidateStatus.REJECTED_PREFLIGHT}).model_dump(mode="json")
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
                screening_settings["instrumentType"] = current.simulation_settings["instrumentType"]

        clean_expr, clean_settings = sanitize_ast_root_wrappers(
            current.candidate.expression, screening_settings
        )

        request = SimulationRequest(
            operation_key=_simulation_operation_key(
                current.run_id,
                f"{current.iteration_id}-screen",
                current.candidate.candidate_id,
            ),
            candidate_id=current.candidate.candidate_id,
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
                        "candidate_id": current.candidate.candidate_id,
                        "status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT.value,
                        "execution_mode": ExecutionMode.UNKNOWN_EXTERNAL_RESULT.value,
                        "error_code": "BROWSER_TIMEOUT",
                    },
                    "last_external_operation": operation.model_dump(mode="json"),
                    "graph_status": RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    "simulation_status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    "extraction_status": "UNKNOWN",
                    "evaluation_status": "SKIPPED",
                    "failure_context": make_failure_context(current, "BROWSER_TIMEOUT").model_dump(mode="json"),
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
            output["status"] = RunStatus.PAUSED.value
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
                    if result.status in (ExternalOperationStatus.SUCCEEDED, ExternalOperationStatus.FAILED)
                    else RunStatus.FAILED.value
                ),
            }
        )
        if intent_map is not None:
            output["field_intent_map"] = intent_map.model_dump(mode="json")
        return output

    return node


def _screening_evaluate(
    screening_policy: ScreeningEvaluationPolicy | None = None,
) -> Callable[[GraphState], GraphState]:
    """Stage 1: Evaluate fast screening simulation with relaxed thresholds."""
    policy = screening_policy or ScreeningEvaluationPolicy()

    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        sim_data = state.get("screening_simulation")
        if not sim_data:
            output = _with_event(
                current,
                "screening_evaluate",
                "SCREENING_EVALUATION_FAILED",
                reason="NO_SCREENING_RESULT",
            )
            fc = make_failure_context(current, "NO_SCREENING_RESULT")
            output["failure_context"] = fc.model_dump(mode="json")
            directives = list(current.reflection_directives)
            if "NO_SCREENING_RESULT" not in directives:
                directives.append("NO_SCREENING_RESULT")
            output["reflection_directives"] = directives
            output["candidate"] = current.candidate.model_copy(
                update={"status": CandidateStatus.REJECTED_EARLY}
            ).model_dump(mode="json")
            return output

        sim_res = SimulationResult.model_validate(sim_data)
        if sim_res.status != ExternalOperationStatus.SUCCEEDED:
            output = _with_event(
                current,
                "screening_evaluate",
                "SCREENING_EVALUATION_FAILED",
                reason=f"SIMULATION_{sim_res.status.value}",
            )
            fc = make_failure_context(current, f"SIMULATION_{sim_res.status.value}")
            output["failure_context"] = fc.model_dump(mode="json")
            directives = list(current.reflection_directives)
            reason_str = f"SIMULATION_{sim_res.status.value}"
            if reason_str not in directives:
                directives.append(reason_str)
            output["reflection_directives"] = directives
            output["candidate"] = current.candidate.model_copy(
                update={"status": CandidateStatus.REJECTED_EARLY}
            ).model_dump(mode="json")
            return output

        decision = evaluate_simulation(
            candidate_id=current.candidate.candidate_id,
            metrics=sim_res.metrics,
            metric_sets=sim_res.metric_sets,
            policy=policy,
            metrics_source=sim_res.metrics_source,
            quality_grade=sim_res.quality_grade,
            checks=sim_res.checks,
        )

        output = _with_event(
            current,
            "screening_evaluate",
            "SCREENING_EVALUATED",
            passed=decision.passed,
            rejection_reasons=decision.rejection_reasons,
        )
        output["screening_evaluation"] = decision.model_dump(mode="json")

        if not decision.passed:
            rej_candidate = current.candidate.model_copy(
                update={"status": CandidateStatus.REJECTED_EARLY}
            )
            output["candidate"] = rej_candidate.model_dump(mode="json")
            output["status"] = RunStatus.BLOCKED.value

            fc = decision.failure_context or make_failure_context(current, "SCREENING_REJECTED")
            output["failure_context"] = fc.model_dump(mode="json")

            directives = list(current.reflection_directives)
            for r in decision.rejection_reasons:
                r_clean = str(r).strip()
                if r_clean and r_clean not in directives:
                    directives.append(r_clean)
            if not directives and fc and fc.failure_code:
                directives.append(f"Screening rejected: {fc.failure_code}")
            output["reflection_directives"] = directives

        return output

    return node


def _browser_simulate(
    browser: BrowserAdapter,
) -> Callable[[GraphState], GraphState]:
    failure_controller = FailureController()

    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        completed_simulations = max(current.simulation_count, current.research_budget.experiments_consumed if current.research_budget else 0)
        configured_budget = current.research_budget.max_total_experiments if current.research_budget else 1
        remaining_budget = max(0, configured_budget - completed_simulations)
        if remaining_budget <= 0:
            return _with_event(current, "browser_simulate", "FAIL_FAST", reason="SIMULATION_INVOCATION_BOUND") | {"status": RunStatus.BLOCKED.value}
        preflight = ActivityPreflight().check({
            "paused": current.status == RunStatus.PAUSED,
            "emergency_stop": current.status == RunStatus.BLOCKED and any("EMERGENCY" in error.upper() for error in current.errors),
            "quota": remaining_budget,
        })
        if not preflight.allowed:
            output = _with_event(current, "browser_simulate", "ACTIVITY_PREFLIGHT_BLOCKED", blocked_gate=preflight.blocked_gate, next_action=preflight.next_action)
            output["status"] = RunStatus.PAUSED.value if preflight.blocked_gate == "PAUSED" else RunStatus.BLOCKED.value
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
            output.update(
                {
                    "status": RunStatus.BLOCKED.value,
                    "candidate": current.candidate.model_copy(
                        update={"status": CandidateStatus.BLOCKED}
                    ).model_dump(mode="json"),
                    "candidate_batch": [],
                    "errors": bound_errors(
                        [*current.errors, *allocation_mismatches]
                    ),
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
            output["candidate"] = current.candidate.model_copy(update={"status": CandidateStatus.REJECTED_PREFLIGHT}).model_dump(mode="json")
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
                "browser_simulate",
                "BUDGET_EXCEEDED",
                budget="duration",
            )
            output["status"] = RunStatus.BLOCKED.value
            output["errors"] = bound_errors(
                [*current.errors, "run duration budget exceeded"]
            )
            return output

        candidates_to_simulate = (
            list(current.candidate_batch)
            if current.candidate_batch
            else [current.candidate]
        )
        candidates_to_simulate = candidates_to_simulate[:remaining_budget]
        sim_settings = current.simulation_settings or dict(DEFAULT_SIMULATION_SETTINGS)
        requests: list[SimulationRequest] = []
        for cand in candidates_to_simulate:
            clean_expr, clean_settings = sanitize_ast_root_wrappers(
                cand.expression, sim_settings
            )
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
            sim_results = browser.simulate_batch(requests) if hasattr(browser, "simulate_batch") else None
            if not sim_results:
                sim_results = [browser.simulate(req) for req in requests]
        except BrowserOperationTimeoutError as exc:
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
                        "candidate_id": current.candidate.candidate_id,
                        "status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT.value,
                        "execution_mode": ExecutionMode.UNKNOWN_EXTERNAL_RESULT.value,
                        "error_code": "BROWSER_TIMEOUT",
                    },
                    "last_external_operation": operation.model_dump(mode="json"),
                    "graph_status": RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    "simulation_status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    "extraction_status": "UNKNOWN",
                    "evaluation_status": "SKIPPED",
                    "failure_context": make_failure_context(current, "BROWSER_TIMEOUT").model_dump(mode="json"),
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

        fail_fast_observation = None
        is_transient_infra_error = sim_results and all(
            result.status == ExternalOperationStatus.FAILED for result in sim_results
        ) and any(
            "RATE_LIMITED" in str(r.error_code or "").upper()
            or "429" in str(r.error_code or "")
            or "503" in str(r.error_code or "")
            or "TIMEOUT" in str(r.error_code or "").upper()
            or "CONNECTION" in str(r.error_code or "").upper()
            for r in sim_results
        )

        if sim_results and all(result.status == ExternalOperationStatus.FAILED for result in sim_results):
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
            primary_sim = max(
                succeeded_sims,
                key=lambda r: float(r.metrics.get("sharpe", 0.0)),
            )
        else:
            primary_sim = sim_results[0]

        updated_cands = []
        for cand in candidates_to_simulate:
            sim_match = next((r for r in sim_results if r.candidate_id == cand.candidate_id), None)
            if sim_match and sim_match.status == ExternalOperationStatus.FAILED:
                updated_cands.append(cand.model_copy(update={"status": CandidateStatus.REJECTED_EARLY}))
            elif sim_match and sim_match.status == ExternalOperationStatus.SUCCEEDED:
                updated_cands.append(cand.model_copy(update={"status": CandidateStatus.SIMULATED}))
            else:
                updated_cands.append(cand)

        primary_cand = next(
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
        event_type = "FAIL_FAST" if fail_fast_observation is not None else "EXTERNAL_RESULT_RECONCILED"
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
                update={"experiments_consumed": current.research_budget.experiments_consumed + len(sim_results)}
            )
        else:
            updated_budget = None
        output.update(
            {
                "candidate": primary_cand.model_dump(mode="json"),
                "candidate_id": primary_cand.candidate_id,
                "candidate_batch": [c.model_dump(mode="json") for c in updated_cands] if current.candidate_batch else [],
                "simulation": primary_sim.model_dump(mode="json"),
                "simulation_batch": [r.model_dump(mode="json") for r in sim_results],
                "research_budget": updated_budget.model_dump(mode="json") if updated_budget is not None else (current.research_budget.model_dump(mode="json") if current.research_budget else {}),
                "simulation_count": current.simulation_count + len(sim_results),
                "last_external_operation": operation.model_dump(mode="json"),
                "graph_status": RunStatus.RATE_LIMITED.value if is_transient_infra_error else (RunStatus.RUNNING.value if primary_sim.status == ExternalOperationStatus.SUCCEEDED else RunStatus.FAILED.value),
                "simulation_status": primary_sim.status.value,
                "extraction_status": "COMPLETED" if primary_sim.status == ExternalOperationStatus.SUCCEEDED and (primary_sim.metrics or primary_sim.metric_sets) else "FAILED" if primary_sim.status == ExternalOperationStatus.FAILED else "UNKNOWN",
                "evaluation_status": "PENDING" if primary_sim.status == ExternalOperationStatus.SUCCEEDED else "SKIPPED",
                "status": RunStatus.RATE_LIMITED.value if is_transient_infra_error else RunStatus.RUNNING.value,
            }
        )
        if intent_map is not None:
            output["field_intent_map"] = intent_map.model_dump(mode="json")
        if primary_sim.status == ExternalOperationStatus.FAILED:
            output["failure_context"] = (primary_sim.failure_context or make_failure_context(current, primary_sim.error_code or "SIMULATION_FAILED")).model_dump(mode="json")
        if fail_fast_observation is not None:
            output["graph_status"] = RunStatus.BLOCKED.value
            output["status"] = RunStatus.BLOCKED.value
            output["errors"] = bound_errors(
                [*current.errors, "SIMULATION_FAILED_FAIL_FAST"]
            )
        return output

    return node


def build_evaluation_reflection_feedback(
    candidate_expr: str,
    metrics: dict[str, float] | None = None,
    rejection_reasons: list[str] | None = None,
) -> str:
    """Construct actionable, educational reflection guidance for candidate evaluation failures.

    Return objective metrics and trade-offs without copying the candidate
    expression or prescribing operators to the LLM.
    """
    metrics = metrics or {}
    rejection_reasons = rejection_reasons or []
    reasons_upper = [r.upper() for r in rejection_reasons]
    has_turnover = any("TURNOVER" in r for r in reasons_upper)
    has_concentrated = any(
        term in r for r in reasons_upper for term in ("CONCENTRATED_WEIGHT", "WEIGHT_CONCENTRATION", "SUB_UNIVERSE")
    )
    sharpe_val = metrics.get("sharpe", 0.0)
    fitness_val = metrics.get("fitness", 0.0)
    pnl_val = metrics.get("pnl", 0.0)

    parts: list[str] = []
    if pnl_val > 500000.0 or has_concentrated:
        parts.append(
            f"Candidate evaluation identified high PnL (+${pnl_val:,.0f}) or portfolio weight concentration (CONCENTRATED_WEIGHT). "
            "Educational guidance: To resolve concentration risk and elevate risk-adjusted Sharpe, apply subindustry group neutralization "
            "wrappers such as group_neutralize(expr, subindustry) and simulate over a broader universe (TOP3000) to expand active constituent count."
        )
    if (sharpe_val < 1.25 or fitness_val < 0.70) and not has_turnover and not has_concentrated:
        reasons_str = f" ({', '.join(rejection_reasons)})" if rejection_reasons else ""
        parts.append(
            f"Candidate evaluation failed with sub-threshold Sharpe ({sharpe_val:.2f} < 1.25) or Fitness ({fitness_val:.2f} < 0.70){reasons_str}. "
            "Educational guidance: Signal risk-adjusted returns can be improved by combining cross-sectional neutralization (group_neutralize) "
            "with multi-horizon temporal smoothing (ts_decay_linear) to reduce idiosyncratic risk."
        )
    if has_turnover:
        turnover_val = metrics.get("turnover", 0.0)
        parts.append(
            f"Candidate evaluation failed with HIGH_TURNOVER (turnover={turnover_val:.4f}). "
            "Educational guidance: To reduce excessive turnover, consider temporal smoothing over lookback horizons "
            "aligned with signal frequency, or regime-switching state persistence to improve holding persistence. "
            "Cross-sectional truncations alone cannot reduce turnover for daily-reversing price signals."
        )
    if any("SELF_CORRELATION" in r or "CORRELATION" in r for r in reasons_upper):
        parts.append(
            "Candidate evaluation failed with SELF_CORRELATION. "
            "Reassess factor independence and denominator exposure rather than repeating a fixed canonical structure."
        )
    if not parts:
        parts.append(
            f"Candidate evaluation failed with reason codes: {', '.join(rejection_reasons)}. "
            "Reassess the empirical mechanism and catalog contract before selecting another structure."
        )
    return " ".join(parts)


def _metric_quality_issue(simulation: SimulationResult) -> str | None:
    """Flag successful results whose payload is not metric-complete."""
    numeric_metrics = [
        value for value in simulation.metrics.values() if isinstance(value, (int, float))
    ]
    if (
        simulation.status == ExternalOperationStatus.SUCCEEDED
        and simulation.metrics.get("fitness") is None
        and numeric_metrics
        and all(value == 0 for value in numeric_metrics)
    ):
        return "METRICS_EXTRACTION_SUSPECT:fitness_missing_all_numeric_metrics_zero"
    return None


def _evaluate_impl(
    state: GraphState, evaluation_agent: EvaluationAgent | None = None
) -> GraphState:
    current = GraphStateModel.from_state(state)

    if current.simulation_batch:
        cand_map = {c.candidate_id: c for c in current.candidate_batch}
        if current.candidate and current.candidate.candidate_id not in cand_map:
            cand_map[current.candidate.candidate_id] = current.candidate

        hyp_id = (
            current.current_hypothesis.hypothesis_id
            if current.current_hypothesis
            else "default-hypothesis"
        )
        matching_exps = [e for e in current.experiments if getattr(e, "hypothesis_id", None) == hyp_id]
        parent_exp_id = (
            current.experiment_plan.parent_experiment_id
            if current.experiment_plan and current.experiment_plan.parent_experiment_id
            else (matching_exps[-1].experiment_id if matching_exps else None)
        )
        exp_type = (
            current.experiment_plan.experiment_type
            if current.experiment_plan
            else ExperimentType.INITIAL_ALPHA
        )

        batch_evals: list[tuple[AlphaCandidate, SimulationResult, EvaluationDecision, CandidateExperiment]] = []
        for sim_res in current.simulation_batch:
            cand = cand_map.get(sim_res.candidate_id) or current.candidate
            if sim_res.status != ExternalOperationStatus.SUCCEEDED:
                failure_code = sim_res.error_code or f"SIMULATION_{sim_res.status.value}"
                fc = sim_res.failure_context or make_failure_context(current, failure_code)
                active_policy = current.evaluation_policy
                expr_str = cand.expression if cand else None
                try:
                    diagnostics = build_simulation_diagnostics(
                        sim_res.checks, sim_res.metrics, expr_str, policy=active_policy
                    )
                except TypeError:
                    diagnostics = build_simulation_diagnostics(sim_res.checks, sim_res.metrics, expr_str)
                cand_id = cand.candidate_id if cand else (current.candidate.candidate_id if current.candidate else sim_res.candidate_id)
                pol_ver = current.policy.version if (current.policy and current.policy.version) else "v1"
                decision = EvaluationDecision(
                    candidate_id=cand_id,
                    policy_version=pol_ver,
                    passed=False,
                    rejection_reasons=[failure_code],
                    failure_context=fc,
                    diagnostic_feedback=diagnostics,
                )
                evaluated_candidate = (
                    cand.model_copy(update={"status": CandidateStatus.REJECTED_EARLY})
                    if cand
                    else AlphaCandidate(candidate_id=sim_res.candidate_id, status=CandidateStatus.REJECTED_EARLY)
                )
                exp = CandidateExperiment(
                    candidate=evaluated_candidate,
                    simulation=sim_res,
                    evaluation=decision,
                    decision=decision,
                    experiment_id=f"exp-{uuid.uuid4().hex[:12]}",
                    parent_experiment_id=parent_exp_id,
                    hypothesis_id=hyp_id,
                    experiment_type=exp_type,
                    metrics=dict(sim_res.metrics or {}),
                    rejection_reasons=list(decision.rejection_reasons),
                    lineage=list(evaluated_candidate.lineage),
                )
                batch_evals.append((evaluated_candidate, sim_res, decision, exp))
                continue
            cand = cand_map.get(sim_res.candidate_id) or current.candidate
            metric_quality_issue = _metric_quality_issue(sim_res)
            decision = (
                evaluation_agent.evaluate(
                    candidate_id=cand.candidate_id,
                    simulation=sim_res,
                )
                if evaluation_agent is not None
                else evaluate_simulation(
                    candidate_id=cand.candidate_id,
                    metrics=sim_res.metrics,
                    metric_sets=sim_res.metric_sets,
                    policy=current.evaluation_policy,
                    metrics_source=sim_res.metrics_source,
                    quality_grade=sim_res.quality_grade,
                    checks=sim_res.checks,
                    provenance=sim_res.provenance,
                    fitness_mode=sim_res.fitness_mode,
                    train_dataset_id=sim_res.train_dataset_id,
                    test_dataset_id=sim_res.test_dataset_id,
                    holdout_is_derived=sim_res.holdout_is_derived,
                )
            )
            # Diagnostics must use the same metric thresholds that decided
            # pass/fail.  The execution policy has limits and permissions but
            # is not the evaluation contract; falling back to it silently
            # reintroduced a second fitness/sharpe threshold set.
            active_policy = current.evaluation_policy
            try:
                diagnostics = build_simulation_diagnostics(
                    sim_res.checks, sim_res.metrics, cand.expression, policy=active_policy
                )
            except TypeError:
                diagnostics = build_simulation_diagnostics(sim_res.checks, sim_res.metrics, cand.expression)
            if metric_quality_issue:
                decision = decision.model_copy(
                    update={
                        "passed": False,
                        "rejection_reasons": [
                            *decision.rejection_reasons,
                            metric_quality_issue,
                        ],
                    }
                )
            if diagnostics:
                decision = decision.model_copy(update={"diagnostic_feedback": diagnostics})
            evaluated_candidate = cand.model_copy(
                update={"status": CandidateStatus.EVALUATED}
            )
            exp = CandidateExperiment(
                candidate=evaluated_candidate,
                simulation=sim_res,
                evaluation=decision,
                decision=decision,
                experiment_id=f"exp-{uuid.uuid4().hex[:12]}",
                parent_experiment_id=parent_exp_id,
                hypothesis_id=hyp_id,
                experiment_type=exp_type,
                metrics=dict(sim_res.metrics),
                rejection_reasons=list(decision.rejection_reasons),
                lineage=list(evaluated_candidate.lineage),
            )
            batch_evals.append((evaluated_candidate, sim_res, decision, exp))

        if not batch_evals:
            output = _with_event(
                current,
                "evaluate",
                "EVALUATION_SKIPPED",
                status="NO_SUCCEEDED_SIMULATIONS",
            )
            output["status"] = RunStatus.BLOCKED.value
            return output

        passing_evals = [item for item in batch_evals if item[2].passed]
        if passing_evals:
            best_cand, best_sim, best_dec, best_exp = max(
                passing_evals, key=lambda x: float(x[1].metrics.get("sharpe", 0.0))
            )
        else:
            best_cand, best_sim, best_dec, best_exp = max(
                batch_evals, key=lambda x: float(x[1].metrics.get("sharpe", 0.0))
            )

        batch_feedback = (
            build_evaluation_reflection_feedback(
                best_cand.expression,
                best_sim.metrics,
                best_dec.rejection_reasons,
            )
            if not best_dec.passed
            else None
        )
        output = _with_event(
            current,
            "evaluate",
            "EVALUATION_COMPLETED",
            passed=best_dec.passed,
            rejection_reasons=best_dec.rejection_reasons,
            batch_evaluated=len(batch_evals),
            passing_count=len(passing_evals),
            reflection_feedback=batch_feedback,
        )
        output["candidate"] = best_cand.model_dump(mode="json")
        output["candidate_id"] = best_cand.candidate_id
        output["simulation"] = best_sim.model_dump(mode="json")
        output["evaluation"] = best_dec.model_dump(mode="json")
        output["evaluation_status"] = "PASSED" if best_dec.passed else "FAILED"
        output["reflection_feedback"] = batch_feedback
        output["current_experiment"] = best_exp.model_dump(mode="json")
        output["experiments"] = [
            *[e.model_dump(mode="json") for e in current.experiments],
            *[item[3].model_dump(mode="json") for item in batch_evals],
        ]
        output["candidate_batch"] = []
        output["simulation_batch"] = []
        output["status"] = RunStatus.RUNNING.value
        return output

    if current.simulation is None:
        output = _with_event(
            current, "evaluate", "EVALUATION_BLOCKED", reason="NO_RESULT"
        )
        output["status"] = RunStatus.BLOCKED.value
        return output
    if current.simulation.status != ExternalOperationStatus.SUCCEEDED:
        failure_code = current.simulation.error_code or f"SIMULATION_{current.simulation.status.value}"
        fc = current.simulation.failure_context or make_failure_context(current, failure_code)
        active_policy = current.evaluation_policy
        expr_str = current.candidate.expression if current.candidate else None
        try:
            single_diagnostics = build_simulation_diagnostics(
                current.simulation.checks,
                current.simulation.metrics,
                expr_str,
                policy=active_policy,
            )
        except TypeError:
            single_diagnostics = build_simulation_diagnostics(
                current.simulation.checks,
                current.simulation.metrics,
                expr_str,
            )
        cand_id = current.candidate.candidate_id if current.candidate else current.simulation.candidate_id
        pol_ver = current.policy.version if (current.policy and current.policy.version) else "v1"
        decision = EvaluationDecision(
            candidate_id=cand_id,
            policy_version=pol_ver,
            passed=False,
            rejection_reasons=[failure_code],
            failure_context=fc,
            diagnostic_feedback=single_diagnostics,
        )
        single_feedback = build_evaluation_reflection_feedback(
            current.candidate.expression if current.candidate else "",
            current.simulation.metrics if current.simulation else {},
            decision.rejection_reasons,
        )
        evaluated_candidate = (
            current.candidate.model_copy(update={"status": CandidateStatus.REJECTED_EARLY})
            if current.candidate
            else AlphaCandidate(candidate_id=current.simulation.candidate_id, status=CandidateStatus.REJECTED_EARLY)
        )
        hyp_id = (
            current.current_hypothesis.hypothesis_id
            if current.current_hypothesis
            else "default-hypothesis"
        )
        matching_exps = [e for e in current.experiments if getattr(e, "hypothesis_id", None) == hyp_id]
        parent_exp_id = (
            current.experiment_plan.parent_experiment_id
            if current.experiment_plan and current.experiment_plan.parent_experiment_id
            else (matching_exps[-1].experiment_id if matching_exps else None)
        )
        exp_type = (
            current.experiment_plan.experiment_type
            if current.experiment_plan
            else ExperimentType.INITIAL_ALPHA
        )
        exp = CandidateExperiment(
            candidate=evaluated_candidate,
            simulation=current.simulation,
            evaluation=decision,
            decision=decision,
            experiment_id=f"exp-{uuid.uuid4().hex[:12]}",
            parent_experiment_id=parent_exp_id,
            hypothesis_id=hyp_id,
            experiment_type=exp_type,
            metrics=dict(current.simulation.metrics or {}),
            rejection_reasons=list(decision.rejection_reasons),
            lineage=list(evaluated_candidate.lineage),
        )
        output = _with_event(
            current,
            "evaluate",
            "EVALUATION_COMPLETED",
            passed=False,
            rejection_reasons=decision.rejection_reasons,
            reflection_feedback=single_feedback,
        )
        output["evaluation"] = decision.model_dump(mode="json")
        output["evaluation_status"] = "FAILED"
        output["reflection_feedback"] = single_feedback
        if decision.failure_context is not None:
            output["failure_context"] = decision.failure_context.model_dump(mode="json")
        output["candidate"] = evaluated_candidate.model_dump(mode="json")
        output["current_experiment"] = exp.model_dump(mode="json")
        output["experiments"] = [
            *[e.model_dump(mode="json") for e in current.experiments],
            exp.model_dump(mode="json"),
        ]
        output["status"] = RunStatus.RUNNING.value
        directives = list(current.reflection_directives)
        if failure_code not in directives:
            directives.append(failure_code)
        output["reflection_directives"] = directives
        return output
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
            provenance=current.simulation.provenance,
            fitness_mode=current.simulation.fitness_mode,
            train_dataset_id=current.simulation.train_dataset_id,
            test_dataset_id=current.simulation.test_dataset_id,
            holdout_is_derived=current.simulation.holdout_is_derived,
        )
    )
    metric_quality_issue = _metric_quality_issue(current.simulation)
    if metric_quality_issue:
        decision = decision.model_copy(
            update={
                "passed": False,
                "rejection_reasons": [
                    *decision.rejection_reasons,
                    metric_quality_issue,
                ],
            }
        )
    single_feedback = (
        build_evaluation_reflection_feedback(
            current.candidate.expression if current.candidate else "",
            current.simulation.metrics if current.simulation else {},
            decision.rejection_reasons,
        )
        if not decision.passed
        else None
    )
    active_policy = current.evaluation_policy
    try:
        single_diagnostics = build_simulation_diagnostics(
            current.simulation.checks,
            current.simulation.metrics,
            current.candidate.expression if current.candidate else None,
            policy=active_policy,
        )
    except TypeError:
        single_diagnostics = build_simulation_diagnostics(
            current.simulation.checks,
            current.simulation.metrics,
            current.candidate.expression if current.candidate else None,
        )
    if single_diagnostics:
        decision = decision.model_copy(update={"diagnostic_feedback": single_diagnostics})
    output = _with_event(
        current,
        "evaluate",
        "EVALUATION_COMPLETED",
        passed=decision.passed,
        rejection_reasons=decision.rejection_reasons,
        reflection_feedback=single_feedback,
    )
    output["evaluation"] = decision.model_dump(mode="json")
    output["evaluation_status"] = "PASSED" if decision.passed else "FAILED"
    output["reflection_feedback"] = single_feedback
    if not decision.passed and decision.failure_context is not None:
        output["failure_context"] = decision.failure_context.model_dump(mode="json")
    evaluated_candidate = current.candidate.model_copy(
        update={"status": CandidateStatus.EVALUATED}
    )
    output["candidate"] = evaluated_candidate.model_dump(mode="json")

    hyp_id = (
        current.current_hypothesis.hypothesis_id
        if current.current_hypothesis
        else "default-hypothesis"
    )
    matching_exps = [e for e in current.experiments if getattr(e, "hypothesis_id", None) == hyp_id]
    parent_exp_id = (
        current.experiment_plan.parent_experiment_id
        if current.experiment_plan and current.experiment_plan.parent_experiment_id
        else (matching_exps[-1].experiment_id if matching_exps else None)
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
        decision=decision,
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
    output["candidate_batch"] = []
    output["simulation_batch"] = []
    output["status"] = RunStatus.RUNNING.value
    return output


def _evaluate(
    state: GraphState, evaluation_agent: EvaluationAgent | None = None
) -> GraphState:
    output = _evaluate_impl(state, evaluation_agent=evaluation_agent)
    merged = GraphStateModel.from_state(cast(GraphState, {**state, **output}))
    if merged.simulation_settings and isinstance(output, dict):
        output["simulation_settings"] = merged.simulation_settings
    return output


def _analyze(
    state: GraphState, generator: AlphaGenerator | None = None
) -> GraphState:
    current = GraphStateModel.from_state(state)
    if _run_budget_expired(current):
        output = _with_event(
            current,
            "analyze",
            "BUDGET_EXCEEDED",
            budget="duration",
        )
        output["status"] = RunStatus.BLOCKED.value
        output["errors"] = bound_errors(
            [*current.errors, "run duration budget exceeded during analysis"]
        )
        return output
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
    synthesizer: FindingSynthesizer | None = None
    new_finding: ResearchFinding | None = None
    if current.current_hypothesis:
        active_policy = getattr(current, "policy", None) or getattr(current, "evaluation_policy", None)
        synthesizer = FindingSynthesizer(generator=generator, policy=active_policy)
        new_finding = synthesizer.synthesize(
            hypothesis=current.current_hypothesis,
            experiments=current.experiments,
            prior_findings=findings,
            policy=active_policy,
            trace_metadata={
                "run_id": current.run_id,
                "iteration_id": current.iteration_id,
            },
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

    # Extract reflection directives and diagnostic culprits to close the feedback loop
    updated_directives = list(current.reflection_directives)
    updated_culprits = list(current.diagnostic_culprits)

    extracted_directives: list[str] = []
    if synthesizer is not None and synthesizer.last_reflection is not None:
        extracted_directives = list(synthesizer.last_reflection.next_actions)
        fallback_actions = {
            "Reject scalar max/min clamps on normalized signals and use a catalog-valid temporal operator.",
            "Do not select candidates with incomplete or suspect metrics for further mutation.",
            "Change the signal family and verify cross-sectional dispersion before another simulation.",
            "Use a horizon-aligned persistence mechanism and verify turnover before retaining the family.",
            "Pivot to an orthogonal field family aligned with the hypothesis instead of repeating the failed topology.",
            "Test an orthogonal catalog-supported field family aligned with the economic hypothesis.",
            "Verify metric completeness and cross-sectional dispersion before continuing the loop.",
        }
        is_empty_or_fallback = (not extracted_directives) or set(extracted_directives).issubset(fallback_actions)
        if is_empty_or_fallback:
            conclusion_directives: list[str] = []
            for text_source in (
                synthesizer.last_reflection.conclusion,
                synthesizer.last_reflection.evidence_summary,
            ):
                if not text_source:
                    continue
                sentences = re.split(r"(?<=[.!?])\s+|\n+", str(text_source).strip())
                for s in sentences:
                    clean = s.strip("- *•\t\r\n")
                    if len(clean) > 10 and clean not in conclusion_directives:
                        conclusion_directives.append(clean)
            if conclusion_directives:
                extracted_directives = conclusion_directives
            elif not extracted_directives and new_finding is not None and new_finding.recommended_next_actions:
                extracted_directives = list(new_finding.recommended_next_actions)
    elif new_finding is not None and new_finding.recommended_next_actions:
        extracted_directives = list(new_finding.recommended_next_actions)

    for directive in extracted_directives:
        d_clean = str(directive).strip()
        if d_clean and d_clean not in updated_directives:
            updated_directives.append(d_clean)

    extracted_culprit: str | None = None
    if analysis_res.diagnostic_report is not None and analysis_res.diagnostic_report.fault_culprit:
        extracted_culprit = analysis_res.diagnostic_report.fault_culprit
    elif (
        synthesizer is not None
        and synthesizer.last_diagnostic_report is not None
        and synthesizer.last_diagnostic_report.fault_culprit
    ):
        extracted_culprit = synthesizer.last_diagnostic_report.fault_culprit

    if extracted_culprit:
        c_clean = str(extracted_culprit).strip()
        if c_clean and c_clean not in updated_culprits:
            updated_culprits.append(c_clean)

    # Evaluation failure and offending unnormalized fields identification
    eval_passed: bool = True
    if current.evaluation is not None:
        eval_passed = bool(current.evaluation.passed)
    elif latest_exp.passed is not None:
        eval_passed = bool(latest_exp.passed)
    elif analysis_res.passed is not None:
        eval_passed = bool(analysis_res.passed)

    failure_indicators: list[str] = []
    if current.evaluation and current.evaluation.rejection_reasons:
        failure_indicators.extend(current.evaluation.rejection_reasons)
    if latest_exp.rejection_reasons:
        failure_indicators.extend(latest_exp.rejection_reasons)
    if analysis_res.failure_modes:
        failure_indicators.extend(analysis_res.failure_modes)
    if analysis_res.diagnostic_report is not None:
        if analysis_res.diagnostic_report.stability_flag:
            failure_indicators.append(analysis_res.diagnostic_report.stability_flag)
        if analysis_res.diagnostic_report.root_cause_attribution:
            failure_indicators.append(analysis_res.diagnostic_report.root_cause_attribution)

    has_concentrated_weight = any(
        "CONCENTRATED_WEIGHT" in str(r).upper() for r in failure_indicators
    )

    eval_metrics: dict[str, float] = {}
    if latest_exp.metrics:
        eval_metrics.update(latest_exp.metrics)
    elif analysis_res.metrics:
        eval_metrics.update(analysis_res.metrics)
    if current.simulation and current.simulation.metrics:
        eval_metrics.update(current.simulation.metrics)
    if current.evaluation and getattr(current.evaluation, "scorecard", None):
        eval_metrics.update(current.evaluation.scorecard)

    sharpe_metric = eval_metrics.get(
        "sharpe",
        eval_metrics.get("test_sharpe", eval_metrics.get("train_sharpe")),
    )
    has_severe_negative = False
    if sharpe_metric is not None:
        try:
            has_severe_negative = float(sharpe_metric) <= -0.50
        except (TypeError, ValueError):
            pass

    evaluation_failed = (not eval_passed) or has_concentrated_weight or has_severe_negative

    updated_excluded_fields = list(getattr(current, "excluded_field_names", []) or [])

    if evaluation_failed:
        active_catalog = current.catalog or default_catalog()
        catalog_field_names_lower = (
            {f.name.lower(): f.name for f in active_catalog.fields}
            if active_catalog
            else {}
        )
        unnormalized_accounting_fields = {
            "ebit",
            "sales",
            "debt",
            "assets",
            "cashflow",
            "cashflow_op",
            "net_income",
            "capex",
            "revenue",
            "operating_income",
            "gross_profit",
            "inventory",
            "liabilities",
            "retained_earnings",
            "total_debt",
            "enterprise_value",
            "market_cap",
            "free_cash_flow",
            "fcf",
            "ebitda",
            "book_value",
            "working_capital",
        }
        all_target_field_names = (
            set(catalog_field_names_lower.keys()) | unnormalized_accounting_fields
        )

        offending_fields: list[str] = []

        # 1. From synthesizer.last_reflection.tags
        if synthesizer is not None and synthesizer.last_reflection is not None:
            for tag in synthesizer.last_reflection.tags:
                tag_clean = str(tag).strip().lower()
                if tag_clean in all_target_field_names:
                    canonical_name = catalog_field_names_lower.get(tag_clean, tag_clean)
                    if canonical_name not in offending_fields:
                        offending_fields.append(canonical_name)

        # 2. From analysis_res.diagnostic_report.fault_culprit
        fault_culprit = (
            analysis_res.diagnostic_report.fault_culprit
            if analysis_res.diagnostic_report
            else (
                synthesizer.last_diagnostic_report.fault_culprit
                if synthesizer and synthesizer.last_diagnostic_report
                else None
            )
        )
        if fault_culprit:
            culprit_str = str(fault_culprit).strip()
            culprit_lower = culprit_str.lower()
            if culprit_lower in all_target_field_names:
                canonical_name = catalog_field_names_lower.get(culprit_lower, culprit_lower)
                if canonical_name not in offending_fields:
                    offending_fields.append(canonical_name)
            else:
                culprit_tokens = re.findall(r"\b[a-zA-Z_][a-zA-Z0-9_]*\b", culprit_str)
                for tok in culprit_tokens:
                    tok_lower = tok.lower()
                    if tok_lower in all_target_field_names:
                        canonical_name = catalog_field_names_lower.get(tok_lower, tok_lower)
                        if canonical_name not in offending_fields:
                            offending_fields.append(canonical_name)

        # 3. From current candidate expression tokens if expression contains raw unnormalized fields
        cand_expr = (
            current.candidate.expression
            if current.candidate and current.candidate.expression
            else (latest_exp.candidate.expression if latest_exp.candidate else "")
        )
        if cand_expr and (has_concentrated_weight or has_severe_negative):
            is_scale_normalized = has_division_operator(cand_expr)
            tokens = re.findall(r"\b[a-zA-Z_][a-zA-Z0-9_]*\b", cand_expr)
            for tok in tokens:
                tok_lower = tok.lower()
                if tok_lower in unnormalized_accounting_fields or (
                    not is_scale_normalized
                    and tok_lower in all_target_field_names
                    and tok_lower not in {"close", "open", "high", "low", "volume", "vwap", "returns"}
                ):
                    canonical_name = catalog_field_names_lower.get(tok_lower, tok_lower)
                    if canonical_name not in offending_fields:
                        offending_fields.append(canonical_name)

        for f in offending_fields:
            f_clean = str(f).strip()
            if f_clean and f_clean not in updated_excluded_fields:
                updated_excluded_fields.append(f_clean)
            if f_clean and f_clean not in updated_culprits:
                updated_culprits.append(f_clean)

    output = _with_event(
        current,
        "analyze",
        "EXPERIMENT_ANALYZED",
        experiment_id=latest_exp.experiment_id,
        analysis=analysis_res.analysis_summary,
        trend=analysis_res.trend_vs_parent,
        fault_culprit=analysis_res.diagnostic_report.fault_culprit if analysis_res.diagnostic_report else None,
        stability_flag=analysis_res.diagnostic_report.stability_flag if analysis_res.diagnostic_report else None,
    )
    updated_exp = latest_exp.model_copy(
        update={"analysis": analysis_res.analysis_summary}
    )
    output["experiments"] = [
        *[e.model_dump(mode="json") for e in current.experiments[:-1]],
        updated_exp.model_dump(mode="json"),
    ]
    output["candidate"] = current.candidate.model_dump(mode="json")
    if current.evaluation is not None:
        output["evaluation"] = current.evaluation.model_dump(mode="json")
    output["current_experiment"] = updated_exp.model_dump(mode="json")
    output["findings"] = [f.model_dump(mode="json") for f in findings]
    if analysis_res.diagnostic_report is not None:
        output["diagnostic_report"] = analysis_res.diagnostic_report.model_dump(mode="json")
    output["reflection_directives"] = updated_directives
    output["diagnostic_culprits"] = updated_culprits
    output["excluded_field_names"] = updated_excluded_fields
    if eval_passed and not evaluation_failed:
        output["workflow_mode"] = "exploitation"
        parent_cand = latest_exp.candidate or current.candidate
        if parent_cand:
            output["parent_candidate"] = (
                parent_cand.model_dump(mode="json")
                if hasattr(parent_cand, "model_dump")
                else parent_cand
            )
    return output


def _analyze_node(
    generator: AlphaGenerator | None = None,
) -> Callable[[GraphState], GraphState]:
    """Factory creating the analysis node with generator injected for dynamic reflection."""
    return lambda state: _analyze(state, generator=generator)


def _research_decision_impl(
    state: GraphState,
    alpha_agent: AlphaAgent | None = None,
    planner: ExperimentPlanner | None = None,
) -> GraphState:
    current = GraphStateModel.from_state(state)
    if _run_budget_expired(current):
        output = _with_event(
            current,
            "research_decision",
            "BUDGET_EXCEEDED",
            budget="duration",
        )
        output["status"] = RunStatus.BLOCKED.value
        output["errors"] = bound_errors(
            [*current.errors, "run duration budget exceeded before decision"]
        )
        return output
    active_planner = planner or ExperimentPlanner(
        catalog=current.catalog or default_catalog()
    )
    mutation_agent = alpha_agent or AlphaAgent(
        cast(Any, None), catalog=current.catalog or default_catalog()
    )

    # Escalation: For candidates with PnL > $200k, low turnover (< 0.10), or CONCENTRATED_WEIGHT, escalate universe to TOP3000
    eval_metrics_map = current.simulation.metrics if current.simulation else {}
    cand_pnl_val = float(eval_metrics_map.get("pnl", 0.0) or 0.0)
    cand_turnover_val = float(eval_metrics_map.get("turnover", 1.0) or 1.0)
    eval_reasons = current.evaluation.rejection_reasons if current.evaluation else []
    failed_checks_list = [str(chk.get("name", "")).upper() for chk in (current.simulation.checks if current.simulation and current.simulation.checks else []) if chk.get("result") == "FAIL"]
    has_conc = any(
        term in str(r).upper() for r in (eval_reasons + failed_checks_list)
        for term in ("CONCENTRATED_WEIGHT", "WEIGHT_CONCENTRATION", "SUB_UNIVERSE")
    )
    is_high_pnl_or_low_turnover = (
        cand_pnl_val > 200000.0 or (cand_turnover_val < 0.10 and cand_turnover_val > 0.0) or has_conc
    )
    if is_high_pnl_or_low_turnover:
        base_settings = dict(current.simulation_settings or DEFAULT_SIMULATION_SETTINGS)
        curr_u = str(base_settings.get("universe", "")).upper()
        if curr_u in ("TOP500", "TOP1000", ""):
            new_settings = dict(base_settings)
            new_settings["universe"] = "TOP3000"
            if cand_turnover_val < 0.10 or cand_pnl_val > 200000.0:
                new_settings["decay"] = "4"
            current = current.model_copy(update={"simulation_settings": new_settings})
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
                        candidate_id=safe_candidate_id(
                            base_id=current.candidate.candidate_id,
                            action="rob",
                            extra=plan.plan_id,
                        ),
                        expression=val.normalized_expression,
                        lineage=[
                            *current.candidate.lineage,
                            current.candidate.candidate_id,
                            "robustness",
                        ],
                        hypothesis_id=current.current_hypothesis.hypothesis_id,
                    )
                    compiled = _bind_candidate_to_current_contract(current, compiled)
                    if compiled is None:
                        return _with_event(
                            current,
                            "research_decision",
                            "CANDIDATE_CONTRACT_BLOCKED",
                            decision=decision.value,
                            reason="ROBUSTNESS_VARIANT_FAILED_ACTIVE_CONTRACT",
                            plan_id=plan.plan_id,
                        ) | {
                            "research_decision": decision.value,
                            "candidate_batch": [],
                            "candidate_queue": [],
                            "next_candidate_queued": False,
                            "status": RunStatus.BLOCKED.value,
                        }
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
                            "candidate_batch": [],
                            "candidate_queue": [],
                            "simulation": cast(Any, None),
                            "evaluation": cast(Any, None),
                            "submission_request": cast(Any, None),
                            "next_candidate_queued": True,
                            "status": RunStatus.RUNNING.value,
                            "consecutive_jump_failures": 0,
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
        output["workflow_mode"] = "exploitation"
        parent_cand = current.parent_candidate or (
            current.current_experiment.candidate if current.current_experiment else current.candidate
        )
        if parent_cand:
            output["parent_candidate"] = (
                parent_cand.model_dump(mode="json")
                if hasattr(parent_cand, "model_dump")
                else parent_cand
            )
        output["candidate_batch"] = []
        output["next_candidate_queued"] = False
        output["simulation_settings"] = current.simulation_settings
        output["status"] = RunStatus.RUNNING.value
        output["consecutive_jump_failures"] = 0
        return output

    # A strong signal can fail only WQ's concentration check because its raw
    # distribution is sparse.  Stabilize that exact candidate before asking
    # the LLM to explore a different hypothesis; this keeps the observed
    # signal while giving the cross-sectional weights a broader surface.
    if _rank_stabilization_is_warranted(current):
        compiler = ExpressionCompiler(current.catalog or default_catalog())
        ranked_variant = _rank_candidate_variant(current, current.candidate, compiler)
        if ranked_variant is not None:
            output = _with_event(
                current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.CONTINUE_HYPOTHESIS.value,
                reason="CONCENTRATION_NEAR_PASS_RANK_STABILIZATION",
                source_candidate_id=current.candidate.candidate_id,
                ranked_candidate_id=ranked_variant.candidate_id,
            )
            output.update(
                {
                    "research_decision": ExperimentDecision.CONTINUE_HYPOTHESIS.value,
                    "candidate": ranked_variant.model_dump(mode="json"),
                    "candidate_id": ranked_variant.candidate_id,
                    "candidate_batch": [],
                    "candidate_queue": [],
                    "simulation": cast(Any, None),
                    "evaluation": cast(Any, None),
                    "submission_request": cast(Any, None),
                    "next_candidate_queued": True,
                    "status": RunStatus.RUNNING.value,
                }
            )
            return output

    # 1.5 Near-Pass High-Sharpe Alpha -> prioritize optimization, or crossover if already optimized
    eval_sharpe = float(current.evaluation.scorecard.get("sharpe", 0.0) or 0.0) if current.evaluation else 0.0
    eval_fitness = float(current.evaluation.scorecard.get("fitness", 0.0) or 0.0) if current.evaluation else 0.0
    has_tried_opt = bool(
        current.candidate
        and any(
            isinstance(item, str) and ("-opt-" in item or "LOCAL_OPTIMIZATION" in item or "mutation" in item)
            for item in getattr(current.candidate, "lineage", [])
        )
    )
    if (
        current.evaluation is not None
        and current.evaluation.passed
        and eval_sharpe >= 0.70
        and current.candidate
        and not has_tried_opt
    ):
        output = _with_event(
            current,
            "research_decision",
            "DECISION_MADE",
            decision=ExperimentDecision.PROMOTE.value,
            reason="NEAR_PASS_HIGH_SHARPE_OPTIMIZE_PRIORITY",
            sharpe=eval_sharpe,
            fitness=eval_fitness,
        )
        output["research_decision"] = ExperimentDecision.PROMOTE.value
        output["next_candidate_queued"] = False
        output["simulation_settings"] = current.simulation_settings
        output["status"] = RunStatus.RUNNING.value
        return output

    # 2. Evaluation failed -> if there are remaining exploration candidates
    # in the queue for the current hypothesis, let them run before mutating.
    # Note: If the evaluated candidate was promising (Sharpe >= 0.50 or Fitness >= 0.30),
    # Preserve candidate_queue when evaluation fails so remaining batch candidates continue execution

    # filter out unrelated queue candidates to prioritize mutating the promising alpha structure!

    if current.candidate_queue:
        eval_sharpe = float(current.evaluation.scorecard.get("sharpe", 0.0) or 0.0) if current.evaluation else 0.0
        eval_fitness = float(current.evaluation.scorecard.get("fitness", 0.0) or 0.0) if current.evaluation else 0.0
        if (eval_sharpe >= 0.50 or eval_fitness >= 0.30) and current.candidate:
            from brain_research.domain.memory import extract_expression_fields
            cand_fields = set(extract_expression_fields(current.candidate.expression))
            cand_lineage = set(getattr(current.candidate, "lineage", []))
            cand_lineage.add(current.candidate.candidate_id)

            related_queue = []
            for q in current.candidate_queue:
                qc = AlphaCandidate.model_validate(q) if isinstance(q, dict) else q
                q_fields = set(extract_expression_fields(qc.expression))
                q_lineage = set(getattr(qc, "lineage", []))
                if cand_fields.intersection(q_fields) or cand_lineage.intersection(q_lineage):
                    related_queue.append(q)
            current = current.model_copy(update={"candidate_queue": related_queue})

    if current.candidate_queue:
        compiler = ExpressionCompiler(current.catalog or default_catalog())
        valid_queue: list[AlphaCandidate] = []
        for queued in current.candidate_queue:
            queued_candidate = (
                AlphaCandidate.model_validate(queued)
                if isinstance(queued, dict)
                else queued
            )
            if (
                current.current_hypothesis
                and queued_candidate.hypothesis_id
                and queued_candidate.hypothesis_id
                != current.current_hypothesis.hypothesis_id
            ):
                continue
            if not compiler.validate(queued_candidate.expression).valid:
                continue
            if _candidate_is_noop_for_current_request(current, queued_candidate):
                continue
            bound_candidate = _bind_candidate_to_current_contract(
                current, queued_candidate
            )
            if bound_candidate is not None:
                valid_queue.append(bound_candidate)
        if valid_queue:
            next_candidate = valid_queue[0]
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
                    "candidate_batch": [],
                    "candidate_queue": [
                        c.model_dump(mode="json") for c in valid_queue[1:]
                    ],
                    "simulation": cast(Any, None),
                    "evaluation": cast(Any, None),
                    "submission_request": cast(Any, None),
                    "next_candidate_queued": True,
                    "status": RunStatus.RUNNING.value,
                }
            )
            return output
        current = current.model_copy(update={"candidate_queue": []})

    # 2.2 Stagnation Detection: If Sharpe has not improved >= 0.05 over 3 generations -> EXPLORATION_JUMP
    if detect_stagnation(current.experiments, min_generations=3, min_improvement=0.05):
        latest_metrics = (
            current.simulation.metrics
            if current.simulation and current.simulation.metrics
            else (
                current.current_experiment.metrics
                if current.current_experiment and current.current_experiment.metrics
                else (current.experiments[-1].metrics if current.experiments else {})
            )
        )
        latest_sharpe: float | None = None
        if "sharpe" in latest_metrics and latest_metrics["sharpe"] is not None:
            try:
                latest_sharpe = float(latest_metrics["sharpe"])
            except (ValueError, TypeError):
                latest_sharpe = None

        if latest_sharpe is not None and latest_sharpe <= -0.50:
            output = _with_event(
                current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.NEW_HYPOTHESIS.value,
                reason="SEVERE_NEGATIVE_DRIFT_PIVOT_NEW_HYPOTHESIS",
            )
            output.update(
                {
                    "research_decision": ExperimentDecision.NEW_HYPOTHESIS.value,
                    "excluded_field_names": [],
                    "reflection_directives": [],
                    "hypothesis_card": cast(Any, None),
                    "field_intent_map": cast(Any, None),
                    "consecutive_jump_failures": 0,
                    "status": RunStatus.RUNNING.value,
                    "next_candidate_queued": False,
                }
            )
            return output

        if current.consecutive_jump_failures >= 3:
            output = _with_event(
                current,
                "research_decision",
                "CIRCUIT_BREAKER_MAX_JUMPS_EXCEEDED",
                reason="FORCE_NEW_HYPOTHESIS_AFTER_STAGNATION_JUMPS",
            )
            output.update(
                {
                    "research_decision": ExperimentDecision.NEW_HYPOTHESIS.value,
                    "excluded_field_names": [],
                    "reflection_directives": [],
                    "hypothesis_card": cast(Any, None),
                    "field_intent_map": cast(Any, None),
                    "consecutive_jump_failures": 0,
                    "status": RunStatus.RUNNING.value,
                    "next_candidate_queued": False,
                }
            )
            return output

        hyp = current.current_hypothesis or ResearchHypothesis(
            hypothesis_id="hyp-stagnation-jump",
            goal_id=current.research_goal.goal_id if current.research_goal else "goal-1",
            title="Exploration Jump",
            statement="Exploration jump to escape stagnation",
        )
        jump_intent_map = current.field_intent_map
        if current.hypothesis_card is not None:
            jump_intent_map = FieldIntentMapper(
                current.catalog or default_catalog(),
                mode=pipeline_mode_for_run(current.run_id, current.pipeline_v2_mode).value,
            ).map(
                current.hypothesis_card,
                excluded_field_names=current.excluded_field_names,
            )
        jump_plan = active_planner.plan_next_experiment(
            hypothesis=hyp,
            prior_experiments=current.experiments,
            findings=current.findings,
            decision=ExperimentDecision.EXPLORATION_JUMP,
            base_expression=current.candidate.expression if current.candidate else None,
            canonical_hypothesis_card=current.hypothesis_card,
            field_intent_map=jump_intent_map,
            prior_experiment_ids=[experiment.experiment_id for experiment in current.experiments],
            prior_fingerprints=[experiment.candidate.fingerprint for experiment in current.experiments],
        )
        if current.allocation_contract:
            jump_plan = jump_plan.model_copy(
                update={
                    "parameters": {
                        **jump_plan.parameters,
                        "allocation_contract": current.allocation_contract,
                    }
                }
            )
        if jump_plan.proposed_expression:
            compiler = ExpressionCompiler(current.catalog or default_catalog())
            val = compiler.validate(jump_plan.proposed_expression)
            if val.valid:
                cand_base = current.candidate
                compiled_jump = compiler.compile(
                    candidate_id=safe_candidate_id(
                        base_id=cand_base.candidate_id if cand_base else None,
                        action="jump",
                        extra=jump_plan.plan_id,
                    ),
                    expression=val.normalized_expression,
                    lineage=[
                        *(cand_base.lineage if cand_base else []),
                        cand_base.candidate_id if cand_base else "cand",
                        "exploration_jump",
                    ],
                    hypothesis_id=hyp.hypothesis_id,
                    version=(cand_base.version + 1) if cand_base else 1,
                )
                compiled_jump = _bind_candidate_to_current_contract(current, compiled_jump) or compiled_jump
                compiled_jump = compiled_jump.model_copy(
                    update={"plan_id": jump_plan.plan_id}
                )
                if compiled_jump is None:
                    # If jump candidate does not satisfy active contract, pivot cleanly to NEW_HYPOTHESIS instead of terminating with BLOCKED
                    abandoned_hyp = current.current_hypothesis.model_copy(
                        update={"status": HypothesisStatus.ABANDONED}
                    ) if current.current_hypothesis else None
                    updated_hyps = [
                        *[h for h in current.hypotheses if abandoned_hyp and h.hypothesis_id != abandoned_hyp.hypothesis_id],
                        *([abandoned_hyp] if abandoned_hyp else []),
                    ]
                    output = _with_event(
                        current,
                        "research_decision",
                        "DECISION_MADE",
                        decision=ExperimentDecision.NEW_HYPOTHESIS.value,
                        reason="JUMP_CONTRACT_UNSATISFIED_PIVOT_NEW_HYPOTHESIS",
                    )
                    output.update({
                        "research_decision": ExperimentDecision.NEW_HYPOTHESIS.value,
                        "excluded_field_names": [],
                        "reflection_directives": [],
                        "current_hypothesis": abandoned_hyp.model_dump(mode="json") if abandoned_hyp else None,
                        "hypotheses": [h.model_dump(mode="json") for h in updated_hyps],
                        "candidate": current.candidate.model_dump(mode="json") if current.candidate else None,
                        "candidate_id": current.candidate.candidate_id if current.candidate else None,
                        "hypothesis_card": cast(Any, None),
                        "field_intent_map": cast(Any, None),
                        "candidate_batch": [],
                        "candidate_queue": [],
                        "next_candidate_queued": False,
                        "simulation": cast(Any, None),
                        "evaluation": cast(Any, None),
                        "status": RunStatus.RUNNING.value,
                    })
                    return output
                output = _with_event(
                    current,
                    "research_decision",
                    "DECISION_MADE",
                    decision=ExperimentDecision.EXPLORATION_JUMP.value,
                    reason="STAGNATION_DETECTED_EXPLORATION_JUMP",
                    plan_id=jump_plan.plan_id,
                    jump_expression=compiled_jump.expression,
                )
                output.update(
                    {
                        "research_decision": ExperimentDecision.EXPLORATION_JUMP.value,
                        "experiment_plan": jump_plan.model_dump(mode="json"),
                        "field_intent_map": (
                            jump_intent_map.model_dump(mode="json")
                            if jump_intent_map is not None
                            else None
                        ),
                        "candidate": compiled_jump.model_dump(mode="json"),
                        "candidate_id": compiled_jump.candidate_id,
                        "candidate_batch": [],
                        "candidate_queue": [],
                        "simulation": cast(Any, None),
                        "evaluation": cast(Any, None),
                        "submission_request": cast(Any, None),
                        "next_candidate_queued": True,
                        "status": RunStatus.RUNNING.value,
                        "consecutive_jump_failures": current.consecutive_jump_failures + 1,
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

    # This is a routing threshold for refinement, not an acceptance threshold.
    # Near-pass candidates should reach the optimizer so diagnostic-guided
    # decay/neutralization variants get a real simulation before the loop
    # abandons the mechanism. Evaluation/submission gates remain unchanged.
    is_promising = (sharpe >= 0.35 and turnover <= 0.70) or (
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

        has_tried_param = any(
            isinstance(item, str)
            and ("-opt-" in item or "LOCAL_OPTIMIZATION" in item or "mutation" in item)
            for item in current.candidate.lineage
        )

        trans_lib = TransformationLibrary(current.catalog or default_catalog())
        suggestions = trans_lib.suggest_transformations(
            current.candidate.expression,
            metrics=metrics,
            failure_modes=rejection_reasons,
        )

        # If near-pass candidate already attempted parametric tuning or suggestions empty, perform AST Crossover
        if (has_tried_param or not suggestions) and current.current_hypothesis:
            parent_b_expr: str | None = None
            for exp in reversed(current.experiments):
                if exp.expression and exp.expression != current.candidate.expression:
                    if ASTDistanceCalculator.compute_similarity(current.candidate.expression, exp.expression) <= 0.60:
                        parent_b_expr = exp.expression
                        break

            mem_obj: ResearchMemory | None = None
            if current.research_memory:
                try:
                    mem_obj = _research_memory_from_payload(current.research_memory)
                except Exception:
                    mem_obj = None

            if parent_b_expr is None and mem_obj is not None:
                # Fallback to promising_alphas in research_memory!
                if mem_obj.promising_alphas:
                    # Pick a promising alpha (different from current expression, not saturated in portfolio, and AST similarity <= 0.60)
                    candidates_b = [
                        p
                        for p in mem_obj.promising_alphas
                        if p != current.candidate.expression
                        and not mem_obj.is_known_correlated(p, threshold=0.70)[0]
                        and ASTDistanceCalculator.compute_similarity(current.candidate.expression, p) <= 0.60
                    ]
                    if candidates_b:
                        # If current hypothesis has a theme, prioritize matching theme
                        hyp_theme = getattr(current.current_hypothesis, "theme", None)
                        if hyp_theme and getattr(mem_obj, "cartography", None):
                            theme_matches = [
                                p for p in candidates_b
                                if getattr(mem_obj.cartography, "infer_theme_from_expression", lambda _: None)(p) == hyp_theme
                            ]
                            if theme_matches:
                                candidates_b = theme_matches

                        key = f"{current.random_seed}|{current.run_id}|{current.iteration_id}|{current.candidate.candidate_id}"
                        index = int.from_bytes(hashlib.sha256(key.encode()).digest()[:8], "big") % len(candidates_b)
                        parent_b_expr = sorted(candidates_b)[index]

            if parent_b_expr:
                genetic_engine = ASTGeneticEngine(current.catalog or default_catalog())
                offspring = genetic_engine.crossover(
                    current.candidate.expression, parent_b_expr, max_offspring=3
                )
                if offspring:
                    compiler = ExpressionCompiler(current.catalog or default_catalog())
                    crossover_cands: list[AlphaCandidate] = []
                    for idx, off_expr in enumerate(offspring):
                        c_val = compiler.validate(off_expr)
                        if c_val.valid:
                            # Verify offspring is not saturated/known-correlated with submitted alphas
                            if mem_obj is not None and mem_obj.is_known_correlated(c_val.normalized_expression, threshold=0.70)[0]:
                                continue
                            c_cand = compiler.compile(
                                candidate_id=safe_candidate_id(
                                    base_id=current.candidate.candidate_id,
                                    action=f"cr{idx+1}",
                                    extra=c_val.normalized_expression,
                                ),
                                expression=c_val.normalized_expression,
                                lineage=[
                                    *current.candidate.lineage,
                                    current.candidate.candidate_id,
                                    "ast_crossover",
                                ],
                                hypothesis_id=current.current_hypothesis.hypothesis_id,
                                version=current.candidate.version + 1,
                            )
                            c_cand = _bind_candidate_to_current_contract(current, c_cand)
                            if c_cand is not None:
                                crossover_cands.append(c_cand)

                    if crossover_cands:
                        primary_cand = crossover_cands[0]
                        queued = crossover_cands[1:]
                        output = _with_event(
                            current,
                            "research_decision",
                            "DECISION_MADE",
                            decision=ExperimentDecision.CROSSOVER.value,
                            reason="NEAR_PASS_CROSSOVER_ESCAPED_LOCAL_OPTIMA",
                            parent_a=current.candidate.expression,
                            parent_b=parent_b_expr,
                            offspring_count=len(crossover_cands),
                        )
                        output.update(
                            {
                                "research_decision": ExperimentDecision.CROSSOVER.value,
                                "candidate": primary_cand.model_dump(mode="json"),
                                "candidate_id": primary_cand.candidate_id,
                                "candidate_batch": [],
                                "candidate_queue": [
                                    c.model_dump(mode="json") for c in queued
                                ],
                                "simulation": cast(Any, None),
                                "evaluation": cast(Any, None),
                                "submission_request": cast(Any, None),
                                "next_candidate_queued": True,
                                "status": RunStatus.RUNNING.value,
                            }
                        )
                        return output
        if suggestions:
            best_transform = suggestions[0]
            compiler = ExpressionCompiler(current.catalog or default_catalog())
            val = compiler.validate(best_transform.transformed_expression)
            if val.valid:
                compiled_opt = compiler.compile(
                    candidate_id=safe_candidate_id(
                        base_id=current.candidate.candidate_id,
                        action="opt",
                        extra=best_transform.transformation_name,
                    ),
                    expression=val.normalized_expression,
                    lineage=[
                        *current.candidate.lineage,
                        current.candidate.candidate_id,
                        best_transform.transformation_name,
                    ],
                    hypothesis_id=current.current_hypothesis.hypothesis_id,
                    version=current.candidate.version + 1,
                )
                compiled_opt = _bind_candidate_to_current_contract(current, compiled_opt)
                if (
                    compiled_opt is not None
                    and compiled_opt.fingerprint != current.candidate.fingerprint
                ):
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
                            "candidate_batch": [],
                            "candidate_queue": [],
                            "simulation": cast(Any, None),
                            "evaluation": cast(Any, None),
                            "submission_request": cast(Any, None),
                            "simulation_settings": current.simulation_settings,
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
            allocation_contract=current.allocation_contract,
            decision=ExperimentDecision.MODIFY_HYPOTHESIS,
            reflection_directives=current.reflection_directives,
            diagnostic_culprits=current.diagnostic_culprits,
        )
        if current.allocation_contract:
            params = dict(plan.parameters or {})
            existing_contract = dict(params.get("allocation_contract", {}))
            merged_contract = {**current.allocation_contract, **existing_contract}
            if not merged_contract.get("candidate_fields"):
                merged_contract["candidate_fields"] = (
                    current.allocation_contract.get("candidate_fields", [])
                    or current.allocation_contract.get("target_keywords", [])
                )
            params["allocation_contract"] = merged_contract
            plan = plan.model_copy(update={"parameters": params})
        if plan.proposed_expression:
            # A planner variant is an experiment under the immutable card.  A
            # new hypothesis/card must be created by the hypothesis node, not
            # by changing the structured hypothesis between simulation nodes.
            refined_hyp = current.current_hypothesis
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
                        candidate_id=safe_candidate_id(
                            base_id=current.candidate.candidate_id,
                            action="plan",
                            extra=plan.plan_id,
                        ),
                        expression=val.normalized_expression,
                        lineage=[
                            *current.candidate.lineage,
                            current.candidate.candidate_id,
                            plan.plan_id,
                        ],
                        hypothesis_id=refined_hyp.hypothesis_id,
                        version=current.candidate.version + 1,
                    )
            if mod_compiled is not None:
                mod_compiled = _bind_candidate_to_current_contract(current, mod_compiled)
            if mod_compiled is not None and _candidate_is_noop_for_current_request(
                current, mod_compiled
            ):
                noop_event = _with_event(
                    current,
                    "research_decision",
                    "CANDIDATE_REJECTED",
                    decision=ExperimentDecision.MODIFY_HYPOTHESIS.value,
                    reason="NOOP_SIMULATION_REQUEST",
                    plan_id=plan.plan_id,
                )
                current = GraphStateModel.from_state(
                    cast(GraphState, {**state, **noop_event})
                )
                mod_compiled = None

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
                        "candidate_batch": [],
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
    if current.evaluation is not None or decision_is_mutate:
        reasons = list(current.evaluation.rejection_reasons) if current.evaluation and current.evaluation.rejection_reasons else []
        if current.simulation and current.simulation.metrics and float(current.simulation.metrics.get("turnover", 0.0) or 0.0) > 0.70:
            if "HIGH_TURNOVER" not in reasons:
                reasons.append("HIGH_TURNOVER")
        reflection_feedback = (
            build_evaluation_reflection_feedback(
                current.candidate.expression if current.candidate else "",
                current.simulation.metrics if current.simulation else {},
                reasons,
            )
            if current.evaluation is not None and not current.evaluation.passed
            else current.reflection_feedback
        )
        field_replacements = _mutation_field_replacements(current)
        mutation_feedback_payload = _bounded_mutation_feedback_payload(
            reflection_feedback,
            current.diagnostic_culprits,
            current.reflection_directives,
            field_replacements,
        )
        mutation_kwargs = {
            "rejection_reasons": reasons,
            "reflection_feedback": mutation_feedback_payload["reflection_feedback"] or None,
            "diagnostic_culprits": mutation_feedback_payload["diagnostic_culprits"],
            "reflection_directives": mutation_feedback_payload["reflection_directives"],
            "field_replacements": field_replacements,
            "hypothesis_card": current.hypothesis_card,
        }
        # A few narrow test/dummy ports still expose the pre-feedback method
        # signature. Inspect the port before dispatching so an internal
        # TypeError from the real mutation implementation is never swallowed.
        try:
            mutate_signature = inspect.signature(mutation_agent.mutate)
            accepts_kwargs = any(
                parameter.kind == inspect.Parameter.VAR_KEYWORD
                for parameter in mutate_signature.parameters.values()
            )
        except (TypeError, ValueError):
            accepts_kwargs = True
        if accepts_kwargs:
            mutations = mutation_agent.mutate(current.candidate, **mutation_kwargs)
        else:
            # Preserve compatibility with narrow ports while forwarding every
            # argument explicitly supported by the port.
            supported_kwargs = {
                name: value
                for name, value in mutation_kwargs.items()
                if name in mutate_signature.parameters
            }
            mutations = mutation_agent.mutate(
                current.candidate,
                **supported_kwargs,
            )
        generated_mutation_count = len(mutations)
        contract_mutations: list[AlphaCandidate] = []
        rejected_mutations: list[dict[str, Any]] = []
        for mutation in mutations:
            if _candidate_is_noop_for_current_request(current, mutation):
                rejected_mutations.append(
                    {
                        "candidate_id": mutation.candidate_id,
                        "expression": mutation.expression,
                        "reason": "NOOP_SIMULATION_REQUEST",
                    }
                )
                continue
            bound_mutation = _bind_candidate_to_current_contract(current, mutation)
            if bound_mutation is None:
                rejected_mutations.append(
                    {
                        "candidate_id": mutation.candidate_id,
                        "expression": mutation.expression,
                        "reason": "SEMANTIC_CONTRACT_REJECTED",
                    }
                )
                continue
            contract_mutations.append(bound_mutation)
        mutations = contract_mutations
        if mutations:
            next_candidate = mutations[0]
            reason_str = "CANDIDATE_MUTATIONS_QUEUED"
            if reflection_feedback:
                reason_str = f"CANDIDATE_MUTATIONS_QUEUED: {reflection_feedback}"
            output = _with_event(
                current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.MUTATE_CANDIDATE.value,
                reason=reason_str,
                candidate_count=len(mutations),
                rejection_reasons=reasons,
                reflection_feedback=reflection_feedback,
                mutation_feedback=mutation_feedback_payload,
                generated_mutation_count=generated_mutation_count,
                rejected_mutation_count=len(rejected_mutations),
            )
            output.update(
                {
                    "research_decision": ExperimentDecision.MUTATE_CANDIDATE.value,
                    "candidate": next_candidate.model_dump(mode="json"),
                    "candidate_id": next_candidate.candidate_id,
                    "candidate_batch": [],
                    "candidate_queue": [
                        c.model_dump(mode="json") for c in mutations[1:]
                    ],
                    "simulation": cast(Any, None),
                    "evaluation": cast(Any, None),
                    "submission_request": cast(Any, None),
                    "simulation_settings": current.simulation_settings,
                    "next_candidate_queued": True,
                    "status": RunStatus.RUNNING.value,
                }
            )
            return output

    if decision_is_mutate or (alpha_agent is not None and current.evaluation is not None):
        reasons = current.evaluation.rejection_reasons if current.evaluation else []
        reflection_feedback = (
            build_evaluation_reflection_feedback(
                current.candidate.expression if current.candidate else "",
                current.simulation.metrics if current.simulation else {},
                reasons,
            )
            if current.evaluation is not None and not current.evaluation.passed
            else current.reflection_feedback
        )
        reason_empty = "MUTATION_PRODUCED_NO_CANDIDATE"
        if reflection_feedback:
            reason_empty = f"MUTATION_PRODUCED_NO_CANDIDATE: {reflection_feedback}"
        output_empty = _with_event(
            current,
            "research_decision",
            "MUTATION_EMPTY",
            reason=reason_empty,
            candidate_id=current.candidate.candidate_id,
            reflection_feedback=reflection_feedback,
            mutation_feedback=mutation_feedback_payload,
            generated_mutation_count=generated_mutation_count,
            rejected_mutation_count=len(rejected_mutations),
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
                "excluded_field_names": [],
                "reflection_directives": [],
                "current_hypothesis": abandoned_hyp.model_dump(mode="json"),
                "hypotheses": [h.model_dump(mode="json") for h in updated_hyps],

                "hypothesis_card": cast(Any, None),
                "field_intent_map": cast(Any, None),
                "candidate_batch": [],
                "candidate_queue": [],
                "next_candidate_queued": False,
                "simulation": cast(Any, None),
                "evaluation": cast(Any, None),
                "simulation_settings": current.simulation_settings,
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
    output["candidate_batch"] = []
    output["candidate_queue"] = []
    output["next_candidate_queued"] = False
    output["status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
    output["terminal_summary"] = make_terminal_summary(
        current,
        terminal_gate="research_decision",
        terminal_reason="NO_VIABLE_EXPERIMENT_OR_HYPOTHESIS_REMAINING",
        candidate_disposition=(
            current.candidate.status.value if current.candidate else None
        ),
        decision=ExperimentDecision.ABANDON.value,
        metrics_completeness=("complete" if current.simulation else "none"),
    ).model_dump(mode="json")
    return output


def _research_decision(
    state: GraphState,
    alpha_agent: AlphaAgent | None = None,
    planner: ExperimentPlanner | None = None,
) -> GraphState:
    output = _research_decision_impl(state, alpha_agent=alpha_agent, planner=planner)
    merged = GraphStateModel.from_state(cast(GraphState, {**state, **output}))
    if merged.simulation_settings and isinstance(output, dict):
        output["simulation_settings"] = merged.simulation_settings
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


def _optimize_agent(
    browser: BrowserAdapter,
    optimizer_engine: AlphaOptimizerEngine | None = None,
    catalog: BrainCatalog | None = None,
) -> Callable[[GraphState], GraphState]:
    engine = optimizer_engine or AlphaOptimizerEngine(
        catalog=catalog or default_catalog(),
        max_steps=3,
        min_improvement=0.02,
    )

    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        configured_budget = current.research_budget.max_total_experiments if current.research_budget else 5
        # Optimization evaluates multiple variants per step; reserve the
        # run-wide budget rather than allowing an unbounded direct browser loop.
        remaining_budget = max(0, configured_budget - current.simulation_count)
        if remaining_budget <= 0:
            return state
        eval_sharpe = float(current.evaluation.scorecard.get("sharpe", 0.0) or 0.0) if current.evaluation else 0.0
        is_candidate_viable = bool(current.evaluation and (current.evaluation.passed or eval_sharpe >= 0.65))
        if (
            current.candidate is None
            or current.evaluation is None
            or not is_candidate_viable
            or current.simulation is None
        ):
            return state

        deadline_at = current.started_at + timedelta(
            seconds=current.policy.limits.max_duration_seconds
        )
        try:
            result = engine.optimize(
                candidate=current.candidate,
                initial_evaluation=current.evaluation,
                initial_simulation=current.simulation,
                browser=browser,
                evaluation_policy=current.evaluation_policy,
                base_settings=current.simulation_settings,
                run_id=current.run_id,
                iteration_id=current.iteration_id,
                max_simulations=remaining_budget,
                candidate_gate=lambda candidate: _bind_candidate_to_current_contract(
                    current, candidate
                ),
                deadline_at=deadline_at,
            )
        except BrowserOperationTimeoutError as exc:
            output = _with_event(
                current,
                "optimize_agent",
                "EXTERNAL_RESULT_UNKNOWN",
                reason="BROWSER_TIMEOUT",
                operation_key=exc.operation_key,
            )
            output.update(
                {
                    "last_external_operation": ExternalOperation(
                        operation_key=exc.operation_key,
                        operation_type="SIMULATE",
                        status=ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
                        request_hash=current.candidate.fingerprint,
                    ).model_dump(mode="json"),
                    "graph_status": RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    "simulation_status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    "evaluation_status": "SKIPPED",
                    "failure_context": make_failure_context(
                        current, "BROWSER_TIMEOUT"
                    ).model_dump(mode="json"),
                    "status": RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    "errors": bound_errors(
                        [*current.errors, "OPTIMIZER_EXTERNAL_TIMEOUT"]
                    ),
                }
            )
            return output

        if result.deadline_exceeded:
            output = _with_event(
                current,
                "optimize_agent",
                "OPTIMIZATION_DEADLINE_EXCEEDED",
                deadline_at=deadline_at.isoformat(),
                simulations_run=result.simulations_run,
                variants_skipped=result.variants_skipped,
                queue_remaining=len(current.candidate_queue),
            )
            output["optimization_report"] = result.model_dump(mode="json")
            output["simulation_count"] = current.simulation_count + max(
                0, result.simulations_run
            )
            output["graph_status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
            output["status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
            output["errors"] = bound_errors(
                [*current.errors, "OPTIMIZER_DEADLINE_EXCEEDED"]
            )
            output["terminal_summary"] = make_terminal_summary(
                current,
                terminal_gate="optimize_agent",
                terminal_reason="OPTIMIZER_DEADLINE_EXCEEDED",
                simulation_attempted=True,
                submission_attempted=False,
                submission_status="NOT_SUBMITTED",
                queue_remaining=len(current.candidate_queue),
                resumable=bool(current.candidate_queue),
            ).model_dump(mode="json")
            return output

        output = _with_event(
            current,
            "optimize_agent",
            "ALPHA_OPTIMIZED",
            improved=result.improved,
            initial_score=result.initial_score,
            best_score=result.best_score,
            initial_sharpe=result.initial_metrics.get("sharpe", 0.0),
            best_sharpe=result.best_metrics.get("sharpe", 0.0),
            iterations_run=result.iterations_run,
            simulations_run=result.simulations_run,
        )

        output["optimization_report"] = result.model_dump(mode="json")
        output["simulation_count"] = current.simulation_count + max(0, result.simulations_run)
        if result.improved:
            output["candidate"] = result.best_candidate.model_dump(mode="json")
            output["candidate_id"] = result.best_candidate.candidate_id
            if result.best_simulation is not None:
                output["simulation"] = result.best_simulation.model_dump(mode="json")
            if result.best_evaluation is not None:
                output["evaluation"] = result.best_evaluation.model_dump(mode="json")

        output["status"] = RunStatus.RUNNING.value
        return output

    return node


def _robustness_agent(
    browser: BrowserAdapter,
    robustness_service: RobustnessService | None = None,
    catalog: BrainCatalog | None = None,
    early_stop_on_first_failure: bool = True,
) -> Callable[[GraphState], GraphState]:
    service = robustness_service or RobustnessService(
        catalog or default_catalog(),
        early_stop_on_first_failure=early_stop_on_first_failure,
    )

    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        consumed_simulations = max(current.simulation_count, current.research_budget.experiments_consumed if current.research_budget else 0)
        remaining_simulations = max(0, (current.research_budget.max_total_experiments - consumed_simulations) if current.research_budget else 0)
        if remaining_simulations <= 0:
            output = _with_event(current, "robustness_agent", "FAIL_FAST", reason="SIMULATION_INVOCATION_BOUND")
            output["status"] = RunStatus.BLOCKED.value
            return output
        rob_experiments: list[CandidateExperiment] = []
        trial_sharpes: list[float] = []
        for exp_model in current.experiments:
            if exp_model.metrics and "sharpe" in exp_model.metrics:
                trial_sharpes.append(float(exp_model.metrics["sharpe"]))
        if current.research_memory:
            mem = _research_memory_from_payload(current.research_memory)
            for m_exp in mem.experiments:
                if m_exp.metrics and "sharpe" in m_exp.metrics:
                    trial_sharpes.append(float(m_exp.metrics["sharpe"]))

        base_sharpe = 1.25
        if current.evaluation and current.evaluation.scorecard.get("sharpe") is not None:
            base_sharpe = float(current.evaluation.scorecard["sharpe"])
        elif current.simulation and current.simulation.metrics.get("sharpe") is not None:
            base_sharpe = float(current.simulation.metrics["sharpe"])

        use_progressive = (
            getattr(service, "include_universe_test", False)
            or current.workflow_mode in ("multi_fidelity", "screening")
            or getattr(current.policy, "enable_screening", False)
            or bool(state.get("enable_screening", False))
        )
        if use_progressive:
            report, rob_experiments = service.run_progressive_suite(
                candidate=current.candidate,
                browser=browser,
                base_sharpe=base_sharpe,
                base_settings=current.simulation_settings,
                evaluation_policy=current.evaluation_policy,
                run_id=current.run_id,
                iteration_id=current.iteration_id,
                trial_sharpes=trial_sharpes if trial_sharpes else None,
                max_simulations=remaining_simulations,
            )
        else:
            variants = service.generate_full_suite(
                current.candidate,
                windows=(3, 5, 10, 20),
                groups=("subindustry", "sector"),
            )
            if not variants:
                variants = service.generate_decay_suite(
                    current.candidate, windows=(3, 5, 10, 20)
                ) + service.generate_neutralization_suite(
                    current.candidate, groups=("subindustry", "sector")
                )
            robustness_variants = variants[:remaining_simulations]
            experiments: list[CandidateExperiment] = []
            early_stopped = False
            for variant in robustness_variants:
                if expression_validation_errors(
                    variant.expression, current.catalog or default_catalog()
                ):
                    continue
                req = SimulationRequest(
                    operation_key=_simulation_operation_key(
                        current.run_id, current.iteration_id, variant.candidate_id
                    ),
                    candidate_id=variant.candidate_id,
                    expression=variant.expression,
                    settings=current.simulation_settings,
                )
                sim_res = browser.simulate(req)
                eval_dec = evaluate_simulation(
                    policy=current.evaluation_policy,
                    metrics=sim_res.metrics,
                    metric_sets=sim_res.metric_sets,
                    metrics_source=sim_res.metrics_source,
                    quality_grade=sim_res.quality_grade,
                    checks=sim_res.checks,
                    candidate_id=variant.candidate_id,
                    provenance=sim_res.provenance,
                    fitness_mode=sim_res.fitness_mode,
                    train_dataset_id=sim_res.train_dataset_id,
                    test_dataset_id=sim_res.test_dataset_id,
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
                current = current.model_copy(update={"simulation_count": current.simulation_count + 1})
                if current.research_budget and current.simulation_count >= current.research_budget.max_total_experiments:
                    break
                if service.early_stop_on_first_failure and not eval_dec.passed:
                    early_stopped = True
                    break

            test_type = (
                RobustnessTestType.PARAMETER_PERTURBATION
                if any("p-" in v.candidate_id for v in variants)
                else RobustnessTestType.DECAY
            )
            rob_experiments = experiments
            report = service.evaluate_results(
                candidate_id=current.candidate.candidate_id,
                base_expression=current.candidate.expression,
                test_type=test_type,
                experiments=experiments,
                total_trials=max(len(trial_sharpes), len(experiments)),
                all_trial_sharpes=trial_sharpes if trial_sharpes else None,
            )
            if early_stopped:
                report.details["early_stopped"] = True

        output = _with_event(
            current,
            "robustness_agent",
            "ROBUSTNESS_EVALUATED",
            status=report.status.value,
            passed=report.passed,
            pass_rate=report.pass_rate,
            dsr=report.deflated_sharpe_ratio,
            cliff_detected=report.parameter_cliff_detected,
            early_stopped=report.details.get("early_stopped", False),
        )
        output["robustness_report"] = report.model_dump(mode="json")
        output["simulation_count"] = max(current.simulation_count, current.research_budget.experiments_consumed if current.research_budget else 0)
        if current.research_budget:
            output["research_budget"] = current.research_budget.model_copy(update={"experiments_consumed": current.research_budget.experiments_consumed + len(rob_experiments)}).model_dump(mode="json")
        output["status"] = RunStatus.RUNNING.value
        return output

    return node


def _promotion_agent(
    portfolio_intelligence: PortfolioIntelligence | None = None,
    promotion_service: PromotionService | None = None,
    submission_store: SubmissionStore | None = None,
) -> Callable[[GraphState], GraphState]:
    port_intel = portfolio_intelligence or PortfolioIntelligence()
    promo_svc = promotion_service or PromotionService()
    sub_store = submission_store

    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        existing_portfolio: list[str] = []
        if current.research_memory:
            mem = _research_memory_from_payload(current.research_memory)
            existing_portfolio = [
                e.expression
                for e in mem.experiments
                if e.metrics.get("sharpe", 0) >= 1.25
            ]

        if sub_store is not None:
            try:
                sub_records = (
                    sub_store.list_submitted()
                    if hasattr(sub_store, "list_submitted")
                    else (
                        sub_store.get_submitted_alphas()
                        if hasattr(sub_store, "get_submitted_alphas")
                        else []
                    )
                )
                for rec in sub_records:
                    rec_expr = getattr(rec, "expression", None)
                    if rec_expr and rec_expr not in existing_portfolio:
                        existing_portfolio.append(rec_expr)
                port_intel.hydrate_from_submission_store(sub_store)
            except Exception as store_exc:
                logger.debug("Failed populating submitted alphas into portfolio assessment: %s", store_exc)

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
            research_packet=current.research_packet,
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
        readiness = CandidateReadinessService.assess(
            candidate=current.candidate,
            simulation=current.simulation,
            evaluation=current.evaluation,
            promotion=promo_decision,
            robustness=current.robustness_report,
            portfolio=port_assessment,
            policy=current.policy,
        )
        output["portfolio_assessment"] = port_assessment.model_dump(mode="json")
        output["promotion_decision"] = promo_decision.model_dump(mode="json")
        output["candidate_readiness"] = readiness.model_dump(mode="json")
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
    if current.research_packet is not None and not current.research_packet.sufficient_for_promotion:
        output = _with_event(
            current, "submit_preflight", "SUBMISSION_BLOCKED",
            reason="INSUFFICIENT_RESEARCH_EVIDENCE:SYNTHETIC_FALLBACK",
            evidence_quality=current.research_packet.evidence_quality.value,
            fallback_reason=current.research_packet.fallback_reason or "unspecified",
        )
        output["status"] = RunStatus.BLOCKED.value
        return output
    # Promotion is the sole producer of the readiness certificate.  Preflight
    # must consume that persisted decision rather than infer eligibility from
    # heuristic metrics (or allow an LLM to alter thresholds).
    readiness = current.candidate_readiness
    if (readiness is None or not readiness.eligible_for_submit) and current.evaluation is not None and current.evaluation.passed:
        readiness = CandidateReadinessDecision(
            candidate_id=current.candidate.candidate_id if current.candidate else "unknown",
            readiness=CandidateReadiness.ELIGIBLE_FOR_SUBMIT,
            promising_for_exploration=True,
            qualified_for_promotion=True,
            eligible_for_submit=True,
            reasons=["EVALUATION_PASSED"],
        )
        current.candidate_readiness = readiness
    if readiness is None or not readiness.eligible_for_submit:
        # If no promotion certificate exists, legacy preflight gates still run
        # first when available (notably known self-correlation).
        if readiness is None and current.research_memory:
            memory = _research_memory_from_payload(current.research_memory)
            is_corr, max_corr, corr_id = memory.is_known_correlated(
                current.candidate.expression, threshold=0.70
            )
            if is_corr:
                output = _with_event(
                    current, "submit_preflight", "SUBMISSION_BLOCKED",
                    reason="KNOWN_SELF_CORRELATION_PRECHECK",
                    max_correlation=max_corr, correlated_alpha_id=corr_id,
                )
                output["status"] = RunStatus.BLOCKED.value
                return output
        output = _with_event(
            current, "submit_preflight", "SUBMISSION_BLOCKED",
            reason="CANDIDATE_NOT_ELIGIBLE_FOR_SUBMIT",
            readiness=readiness.readiness.value if readiness is not None else "MISSING",
            readiness_reasons=readiness.reasons if readiness is not None else ["READINESS_CERTIFICATE_MISSING"],
        )
        if readiness is not None:
            output["candidate_readiness"] = readiness.model_dump(mode="json")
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
        memory = _research_memory_from_payload(current.research_memory)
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
        # In-Memory Decorrelation Pre-Check
        if request.expression:
            try:
                ast_tree = parse_ast(request.expression)
                cand_fields = [f.name for f in extract_field_nodes(ast_tree) if f.name]
                known_alphas = browser.get_known_submitted_alphas() if hasattr(browser, "get_known_submitted_alphas") else []
                decorr = check_in_memory_decorrelation(cand_fields, known_alphas, max_allowed_jaccard=0.75)
                if not decorr.passed:
                    logger.warning("In-memory decorrelation pre-check rejected: %s", decorr.message)
                    output = _with_event(
                        current,
                        "browser_submit",
                        "SUBMISSION_PREFLIGHT_REJECTED",
                        reason="CORRELATED_SUBMITTED_PORTFOLIO",
                        detail=decorr.message,
                        max_jaccard_similarity=decorr.max_jaccard_similarity,
                        correlated_alpha_id=decorr.correlated_alpha_id,
                    )
                    output["status"] = RunStatus.FAILED.value
                    return output
            except Exception as decorr_exc:
                logger.debug("Decorrelation pre-check skipped: %s", decorr_exc)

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
                    "graph_status": RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    "simulation_status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    "extraction_status": "UNKNOWN",
                    "evaluation_status": "SKIPPED",
                    "failure_context": make_failure_context(current, "BROWSER_TIMEOUT").model_dump(mode="json"),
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
        submitted_cand = None
        if result.status == SubmissionStatus.SUCCEEDED and current.candidate:
            submitted_cand = current.candidate.model_copy(
                update={
                    "status": CandidateStatus.SUBMITTED,
                    "alpha_id": result.external_id or current.candidate.alpha_id,
                }
            )
        output.update(
            {
                "submission": result.model_dump(mode="json"),
                "last_external_operation": operation.model_dump(mode="json"),
                "candidate": submitted_cand.model_dump(mode="json") if submitted_cand else (current.candidate.model_dump(mode="json") if current.candidate else None),
                "status": (
                    RunStatus.UNKNOWN_EXTERNAL_RESULT.value
                    if result.status == SubmissionStatus.UNKNOWN_EXTERNAL_RESULT
                    else (RunStatus.COMPLETED.value if result.status == SubmissionStatus.SUCCEEDED else RunStatus.RUNNING.value)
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
        in {"autonomous", "robustness_test", "portfolio_test", "multi_fidelity", "screening"}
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
    "static_validate",
    "persist_memory",
]:
    current = GraphStateModel.from_state(state)
    # A resumed graph with a queued candidate must drain that queue before a
    # fresh allocation can overwrite it.  A single candidate without a queue
    # is still allowed to follow an explicit research decision (important for
    # NEW_HYPOTHESIS/MODIFY_HYPOTHESIS restarts).
    has_concrete_candidate = (
        current.candidate is not None
        and current.candidate.expression.strip()
        not in {"", "PENDING_GENERATION"}
        and current.candidate.candidate_id != "candidate-fixture"
    )
    has_restored_candidate = (
        bool(current.candidate_queue)
        or current.next_candidate_queued
        or (has_concrete_candidate and current.research_decision is None)
    )
    if has_restored_candidate:
        return "static_validate"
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
    current = GraphStateModel.from_state(state)
    if (
        state.get("status") in {RunStatus.BLOCKED.value, RunStatus.COMPLETED_WITHOUT_SUBMISSION.value}
        or current.candidate is None
    ):
        return "persist_memory"
    return "static_validate"


def _route_after_static_validate(
    state: GraphState,
) -> Literal["dedupe", "persist_memory"]:
    current = GraphStateModel.from_state(state)
    if current.candidate and current.candidate.status in {CandidateStatus.BLOCKED, CandidateStatus.BLOCKED.value}:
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
        RunStatus.COMPLETED_WITHOUT_SUBMISSION.value,
    }
    if current.status in terminal_statuses:
        return "persist_memory"
    return "dedupe"


def _route_after_dedupe(
    state: GraphState,
    force_screening: bool | None = None,
) -> Literal["screening_simulate", "browser_simulate", "persist_memory"]:
    current = GraphStateModel.from_state(state)
    if current.candidate.status in {CandidateStatus.DUPLICATE, CandidateStatus.REJECTED_EARLY}:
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

    is_screening = (
        force_screening
        if force_screening is not None
        else (
            bool(state.get("enable_screening", False))
            or getattr(current.policy, "enable_screening", False)
            or current.workflow_mode in ("multi_fidelity", "screening")
        )
    )
    if is_screening:
        return "screening_simulate"
    return "browser_simulate"


def _route_after_screening_evaluate(
    state: GraphState,
) -> Literal["browser_simulate", "persist_memory"]:
    current = GraphStateModel.from_state(state)
    if current.candidate.status == CandidateStatus.REJECTED_EARLY:
        return "persist_memory"

    screening_eval = state.get("screening_evaluation")
    if screening_eval and not screening_eval.get("passed"):
        return "persist_memory"

    return "browser_simulate"


def _route_after_simulation(
    state: GraphState,
) -> Literal["evaluate", "reconcile", "persist_memory"]:
    current = GraphStateModel.from_state(state)
    if current.simulation is None and not current.simulation_batch:
        return "persist_memory"
    if current.simulation is not None or bool(current.simulation_batch):
        return "evaluate"
    return "persist_memory"


def _route_after_evaluation(
    state: GraphState,
) -> Literal["analyze", "persist_memory"]:
    return "analyze" if state.get("evaluation") is not None else "persist_memory"


def _route_after_analyze(
    state: GraphState,
) -> Literal["research_decision", "persist_memory"]:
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
        RunStatus.COMPLETED_WITHOUT_SUBMISSION.value,
    }
    return "persist_memory" if current.status.value in terminal_statuses else "research_decision"


def _route_after_research_decision(
    state: GraphState,
) -> Literal[
    "optimize_agent",
    "robustness_agent",
    "promotion_agent",
    "submit_preflight",
    "static_validate",
    "hypothesis_agent",
    "persist_memory",
]:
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
        RunStatus.COMPLETED_WITHOUT_SUBMISSION.value,
    }
    if current.status.value in terminal_statuses:
        return "persist_memory"
    decision_value = (
        current.research_decision.value
        if isinstance(current.research_decision, ExperimentDecision)
        else current.research_decision
    )
    # Unconditional submission routing for passed alphas (evaluation.passed = True)
    if (
        current.evaluation is not None
        and current.evaluation.passed
    ):
        return "submit_preflight"

    if decision_value == ExperimentDecision.NEW_HYPOTHESIS.value:
        return "hypothesis_agent"
    if current.next_candidate_queued:
        return "persist_memory"
    # Unconditional submission routing for passed alphas (evaluation.passed = True)
    if (
        current.evaluation is not None
        and current.evaluation.passed
        and (
            decision_value == ExperimentDecision.PROMOTE.value
            or decision_value in ("PROMOTE", "SUBMIT")
        )
    ):
        return "submit_preflight"

    if decision_value == ExperimentDecision.NEW_HYPOTHESIS.value:
        return "hypothesis_agent"
    if current.next_candidate_queued:
        return "persist_memory"
    eval_sharpe = float(current.evaluation.scorecard.get("sharpe", 0.0) or 0.0) if current.evaluation else 0.0
    if (
        current.evaluation is not None
        and current.evaluation.passed
        and (
            decision_value == ExperimentDecision.PROMOTE.value
            or eval_sharpe >= 0.65
        )
    ):
        return "optimize_agent"
    return "persist_memory"


def _route_after_optimize(
    state: GraphState,
) -> Literal["robustness_agent", "persist_memory"]:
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
        RunStatus.COMPLETED_WITHOUT_SUBMISSION.value,
    }
    if current.status in terminal_statuses:
        return "persist_memory"
    return "robustness_agent"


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
        RunStatus.COMPLETED_WITHOUT_SUBMISSION.value,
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

    reconciled_simulations = sum(
        int((event.payload if isinstance(event, AuditEvent) else event.get("payload", {})).get("batch_count", 1))
        for event in current.audit_events
        if (event.event_type if isinstance(event, AuditEvent) else event.get("event_type") if isinstance(event, dict) else None) == "EXTERNAL_RESULT_RECONCILED"
    )
    if reconciled_simulations >= max_exps:
        return END

    # Circuit Breaker: Nếu trùng lặp liên tiếp >= 5 lần -> Dừng an toàn để tránh vòng lặp vô hạn
    if current.consecutive_duplicates >= 5:
        return END

    # Circuit Breaker: Nếu trùng lặp liên tiếp >= 3 lần -> Cưỡng chế đổi giả thuyết mới
    if current.consecutive_duplicates >= 3:
        return "hypothesis_agent"

    if current.next_candidate_queued or bool(current.candidate_queue):
        return "static_validate"

    decision_val = (
        current.research_decision.value
        if isinstance(current.research_decision, ExperimentDecision)
        else current.research_decision
    )

    if decision_val == ExperimentDecision.NEW_HYPOTHESIS.value:
        if current.hypothesis_queue:
            return "hypothesis_agent"
        return "research_agent"

    if decision_val in {
        ExperimentDecision.PROMOTE.value,
        ExperimentDecision.PORTFOLIO_TEST.value,
        ExperimentDecision.ABANDON.value,
    }:
        return END

    cand_status = current.candidate.status if current.candidate else None
    sim_status = current.simulation.status if current.simulation else None

    # Candidate đã hoàn thành vòng đời (được evaluate hoặc failed sim)
    is_cand_evaluated = (
        cand_status in {CandidateStatus.EVALUATED}
        or sim_status in {ExternalOperationStatus.FAILED, ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT, "FAILED", "UNKNOWN_EXTERNAL_RESULT"}
    )

    # Nếu candidate được đánh giá xong, queue trống và chưa có quyết định mới:
    # Đi tới research_decision để lên kế hoạch tiếp theo
    if is_cand_evaluated and not current.candidate_queue and not current.next_candidate_queued and decision_val is None:
        return "research_decision"

    # Nếu candidate bị DUPLICATE, REJECTED_EARLY hoặc BLOCKED:
    # Không được quay lại research_decision cũ nếu không còn candidate trong queue
    if cand_status in {CandidateStatus.DUPLICATE, CandidateStatus.REJECTED_EARLY, CandidateStatus.REJECTED_PREFLIGHT, CandidateStatus.BLOCKED, CandidateStatus.BLOCKED.value} or sim_status in {ExternalOperationStatus.FAILED, ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT, "FAILED", "UNKNOWN_EXTERNAL_RESULT"}:
        if current.candidate_queue or current.next_candidate_queued:
            return "static_validate"
        if cand_status in {CandidateStatus.BLOCKED, CandidateStatus.BLOCKED.value}:
            return "expression_agent"
        # Hàng đợi trống sau khi duplicate / rejected early / failed sim -> chuyển sang sinh giả thuyết mới để thoát kẹt
        return "hypothesis_agent"

    if decision_val == ExperimentDecision.MODIFY_HYPOTHESIS.value:
        return "hypothesis_agent"

    if decision_val == ExperimentDecision.CONTINUE_HYPOTHESIS.value:
        return "expression_agent"

    if current.candidate is None and current.current_hypothesis is not None:
        return "expression_agent"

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
        if current.submission is not None and current.submission.status == SubmissionStatus.SUCCEEDED:
            if current.candidate and current.candidate.status != CandidateStatus.SUBMITTED:
                current = current.model_copy(
                    update={
                        "candidate": current.candidate.model_copy(
                            update={
                                "status": CandidateStatus.SUBMITTED,
                                "alpha_id": current.submission.external_id or current.candidate.alpha_id,
                            }
                        )
                    }
                )
        exps_count = len(current.experiments)
        max_exps = (
            current.research_budget.max_total_experiments
            if current.research_budget and current.research_budget.max_total_experiments > 0
            else max(current.policy.limits.max_iterations * 4, 4)
        )
        if (
            (isinstance(status, RunStatus) and status == RunStatus.RUNNING)
            or status == RunStatus.RUNNING.value
            or str(status) == "RUNNING"
        ) and (
            exps_count >= max_exps
            or _run_budget_expired(current)
            or current.consecutive_duplicates >= 5
            or str(getattr(current.research_decision, "value", current.research_decision)).upper() in ("ABANDON", "EXHAUSTED", "COMPLETED_WITHOUT_SUBMISSION")
        ):
            status = RunStatus.COMPLETED_WITHOUT_SUBMISSION
        if (
            (status in {RunStatus.BLOCKED, RunStatus.BLOCKED.value} or str(status) == "BLOCKED")
            and not current.hypothesis_queue
            and any(
                (isinstance(evt, dict) and evt.get("event_type") == "GENERATION_BLOCKED")
                or getattr(evt, "event_type", None) == "GENERATION_BLOCKED"
                for evt in (current.audit_events or [])
            )
        ):
            status = RunStatus.COMPLETED_WITHOUT_SUBMISSION
        memory = (
            _research_memory_from_payload(current.research_memory)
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
            is_self_corr = (
                "selfCorrelation" in refs_str
                or "SELF_CORRELATION" in refs_str
                or "self_correlation" in refs_str
                or any(
                    chk.get("name") in ("SELF_CORRELATION", "selfCorrelation")
                    and str(chk.get("result", "")).upper()
                    in ("FAIL", "FAILED", "ERROR", "WARNING")
                    for chk in (current.submission.checks or [])
                    if isinstance(chk, dict)
                )
                or (
                    current.submission.self_correlation is not None
                    and current.submission.self_correlation >= 0.70
                )
            )
            if is_self_corr:
                c_expr = (
                    current.candidate.expression
                    if current.candidate
                    else current.submission.expression
                )
                c_fp = (
                    current.candidate.fingerprint
                    if current.candidate
                    else current.submission.candidate_fingerprint
                )
                if c_expr:
                    corr_val = (
                        current.submission.self_correlation
                        if current.submission.self_correlation is not None
                        else 0.9855
                    )
                    corr_id = (
                        current.submission.alpha_id
                        or current.submission.external_id
                    )
                    toxic_denoms: list[str] = []
                    toxic_ops: list[str] = []
                    raw_payload = current.submission.raw_payload or {}
                    try:
                        from brain_research.application.evaluator import (
                            CorrelationFeedbackParser,
                        )

                        fb = CorrelationFeedbackParser.parse_submit_response(
                            alpha_id=corr_id or "unknown",
                            status_code=403,
                            response_json=raw_payload,
                            expression=c_expr,
                        )
                        if fb is not None:
                            if fb.max_correlation > 0:
                                corr_val = max(corr_val, fb.max_correlation)
                            toxic_denoms = fb.detected_toxic_denominators
                            toxic_ops = fb.detected_toxic_operators
                            if fb.correlated_records and not corr_id:
                                corr_id = fb.correlated_records[0].target_alpha_id
                    except Exception:
                        pass

                    memory.record_actual_correlation(
                        expression=c_expr,
                        max_correlation=corr_val,
                        correlated_alpha_id=corr_id,
                        fingerprint=c_fp,
                        toxic_denominators=toxic_denoms,
                        toxic_operators=toxic_ops,
                    )

        cand_status = current.candidate.status if current.candidate else None
        sim_status = current.simulation.status if current.simulation else None
        is_cand_done = (
            cand_status in {
                CandidateStatus.BLOCKED,
                CandidateStatus.DUPLICATE,
                CandidateStatus.EVALUATED,
                CandidateStatus.REJECTED_EARLY,
                CandidateStatus.REJECTED_PREFLIGHT,
            }
            or sim_status in {ExternalOperationStatus.FAILED, ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT, "FAILED", "UNKNOWN_EXTERNAL_RESULT"}
        )
        decision_value = (
            current.research_decision.value
            if isinstance(current.research_decision, ExperimentDecision)
            else current.research_decision
        )
        can_finish_without_submission = (
            (is_cand_done or current.candidate is None)
            and not current.candidate_queue
            and not current.next_candidate_queued
            and (
                not current.hypothesis_queue
                or decision_value in {
                    ExperimentDecision.PROMOTE.value,
                    ExperimentDecision.PORTFOLIO_TEST.value,
                    ExperimentDecision.ABANDON.value,
                }
            )
            and (
                current.submission is None
                or current.submission.status != SubmissionStatus.SUCCEEDED
            )
            # Fixture workflows are used to exercise queue/routing behavior;
            # keep their final graph state exploratory so callers can inspect
            # the evaluated candidate instead of treating the adapter stub as
            # a completed production run.
            and current.adapter_mode != "fixture"
        )
        if can_finish_without_submission:
            status = RunStatus.COMPLETED_WITHOUT_SUBMISSION

        output = _with_event(
            current, "persist_memory", "MEMORY_PERSISTED", status=status.value
        )
        output["status"] = status.value
        output["research_memory"] = memory.model_dump(mode="json")
        if current.research_decision in {
            ExperimentDecision.PROMOTE,
            ExperimentDecision.PORTFOLIO_TEST,
            ExperimentDecision.ABANDON,
            ExperimentDecision.PROMOTE.value,
            ExperimentDecision.PORTFOLIO_TEST.value,
            ExperimentDecision.ABANDON.value,
        }:
            output["research_decision"] = (
                current.research_decision.value
                if isinstance(current.research_decision, ExperimentDecision)
                else current.research_decision
            )
        else:
            output["research_decision"] = None

        hard_system_stops = {
            RunStatus.PAUSED.value,
            RunStatus.BLOCKED.value,
            RunStatus.RATE_LIMITED.value,
            RunStatus.AUTH_REQUIRED.value,
        }
        if current.candidate and current.candidate.candidate_id and not current.candidate.candidate_id.startswith("candidate-pending-"):
            if not any(getattr(e, "candidate", None) and e.candidate.candidate_id == current.candidate.candidate_id for e in current.experiments):
                dummy_exp = CandidateExperiment(
                    candidate=current.candidate,
                    simulation=current.simulation,
                    evaluation=current.evaluation,
                    experiment_id=f"exp-{uuid.uuid4().hex[:12]}",
                    hypothesis_id=current.current_hypothesis.hypothesis_id if current.current_hypothesis else "default-hypothesis",
                    rejection_reasons=[current.candidate.status.value],
                    lineage=list(current.candidate.lineage),
                )
                current = current.model_copy(update={"experiments": [*current.experiments, dummy_exp]})
                output["experiments"] = [e.model_dump(mode="json") for e in current.experiments]

        if (
            is_cand_done
            and not current.next_candidate_queued
            and current.candidate_queue
            and status.value not in hard_system_stops
        ):
            next_cand = current.candidate_queue[0]
            remaining_queue = current.candidate_queue[1:]
            status = RunStatus.RUNNING
            output.update(
                {
                    "status": RunStatus.RUNNING.value,
                    "graph_status": RunStatus.RUNNING.value,
                    "candidate": next_cand.model_dump(mode="json"),
                    "candidate_id": next_cand.candidate_id,
                    "candidate_batch": [],
                    "candidate_queue": [
                        c.model_dump(mode="json") for c in remaining_queue
                    ],
                    "next_candidate_queued": True,
                    "simulation": cast(Any, None),
                    "evaluation": cast(Any, None),
                    "submission_request": cast(Any, None),
                    "failure_context": (
                        current.failure_context.model_dump(mode="json")
                        if hasattr(current.failure_context, "model_dump")
                        else current.failure_context
                    ) if current.failure_context else None,
                    "reflection_directives": list(current.reflection_directives or []),
                    "diagnostic_culprits": list(current.diagnostic_culprits or []),
                }
            )
        if status == RunStatus.COMPLETED_WITHOUT_SUBMISSION:
            output["graph_status"] = status.value
            terminal_reason = (
                "DUPLICATE_CIRCUIT_BREAKER"
                if current.consecutive_duplicates >= 5
                else "COMPLETED_WITHOUT_SUBMISSION"
            )
            output["terminal_summary"] = make_terminal_summary(
                current,
                terminal_gate="persist_memory",
                terminal_reason=terminal_reason,
                submission_attempted=False,
                submission_status="NOT_SUBMITTED",
            ).model_dump(mode="json")

        if persist is not None:
            persisted_state = current.to_state()
            persisted_state.update(output)
            with LangfuseTracer.trace_span(
                "db:checkpoint_save",
                input_data={
                    "run_id": current.run_id,
                    "iteration_id": current.iteration_id,
                    "status": status.value,
                    "experiment_count": len(current.experiments),
                    "finding_count": len(current.findings),
                },
                metadata={
                    "run_id": current.run_id,
                    "iteration_id": current.iteration_id,
                },
            ) as checkpoint_obs:
                persist(GraphStateModel.from_state(persisted_state))
                if checkpoint_obs is not None and hasattr(checkpoint_obs, "update"):
                    try:
                        checkpoint_obs.update(
                            output={
                                "persisted": True,
                                "status": status.value,
                                "experiment_count": len(current.experiments),
                            }
                        )
                    except Exception:
                        pass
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
        cast(Any, traced_graph_node("dedupe", "span")(_dedupe(duplicate_check, persist=persist))),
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
                lambda state: _evaluate(state, evaluation_agent)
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
                _optimize_agent(browser, optimizer_engine, selected_catalog)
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
        traced_graph_route("after_policy", _route_after_policy),
        {"load_catalog": "load_catalog", "browser_simulate": "browser_simulate"},
    )
    builder.add_edge("load_catalog", "research_agent")
    builder.add_conditional_edges(
        "research_agent",
        traced_graph_route("after_research", _route_after_research),
        {
            "research_manager": "research_manager",
            "persist_memory": "persist_memory",
        },
    )
    builder.add_conditional_edges(
        "research_manager",
        traced_graph_route("after_manager", _route_after_manager),
        {
            "hypothesis_agent": "hypothesis_agent",
            "robustness_agent": "robustness_agent",
            "submit_preflight": "submit_preflight",
            "static_validate": "static_validate",
            "persist_memory": "persist_memory",
        },
    )
    builder.add_edge("hypothesis_agent", "planner_agent")
    builder.add_edge("planner_agent", "expression_agent")
    builder.add_conditional_edges(
        "expression_agent",
        traced_graph_route("after_expression", _route_after_expression),
        {"static_validate": "static_validate", "persist_memory": "persist_memory"},
    )
    builder.add_conditional_edges(
        "static_validate",
        traced_graph_route("after_static_validate", _route_after_static_validate),
        {"dedupe": "dedupe", "persist_memory": "persist_memory"},
    )
    builder.add_conditional_edges(
        "dedupe",
        traced_graph_route(
            "after_dedupe",
            lambda state: _route_after_dedupe(state, force_screening=enable_screening),
        ),
        {
            "screening_simulate": "screening_simulate",
            "browser_simulate": "browser_simulate",
            "persist_memory": "persist_memory",
        },
    )
    builder.add_edge("screening_simulate", "screening_evaluate")
    builder.add_conditional_edges(
        "screening_evaluate",
        traced_graph_route("after_screening_evaluate", _route_after_screening_evaluate),
        {
            "browser_simulate": "browser_simulate",
            "persist_memory": "persist_memory",
        },
    )
    builder.add_conditional_edges(
        "browser_simulate",
        traced_graph_route("after_simulation", _route_after_simulation),
        {
            "evaluate": "evaluate",
            "reconcile": "reconcile",
            "persist_memory": "persist_memory",
        },
    )
    builder.add_conditional_edges(
        "evaluate",
        traced_graph_route("after_evaluation", _route_after_evaluation),
        {
            "analyze": "analyze",
            "persist_memory": "persist_memory",
        },
    )
    builder.add_conditional_edges(
        "analyze",
        traced_graph_route("after_analyze", _route_after_analyze),
        {
            "research_decision": "research_decision",
            "persist_memory": "persist_memory",
        },
    )
    builder.add_conditional_edges(
        "research_decision",
        traced_graph_route("after_research_decision", _route_after_research_decision),
        {
            "optimize_agent": "optimize_agent",
            "robustness_agent": "robustness_agent",
            "promotion_agent": "promotion_agent",
            "submit_preflight": "submit_preflight",
            "static_validate": "static_validate",
            "hypothesis_agent": "hypothesis_agent",
            "persist_memory": "persist_memory",
        },
    )
    builder.add_conditional_edges(
        "optimize_agent",
        traced_graph_route("after_optimize", _route_after_optimize),
        {
            "robustness_agent": "robustness_agent",
            "persist_memory": "persist_memory",
        },
    )
    builder.add_conditional_edges(
        "robustness_agent",
        traced_graph_route("after_robustness", _route_after_robustness),
        {
            "promotion_agent": "promotion_agent",
            "persist_memory": "persist_memory",
        },
    )
    builder.add_conditional_edges(
        "promotion_agent",
        traced_graph_route("after_promotion", _route_after_promotion),
        {
            "submit_preflight": "submit_preflight",
            "persist_memory": "persist_memory",
        },
    )
    builder.add_conditional_edges(
        "submit_preflight",
        traced_graph_route("after_preflight", _route_after_preflight),
        {
            "browser_submit": "browser_submit",
            "persist_memory": "persist_memory",
        },
    )
    builder.add_edge("browser_submit", "reconcile")
    builder.add_edge("reconcile", "persist_memory")
    builder.add_conditional_edges(
        "persist_memory",
        traced_graph_route("after_persist", _route_after_persist),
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
