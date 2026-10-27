"""Expression Node Module Flow Map:
[Hypothesis Card & Authoritative Cartography Fields]
                         │
                         ▼
           [Queue Has Valid Candidates?] ───YES───► [Consume Queue Candidate]
                         │
                        NO
                         ▼
           AlphaGenerator.generate(GenerationRequest)
                         │
          ┌──────────────┴──────────────┐
          ▼                             ▼
 [Generated >= 1]               [0 Candidates / Error]
          │                             │
          ▼                             ▼
(browser_simulate)        [FAIL-CLOSED: Pop Next Hypothesis]
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, cast

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.generation import (
    AlphaGenerator,
)
from brain_research.domain.run_state import (
    GraphState,
    GraphStateModel,
)
from brain_research.graph.nodes.common import (
    DuplicateCheck,
    PersistCallback,
    typed_node,
)
from brain_research.graph.nodes.dedupe_service import CandidateDeduper
from brain_research.graph.nodes.expression_stage import ExpressionGenerationStage
from brain_research.graph.nodes.static_validation import StaticCandidateValidator

# Denominator stabilization mutations removed for LLM formula sovereignty


def _expression_agent(
    generator: AlphaGenerator | None,
    alpha_agent: AlphaAgent | None = None,
) -> Callable[[GraphState], GraphState]:
    """Factory creating the expression_agent LangGraph node (ADR-211, ADR-212).

    [ROLE]: Điều phối sinh biểu thức FASTEXPR thuần LLM từ giả thuyết và trường dữ liệu Cartographer.
    [INPUTS]:
      - current.research_packet: ResearchPacket (Ngữ cảnh nghiên cứu)
      - current.current_hypothesis: ResearchHypothesis (Giả thuyết hiện hành)
      - current.selected_prompt_fields: list[str] (Trường dữ liệu từ DataCartographerAgent)
      - current.candidate_queue: list[AlphaCandidate] (Hàng đợi ứng viên hiện có)
    [DEEP DELEGATE]:
      - brain_research.application.generation.generator.AlphaGenerator
    [INVARIANTS]:
      - [GUARD:PURE_LLM] Không bao giờ tự chế biểu thức fallback cơ học khi LLM trả về rỗng.
      - [GUARD:CARTOGRAPHY_PRIMACY] Bảo toàn trạng thái SUPPORTED khi Cartographer đã chọn trường hợp lệ.
    [EVENTS]:
      - QUEUE_CANDIDATE_CONSUMED, EXPRESSION_GENERATED, GENERATION_BLOCKED, GENERATION_FAILED
    """

    def node(state: GraphState) -> GraphState:
        # A fresh stage per invocation keeps phase state isolated between runs.
        return ExpressionGenerationStage(generator, alpha_agent).run(state)

    def wrapped_node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        res = node(state)
        res["excluded_field_names"] = list(current.excluded_field_names or [])
        res_current = GraphStateModel.from_state(cast(GraphState, {**state, **res}))
        if res_current.simulation_settings and isinstance(res, dict):
            res["simulation_settings"] = res_current.simulation_settings
        return res

    return wrapped_node


@typed_node
def _static_validate(current: GraphStateModel) -> dict[str, Any]:
    return StaticCandidateValidator(current).run()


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

    @typed_node
    def node(current: GraphStateModel) -> dict[str, Any]:
        return CandidateDeduper(
            current, duplicate_check=duplicate_check, persist=persist, seen=seen
        ).run()

    return node
