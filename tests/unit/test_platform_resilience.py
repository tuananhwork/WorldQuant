from unittest.mock import MagicMock, patch

import httpx

from brain_research.adapters.direct_api import BrainDirectApiAdapter
from brain_research.config import Settings
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models_core import SubmissionStatus
from brain_research.domain.models_execution import SubmissionRequest


def test_config_resilience_defaults(monkeypatch):
    monkeypatch.delenv("WQB_SUBMIT_DELAY_SECONDS", raising=False)
    monkeypatch.delenv("WQB_SIMULATION_MATRIX", raising=False)
    s = Settings(_env_file=None)
    assert s.wqb_submit_delay_seconds >= 30.0
    regions = [m.get("region") for m in s.wqb_simulation_matrix]
    assert all(r == "USA" for r in regions)
    univs = [m.get("universe") for m in s.wqb_simulation_matrix]
    assert "TOP3000" in univs
    assert "TOP1000" in univs
    assert "TOP500" in univs
    assert "TOP200" in univs


def test_rate_limit_retry_after_handling():
    s = Settings(wqb_cookie_string="mock_cookie=1")
    memory = ResearchMemory()
    mock_http = MagicMock()
    adapter = BrainDirectApiAdapter(s, http_client=mock_http, research_memory=memory)

    mock_client = MagicMock()
    req = MagicMock()
    resp_429 = httpx.Response(
        429,
        headers={"Retry-After": "1"},
        json={"message": "API rate limit exceeded"},
        request=req,
    )
    resp_200 = httpx.Response(200, json={"status": "OK"}, request=req)

    mock_client.get.side_effect = [resp_429, resp_200]

    with patch("time.sleep") as mock_sleep:
        res = adapter._api_get(mock_client, "/test-rate")
        assert res == {"status": "OK"}
        mock_sleep.assert_called_once_with(1.0)


def test_correlation_feedback_ingestion_on_403():
    s = Settings(wqb_cookie_string="mock_cookie=1")
    memory = ResearchMemory()
    mock_http = MagicMock()
    adapter = BrainDirectApiAdapter(
        s, http_client=mock_http, submit_delay_seconds=0.0, research_memory=memory
    )

    req = MagicMock()
    resp_201 = httpx.Response(
        201, headers={"Location": "/sims/123"}, json={}, request=req
    )
    resp_403 = httpx.Response(
        403,
        json={
            "is": {
                "checks": [
                    {"name": "SELF_CORRELATION", "result": "FAIL", "value": 0.85}
                ],
                "selfCorrelated": {
                    "records": [
                        [
                            "alpha_os_999",
                            None,
                            "EQUITY",
                            "USA",
                            "TOP3000",
                            0.85,
                            1.5,
                            0.1,
                            0.1,
                            1.2,
                            0.001,
                        ]
                    ]
                },
            }
        },
        request=req,
    )

    with patch.object(adapter, "_api_post", side_effect=[resp_201, resp_403]):
        with patch.object(
            adapter,
            "_fetch_alpha_details",
            return_value={"stage": "IS", "status": "UNSUBMITTED"},
        ):
            sub_req = SubmissionRequest(
                operation_key="test-sub-corr",
                candidate_id="cand_new_123",
                candidate_fingerprint="fp_new_123",
                evidence_refs=["ev_123"],
                alpha_id="alpha_cand_123",
                policy_version="test",
                expression="returns",
            )
            record = adapter.submit(sub_req)
            assert record.status == SubmissionStatus.FAILED

            assert len(memory.known_correlations) >= 1
            last_corr = memory.known_correlations[-1]
            assert last_corr.get("correlated_alpha_id") == "alpha_os_999"
            assert last_corr.get("max_correlation") == 0.85
