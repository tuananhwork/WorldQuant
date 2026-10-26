"""Common helper functions, types, and tracing utilities for autonomous graph nodes."""

from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Callable
from typing import Any

from brain_research.application.pipeline_contracts import (
    ExpressionFeasibilityGate,
    FieldIntentMapper,
)
from brain_research.domain.alpha import (
    BrainCatalog,
    ExpressionCompiler,
    default_catalog,
    resolve_active_catalog,
)
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    AlphaCandidate,
    CanonicalHypothesisCard,
    ExternalOperationStatus,
    FieldIntentMap,
    IntentMapStatus,
    PipelineV2Mode,
    ResearchPacket,
)
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
from brain_research.domain.transformations import (
    is_noop_simulation_request,
)
from brain_research.graph.state import (
    GraphState,
    GraphStateModel,
    pipeline_mode_for_run,
)
from brain_research.graph.workflow import (
    _with_event as _workflow_with_event,
)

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
            contract.get("allocation_id") or getattr(allocation, "allocation_id", None)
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
        "candidate_id": state.candidate.candidate_id
        if state.candidate is not None
        else None,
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
        new_formula_patterns.append(
            "TOXIC_DENOMINATORS: " + ", ".join(sorted(toxic_denoms))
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


def _resolve_contract_intent_map(
    current: GraphStateModel,
    card: CanonicalHypothesisCard,
    catalog: Any,
    effective_mode: PipelineV2Mode,
    active_intent_map: FieldIntentMap | None,
) -> FieldIntentMap | None:
    """Resolve the intent map: explicit, then state, then a fresh mapping."""
    # Prioritize active_intent_map if provided directly; otherwise fallback to current context
    intent_map = active_intent_map
    if intent_map is None and current.field_intent_map is not None:
        if isinstance(current.field_intent_map, FieldIntentMap):
            intent_map = current.field_intent_map
        elif isinstance(current.field_intent_map, dict):
            try:
                intent_map = FieldIntentMap.model_validate(current.field_intent_map)
            except Exception:
                intent_map = None

    if intent_map is None:
        intent_map = FieldIntentMapper(catalog, mode=effective_mode.value).map(
            card,
            excluded_field_names=current.excluded_field_names,
        )

    # [GUARD:CARTOGRAPHY_PRIMACY] Parity check: preserve SUPPORTED status when
    # multiple fields are selected for prompting or cartographer resolved authoritative fields.
    if (
        intent_map is not None
        and intent_map.status != IntentMapStatus.SUPPORTED
        and (
            (
                current.selected_prompt_fields
                and len(current.selected_prompt_fields) >= 2
            )
            or active_intent_map is not None
        )
    ):
        intent_map = intent_map.model_copy(update={"status": IntentMapStatus.SUPPORTED})
    return intent_map


def _gate_admits_candidate(
    current: GraphStateModel, gate: Any, is_mutation_variant: bool
) -> bool:
    """Relaxed admission (ADR-162 / ADR-182) for partially covered or mutated variants."""
    # Relaxed intent coverage check (ADR-162 / ADR-182): allow simulation if simulation_allowed is True
    # OR if the only blocking reason is partial intent coverage with at least one covered intent.
    gate_admitted = (
        gate.passed
        or bool(getattr(gate, "simulation_allowed", False))
        or (
            gate.blocking_gate == "REQUIRED_INTENT_COVERAGE"
            and bool(getattr(gate, "coverage", None))
            and bool(getattr(gate.coverage, "covered_intents", []))
        )
    )
    if not gate_admitted and is_mutation_variant and current.candidate is not None:
        # Optimization/mutation variant inherits semantic clearance if all fields exist in catalog
        cat = resolve_active_catalog(current.catalog)
        used_f = gate.coverage.used_fields if gate.coverage else []
        has_invalid_fields = any(
            f not in cat.field_map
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
            }
        )
        if not has_invalid_fields and gate.blocking_gate in {
            "REQUIRED_INTENT_COVERAGE",
            "FIELD_COVERAGE",
            None,
        }:
            gate_admitted = True
    return gate_admitted


def _merged_field_intents(
    current: GraphStateModel,
    candidate: AlphaCandidate,
    card: CanonicalHypothesisCard,
    gate: Any,
) -> list[str]:
    """Union of candidate, current candidate, card, hypothesis and covered intents."""
    return list(
        dict.fromkeys(
            (candidate.field_intents or [])
            + (
                current.candidate.field_intents
                if current.candidate and current.candidate.field_intents
                else []
            )
            + (
                card.required_intents
                if card and getattr(card, "required_intents", None)
                else []
            )
            + (
                current.current_hypothesis.target_intents
                if current.current_hypothesis
                and getattr(current.current_hypothesis, "target_intents", None)
                else []
            )
            + (
                gate.coverage.covered_intents
                if gate
                and gate.coverage
                and getattr(gate.coverage, "covered_intents", None)
                else []
            )
        )
    )


