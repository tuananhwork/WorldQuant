"""Unit tests verifying worker simulation pool enforces a single global deadline across retries."""

import time

from brain_research.adapters.direct_api.adapter import BrainDirectApiAdapter
from brain_research.config import Settings
from brain_research.domain.models_core import ExternalOperationStatus
from brain_research.domain.models_execution import SimulationRequest
from brain_research.persistence.runtime import QuotaExceededError


def test_worker_simulation_pool_respects_global_timeout_on_retries():
    """Verify that multiple rate-limit retries do not exceed the overall simulation timeout budget."""
    settings = Settings(
        wqb_simulation_poll_timeout_seconds=1.0,  # 1.0 second total budget
        wqb_simulation_poll_interval_seconds=0.05,
    )
    adapter = BrainDirectApiAdapter(settings)

    call_count = 0

    def mock_simulate(req, timeout=None):
        nonlocal call_count
        call_count += 1
        time.sleep(0.6)  # Each attempt takes 0.6s
        raise QuotaExceededError("Rate limit (429) hit")

    adapter.simulate = mock_simulate

    req = SimulationRequest(
        operation_key="op-timeout-test",
        candidate_id="cand-timeout",
        expression="rank(close)",
        settings={"universe": "TOP3000"},
    )

    start_time = time.monotonic()
    results = adapter.simulate_batch([req])
    elapsed = time.monotonic() - start_time

    assert len(results) == 1
    # Total elapsed time must be bounded by the timeout budget (plus tiny margin)
    assert elapsed < 2.0, f"Expected bounded elapsed time < 2.0s, got {elapsed:.2f}s"
    assert results[0].status == ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT
    assert results[0].error_code == "BROWSER_TIMEOUT"
