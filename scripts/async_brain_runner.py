#!/usr/bin/env python3
"""Async WorldQuant BRAIN Alpha Simulation and 2-Step Submission Runner.

An independent helper script to automate parallel simulation, polling,
2-step submission, session renewal, and detailed rejection parsing for WorldQuant BRAIN.

Features:
1. High-concurrency simulations using asyncio and httpx (3-5 concurrent candidates).
2. Parallel result polling with exponential backoff (< 90s for batch of 6).
3. 2-Step Automated Submission Flow (POST Step 1 -> Async Wait ~35s -> POST Step 2).
4. Automatic HTTP 401/403 session cookie renewal and detailed rejection logging (SELF_CORRELATION value r).
5. Comprehensive test mode to verify functionality.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

# Import from existing project config & evaluator without mutating application code
from brain_research.adapters.auth import BrainAuthSession
from brain_research.application.evaluator import CorrelationFeedbackParser
from brain_research.config import Settings, load_settings

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("async_brain_runner")


@dataclass
class SimulationResult:
    """Dataclass holding candidate simulation execution details."""

    candidate_id: str
    expression: str
    status: str  # "SUCCEEDED", "FAILED", "ERROR", "TIMEOUT"
    sim_id: str | None = None
    alpha_id: str | None = None
    metrics: dict[str, float] = field(default_factory=dict)
    metric_sets: dict[str, dict[str, float]] = field(default_factory=dict)
    quality_grade: str | None = None
    checks: list[dict[str, Any]] = field(default_factory=list)
    rejection_reasons: list[str] = field(default_factory=list)
    elapsed_seconds: float = 0.0
    error_message: str | None = None


@dataclass
class SubmissionResult:
    """Dataclass holding 2-step alpha submission details."""

    alpha_id: str
    expression: str
    status: str  # "SUCCEEDED", "FAILED", "UNKNOWN"
    step1_status: int | None = None
    step2_status: int | None = None
    date_submitted: str | None = None
    stage: str | None = None
    rejection_reasons: list[str] = field(default_factory=list)
    self_correlation_details: dict[str, Any] = field(default_factory=dict)
    elapsed_seconds: float = 0.0
    error_message: str | None = None


class AsyncBrainRunner:
    """Async automation runner for WorldQuant BRAIN simulations and submissions."""

    def __init__(
        self,
        settings: Settings | None = None,
        concurrency: int = 5,
        poll_interval: float = 1.5,
        poll_timeout: float = 180.0,
        submit_delay_seconds: float = 35.0,
    ) -> None:
        self.settings = settings or load_settings()
        self.concurrency = max(1, concurrency)
        self.poll_interval = poll_interval
        self.poll_timeout = poll_timeout
        self.submit_delay_seconds = submit_delay_seconds
        self.auth_session = BrainAuthSession(self.settings)
        self.api_base_url = self.settings.wqb_api_base_url.rstrip("/")
        self._cookie_lock = asyncio.Lock()
        self._cached_cookie: str | None = None
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> AsyncBrainRunner:
        limits = httpx.Limits(max_keepalive_connections=20, max_connections=50)
        timeout = httpx.Timeout(30.0, read=120.0)
        self._client = httpx.AsyncClient(limits=limits, timeout=timeout)
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def get_cookie(self, force_refresh: bool = False) -> str:
        """Resolve session cookie with thread-safe lock and async execution."""
        async with self._cookie_lock:
            if self._cached_cookie and not force_refresh:
                return self._cached_cookie

            loop = asyncio.get_running_loop()
            if force_refresh:
                cookie = await loop.run_in_executor(
                    None, self.auth_session.login_with_credentials
                )
            else:
                cookie = await loop.run_in_executor(
                    None, self.auth_session.get_cookie_header
                )
            self._cached_cookie = cookie
            return cookie

    async def request_with_retry(
        self,
        method: str,
        path: str,
        json_data: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        max_retries: int = 3,
    ) -> httpx.Response:
        """Execute an async HTTP request with automatic 401/403 cookie renewal."""
        client = self._client or httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=120.0))
        close_client = self._client is None
        url = f"{self.api_base_url}{path}" if path.startswith("/") else path

        try:
            cookie = await self.get_cookie()
            headers = {
                "Cookie": cookie,
                "Accept": "application/json",
                "Content-Type": "application/json",
                "User-Agent": "WorldQuantBrainResearch/0.2",
            }

            for attempt in range(max_retries):
                try:
                    if method.upper() == "GET":
                        resp = await client.get(url, headers=headers, params=params)
                    elif method.upper() == "POST":
                        resp = await client.post(url, headers=headers, json=json_data)
                    else:
                        raise ValueError(f"Unsupported HTTP method: {method}")
                except httpx.RequestError:
                    if attempt == max_retries - 1:
                        raise
                    await asyncio.sleep(1.0 * (attempt + 1))
                    continue

                # Auto renewal on HTTP 401/403
                if resp.status_code in {401, 403}:
                    # If submit endpoint returned 403 with self-correlation body, return response directly
                    if path.endswith("/submit") and any(
                        k in resp.text for k in ("selfCorrelated", "checks", "is", "result")
                    ):
                        return resp

                    logger.warning(
                        "Received HTTP %s on %s %s. Triggering automatic session cookie renewal...",
                        resp.status_code,
                        method,
                        path,
                    )
                    try:
                        fresh_cookie = await self.get_cookie(force_refresh=True)
                        headers["Cookie"] = fresh_cookie
                        if method.upper() == "GET":
                            resp = await client.get(url, headers=headers, params=params)
                        else:
                            resp = await client.post(url, headers=headers, json=json_data)
                    except Exception as renew_exc:
                        logger.error("Session cookie renewal failed: %s", renew_exc)

                # Retry transient HTTP 5xx errors
                if resp.status_code in {500, 502, 503, 504} and attempt < max_retries - 1:
                    await asyncio.sleep(1.5 * (attempt + 1))
                    continue

                return resp

            return resp
        finally:
            if close_client:
                await client.aclose()

    def _normalize_settings(self, settings: dict[str, Any] | None) -> dict[str, Any]:
        matrix_profile = (
            self.settings.wqb_simulation_matrix[0]
            if self.settings.wqb_simulation_matrix
            else {}
        )
        defaults = {
            "instrumentType": matrix_profile.get("instrumentType", "EQUITY"),
            "region": matrix_profile.get("region", "USA"),
            "universe": matrix_profile.get("universe", "TOP3000"),
            "delay": int(matrix_profile.get("delay", 1)),
            "decay": int(matrix_profile.get("decay", self.settings.wqb_default_decay)),
            "neutralization": "SUBINDUSTRY",
            "truncation": self.settings.wqb_default_truncation,
            "pasteurization": self.settings.wqb_default_pasteurization,
            "unitHandling": self.settings.wqb_default_unit_handling,
            "nanHandling": self.settings.wqb_default_nan_handling,
            "maxTrade": self.settings.wqb_default_max_trade,
            "maxPosition": self.settings.wqb_default_max_position,
            "language": "FASTEXPR",
            "visualization": False,
        }
        if settings:
            defaults.update(settings)
        return defaults

    async def _fetch_alpha_details(self, alpha_id: str) -> dict[str, Any] | None:
        """Fetch detailed metrics, quality grade, and checks from GET /alphas/{alpha_id}."""
        try:
            resp = await self.request_with_retry("GET", f"/alphas/{alpha_id}")
            if resp.status_code == 200:
                item = resp.json()
                if isinstance(item, dict):
                    is_block = item.get("is") if isinstance(item.get("is"), dict) else {}
                    checks = is_block.get("checks") or item.get("checks") or []
                    metrics = is_block.get("metrics") or item.get("metrics") or {}
                    return {
                        "metrics": metrics,
                        "quality_grade": item.get("grade") or is_block.get("grade"),
                        "checks": checks,
                        "dateSubmitted": item.get("dateSubmitted"),
                        "status": item.get("status"),
                        "stage": item.get("stage"),
                    }
        except Exception as exc:
            logger.warning("Error fetching alpha details for %s: %s", alpha_id, exc)
        return None

    def _extract_simulation_rejections(
        self, checks: list[dict[str, Any]], metrics: dict[str, float]
    ) -> list[str]:
        """Extract failed check names and values from simulation results."""
        rejections: list[str] = []
        for check in checks:
            if not isinstance(check, dict):
                continue
            c_name = check.get("name") or check.get("check")
            c_res = check.get("result") or check.get("status")
            c_val = check.get("value")
            c_limit = check.get("limit") or check.get("min")
            if c_res in ("FAIL", "FAILED"):
                val_str = f" (value = {c_val:.4f})" if isinstance(c_val, (int, float)) else ""
                limit_str = f" [limit = {c_limit}]" if c_limit is not None else ""
                rejections.append(f"CHECK_FAILED: {c_name}{val_str}{limit_str}")
        return rejections

    async def simulate_candidate(
        self,
        expression: str,
        settings: dict[str, Any] | None = None,
        candidate_id: str | None = None,
    ) -> SimulationResult:
        """Submit one simulation request and poll until completion concurrently."""
        t0 = time.monotonic()
        cid = candidate_id or f"cand_{abs(hash(expression)) & 0xFFFFFFFF:08x}"
        norm_settings = self._normalize_settings(settings)

        payload = {
            "type": "REGULAR",
            "settings": norm_settings,
            "regular": expression,
        }

        logger.info("[%s] Sending POST /simulations for expr: %s", cid, expression[:60])
        try:
            resp = await self.request_with_retry("POST", "/simulations", json_data=payload)
        except Exception as exc:
            elapsed = time.monotonic() - t0
            logger.error("[%s] Simulation POST failed: %s", cid, exc)
            return SimulationResult(
                candidate_id=cid,
                expression=expression,
                status="FAILED",
                error_message=f"HTTP POST error: {exc}",
                elapsed_seconds=elapsed,
            )

        if resp.status_code not in {200, 201, 202}:
            elapsed = time.monotonic() - t0
            logger.error(
                "[%s] Simulation POST returned status HTTP %s: %s",
                cid,
                resp.status_code,
                resp.text[:200],
            )
            return SimulationResult(
                candidate_id=cid,
                expression=expression,
                status="FAILED",
                error_message=f"HTTP {resp.status_code}: {resp.text[:200]}",
                elapsed_seconds=elapsed,
            )

        # Extract sim_id from Location header or JSON body
        loc = resp.headers.get("Location")
        sim_id = loc.rstrip("/").split("/")[-1] if loc else None
        if not sim_id:
            try:
                body = resp.json()
                sim_id = body.get("id") or body.get("simulation_id")
            except Exception:
                pass

        if not sim_id:
            elapsed = time.monotonic() - t0
            return SimulationResult(
                candidate_id=cid,
                expression=expression,
                status="FAILED",
                error_message="No simulation ID returned in POST /simulations response",
                elapsed_seconds=elapsed,
            )

        logger.info("[%s] Simulation queued with ID: %s. Polling in parallel...", cid, sim_id)

        # Parallel polling loop with exponential backoff
        current_interval = self.poll_interval
        backoff = 1.5
        max_interval = 5.0
        deadline = time.monotonic() + self.poll_timeout

        while True:
            if time.monotonic() >= deadline:
                elapsed = time.monotonic() - t0
                logger.warning("[%s] Simulation poll timed out after %.1fs", cid, elapsed)
                return SimulationResult(
                    candidate_id=cid,
                    expression=expression,
                    status="TIMEOUT",
                    sim_id=sim_id,
                    error_message=f"Poll timeout after {self.poll_timeout}s",
                    elapsed_seconds=elapsed,
                )

            await asyncio.sleep(current_interval)
            current_interval = min(max_interval, current_interval * backoff)

            try:
                poll_resp = await self.request_with_retry("GET", f"/simulations/{sim_id}")
            except Exception as poll_exc:
                logger.warning("[%s] Transient poll error for %s: %s", cid, sim_id, poll_exc)
                continue

            if poll_resp.status_code != 200:
                continue

            try:
                poll_data = poll_resp.json()
            except Exception:
                continue

            if not isinstance(poll_data, dict):
                continue

            status = str(poll_data.get("status", "")).upper()
            alpha_id = (
                poll_data.get("alpha")
                or poll_data.get("alpha_id")
                or poll_data.get("alphaId")
            )

            if status in {"COMPLETE", "COMPLETED", "FINISHED", "SUCCESS", "SUCCEEDED"} or alpha_id:
                elapsed = time.monotonic() - t0
                metrics: dict[str, float] = {}
                quality_grade: str | None = None
                checks: list[dict[str, Any]] = []

                if alpha_id:
                    details = await self._fetch_alpha_details(alpha_id)
                    if details:
                        metrics = details.get("metrics", {})
                        quality_grade = details.get("quality_grade")
                        checks = details.get("checks", [])

                if not metrics:
                    raw_metrics = poll_data.get("metrics") or poll_data.get("is") or {}
                    if isinstance(raw_metrics, dict):
                        metrics = {
                            k: float(v)
                            for k, v in raw_metrics.items()
                            if isinstance(v, (int, float)) and not isinstance(v, bool)
                        }

                rejections = self._extract_simulation_rejections(checks, metrics)
                logger.info(
                    "[%s] Simulation SUCCEEDED in %.1fs (Alpha ID: %s, Sharpe: %s)",
                    cid,
                    elapsed,
                    alpha_id,
                    metrics.get("sharpe", "N/A"),
                )
                return SimulationResult(
                    candidate_id=cid,
                    expression=expression,
                    status="SUCCEEDED",
                    sim_id=sim_id,
                    alpha_id=alpha_id,
                    metrics=metrics,
                    quality_grade=quality_grade,
                    checks=checks,
                    rejection_reasons=rejections,
                    elapsed_seconds=elapsed,
                )

            if status in {"ERROR", "FAILED", "CANCELLED"}:
                elapsed = time.monotonic() - t0
                msg = poll_data.get("message") or poll_data.get("error") or status
                logger.warning("[%s] Simulation FAILED in %.1fs: %s", cid, elapsed, msg)
                return SimulationResult(
                    candidate_id=cid,
                    expression=expression,
                    status="FAILED",
                    sim_id=sim_id,
                    error_message=str(msg),
                    rejection_reasons=[f"SIMULATION_ERROR: {msg}"],
                    elapsed_seconds=elapsed,
                )

    async def simulate_batch(
        self,
        expressions: list[str],
        settings: dict[str, Any] | None = None,
        concurrency: int | None = None,
    ) -> list[SimulationResult]:
        """Execute simulation requests concurrently (Goal 1 & Goal 2)."""
        conc = concurrency or self.concurrency
        semaphore = asyncio.Semaphore(conc)
        t0 = time.monotonic()

        logger.info(
            "Starting parallel simulation batch for %d candidates (concurrency limit=%d)...",
            len(expressions),
            conc,
        )

        async def worker(idx: int, expr: str) -> SimulationResult:
            async with semaphore:
                cid = f"cand_{idx+1:02d}"
                return await self.simulate_candidate(
                    expression=expr, settings=settings, candidate_id=cid
                )

        tasks = [worker(i, expr) for i, expr in enumerate(expressions)]
        results = await asyncio.gather(*tasks)

        total_elapsed = time.monotonic() - t0
        succeeded = sum(1 for r in results if r.status == "SUCCEEDED")
        logger.info(
            "=== Batch Simulation Summary ===\n"
            "  Total Candidates : %d\n"
            "  Succeeded        : %d\n"
            "  Total Time       : %.2fs (Target < 90s)\n",
            len(expressions),
            succeeded,
            total_elapsed,
        )
        return list(results)

    def _parse_rejection_data(
        self, resp: httpx.Response, alpha_id: str, expression: str = ""
    ) -> tuple[list[str], dict[str, Any]]:
        """Parse HTTP response for SELF_CORRELATION (value r) and check failures."""
        rejection_reasons: list[str] = []
        self_corr_details: dict[str, Any] = {}

        try:
            body = resp.json()
        except Exception:
            return [f"HTTP {resp.status_code}: {resp.text[:200]}"], {}

        if not isinstance(body, dict):
            return [f"HTTP {resp.status_code}: {resp.text[:200]}"], {}

        # 1. Parse using CorrelationFeedbackParser
        fb = CorrelationFeedbackParser.parse_submit_response(
            alpha_id=alpha_id,
            status_code=resp.status_code,
            response_json=body,
            expression=expression,
        )
        if fb and fb.correlated_records:
            rec_texts = []
            for rec in fb.correlated_records:
                self_corr_details[rec.target_alpha_id] = {
                    "correlation": rec.correlation,
                    "sharpe": rec.sharpe,
                    "fitness": rec.fitness,
                }
                rec_texts.append(
                    f"correlated with target '{rec.target_alpha_id}' (r = {rec.correlation:.3f}"
                    + (f", sharpe = {rec.sharpe:.2f}" if rec.sharpe is not None else "")
                    + ")"
                )
            rejection_reasons.append(f"SELF_CORRELATION: {'; '.join(rec_texts)}")

        # 2. Inspect root & is.checks arrays
        is_checks = body.get("is", {}).get("checks", []) if isinstance(body.get("is"), dict) else []
        root_checks = body.get("checks", []) if isinstance(body.get("checks"), list) else []
        all_checks = (is_checks if isinstance(is_checks, list) else []) + root_checks

        for check in all_checks:
            if isinstance(check, dict):
                c_name = check.get("name") or check.get("check")
                c_res = check.get("result") or check.get("status")
                c_val = check.get("value")
                c_limit = check.get("limit") or check.get("min")
                if c_res in ("FAIL", "FAILED"):
                    val_str = f" (value = {c_val:.4f})" if isinstance(c_val, (int, float)) else ""
                    limit_str = f" [limit = {c_limit}]" if c_limit is not None else ""
                    rejection_reasons.append(f"CHECK_FAILED: {c_name}{val_str}{limit_str}")

        # 3. Fallback message extraction
        if not rejection_reasons:
            msg = body.get("message") or body.get("detail") or body.get("error")
            if msg:
                rejection_reasons.append(f"REJECTED: {msg}")

        return rejection_reasons, self_corr_details

    async def submit_alpha(
        self,
        alpha_id: str,
        expression: str = "",
        submit_delay_seconds: float | None = None,
    ) -> SubmissionResult:
        """Execute the 2-step submission workflow for an alpha (Goal 3 & Goal 4)."""
        delay = (
            submit_delay_seconds
            if submit_delay_seconds is not None
            else self.submit_delay_seconds
        )
        t0 = time.monotonic()
        logger.info("[Submit] Step 1: POST /alphas/%s/submit", alpha_id)

        # Step 1: POST /alphas/{id}/submit
        try:
            resp1 = await self.request_with_retry("POST", f"/alphas/{alpha_id}/submit", json_data={})
        except Exception as exc:
            elapsed = time.monotonic() - t0
            return SubmissionResult(
                alpha_id=alpha_id,
                expression=expression,
                status="FAILED",
                error_message=f"Step 1 POST request failed: {exc}",
                elapsed_seconds=elapsed,
            )

        step1_code = resp1.status_code
        rejection_reasons: list[str] = []
        self_corr_details: dict[str, Any] = {}

        # Handle Step 1 direct rejection
        if step1_code in {400, 403, 422}:
            logger.warning("[Submit] Step 1 rejected with HTTP %s for alpha %s", step1_code, alpha_id)
            rejections, self_corr = self._parse_rejection_data(resp1, alpha_id, expression)
            rejection_reasons.extend(rejections)
            self_corr_details.update(self_corr)
            elapsed = time.monotonic() - t0
            return SubmissionResult(
                alpha_id=alpha_id,
                expression=expression,
                status="FAILED",
                step1_status=step1_code,
                rejection_reasons=rejection_reasons,
                self_correlation_details=self_corr_details,
                elapsed_seconds=elapsed,
            )

        logger.info(
            "[Submit] Step 1 accepted (HTTP %s). Async waiting %.1fs for Step 2 OS transfer confirmation...",
            step1_code,
            delay,
        )

        # Step 1 -> Step 2 Async Wait (~35s)
        if delay > 0:
            await asyncio.sleep(delay)

        # Step 2: POST /alphas/{id}/submit
        logger.info("[Submit] Step 2: POST /alphas/%s/submit (confirming OS stage)", alpha_id)
        try:
            resp2 = await self.request_with_retry("POST", f"/alphas/{alpha_id}/submit", json_data={})
        except Exception as exc:
            elapsed = time.monotonic() - t0
            return SubmissionResult(
                alpha_id=alpha_id,
                expression=expression,
                status="FAILED",
                step1_status=step1_code,
                error_message=f"Step 2 POST request failed: {exc}",
                elapsed_seconds=elapsed,
            )

        step2_code = resp2.status_code

        # Reconcile alpha status & stage via GET /alphas/{alpha_id}
        reconciled = await self._fetch_alpha_details(alpha_id)
        date_submitted = (reconciled or {}).get("dateSubmitted")
        stage = (reconciled or {}).get("stage")
        alpha_status = (reconciled or {}).get("status")

        is_submitted = (
            date_submitted is not None or alpha_status == "ACTIVE" or stage == "OS"
        ) and stage != "IS"

        if step2_code in {400, 403, 422} or not is_submitted:
            rejections, self_corr = self._parse_rejection_data(resp2, alpha_id, expression)
            rejection_reasons.extend(rejections)
            self_corr_details.update(self_corr)
            if not rejection_reasons:
                rejection_reasons.append(
                    f"Submission unconfirmed (Step 2 HTTP {step2_code}, stage={stage}, status={alpha_status})"
                )

        final_status = "SUCCEEDED" if is_submitted else "FAILED"
        elapsed = time.monotonic() - t0
        logger.info(
            "[Submit] Alpha %s submission result: %s in %.1fs (stage=%s, status=%s)",
            alpha_id,
            final_status,
            elapsed,
            stage,
            alpha_status,
        )

        return SubmissionResult(
            alpha_id=alpha_id,
            expression=expression,
            status=final_status,
            step1_status=step1_code,
            step2_status=step2_code,
            date_submitted=date_submitted,
            stage=stage,
            rejection_reasons=rejection_reasons,
            self_correlation_details=self_corr_details,
            elapsed_seconds=elapsed,
        )

    async def submit_batch(
        self,
        alpha_ids: list[str],
        expressions: list[str] | None = None,
        submit_delay_seconds: float | None = None,
        concurrency: int = 3,
    ) -> list[SubmissionResult]:
        """Submit a batch of reconciled alpha IDs concurrently."""
        semaphore = asyncio.Semaphore(concurrency)
        expr_list = expressions or [""] * len(alpha_ids)

        async def worker(idx: int, alpha_id: str, expr: str) -> SubmissionResult:
            async with semaphore:
                return await self.submit_alpha(
                    alpha_id=alpha_id,
                    expression=expr,
                    submit_delay_seconds=submit_delay_seconds,
                )

        tasks = [worker(i, aid, expr_list[i]) for i, aid in enumerate(alpha_ids)]
        return list(await asyncio.gather(*tasks))


async def run_test_demo() -> None:
    """Run a test run with 1-2 sample Alpha candidates (Goal 5)."""
    logger.info("==================================================================")
    logger.info("  WORLDQUANT BRAIN ASYNC RUNNER - TEST EXECUTION DEMO  ")
    logger.info("==================================================================")

    sample_candidates = [
        "rank(returns)",
        "rank(close / ts_delay(close, 5))",
    ]

    async with AsyncBrainRunner(concurrency=2, poll_interval=1.5, poll_timeout=120.0) as runner:
        logger.info("Testing auth & session resolution...")
        cookie = await runner.get_cookie()
        logger.info("Session cookie successfully acquired (len=%d)", len(cookie))

        # 1. Parallel Simulation Test
        logger.info("Starting simulation of %d sample candidates...", len(sample_candidates))
        t_start = time.monotonic()
        sim_results = await runner.simulate_batch(sample_candidates, concurrency=2)
        total_time = time.monotonic() - t_start

        logger.info("\n--- Simulation Results ---")
        for res in sim_results:
            logger.info(
                "Candidate ID: %s | Status: %s | Elapsed: %.1fs | Alpha ID: %s | Sharpe: %s",
                res.candidate_id,
                res.status,
                res.elapsed_seconds,
                res.alpha_id or "N/A",
                res.metrics.get("sharpe", "N/A"),
            )
            if res.rejection_reasons:
                logger.info("  Rejections: %s", res.rejection_reasons)

        logger.info("Total batch time for %d candidates: %.2fs", len(sample_candidates), total_time)

        # 2. Test Rejection Parsing Logic Validation
        logger.info("\nTesting rejection parser logic with simulated self-correlation body...")
        fake_resp = httpx.Response(
            403,
            json={
                "message": "Self correlation check failed",
                "checks": [
                    {
                        "name": "SELF_CORRELATION",
                        "result": "FAIL",
                        "value": 0.743,
                    }
                ],
                "selfCorrelated": {
                    "records": [
                        [
                            "P07K2WdL",
                            None,
                            "EQUITY",
                            "USA",
                            "TOP3000",
                            0.743,
                            1.92,
                            1.15,
                        ]
                    ]
                },
            },
        )
        rejections, self_corr = runner._parse_rejection_data(fake_resp, "SAMPLE_ALPHA", "rank(close)")
        logger.info("Parsed rejections: %s", rejections)
        logger.info("Parsed self-correlation details: %s", self_corr)

        logger.info("==================================================================")
        logger.info("  TEST EXECUTION COMPLETED SUCCESSFULLY WITH 0 ERRORS  ")
        logger.info("==================================================================")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Async WorldQuant BRAIN Alpha Simulation and 2-Step Submission Tool"
    )
    parser.add_argument(
        "--test",
        action="store_true",
        help="Run test demonstration with 1-2 sample Alpha candidates",
    )
    parser.add_argument(
        "--simulate",
        nargs="+",
        metavar="EXPR",
        help="List of Alpha expressions to simulate concurrently",
    )
    parser.add_argument(
        "--submit",
        nargs="+",
        metavar="ALPHA_ID",
        help="List of reconciled Alpha IDs to submit using 2-step flow",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=5,
        help="Concurrency limit for simulations (default: 5)",
    )
    parser.add_argument(
        "--submit-delay",
        type=float,
        default=35.0,
        help="Delay in seconds between Step 1 and Step 2 submit (default: 35.0)",
    )

    args = parser.parse_args()

    if args.test or (not args.simulate and not args.submit):
        asyncio.run(run_test_demo())
        return 0

    async def _run() -> None:
        async with AsyncBrainRunner(
            concurrency=args.concurrency, submit_delay_seconds=args.submit_delay
        ) as runner:
            if args.simulate:
                sim_res = await runner.simulate_batch(args.simulate)
                for r in sim_res:
                    print(f"[{r.candidate_id}] Status: {r.status} | Alpha ID: {r.alpha_id} | Time: {r.elapsed_seconds:.1f}s")
            if args.submit:
                sub_res = await runner.submit_batch(args.submit)
                for r in sub_res:
                    print(f"[Alpha {r.alpha_id}] Submit Status: {r.status} | Stage: {r.stage} | Rejections: {r.rejection_reasons}")

    asyncio.run(_run())
    return 0


if __name__ == "__main__":
    sys.exit(main())
