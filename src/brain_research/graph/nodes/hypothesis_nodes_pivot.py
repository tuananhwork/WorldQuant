"""Hypothesis stage, pivot phase: formulate a replacement hypothesis (LLM first, queue or packet fallback)."""

from __future__ import annotations

from brain_research.application.hypothesis_planning import (
    build_evidence_dossier,
    normalize_hypothesis_formulation,
)
from brain_research.domain.manager import (
    ResearchAction,
)
from brain_research.domain.models_research import (
    HypothesisStatus,
    ResearchHypothesis,
)
from brain_research.graph.nodes.common import (
    logger,
)
from brain_research.graph.nodes.hypothesis_formulation import (
    _build_hypothesis_from_formulation,
    _reconcile_formulation_intents,
)
from brain_research.graph.nodes.hypothesis_nodes_continuation import (
    _HypothesisStageContinuation,
)
from brain_research.graph.nodes.hypothesis_nodes_support import (
    _ensure_horizon_change_reason,
)
from brain_research.llm_contracts.hypothesis import (
    HypothesisBatchTask,
    HypothesisFormulation,
    HypothesisInput,
    ResearchHypothesisBatch,
)


class _HypothesisStagePivot(_HypothesisStageContinuation):
    """Pivot formulation phase methods of the hypothesis stage."""

    def _formulate_pivot(self) -> None:
        """Formulate a pivot hypothesis (LLM first, packet-derived fallback)"""
        self.next_hyp = None
        if self.client is not None:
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
            getattr(self.current_packet, "target_concepts", []) or []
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
