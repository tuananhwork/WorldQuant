"""Application service wiring the durable graph, research, LLM, and browser ports."""

from __future__ import annotations

import inspect
import logging
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlparse
from uuid import uuid4

from brain_research.adapters.direct_api import BrainDirectApiAdapter
from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.agents.browser_agent import BrowserAgent
from brain_research.agents.evaluation_agent import EvaluationAgent
from brain_research.agents.research_agent import ResearchAgent
from brain_research.application.artifacts import FileArtifactStore
from brain_research.application.contracts import (
    BrowserAdapter,
    BrowserContractError,
    LeaseRenewer,
)
from brain_research.application.generation import AlphaGenerator
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.application.notifications import LocalNotificationSink
from brain_research.application.planner import (
    ExperimentPlanner,
    ResearchPlanner,
    select_optimal_universe,
)
from brain_research.application.promotion import PromotionService
from brain_research.application.research import ResearchPacketBuilder
from brain_research.application.sources import build_research_sources
from brain_research.application.tracing import LangfuseTracer, trace_context_for_state
from brain_research.config import Settings
from brain_research.domain.alpha import BrainCatalog, default_catalog
from brain_research.domain.cartography import FactorCartography
from brain_research.domain.evaluation import EvaluationPolicy
from brain_research.domain.ledger import LedgerEntry, LedgerEventType
from brain_research.domain.memory import ContextualPattern, ResearchMemory
from brain_research.domain.models import (
    DEFAULT_SIMULATION_SETTINGS,
    CandidateExperiment,
    ExperimentDecision,
    HypothesisStatus,
    PolicySnapshot,
    ResearchFinding,
    ResearchHypothesis,
    ResearchPacket,
    RunLimits,
    RunStatus,
    SimulationResult,
    SubmissionStatus,
)
from brain_research.graph.autonomous import build_autonomous_workflow
from brain_research.graph.state import GraphState, GraphStateModel, initial_state
from brain_research.graph.workflow import _with_event
from brain_research.persistence.checkpoint import sqlite_checkpointer
from brain_research.persistence.postgres_checkpoint import postgres_checkpointer
from brain_research.persistence.runtime import (
    DomainStateRepository,
    EmergencyStop,
    PauseControl,
    PolicyApproval,
    QuotaGuard,
    RunLeaseManager,
    create_runtime_engine,
    initialize_database,
)
from brain_research.persistence.submissions import SqlAlchemySubmissionStore

logger = logging.getLogger(__name__)

if not hasattr(PauseControl, "is_paused"):
    setattr(PauseControl, "is_paused", PauseControl.is_set)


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


