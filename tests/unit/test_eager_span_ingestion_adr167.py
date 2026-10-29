from unittest.mock import MagicMock

from brain_research.application.tracing_core import LangfuseTracer
from brain_research.config import Settings


def test_trace_iteration_eager_flush(monkeypatch):
    """Verify trace_iteration eagerly flushes its RUNNING observation to Langfuse (ADR-167).

    ``trace_run`` opens no observation of its own (ADR-222), so there is nothing to
    flush eagerly at run start.
    """
    mock_client = MagicMock()
    mock_obs = MagicMock()
    mock_obs.id = "obs-parent-123"
    mock_cm = MagicMock()
    mock_cm.__enter__.return_value = mock_obs
    mock_client.start_as_current_observation.return_value = mock_cm

    monkeypatch.setattr(
        LangfuseTracer,
        "get_client",
        classmethod(lambda cls, settings=None: mock_client),
    )

    mock_client.get_current_trace_id.return_value = None

    # Test trace_iteration eager flush
    with LangfuseTracer.trace_iteration(
        run_id="run-test-eager",
        iteration_id="iteration-1",
        settings=Settings(langfuse_enabled=True),
    ):
        assert mock_client.flush.called
        mock_obs.update.assert_called_with(
            output={
                "run_id": "run-test-eager",
                "iteration_id": "iteration-1",
                "status": "RUNNING",
            }
        )
