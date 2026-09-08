"""Unit tests for ApiRatePacer and rate-limiting enhancements."""

import threading
import time

import httpx

from brain_research.adapters.direct_api import ApiRatePacer, BrainDirectApiAdapter
from brain_research.config import Settings


def test_api_rate_pacer_pacing_between_requests(monkeypatch):
    """Verify ApiRatePacer enforces minimum interval between calls."""
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    pacer = ApiRatePacer(min_interval=0.05, hourly_limit=1800)
    timestamps = []

    def worker():
        for _ in range(3):
            pacer.acquire()
            timestamps.append(time.monotonic())

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    sorted_ts = sorted(timestamps)
    diffs = [sorted_ts[i] - sorted_ts[i - 1] for i in range(1, len(sorted_ts))]
    assert len(diffs) == 5
    assert all(d >= 0.035 for d in diffs)


def test_api_rate_pacer_trigger_pause_with_jitter():
    """Verify trigger_pause pauses subsequent threads with jitter."""
    pacer = ApiRatePacer(min_interval=0.01, hourly_limit=1800)
    wait = pacer.trigger_pause(retry_after=0.1)
    assert wait >= 0.1 + 0.5

    now = time.monotonic()
    assert pacer._pause_until >= now + 0.5


def test_retry_after_seconds_defaults():
    """Verify _retry_after_seconds fallback behavior."""
    resp_with_header = httpx.Response(429, headers={"Retry-After": "15"})
    assert BrainDirectApiAdapter._retry_after_seconds(resp_with_header) == 15.0

    resp_no_header = httpx.Response(429)
    # Outside pytest it defaults to 30.0, inside test environment with PYTEST_CURRENT_TEST it defaults to 0.01
    val = BrainDirectApiAdapter._retry_after_seconds(resp_no_header, default=30.0)
    assert val in (30.0, 0.01)


def test_direct_api_adapter_rate_pacer_initialization():
    """Verify BrainDirectApiAdapter initializes with ApiRatePacer using config."""
    s = Settings(
        wqb_api_min_request_interval_seconds=0.5,
        wqb_api_hourly_rate_limit=1200,
    )
    adapter = BrainDirectApiAdapter(s)
    assert hasattr(adapter, "_rate_pacer")
    assert adapter._rate_pacer._min_interval == 0.5
    assert adapter._rate_pacer._hourly_limit == 1200
