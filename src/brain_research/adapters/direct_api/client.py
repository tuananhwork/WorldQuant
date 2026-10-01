"""HTTP client session, authentication cookies, CSRF, and rate pacing for WorldQuant Brain API."""

from __future__ import annotations

import logging
import os
import random
import threading
import time

logger = logging.getLogger(__name__)

class ApiRatePacer:
    """Thread-safe client-side rate pacer combining a leaky bucket (minimum inter-request interval),
    a token bucket (hourly sustained limit), and global backoff synchronization with jitter."""

    def __init__(
        self,
        min_interval: float = 0.4,
        hourly_limit: int = 1800,
    ) -> None:
        self._lock = threading.Lock()
        self._min_interval = max(0.0, float(min_interval))
        self._hourly_limit = max(1, int(hourly_limit))
        self._refill_rate = self._hourly_limit / 3600.0
        self._tokens = float(self._hourly_limit)
        self._last_token_refill = time.monotonic()
        self._last_request_time = 0.0
        self._pause_until = 0.0
        self._last_handled_thread_id: int | None = None

    def trigger_pause(self, retry_after: float) -> float:
        """Broadcast a global pause across all threads upon encountering HTTP 429, adding jitter."""
        with self._lock:
            now = time.monotonic()
            jitter = random.uniform(0.5, 2.0)
            wait = max(0.0, float(retry_after)) + jitter
            self._pause_until = max(self._pause_until, now + wait)
            self._last_handled_thread_id = threading.get_ident()
            return wait

    def acquire(self) -> None:
        """Enforce rate limits: check global pause, refill token bucket, check token count and min_interval.
        Sleeps proactively for small slices if required before dispatching an HTTP request."""
        if (
            self._min_interval <= 0 and self._hourly_limit >= 100_000
        ) or "PYTEST_CURRENT_TEST" in os.environ:
            return

        while True:
            sleep_duration = 0.0
            with self._lock:
                now = time.monotonic()
                current_thread = threading.get_ident()
                is_retrying_thread = self._last_handled_thread_id == current_thread

                # 1. Check global pause window (bypassed by thread already executing the 429 backoff)
                if self._pause_until > now:
                    if not is_retrying_thread:
                        sleep_duration = max(sleep_duration, self._pause_until - now)

                if sleep_duration <= 0.0:
                    # 2. Refill tokens
                    elapsed_tokens = now - self._last_token_refill
                    if elapsed_tokens > 0:
                        self._tokens = min(
                            float(self._hourly_limit),
                            self._tokens + elapsed_tokens * self._refill_rate,
                        )
                        self._last_token_refill = now

                    # 3. Check token bucket
                    if self._tokens < 1.0:
                        deficit = 1.0 - self._tokens
                        token_wait = deficit / self._refill_rate
                        sleep_duration = max(sleep_duration, min(token_wait, 1.0))

                    # 4. Check minimum interval between requests
                    if self._last_request_time > 0 and not is_retrying_thread:
                        elapsed_req = now - self._last_request_time
                        if elapsed_req < self._min_interval:
                            sleep_duration = max(
                                sleep_duration, self._min_interval - elapsed_req
                            )

                if sleep_duration <= 0.0:
                    self._tokens = max(0.0, self._tokens - 1.0)
                    self._last_request_time = time.monotonic()
                    if is_retrying_thread:
                        self._last_handled_thread_id = None
                    return

            time.sleep(sleep_duration)

    def reset(self) -> None:
        with self._lock:
            self._pause_until = 0.0
            self._last_handled_thread_id = None


class _PoolRateLimiter:
    """Coordinates exponential backoff across all worker slots upon encountering 429."""

    def __init__(
        self, initial_backoff: float = 30.0, max_backoff: float = 120.0
    ) -> None:
        if "PYTEST_CURRENT_TEST" in os.environ:
            initial_backoff = min(initial_backoff, 0.05)
            max_backoff = min(max_backoff, 0.2)
        else:
            initial_backoff = max(30.0, initial_backoff)
            max_backoff = max(initial_backoff, max_backoff)
        self._lock = threading.Lock()
        self._pause_until: float = 0.0
        self._backoff: float = initial_backoff
        self._initial_backoff: float = initial_backoff
        self._max_backoff: float = max_backoff

    def wait_if_paused(self) -> None:
        with self._lock:
            pause_until = self._pause_until
        now = time.monotonic()
        if pause_until > now:
            time.sleep(pause_until - now)

    def trigger_rate_limit(self) -> float:
        with self._lock:
            now = time.monotonic()
            wait = self._backoff
            self._pause_until = max(self._pause_until, now + wait)
            self._backoff = min(self._max_backoff, self._backoff * 2.0)
            return wait

    def reset(self) -> None:
        with self._lock:
            self._backoff = self._initial_backoff


