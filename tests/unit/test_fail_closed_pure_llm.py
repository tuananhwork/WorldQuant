"""Unit tests verifying 100% Pure LLM and Fail-Closed behavior when LLM is unavailable (Decision 76)."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.application.generation import AlphaGenerator
from brain_research.application.llm import LLMContractError
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    CandidateStatus,
    PipelineV2Mode,
    ResearchClaim,
    ResearchPacket,
    RunStatus,
)
from brain_research.graph.nodes.expression_nodes import (
    _expression_agent,
    _recover_fallback_candidates,
)
from brain_research.graph.state import GraphStateModel, initial_state


def test_recover_fallback_candidates_fails_closed():
    """Verify _recover_fallback_candidates returns an empty list, refusing to fabricate rule-based catalog fallback candidates."""
    catalog = default_catalog()
    state = initial_state(
        run_id="run-test-fail-closed",
        research_topic="Momentum",
    )
    state["catalog"] = catalog.model_dump(mode="json")
    current = GraphStateModel.from_state(state)
    recovered = _recover_fallback_candidates(
        current=current,
        effective_mode=PipelineV2Mode.ENFORCED,
        active_intent_map=None,
    )
    assert recovered == [], "Expected fail-closed empty recovery in 100% pure LLM mode"


def test_expression_agent_fails_closed_when_llm_is_none():
    """Verify _expression_agent transitions to BLOCKED/COMPLETED_WITHOUT_SUBMISSION instead of injecting fallback candidates when LLM client is None."""
    catalog = default_catalog()
    claim = ResearchClaim(
        claim_id="clm-test-1",
        text="Analyst earnings revision drift",
        source_ids=["src-1"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )
    packet = ResearchPacket(
        packet_id="pkt-fail-closed-test",
        claims=[claim],
        hypothesis="Capturing analyst revisions.",
        target_categories=["Analyst"],
        target_field_keywords=["sales_estimate_average"],
        source_manifest=["src-1"],
        created_at=datetime.now(timezone.utc),
    )
    state = initial_state(
        run_id="run-test-fail-closed-2",
        research_topic="Analyst Revisions",
    )
    state["catalog"] = catalog.model_dump(mode="json")
    state["research_packet"] = packet.model_dump(mode="json")
    state["candidate_batch"] = []

    generator = AlphaGenerator(client=None, catalog=catalog)
    node_fn = _expression_agent(generator=generator, alpha_agent=None)
    result_state = node_fn(state)

    # In 100% pure LLM fail-closed mode, no candidate should be simulated from fallback
    assert result_state.get("candidate_batch", []) == []
    assert result_state.get("status") in (
        RunStatus.BLOCKED.value,
        RunStatus.COMPLETED_WITHOUT_SUBMISSION.value,
        RunStatus.FAILED.value,
        RunStatus.PAUSED.value,
    )
    if result_state.get("candidate"):
        assert result_state["candidate"].get("status") in (
            CandidateStatus.BLOCKED.value,
            CandidateStatus.REJECTED_PREFLIGHT.value,
        )


def test_expression_agent_fails_closed_when_llm_raises_contract_error():
    """Verify _expression_agent transitions to BLOCKED or PAUSED when LLM raises an LLMContractError."""
    catalog = default_catalog()
    claim = ResearchClaim(
        claim_id="clm-test-3",
        text="Analyst earnings revision drift",
        source_ids=["src-1"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )
    packet = ResearchPacket(
        packet_id="pkt-fail-closed-test-3",
        claims=[claim],
        hypothesis="Capturing analyst revisions.",
        target_categories=["Analyst"],
        target_field_keywords=["sales_estimate_average"],
        source_manifest=["src-1"],
        created_at=datetime.now(timezone.utc),
    )
    state = initial_state(
        run_id="run-test-fail-closed-3",
        research_topic="Analyst Revisions",
    )
    state["catalog"] = catalog.model_dump(mode="json")
    state["research_packet"] = packet.model_dump(mode="json")
    state["candidate_batch"] = []

    mock_client = MagicMock()
    mock_client.complete_json.side_effect = LLMContractError("Model generation failed")
    mock_client.current_model_name = "mock-failing-llm"
    mock_client.last_usage = {}

    generator = AlphaGenerator(client=mock_client, catalog=catalog)
    node_fn = _expression_agent(generator=generator, alpha_agent=None)
    result_state = node_fn(state)

    assert result_state.get("candidate_batch", []) == []
    assert result_state.get("status") in (
        RunStatus.BLOCKED.value,
        RunStatus.COMPLETED_WITHOUT_SUBMISSION.value,
        RunStatus.FAILED.value,
    )
