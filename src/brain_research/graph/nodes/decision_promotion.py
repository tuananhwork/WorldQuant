"""Optimization, robustness, promotion, and submission nodes."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import Any

from brain_research.application.contracts import (
    BrowserAdapter,
    SubmissionStore,
)
from brain_research.application.optimizer import AlphaOptimizerEngine
from brain_research.application.platform_checks import (
    PlatformCheckSnapshot,
    refresh_platform_checks,
)
from brain_research.application.portfolio import PortfolioIntelligence
from brain_research.application.promotion import PromotionService
from brain_research.application.robustness import RobustnessService
from brain_research.application.routing_policy import HARVESTED_DISPOSITION
from brain_research.application.submission import SubmissionService
from brain_research.config import load_settings
from brain_research.domain.alpha import default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import (
    DEFAULT_SIMULATION_SETTINGS,
    RunStatus,
    SubmissionStatus,
)
from brain_research.domain.models_execution import SubmissionRecord, SubmissionRequest
from brain_research.domain.readiness import (
    CandidateReadiness,
    CandidateReadinessDecision,
    CandidateReadinessService,
)
from brain_research.domain.run_state import (
    GraphState,
    GraphStateModel,
)
from brain_research.graph.nodes.common import (
    _with_event,
    logger,
)
from brain_research.graph.nodes.promotion_optimize import (
    _OptimizeStage,
)
from brain_research.graph.nodes.promotion_robustness import (
    _RobustnessStage,
)
from brain_research.graph.nodes.promotion_submit import (
    _BrowserSubmitStage,
)
from brain_research.graph.operation_keys import _submission_operation_key
from brain_research.graph.submission_workflow_nodes import (
    _harvest_memory_payload,
    _preflight_blocked,
)


def _optimize_agent(
    browser: BrowserAdapter,
    optimizer_engine: AlphaOptimizerEngine | None = None,
    catalog: BrainCatalog | None = None,
    modeler: Any | None = None,
    alpha_agent: Any | None = None,
) -> Callable[[GraphState], GraphState]:
    from brain_research.config import load_settings

    settings = load_settings()
    active_modeler = modeler or (
        getattr(alpha_agent, "modeler", None) if alpha_agent else None
    )
    if (
        active_modeler is None
        and optimizer_engine is not None
        and getattr(optimizer_engine, "modeler", None) is not None
    ):
        active_modeler = optimizer_engine.modeler
    if active_modeler is None:
        try:
            from brain_research.agents.alpha.modeler import AlphaModeler
            from brain_research.application.llm import OpenAICompatibleClient

            active_modeler = AlphaModeler(
                catalog=catalog or default_catalog(),
                client=OpenAICompatibleClient(settings),
            )
        except Exception:
            active_modeler = None

    engine = optimizer_engine or AlphaOptimizerEngine(
        catalog=catalog or default_catalog(),
        max_steps=settings.optimizer_max_steps,
        min_improvement=settings.optimizer_min_improvement,
        modeler=active_modeler,
    )
    if engine.modeler is None and active_modeler is not None:
        engine.modeler = active_modeler

    def node(state: GraphState) -> GraphState:
        return _OptimizeStage(browser, engine, settings).run(state)

    return node


def _robustness_agent(
    browser: BrowserAdapter,
    robustness_service: RobustnessService | None = None,
    catalog: BrainCatalog | None = None,
    early_stop_on_first_failure: bool = False,
) -> Callable[[GraphState], GraphState]:
    service = robustness_service or RobustnessService(
        catalog or default_catalog(),
        early_stop_on_first_failure=early_stop_on_first_failure,
    )

    def node(state: GraphState) -> GraphState:
        return _RobustnessStage(browser, service).run(state)

    return node


def _promotion_agent(
    portfolio_intelligence: PortfolioIntelligence | None = None,
    promotion_service: PromotionService | None = None,
    submission_store: SubmissionStore | None = None,
) -> Callable[[GraphState], GraphState]:
    port_intel = portfolio_intelligence or PortfolioIntelligence()
    promo_svc = promotion_service or PromotionService()
    sub_store = submission_store

    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        if current.candidate is None:
            output = _with_event(
                current, "promotion_agent", "PROMOTION_SKIPPED", reason="NO_CANDIDATE"
            )
            output["status"] = RunStatus.BLOCKED.value
            return output
        active_candidate = current.candidate
        existing_portfolio: list[str] = []
        if current.research_memory:
            mem = ResearchMemory.from_payload(current.research_memory)
            existing_portfolio = [
                e.expression
                for e in mem.experiments
                if e.metrics.get("sharpe", 0) >= 1.25
            ]

        if sub_store is not None:
            try:
                sub_records = (
                    sub_store.list_submitted()
                    if hasattr(sub_store, "list_submitted")
                    else (
                        sub_store.get_submitted_alphas()
                        if hasattr(sub_store, "get_submitted_alphas")
                        else []
                    )
                )
                for rec in sub_records:
                    rec_expr = getattr(rec, "expression", None)
                    if rec_expr and rec_expr not in existing_portfolio:
                        existing_portfolio.append(rec_expr)
                port_intel.hydrate_from_submission_store(sub_store)
            except Exception as store_exc:
                logger.debug(
                    "Failed populating submitted alphas into portfolio assessment: %s",
                    store_exc,
                )

        candidate_sharpe = (
            current.evaluation.scorecard.get("sharpe", 0.0)
            if current.evaluation
            else 0.0
        )
        port_assessment = port_intel.assess_candidate(
            candidate=active_candidate,
            existing_portfolio=existing_portfolio,
            candidate_sharpe=candidate_sharpe,
        )

        promo_decision = promo_svc.certify_candidate(
            candidate=active_candidate,
            evaluation=current.evaluation,
            robustness=current.robustness_report,
            portfolio=port_assessment,
            research_packet=current.research_packet,
        )

        output = _with_event(
            current,
            "promotion_agent",
            "PROMOTION_EVALUATED",
            stage=promo_decision.stage.value,
            promoted=promo_decision.promoted,
            passed_gates=promo_decision.passed_gates,
            rejection_reasons=promo_decision.rejection_reasons,
        )
        readiness = CandidateReadinessService.assess(
            candidate=active_candidate,
            simulation=current.simulation,
            evaluation=current.evaluation,
            promotion=promo_decision,
            robustness=current.robustness_report,
            portfolio=port_assessment,
            policy=current.policy,
        )
        output["portfolio_assessment"] = port_assessment.model_dump(mode="json")
        output["promotion_decision"] = promo_decision.model_dump(mode="json")
        output["candidate_readiness"] = readiness.model_dump(mode="json")
        output["status"] = RunStatus.RUNNING.value
        return output

    return node


def _known_correlation_block(
    current: GraphStateModel, candidate: AlphaCandidate
) -> GraphState | None:
    """Block when research memory already knows a correlated alpha."""
    if not current.research_memory:
        return None
    memory = ResearchMemory.from_payload(current.research_memory)
    is_corr, max_corr, corr_id = memory.is_known_correlated(
        candidate.expression, threshold=load_settings().evaluation_max_correlation
    )
    if not is_corr:
        return None
    return _preflight_blocked(
        current,
        "KNOWN_SELF_CORRELATION_PRECHECK",
        max_correlation=max_corr,
        correlated_alpha_id=corr_id,
    )


def _harvest_submission_record(
    current: GraphStateModel,
    active_candidate: AlphaCandidate,
    platform: PlatformCheckSnapshot | None = None,
) -> SubmissionRecord:
    """Build the PENDING_APPROVAL record for a harvested alpha."""
    alpha_id = (
        current.simulation.alpha_id or current.simulation.external_id
        if current.simulation
        else None
    )
    op_key = _submission_operation_key(
        current.run_id,
        current.iteration_id,
        active_candidate.candidate_id,
    )
    sim_metrics = dict(current.simulation.metrics if current.simulation else {})
    sim_checks = list(
        current.simulation.checks
        if current.simulation and current.simulation.checks
        else []
    )
    req_hash = hashlib.sha256(f"{op_key}:{alpha_id}".encode()).hexdigest()
    sub_rec = SubmissionRecord(
        operation_key=op_key,
        candidate_id=active_candidate.candidate_id,
        candidate_fingerprint=active_candidate.fingerprint,
        request_hash=req_hash,
        status=SubmissionStatus.PENDING,
        alpha_id=alpha_id,
        external_id=alpha_id,
        stage="HARVESTED",
        evidence_refs=list(
            current.simulation.evidence_refs
            if current.simulation
            else [active_candidate.candidate_id]
        ),
        sharpe=float(sim_metrics.get("sharpe", 0.0))
        if "sharpe" in sim_metrics
        else None,
        fitness=float(sim_metrics.get("fitness", 0.0))
        if "fitness" in sim_metrics
        else None,
        turnover=float(sim_metrics.get("turnover", 0.0))
        if "turnover" in sim_metrics
        else None,
        returns=float(sim_metrics.get("returns", 0.0))
        if "returns" in sim_metrics
        else None,
        expression=active_candidate.expression,
        checks=platform.checks if platform is not None else sim_checks,
        self_correlation=(
            platform.self_correlation
            if platform is not None and platform.self_correlation is not None
            else (
                current.evaluation.scorecard.get("self_correlation")
                if current.evaluation
                else None
            )
        ),
        settings=dict(
            (current.simulation.settings if current.simulation else None)
            or current.simulation_settings
            or {}
        ),
    )
    return sub_rec


def _harvest_alpha(
    current: GraphStateModel,
    active_candidate: AlphaCandidate,
    submission_store: SubmissionStore | None,
    platform: PlatformCheckSnapshot | None = None,
) -> GraphState:
    """ADR-134 & ADR-204: persist a policy-deferred alpha as PENDING_APPROVAL."""
    if submission_store is not None:
        sub_rec = _harvest_submission_record(current, active_candidate, platform)
        try:
            submission_store.create_pending(sub_rec)
        except Exception as exc:
            logger.warning(
                "Failed to persist harvested alpha submission record: %s", exc
            )
    output = _with_event(
        current, "submit_preflight", "SUBMISSION_BLOCKED", reason="POLICY_DISABLED"
    )
    output["status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
    output["research_memory"] = _harvest_memory_payload(current, active_candidate)
    output["harvested_candidate_ids"] = list(
        dict.fromkeys([*current.harvested_candidate_ids, active_candidate.candidate_id])
    )[-256:]
    output["experiments"] = [
        (
            e.model_copy(update={"candidate_disposition": HARVESTED_DISPOSITION})
            if e.candidate is not None
            and e.candidate.candidate_id == active_candidate.candidate_id
            else e
        ).model_dump(mode="json")
        for e in current.experiments
    ]
    return output


def _resolve_submit_readiness(
    current: GraphStateModel, active_candidate: AlphaCandidate
) -> CandidateReadinessDecision | None:
    """Consume the promotion certificate, synthesizing one for a passed evaluation."""
    readiness = current.candidate_readiness
    if (
        (readiness is None or not readiness.eligible_for_submit)
        and current.evaluation is not None
        and current.evaluation.passed
    ):
        readiness = CandidateReadinessDecision(
            candidate_id=active_candidate.candidate_id,
            readiness=CandidateReadiness.ELIGIBLE_FOR_SUBMIT,
            promising_for_exploration=True,
            qualified_for_promotion=True,
            eligible_for_submit=True,
            reasons=["EVALUATION_PASSED"],
        )
        current.candidate_readiness = readiness
    return readiness


def _submit_preflight_full(
    state: GraphState,
    submission_store: SubmissionStore | None = None,
    browser: BrowserAdapter | None = None,
) -> GraphState:
    current = GraphStateModel.from_state(state)
    if not current.policy.submit_contract_verified:
        return _preflight_blocked(current, "SUBMIT_CONTRACT_UNVERIFIED")
    if current.candidate is None:
        return _preflight_blocked(current, "MISSING_CANDIDATE")
    active_candidate = current.candidate
    blocked = _known_correlation_block(current, active_candidate)
    if blocked is not None:
        return blocked
    if (
        current.research_packet is not None
        and not current.research_packet.sufficient_for_promotion
    ):
        return _preflight_blocked(
            current,
            "INSUFFICIENT_RESEARCH_EVIDENCE:SYNTHETIC_FALLBACK",
            evidence_quality=current.research_packet.evidence_quality.value,
            fallback_reason=current.research_packet.fallback_reason or "unspecified",
        )
    # Promotion is the sole producer of the readiness certificate.  Preflight
    # must consume that persisted decision rather than infer eligibility from
    # heuristic metrics (or allow an LLM to alter thresholds).
    readiness = _resolve_submit_readiness(current, active_candidate)
    if readiness is None or not readiness.eligible_for_submit:
        output = _preflight_blocked(
            current,
            "CANDIDATE_NOT_ELIGIBLE_FOR_SUBMIT",
            readiness=readiness.readiness.value if readiness is not None else "MISSING",
            readiness_reasons=readiness.reasons
            if readiness is not None
            else ["READINESS_CERTIFICATE_MISSING"],
        )
        if readiness is not None:
            output["candidate_readiness"] = readiness.model_dump(mode="json")
        return output
    if current.evaluation is None or not current.evaluation.passed:
        return _preflight_blocked(current, "EVALUATION_FAILED")
    if current.simulation is None:
        return _preflight_blocked(current, "NO_SIMULATION")
    # [GUARD:PLATFORM_SELF_CORRELATION] Optimizer winners never pass the evaluate-node
    # gate, so ask the platform for its own verdict before harvesting or submitting.
    platform = refresh_platform_checks(
        browser,
        current.simulation.alpha_id or current.simulation.external_id,
        list(current.simulation.checks or []),
    )
    if platform.self_correlation_failed:
        return _preflight_blocked(
            current,
            "PLATFORM_SELF_CORRELATION_FAILED",
            self_correlation=platform.self_correlation,
        )
    # [GUARD:HARVEST_AFTER_ELIGIBILITY] harvest only candidates that passed every
    # eligibility check above.
    if not current.policy.autonomous_submit_enabled:
        return _harvest_alpha(current, active_candidate, submission_store, platform)
    request = SubmissionRequest(
        operation_key=_submission_operation_key(
            current.run_id,
            current.iteration_id,
            active_candidate.candidate_id,
        ),
        candidate_id=active_candidate.candidate_id,
        candidate_fingerprint=active_candidate.fingerprint,
        policy_version=current.policy.version,
        evidence_refs=current.simulation.evidence_refs
        or [active_candidate.candidate_id],
        autonomous_submit_enabled=current.policy.autonomous_submit_enabled,
        expression=active_candidate.expression,
        settings=current.simulation_settings or dict(DEFAULT_SIMULATION_SETTINGS),
        alpha_id=current.simulation.alpha_id or current.simulation.external_id,
    )
    output = _with_event(
        current,
        "submit_preflight",
        "SUBMISSION_PREFLIGHT_PASSED",
        operation_key=request.operation_key,
    )
    output["submission_request"] = request.model_dump(mode="json")
    output["status"] = RunStatus.RUNNING.value
    return output


def _make_submit_preflight_node(
    submission_store: SubmissionStore | None = None,
    browser: BrowserAdapter | None = None,
) -> Callable[[GraphState], GraphState]:
    """ADR-204: Create submit_preflight node bound with submission_store to persist harvested alphas."""

    def node(state: GraphState) -> GraphState:
        return _submit_preflight_full(
            state, submission_store=submission_store, browser=browser
        )

    return node


def _browser_submit(
    browser: BrowserAdapter,
    store: SubmissionStore,
) -> Callable[[GraphState], GraphState]:
    service = SubmissionService(store, browser)

    def node(state: GraphState) -> GraphState:
        return _BrowserSubmitStage(browser, service).run(state)

    return node
