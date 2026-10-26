from unittest.mock import MagicMock

from brain_research.application.tracing_core import LangfuseTracer
from brain_research.config import Settings


def test_trace_run_and_iteration_eager_flush(monkeypatch):
    """Verify trace_run and trace_iteration eagerly flush active observation to Langfuse server (ADR-167)."""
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

    # Test trace_run eager flush
    with LangfuseTracer.trace_run(
        run_id="run-test-eager", settings=Settings(langfuse_enabled=True)
    ):
        assert mock_client.flush.called
        mock_obs.update.assert_called_with(
            output={"run_id": "run-test-eager", "status": "RUNNING"}
        )

    mock_client.flush.reset_mock()
    mock_obs.update.reset_mock()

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
