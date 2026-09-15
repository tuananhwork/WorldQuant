"""Unit tests for Iteration 4 audit remediations."""

import random
from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock

from brain_research.application.generation import AlphaGenerator
from brain_research.application.thematic_research import build_thematic_sources
from brain_research.domain.alpha import default_catalog
from brain_research.domain.manager import FactorTheme
from brain_research.domain.models import (
    AlphaCandidate,
    ExternalOperationStatus,
    FieldIntentBinding,
    FieldIntentMap,
    IntentMapStatus,
    MappingKind,
    ResearchClaim,
    ResearchPacket,
    RunStatus,
    SimulationResult,
)
from brain_research.graph.autonomous import (
    _evaluate_impl,
    _persist_memory,
    _route_after_persist,
    _route_after_simulation,
)
from brain_research.graph.state import GraphStateModel


def _make_packet(hypothesis: str = "Analyst Consensus Revisions & Estimate Drift") -> ResearchPacket:
    return ResearchPacket(
        packet_id="pkt-iter4-test",
        source_manifest=["src-manifest-1"],
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Analyst consensus estimates drive post-earnings drift.",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis=hypothesis,
        mechanism="Analyst estimate drift divergence.",
        created_at=datetime.now(timezone.utc),
    )


def test_candidate_queue_continuation_on_simulation_failure() -> None:
    """Verify candidate queue continues batch execution when simulation fails or rejects."""
    c1 = AlphaCandidate(candidate_id="cand-1", expression="rank(close)", fingerprint="fp-1", status="STATIC_VALID")
    c2 = AlphaCandidate(candidate_id="cand-2", expression="rank(open)", fingerprint="fp-2", status="STATIC_VALID")
    sim1 = SimulationResult(
        operation_key="op-1",
        candidate_id="cand-1",
        status=ExternalOperationStatus.FAILED, execution_mode="SIMULATED",
        error_code="SIMULATION_FAILED_API",
    )
    state = GraphStateModel(
        run_id="run-iter4-queue",
        iteration_id="iter-1",
        candidate=c1,
        candidate_queue=[c2],
        simulation=sim1,
        status=RunStatus.RUNNING,
    )

    # _persist_memory should pop c2 from candidate_queue and set next_candidate_queued
    persist_fn = _persist_memory(None)
    output = persist_fn(state.to_state())

    assert output["next_candidate_queued"] is True
    assert output["candidate"]["candidate_id"] == "cand-2"
    assert output["candidate_queue"] == []
    assert output["status"] == RunStatus.RUNNING.value

    # _route_after_persist should route to static_validate
    routed = _route_after_persist({**state.to_state(), **output})
    assert routed == "static_validate"


def test_closed_loop_failure_feedback_on_simulation_error() -> None:
    """Verify non-SUCCEEDED simulation produces EvaluationDecision and routes through evaluate/analyze."""
    c1 = AlphaCandidate(candidate_id="cand-1", expression="rank(close)", fingerprint="fp-1")
    sim_unknown = SimulationResult(
        operation_key="op-unknown",
        candidate_id="cand-1",
        status=ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT, execution_mode="UNKNOWN_EXTERNAL_RESULT",
        error_code="SIMULATION_RESERVATION_REQUIRES_RECONCILIATION",
    )
    state = GraphStateModel(
        run_id="run-iter4-feedback",
        iteration_id="iter-1",
        candidate=c1,
        simulation=sim_unknown,
        status=RunStatus.RUNNING,
    )

    # 1. _route_after_simulation routes to evaluate
    next_node = _route_after_simulation(state.to_state())
    assert next_node == "evaluate"

    # 2. _evaluate_impl generates EvaluationDecision with passed=False and failure_context/reflection_directives
    eval_output = _evaluate_impl(state.to_state())
    assert eval_output["evaluation"] is not None
    assert eval_output["evaluation"]["passed"] is False
    assert "SIMULATION_RESERVATION_REQUIRES_RECONCILIATION" in eval_output["evaluation"]["rejection_reasons"]
    assert eval_output["failure_context"] is not None
    assert len(eval_output["reflection_directives"]) > 0


def test_arxiv_dynamic_pagination_and_keyword_rotation() -> None:
    """Verify dynamic arXiv pagination offset and keyword query rotation."""
    sources_1 = build_thematic_sources(
        theme=FactorTheme.ANALYST_SENTIMENT,
        start_index=random.randint(10, 50),
    )
    sources_2 = build_thematic_sources(
        theme=FactorTheme.ANALYST_SENTIMENT,
        start_index=random.randint(51, 100),
    )

    arxiv_1 = next(s for s in sources_1 if "export.arxiv.org" in s)
    arxiv_2 = next(s for s in sources_2 if "export.arxiv.org" in s)

    # Verify URLs carry distinct start indices
    assert arxiv_1 != arxiv_2
    assert "start=" in arxiv_1
    assert "start=" in arxiv_2
    assert "start=0" not in arxiv_1
    assert "start=0" not in arxiv_2


def test_selected_prompt_fields_filtering_by_intent() -> None:
    """Verify LLM prompt context filters selected fields by hypothesis intents."""
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.current_model_name = "test-model"
    mock_client.last_usage = {}
    captured_kwargs: dict[str, Any] = {}

    def mock_complete_json(*args: Any, **kwargs: Any) -> Any:
        captured_kwargs.update(kwargs)
        model_cls: type = kwargs["response_model"]
        return model_cls(
            hypothesis="Analyst revision drift",
            expressions=["rank(sales_estimate_count_2)"],
        )

    mock_client.complete_json = mock_complete_json
    generator = AlphaGenerator(client=mock_client, catalog=catalog, max_candidates=2)

    packet = _make_packet("Analyst Consensus Revisions & Estimate Drift").model_copy(
        update={
            "target_categories": ["ANALYST_SENTIMENT"],
            "target_field_keywords": ["sales_estimate_count_2"],
        }
    )

    intent_map = FieldIntentMap(
        hypothesis_id="hyp-1",
        card_hash="hash-1",
        required_intents=["analyst_estimates"],
        covered_intents=["analyst_estimates"],
        status=IntentMapStatus.SUPPORTED,
        bindings=[
            FieldIntentBinding(
                intent="analyst_estimates",
                selected_fields=["sales_estimate_count_2"],
                mapping_kind=MappingKind.DIRECT,
            )
        ],
    )

    _ = generator.generate(packet=packet, field_intent_map=intent_map)

    # Verify prompt fields rendered into system prompt are filtered by intent
    print("CAPTURED KWARGS:", list(captured_kwargs.keys()))
    system_prompt = captured_kwargs.get("system", "")
    assert "sales_estimate_count_2" in system_prompt
    assert "ebitda" not in system_prompt.lower()
    assert "operating_income" not in system_prompt.lower()
