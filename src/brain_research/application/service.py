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
)
from brain_research.persistence.runtime_support import (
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


class _RunOnceExecution:
    """Method-object form of `AutonomousRunService._run_once_impl`: locals become attributes, phases become methods."""

    def __init__(self, owner: "AutonomousRunService") -> None:
        self.owner = owner
        self.packet: ResearchPacket | None = None

    def _load_memory_snapshot(self) -> None:
        """Load persisted research memory and the cartography snapshot."""
        with LangfuseTracer.trace_span(
            "db:load_research_memory",
            input_data={"run_id": self.run_id, "iteration_id": self.iteration_id},
            metadata={"run_id": self.run_id, "iteration_id": self.iteration_id},
            trace_context=self.trace_context,
        ) as self.memory_obs:
            self.memory_data = self.owner.repository.load_research_memory()
            if self.memory_obs is not None and hasattr(self.memory_obs, "update"):
                try:
                    self.memory_obs.update(
                        output={
                            "finding_count": len(self.memory_data.get("findings", [])),
                            "hypothesis_count": len(
                                self.memory_data.get("hypotheses", [])
                            ),
                            "experiment_count": len(
                                self.memory_data.get("experiments", [])
                            ),
                            "known_correlation_count": len(
                                self.memory_data.get("known_correlations", [])
                            ),
                        }
                    )
                except Exception:
                    logger.debug(
                        "Suppressed exception in _run_once_impl()", exc_info=True
                    )
                    pass
        self.cartography_data = self.memory_data.get("cartography")
        self.cartography = (
            FactorCartography.model_validate(self.cartography_data)
            if self.cartography_data
            else FactorCartography()
        )

    def _collect_seen_identifiers(self) -> None:
        """Collect already-seen hypothesis titles/ids from persisted memory."""
        self.seen_titles: set[str] = set()
        self.seen_ids: set[str] = set()
        for h in self.memory_data.get("hypotheses", []):
            if isinstance(h, dict):
                self.t = h.get("title")
                if self.t and isinstance(self.t, str) and self.t.strip():
                    self.seen_titles.add(self.t.strip())
                self.anom = h.get("anomaly_name")
                if self.anom and isinstance(self.anom, str) and self.anom.strip():
                    self.seen_titles.add(self.anom.strip())
                self.cit = h.get("source_citation")
                if self.cit and isinstance(self.cit, str) and self.cit.strip():
                    self.seen_titles.add(self.cit.strip())
                self.hid = h.get("hypothesis_id")
                if self.hid and isinstance(self.hid, str) and self.hid.strip():
                    self.seen_ids.add(self.hid.strip())
                self.prov = h.get("provenance_refs", [])
                if isinstance(self.prov, list):
                    for p in self.prov:
                        if isinstance(p, str) and p.strip():
                            self.seen_ids.add(p.strip())
            elif hasattr(h, "title"):
                self.t = getattr(h, "title", None)
                if self.t and isinstance(self.t, str) and self.t.strip():
                    self.seen_titles.add(self.t.strip())
                self.anom = getattr(h, "anomaly_name", None)
                if self.anom and isinstance(self.anom, str) and self.anom.strip():
                    self.seen_titles.add(self.anom.strip())
                self.cit = getattr(h, "source_citation", None)
                if self.cit and isinstance(self.cit, str) and self.cit.strip():
                    self.seen_titles.add(self.cit.strip())
                self.hid = getattr(h, "hypothesis_id", None)
                if self.hid and isinstance(self.hid, str) and self.hid.strip():
                    self.seen_ids.add(self.hid.strip())
                self.prov = getattr(h, "provenance_refs", None)
                if isinstance(self.prov, list):
                    for p in self.prov:
                        if isinstance(p, str) and p.strip():
                            self.seen_ids.add(p.strip())

        for f in self.memory_data.get("findings", []):
            if isinstance(f, dict):
                self.stmt = f.get("hypothesis_statement")
                if self.stmt and isinstance(self.stmt, str) and self.stmt.strip():
                    self.seen_titles.add(self.stmt.strip())
                self.ev = f.get("evidence_summary")
                if self.ev and isinstance(self.ev, str) and self.ev.strip():
                    self.seen_titles.add(self.ev.strip())
                self.anom = f.get("anomaly_name")
                if self.anom and isinstance(self.anom, str) and self.anom.strip():
                    self.seen_titles.add(self.anom.strip())
                self.prov = f.get("provenance_refs", [])
                if isinstance(self.prov, list):
                    for p in self.prov:
                        if isinstance(p, str) and p.strip():
                            self.seen_ids.add(p.strip())
            elif hasattr(f, "hypothesis_statement"):
                self.stmt = getattr(f, "hypothesis_statement", None)
                if self.stmt and isinstance(self.stmt, str) and self.stmt.strip():
                    self.seen_titles.add(self.stmt.strip())

    def _resolve_iteration_offset(self) -> None:
        """Derive the iteration counter and historical offset for this run."""
        self.iter_num = 0
        if self.iteration_id:
            if "-" in self.iteration_id and self.iteration_id.split("-")[-1].isdigit():
                self.raw_idx = int(self.iteration_id.split("-")[-1])
                self.iter_num = (
                    max(0, self.raw_idx - 1) if self.raw_idx >= 1 else self.raw_idx
                )
            elif self.iteration_id.isdigit():
                self.raw_idx = int(self.iteration_id)
                self.iter_num = (
                    max(0, self.raw_idx - 1) if self.raw_idx >= 1 else self.raw_idx
                )
            else:
                import hashlib

                self.iter_num = (
                    int(hashlib.md5(self.iteration_id.encode()).hexdigest()[:6], 16)
                    % 30
                )

        self.repo = getattr(self.owner, "repository", None)
        self.historical_offset = 0
        if self.repo is not None:
            if hasattr(self.repo, "count_completed_runs"):
                try:
                    self.historical_offset = int(self.repo.count_completed_runs())
                except Exception:
                    self.historical_offset = 0
            elif hasattr(self.repo, "list_runs"):
                try:
                    self.historical_offset = len(self.repo.list_runs(limit=200))
                except Exception:
                    self.historical_offset = 0

    def _open_browser_session(self) -> None:
        """Build the policy snapshot, quota guard and browser adapter."""
        self.selected_topic = self.topic  # Free-form topic or None (ADR-218)

        self.policy = PolicySnapshot(
            version=f"runtime-{datetime.now(timezone.utc).date().isoformat()}",
            enable_screening=self.owner.settings.research_enable_screening,
            autonomous_submit_enabled=(
                not self.validation_only
                and self.owner.settings.wqb_autonomous_submit_enabled
                and self.owner.policy_approval.is_approved()
            ),
            submit_contract_verified=self.owner.settings.wqb_submit_contract_verified,
            browser_automation_enabled=self.owner.settings.wqb_browser_automation_enabled,
            limits=RunLimits(
                max_iterations=self.owner.settings.research_max_iterations,
                max_duration_seconds=self.owner.settings.research_max_duration_seconds,
                max_llm_cost=self.owner.settings.research_max_cost,
                max_llm_tokens=self.owner.settings.research_max_tokens,
                max_simulations=self.owner.settings.wqb_daily_simulation_limit,
                max_submissions=self.owner.settings.wqb_daily_submission_limit,
                concurrency=1,
            ),
        )
        self.quota = QuotaGuard(self.owner.engine)
        self.browser = self.owner._create_browser_adapter(
            self.quota, lease_renewer=self.lease_renewer
        )
        if self._sync_os_daily_pnl and hasattr(self.browser, "sync_os_daily_pnl"):
            try:
                self.browser.sync_os_daily_pnl(engine=self.owner.engine)
            except Exception as sync_exc:
                logger.warning("Startup OS daily PnL sync skipped: %s", sync_exc)
        self.selected_catalog: BrainCatalog

    def _select_catalog(self) -> None:
        """Read the live catalog or fall back to the default catalog."""
        self.is_synthetic = self.owner.settings.wqb_adapter_mode == "fixture"
        if hasattr(self.browser, "read_catalog"):
            try:
                self.selected_catalog = self.browser.read_catalog()
            except Exception as cat_exc:
                if not self.is_synthetic:
                    raise BrowserContractError(
                        f"Verified catalog snapshot unavailable for real execution mode: {cat_exc}"
                    ) from cat_exc
                self.selected_catalog = default_catalog()
                self.selected_catalog = self.selected_catalog.model_copy(
                    update={"catalog_version": "synthetic-default-v1"}
                )
        else:
            if not self.is_synthetic:
                raise BrowserContractError(
                    "Browser adapter does not expose read_catalog for real execution mode"
                )
            self.selected_catalog = default_catalog().model_copy(
                update={"catalog_version": "synthetic-default-v1"}
            )

    def _hydrate_research_memory(self) -> None:
        """Rebuild ResearchMemory and prior experiments from persisted payloads."""
        self.contextual_patterns: list[ContextualPattern] = []
        for p in self.memory_data.get("contextual_patterns", []):
            try:
                if isinstance(p, dict):
                    self.contextual_patterns.append(ContextualPattern.model_validate(p))
                elif isinstance(p, ContextualPattern):
                    self.contextual_patterns.append(p)
            except Exception as exc:
                logger.warning("Failed to validate contextual pattern: %s", exc)

        self.known_correlations = [
            c
            for c in self.memory_data.get("known_correlations", [])
            if isinstance(c, dict)
        ]
        self.promising_alphas = [
            p
            for p in self.memory_data.get("promising_alphas", [])
            if isinstance(p, str)
        ]
        self.rejected_patterns = [
            r
            for r in self.memory_data.get("rejected_patterns", [])
            if isinstance(r, str)
        ]
        self.memory = ResearchMemory(
            findings=[
                ResearchFinding.model_validate(f)
                for f in self.memory_data.get("findings", [])
            ],
            hypotheses=[
                ResearchHypothesis.model_validate(h)
                for h in self.memory_data.get("hypotheses", [])
            ],
            known_correlations=self.known_correlations,
            promising_alphas=self.promising_alphas,
            rejected_patterns=self.rejected_patterns,
            cartography=self.cartography,
            contextual_patterns=self.contextual_patterns,
        )
        for self.exp_dict in self.memory_data.get("experiments", []):
            try:
                self.memory.add_experiment(self.exp_dict)
            except Exception as exc:
                logger.warning(
                    "Failed to hydrate historical experiment %s: %s",
                    self.exp_dict.get("experiment_id"),
                    exc,
                )
        self.submission_store = SqlAlchemySubmissionStore(self.owner.engine)
        try:
            self.submitted_alphas = self.submission_store.list_submitted()
            self.hydrated = self.memory.hydrate_from_submitted_alphas(
                self.submitted_alphas
            )
            logger.info(
                "Hydrated %d submitted alphas into research memory",
                self.hydrated,
            )
        except Exception as exc:
            logger.warning(
                "Failed to hydrate submitted alphas into research memory: %s",
                exc,
            )

    def _build_agents(self) -> None:
        """Construct the generator, agents and research generator for this run."""
        self.resolved_model_name = self.llm_client.model_name
        if not self.resolved_model_name:
            raise BrowserContractError(
                "live autonomous runs require a valid resolved LLM model name"
            )
        self.generator = AlphaGenerator(
            client=self.llm_client,
            catalog=self.selected_catalog,
            max_candidates=self.owner.settings.research_max_candidates,
            temperature=self.owner.settings.llm_generation_temperature,
        )
        self.evaluation_policy = EvaluationPolicy(
            version="evaluation-adaptive-v3",
            min_sharpe=self.owner.settings.evaluation_min_sharpe,
            min_fitness=self.owner.settings.evaluation_min_fitness,
            min_test_sharpe=None,
            min_test_fitness=None,
            max_train_test_sharpe_gap=None,
            max_turnover=self.owner.settings.evaluation_max_turnover,
            require_metrics=["sharpe", "fitness"],
            require_metric_sets=["train"],
            require_authoritative_metrics=False,
            enforce_wq_checks=True,
            reject_grades=[],
        )
        self.alpha_agent = AlphaAgent(self.generator, catalog=self.selected_catalog)
        self.evaluation_agent = EvaluationAgent(self.evaluation_policy)

        from brain_research.application.research_synthesis import (
            PureLLMResearchGenerator,
            SemanticResearchDeduplicator,
        )

        self.research_gen = PureLLMResearchGenerator(
            client=self.llm_client,
            settings=self.owner.settings,
            catalog=self.selected_catalog,
        )
        self.historical_hypotheses: list[dict[str, Any]] = []
        try:
            self.historical_hypotheses = (
                self.owner.repository.load_historical_hypothesis_signatures(limit=500)
            )
        except Exception as exc:
            logger.debug("Failed to load historical hypothesis signatures: %s", exc)

        self.research_dedup = SemanticResearchDeduplicator(
            memory=self.memory,
            threshold=self.owner.settings.research_semantic_dedup_threshold,
            max_retries=self.owner.settings.research_max_dedup_retries,
            existing_items=self.historical_hypotheses,
        )
        self.owner.research_agent.research_generator = self.research_gen
        self.owner.research_agent.research_deduplicator = self.research_dedup

    def _resolve_source_uris(self) -> None:
        """Resolve the source URIs for the research packet under a trace span."""
        with LangfuseTracer.trace_span(
            "research:resolve_sources",
            input_data={
                "topic": str(self.selected_topic) if self.selected_topic else None,
                "iteration_index": self.iter_num,
                "provided_source_count": len(self.source_uris or []),
            },
            metadata={"run_id": self.run_id, "iteration_id": self.iteration_id},
            trace_context=self.trace_context,
        ) as self.source_obs:
            try:
                self.resolved_sources = self.source_uris or self.owner._resolve_sources(
                    self.selected_topic,
                    iteration_index=self.iter_num,
                    run_id=self.run_id,
                    historical_runs_count=self.historical_offset,
                )
            except TypeError:
                self.resolved_sources = self.source_uris or self.owner._resolve_sources(
                    self.selected_topic,
                    iteration_index=self.iter_num,
                )
            if self.source_obs is not None and hasattr(self.source_obs, "update"):
                try:
                    self.source_obs.update(
                        output={
                            "source_count": len(self.resolved_sources),
                            "source_uris": self.resolved_sources[:8],
                            "source_selection": "provided"
                            if self.source_uris
                            else "topical",
                        }
                    )
                except Exception:
                    logger.debug(
                        "Suppressed exception in _run_once_impl()",
                        exc_info=True,
                    )
                    pass

    def _build_packet_from_sources(self) -> None:
        """Build the research packet from the resolved sources."""
        try:
            with LangfuseTracer.trace_span(
                "research:build_packet",
                input_data={
                    "source_count": len(self.resolved_sources),
                    "topic": str(self.selected_topic) if self.selected_topic else None,
                },
                metadata={"run_id": self.run_id, "iteration_id": self.iteration_id},
                trace_context=self.trace_context,
            ) as self.packet_obs:
                self.packet = self.owner._build_research_packet(
                    self.resolved_sources,
                    topic=self.selected_topic,
                    seen_titles=self.seen_titles,
                    seen_ids=self.seen_ids,
                    selected_index=self.iter_num,
                    objective=str(self.selected_topic) if self.selected_topic else None,
                    lineage_id=f"lineage-{self.run_id}",
                    call_id=f"research-{self.run_id}-{self.iteration_id}",
                    iteration_id=self.iteration_id,
                )
                if self.packet_obs is not None and hasattr(self.packet_obs, "update"):
                    try:
                        self.packet_obs.update(
                            output={
                                "packet_id": self.packet.packet_id,
                                "evidence_quality": self.packet.evidence_quality.value,
                                "fallback_reason": self.packet.fallback_reason,
                                "requested_source_count": self.packet.requested_sources_count,
                                "successful_source_count": self.packet.successful_sources_count,
                                "claim_count": len(self.packet.claims),
                                "source_urls": list(self.packet.source_urls.values())[
                                    :8
                                ],
                            }
                        )
                    except Exception:
                        logger.debug(
                            "Suppressed exception in _run_once_impl()",
                            exc_info=True,
                        )
                        pass
        except TypeError:
            self.packet = self.owner._build_research_packet(self.resolved_sources)

    def _resolve_research_packet(self) -> None:
        """Resolve the research packet from sources or the pure-LLM generator."""
        self.packet = None
        if (
            self.source_uris
            or self.owner.settings.research_engine_mode != "pure_llm"
            or self.owner.settings.wqb_adapter_mode == "fixture"
        ):
            self._resolve_source_uris()
            self._build_packet_from_sources()

    def _compile_graph(self) -> None:
        """Compile the autonomous workflow graph with this run's collaborators."""
        self.graph = build_autonomous_workflow(
            browser=BrowserAgent(self.browser),
            checkpointer=self.checkpointer,
            submission_store=self.submission_store,
            catalog=self.selected_catalog,
            seed_packet=self.packet,
            generator=self.generator,
            research_agent=self.owner.research_agent,
            alpha_agent=self.alpha_agent,
            evaluation_agent=self.evaluation_agent,
            duplicate_check=self.owner.repository.candidate_fingerprint_exists,
            persist=self.owner._persist,
            research_planner=self.research_planner,
            experiment_planner=self.experiment_planner,
            promotion_service=PromotionService(settings=self.owner.settings),
            llm_client=self.llm_client,
            enable_screening=self.owner.settings.research_enable_screening,
        )

    def _resolve_simulation_settings(self) -> None:
        """Pick explicit or routed simulation settings for the run."""
        self.runtime_simulation_settings = (
            {**DEFAULT_SIMULATION_SETTINGS, **self.simulation_settings}
            if self.simulation_settings is not None
            else {
                **DEFAULT_SIMULATION_SETTINGS,
                **select_optimal_universe(
                    matrix_profiles=self.owner.settings.wqb_simulation_matrix,
                    submitted_records=self.owner.submission_store.list_submitted()
                    if hasattr(self.owner, "submission_store")
                    and self.owner.submission_store
                    else [],
                    mode=self.owner.settings.wqb_universe_routing_mode,
                    step_index=self.iter_num,
                ),
            }
        )

    def _seed_initial_state(self) -> None:
        """Build the initial graph state and its invocation config."""
        self.state = initial_state(
            run_id=self.run_id,
            iteration_id=self.iteration_id,
            policy=self.policy,
            workflow_mode="autonomous",
            started_at=self.started_at or datetime.now(timezone.utc),
            simulation_settings=self.runtime_simulation_settings,
            pipeline_v2_mode=self.owner.settings.wqb_alpha_pipeline_v2_mode,
            adapter_mode=self.owner.settings.wqb_adapter_mode,
            research_topic=str(self.selected_topic) if self.selected_topic else None,
        )
        if self.prior_experiments:
            self.state["experiments"] = [
                e.model_dump(mode="json") if hasattr(e, "model_dump") else e
                for e in self.prior_experiments[-20:]
            ]
        self.owner._seed_historical_excluded_expressions(self.state)
        self.state["workflow_mode"] = "autonomous"
        self.state["evaluation_policy"] = self.evaluation_policy.model_dump(mode="json")
        self.state["research_memory"] = self.memory.model_dump(mode="json")
        if self.trace_context is not None:
            self.state["trace_context"] = self.trace_context
        self.graph_config = {
            "configurable": {"thread_id": f"{self.run_id}:{self.iteration_id}"}
        }

    def _invoke_graph(self) -> GraphStateModel | None:
        """Invoke the graph; finalize as incomplete when interrupted."""
        try:
            self.result = self.graph.invoke(self.state, self.graph_config)
        except (Exception, KeyboardInterrupt) as exc:
            self.latest = self.state
            try:
                self.checkpoint = self.graph.get_state(self.graph_config)
                self.checkpoint_values = getattr(self.checkpoint, "values", None)
                if self.checkpoint_values:
                    self.latest = self.checkpoint_values
            except Exception as checkpoint_exc:
                logger.warning(
                    "Could not load latest checkpoint for interrupted run %s: %s",
                    self.run_id,
                    checkpoint_exc,
                )
            return self.owner._finalize_incomplete_graph(
                GraphStateModel.from_state(self.latest),
                reason="RUN_BOUNDARY_INTERRUPTED",
                error=exc,
            )
        return None

    def _reconcile_graph_result(self) -> GraphStateModel | None:
        """Reconcile a graph that returned while still marked RUNNING."""
        self.result_model = GraphStateModel.from_state(self.result)
        if self.result_model.status == RunStatus.RUNNING:
            # Remediation BUG-02: Two-tier defensive reconciliation if research budget was fulfilled
            self.max_budget_exps = (
                self.result_model.research_budget.max_total_experiments
                if self.result_model.research_budget
                and self.result_model.research_budget.max_total_experiments > 0
                else max(self.result_model.policy.limits.max_iterations * 4, 4)
            )
            # ADR-194: Check if candidate achieved PASS or was PROMOTED
            self.has_passed_candidate = any(
                e.evaluation and getattr(e.evaluation, "passed", False)
                for e in self.result_model.experiments
            )
            self.is_promote_decision = self.result_model.research_decision in (
                ExperimentDecision.PROMOTE,
                ExperimentDecision.PROMOTE.value,
                "PROMOTE",
            )
            self.has_successful_submission = (
                self.result_model.submission is not None
                and self.result_model.submission.status == SubmissionStatus.SUCCEEDED
            )

            if (
                self.has_passed_candidate
                or self.is_promote_decision
                or len(self.result_model.experiments) >= self.max_budget_exps
                or self.result_model.consecutive_duplicates >= 5
            ):
                self.terminal_status = (
                    RunStatus.COMPLETED
                    if self.has_successful_submission
                    else RunStatus.COMPLETED_WITHOUT_SUBMISSION
                )
                self.reconciled = self.result_model.model_copy(
                    update={
                        "status": self.terminal_status,
                        "graph_status": self.terminal_status.value,
                        "current_node": "persist_memory",
                    }
                )
                self.owner._persist(self.reconciled)
                return self.reconciled

            return self.owner._finalize_incomplete_graph(
                self.result_model,
                reason="GRAPH_RETURNED_NON_TERMINAL",
            )
        return None

    def run(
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
        self.source_uris = source_uris
        self.run_id = run_id
        self.iteration_id = iteration_id
        self.simulation_settings = simulation_settings
        self.started_at = started_at
        self.lease_renewer = lease_renewer
        self.topic = topic
        self.validation_only = validation_only
        self.prior_experiments = prior_experiments
        self._sync_os_daily_pnl = _sync_os_daily_pnl
        self.trace_context = trace_context
        self._load_memory_snapshot()

        self._collect_seen_identifiers()

        self._resolve_iteration_offset()

        self._open_browser_session()
        self._select_catalog()

        self._hydrate_research_memory()

        with OpenAICompatibleClient(self.owner.settings) as self.llm_client:
            self._build_agents()

            self._resolve_research_packet()

            self.research_planner = ResearchPlanner(memory=self.memory)
            self.experiment_planner = ExperimentPlanner(
                catalog=self.selected_catalog, memory=self.memory
            )
            with self.owner._checkpoint() as self.checkpointer:
                self._compile_graph()
                self._resolve_simulation_settings()
                self._seed_initial_state()
                early = self._invoke_graph()
                if early is not None:
                    return early
                early = self._reconcile_graph_result()
                if early is not None:
                    return early
        return GraphStateModel.from_state(self.result)


class _RunLoopExecution:
    """Method-object form of `AutonomousRunService.run_loop`: locals become attributes, phases become methods."""

    def __init__(self, owner: "AutonomousRunService") -> None:
        self.owner = owner
        self.index = 0
        self.consecutive_soft_blocks = 0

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
            step_index=self.index - 1,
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
            _sync_os_daily_pnl=self.index == 1,
            _trace_run=False,
        )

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

    def _stop_after_cycle(self) -> bool | None:
        """Decide from the cycle status whether the loop must stop."""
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
                    self.run_obs.update(
                        output={
                            "total_iterations": len(self.results),
                            "final_status": (
                                self.results[-1].status.value
                                if self.results
                                else "EMPTY"
                            ),
                            "statuses": [r.status.value for r in self.results],
                        }
                    )
                except Exception:
                    logger.debug("Suppressed exception in run_loop()", exc_info=True)
                    pass
        return self.results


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
        return _RunOnceExecution(self).run(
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

    def _persist(self, state: GraphStateModel) -> None:
        self._persist_run_state(state)
        experiments, pending_candidate, persisted_candidates = (
            self._persist_experiment_candidates(state)
        )
        self._persist_pending_candidate(state, pending_candidate, persisted_candidates)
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
