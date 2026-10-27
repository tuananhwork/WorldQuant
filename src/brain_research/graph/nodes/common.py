"""Common helper functions, types, and tracing utilities for autonomous graph nodes."""

from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Callable
from typing import Any

from brain_research.application.pipeline_intent_mapper import FieldIntentMapper
from brain_research.domain.alpha import (
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import ExternalOperationStatus
from brain_research.domain.models_research import (
    ResearchPacket,
)
from brain_research.domain.transformations import (
    is_noop_simulation_request,
)
from brain_research.graph.nodes.common_contract_binding import (
    _bind_candidate_to_current_contract,
    _graph_lineage_payload,
)
from brain_research.graph.state import (
    GraphState,
    GraphStateModel,
    pipeline_mode_for_run,
)
from brain_research.graph.workflow_events import _with_event as _workflow_with_event

logger = logging.getLogger(__name__)


ResearchProvider = Callable[[str], ResearchPacket]


PersistCallback = Callable[[GraphStateModel], None]


DuplicateCheck = Callable[..., bool]


def typed_node(
    func: Callable[[GraphStateModel], dict[str, Any] | GraphStateModel],
) -> Callable[[GraphState], GraphState]:
    """Decorator / wrapper bridging LangGraph TypedDict state and immutable GraphStateModel (ADR-210, codebase-design).

    Eliminates repetitive boilerplate across 22 nodes by automatically parsing
    GraphStateModel.from_state, invoking the typed handler, and merging back
    into GraphState while preserving invariants.
    """
    from typing import cast

    def wrapper(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        updates = func(current)
        if isinstance(updates, GraphStateModel):
            return updates.to_state()
        output = dict(state)
        if isinstance(updates, dict):
            output.update(updates)
        return cast(GraphState, output)

    return wrapper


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
    return list(
        dict.fromkeys(str(value).strip() for value in values if str(value).strip())
    )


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
        clean_root = re.split(
            r"-(?:jump|plan|opt|rob|cross|cr\d+|refine|smut|inv|mut)", base_id
        )[0][:12]
        clean_root = re.sub(r"[^a-zA-Z0-9_]", "", clean_root) or "cand"
    seed_str = f"{base_id}_{action}_{extra}"
    entropy_hash = hashlib.sha256(seed_str.encode("utf-8")).hexdigest()[:8]
    action_tag = action[:6]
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
        from brain_research.persistence.runtime import DomainStateRepository
        from brain_research.persistence.runtime_support import create_runtime_engine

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
        new_formula_patterns.append(
            "OPERATORS_IN_SELF_CORRELATED_ALPHAS: " + ", ".join(sorted(toxic_ops))
        )
    if toxic_denoms:
        new_formula_patterns.append(
            "DENOMINATORS_IN_SELF_CORRELATED_ALPHAS: " + ", ".join(sorted(toxic_denoms))
        )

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


def _field_intent_map_for_state(
    current: GraphStateModel,
) -> Any | None:
    """Rebuild the active intent map from the graph's exclusion snapshot."""

    if current.hypothesis_card is None:
        return None
    if current.data_cartography_contract is not None:
        return current.field_intent_map
    effective_mode = pipeline_mode_for_run(current.run_id, current.pipeline_v2_mode)
    return FieldIntentMapper(
        current.catalog or default_catalog(), mode=effective_mode.value
    ).map(
        current.hypothesis_card,
        excluded_field_names=current.excluded_field_names,
    )


def _is_processed_candidate(current: GraphStateModel) -> bool:
    """Whether the current candidate already has a simulation or evaluation record."""
    candidate = current.candidate
    if candidate is None:
        return False
    processed_statuses = {
        "EVALUATED",
        "SIMULATED",
        "DUPLICATE",
        "BLOCKED",
        "REJECTED_EARLY",
        "CONTRACT_GATE_BLOCKED",
    }
    cand_status = candidate.status
    cand_status_str = (
        cand_status.value if hasattr(cand_status, "value") else str(cand_status)
    )
    if cand_status_str in processed_statuses:
        return True
    if any(
        getattr(e.candidate, "candidate_id", None) == candidate.candidate_id
        for e in current.experiments
        if getattr(e, "candidate", None)
    ):
        return True
    return bool(
        current.evaluation
        and getattr(current.evaluation, "candidate_id", None) == candidate.candidate_id
    )


def _target_scope(current: GraphStateModel) -> tuple[str, str]:
    """Target universe and region from simulation settings, then the research goal."""
    settings = current.simulation_settings or {}
    goal = current.research_goal
    universe = (
        settings.get("universe")
        or (goal.target_universe if goal else "TOP3000")
        or "TOP3000"
    )
    region = settings.get("region") or (goal.target_region if goal else "USA") or "USA"
    return universe, region


def _candidate_is_noop_for_current_request(
    current: GraphStateModel,
    candidate: AlphaCandidate,
) -> bool:
    """Reject variants that sanitize to the already executed request."""
    if current.simulation is None or current.candidate is None:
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

    metrics = simulation.metrics
    pnl = float(metrics.get("pnl", 0.0) or 0.0)
    if pnl > 200000.0:
        return True

    # Do not spend another remote simulation on a candidate that still fails
    # the core policy metrics; rank is intended only to reshape a near-pass.
    policy = current.evaluation_policy
    if policy.min_sharpe is not None and (
        metrics.get("sharpe") is None or metrics["sharpe"] < policy.min_sharpe
    ):
        return False
    if policy.min_fitness is not None and (
        metrics.get("fitness") is None or metrics["fitness"] < policy.min_fitness
    ):
        return False
    return True
