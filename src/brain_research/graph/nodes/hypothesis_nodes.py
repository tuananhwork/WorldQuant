"""Hypothesis generation and contract alignment nodes for autonomous research graph."""

from __future__ import annotations

import hashlib
import os
import re
from typing import Any

from brain_research.application.hypothesis_planning import (
    build_evidence_dossier,
    normalize_hypothesis_formulation,
    sanitize_english_context,
)
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.config import Settings
from brain_research.domain.manager import (
    ResearchAction,
)
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    ExperimentDecision,
    ExperimentPlan,
    HypothesisFormulation,
    ResearchDecision,
    ResearchHypothesisBatch,
)
from brain_research.domain.models_core import RunStatus
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    HypothesisStatus,
    ResearchFinding,
    ResearchGoal,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.graph.nodes.common import (
    _research_memory_from_payload,
    _target_scope,
    _with_event,
    logger,
)
from brain_research.graph.nodes.hypothesis_contract import (
    _align_hypothesis_to_allocation,
    _allocation_contract_targets,
    _clean_boundary_truncate,
    _extract_available_catalog_categories,
    _hypothesis_statement_consistent,
    _materialize_allocation_contract,
    _retain_supported_target_categories,
    _scope_hypothesis_to_run,
    _strip_backtest_numeric_anchors,
    _supply_reflection_next_actions,
    _sync_allocation_contract_with_hypothesis,
)
from brain_research.graph.nodes.hypothesis_contract_mismatches import (
    _allocation_contract_mismatches,
)
from brain_research.graph.nodes.hypothesis_formulation import (
    _CATALOG_INTENT_FALLBACKS,
    _INTENT_GENERALIZATIONS,
    _build_hypothesis_from_formulation,
    _catalog_backed_intents,
    _fallback_intents_for_packet,
    _fallback_packet_claim,
    _reconcile_formulation_intents,
    _sanitize_fallback_hypothesis_statement,
)
from brain_research.graph.nodes.hypothesis_nodes_continuation import (
    _HypothesisStageContinuation,
)
from brain_research.graph.nodes.hypothesis_nodes_support import (
    _enforce_hypothesis_intent_feasibility,
    _ensure_horizon_change_reason,
)
from brain_research.graph.state import (
    GraphState,
    GraphStateModel,
)
from brain_research.llm_contracts.hypothesis import (
    HypothesisBatchTask,
    HypothesisInput,
)

__all__ = [
    "_CATALOG_INTENT_FALLBACKS",
    "_INTENT_GENERALIZATIONS",
    "_align_hypothesis_to_allocation",
    "_allocation_contract_mismatches",
    "_allocation_contract_targets",
    "_build_hypothesis_from_formulation",
    "_catalog_backed_intents",
    "_clean_boundary_truncate",
    "_enforce_hypothesis_intent_feasibility",
    "_extract_available_catalog_categories",
    "_ensure_horizon_change_reason",
    "_fallback_intents_for_packet",
    "_fallback_packet_claim",
    "_handle_hypothesis_queue_fallback",
    "_hypothesis_agent",
    "_hypothesis_statement_consistent",
    "_materialize_allocation_contract",
    "_reconcile_formulation_intents",
    "_retain_supported_target_categories",
    "_sanitize_fallback_hypothesis_statement",
    "_scope_hypothesis_to_run",
    "_strip_backtest_numeric_anchors",
    "_supply_reflection_next_actions",
    "_sync_allocation_contract_with_hypothesis",
]


