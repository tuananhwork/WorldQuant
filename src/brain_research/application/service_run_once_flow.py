"""Service run once flow: _AutonomousRunServiceRunOnceFlow."""

from __future__ import annotations

import inspect
import logging
from collections.abc import Sequence
from contextlib import nullcontext
from datetime import datetime
from typing import TYPE_CHECKING, Any, cast
from uuid import uuid4

from brain_research.application.contracts import (
    BrowserContractError,
    LeaseRenewer,
)
from brain_research.application.service_base import _AutonomousRunServiceBase
from brain_research.application.service_run_once import (
    _RunOnceExecution,
)
from brain_research.application.tracing_core import LangfuseTracer
from brain_research.application.tracing_generation import trace_context_for_state
from brain_research.application.tracing_kpis import (
    experiment_kpis,
    kpi_headline,
    new_experiments,
)
from brain_research.application.tracing_names import (
    SCORE_CYCLE_BEST_SHARPE,
    SCORE_CYCLE_IS_PASSES,
)
from brain_research.domain.ledger import LedgerEntry, LedgerEventType, ledger_entry_id
from brain_research.domain.models import CandidateExperiment
from brain_research.domain.models_core import (
    DEFAULT_SIMULATION_SETTINGS,
    SubmissionStatus,
)
from brain_research.domain.models_research import HypothesisStatus, ResearchHypothesis
from brain_research.domain.run_state import GraphState, GraphStateModel
from brain_research.persistence.runtime import (
    RunLeaseManager,
)

if TYPE_CHECKING:
    from brain_research.application.service import AutonomousRunService

logger = logging.getLogger(__name__)


def _record_cycle_scores(iter_obs: Any, kpis: dict[str, Any]) -> None:
    """Trace-level outcome scores, filterable in the Langfuse traces table."""
    trace_id = getattr(iter_obs, "trace_id", None)
    if not trace_id:
        return
    LangfuseTracer.record_score(
        name=SCORE_CYCLE_IS_PASSES,
        value=float(kpis.get("is_passes") or 0),
        data_type="NUMERIC",
        trace_id=str(trace_id),
    )
    best = kpis.get("best_sharpe")
    if best is not None:
        LangfuseTracer.record_score(
            name=SCORE_CYCLE_BEST_SHARPE,
            value=float(best),
            data_type="NUMERIC",
            trace_id=str(trace_id),
        )


