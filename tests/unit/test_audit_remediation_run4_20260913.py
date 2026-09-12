"""Unit tests for audit run 4 remediation fixes (2026-09-13).

Covers:
1. _persist_memory transitions status to COMPLETED_WITHOUT_SUBMISSION when max_exps is reached.
2. System prompt in generation.py includes temporal smoothing and safe denominator guidance.
"""

from datetime import datetime, timezone
from unittest.mock import MagicMock
import pytest

from brain_research.application.generation import AlphaGenerator
from brain_research.domain.alpha import default_catalog, ExpressionCompiler
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    ResearchClaim,
    ResearchPacket,
    RunStatus,
)
from brain_research.graph.autonomous import _persist_memory
from brain_research.graph.state import GraphStateModel, initial_state


def test_persist_memory_sets_completed_without_submission_on_budget_exhaustion():
    """Verify _persist_memory sets status to COMPLETED_WITHOUT_SUBMISSION when experiments reach max_total_experiments."""
    now = datetime.now(timezone.utc)
    compiler = ExpressionCompiler(default_catalog())
    cand = compiler.compile(candidate_id="cand-1", expression="rank(close)")
    
    exps = [
        CandidateExperiment(
            experiment_id=f"exp-{i}",
            candidate=cand,
        ).model_dump(mode="json")
        for i in range(20)
    ]
    
    state = GraphStateModel.from_state(initial_state())
    state_updated = state.model_copy(
        update={
            "run_id": "run-test-budget-01",
            "status": RunStatus.RUNNING.value,
            "experiments": exps,
        }
    )
    
    node_fn = _persist_memory(persist=None)
    out_state = node_fn(state_updated.to_state())
    
    assert out_state["status"] == RunStatus.COMPLETED_WITHOUT_SUBMISSION.value


def test_generation_system_prompt_contains_temporal_smoothing_and_safe_denominators():
    """Verify AlphaGenerator system prompt includes temporal smoothing and safe denominator guidance."""
    now = datetime.now(timezone.utc)
    mock_client = MagicMock()
    generator = AlphaGenerator(client=mock_client, catalog=default_catalog())
    packet = ResearchPacket(
        packet_id="pkt-test-sys",
        source_manifest=["src-1"],
        claims=[
            ResearchClaim(
                claim_id="c-1",
                source_ids=["src-1"],
                as_of=now,
                leakage_checked=True,
                text="Test claim text",
            )
        ],
        hypothesis="Test hypothesis for system prompt",
        created_at=now,
    )
    
    sys_prompt = generator._build_system_prompt(packet, prompt_fields=["cashflow_op", "working_capital"])
    assert "ts_decay_linear" in sys_prompt or "Temporal Smoothing" in sys_prompt
    assert "Safe Ratio Denominators" in sys_prompt or "zscore" in sys_prompt
