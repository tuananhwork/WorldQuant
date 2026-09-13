"""Unit tests for audit remediation fixes (2026-09-13).

Covers:
1. SynthesisReflection tolerance for extra fields/aliases.
2. ASTGeneticEngine operator perturbation category guards.
3. HypothesisAgent prompt grounding in ResearchPacket.claims.
"""

from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.application.analysis import (
    SynthesisReflection,
    _parse_reflection_response,
)
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import ResearchClaim, ResearchPacket
from brain_research.domain.transformations import ASTGeneticEngine
from brain_research.graph.autonomous import (
    _hypothesis_agent,
    _research_memory_from_payload,
)
from brain_research.graph.state import initial_state


def test_synthesis_reflection_extra_fields_ignored():
    """Verify SynthesisReflection ignores extra fields and handles recommended_next_actions alias."""
    payload = {
        "conclusion": "High quality hypothesis confirmed by backtest.",
        "confidence": 0.85,
        "evidence_summary": "Sharpe ratio 1.45 across TOP3000.",
        "tags": ["quality", "momentum"],
        "recommended_next_actions": ["increase_holding_horizon", "adjust_neutralization"],
        "unrecognized_extra_key": "some_value",
        "nested_extra_dict": {"foo": "bar"},
    }
    reflection = _parse_reflection_response(payload)
    assert isinstance(reflection, SynthesisReflection)
    assert reflection.conclusion == "High quality hypothesis confirmed by backtest."
    assert reflection.confidence == 0.85
    assert "increase_holding_horizon" in reflection.next_actions


def test_ast_genetic_engine_operator_perturbation_category_guard():
    """Verify operator perturbation does not replace arithmetic operators with logical operators."""
    engine = ASTGeneticEngine(default_catalog())
    expr = "add(close, open)"
    variants = engine.operator_perturbation(expr)

    # Ensure logical comparison operators like 'and', 'or', 'equal', 'less' are not generated
    forbidden_logical_ops = {"and", "or", "equal", "less", "greater", "less_equal", "greater_equal", "not_equal"}
    for var in variants:
        for f_op in forbidden_logical_ops:
            assert f"{f_op}(" not in var, f"Forbidden logical operator '{f_op}' found in perturbed variant: {var}"


def test_hypothesis_agent_grounds_research_packet_claims():
    """Verify _hypothesis_agent injects ResearchPacket.claims into the LLM user prompt."""
    now = datetime.now(timezone.utc)
    packet = ResearchPacket(
        packet_id="pkt-test-101",
        source_manifest=["arxiv:2403.01234"],
        claims=[
            ResearchClaim(
                claim_id="claim-arxiv-101",
                source_ids=["arxiv:2403.01234"],
                as_of=now,
                leakage_checked=True,
                text="Topological data analysis (TDA) of options volatility skew predicts 10-day cross-sectional alpha",
            )
        ],
        hypothesis="Original test hypothesis",
        created_at=now,
    )

    state = initial_state()
    state["research_packet"] = packet.model_dump(mode="json")
    state["research_decision"] = "NEW_HYPOTHESIS"

    mock_client = MagicMock()
    mock_client.complete_json.return_value = None

    _hypothesis_agent(state, llm_client=mock_client)

    assert mock_client.complete_json.called
    user_prompt = mock_client.complete_json.call_args.kwargs.get("user", "")
    assert "claim-arxiv-101" in user_prompt or "Topological data analysis" in user_prompt


def test_research_memory_loader_metadata_is_not_rejected_by_graph_boundary():
    """Loader-only counters must not crash a restarted graph node."""
    memory = _research_memory_from_payload(
        {
            "raw_experiment_count": 17,
            "findings": [],
            "experiments": [],
        }
    )

    assert memory.findings == []
    assert memory.experiments == []
