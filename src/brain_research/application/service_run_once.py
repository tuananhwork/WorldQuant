"""Service run once helpers split from service."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.agents.browser_agent import BrowserAgent
from brain_research.agents.evaluation_agent import EvaluationAgent
from brain_research.application.contracts import (
    BrowserContractError,
    LeaseRenewer,
)
from brain_research.application.generation import AlphaGenerator
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.application.planner import (
    ExperimentPlanner,
    ResearchPlanner,
    select_optimal_universe,
)
from brain_research.application.promotion import PromotionService
from brain_research.application.tracing_core import LangfuseTracer
from brain_research.domain.alpha import default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.cartography import FactorCartography
from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.memory_items import ContextualPattern
from brain_research.domain.models import CandidateExperiment, ExperimentDecision
from brain_research.domain.models_core import (
    DEFAULT_SIMULATION_SETTINGS,
    PolicySnapshot,
    RunLimits,
    RunStatus,
    SubmissionStatus,
)
from brain_research.domain.models_research import (
    ResearchFinding,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.graph.autonomous import build_autonomous_workflow
from brain_research.graph.state import GraphStateModel, initial_state
from brain_research.persistence.runtime import (
    QuotaGuard,
)
from brain_research.persistence.submissions import SqlAlchemySubmissionStore

if TYPE_CHECKING:
    from brain_research.application.service import AutonomousRunService

logger = logging.getLogger(__name__)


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

        from brain_research.application.research_dedup import (
            SemanticResearchDeduplicator,
        )
        from brain_research.application.research_synthesis import (
            PureLLMResearchGenerator,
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