class AutonomousRunService:
    """Run one bounded iteration and return the validated terminal graph state."""

    HISTORICAL_EXCLUDED_EXPRESSIONS_LIMIT = 256

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.engine = create_runtime_engine(settings)
        initialize_database(self.engine)
        self.repository = DomainStateRepository(self.engine)
        self.submission_store = SqlAlchemySubmissionStore(self.engine)
        self.reconcile_stale_simulations()
        self.stop = EmergencyStop(settings.emergency_stop_path)
        self.policy_approval = PolicyApproval(settings.policy_approval_path)
        self.artifacts = FileArtifactStore(settings.artifact_root)
        self.notifications = LocalNotificationSink(settings.notification_path)
        self.research_agent = ResearchAgent(
            settings,
            set(settings.research_allowed_hosts),
            artifact_store=self.artifacts,
            packet_builder=ResearchPacketBuilder(),
        )

    def reconcile_stale_simulations(
        self, stale_threshold_seconds: float | None = None
    ) -> list[SimulationResult]:
        """Reconcile stale simulation reservations that were not completed."""
        threshold = (
            stale_threshold_seconds
            if stale_threshold_seconds is not None
            else self.settings.wqb_simulation_poll_timeout_seconds
        )
        return self.repository.reconcile_stale_simulations(
            stale_threshold_seconds=threshold
        )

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
                        run_obs.update(
                            output={
                                "run_id": run_identifier,
                                "iteration_id": iteration_id,
                                "status": result.status.value,
                                "current_node": result.current_node,
                                "terminal_summary": (
                                    result.terminal_summary.model_dump(mode="json")
                                    if result.terminal_summary is not None
                                    else None
                                ),
                            }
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
                    iter_obs.update(
                        output={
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
                        }
                    )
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
        with LangfuseTracer.trace_span(
            "db:load_research_memory",
            input_data={"run_id": run_id, "iteration_id": iteration_id},
            metadata={"run_id": run_id, "iteration_id": iteration_id},
            trace_context=trace_context,
        ) as memory_obs:
            memory_data = self.repository.load_research_memory()
            if memory_obs is not None and hasattr(memory_obs, "update"):
                try:
                    memory_obs.update(
                        output={
                            "finding_count": len(memory_data.get("findings", [])),
                            "hypothesis_count": len(memory_data.get("hypotheses", [])),
                            "experiment_count": len(memory_data.get("experiments", [])),
                            "known_correlation_count": len(
                                memory_data.get("known_correlations", [])
                            ),
                        }
                    )
                except Exception:
                    logger.debug(
                        "Suppressed exception in _run_once_impl()", exc_info=True
                    )
                    pass
        cartography_data = memory_data.get("cartography")
        cartography = (
            FactorCartography.model_validate(cartography_data)
            if cartography_data
            else FactorCartography()
        )

        seen_titles: set[str] = set()
        seen_ids: set[str] = set()
        for h in memory_data.get("hypotheses", []):
            if isinstance(h, dict):
                t = h.get("title")
                if t and isinstance(t, str) and t.strip():
                    seen_titles.add(t.strip())
                anom = h.get("anomaly_name")
                if anom and isinstance(anom, str) and anom.strip():
                    seen_titles.add(anom.strip())
                cit = h.get("source_citation")
                if cit and isinstance(cit, str) and cit.strip():
                    seen_titles.add(cit.strip())
                hid = h.get("hypothesis_id")
                if hid and isinstance(hid, str) and hid.strip():
                    seen_ids.add(hid.strip())
                prov = h.get("provenance_refs", [])
                if isinstance(prov, list):
                    for p in prov:
                        if isinstance(p, str) and p.strip():
                            seen_ids.add(p.strip())
            elif hasattr(h, "title"):
                t = getattr(h, "title", None)
                if t and isinstance(t, str) and t.strip():
                    seen_titles.add(t.strip())
                anom = getattr(h, "anomaly_name", None)
                if anom and isinstance(anom, str) and anom.strip():
                    seen_titles.add(anom.strip())
                cit = getattr(h, "source_citation", None)
                if cit and isinstance(cit, str) and cit.strip():
                    seen_titles.add(cit.strip())
                hid = getattr(h, "hypothesis_id", None)
                if hid and isinstance(hid, str) and hid.strip():
                    seen_ids.add(hid.strip())
                prov = getattr(h, "provenance_refs", None)
                if isinstance(prov, list):
                    for p in prov:
                        if isinstance(p, str) and p.strip():
                            seen_ids.add(p.strip())

        for f in memory_data.get("findings", []):
            if isinstance(f, dict):
                stmt = f.get("hypothesis_statement")
                if stmt and isinstance(stmt, str) and stmt.strip():
                    seen_titles.add(stmt.strip())
                ev = f.get("evidence_summary")
                if ev and isinstance(ev, str) and ev.strip():
                    seen_titles.add(ev.strip())
                anom = f.get("anomaly_name")
                if anom and isinstance(anom, str) and anom.strip():
                    seen_titles.add(anom.strip())
                prov = f.get("provenance_refs", [])
                if isinstance(prov, list):
                    for p in prov:
                        if isinstance(p, str) and p.strip():
                            seen_ids.add(p.strip())
            elif hasattr(f, "hypothesis_statement"):
                stmt = getattr(f, "hypothesis_statement", None)
                if stmt and isinstance(stmt, str) and stmt.strip():
                    seen_titles.add(stmt.strip())

        iter_num = 0
        if iteration_id:
            if "-" in iteration_id and iteration_id.split("-")[-1].isdigit():
                raw_idx = int(iteration_id.split("-")[-1])
                iter_num = max(0, raw_idx - 1) if raw_idx >= 1 else raw_idx
            elif iteration_id.isdigit():
                raw_idx = int(iteration_id)
                iter_num = max(0, raw_idx - 1) if raw_idx >= 1 else raw_idx
            else:
                import hashlib

                iter_num = (
                    int(hashlib.md5(iteration_id.encode()).hexdigest()[:6], 16) % 30
                )

        repo = getattr(self, "repository", None)
        historical_offset = 0
        if repo is not None:
            if hasattr(repo, "count_completed_runs"):
                try:
                    historical_offset = int(repo.count_completed_runs())
                except Exception:
                    historical_offset = 0
            elif hasattr(repo, "list_runs"):
                try:
                    historical_offset = len(repo.list_runs(limit=200))
                except Exception:
                    historical_offset = 0

        selected_topic = topic  # Free-form topic or None (ADR-218)

        policy = PolicySnapshot(
            version=f"runtime-{datetime.now(timezone.utc).date().isoformat()}",
            enable_screening=self.settings.research_enable_screening,
            autonomous_submit_enabled=(
                not validation_only
                and self.settings.wqb_autonomous_submit_enabled
                and self.policy_approval.is_approved()
            ),
            submit_contract_verified=self.settings.wqb_submit_contract_verified,
            browser_automation_enabled=self.settings.wqb_browser_automation_enabled,
            limits=RunLimits(
                max_iterations=self.settings.research_max_iterations,
                max_duration_seconds=self.settings.research_max_duration_seconds,
                max_llm_cost=self.settings.research_max_cost,
                max_llm_tokens=self.settings.research_max_tokens,
                max_simulations=self.settings.wqb_daily_simulation_limit,
                max_submissions=self.settings.wqb_daily_submission_limit,
                concurrency=1,
            ),
        )
        quota = QuotaGuard(self.engine)
        browser = self._create_browser_adapter(quota, lease_renewer=lease_renewer)
        if _sync_os_daily_pnl and hasattr(browser, "sync_os_daily_pnl"):
            try:
                browser.sync_os_daily_pnl(engine=self.engine)
            except Exception as sync_exc:
                logger.warning("Startup OS daily PnL sync skipped: %s", sync_exc)
        selected_catalog: BrainCatalog
        is_synthetic = self.settings.wqb_adapter_mode == "fixture"
        if hasattr(browser, "read_catalog"):
            try:
                selected_catalog = browser.read_catalog()
            except Exception as cat_exc:
                if not is_synthetic:
                    raise BrowserContractError(
                        f"Verified catalog snapshot unavailable for real execution mode: {cat_exc}"
                    ) from cat_exc
                selected_catalog = default_catalog()
                selected_catalog = selected_catalog.model_copy(
                    update={"catalog_version": "synthetic-default-v1"}
                )
        else:
            if not is_synthetic:
                raise BrowserContractError(
                    "Browser adapter does not expose read_catalog for real execution mode"
                )
            selected_catalog = default_catalog().model_copy(
                update={"catalog_version": "synthetic-default-v1"}
            )

        contextual_patterns: list[ContextualPattern] = []
        for p in memory_data.get("contextual_patterns", []):
            try:
                if isinstance(p, dict):
                    contextual_patterns.append(ContextualPattern.model_validate(p))
                elif isinstance(p, ContextualPattern):
                    contextual_patterns.append(p)
            except Exception as exc:
                logger.warning("Failed to validate contextual pattern: %s", exc)

        known_correlations = [
            c for c in memory_data.get("known_correlations", []) if isinstance(c, dict)
        ]
        promising_alphas = [
            p for p in memory_data.get("promising_alphas", []) if isinstance(p, str)
        ]
        rejected_patterns = [
            r for r in memory_data.get("rejected_patterns", []) if isinstance(r, str)
        ]
        memory = ResearchMemory(
            findings=[
                ResearchFinding.model_validate(f)
                for f in memory_data.get("findings", [])
            ],
            hypotheses=[
                ResearchHypothesis.model_validate(h)
                for h in memory_data.get("hypotheses", [])
            ],
            known_correlations=known_correlations,
            promising_alphas=promising_alphas,
            rejected_patterns=rejected_patterns,
            cartography=cartography,
            contextual_patterns=contextual_patterns,
        )
        for exp_dict in memory_data.get("experiments", []):
            try:
                memory.add_experiment(exp_dict)
            except Exception as exc:
                logger.warning(
                    "Failed to hydrate historical experiment %s: %s",
                    exp_dict.get("experiment_id"),
                    exc,
                )
        submission_store = SqlAlchemySubmissionStore(self.engine)
        try:
            submitted_alphas = submission_store.list_submitted()
            hydrated = memory.hydrate_from_submitted_alphas(submitted_alphas)
            logger.info(
                "Hydrated %d submitted alphas into research memory",
                hydrated,
            )
        except Exception as exc:
            logger.warning(
                "Failed to hydrate submitted alphas into research memory: %s",
                exc,
            )

        with OpenAICompatibleClient(self.settings) as llm_client:
            resolved_model_name = llm_client.model_name
            if not resolved_model_name:
                raise BrowserContractError(
                    "live autonomous runs require a valid resolved LLM model name"
                )
            generator = AlphaGenerator(
                client=llm_client,
                catalog=selected_catalog,
                max_candidates=self.settings.research_max_candidates,
                temperature=self.settings.llm_generation_temperature,
            )
            evaluation_policy = EvaluationPolicy(
                version="evaluation-adaptive-v3",
                min_sharpe=self.settings.evaluation_min_sharpe,
                min_fitness=self.settings.evaluation_min_fitness,
                min_test_sharpe=None,
                min_test_fitness=None,
                max_train_test_sharpe_gap=None,
                max_turnover=self.settings.evaluation_max_turnover,
                require_metrics=["sharpe", "fitness"],
                require_metric_sets=["train"],
                require_authoritative_metrics=False,
                enforce_wq_checks=True,
                reject_grades=[],
            )
            alpha_agent = AlphaAgent(generator, catalog=selected_catalog)
            evaluation_agent = EvaluationAgent(evaluation_policy)

            from brain_research.application.research_synthesis import (
                PureLLMResearchGenerator,
                SemanticResearchDeduplicator,
            )

            research_gen = PureLLMResearchGenerator(
                client=llm_client,
                settings=self.settings,
                catalog=selected_catalog,
            )
            historical_hypotheses: list[dict[str, Any]] = []
            try:
                historical_hypotheses = (
                    self.repository.load_historical_hypothesis_signatures(limit=500)
                )
            except Exception as exc:
                logger.debug("Failed to load historical hypothesis signatures: %s", exc)

            research_dedup = SemanticResearchDeduplicator(
                memory=memory,
                threshold=self.settings.research_semantic_dedup_threshold,
                max_retries=self.settings.research_max_dedup_retries,
                existing_items=historical_hypotheses,
            )
            self.research_agent.research_generator = research_gen
            self.research_agent.research_deduplicator = research_dedup

            packet: ResearchPacket | None = None
            if (
                source_uris
                or self.settings.research_engine_mode != "pure_llm"
                or self.settings.wqb_adapter_mode == "fixture"
            ):
                with LangfuseTracer.trace_span(
                    "research:resolve_sources",
                    input_data={
                        "topic": str(selected_topic) if selected_topic else None,
                        "iteration_index": iter_num,
                        "provided_source_count": len(source_uris or []),
                    },
                    metadata={"run_id": run_id, "iteration_id": iteration_id},
                    trace_context=trace_context,
                ) as source_obs:
                    try:
                        resolved_sources = source_uris or self._resolve_sources(
                            selected_topic,
                            iteration_index=iter_num,
                            run_id=run_id,
                            historical_runs_count=historical_offset,
                        )
                    except TypeError:
                        resolved_sources = source_uris or self._resolve_sources(
                            selected_topic,
                            iteration_index=iter_num,
                        )
                    if source_obs is not None and hasattr(source_obs, "update"):
                        try:
                            source_obs.update(
                                output={
                                    "source_count": len(resolved_sources),
                                    "source_uris": resolved_sources[:8],
                                    "source_selection": "provided"
                                    if source_uris
                                    else "topical",
                                }
                            )
                        except Exception:
                            logger.debug(
                                "Suppressed exception in _run_once_impl()",
                                exc_info=True,
                            )
                            pass
                try:
                    with LangfuseTracer.trace_span(
                        "research:build_packet",
                        input_data={
                            "source_count": len(resolved_sources),
                            "topic": str(selected_topic) if selected_topic else None,
                        },
                        metadata={"run_id": run_id, "iteration_id": iteration_id},
                        trace_context=trace_context,
                    ) as packet_obs:
                        packet = self._build_research_packet(
                            resolved_sources,
                            topic=selected_topic,
                            seen_titles=seen_titles,
                            seen_ids=seen_ids,
                            selected_index=iter_num,
                            objective=str(selected_topic) if selected_topic else None,
                            lineage_id=f"lineage-{run_id}",
                            call_id=f"research-{run_id}-{iteration_id}",
                            iteration_id=iteration_id,
                        )
                        if packet_obs is not None and hasattr(packet_obs, "update"):
                            try:
                                packet_obs.update(
                                    output={
                                        "packet_id": packet.packet_id,
                                        "evidence_quality": packet.evidence_quality.value,
                                        "fallback_reason": packet.fallback_reason,
                                        "requested_source_count": packet.requested_sources_count,
                                        "successful_source_count": packet.successful_sources_count,
                                        "claim_count": len(packet.claims),
                                        "source_urls": list(
                                            packet.source_urls.values()
                                        )[:8],
                                    }
                                )
                            except Exception:
                                logger.debug(
                                    "Suppressed exception in _run_once_impl()",
                                    exc_info=True,
                                )
                                pass
                except TypeError:
                    packet = self._build_research_packet(resolved_sources)

            research_planner = ResearchPlanner(memory=memory)
            experiment_planner = ExperimentPlanner(
                catalog=selected_catalog, memory=memory
            )
            with self._checkpoint() as checkpointer:
                graph = build_autonomous_workflow(
                    browser=BrowserAgent(browser),
                    checkpointer=checkpointer,
                    submission_store=submission_store,
                    catalog=selected_catalog,
                    seed_packet=packet,
                    generator=generator,
                    research_agent=self.research_agent,
                    alpha_agent=alpha_agent,
                    evaluation_agent=evaluation_agent,
                    duplicate_check=self.repository.candidate_fingerprint_exists,
                    persist=self._persist,
                    research_planner=research_planner,
                    experiment_planner=experiment_planner,
                    promotion_service=PromotionService(settings=self.settings),
                    llm_client=llm_client,
                    enable_screening=self.settings.research_enable_screening,
                )
                runtime_simulation_settings = (
                    {**DEFAULT_SIMULATION_SETTINGS, **simulation_settings}
                    if simulation_settings is not None
                    else {
                        **DEFAULT_SIMULATION_SETTINGS,
                        **select_optimal_universe(
                            matrix_profiles=self.settings.wqb_simulation_matrix,
                            submitted_records=self.submission_store.list_submitted()
                            if hasattr(self, "submission_store")
                            and self.submission_store
                            else [],
                            mode=self.settings.wqb_universe_routing_mode,
                            step_index=iter_num,
                        ),
                    }
                )
                state = initial_state(
                    run_id=run_id,
                    iteration_id=iteration_id,
                    policy=policy,
                    workflow_mode="autonomous",
                    started_at=started_at or datetime.now(timezone.utc),
                    simulation_settings=runtime_simulation_settings,
                    pipeline_v2_mode=self.settings.wqb_alpha_pipeline_v2_mode,
                    adapter_mode=self.settings.wqb_adapter_mode,
                    research_topic=str(selected_topic) if selected_topic else None,
                )
                if prior_experiments:
                    state["experiments"] = [
                        e.model_dump(mode="json") if hasattr(e, "model_dump") else e
                        for e in prior_experiments[-20:]
                    ]
                self._seed_historical_excluded_expressions(state)
                state["workflow_mode"] = "autonomous"
                state["evaluation_policy"] = evaluation_policy.model_dump(mode="json")
                state["research_memory"] = memory.model_dump(mode="json")
                if trace_context is not None:
                    state["trace_context"] = trace_context
                graph_config = {
                    "configurable": {"thread_id": f"{run_id}:{iteration_id}"}
                }
                try:
                    result = graph.invoke(state, graph_config)
                except (Exception, KeyboardInterrupt) as exc:
                    latest = state
                    try:
                        checkpoint = graph.get_state(graph_config)
                        checkpoint_values = getattr(checkpoint, "values", None)
                        if checkpoint_values:
                            latest = checkpoint_values
                    except Exception as checkpoint_exc:
                        logger.warning(
                            "Could not load latest checkpoint for interrupted run %s: %s",
                            run_id,
                            checkpoint_exc,
                        )
                    return self._finalize_incomplete_graph(
                        GraphStateModel.from_state(latest),
                        reason="RUN_BOUNDARY_INTERRUPTED",
                        error=exc,
                    )
                result_model = GraphStateModel.from_state(result)
                if result_model.status == RunStatus.RUNNING:
                    # Remediation BUG-02: Two-tier defensive reconciliation if research budget was fulfilled
                    max_budget_exps = (
                        result_model.research_budget.max_total_experiments
                        if result_model.research_budget
                        and result_model.research_budget.max_total_experiments > 0
                        else max(result_model.policy.limits.max_iterations * 4, 4)
                    )
                    # ADR-194: Check if candidate achieved PASS or was PROMOTED
                    has_passed_candidate = any(
                        e.evaluation and getattr(e.evaluation, "passed", False)
                        for e in result_model.experiments
                    )
                    is_promote_decision = result_model.research_decision in (
                        ExperimentDecision.PROMOTE,
                        ExperimentDecision.PROMOTE.value,
                        "PROMOTE",
                    )
                    has_successful_submission = (
                        result_model.submission is not None
                        and result_model.submission.status == SubmissionStatus.SUCCEEDED
                    )

                    if (
                        has_passed_candidate
                        or is_promote_decision
                        or len(result_model.experiments) >= max_budget_exps
                        or result_model.consecutive_duplicates >= 5
                    ):
                        terminal_status = (
                            RunStatus.COMPLETED
                            if has_successful_submission
                            else RunStatus.COMPLETED_WITHOUT_SUBMISSION
                        )
                        reconciled = result_model.model_copy(
                            update={
                                "status": terminal_status,
                                "graph_status": terminal_status.value,
                                "current_node": "persist_memory",
                            }
                        )
                        self._persist(reconciled)
                        return reconciled

                    return self._finalize_incomplete_graph(
                        result_model,
                        reason="GRAPH_RETURNED_NON_TERMINAL",
                    )
        return GraphStateModel.from_state(result)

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

        if not self.settings.research_loop_enabled:
            raise RuntimeError("research loop is disabled by policy")
        requested = max_iterations or self.settings.research_max_iterations
        iteration_limit = max(1, min(requested, self.settings.research_max_iterations))
        run_identifier = run_id or f"run-{uuid4()}"
        run_started_at = datetime.now(timezone.utc)
        results: list[GraphStateModel] = []
        accumulated_experiments: list[CandidateExperiment] = []
        consecutive_soft_blocks = 0
        with LangfuseTracer.trace_run(
            run_id=run_identifier,
            metadata={
                "requested_iterations": requested,
                "iteration_limit": iteration_limit,
                "research_loop_enabled": self.settings.research_loop_enabled,
                "wqb_adapter_mode": self.settings.wqb_adapter_mode,
                "source_uris": source_uris or [],
            },
            settings=self.settings,
        ) as run_obs:
            for index in range(1, iteration_limit + 1):
                if self.stop.is_set():
                    logger.info("Emergency stop is active; breaking research loop.")
                    break
                elapsed = (datetime.now(timezone.utc) - run_started_at).total_seconds()
                if elapsed >= self.settings.research_max_duration_seconds:
                    logger.info(
                        "Run duration budget exhausted (%.0fs >= %ds); stopping loop "
                        "before cycle %d. Raise RESEARCH_MAX_DURATION_SECONDS for longer runs.",
                        elapsed,
                        self.settings.research_max_duration_seconds,
                        index,
                    )
                    break
                pause_control = PauseControl(self.settings.pause_path)
                if pause_control.is_paused():  # type: ignore[attr-defined]
                    logger.info(
                        "Research loop paused by control flag; terminating cleanly."
                    )
                    break
                daily_sim_limit = self.settings.wqb_daily_simulation_limit
                if self.settings.wqb_adapter_mode != "fixture" and daily_sim_limit > 0:
                    quota_checker = QuotaGuard(self.engine)
                    sims_used = quota_checker.simulations_used_today()
                    if sims_used >= daily_sim_limit:
                        logger.info(
                            "Daily simulation quota exhausted (%d/%d used today); stopping research loop before cycle %d.",
                            sims_used,
                            daily_sim_limit,
                            index,
                        )
                        break
                submitted_recs: list[Any] = []
                try:
                    if hasattr(self, "submission_store") and self.submission_store:
                        submitted_recs = self.submission_store.list_submitted()
                except Exception as exc:
                    logger.debug(
                        "Failed to query submitted alphas for loop routing: %s", exc
                    )
                chosen_sim_settings = select_optimal_universe(
                    matrix_profiles=self.settings.wqb_simulation_matrix,
                    submitted_records=submitted_recs,
                    mode=self.settings.wqb_universe_routing_mode,
                    step_index=index - 1,
                )
                logger.info(
                    "🔄 [HARVEST CYCLE %d/%d] Starting research harvest cycle (iteration_id=iteration-%d)...",
                    index,
                    iteration_limit,
                    index,
                )
                result = self.run_once(
                    source_uris=source_uris,
                    run_id=run_identifier,
                    iteration_id=f"iteration-{index}",
                    simulation_settings=chosen_sim_settings,
                    started_at=run_started_at,
                    topic=topic,
                    prior_experiments=accumulated_experiments,
                    _sync_os_daily_pnl=index == 1,
                    _trace_run=False,
                )
                results.append(result)
                logger.info(
                    "🏁 [HARVEST CYCLE %d/%d] Cycle completed with status=%s (inner generation=%s, experiments=%d, findings=%d).",
                    index,
                    iteration_limit,
                    result.status.value,
                    result.iteration_id,
                    len(result.experiments),
                    len(result.findings),
                )
                if result.experiments:
                    seen_cids = {
                        getattr(e.candidate, "candidate_id", None)
                        for e in accumulated_experiments
                        if getattr(e, "candidate", None)
                    }
                    for exp in result.experiments:
                        cid = (
                            getattr(exp.candidate, "candidate_id", None)
                            if getattr(exp, "candidate", None)
                            else None
                        )
                        if not cid or cid not in seen_cids:
                            accumulated_experiments.append(exp)
                            if cid:
                                seen_cids.add(cid)
                if result.status in {
                    RunStatus.PAUSED,
                    RunStatus.NEEDS_REVIEW,
                    RunStatus.UNKNOWN_EXTERNAL_RESULT,
                    RunStatus.RATE_LIMITED,
                    RunStatus.AUTH_REQUIRED,
                    RunStatus.FAILED,
                }:
                    break
                if result.status == RunStatus.BLOCKED:
                    hard_reason = _hard_block_reason(result)
                    if hard_reason is not None:
                        logger.info(
                            "Cycle %d blocked by hard gate %s; stopping research loop.",
                            index,
                            hard_reason,
                        )
                        break
                    consecutive_soft_blocks += 1
                    logger.info(
                        "Cycle %d soft-blocked (candidate/hypothesis-level, %d/%d consecutive); "
                        "continuing to next cycle.",
                        index,
                        consecutive_soft_blocks,
                        self.settings.research_max_consecutive_soft_blocks,
                    )
                    if (
                        consecutive_soft_blocks
                        >= self.settings.research_max_consecutive_soft_blocks
                    ):
                        logger.info(
                            "Reached %d consecutive soft-blocked cycles; stopping loop.",
                            consecutive_soft_blocks,
                        )
                        break
                else:
                    consecutive_soft_blocks = 0
            if run_obs is not None and hasattr(run_obs, "update"):
                try:
                    run_obs.update(
                        output={
                            "total_iterations": len(results),
                            "final_status": (
                                results[-1].status.value if results else "EMPTY"
                            ),
                            "statuses": [r.status.value for r in results],
                        }
                    )
                except Exception:
                    logger.debug("Suppressed exception in run_loop()", exc_info=True)
                    pass
        return results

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

    def _persist(self, state: GraphStateModel) -> None:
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
        for finding in state.findings:
            f_category: str | None = None
            raw_f_cat = getattr(finding, "category", None)
            if not raw_f_cat and state.current_hypothesis:
                raw_f_cat = getattr(state.current_hypothesis, "category", None) or (
                    state.current_hypothesis.target_categories[0]
                    if getattr(state.current_hypothesis, "target_categories", None)
                    else None
                )
            if not raw_f_cat and state.research_allocation:
                raw_f_cat = (
                    state.research_allocation.category
                    or state.research_allocation.metadata.get("category")
                )
            if raw_f_cat is not None:
                f_category = (
                    raw_f_cat.value if hasattr(raw_f_cat, "value") else str(raw_f_cat)
                )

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
        ledger_entries: list[LedgerEntry] = []
        for exp in experiments:
            if exp.simulation is None and exp.evaluation is None and not exp.metrics:
                continue

            e_category: str | None = None
            raw_e_cat = getattr(exp, "category", None)
            if not raw_e_cat and state.current_hypothesis:
                raw_e_cat = getattr(state.current_hypothesis, "category", None) or (
                    state.current_hypothesis.target_categories[0]
                    if getattr(state.current_hypothesis, "target_categories", None)
                    else None
                )
            if not raw_e_cat and state.research_allocation:
                raw_e_cat = (
                    state.research_allocation.category
                    or state.research_allocation.metadata.get("category")
                )
            if raw_e_cat is not None:
                e_category = (
                    raw_e_cat.value if hasattr(raw_e_cat, "value") else str(raw_e_cat)
                )

            exp_dec_str = None
            if exp.decision is not None:
                if hasattr(exp.decision, "value"):
                    exp_dec_str = str(exp.decision.value)
                elif hasattr(exp.decision, "passed"):
                    exp_dec_str = "ACCEPT" if exp.decision.passed else "REJECT"
                else:
                    exp_dec_str = str(exp.decision)
            elif exp.evaluation is not None:
                exp_dec_str = "ACCEPT" if exp.evaluation.passed else "REJECT"

            self.repository.save_experiment(
                run_id=state.run_id,
                experiment_id=exp.experiment_id,
                hypothesis_id=exp.hypothesis_id,
                candidate_id=exp.candidate.candidate_id,
                parent_experiment_id=exp.parent_experiment_id,
                experiment_type=exp.experiment_type.value,
                decision=exp_dec_str,
                metrics=exp.metrics,
                rejection_reasons=exp.rejection_reasons,
                analysis=exp.analysis,
                category=e_category,
            )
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
            ledger_entries.append(
                LedgerEntry(
                    entry_id=f"ledger-{state.run_id}-{state.iteration_id}-{exp.experiment_id}"[
                        :128
                    ],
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
                    factor_family=e_category,
                    universe=str(simulation_settings.get("universe", "TOP3000")),
                    region=str(simulation_settings.get("region", "USA")),
                    delay=str(simulation_settings.get("delay", "1")),
                    status=exp.candidate.status.value,
                    parameters=dict(getattr(exp, "experiment_config", {}) or {}),
                    metrics={
                        str(key): float(value)
                        for key, value in exp.metrics.items()
                        if isinstance(value, (int, float))
                        and not isinstance(value, bool)
                    },
                    rejection_reasons=list(exp.rejection_reasons),
                    lineage=list(exp.lineage),
                    metadata={
                        "iteration_id": state.iteration_id,
                        "simulation_id": (
                            exp.simulation.external_id
                            if exp.simulation is not None
                            else None
                        ),
                    },
                )
            )
        if ledger_entries:
            self.repository.save_ledger_entries(ledger_entries)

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
