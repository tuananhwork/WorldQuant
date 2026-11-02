"""Service run loop: _is_hard_block_token, _is_transient_infrastructure_failure, _hard_block_reason, _RunLoopExecution."""

from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from brain_research.application.planner import (
    select_optimal_universe,
)
from brain_research.application.tracing_core import LangfuseTracer
from brain_research.application.tracing_kpis import experiment_kpis, kpi_headline
from brain_research.application.universe_outcomes import profile_outcomes
from brain_research.domain.models import CandidateExperiment
from brain_research.domain.models_core import INFRASTRUCTURE_FAILURE_REASON, RunStatus
from brain_research.domain.run_state import GraphStateModel
from brain_research.persistence.checkpoint import prune_previous_run_checkpoints
from brain_research.persistence.runtime import (
    PauseControl,
    QuotaGuard,
)

if TYPE_CHECKING:
    from brain_research.application.service import AutonomousRunService

logger = logging.getLogger(__name__)


_HARD_BLOCK_REASONS = frozenset(
    {
        "EMERGENCY_STOP",
        "DAILY_QUOTA_EXHAUSTED",
        "BROWSER_CONTRACT",
        "SUBMIT_CONTRACT_UNVERIFIED",
        "BUDGET_EXCEEDED",
        "RESULT_IDENTITY_MISMATCH",
    }
)


_HARD_BLOCK_MARKERS = ("_AUTH_REQUIRED", "_RATE_LIMITED", "BUDGET_EXCEEDED")


def _is_hard_block_token(token: str) -> bool:
    return token in _HARD_BLOCK_REASONS or any(
        marker in token for marker in _HARD_BLOCK_MARKERS
    )


def _is_transient_infrastructure_failure(result: GraphStateModel) -> bool:
    """True when a FAILED cycle ended on a provider/network error that may clear itself."""
    if result.status != RunStatus.FAILED:
        return False
    for event in result.audit_events or []:
        payload = (
            event.get("payload")
            if isinstance(event, dict)
            else getattr(event, "payload", None)
        ) or {}
        if payload.get("reason") == INFRASTRUCTURE_FAILURE_REASON:
            return True
    return False


def _hard_block_reason(result: GraphStateModel) -> str | None:
    """Return the hard-stop reason of a BLOCKED cycle, or None when it is soft."""

    for event in result.audit_events or []:
        if isinstance(event, dict):
            payload = event.get("payload") or {}
            event_type = str(event.get("event_type") or "")
        else:
            payload = getattr(event, "payload", None) or {}
            event_type = str(getattr(event, "event_type", "") or "")
        reason = str(payload.get("reason") or "")
        for token in (reason, event_type):
            if token and _is_hard_block_token(token):
                return token
    summary = result.terminal_summary
    if summary is not None and _is_hard_block_token(summary.terminal_reason):
        return summary.terminal_reason
    return None


