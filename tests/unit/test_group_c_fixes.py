"""Unit tests for Group C Telemetry Context & Memory Feedback Loop Fixes (ISSUE-07 and ISSUE-11)."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import patch

from brain_research.application.tracing import (
    get_active_trace_context,
    traced_graph_node,
    with_trace_context,
)
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    ResearchClaim,
    ResearchPacket,
)
from brain_research.graph.autonomous import (
    _inject_memory_lessons_into_packet,
    _load_catalog,
)
from brain_research.graph.state import GraphState


def test_issue_07_preserve_trace_context_in_traced_graph_node() -> None:
    """Verify trace_context is preserved and returned in state updates across node execution."""

    @traced_graph_node("sample_node", as_type="span")
    def dummy_node(state: GraphState) -> GraphState:
        return {"status": "COMPLETED"}

    input_ctx = {"trace_id": "trace-12345", "parent_span_id": "span-67890"}
    state: GraphState = {"status": "RUNNING", "trace_context": input_ctx}

    output = dummy_node(state)

    assert "trace_context" in output
    assert output["trace_context"]["trace_id"] == "trace-12345"
    assert output["trace_context"]["parent_span_id"] == "span-67890"


def test_issue_07_thread_context_propagation() -> None:
    """Verify worker threads receive active trace context so sub-spans and telemetry scores attach properly."""
    input_ctx = {"trace_id": "trace-worker-1", "parent_span_id": "span-parent-1"}

    captured_ctx: dict[str, str] | None = None

    def worker_func() -> None:
        nonlocal captured_ctx
        captured_ctx = get_active_trace_context()

    wrapped = with_trace_context(worker_func, trace_context=input_ctx)

    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(wrapped)
        future.result()

    assert captured_ctx is not None
    assert captured_ctx["trace_id"] == "trace-worker-1"
    assert captured_ctx["parent_span_id"] == "span-parent-1"


def test_issue_11_memory_retrieval_and_packet_injection() -> None:
    """Verify load_catalog and research_agent read research memory and inject toxic operators/lessons into packet."""
    now = datetime.now(timezone.utc)
    packet = ResearchPacket(
        packet_id="pkt-group-c",
        source_manifest=["src-1"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                text="Operating income efficiency",
                source_ids=["src-1"],
                as_of=now,
                leakage_checked=True,
            )
        ],
        hypothesis="Earnings quality predicts excess returns",
        created_at=now,
    )

    mem_dict = {
        "known_correlations": [
            {"toxic_operators": ["multiply"], "toxic_denominators": ["cap"]}
        ],
        "experiments": [
            {"rejection_reasons": ["HIGH_TURNOVER"]},
            {"rejection_reasons": ["LOW_SHARPE"]},
        ],
        "findings": [
            {"conclusion": "Cross-sectional quality signals exhibit slow decay."}
        ],
    }

    injected = _inject_memory_lessons_into_packet(packet, mem_dict)

    assert any("TOXIC_OPERATORS: multiply" in fp for fp in injected.formula_patterns)
    assert any("TOXIC_DENOMINATORS: cap" in fp for fp in injected.formula_patterns)
    assert any("HIGH_TURNOVER" in a for a in injected.assumptions)
    assert any("LOW_SHARPE" in a for a in injected.assumptions)
    assert any("slow decay" in a for a in injected.assumptions)


def test_issue_11_load_catalog_node_attaches_memory() -> None:
    """Verify _load_catalog node retrieves memory and attaches it to state output."""
    catalog = default_catalog()

    dummy_mem = {
        "findings": [{"conclusion": "Test finding"}],
        "experiments": [],
        "known_correlations": [],
    }

    with patch(
        "brain_research.graph.autonomous._ensure_research_memory_loaded",
        return_value=dummy_mem,
    ):
        node_fn = _load_catalog(catalog)
        state: GraphState = {"status": "RUNNING", "run_id": "run-test-cat"}
        output = node_fn(state)

        assert "catalog" in output
        assert "research_memory" in output
        assert output["research_memory"]["findings"][0]["conclusion"] == "Test finding"
