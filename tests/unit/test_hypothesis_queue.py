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
from brain_research.domain.models import (
    EvidenceQuality,
    FalsificationCriterion,
    Horizon,
    HorizonUnit,
    HypothesisFormulation,
    ResearchHypothesis,
    ResearchHypothesisBatch,
    ResearchPacket,
)
from brain_research.domain.research import SourceArtifact
from brain_research.graph.autonomous import _hypothesis_agent
from brain_research.graph.state import GraphStateModel, initial_state


def _make_dummy_packet() -> ResearchPacket:
    art = SourceArtifact(
        source_id="art-1",
        uri="https://export.arxiv.org/abs/2301.00001",
        tier="academic-paper",
        retrieved_at=datetime.now(timezone.utc),
        content_type="application/atom+xml",
        sha256="0" * 64,
        byte_size=100,
        text="<feed>mock</feed>",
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
    expected_scoped_id = f"hyp-{hashlib.sha256(b'run-consume-test:iteration-1:hyp-q1').hexdigest()[:24]}"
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
    from brain_research.domain.models import AlphaCandidate, CandidateStatus, ExternalOperationStatus
    from brain_research.graph.autonomous import _persist_memory
    from brain_research.graph.state import GraphStateModel, initial_state

    cand1 = AlphaCandidate(
        candidate_id="cand-fail-1", fingerprint="fp1",
        hypothesis_id="hyp-1",
        expression="rank(close)",
        status=CandidateStatus.REJECTED_EARLY,
    )
    cand2 = AlphaCandidate(
        candidate_id="cand-queued-2", fingerprint="fp2",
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