class _RunLoopExecution:
    """Method-object form of `AutonomousRunService.run_loop`: locals become attributes, phases become methods."""

    def __init__(
        self, owner: "AutonomousRunService", *, lane: int | None = None
    ) -> None:
        self.owner = owner
        # `lane is None` is the top-level entry; an int marks a worker of a parallel dispatch.
        self.is_lane_worker = lane is not None
        self.lane = lane or 0
        self.index = 0
        self.consecutive_soft_blocks = 0
        self.consecutive_infra_failures = 0

    def _duration_budget_exhausted(self) -> bool | None:
        """Stop when the run duration budget is spent."""
        self.elapsed = (
            datetime.now(timezone.utc) - self.run_started_at
        ).total_seconds()
        if self.elapsed >= self.owner.settings.research_max_duration_seconds:
            logger.info(
                "Run duration budget exhausted (%.0fs >= %ds); stopping loop "
                "before cycle %d. Raise RESEARCH_MAX_DURATION_SECONDS for longer runs.",
                self.elapsed,
                self.owner.settings.research_max_duration_seconds,
                self.index,
            )
            return True
        return None

    def _daily_quota_exhausted(self) -> bool | None:
        """Stop when the daily simulation quota is spent."""
        self.daily_sim_limit = self.owner.settings.wqb_daily_simulation_limit
        if (
            self.owner.settings.wqb_adapter_mode != "fixture"
            and self.daily_sim_limit > 0
        ):
            self.quota_checker = QuotaGuard(self.owner.engine)
            self.sims_used = self.quota_checker.simulations_used_today()
            if self.sims_used >= self.daily_sim_limit:
                logger.info(
                    "Daily simulation quota exhausted (%d/%d used today); stopping research loop before cycle %d.",
                    self.sims_used,
                    self.daily_sim_limit,
                    self.index,
                )
                return True
        return None

    def _run_cycle(self) -> None:
        """Route the universe and run one harvest cycle."""
        self.submitted_recs: list[Any] = []
        try:
            if hasattr(self.owner, "submission_store") and self.owner.submission_store:
                self.submitted_recs = self.owner.submission_store.list_submitted()
        except Exception as exc:
            logger.debug("Failed to query submitted alphas for loop routing: %s", exc)
        self.chosen_sim_settings = select_optimal_universe(
            matrix_profiles=self.owner.settings.wqb_simulation_matrix,
            submitted_records=self.submitted_recs,
            mode=self.owner.settings.wqb_universe_routing_mode,
            step_index=self.index - 1 + self.lane,
            outcomes=profile_outcomes(self.owner.engine),
        )
        logger.info(
            "🔄 [HARVEST CYCLE %d/%d] Starting research harvest cycle (iteration_id=iteration-%d)...",
            self.index,
            self.iteration_limit,
            self.index,
        )
        self.result = self.owner.run_once(
            source_uris=self.source_uris,
            run_id=self.run_identifier,
            iteration_id=f"iteration-{self.index}",
            simulation_settings=self.chosen_sim_settings,
            started_at=self.run_started_at,
            topic=self.topic,
            prior_experiments=self.accumulated_experiments,
            _sync_os_daily_pnl=self.index == 1 and self.lane == 0,
            _trace_run=False,
        )

    def _prune_checkpoints(self) -> None:
        """Trim earlier runs' checkpoint history so the local database stays small."""
        try:
            result = prune_previous_run_checkpoints(
                self.owner.settings.checkpoints_path,
                keep_last_n=self.owner.settings.research_checkpoint_keep_last_n,
            )
        except Exception as exc:
            logger.warning("Startup checkpoint pruning failed: %s", exc)
            return
        if result is not None and result.checkpoints_deleted:
            logger.info(
                "Pruned %d old checkpoints (%.0f MB reclaimed).",
                result.checkpoints_deleted,
                result.bytes_reclaimed / 1e6,
            )

    def _run_parallel_lanes(self) -> list[GraphStateModel]:
        """Run one research loop per lane concurrently; a failing lane never stops the rest."""
        lanes = self.owner.settings.research_parallel_lanes
        base_run_id = self.run_id or f"run-{uuid4()}"
        self._prune_checkpoints()

        def run_lane(lane: int) -> list[GraphStateModel]:
            return _RunLoopExecution(self.owner, lane=lane).run(
                source_uris=self.source_uris,
                run_id=f"{base_run_id}-lane{lane}",
                max_iterations=self.max_iterations,
                topic=self.topic,
            )

        results: list[GraphStateModel] = []
        failures: list[BaseException] = []
        with ThreadPoolExecutor(max_workers=lanes, thread_name_prefix="lane") as pool:
            futures = [pool.submit(run_lane, lane) for lane in range(lanes)]
            for lane, future in enumerate(futures):
                try:
                    results.extend(future.result())
                except Exception as exc:
                    logger.warning(
                        "Research lane %d stopped on an error: %s", lane, exc
                    )
                    failures.append(exc)
        if failures and not results:
            raise failures[0]
        return results

    def _record_cycle_result(self) -> None:
        """Log the cycle and accumulate its new experiments."""
        self.results.append(self.result)
        logger.info(
            "🏁 [HARVEST CYCLE %d/%d] Cycle completed with status=%s (inner generation=%s, experiments=%d, findings=%d).",
            self.index,
            self.iteration_limit,
            self.result.status.value,
            self.result.iteration_id,
            len(self.result.experiments),
            len(self.result.findings),
        )
        if self.result.experiments:
            self.seen_cids = {
                getattr(e.candidate, "candidate_id", None)
                for e in self.accumulated_experiments
                if getattr(e, "candidate", None)
            }
            for self.exp in self.result.experiments:
                self.cid = (
                    getattr(self.exp.candidate, "candidate_id", None)
                    if getattr(self.exp, "candidate", None)
                    else None
                )
                if not self.cid or self.cid not in self.seen_cids:
                    self.accumulated_experiments.append(self.exp)
                    if self.cid:
                        self.seen_cids.add(self.cid)
                else:
                    # A later cycle's view (e.g. HARVESTED disposition) supersedes the
                    # earlier copy so the next cycles inherit it.
                    self.accumulated_experiments[:] = [
                        self.exp
                        if getattr(prev, "candidate", None) is not None
                        and prev.candidate.candidate_id == self.cid
                        else prev
                        for prev in self.accumulated_experiments
                    ]

    def _stop_after_cycle(self) -> bool | None:
        """Decide from the cycle status whether the loop must stop."""
        if _is_transient_infrastructure_failure(self.result):
            return self._after_infrastructure_failure()
        self.consecutive_infra_failures = 0
        if self.result.status in {
            RunStatus.PAUSED,
            RunStatus.NEEDS_REVIEW,
            RunStatus.UNKNOWN_EXTERNAL_RESULT,
            RunStatus.RATE_LIMITED,
            RunStatus.AUTH_REQUIRED,
            RunStatus.FAILED,
        }:
            return True
        if self.result.status == RunStatus.BLOCKED:
            self.hard_reason = _hard_block_reason(self.result)
            if self.hard_reason is not None:
                logger.info(
                    "Cycle %d blocked by hard gate %s; stopping research loop.",
                    self.index,
                    self.hard_reason,
                )
                return True
            self.consecutive_soft_blocks += 1
            logger.info(
                "Cycle %d soft-blocked (candidate/hypothesis-level, %d/%d consecutive); "
                "continuing to next cycle.",
                self.index,
                self.consecutive_soft_blocks,
                self.owner.settings.research_max_consecutive_soft_blocks,
            )
            if (
                self.consecutive_soft_blocks
                >= self.owner.settings.research_max_consecutive_soft_blocks
            ):
                logger.info(
                    "Reached %d consecutive soft-blocked cycles; stopping loop.",
                    self.consecutive_soft_blocks,
                )
                return True
        else:
            self.consecutive_soft_blocks = 0
        return None

    def _after_infrastructure_failure(self) -> bool | None:
        """Back off and retry a transient provider failure; stop once it persists."""
        self.consecutive_infra_failures += 1
        limit = self.owner.settings.research_max_consecutive_infra_failures
        logger.warning(
            "Cycle %d failed on a transient provider/network error (%d/%d consecutive).",
            self.index,
            self.consecutive_infra_failures,
            limit,
        )
        if self.consecutive_infra_failures >= limit:
            return True
        self._backoff(self.owner.settings.research_infra_failure_backoff_seconds)
        return None

    def _backoff(self, seconds: float) -> None:
        """Sleep in short slices so an emergency stop interrupts the wait."""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline and not self.owner.stop.is_set():
            time.sleep(min(1.0, max(0.0, deadline - time.monotonic())))

    def _run_iteration(self) -> bool:
        """Run one loop iteration; True stops the loop (former ``break``)."""
        if self.owner.stop.is_set():
            logger.info("Emergency stop is active; breaking research loop.")
            return True
        early = self._duration_budget_exhausted()
        if early is not None:
            return early
        self.pause_control = PauseControl(self.owner.settings.pause_path)
        if self.pause_control.is_paused():  # type: ignore[attr-defined]
            logger.info("Research loop paused by control flag; terminating cleanly.")
            return True
        early = self._daily_quota_exhausted()
        if early is not None:
            return early
        self._run_cycle()
        self._record_cycle_result()
        early = self._stop_after_cycle()
        if early is not None:
            return early
        return False

    def run(
        self,
        *,
        source_uris: list[str] | None = None,
        run_id: str | None = None,
        max_iterations: int | None = None,
        topic: str | None = None,
    ) -> list[GraphStateModel]:
        self.source_uris = source_uris
        self.run_id = run_id
        self.max_iterations = max_iterations
        self.topic = topic
        if not self.owner.settings.research_loop_enabled:
            raise RuntimeError("research loop is disabled by policy")
        if not self.is_lane_worker and self.owner.settings.research_parallel_lanes > 1:
            return self._run_parallel_lanes()
        if not self.is_lane_worker:
            self._prune_checkpoints()
        self.requested = (
            self.max_iterations or self.owner.settings.research_max_iterations
        )
        self.iteration_limit = max(
            1, min(self.requested, self.owner.settings.research_max_iterations)
        )
        self.run_identifier = self.run_id or f"run-{uuid4()}"
        self.run_started_at = datetime.now(timezone.utc)
        self.results: list[GraphStateModel] = []
        self.accumulated_experiments: list[CandidateExperiment] = []
        self.consecutive_soft_blocks = 0
        with LangfuseTracer.trace_run(
            run_id=self.run_identifier,
            metadata={
                "requested_iterations": self.requested,
                "iteration_limit": self.iteration_limit,
                "research_loop_enabled": self.owner.settings.research_loop_enabled,
                "wqb_adapter_mode": self.owner.settings.wqb_adapter_mode,
                "source_uris": self.source_uris or [],
            },
            settings=self.owner.settings,
        ) as self.run_obs:
            for self.index in range(1, self.iteration_limit + 1):
                if self._run_iteration():
                    break
            if self.run_obs is not None and hasattr(self.run_obs, "update"):
                try:
                    final_status = (
                        self.results[-1].status.value if self.results else "EMPTY"
                    )
                    kpis = experiment_kpis(self.accumulated_experiments)
                    headline = kpi_headline(final_status, kpis)
                    self.run_obs.update(
                        status_message=headline,
                        output={
                            "summary": headline,
                            "kpis": {
                                **kpis,
                                "simulations": sum(
                                    r.simulation_count for r in self.results
                                ),
                            },
                            "total_iterations": len(self.results),
                            "final_status": final_status,
                            "statuses": [r.status.value for r in self.results],
                        },
                    )
                except Exception:
                    logger.debug("Suppressed exception in run_loop()", exc_info=True)
                    pass
        return self.results
