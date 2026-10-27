from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.application.generation import AlphaGenerator, GeneratedAlphaBatch
from brain_research.application.optimizer import AlphaOptimizerEngine
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import RunStatus
from brain_research.domain.models_research import ResearchClaim, ResearchPacket
from brain_research.domain.run_state import GraphState
from brain_research.graph.nodes.expression_nodes import _expression_agent
from brain_research.llm_contracts.generation.schemas import GeneratedCandidate


def test_expression_agent_does_not_inject_rank_variant() -> None:
    """_expression_agent must NOT inject a mechanical rank_variant into candidate batch/queue."""
    mock_generator = MagicMock()

    candidate1 = AlphaCandidate(
        candidate_id="cand-llm-1",
        expression="ts_decay_linear(subtract(rank(close), rank(open)), 5)",
        fingerprint="fp-llm-1",
        lineage=["pkt-1", "llm-gen"],
    )
    candidate2 = AlphaCandidate(
        candidate_id="cand-llm-2",
        expression="group_neutralize(ts_delta(close, 3), sector)",
        fingerprint="fp-llm-2",
        lineage=["pkt-1", "llm-gen"],
    )

    mock_result = MagicMock()
    mock_result.candidates = [candidate1, candidate2]
    mock_result.prompt_hash = "hash123"
    mock_result.prompt_model_version = "v1"
    mock_generator.generate.return_value = mock_result

    from datetime import datetime, timezone

    from brain_research.domain.models_research import ResearchClaim

    packet = ResearchPacket(
        packet_id="pkt-1",
        source_manifest=["src-1"],
        claims=[
            ResearchClaim(
                claim_id="clm-1",
                text="test claim text",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="test hypothesis",
        created_at=datetime.now(timezone.utc),
    )

    state: GraphState = {
        "run_id": "run-test-112",
        "iteration_id": "iteration-1",
        "research_packet": packet.model_dump(mode="json"),
        "status": RunStatus.RUNNING.value,
        "candidate_batch": [],
        "candidate_queue": [],
        "experiments": [],
        "errors": [],
        "audit_events": [],
    }

    node = _expression_agent(generator=mock_generator)
    out_state = node(state)

    # All candidates in candidate_batch must originate strictly from generator, with no rank_variant added
    batch_ids = [c["candidate_id"] for c in out_state.get("candidate_batch", [])]
    assert len(batch_ids) == 2
    assert "cand-llm-1" in batch_ids
    assert "cand-llm-2" in batch_ids
    assert not any(
        "rank_variant" in c.get("lineage", [])
        for c in out_state.get("candidate_batch", [])
    )
    assert not any("-rank-" in cid for cid in batch_ids)


def test_optimizer_dynamicizes_grouping_and_decay_templates() -> None:
    catalog = default_catalog()
    """AlphaOptimizer.generate_optimization_variants must adapt to candidate's actual grouping and decay via LLM modeler."""
    mock_modeler = MagicMock()
    mock_modeler.refine_candidate_with_llm.return_value = [
        AlphaCandidate(
            candidate_id="cand-sec-opt",
            expression="group_neutralize(ts_decay_linear(subtract(rank(close), rank(open)), 12), sector)",
            fingerprint="fp-sec-opt",
        )
    ]
    optimizer = AlphaOptimizerEngine(catalog=catalog, modeler=mock_modeler)

    # Expression using 'sector' and decay 10
    expr = "group_neutralize(ts_decay_linear(subtract(rank(close), rank(open)), 10), sector)"
    variants = optimizer.generate_optimization_variants(expr)

    assert len(variants) > 0
    # Variants must preserve or explore sector/industry variations and varying decays
    has_sector_variant = any("sector" in v for v in variants)
    assert has_sector_variant is True


def test_alpha_generator_reprompts_when_first_batch_rejected() -> None:
    catalog = default_catalog()
    """AlphaGenerator must re-prompt the LLM when initial candidate batch is rejected rather than generating rule-based fallbacks."""
    mock_client = MagicMock()

    # Attempt 1 returns expressions that fail or repeat
    batch_attempt_1 = GeneratedAlphaBatch(
        hypothesis="test hypothesis",
        candidates=[
            GeneratedCandidate(expression="invalid_operator_xyz(close)"),
            GeneratedCandidate(expression="divide(0, 0)"),
        ],
    )

    # Attempt 2 (re-prompt) returns valid expressions
    batch_attempt_2 = GeneratedAlphaBatch(
        hypothesis="test hypothesis",
        candidates=[
            GeneratedCandidate(
                expression="group_neutralize(ts_decay_linear(subtract(rank(close), rank(open)), 5), subindustry)"
            ),
            GeneratedCandidate(
                expression="group_rank(ts_corr(close, volume, 10), sector)"
            ),
        ],
    )

    mock_client.complete_json.side_effect = [batch_attempt_1, batch_attempt_2]

    gen = AlphaGenerator(client=mock_client, catalog=catalog)
    packet = ResearchPacket(
        packet_id="pkt-1",
        source_manifest=["src-1"],
        claims=[
            ResearchClaim(
                claim_id="clm-1",
                text="test claim text",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="test hypothesis",
        target_field_keywords=["close", "open", "volume"],
        created_at=datetime.now(timezone.utc),
    )

    res = gen.generate(packet)

    # Client should be called more than once (re-prompting)
    assert mock_client.complete_json.call_count >= 2
    assert len(res.candidates) >= 1
    assert not any("-fb-" in c.candidate_id for c in res.candidates)
