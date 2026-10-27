"""Expression generation stage of the expression_agent graph node (ADR-211, ADR-212)."""

from __future__ import annotations

from brain_research.domain.run_state import (
    GraphState,
    GraphStateModel,
)
from brain_research.graph.nodes.expression_stage_context_recovery import (
    _ExpressionGenerationStageContextRecovery,
)


class ExpressionGenerationStage(_ExpressionGenerationStageContextRecovery):
    """Runs one expression-generation pass; phase state lives on the instance."""

    def run(self, state: GraphState) -> GraphState:
        self.state = state
        self.current = GraphStateModel.from_state(state)
        early = self._guard_run_budget_and_cartography()
        if early is not None:
            return early
        early = self._init_scope_state()
        if early is not None:
            return early
        if (
            self.alpha_agent is not None or self.generator is not None
        ) and self.current.research_packet is not None:
            early = self._generate_candidates()
            if early is not None:
                return early
        else:
            early = self._reuse_current_candidate()
            if early is not None:
                return early

        early = self._handle_no_candidates()
        if early is not None:
            return early

        early = self._build_generated_output()
        if early is not None:
            return early
        early = self._apply_feasibility_gate()
        if early is not None:
            return early
        # Rebind every generated candidate, not only the primary candidate.
        # Otherwise a later queue-consumption step can dispatch an otherwise
        # valid expression without the active card hash or semantic signature.
        early = self._rebind_candidates()
        if early is not None:
            return early

        # ADR-112: 100% LLM Formula Sovereignty: Do not inject mechanical rank_variant wrappers.

        # Never populate candidate_queue with static fallback expressions to prevent duplicate queue loops
        return self._finalize_output()
