"""Application service wiring the durable graph, research, LLM, and browser ports."""

from __future__ import annotations

import logging
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from brain_research.adapters.direct_api import BrainDirectApiAdapter
from brain_research.application.contracts import (
    BrowserAdapter,
    LeaseRenewer,
)
from brain_research.application.service_run_loop import (
    _RunLoopExecution,
)
from brain_research.application.service_run_once_flow import (
    _AutonomousRunServiceRunOnceFlow,
)
from brain_research.application.sources import build_research_sources
from brain_research.domain.models import CandidateExperiment
from brain_research.domain.models_core import RunStatus
from brain_research.domain.models_research import ResearchHypothesis, ResearchPacket
from brain_research.domain.run_events import _with_event
from brain_research.domain.run_state import GraphStateModel
from brain_research.persistence.checkpoint import sqlite_checkpointer
from brain_research.persistence.postgres_checkpoint import postgres_checkpointer
from brain_research.persistence.runtime import (
    PauseControl,
    QuotaGuard,
)

logger = logging.getLogger(__name__)

if not hasattr(PauseControl, "is_paused"):
    setattr(PauseControl, "is_paused", PauseControl.is_set)


class AutonomousRunService(_AutonomousRunServiceRunOnceFlow):
    """Run one bounded iteration and return the validated terminal graph state."""

    def _finalize_incomplete_graph(
        self,
        state: GraphStateModel,
        *,
        reason: str,
        error: BaseException | None = None,
    ) -> GraphStateModel:
        """Reconcile the latest checkpoint before closing an incomplete run."""

        experiments = list(state.experiments)
        experiment_ids = {experiment.experiment_id for experiment in experiments}
        current_experiment = state.current_experiment
        if current_experiment is not None:
            if state.simulation is not None and current_experiment.simulation is None:
                current_experiment = current_experiment.model_copy(
                    update={"simulation": state.simulation}
                )
            if state.evaluation is not None and current_experiment.evaluation is None:
                current_experiment = current_experiment.model_copy(
                    update={"evaluation": state.evaluation}
                )
            if current_experiment.experiment_id not in experiment_ids:
                experiments.append(current_experiment)
        elif (
            state.simulation is not None or state.evaluation is not None
        ) and state.candidate is not None:
            experiments.append(
                CandidateExperiment(
                    candidate=state.candidate,
                    simulation=state.simulation,
                    evaluation=state.evaluation,
                    run_id=state.run_id,
                    hypothesis_id=(
                        state.current_hypothesis.hypothesis_id
                        if state.current_hypothesis is not None
                        else "default-hypothesis"
                    ),
                )
            )

        error_code = f"{reason}:{type(error).__name__}" if error else reason
        base = state.model_copy(
            update={
                "experiments": experiments,
                "status": RunStatus.FAILED,
                "graph_status": RunStatus.FAILED.value,
                "current_node": "run_boundary",
                "errors": [*state.errors, error_code],
            }
        )
        event_result = _with_event(
            base,
            "run_boundary",
            "RUN_FAILED",
            reason=reason,
            error_type=type(error).__name__ if error else None,
            experiment_count=len(experiments),
            simulation_attempted=bool(
                base.simulation
                or any(experiment.simulation for experiment in experiments)
            ),
            evaluation_status=(
                base.evaluation_status
                or ("FAILED" if base.evaluation is not None else "NOT_ATTEMPTED")
            ),
            submission_status="NOT_SUBMITTED" if base.submission is None else None,
        )
        merged = base.to_state()
        merged.update(event_result)
        final = GraphStateModel.from_state(merged)
        self._persist(final)
        return final

    def _create_browser_adapter(
        self,
        quota: QuotaGuard,
        lease_renewer: LeaseRenewer | None = None,
    ) -> BrowserAdapter:
        if self.settings.wqb_adapter_mode == "fixture":
            from brain_research.adapters.browser import FixtureBrowserAdapter

            return FixtureBrowserAdapter()
        return BrainDirectApiAdapter(
            self.settings,
            artifact_store=self.artifacts,
            quota_guard=quota,
            simulation_store=self.repository,
            emergency_stop=self.stop,
            pause_control=PauseControl(self.settings.pause_path),
            lease_renewer=lease_renewer,
        )

    def run_loop(
        self,
        *,
        source_uris: list[str] | None = None,
        run_id: str | None = None,
        max_iterations: int | None = None,
        topic: str | None = None,
    ) -> list[GraphStateModel]:
        """Run bounded iterations until policy, quota, or an external gate stops it."""
        return _RunLoopExecution(self).run(
            source_uris=source_uris,
            run_id=run_id,
            max_iterations=max_iterations,
            topic=topic,
        )

    def close(self) -> None:
        self.engine.dispose()

    def record_worker_failure(self, *, run_id: str, error_code: str) -> GraphStateModel:
        """Persist an infrastructure failure so the worker circuit is observable."""

        state = GraphStateModel(
            run_id=run_id,
            status=RunStatus.FAILED,
            current_node="worker",
            errors=[error_code],
        )
        self._persist(state)
        return state

    def report(self, run_id: str) -> dict[str, object] | None:
        """Return the durable run report without reading checkpoint internals."""

        return self.repository.run_report(run_id)

    def _checkpoint_path(self) -> Path:
        path = Path(
            getattr(self.settings, "checkpoints_path", "data/checkpoints.sqlite")
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    @contextmanager
    def _checkpoint(self) -> Iterator[Any]:
        if self.settings.database_url.startswith("postgresql"):
            with postgres_checkpointer(self.settings.database_url) as checkpointer:
                yield checkpointer
        else:
            with sqlite_checkpointer(str(self._checkpoint_path())) as checkpointer:
                yield checkpointer

    def _resolve_sources(
        self,
        topic: str | None = None,
        hypothesis: str | None = None,
        start_index: int | None = None,
        iteration_index: int | None = None,
        run_id: str | None = None,
        historical_runs_count: int = 0,
    ) -> list[str]:
        sources = build_research_sources(
            topic=topic,
            hypothesis=hypothesis,
            allowed_hosts=self.settings.research_allowed_hosts,
            start_index=start_index,
            iteration_index=iteration_index,
            run_id=run_id,
            historical_runs_count=historical_runs_count,
        )
        return sources or _default_sources(self.settings.research_allowed_hosts)

    def _build_research_packet(
        self,
        uris: list[str],
        topic: str | None = None,
        hypothesis: str | None = None,
        seen_titles: Iterable[str] | None = None,
        seen_ids: Iterable[str] | None = None,
        selected_index: int | None = None,
        objective: str | None = None,
        lineage_id: str | None = None,
        call_id: str | None = None,
        iteration_id: str | None = None,
    ) -> ResearchPacket:
        topic_val = str(topic) if topic else None
        initial_hyp = hypothesis or (
            f"Quantitative alpha research on {topic_val}"
            if topic_val
            else "Exploratory cross-sectional alpha research"
        )

        packet = self.research_agent.build_packet(
            uris,
            hypothesis=initial_hyp,
            seen_titles=seen_titles,
            seen_ids=seen_ids,
            selected_index=selected_index,
            topic=topic,
            objective=objective,
            lineage_id=lineage_id,
            call_id=call_id,
            iteration_id=iteration_id,
        )
        if packet.hypothesis_payload and packet.hypothesis_payload.anomaly_name:
            resolved_hyp = f"{packet.hypothesis_payload.anomaly_name}: {packet.hypothesis_payload.economic_mechanism}"
            if resolved_hyp != packet.hypothesis:
                packet = packet.model_copy(update={"hypothesis": resolved_hyp[:8192]})
        return packet

    def _save_hypotheses(
        self, state: GraphStateModel, hypotheses_to_persist: list[ResearchHypothesis]
    ) -> None:
        """Write the collected hypotheses."""
        for hyp in hypotheses_to_persist:
            hyp_packet_id = getattr(hyp, "packet_id", None) or (
                state.research_packet.packet_id
                if state.research_packet is not None
                and getattr(state.research_packet, "hypothesis_id", None)
                == hyp.hypothesis_id
                else None
            )
            self.repository.save_hypothesis(
                run_id=state.run_id,
                hypothesis_id=hyp.hypothesis_id,
                packet_id=hyp_packet_id,
                goal_id=hyp.goal_id,
                title=hyp.title,
                statement=hyp.statement,
                status=hyp.status.value,
                rationale=hyp.rationale,
                tags=hyp.tags,
            )

    def _persist(self, state: GraphStateModel) -> None:
        self._persist_run_state(state)
        experiments, pending_candidate, persisted_candidates = (
            self._persist_experiment_candidates(state)
        )
        self._persist_pending_candidate(state, pending_candidate, persisted_candidates)
        if state.optimizer_trials and hasattr(self.repository, "save_optimizer_trials"):
            self.repository.save_optimizer_trials(
                run_id=state.run_id,
                iteration_id=state.iteration_id,
                trials=state.optimizer_trials,
            )
        hypotheses_to_persist = self._collect_hypotheses_to_persist(state, experiments)
        self._save_hypotheses(state, hypotheses_to_persist)
        self._persist_findings(state)
        self._persist_experiments_and_ledger(state, experiments)

        self._persist_known_correlations(state)

        self._record_failed_submission(state)

        self._persist_memory_snapshot(state)

        self.repository.append_audit(state.audit_events)
        if state.status != RunStatus.RUNNING:
            self.notifications.emit(
                run_id=state.run_id,
                status=state.status.value,
                event_type=(
                    state.audit_events[-1].event_type
                    if state.audit_events
                    else "RUN_TERMINAL"
                ),
                candidate_id=state.candidate.candidate_id
                if state.candidate is not None
                else None,
            )


CURATED_DEFAULT_SOURCES: tuple[str, ...] = (
    "https://arxiv.org",
    "https://www.sec.gov",
    "https://fred.stlouisfed.org",
    "https://www.nber.org",
    "https://worldbank.org",
    "https://data.oecd.org",
)

PROBLEMATIC_DEFAULT_HOSTS: set[str] = {
    "ssrn.com",
    "papers.ssrn.com",
    "quantpedia.com",
    "www.quantpedia.com",
    "quantconnect.com",
    "www.quantconnect.com",
    "alpha-architect.com",
    "www.alpha-architect.com",
    "oecd.org",
    "data.oecd.org",
}


def _default_sources(
    allowed_hosts: Sequence[str] | Iterable[str] | None = None,
) -> list[str]:
    """Return dynamic multi-category default source URLs filtered by allowed hosts."""
    if allowed_hosts is None:
        return list(CURATED_DEFAULT_SOURCES)

    normalized_allowed = {
        host.lower().rstrip(".")
        for host in allowed_hosts
        if isinstance(host, str) and host.strip()
    }
    if not normalized_allowed:
        return list(CURATED_DEFAULT_SOURCES)

    sources: list[str] = []
    for uri in CURATED_DEFAULT_SOURCES:
        hostname = (urlparse(uri).hostname or "").lower().rstrip(".")
        if (
            hostname in normalized_allowed
            and hostname not in PROBLEMATIC_DEFAULT_HOSTS
            and uri not in sources
        ):
            sources.append(uri)

    if sources:
        return sources

    fallback_sources: list[str] = []
    for host in allowed_hosts:
        if isinstance(host, str):
            h = host.lower().rstrip(".")
            if h and h not in PROBLEMATIC_DEFAULT_HOSTS:
                url = f"https://{h}"
                if url not in fallback_sources:
                    fallback_sources.append(url)
    return fallback_sources or list(CURATED_DEFAULT_SOURCES)