class _HypothesisStage(_HypothesisStageContinuation):
    """Phase state for one _hypothesis_agent pass (method-object form of the former function)."""

    def run(self, state: GraphState) -> GraphState:
        self.state = state
        self.current = GraphStateModel.from_state(self.state)
        self.llm_formulation_succeeded = False
        if self.current.research_packet is None:
            self.output = _with_event(
                self.current,
                "hypothesis_agent",
                "HYPOTHESIS_BLOCKED",
                reason="NO_PACKET",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            return self.output

        self.current_packet: ResearchPacket = self.current.research_packet
        self.extra_hypotheses_to_enqueue: list[dict[str, Any]] = []

        early = self._consume_hypothesis_queue()
        if early is not None:
            return early

        self._init_hypothesis_context()
        self._resolve_scope_and_allocation()

        self._load_memory_findings()

        self._prepare_llm_client()

        self._formulate_hypothesis()

        self._scope_hypothesis_and_packet()

        self._build_canonical_card()

        return self._emit_accepted_output()

    def _init_hypothesis_context(self) -> None:
        """Initialise lineage ids and LLM metadata for hypothesis formulation."""
        if isinstance(self.current.research_memory, ResearchMemory):
            self.memory_payload = self.current.research_memory.model_dump(mode="json")
        elif isinstance(self.current.research_memory, dict):
            self.memory_payload = dict(self.current.research_memory)
        else:
            self.memory_payload = {}
        self.hypothesis_lineage_id = (
            getattr(self.current_packet, "lineage_id", None)
            or getattr(self.current_packet, "hypothesis_id", None)
            or f"{self.current.run_id}:{self.current.iteration_id}:hypothesis"
        )
        self.hypothesis_context_hash = getattr(
            self.current_packet, "context_snapshot_hash", None
        )
        if not self.hypothesis_context_hash:
            self.hypothesis_context_hash = hashlib.sha256(
                self.current_packet.model_dump_json().encode("utf-8")
            ).hexdigest()
        self.hypothesis_llm_metadata = {
            "run_id": self.current.run_id,
            "iteration_id": self.current.iteration_id,
            "hypothesis_id": getattr(self.current_packet, "hypothesis_id", None),
            "lineage_id": self.hypothesis_lineage_id,
            "context_snapshot_hash": self.hypothesis_context_hash,
            "source_uris": list(
                getattr(self.current_packet, "source_manifest", []) or []
            )[:10],
        }

    def _resolve_scope_and_allocation(self) -> None:
        """Resolve universe/region, catalog categories and the research allocation contract. [A hypothesis is ACTIVE only when the incoming research packet already carries an explicit, complete falsifiable contract.  Downstream pivot scaffolding may populate packet fields for exploration, but must not upgrade an incomplete source contract to ACTIVE.]"""
        self.packet_contract_complete = self.current_packet.has_falsifiable_contract
        self.target_univ, self.target_reg = _target_scope(self.current)
        self.valid_catalog_categories = _extract_available_catalog_categories(
            self.current.catalog,
            packet_categories=list(
                getattr(self.current_packet, "target_categories", []) or []
            ),
        )
        self.prompt_target_univ = sanitize_english_context(
            self.target_univ, fallback="UNSPECIFIED_UNIVERSE"
        )
        self.prompt_target_reg = sanitize_english_context(
            self.target_reg, fallback="UNSPECIFIED_REGION"
        )
        self.prompt_catalog_categories = [
            sanitize_english_context(category)
            for category in self.valid_catalog_categories
            if sanitize_english_context(category)
        ]
        self.allocation = self.current.research_allocation
        self.decision_str = str(
            getattr(
                self.current.research_decision, "value", self.current.research_decision
            )
            or ""
        )
        self.is_fresh_hyp_allocation = (
            self.decision_str in {"NEW_HYPOTHESIS", "PIVOT"}
            or (
                self.allocation is not None
                and getattr(self.allocation, "action", None)
                == ResearchAction.EXPLORE_NEW_HYPOTHESIS
            )
            or not self.current.allocation_contract
        )
        self.allocation_contract = (
            _materialize_allocation_contract(self.allocation, self.current.catalog)
            if self.is_fresh_hyp_allocation and self.allocation is not None
            else (
                self.current.allocation_contract
                or (
                    _materialize_allocation_contract(
                        self.allocation, self.current.catalog
                    )
                    if self.allocation is not None
                    else {}
                )
            )
        )
        self.contract_objective = (
            self.allocation_contract.get("objective")
            if isinstance(self.allocation_contract, dict)
            else None
        )
        self.allocation_objective = sanitize_english_context(
            self.contract_objective or getattr(self.allocation, "objective", None),
            fallback="UNSPECIFIED_OBJECTIVE",
        )
        self.evaluation_policy = self.current.evaluation_policy
        self.policy_context = (
            f"Active evaluation policy: version={self.evaluation_policy.version}, "
            f"min_sharpe={self.evaluation_policy.min_sharpe}, "
            f"min_fitness={self.evaluation_policy.min_fitness}, "
            f"max_turnover={self.evaluation_policy.max_turnover}."
        )
        self.allocation_context = (
            f"Research allocation objective: {self.allocation_objective}\n"
            f"Required opportunity categories: {', '.join(str(value) for value in self.allocation_contract.get('target_categories', []))}\n"
            f"Required opportunity keywords: {', '.join(str(value) for value in self.allocation_contract.get('target_keywords', []))}\n"
        )
        self.topic_context_str = str(
            self.current.research_topic or self.allocation_objective or ""
        )

    def _load_memory_findings(self) -> None:
        """Load topic-scaffolded findings from research memory into prompt context."""
        self.mem_domain: ResearchMemory | None = None
        if isinstance(self.current.research_memory, ResearchMemory):
            self.mem_domain = self.current.research_memory
        elif isinstance(self.memory_payload, dict) and self.memory_payload:
            self.mem_domain = _research_memory_from_payload(self.memory_payload)
        elif (
            isinstance(self.current.research_memory, dict)
            and self.current.research_memory
        ):
            self.mem_domain = _research_memory_from_payload(
                self.current.research_memory
            )

        if self.mem_domain is None:
            self.mem_domain = ResearchMemory()

        self.existing_f_ids = {f.finding_id for f in self.mem_domain.findings}
        for self.extra_finding in (
            getattr(self.current_packet, "findings", []) or self.current.findings or []
        ):
            try:
                if isinstance(self.extra_finding, dict):
                    self.f_obj = ResearchFinding.model_validate(self.extra_finding)
                elif isinstance(self.extra_finding, ResearchFinding):
                    self.f_obj = self.extra_finding
                else:
                    continue
                if self.f_obj.finding_id not in self.existing_f_ids:
                    self.existing_f_ids.add(self.f_obj.finding_id)
                    self.mem_domain.findings.append(self.f_obj)
            except Exception:
                logger.debug(
                    "Suppressed exception in _hypothesis_agent()", exc_info=True
                )
                pass

        self.positive_seeds, self.falsified_mechanisms = (
            self.mem_domain.get_topic_scaffolded_findings(
                category=self.topic_context_str,
                deduplicate_by_hypothesis=True,
            )
        )

        self.findings_sections: list[str] = []
        if self.positive_seeds:
            self.rendered_pos: list[str] = []
            for f in self.positive_seeds[:3]:
                self.c_text = f.conclusion if hasattr(f, "conclusion") else str(f)
                self.h_id = f.hypothesis_id if hasattr(f, "hypothesis_id") else ""
                self.rendered_pos.append(
                    f"  * [PROVEN SEED - {self.h_id}]: {self.c_text.strip()}"
                )
            self.findings_sections.append(
                "PROVEN PROMISING DIRECTIONS (Positive Seeds to Exploit & Mutate):\n"
                + "\n".join(self.rendered_pos)
            )

        if self.falsified_mechanisms:
            self.rendered_neg: list[str] = []
            for f in self.falsified_mechanisms[:5]:
                self.c_text = f.conclusion if hasattr(f, "conclusion") else str(f)
                self.h_id = f.hypothesis_id if hasattr(f, "hypothesis_id") else ""
                self.reasons = (
                    f.failure_patterns if hasattr(f, "failure_patterns") else []
                )
                self.fail_str = (
                    f" [Failures: {', '.join(self.reasons)}]" if self.reasons else ""
                )
                self.rendered_neg.append(
                    f"  * [FALSIFIED - {self.h_id}{self.fail_str}]: {self.c_text.strip()}"
                )
            self.findings_sections.append(
                "FALSIFIED MECHANISMS (Negative Falsifications to Strictly Avoid):\n"
                + "\n".join(self.rendered_neg)
            )

        self.findings_detail = (
            ("\n\n".join(self.findings_sections) + "\n")
            if self.findings_sections
            else "No prior findings recorded for this research direction yet.\n"
        )

        self.historical_memory_context = (
            "RESEARCH MEMORY PRIOR FINDINGS:\n"
            f"- Positive seeds: {len(self.positive_seeds)}, falsified mechanisms: {len(self.falsified_mechanisms)}\n"
            f"{self.findings_detail}\n"
            "MANDATE: Exploit proven economic principles from positive seeds while avoiding repeating any falsified mechanisms.\n"
        )

    def _prepare_llm_client(self) -> None:
        """Resolve the LLM client and allocation/category mismatch signals."""
        self.goal = self.current.research_goal or ResearchGoal(
            goal_id=f"goal-{self.current.run_id}",
            description=f"Autonomous research for '{self.current.research_topic}'",
            target_universe=self.target_univ,
            target_region=self.target_reg,
        )

        self.client = self.llm_client
        if (
            self.client is None
            and self.current.adapter_mode != "fixture"
            and os.environ.get("VECTOR_STORE_PATH") != ":memory:"
        ):
            try:
                self.settings = Settings()
                if self.settings.llm_base_url or self.settings.llm_api_key:
                    self.client = OpenAICompatibleClient(self.settings)
            except Exception as exc:
                logger.debug(
                    "Could not initialize default LLM client for hypothesis formulation: %s",
                    exc,
                )
                self.client = None

        self.allocation_categories = [
            re.sub(r"[^a-z0-9]+", "_", str(category).lower()).strip("_")
            for category in (
                self.allocation_contract.get("target_categories", []) or []
            )
            if str(category).strip()
        ]
        self.current_categories = [
            re.sub(r"[^a-z0-9]+", "_", str(category).lower()).strip("_")
            for category in (
                getattr(self.current.current_hypothesis, "target_categories", []) or []
            )
            if str(category).strip()
        ]
        self.allocation_mismatch = bool(
            self.allocation_categories
            and self.current_categories
            and not (set(self.current_categories) & set(self.allocation_categories))
        )

    def _formulate_hypothesis(self) -> None:
        """Formulate the next hypothesis via pivot or continuation. [If previous hypothesis was abandoned/rejected or new hypothesis requested]"""
        self.is_pivot = (
            self.current.research_decision
            in {
                ExperimentDecision.NEW_HYPOTHESIS,
                getattr(ExperimentDecision, "PIVOT", "PIVOT"),
                getattr(ResearchDecision, "PIVOT", "PIVOT"),
                "PIVOT",
                "NEW_HYPOTHESIS",
            }
            or (
                self.current.current_hypothesis is not None
                and self.current.current_hypothesis.status
                in {
                    HypothesisStatus.REJECTED,
                    HypothesisStatus.ABANDONED,
                }
            )
            or self.allocation_mismatch
        )
        if self.is_pivot:
            self._formulate_pivot()
        else:
            self._formulate_continuation()

    def _scope_hypothesis_and_packet(self) -> None:
        """Scope the hypothesis to the run and rebuild the research packet. [Rebind once more at the branch boundary. This covers model-generated, proposed, and fallback hypotheses alike, including NEW_HYPOTHESIS loops.]"""
        if self.allocation_contract:
            self.hyp = _align_hypothesis_to_allocation(
                self.hyp,
                catalog=self.current.catalog,
                allocation=self.allocation_contract,
            )
            self.updated_packet = self.updated_packet.model_copy(
                update={
                    "target_categories": list(self.hyp.target_categories)[:16],
                    "target_field_keywords": list(self.hyp.target_field_keywords)[:32],
                    "target_intents": list(self.hyp.target_intents)[:8],
                }
            )

        self.hyp = _scope_hypothesis_to_run(
            self.hyp,
            run_id=self.current.run_id,
            iteration_id=self.current.iteration_id,
            packet_id=self.current_packet.packet_id,
        )

        # The packet is the durable evidence envelope for the active hypothesis.
        # Keep its identity synchronized after fallback/opportunity pivots so the
        # card parity gate cannot compare a new hypothesis with the prior packet.
        self.updated_packet = self.updated_packet.model_copy(
            update={
                "hypothesis_id": self.hyp.hypothesis_id,
                "lineage_id": self.hyp.lineage_id or self.hyp.hypothesis_id,
                "context_snapshot_hash": (
                    self.hyp.context_snapshot_hash
                    or self.updated_packet.context_snapshot_hash
                    or self.hypothesis_context_hash
                ),
                "supporting_claim_ids": (
                    list(self.hyp.supporting_claim_ids)
                    if self.hyp.supporting_claim_ids
                    else list(self.updated_packet.supporting_claim_ids)
                ),
                "target_intents": (
                    list(self.hyp.target_intents)
                    if self.hyp.target_intents
                    else list(self.updated_packet.target_intents)
                ),
                "target_categories": list(self.hyp.target_categories)[:16],
                "target_field_keywords": list(self.hyp.target_field_keywords)[:32],
            }
        )

        if (
            not self.packet_contract_complete
            or not self.current_packet.sufficient_for_promotion
        ):
            self.hyp = self.hyp.model_copy(
                update={"status": HypothesisStatus.EXPLORATION_ONLY}
            )

        # A run-scoped hypothesis/card is a new immutable contract. Do not let a
        # legacy card hash from a prior hypothesis make the freshly built card
        # appear divergent during parity validation.
        self.updated_packet = self.updated_packet.model_copy(update={"card_hash": None})
        self.hyp = self.hyp.model_copy(update={"card_hash": None})

        self.existing_hyps = [
            *[
                h
                for h in self.current.hypotheses
                if h.hypothesis_id != self.hyp.hypothesis_id
            ],
            self.hyp,
        ]

    def _formulate_pivot(self) -> None:
        """Formulate a pivot hypothesis (LLM first, packet-derived fallback)"""
        self.next_hyp = None
        if self.client is not None and hasattr(self.client, "complete_json"):
            # Prior falsified hypothesis details
            self._build_pivot_context()

            self._build_pivot_prompts()
            self._call_pivot_llm()

        if self.next_hyp is None:
            # Look for proposed hypothesis in current.hypotheses or hypothesis_queue
            self._dequeue_or_prepare_fallback()

            self._build_fallback_pivot_hypothesis()
            self._adopt_pivot_hypothesis()
        else:
            self.hyp = self.next_hyp

    def _call_pivot_llm(self) -> None:
        """Call the LLM for a pivot hypothesis and enqueue extra formulations."""
        assert self.client is not None
        self.pivot_formulation: HypothesisFormulation | None = None
        try:
            self.raw_pivot = HypothesisBatchTask().execute_with_fallback(
                self.client,
                HypothesisInput(
                    target_universe=self.prompt_target_univ,
                    target_region=self.prompt_target_reg,
                    target_holding_horizon_days=getattr(
                        self.current_packet, "holding_horizon_days", 20
                    )
                    or 20,
                    custom_system_prompt=self.system_prompt,
                    custom_user_prompt=self.user_prompt,
                    is_pivot=True,
                ),
                metadata=self.hypothesis_llm_metadata,
            )
        except Exception as exc:
            logger.warning("LLM hypothesis pivot formulation failed: %s", exc)
            self.raw_pivot = None

        self.extra_formulations: list[HypothesisFormulation] = []
        if (
            isinstance(self.raw_pivot, ResearchHypothesisBatch)
            and self.raw_pivot.hypotheses
        ):
            self.pivot_formulation = self.raw_pivot.hypotheses[0]
            self.extra_formulations = self.raw_pivot.hypotheses[1:]
        elif isinstance(self.raw_pivot, HypothesisFormulation):
            self.pivot_formulation = self.raw_pivot

        if self.pivot_formulation is not None:
            try:
                self.pivot_formulation = _ensure_horizon_change_reason(
                    self.pivot_formulation, self.current_packet
                )
                self.pivot_formulation = normalize_hypothesis_formulation(
                    self.pivot_formulation,
                    build_evidence_dossier(self.current_packet),
                    target_universe=self.prompt_target_univ,
                )
                self.pivot_formulation = _reconcile_formulation_intents(
                    self.pivot_formulation, self.current.catalog
                )
            except ValueError as exc:
                logger.warning("LLM hypothesis pivot proposal rejected: %s", exc)
                self.pivot_formulation = None

        self._adopt_pivot_formulations()

    def _dequeue_or_prepare_fallback(self) -> None:
        """Pop a queued hypothesis or prepare packet targets for the fallback."""
        if self.current.hypothesis_queue:
            self.queue_item = self.current.hypothesis_queue[0]
            self.extra_hypotheses_to_enqueue = list(self.current.hypothesis_queue[1:])
            try:
                if isinstance(self.queue_item, dict):
                    self.next_hyp = ResearchHypothesis.model_validate(self.queue_item)
                elif isinstance(self.queue_item, ResearchHypothesis):
                    self.next_hyp = self.queue_item
            except Exception:
                self.next_hyp = None
        if self.next_hyp is None:
            self.next_hyp = next(
                (
                    h
                    for h in self.current.hypotheses
                    if h.status == HypothesisStatus.PROPOSED
                ),
                None,
            )

        self.target_cats_source = list(
            getattr(self.current_packet, "target_categories", []) or []
        )
        self.target_kws_source = list(
            getattr(self.current_packet, "target_field_keywords", []) or []
        )
        self.target_descs_source = list(
            getattr(self.current_packet, "target_data_descriptions", []) or []
        )

    def _adopt_pivot_formulations(self) -> None:
        """Second half of _call_pivot_llm."""
        for self.extra_f in self.extra_formulations:
            try:
                self.extra_f = _ensure_horizon_change_reason(
                    self.extra_f, self.current_packet
                )
                self.norm_extra = normalize_hypothesis_formulation(
                    self.extra_f,
                    build_evidence_dossier(self.current_packet),
                    target_universe=self.prompt_target_univ,
                )
                self.norm_extra = _reconcile_formulation_intents(
                    self.norm_extra, self.current.catalog
                )
                self.extra_h, self._ = _build_hypothesis_from_formulation(
                    self.norm_extra,
                    goal_id=self.goal.goal_id,
                    packet=self.current_packet,
                    tags=["llm_formulated_hypothesis"],
                    policy=self.current.evaluation_policy or self.current.policy,
                    valid_categories=self.valid_catalog_categories,
                    allow_active=self.current_packet.sufficient_for_promotion,
                )
                self.extra_hypotheses_to_enqueue.append(
                    self.extra_h.model_dump(mode="json")
                )
            except Exception as exc:
                logger.warning("Failed to process extra LLM formulation: %s", exc)

        if self.pivot_formulation is not None:
            self.next_hyp, self.updated_packet = _build_hypothesis_from_formulation(
                self.pivot_formulation,
                goal_id=self.goal.goal_id,
                packet=self.current_packet,
                tags=[
                    "llm_formulated_hypothesis",
                    *(
                        ["llm_pivoted_hypothesis"]
                        if self.is_pivot
                        else ["initial_hypothesis"]
                    ),
                    *(
                        ["autonomous_opportunity"]
                        if self.current.research_allocation
                        and self.current.research_allocation.action
                        == ResearchAction.EXPLORE_NEW_HYPOTHESIS
                        else []
                    ),
                ],
                policy=self.current.evaluation_policy or self.current.policy,
                valid_categories=self.valid_catalog_categories,
                allow_active=self.current_packet.sufficient_for_promotion,
            )
            self.llm_formulation_succeeded = True
            self.current_packet = self.updated_packet
            self.current = self.current.model_copy(
                update={"research_packet": self.updated_packet}
            )


def _hypothesis_agent(
    state: GraphState,
    *,
    llm_client: Any | None = None,
) -> GraphState:
    return _HypothesisStage(llm_client).run(state)


def _fallback_experiment_plan(
    current: GraphStateModel,
    hypothesis: ResearchHypothesis,
    card: CanonicalHypothesisCard,
    allocation_contract: dict[str, Any],
) -> ExperimentPlan:
    """Plan for a hypothesis popped from the queue, reusing the current plan when present."""
    objective = f"Formulate and test alpha for hypothesis: {hypothesis.title or hypothesis.hypothesis_id}"
    plan_id = f"plan-fallback-{hypothesis.hypothesis_id[:12]}"
    plan_params = dict(
        current.experiment_plan.parameters or {} if current.experiment_plan else {}
    )
    plan_params.update(
        {
            "allocation_contract": dict(allocation_contract),
            "hypothesis_id": hypothesis.hypothesis_id,
            "card_hash": card.card_hash,
            "required_intents": list(card.required_intents),
        }
    )
    if current.experiment_plan is not None:
        return current.experiment_plan.model_copy(
            update={
                "plan_id": plan_id,
                "hypothesis_id": hypothesis.hypothesis_id,
                "objective": objective,
                "parameters": plan_params,
                "card_hash": card.card_hash,
                "required_intents": list(card.required_intents),
            }
        )
    return ExperimentPlan(
        plan_id=plan_id,
        hypothesis_id=hypothesis.hypothesis_id,
        objective=objective,
        parameters=plan_params,
        card_hash=card.card_hash,
        required_intents=list(card.required_intents),
        target_region=(current.simulation_settings or {}).get("region", "USA"),
        target_universe=(current.simulation_settings or {}).get("universe", "TOP200"),
        settings=current.simulation_settings or {},
    )


def _handle_hypothesis_queue_fallback(
    current: GraphStateModel,
    effective_mode: Any,
    blocked_status: HypothesisStatus = HypothesisStatus.CONTRACT_GATE_BLOCKED,
    event_type: str = "GENERATION_BLOCKED_HYPOTHESIS_POPPED_NEXT",
    reason: str = "NO_VALID_GENERATION_CANDIDATE",
    **extra_event_payload: Any,
) -> dict[str, Any] | None:
    if not current.hypothesis_queue:
        return None
    from brain_research.graph.nodes.planning_nodes import _pop_next_supported_hypothesis

    (
        popped_hyp,
        new_card,
        new_intent_map,
        new_packet,
        remaining_queue,
        updated_hyps_list,
    ) = _pop_next_supported_hypothesis(current, effective_mode, blocked_status)
    if popped_hyp is None or new_card is None:
        return None

    curr_hyp_id = (
        current.current_hypothesis.hypothesis_id if current.current_hypothesis else None
    )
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
        current.allocation_contract,
        popped_hyp,
        new_packet or current.research_packet,
        catalog=current.catalog,
    )
    eff_packet = new_packet or current.research_packet
    popped_prompt_fields = (
        list(
            dict.fromkeys(
                f
                for b in (new_intent_map.bindings or [])
                for f in (getattr(b, "selected_fields", []) or [])
                if f
            )
        )
        if new_intent_map is not None
        else []
    )
    new_plan = _fallback_experiment_plan(
        current, popped_hyp, new_card, updated_contract
    )
    pop_event.update(
        {
            "current_hypothesis": popped_hyp.model_dump(mode="json"),
            "hypothesis_card": new_card.model_dump(mode="json"),
            "field_intent_map": new_intent_map.model_dump(mode="json")
            if new_intent_map
            else None,
            "allocation_contract": updated_contract,
            "experiment_plan": new_plan.model_dump(mode="json"),
            "research_packet": (
                eff_packet.model_dump(mode="json") if eff_packet is not None else None
            ),
            "hypotheses": [h.model_dump(mode="json") for h in updated_hyps_list],
            "hypothesis_queue": remaining_queue,
            "excluded_field_names": [],
            "quarantined_fields": [],
            "reflection_directives": [],
            "diagnostic_culprits": [],
            "status": RunStatus.RUNNING.value,
            "research_decision": None,
            "candidate_batch": [],
            "candidate_queue": [],
            "candidate": None,
            "selected_prompt_fields": popped_prompt_fields,
            "data_cartography_contract": None,
            "cartography_context_hash": None,
        }
    )
    return dict(pop_event)
