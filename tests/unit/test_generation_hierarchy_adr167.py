import io
from contextlib import redirect_stdout
from unittest.mock import MagicMock

from brain_research.application.tracing_core import (
    _ACTIVE_GENERATION_MANAGER,
    LangfuseTracer,
)
from brain_research.application.tracing_generation import GenerationSpanManager
from brain_research.config import Settings
from scripts.observe_trace import print_summary


def test_generation_span_manager_transitions_and_nests():
    """Verify GenerationSpanManager transitions across iteration_ids and creates nested generation chains using start_observation."""
    mock_client = MagicMock()
    mock_gen_obs_1 = MagicMock()
    mock_gen_obs_1.id = "gen-span-1"
    mock_gen_obs_1.trace_id = "trace-123"

    mock_gen_obs_2 = MagicMock()
    mock_gen_obs_2.id = "gen-span-2"
    mock_gen_obs_2.trace_id = "trace-123"

    mock_client.start_observation.side_effect = [mock_gen_obs_1, mock_gen_obs_2]

    mock_parent = MagicMock()
    mock_parent.id = "parent-cycle-obs"
    mock_parent.trace_id = "trace-123"

    mgr = GenerationSpanManager(mock_client, mock_parent)

    # 1. First node in iteration-1
    ctx1 = mgr.get_effective_trace_context({"iteration_id": "iteration-1"}, None)
    assert mgr.generations_started == 1
    assert mgr.active_gen_id == "iteration-1"
    assert ctx1 is not None
    assert ctx1["parent_span_id"] == "gen-span-1"
    mock_client.start_observation.assert_called_with(
        trace_context={"trace_id": "trace-123", "parent_span_id": "parent-cycle-obs"},
        name="cycle-1",
        as_type="chain",
        input={"generation_id": "iteration-1", "generation_index": 1},
        metadata={"generation_id": "iteration-1", "generation_index": 1},
    )

    # 2. Sibling node in iteration-1 (should reuse same generation span)
    ctx1_again = mgr.get_effective_trace_context({"iteration_id": "iteration-1"}, None)
    assert mgr.generations_started == 1
    assert ctx1_again["parent_span_id"] == "gen-span-1"

    # 3. Next iteration transition to iteration-2
    mgr.record_node_completion(
        {
            "iteration_id": "iteration-1",
            "simulation": {"metrics": {"sharpe": 0.35}},
            "status": "RUNNING",
        }
    )
    ctx2 = mgr.get_effective_trace_context({"iteration_id": "iteration-2"}, None)
    assert mgr.generations_started == 2
    assert mgr.active_gen_id == "iteration-2"
    assert ctx2 is not None
    assert ctx2["parent_span_id"] == "gen-span-2"

    # Verify cycle-1 was closed with summary and a readable status line
    mock_gen_obs_1.update.assert_called_with(
        output={
            "generation_id": "iteration-1",
            "status": "RUNNING",
            "best_sharpe": 0.35,
            "experiment_count": 0,
        },
        status_message="RUNNING iteration-1 | best sharpe 0.35",
    )
    mock_gen_obs_1.end.assert_called_once()

    # 4. Final close
    mgr.close_active({"iteration_id": "iteration-2", "status": "COMPLETED"})
    mock_gen_obs_2.end.assert_called_once()


def test_generation_span_manager_fallback_to_start_as_current_observation():
    """Verify GenerationSpanManager cleanly falls back if client only supports start_as_current_observation."""
    mock_client = MagicMock(spec=["start_as_current_observation", "flush"])
    mock_gen_obs_1 = MagicMock()
    mock_gen_obs_1.id = "gen-span-1"
    mock_gen_obs_1.trace_id = "trace-123"

    mock_cm_1 = MagicMock()
    mock_cm_1.__enter__.return_value = mock_gen_obs_1
    mock_client.start_as_current_observation.return_value = mock_cm_1

    mock_parent = MagicMock()
    mock_parent.id = "parent-cycle-obs"
    mock_parent.trace_id = "trace-123"

    mgr = GenerationSpanManager(mock_client, mock_parent)

    ctx1 = mgr.get_effective_trace_context({"iteration_id": "iteration-1"}, None)
    assert ctx1 is not None
    assert ctx1["parent_span_id"] == "gen-span-1"
    mock_client.start_as_current_observation.assert_called_once()

    mgr.close_active({"iteration_id": "iteration-1", "status": "COMPLETED"})
    mock_cm_1.__exit__.assert_called_once()


def test_generation_span_manager_cross_thread_safety():
    """Verify GenerationSpanManager safely handles cross-thread start and close without leaking context errors."""
    import threading

    mock_client = MagicMock()
    mock_gen_obs = MagicMock()
    mock_gen_obs.id = "gen-thread-1"
    mock_gen_obs.trace_id = "trace-thread"
    mock_client.start_observation.return_value = mock_gen_obs

    mock_parent = MagicMock()
    mock_parent.id = "parent-thread"
    mock_parent.trace_id = "trace-thread"

    mgr = GenerationSpanManager(mock_client, mock_parent)

    def worker_start():
        mgr.get_effective_trace_context({"iteration_id": "iteration-1"}, None)

    t = threading.Thread(target=worker_start)
    t.start()
    t.join()

    # Closed in main thread
    mgr.close_active({"iteration_id": "iteration-1", "status": "COMPLETED"})
    mock_gen_obs.end.assert_called_once()


def test_trace_iteration_activates_and_cleans_up_generation_manager(monkeypatch):
    """Verify trace_iteration sets and resets the active generation manager."""
    mock_client = MagicMock()
    mock_obs = MagicMock()
    mock_obs.id = "obs-parent-456"
    mock_cm = MagicMock()
    mock_cm.__enter__.return_value = mock_obs
    mock_client.start_as_current_observation.return_value = mock_cm

    monkeypatch.setattr(
        LangfuseTracer,
        "get_client",
        classmethod(lambda cls, settings=None: mock_client),
    )

    assert _ACTIVE_GENERATION_MANAGER.get() is None

    with LangfuseTracer.trace_iteration(
        run_id="run-gen-test",
        iteration_id="iteration-1",
        settings=Settings(langfuse_enabled=True),
    ):
        gen_mgr = _ACTIVE_GENERATION_MANAGER.get()
        assert gen_mgr is not None
        assert isinstance(gen_mgr, GenerationSpanManager)
        assert gen_mgr.parent_obs == mock_obs

    # After exit, context is cleaned up
    assert _ACTIVE_GENERATION_MANAGER.get() is None


def test_print_summary_reports_cycles_and_generations():
    """Verify observe_trace.py print_summary distinguishes outer cycles and inner generations."""
    trace_obj = {
        "id": "trace-test-123",
        "name": "worldquant:autonomous_run",
        "sessionId": "run-session-123",
        "userId": "test-user",
        "timestamp": "2026-10-20T00:00:00Z",
        "latency": 60.0,
        "totalCost": 0.05,
    }
    obs_list = [
        {"id": "o1", "name": "worldquant:iteration-1", "type": "CHAIN"},
        {"id": "g1", "name": "generation-1", "type": "CHAIN"},
        {"id": "g2", "name": "generation-2", "type": "CHAIN"},
        {
            "id": "s1",
            "name": "simulate_alpha:cand-1",
            "type": "SPAN",
            "output": {"status": "SUCCEEDED"},
        },
    ]

    f = io.StringIO()
    with redirect_stdout(f):
        print_summary(trace_obj, obs_list)
    output = f.getvalue()

    assert "Harvest Cycles (Outer)    : 1" in output
    assert "Graph Generations (Inner) : 2" in output
