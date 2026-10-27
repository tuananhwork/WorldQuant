"""Unit tests for Hypothesis Queue in GraphState and Autonomous Graph Node.

Tests:
- GraphStateModel serialization/deserialization with hypothesis_queue.
- _hypothesis_agent queue consumption pops head item, updates hypothesis_queue, and preserves lineage.
- _hypothesis_agent enqueues extra formulations into hypothesis_queue when multiple hypotheses are produced.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

from brain_research.application.research import ResearchPacketBuilder
from brain_research.domain.models_research import (
    EvidenceQuality,
    FalsificationCriterion,
    Horizon,
    HorizonUnit,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.research import SourceArtifact
from brain_research.domain.run_state import GraphStateModel, initial_state
from brain_research.graph.nodes.hypothesis_nodes import _hypothesis_agent
from brain_research.llm_contracts.hypothesis import (
    HypothesisFormulation,
    ResearchHypothesisBatch,
)


def _make_dummy_packet() -> ResearchPacket:
    art = SourceArtifact(
        source_id="art-1",
        uri="https://export.arxiv.org/abs/2301.00001",
        tier="academic-paper",
        retrieved_at=datetime.now(timezone.utc),
        content_type="application/atom+xml",
        sha256="0" * 64,
        byte_size=100,
        text="<feed>Price momentum drives cross-sectional returns via institutional underreaction.</feed>",
        evidence_quality=EvidenceQuality.CITED,
    )
    builder = ResearchPacketBuilder()
    packet = builder.build([art], "Price momentum exploration")
    return packet.model_copy(
        update={
            "falsification_criteria": [
                FalsificationCriterion(
                    metric="sharpe",
                    operator="<",
                    threshold=1.25,
                    window="in-sample",
                ),
                FalsificationCriterion(
                    metric="turnover",
                    operator=">",
                    threshold=0.70,
                    window="in-sample",
                ),
            ],
            "mechanism": "Price momentum drives cross-sectional returns via institutional underreaction.",
            "expected_direction": "positive",
            "horizon": Horizon(unit=HorizonUnit.DAYS, value=20),
        }
    )


class MockLLMBatchClient:
    """Mock LLM client returning ResearchHypothesisBatch."""

    def __init__(self, batch: ResearchHypothesisBatch) -> None:
        self.batch = batch
        self.call_count = 0

    def complete_json(
        self,
        system: str,
        user: str,
        response_model: Any,
        temperature: float = 0.5,
        **kwargs: object,
    ) -> Any:
        self.call_count += 1
        if response_model == ResearchHypothesisBatch:
            return self.batch
        elif response_model == HypothesisFormulation:
            return self.batch.hypotheses[0]
        return self.batch


def test_state_model_hypothesis_queue_serialization():
    """Verify GraphStateModel serializes and deserializes hypothesis_queue correctly."""
    hyp1 = ResearchHypothesis(
        hypothesis_id="hyp-queue-1",
        statement="Hypothesis 1 statement",
        title="Hypothesis 1",
    )
    hyp2 = ResearchHypothesis(
        hypothesis_id="hyp-queue-2",
        statement="Hypothesis 2 statement",
        title="Hypothesis 2",
    )
    queue_data = [hyp1.model_dump(mode="json"), hyp2.model_dump(mode="json")]

    st = initial_state(run_id="run-queue-test")
    st["hypothesis_queue"] = queue_data

    model = GraphStateModel.from_state(st)
    assert len(model.hypothesis_queue) == 2
    assert model.hypothesis_queue[0]["hypothesis_id"] == "hyp-queue-1"
    assert model.hypothesis_queue[1]["hypothesis_id"] == "hyp-queue-2"

    reserialized = model.to_state()
    assert "hypothesis_queue" in reserialized
    assert len(reserialized["hypothesis_queue"]) == 2
    assert reserialized["hypothesis_queue"][0]["hypothesis_id"] == "hyp-queue-1"


def test_hypothesis_agent_consumes_hypothesis_queue():
    """Verify _hypothesis_agent pops the head hypothesis from hypothesis_queue."""
    packet = _make_dummy_packet()
    hyp1 = ResearchHypothesis(
        hypothesis_id="hyp-q1",
        statement="First queued hypothesis statement on momentum",
        title="Queued Momentum 1",
        mechanism="Momentum delay",
        expected_direction="positive",
        falsification_criteria=[
            FalsificationCriterion(
                metric="sharpe", operator="<", threshold=1.25, window="in-sample"
            )
        ],
    )
    hyp2 = ResearchHypothesis(
        hypothesis_id="hyp-q2",
        statement="Second queued hypothesis statement on value",
        title="Queued Value 2",
        mechanism="Value mispricing",
        expected_direction="positive",
        falsification_criteria=[
            FalsificationCriterion(
                metric="sharpe", operator="<", threshold=1.25, window="in-sample"
            )
        ],
    )

    st = initial_state(run_id="run-consume-test", iteration_id="iteration-1")
    st["research_packet"] = packet.model_dump(mode="json")
    st["hypothesis_queue"] = [
        hyp1.model_dump(mode="json"),
        hyp2.model_dump(mode="json"),
    ]

    # Invoke _hypothesis_agent without LLM client
    out = _hypothesis_agent(st)

    # Active hypothesis should be hyp1
    expected_scoped_id = (
        f"hyp-{hashlib.sha256(b'run-consume-test:iteration-1:hyp-q1').hexdigest()[:24]}"
    )
    assert out["current_hypothesis"]["hypothesis_id"] == expected_scoped_id
    assert out["current_hypothesis"]["statement"] == hyp1.statement
    assert out["current_hypothesis"]["lineage_id"] == expected_scoped_id

    # hypothesis_queue should contain remaining items (hyp2)
    assert len(out["hypothesis_queue"]) == 1
    assert out["hypothesis_queue"][0]["hypothesis_id"] == "hyp-q2"

    # Packet statement should be synchronized
    assert out["research_packet"]["hypothesis"] == hyp1.statement


def test_hypothesis_agent_enqueues_multiple_llm_formulations():
    """Verify _hypothesis_agent enqueues remaining formulations when LLM returns a batch."""
    packet = _make_dummy_packet()

    f1 = HypothesisFormulation(
        title="Formulation 1",
        statement="Formulation 1 statement for momentum reversal",
        rationale="Academic momentum research",
        mechanism="Momentum shock",
        expected_direction="positive",
        holding_horizon_days=20,
    )
    f2 = HypothesisFormulation(
        title="Formulation 2",
        statement="Formulation 2 statement for earnings surprise",
        rationale="Analyst revision research",
        mechanism="Analyst drift",
        expected_direction="positive",
        holding_horizon_days=10,
        horizon_change_reason="Test the shorter earnings-surprise window",
    )
    batch = ResearchHypothesisBatch(hypotheses=[f1, f2])
    llm = MockLLMBatchClient(batch)

    st = initial_state(run_id="run-batch-test")
    st["research_packet"] = packet.model_dump(mode="json")
    st["hypothesis_queue"] = []

    out = _hypothesis_agent(st, llm_client=llm)

    # Active hypothesis is f1
    assert out["current_hypothesis"]["statement"] == f1.statement
    # Non-active formulation f2 is pushed to hypothesis_queue
    assert len(out["hypothesis_queue"]) >= 1
    assert any(
        h.get("statement") == f2.statement or f2.statement in h.get("statement", "")
        for h in out["hypothesis_queue"]
    )


def test_hypothesis_queue_empty_returns_list():
    """Verify that _hypothesis_agent produces a list for hypothesis_queue when empty."""
    packet = _make_dummy_packet()
    st = initial_state(run_id="run-empty-queue-test")
    st["research_packet"] = packet.model_dump(mode="json")
    st["hypothesis_queue"] = []

    out = _hypothesis_agent(st)
    assert "hypothesis_queue" in out
    assert isinstance(out["hypothesis_queue"], list)


def test_hypothesis_queue_invalid_item_skips():
    """Verify _hypothesis_agent handles a corrupt item in hypothesis_queue gracefully."""
    packet = _make_dummy_packet()
    corrupt_item = {"invalid_field": "no statement here"}
    valid_hyp = ResearchHypothesis(
        hypothesis_id="hyp-valid",
        statement="Valid hypothesis statement",
        title="Valid Hyp",
        mechanism="Valid mechanism",
        expected_direction="positive",
        falsification_criteria=[
            FalsificationCriterion(
                metric="sharpe", operator="<", threshold=1.25, window="in-sample"
            )
        ],
    )

    st = initial_state(run_id="run-corrupt-test")
    st["research_packet"] = packet.model_dump(mode="json")
    st["hypothesis_queue"] = [corrupt_item, valid_hyp.model_dump(mode="json")]

    out = _hypothesis_agent(st)
    # The corrupt item is skipped; valid_hyp becomes active or fallback succeeds
    assert "current_hypothesis" in out
    assert out["current_hypothesis"] is not None


def test_candidate_queue_resumes_on_simulation_failure() -> None:
    from brain_research.domain.models import AlphaCandidate
    from brain_research.domain.models_core import (
        CandidateStatus,
        ExternalOperationStatus,
    )
    from brain_research.domain.run_state import GraphStateModel, initial_state
    from brain_research.graph.nodes.persistence_nodes import _persist_memory

    cand1 = AlphaCandidate(
        candidate_id="cand-fail-1",
        fingerprint="fp1",
        hypothesis_id="hyp-1",
        expression="rank(close)",
        status=CandidateStatus.REJECTED_EARLY,
    )
    cand2 = AlphaCandidate(
        candidate_id="cand-queued-2",
        fingerprint="fp2",
        hypothesis_id="hyp-1",
        expression="rank(open)",
        status=CandidateStatus.GENERATED,
    )

    state = initial_state(run_id="run-cand-queue", iteration_id="iteration-1")
    model = GraphStateModel.from_state(state)
    model = model.model_copy(
        update={
            "candidate": cand1,
            "candidate_id": cand1.candidate_id,
            "candidate_queue": [cand2],
            "simulation": {
                "operation_key": "op-1",
                "candidate_id": "cand-fail-1",
                "status": ExternalOperationStatus.FAILED,
                "execution_mode": "REAL",
            },
        }
    )

    node = _persist_memory(persist=None)
    output = node(model.to_state())

    assert output["candidate_id"] == "cand-queued-2"
    assert output["next_candidate_queued"] is True
    assert output["candidate_queue"] == []
    assert output["simulation"] is None


def test_hypothesis_queue_pop_populates_supporting_claim_ids():
    """Verify hypothesis popped from queue with empty claim IDs gets claim lineage from packet."""
    packet = _make_dummy_packet()
    hyp_empty_claims = ResearchHypothesis(
        hypothesis_id="hyp-empty-claims",
        statement="Hypothesis with empty supporting claim ids",
        title="Empty Claim IDs",
        mechanism="Test mechanism",
        expected_direction="positive",
        supporting_claim_ids=[],
    )

    st = initial_state(run_id="run-claim-lineage-test")
    st["research_packet"] = packet.model_dump(mode="json")
    st["hypothesis_queue"] = [hyp_empty_claims.model_dump(mode="json")]

    out = _hypothesis_agent(st)

    # Claim lineage should be automatically populated from packet claims
    assert out["current_hypothesis"]["supporting_claim_ids"] != []
    assert out["hypothesis_card"]["supporting_claim_ids"] != []
    # Source gate should NOT be BLOCKED due to missing claim IDs
    assert out["hypothesis_card"]["transferability_status"] != "BLOCKED"


def test_expression_agent_queue_recovery_on_generation_blocked():
    """Verify _expression_agent pops next queued hypothesis on candidate generation failure."""
    from brain_research.domain.models_core import RunStatus
    from brain_research.graph.nodes.expression_nodes import _expression_agent
    from brain_research.graph.nodes.persistence_nodes import _route_after_expression
    from brain_research.graph.nodes.persistence_routes import _route_after_persist

    packet = _make_dummy_packet()
    hyp1 = ResearchHypothesis(
        hypothesis_id="hyp-gen-fail-1",
        statement="First failing generation hypothesis",
        title="Fail 1",
        supporting_claim_ids=[packet.claims[0].claim_id],
    )
    hyp2 = ResearchHypothesis(
        hypothesis_id="hyp-gen-queued-2",
        statement="Second queued hypothesis ready for recovery",
        title="Queued Recovery 2",
        mechanism="Price momentum drives cross-sectional returns via institutional underreaction.",
        target_categories=["PRICE_VOLUME"],
        target_field_keywords=["returns", "volume"],
        target_intents=["returns", "volume"],
        supporting_claim_ids=[packet.claims[0].claim_id],
    )

    st = initial_state(run_id="run-gen-recovery-test")
    st["research_packet"] = packet.model_dump(mode="json")
    st["current_hypothesis"] = hyp1.model_dump(mode="json")
    st["hypotheses"] = [hyp1.model_dump(mode="json"), hyp2.model_dump(mode="json")]
    st["hypothesis_queue"] = [hyp2.model_dump(mode="json")]

    from brain_research.application.generation import GenerationResult

    class DummyFailingGenerator:
        def generate(self, *args, **kwargs):
            return GenerationResult(
                candidates=[],
                prompt_version="v1",
                model_name="mock",
                prompt_hash="a" * 64,
                generated_at=datetime.now(timezone.utc),
            )

    # Invoke node with a generator that returns 0 candidates
    node_fn = _expression_agent(generator=DummyFailingGenerator())
    out = node_fn(st)

    # Run status must remain RUNNING, not BLOCKED
    assert out.get("status", RunStatus.RUNNING.value) == RunStatus.RUNNING.value
    # Next hypothesis should be popped from queue
    assert out["current_hypothesis"]["statement"] == hyp2.statement
    assert out["hypothesis_queue"] == []
    assert out["candidate"] is None

    # Verify routing functions send state to persist_memory -> expression_agent
    merged_state = {**st, **out}
    route_after_expr = _route_after_expression(merged_state)
    assert route_after_expr == "persist_memory"

    route_after_pers = _route_after_persist(merged_state)
    assert route_after_pers == "expression_agent"


def test_research_agent_cross_run_memory_deduplication():
    """Verify ResearchAgent loads seen titles/URIs from ResearchMemory for cross-run deduplication."""
    from brain_research.agents.research_agent import ResearchAgent
    from brain_research.config import load_settings
    from brain_research.domain.memory import ResearchMemory
    from brain_research.domain.models_research import (
        ResearchFinding,
        ResearchHypothesis,
    )

    settings = load_settings()
    mem = ResearchMemory(
        hypotheses=[
            ResearchHypothesis(
                hypothesis_id="hyp-old-1",
                statement="Past academic paper anomaly statement",
                title="Past Anomaly Paper Title",
                anomaly_name="Earnings Surprise Drift",
                provenance_refs=["https://arxiv.org/abs/2301.99999"],
            )
        ],
        findings=[
            ResearchFinding(
                finding_id="find-old-1",
                hypothesis_id="hyp-old-1",
                hypothesis_statement="Historical finding statement",
                conclusion="Finding conclusion",
                evidence_summary="Price Momentum Anomaly evidence",
            )
        ],
    )

    agent = ResearchAgent(
        settings=settings,
        allowed_hosts={"arxiv.org", "nber.org"},
        memory=mem,
        load_memory_on_init=False,
    )

    assert (
        "past anomaly paper title" in agent._seen_titles
        or "earnings surprise drift" in agent._seen_titles
    )
    assert (
        "historical finding statement" in agent._seen_titles
        or "price momentum anomaly evidence" in agent._seen_titles
    )
    assert "https://arxiv.org/abs/2301.99999" in agent._seen_uris
