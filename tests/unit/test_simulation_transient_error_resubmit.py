"""A platform error that asks the caller to retry must not cost the candidate its simulation."""

from __future__ import annotations

from pathlib import Path

import httpx
from pydantic import SecretStr

from brain_research.adapters.direct_api import BrainDirectApiAdapter
from brain_research.config import Settings
from brain_research.domain.models_core import ExternalOperationStatus
from brain_research.domain.models_execution import SimulationRequest

RETRYABLE = (
    "There was an error while running the simulation. "
    "Please try again or contact BRAIN support if this problem persists."
)


def _adapter(
    tmp_path: Path, sim_outcomes: list[dict]
) -> tuple[BrainDirectApiAdapter, list[str]]:
    """Each POST /simulations opens the next scripted simulation; GET returns its outcome."""
    posted: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST" and path.endswith("/simulations"):
            sim_id = f"sim-{len(posted) + 1}"
            posted.append(sim_id)
            return httpx.Response(201, json={"id": sim_id})
        for index, outcome in enumerate(sim_outcomes, start=1):
            if request.method == "GET" and path.endswith(f"/simulations/sim-{index}"):
                return httpx.Response(200, json={"id": f"sim-{index}", **outcome})
        if request.method == "GET" and path.endswith("/users/self/alphas"):
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "alpha-ok",
                        "is": {"sharpe": 1.5, "fitness": 1.1, "turnover": 0.2},
                    }
                ],
            )
        return httpx.Response(404)

    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        wqb_simulation_poll_interval_seconds=0.01,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return BrainDirectApiAdapter(settings, http_client=client), posted


def _request(key: str) -> SimulationRequest:
    return SimulationRequest(
        operation_key=key,
        candidate_id=f"cand-{key}",
        expression="rank(close)",
        settings={"region": "USA", "universe": "TOP3000"},
    )


def test_retryable_platform_error_is_resubmitted_and_can_succeed(
    tmp_path: Path,
) -> None:
    adapter, posted = _adapter(
        tmp_path,
        [
            {"status": "ERROR", "message": RETRYABLE},
            {"status": "COMPLETE", "alpha": "alpha-ok"},
        ],
    )

    result = adapter.simulate(_request("op-retry-ok"))

    assert result.status == ExternalOperationStatus.SUCCEEDED
    assert result.alpha_id == "alpha-ok"
    assert len(posted) == 2


def test_resubmission_is_bounded(tmp_path: Path) -> None:
    adapter, posted = _adapter(
        tmp_path, [{"status": "ERROR", "message": RETRYABLE}] * 10
    )

    result = adapter.simulate(_request("op-retry-bounded"))

    assert result.status == ExternalOperationStatus.FAILED
    assert 2 <= len(posted) <= 4


def test_deterministic_platform_error_is_not_resubmitted(tmp_path: Path) -> None:
    adapter, posted = _adapter(
        tmp_path,
        [{"status": "ERROR", "message": 'Unknown variable "no_such_field"'}],
    )

    result = adapter.simulate(_request("op-no-retry"))

    assert result.status == ExternalOperationStatus.FAILED
    assert len(posted) == 1