def _bind_candidate_to_current_contract(
    current: GraphStateModel,
    candidate: AlphaCandidate,
    active_intent_map: FieldIntentMap | None = None,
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
                "plan_id": current.experiment_plan.plan_id
                if current.experiment_plan
                else candidate.plan_id,
                "lineage": candidate_lineage,
            }
        )

    effective_mode = pipeline_mode_for_run(current.run_id, current.pipeline_v2_mode)
    catalog = resolve_active_catalog(current.catalog)

    intent_map = _resolve_contract_intent_map(
        current, card, catalog, effective_mode, active_intent_map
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
    is_mutation_variant = bool(
        any(
            isinstance(tok, str)
            and (tok.startswith("opt-s") or tok.startswith("refine") or tok == "mutate")
            for tok in (candidate.lineage or [])
        )
        or (
            current.candidate is not None
            and current.candidate.card_hash == card.card_hash
            and candidate.candidate_id.startswith(current.candidate.candidate_id)
        )
    )
    gate_admitted = _gate_admits_candidate(current, gate, is_mutation_variant)

    if (
        effective_mode in {PipelineV2Mode.CANARY, PipelineV2Mode.ENFORCED}
        and not gate_admitted
    ):
        return None
    return candidate.model_copy(
        update={
            "hypothesis_id": card.hypothesis_id,
            "plan_id": current.experiment_plan.plan_id
            if current.experiment_plan
            else candidate.plan_id,
            "card_hash": card.card_hash,
            "semantic_signature": gate.semantic_signature,
            "field_intents": _merged_field_intents(current, candidate, card, gate),
            "lineage": candidate_lineage,
        }
    )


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


def _extract_metric_number(
    mapping: dict[str, Any] | None, *keys: str, default: float | None = None
) -> float | None:
    if not mapping:
        return default
    for k in keys:
        if k in mapping and mapping[k] is not None:
            try:
                return float(mapping[k])
            except TypeError, ValueError:
                pass
    return default


def _alpha_inversion_is_warranted(current: GraphStateModel) -> bool:
    """Predicate checking if automated alpha inversion is warranted.

    Criteria:
    1. evaluation is present and passed is False.
    2. simulation is present and status is SUCCEEDED.
    3. candidate is present and lineage does not already contain 'automated_inversion' or 'inverted_variant'.
    4. Deep negative Sharpe (sharpe <= the configured inversion ceiling).
    5. Broad coverage: longCount >= 300 and shortCount >= 300.
    6. Safe turnover: 0.0 < turnover <= policy max_turnover.
    """
    evaluation = current.evaluation
    simulation = current.simulation
    candidate = current.candidate
    if evaluation is None or evaluation.passed:
        return False
    if simulation is None or candidate is None:
        return False
    sim_status = simulation.status
    if sim_status is not ExternalOperationStatus.SUCCEEDED and str(
        getattr(sim_status, "value", sim_status)
    ).upper() not in ("SUCCEEDED", "SUCCESS"):
        return False

    lineage = getattr(candidate, "lineage", []) or []
    if any(tag in lineage for tag in ("automated_inversion", "inverted_variant")):
        return False

    metrics = simulation.metrics or {}
    sharpe_val = _extract_metric_number(
        metrics, "sharpe", "test_sharpe", "train_sharpe"
    )
    if sharpe_val is None and evaluation.scorecard:
        sharpe_val = _extract_metric_number(
            evaluation.scorecard, "sharpe", "test_sharpe", "train_sharpe"
        )

    limits = resolve_policy_thresholds(current.evaluation_policy)
    if sharpe_val is None or sharpe_val > limits.inversion_max_sharpe:
        return False

    long_val = _extract_metric_number(metrics, "longCount", "long_count")
    short_val = _extract_metric_number(metrics, "shortCount", "short_count")

    if long_val is None or short_val is None or long_val < 300 or short_val < 300:
        return False

    turnover_val = _extract_metric_number(metrics, "turnover")

    if turnover_val is None or not (0.0 < turnover_val <= limits.max_turnover):
        return False

    return True


_KNOWN_NON_DATA_IDENTIFIERS: frozenset[str] = frozenset(
    {
        # Price, volume, fundamental basics & grouping identifiers
        "close",
        "open",
        "high",
        "low",
        "volume",
        "vwap",
        "returns",
        "cap",
        "sharesout",
        "subindustry",
        "industry",
        "sector",
        "exchange",
        "market",
        "country",
        "sub_universe",
        # Basic math and transformation operators
        "abs",
        "add",
        "subtract",
        "multiply",
        "divide",
        "log",
        "sign",
        "signed_power",
        "sqrt",
        "power",
        "max",
        "min",
        "densify",
        "pasteurize",
        "purify",
        "truncate",
        "winsorize",
        "quantile",
        "bucket",
        "trade_when",
        "scale",
        "normalize",
        "rank",
        "zscore",
        # Logical & comparison operators
        "if_else",
        "and",
        "or",
        "not",
        "equal",
        "not_equal",
        "greater",
        "less",
        "greater_equal",
        "less_equal",
        "true",
        "false",
        "nan",
        # Time-series operators
        "ts_rank",
        "ts_zscore",
        "ts_mean",
        "ts_std_dev",
        "ts_sum",
        "ts_decay_linear",
        "ts_decay_exp_window",
        "ts_delta",
        "ts_delay",
        "ts_min",
        "ts_max",
        "ts_median",
        "ts_quantile",
        "ts_backfill",
        "ts_regression",
        "ts_corr",
        "ts_cov",
        "ts_covariance",
        "ts_correlation",
        "ts_av_diff",
        "ts_product",
        "ts_skewness",
        "ts_kurtosis",
        "ts_moment",
        "ts_scale",
        "ts_arg_min",
        "ts_arg_max",
        # Group operators
        "group_neutralize",
        "group_rank",
        "group_zscore",
        "group_scale",
        "group_sum",
        "group_mean",
        "group_median",
        "group_std_dev",
        "group_backfill",
        "group_max",
        "group_min",
        "group_count",
    }
)


def is_quarantine_trigger_failure(
    reasons: list[str] | None,
    failed_checks: list[str] | None = None,
    *,
    pnl: float | None = None,
    sharpe: float | None = None,
) -> bool:
    """Check if rejection reasons or failed simulation checks trigger field quarantine."""
    all_items = [
        str(r).upper() for r in (list(reasons or []) + list(failed_checks or []))
    ]

    # Selective quarantine policy (ADR 65 / Spec 65):
    # If candidate is ELITE or PROMISING (PnL >= $500k or Sharpe >= 1.00),
    # do NOT trigger quarantine if the failures are technical concentration / sub-universe issues.
    cand_pnl = float(pnl or 0.0) if pnl is not None else 0.0
    cand_sharpe = float(sharpe or 0.0) if sharpe is not None else 0.0
    is_elite_or_promising = (cand_pnl >= 500000.0) or (cand_sharpe >= 1.00)

    if is_elite_or_promising:
        fatal_terms = (
            "ZERO_DIVISION",
            "DIV_BY_ZERO",
            "DIVISION_BY_ZERO",
            "DIVIDE_BY_ZERO",
            "NAN",
            "NAN_VALUES",
            "NAN_HANDLING",
            "MATH_ERROR",
        )
        has_fatal_math_error = any(
            term in item for item in all_items for term in fatal_terms
        )
        if not has_fatal_math_error:
            # Technical concentration / sub-universe issues only -> exempt from quarantine
            return False
        return True

    trigger_terms = (
        "CONCENTRATED_WEIGHT",
        "WEIGHT_CONCENTRATION",
        "ZERO_DIVISION",
        "DIV_BY_ZERO",
        "DIVISION_BY_ZERO",
        "DIVIDE_BY_ZERO",
        "NAN",
        "NAN_VALUES",
        "NAN_HANDLING",
        "MATH_ERROR",
    )
    return any(term in item for item in all_items for term in trigger_terms)


def extract_quarantine_culprits(
    expression: str | None = None,
    fault_culprit: str | None = None,
    reasons: list[str] | None = None,
    failed_checks: list[str] | None = None,
    catalog: BrainCatalog | None = None,
) -> list[str]:
    """Extract culprit dataset field names to quarantine upon concentration or sparsity failure."""
    culprits: list[str] = []
    catalog_non_data = set(_KNOWN_NON_DATA_IDENTIFIERS)
    if catalog is not None and hasattr(catalog, "operators"):
        for op in catalog.operators or []:
            if hasattr(op, "name") and op.name:
                catalog_non_data.add(str(op.name).strip().lower())

    # 1. Direct fault_culprit from diagnostic report
    if fault_culprit:
        clean_c = str(fault_culprit).strip()
        tokens = re.findall(r"\b[a-zA-Z_][a-zA-Z0-9_]*\b", clean_c)
        for t in tokens:
            if t.lower() not in catalog_non_data and not t.isdigit():
                if t not in culprits:
                    culprits.append(t)

    # 2. From candidate expression
    if expression:
        tokens = re.findall(r"\b[a-zA-Z_][a-zA-Z0-9_]*\b", expression)
        field_tokens = [
            t for t in tokens if t.lower() not in catalog_non_data and not t.isdigit()
        ]

        # Suspect fields: _derivative, _diff, _change, revision_rank, sparse
        suspects = [
            t
            for t in field_tokens
            if any(
                pat in t.lower()
                for pat in (
                    "_derivative",
                    "_diff",
                    "_change",
                    "revision_rank",
                    "sparse",
                )
            )
        ]
        if suspects:
            for s in suspects:
                if s not in culprits:
                    culprits.append(s)
        else:
            for f in field_tokens:
                if f not in culprits:
                    culprits.append(f)

    return culprits
