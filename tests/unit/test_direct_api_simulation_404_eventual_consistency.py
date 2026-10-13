"""Unit tests verifying DirectApiAdapter retries on 404 for simulation endpoints (ADR-209)."""

from __future__ import annotations

from unittest.mock import MagicMock

import httpx

from brain_research.adapters.direct_api.adapter import BrainDirectApiAdapter
from brain_research.config import Settings


def test_api_get_retries_on_404_for_simulations_endpoint() -> None:
    """_api_get must retry on 404 when querying /simulations/{id} to tolerate eventual consistency."""
    settings = Settings(
        wqb_api_base_url="https://api.worldquantbrain.com",
        wqb_email="user@example.com",
        wqb_password="password",
    )
    adapter = BrainDirectApiAdapter(settings=settings)

    mock_client = MagicMock()
    # First response: 404 Not Found
    resp_404 = MagicMock(spec=httpx.Response)
    resp_404.status_code = 404
    resp_404.text = '{"detail": "Not found."}'

    # Second response: 200 OK
    resp_200 = MagicMock(spec=httpx.Response)
    resp_200.status_code = 200
    resp_200.json.return_value = {"status": "RUNNING", "id": "sim-123"}

    mock_client.get.side_effect = [resp_404, resp_200]

    result = adapter._api_get(mock_client, "/simulations/sim-123")
    assert result == {"status": "RUNNING", "id": "sim-123"}
    assert mock_client.get.call_count == 2