class _AutonomousRunServiceRunOnceFlow(_AutonomousRunServiceBase):
    def _seed_historical_excluded_expressions(
        self, state: GraphState | dict[str, Any]
    ) -> None:
        """Seed generation exclusions without weakening the downstream dedupe gate."""
        state["excluded_expressions"] = (
            self.repository.list_recent_candidate_expressions(
                limit=self.HISTORICAL_EXCLUDED_EXPRESSIONS_LIMIT
            )
        )

    def run_once(
        self,
        *,
        source_uris: list[str] | None = None,
        run_id: str | None = None,
        iteration_id: str = "iteration-1",
        simulation_settings: dict[str, str] | None = None,
        started_at: datetime | None = None,
        topic: str | None = None,
        validation_only: bool = False,
        prior_experiments: Sequence[CandidateExperiment | dict[str, Any]] | None = None,
        _sync_os_daily_pnl: bool = True,
        _trace_run: bool = True,
    ) -> GraphStateModel:
        owner_id = f"worker-{uuid4()}"
        leases = RunLeaseManager(self.engine)
        run_identifier = run_id or f"run-{uuid4()}"
        lease_ttl = max(120, self.settings.research_max_duration_seconds + 120)
        if not leases.acquire(
            run_id=run_identifier,
            owner_id=owner_id,
            ttl_seconds=lease_ttl,
        ):
            raise RuntimeError("run is already leased by another worker")

        def renew_lease() -> None:
            if not leases.renew(
                run_id=run_identifier,
                owner_id=owner_id,
                ttl_seconds=lease_ttl,
            ):
                raise BrowserContractError(f"run lease lost for run {run_identifier}")

        try:
            trace_scope = (
                LangfuseTracer.trace_run(
                    run_id=run_identifier,
                    metadata={"source_uris": source_uris or []},
                    settings=self.settings,
                )
                if _trace_run
                else nullcontext(None)
            )
            with trace_scope as run_obs:
                result = self._run_once(
                    source_uris=source_uris,
                    run_id=run_identifier,
                    iteration_id=iteration_id,
                    simulation_settings=simulation_settings,
                    started_at=started_at,
                    lease_renewer=renew_lease,
                    topic=topic,
                    validation_only=validation_only,
                    prior_experiments=prior_experiments,
                    _sync_os_daily_pnl=_sync_os_daily_pnl,
                )
                if run_obs is not None and hasattr(run_obs, "update"):
                    try:
                        kpis = experiment_kpis(
                            new_experiments(result.experiments, prior_experiments)
                        )
                        headline = kpi_headline(result.status.value, kpis)
                        run_obs.update(
                            status_message=headline,
                            output={
                                "summary": headline,
                                "kpis": {
                                    **kpis,
                                    "simulations": result.simulation_count,
                                },
                                "run_id": run_identifier,
                                "iteration_id": iteration_id,
                                "status": result.status.value,
                                "current_node": result.current_node,
                                "terminal_summary": (
                                    result.terminal_summary.model_dump(mode="json")
                                    if result.terminal_summary is not None
                                    else None
                                ),
                            },
                        )
                    except Exception:
                        logger.debug(
                            "Suppressed exception in run_once()", exc_info=True
                        )
                        pass
                return result
        finally:
            leases.release(run_id=run_identifier, owner_id=owner_id)

    def _run_once(
        self,
        *,
        source_uris: list[str] | None,
        run_id: str,
        iteration_id: str,
        simulation_settings: dict[str, str] | None,
        started_at: datetime | None,
        lease_renewer: LeaseRenewer | None = None,
        topic: str | None = None,
        validation_only: bool = False,
        prior_experiments: Sequence[CandidateExperiment | dict[str, Any]] | None = None,
        _sync_os_daily_pnl: bool = True,
    ) -> GraphStateModel:
        """Run all per-iteration preparation and graph execution in one span."""
        with LangfuseTracer.trace_iteration(
            run_id=run_id,
            iteration_id=iteration_id,
            metadata={
                "source_uri_count": len(source_uris or []),
                "simulation_settings": simulation_settings or {},
                "topic": str(topic) if topic is not None else None,
            },
            settings=self.settings,
        ) as iter_obs:
            trace_context = trace_context_for_state(iter_obs)
            implementation = self._run_once_impl
            implementation_kwargs: dict[str, Any] = {
                "source_uris": source_uris,
                "run_id": run_id,
                "iteration_id": iteration_id,
                "simulation_settings": simulation_settings,
                "started_at": started_at,
                "lease_renewer": lease_renewer,
                "topic": topic,
                "validation_only": validation_only,
                "prior_experiments": prior_experiments,
                "_sync_os_daily_pnl": _sync_os_daily_pnl,
                "trace_context": trace_context,
            }
            signature_target = getattr(implementation, "side_effect", None)
            if not callable(signature_target):
                wrapped = getattr(implementation, "_mock_wraps", None)
                signature_target = wrapped if callable(wrapped) else implementation
            implementation_parameters = inspect.signature(signature_target).parameters
            if not any(
                parameter.kind == inspect.Parameter.VAR_KEYWORD
                for parameter in implementation_parameters.values()
            ):
                implementation_kwargs = {
                    key: value
                    for key, value in implementation_kwargs.items()
                    if key in implementation_parameters
                }
            result = implementation(**implementation_kwargs)
            if iter_obs is not None and hasattr(iter_obs, "update"):
                try:
                    kpis = experiment_kpis(
                        new_experiments(result.experiments, prior_experiments)
                    )
                    headline = kpi_headline(result.status.value, kpis)
                    iter_obs.update(
                        status_message=headline,
                        output={
                            "summary": headline,
                            "kpis": {
                                **kpis,
                                "simulations": result.simulation_count,
                            },
                            "run_id": run_id,
                            "iteration_id": iteration_id,
                            "cycle_type": "HARVEST_CYCLE",
                            "status": result.status.value,
                            "current_node": result.current_node,
                            "final_inner_generation": result.iteration_id,
                            "catalog_version": (
                                result.catalog.catalog_version
                                if result.catalog is not None
                                else None
                            ),
                            "simulation_settings": result.simulation_settings,
                            "source_manifest_count": len(result.source_manifest),
                            "experiment_count": len(result.experiments),
                            "finding_count": len(result.findings),
                            "terminal_summary": (
                                result.terminal_summary.model_dump(mode="json")
                                if result.terminal_summary is not None
                                else None
                            ),
                        },
                    )
                    _record_cycle_scores(iter_obs, kpis)
                except Exception:
                    logger.debug("Suppressed exception in _run_once()", exc_info=True)
                    pass
            return result

    def _run_once_impl(
        self,
        *,
        source_uris: list[str] | None,
        run_id: str,
        iteration_id: str,
        simulation_settings: dict[str, str] | None,
        started_at: datetime | None,
        lease_renewer: LeaseRenewer | None = None,
        topic: str | None = None,
        validation_only: bool = False,
        prior_experiments: Sequence[CandidateExperiment | dict[str, Any]] | None = None,
        _sync_os_daily_pnl: bool = True,
        trace_context: dict[str, str] | None = None,
    ) -> GraphStateModel:
        return _RunOnceExecution(cast("AutonomousRunService", self)).run(
            source_uris=source_uris,
            run_id=run_id,
            iteration_id=iteration_id,
            simulation_settings=simulation_settings,
            started_at=started_at,
            lease_renewer=lease_renewer,
            topic=topic,
            validation_only=validation_only,
            prior_experiments=prior_experiments,
            _sync_os_daily_pnl=_sync_os_daily_pnl,
            trace_context=trace_context,
        )

    def _persist_run_state(self, state: GraphStateModel) -> None:
        """Save the run state row and the research packet."""
        self.repository.save_state(
            run_id=state.run_id,
            iteration_id=state.iteration_id,
            policy_version=state.policy.version,
            status=state.status,
            state=cast(dict[str, object], state.to_state()),
        )
        if state.research_packet is not None:
            self.repository.save_research_packet(
                run_id=state.run_id, packet=state.research_packet
            )

    def _persist_experiment_candidates(
        self, state: GraphStateModel
    ) -> tuple[list[CandidateExperiment], bool, set[str]]:
        """Save candidates with their simulation and evaluation results."""
        pending_candidate = (
            state.candidate is not None
            and state.candidate.candidate_id.startswith("candidate-pending-")
        )
        experiments = state.experiments or (
            []
            if (
                pending_candidate
                or state.candidate is None
                or (state.simulation is None and state.evaluation is None)
            )
            else [
                CandidateExperiment(
                    candidate=state.candidate,
                    simulation=state.simulation,
                    evaluation=state.evaluation,
                )
            ]
        )
        persisted_candidates: set[str] = set()
        for experiment in experiments:
            candidate = experiment.candidate
            self.repository.save_candidate(
                run_id=state.run_id,
                iteration_id=state.iteration_id,
                candidate=candidate,
            )
            persisted_candidates.add(candidate.candidate_id)
            if experiment.simulation is not None:
                self.repository.save_simulation(
                    simulation_id=(
                        experiment.simulation.external_id
                        or experiment.simulation.operation_key
                    ),
                    candidate_id=candidate.candidate_id,
                    operation_key=experiment.simulation.operation_key,
                    result=experiment.simulation,
                    settings=experiment.simulation.settings
                    or dict(DEFAULT_SIMULATION_SETTINGS),
                )
            if experiment.evaluation is not None:
                self.repository.save_evaluation(
                    candidate_id=candidate.candidate_id,
                    decision=experiment.evaluation,
                )
        return experiments, pending_candidate, persisted_candidates

    def _persist_pending_candidate(
        self,
        state: GraphStateModel,
        pending_candidate: bool,
        persisted_candidates: set[str],
    ) -> None:
        """Save the in-flight candidate and its batch."""
        if (
            not pending_candidate
            and state.candidate is not None
            and state.candidate.candidate_id not in persisted_candidates
        ):
            self.repository.save_candidate(
                run_id=state.run_id,
                iteration_id=state.iteration_id,
                candidate=state.candidate,
            )
            persisted_candidates.add(state.candidate.candidate_id)
            if (
                state.simulation is not None
                and getattr(state.simulation, "candidate_id", None)
                == state.candidate.candidate_id
            ):
                self.repository.save_simulation(
                    simulation_id=(
                        state.simulation.external_id or state.simulation.operation_key
                    ),
                    candidate_id=state.candidate.candidate_id,
                    operation_key=state.simulation.operation_key,
                    result=state.simulation,
                    settings=state.simulation.settings
                    or dict(DEFAULT_SIMULATION_SETTINGS),
                )
            if (
                state.evaluation is not None
                and getattr(state.evaluation, "candidate_id", None)
                == state.candidate.candidate_id
            ):
                self.repository.save_evaluation(
                    candidate_id=state.candidate.candidate_id,
                    decision=state.evaluation,
                )
        if state.candidate_batch:
            for batch_c in state.candidate_batch:
                if (
                    batch_c.candidate_id not in persisted_candidates
                    and not batch_c.candidate_id.startswith("candidate-pending-")
                ):
                    self.repository.save_candidate(
                        run_id=state.run_id,
                        iteration_id=state.iteration_id,
                        candidate=batch_c,
                    )
                    persisted_candidates.add(batch_c.candidate_id)

    def _collect_hypotheses_to_persist(
        self, state: GraphStateModel, experiments: list[CandidateExperiment]
    ) -> list[ResearchHypothesis]:
        """Gather hypotheses plus placeholders for lineage-only ids."""
        hypotheses_to_persist = list(state.hypotheses)
        if state.current_hypothesis is not None and all(
            hyp.hypothesis_id != state.current_hypothesis.hypothesis_id
            for hyp in hypotheses_to_persist
        ):
            hypotheses_to_persist.append(state.current_hypothesis)
        persisted_hypothesis_ids = {hyp.hypothesis_id for hyp in hypotheses_to_persist}
        rp = state.research_packet
        packet_hypothesis = rp.hypothesis_id if rp is not None else None
        if packet_hypothesis and rp is not None:
            for experiment in experiments:
                if (
                    experiment.hypothesis_id == packet_hypothesis
                    and experiment.hypothesis_id not in persisted_hypothesis_ids
                ):
                    hypotheses_to_persist.append(
                        ResearchHypothesis(
                            hypothesis_id=packet_hypothesis,
                            goal_id=(
                                state.research_goal.goal_id
                                if state.research_goal is not None
                                else None
                            ),
                            title=rp.hypothesis[:256],
                            statement=rp.hypothesis,
                            rationale=rp.mechanism or "",
                            tags=list(rp.target_categories),
                        )
                    )
                    persisted_hypothesis_ids.add(packet_hypothesis)
        for experiment in experiments:
            experiment_hypothesis_id = experiment.hypothesis_id
            if (
                not experiment_hypothesis_id
                or experiment_hypothesis_id in persisted_hypothesis_ids
            ):
                continue
            hypotheses_to_persist.append(
                ResearchHypothesis(
                    hypothesis_id=experiment_hypothesis_id,
                    statement=(
                        f"Historical experiment hypothesis lineage {experiment_hypothesis_id}."
                    ),
                    status=HypothesisStatus.EXPLORATION_ONLY,
                    tags=["lineage_placeholder"],
                )
            )
            persisted_hypothesis_ids.add(experiment_hypothesis_id)
        return hypotheses_to_persist

    def _persist_findings(self, state: GraphStateModel) -> None:
        """Save findings with their resolved categories."""
        for finding in state.findings:
            f_category = self._resolve_category(state, finding)
            f_failure_mode = getattr(finding, "failure_mode", None)
            f_target_fields = (
                getattr(finding, "target_fields", None)
                or getattr(finding, "tags", None)
                or []
            )

            self.repository.save_finding(
                run_id=state.run_id,
                finding_id=finding.finding_id,
                hypothesis_id=finding.hypothesis_id,
                conclusion=finding.conclusion,
                confidence=finding.confidence,
                evidence_summary=finding.evidence_summary,
                finding_json=finding.model_dump(mode="json"),
                category=f_category,
                failure_mode=f_failure_mode,
                target_fields=f_target_fields,
            )

    @staticmethod
    def _resolve_category(state: GraphStateModel, item: Any) -> str | None:
        """Resolve a finding/experiment category from the item, hypothesis or allocation."""
        raw_category = getattr(item, "category", None)
        if not raw_category and state.current_hypothesis:
            raw_category = getattr(state.current_hypothesis, "category", None) or (
                state.current_hypothesis.target_categories[0]
                if getattr(state.current_hypothesis, "target_categories", None)
                else None
            )
        if not raw_category and state.research_allocation:
            raw_category = state.research_allocation.category or (
                state.research_allocation.metadata.get("category")
            )
        if raw_category is None:
            return None
        return (
            raw_category.value if hasattr(raw_category, "value") else str(raw_category)
        )

    @staticmethod
    def _decision_label(exp: CandidateExperiment) -> str | None:
        """Render an experiment's decision (or evaluation verdict) as a stored label."""
        if exp.decision is not None:
            if hasattr(exp.decision, "value"):
                return str(exp.decision.value)
            if hasattr(exp.decision, "passed"):
                return "ACCEPT" if exp.decision.passed else "REJECT"
            return str(exp.decision)
        if exp.evaluation is not None:
            return "ACCEPT" if exp.evaluation.passed else "REJECT"
        return None

    @staticmethod
    def _ledger_entry(
        state: GraphStateModel, exp: CandidateExperiment, category: str | None
    ) -> LedgerEntry:
        """Build the ledger entry describing one experiment's simulation outcome."""
        simulation_succeeded = bool(
            exp.simulation is not None
            and str(exp.simulation.status)
            in {"SUCCEEDED", "ExternalOperationStatus.SUCCEEDED"}
        )
        simulation_settings = (
            exp.simulation.settings
            if exp.simulation is not None
            else state.simulation_settings
        )
        return LedgerEntry(
            entry_id=ledger_entry_id(state.run_id, exp.experiment_id),
            run_id=state.run_id,
            event_type=(
                LedgerEventType.SIMULATION_COMPLETED
                if simulation_succeeded
                else LedgerEventType.CANDIDATE_REJECTED_BEFORE_SIMULATION
            ),
            hypothesis_id=exp.hypothesis_id,
            candidate_id=exp.candidate.candidate_id,
            parent_candidate_id=None,
            expression=exp.candidate.expression,
            fingerprint=exp.candidate.fingerprint,
            factor_family=category,
            universe=str(simulation_settings.get("universe", "TOP3000")),
            region=str(simulation_settings.get("region", "USA")),
            delay=str(simulation_settings.get("delay", "1")),
            status=exp.candidate.status.value,
            parameters=dict(getattr(exp, "experiment_config", {}) or {}),
            metrics={
                str(key): float(value)
                for key, value in exp.metrics.items()
                if isinstance(value, (int, float)) and not isinstance(value, bool)
            },
            rejection_reasons=list(exp.rejection_reasons),
            lineage=list(exp.lineage),
            metadata={
                "iteration_id": state.iteration_id,
                "simulation_id": (
                    exp.simulation.external_id if exp.simulation is not None else None
                ),
            },
        )

    def _persist_experiments_and_ledger(
        self, state: GraphStateModel, experiments: list[CandidateExperiment]
    ) -> None:
        """Save experiments and their ledger entries."""
        ledger_entries: list[LedgerEntry] = []
        for exp in experiments:
            if exp.simulation is None and exp.evaluation is None and not exp.metrics:
                continue
            category = self._resolve_category(state, exp)
            self.repository.save_experiment(
                run_id=state.run_id,
                experiment_id=exp.experiment_id,
                hypothesis_id=exp.hypothesis_id,
                candidate_id=exp.candidate.candidate_id,
                parent_experiment_id=exp.parent_experiment_id,
                experiment_type=exp.experiment_type.value,
                decision=self._decision_label(exp),
                metrics=exp.metrics,
                rejection_reasons=exp.rejection_reasons,
                analysis=exp.analysis,
                category=category,
            )
            ledger_entries.append(self._ledger_entry(state, exp, category))
        if ledger_entries:
            self.repository.save_ledger_entries(ledger_entries)

    def _persist_known_correlations(self, state: GraphStateModel) -> None:
        """Save known correlations carried in research memory."""
        if isinstance(state.research_memory, dict):
            corrs = state.research_memory.get("known_correlations", [])
            for c in corrs:
                if isinstance(c, dict):
                    expr = c.get("expression")
                    fp = c.get("fingerprint") or ""
                    if expr:
                        self.repository.save_known_correlation(
                            id=c.get("id"),
                            alpha_id=c.get("alpha_id"),
                            expression=expr,
                            fingerprint=fp,
                            correlated_alpha_id=c.get("correlated_alpha_id"),
                            max_correlation=float(c.get("max_correlation") or 0.0),
                            toxic_denominators=c.get("toxic_denominators") or [],
                            toxic_operators=c.get("toxic_operators") or [],
                        )

    def _record_failed_submission(self, state: GraphStateModel) -> None:
        """Record a failed submission's correlation evidence."""
        if (
            state.submission is not None
            and state.submission.status == SubmissionStatus.FAILED
        ):
            evidence_refs = state.submission.evidence_refs or []
            refs_str = " ".join(evidence_refs)
            is_self_corr = (
                "selfCorrelation" in refs_str
                or "SELF_CORRELATION" in refs_str
                or "self_correlation" in refs_str
                or any(
                    chk.get("name") in ("SELF_CORRELATION", "selfCorrelation")
                    and str(chk.get("result", "")).upper()
                    in ("FAIL", "FAILED", "ERROR", "WARNING")
                    for chk in (state.submission.checks or [])
                    if isinstance(chk, dict)
                )
                or (
                    state.submission.self_correlation is not None
                    and state.submission.self_correlation >= 0.70
                )
            )
            if is_self_corr:
                expr = (
                    state.candidate.expression
                    if state.candidate
                    else state.submission.expression
                )
                fp = (
                    state.candidate.fingerprint
                    if state.candidate
                    else state.submission.candidate_fingerprint
                )
                if expr and fp:
                    corr_val = (
                        state.submission.self_correlation
                        if state.submission.self_correlation is not None
                        else self.settings.evaluation_max_correlation  # lower bound: the platform rejected it as correlated
                    )
                    self.repository.save_known_correlation(
                        expression=expr,
                        fingerprint=fp,
                        correlated_alpha_id=state.submission.alpha_id
                        or state.submission.external_id,
                        max_correlation=corr_val,
                    )

    def _persist_memory_snapshot(self, state: GraphStateModel) -> None:
        """Compact memory and save the cartography snapshot."""
        if isinstance(state.research_memory, dict):
            # Persist an additive, source/lineage/evidence-preserving summary
            # alongside the full memory snapshot; never replace source history.
            self.repository.compact_memory(
                run_id=state.run_id,
                summary_id=f"summary-{state.run_id}-{state.iteration_id}",
            )
            cart_json = state.research_memory.get("cartography", {})
            pat_json = state.research_memory.get("contextual_patterns", [])
            self.repository.save_memory_snapshot(
                run_id=state.run_id,
                snapshot_id=f"snap-{state.run_id}-{state.iteration_id}",
                cartography_json=cart_json if isinstance(cart_json, dict) else {},
                patterns_json=pat_json if isinstance(pat_json, list) else [],
            )
