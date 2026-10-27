"""Promotion submit helpers split from decision_promotion."""

from __future__ import annotations

from typing import Any

from brain_research.application.contracts import (
    BrowserAuthenticationRequiredError,
    BrowserContractError,
    BrowserOperationTimeoutError,
)
from brain_research.config import load_settings
from brain_research.domain.ast_evaluator import (
    extract_field_nodes,
    parse_ast,
)
from brain_research.domain.decorrelation import (
    check_in_memory_decorrelation,
)
from brain_research.domain.models_core import (
    CandidateStatus,
    ExternalOperationStatus,
    RunStatus,
    SubmissionStatus,
    utc_now,
)
from brain_research.domain.models_execution import ExternalOperation
from brain_research.graph.nodes.common import (
    _with_event,
    logger,
)
from brain_research.graph.state import (
    GraphState,
    GraphStateModel,
    make_failure_context,
)
from brain_research.persistence.runtime import (
    EmergencyStopError,
    QuotaExceededError,
    RunPausedError,
)


class _BrowserSubmitStage:
    """Phase state for one `node` pass of `_browser_submit` (method-object form)."""

    def __init__(self, browser: Any, service: Any) -> None:
        self.browser = browser
        self.service = service

    def run(self, state: GraphState) -> GraphState:
        self.state = state
        self.current = GraphStateModel.from_state(self.state)
        if self.current.candidate is None:
            self.output = _with_event(
                self.current,
                "browser_submit",
                "SUBMISSION_BLOCKED",
                reason="MISSING_CANDIDATE",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            return self.output
        self.active_candidate = self.current.candidate
        if self.current.submission_request is None:
            self.output = _with_event(
                self.current,
                "browser_submit",
                "SUBMISSION_BLOCKED",
                reason="NO_SUBMISSION_REQUEST",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            return self.output
        self.request = self.current.submission_request
        # In-Memory Decorrelation Pre-Check
        early = self._precheck_expression_decorrelation()
        if early is not None:
            return early

        # Date-Aligned Daily PnL Decorrelation Pre-Check
        early = self._precheck_pnl_decorrelation()
        if early is not None:
            return early

        early = self._dispatch_submission()
        if early is not None:
            return early
        self.operation_status = (
            ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT
            if self.result.status == SubmissionStatus.UNKNOWN_EXTERNAL_RESULT
            else ExternalOperationStatus.SUCCEEDED
        )
        self.operation = ExternalOperation(
            operation_key=self.result.operation_key,
            operation_type="SUBMIT_ALPHA",
            status=self.operation_status,
            request_hash=self.result.request_hash,
            external_id=self.result.external_id,
            evidence_refs=self.result.evidence_refs,
        )
        self.output = _with_event(
            self.current,
            "browser_submit",
            "SUBMISSION_RECORDED",
            status=self.result.status.value,
        )
        self.submitted_cand = None
        if self.result.status == SubmissionStatus.SUCCEEDED:
            self.submitted_cand = self.active_candidate.model_copy(
                update={
                    "status": CandidateStatus.SUBMITTED,
                    "alpha_id": self.result.external_id
                    or self.active_candidate.alpha_id,
                }
            )
            # Instantly persist newly submitted alpha to known_os_daily_pnl cache (ADR-117)
            self.sub_alpha_id = (
                self.result.external_id or self.active_candidate.alpha_id
            )
            self._record_submitted_pnl()
        self.output.update(
            {
                "submission": self.result.model_dump(mode="json"),
                "last_external_operation": self.operation.model_dump(mode="json"),
                "candidate": (
                    self.submitted_cand.model_dump(mode="json")
                    if self.submitted_cand is not None
                    else self.active_candidate.model_dump(mode="json")
                ),
                "status": (
                    RunStatus.UNKNOWN_EXTERNAL_RESULT.value
                    if self.result.status == SubmissionStatus.UNKNOWN_EXTERNAL_RESULT
                    else (
                        RunStatus.COMPLETED.value
                        if self.result.status == SubmissionStatus.SUCCEEDED
                        else RunStatus.RUNNING.value
                    )
                ),
            }
        )
        return self.output

    def _precheck_expression_decorrelation(self) -> GraphState | None:
        """Block submission when the expression correlates with a known alpha."""
        if self.request.expression:
            try:
                self.ast_tree = parse_ast(self.request.expression)
                self.cand_fields = [
                    f.name for f in extract_field_nodes(self.ast_tree) if f.name
                ]
                self.known_alphas = (
                    self.browser.get_known_submitted_alphas()
                    if hasattr(self.browser, "get_known_submitted_alphas")
                    else []
                )
                self.raw_jaccard = (
                    getattr(
                        self.current.evaluation_policy, "max_self_correlation", None
                    )
                    or getattr(
                        self.current.evaluation_policy, "max_jaccard_similarity", None
                    )
                    or getattr(
                        getattr(self.browser, "settings", None),
                        "evaluation_max_correlation",
                        None,
                    )
                )
                self.max_jaccard = (
                    float(self.raw_jaccard)
                    if isinstance(self.raw_jaccard, (int, float))
                    else load_settings().evaluation_max_correlation
                )
                self.decorr = check_in_memory_decorrelation(
                    self.cand_fields,
                    self.known_alphas,
                    max_allowed_jaccard=self.max_jaccard,
                )
                if not self.decorr.passed:
                    logger.warning(
                        "In-memory decorrelation pre-check rejected: %s",
                        self.decorr.message,
                    )
                    self.output = _with_event(
                        self.current,
                        "browser_submit",
                        "SUBMISSION_PREFLIGHT_REJECTED",
                        reason="CORRELATED_SUBMITTED_PORTFOLIO",
                        detail=self.decorr.message,
                        max_jaccard_similarity=self.decorr.max_jaccard_similarity,
                        correlated_alpha_id=self.decorr.correlated_alpha_id,
                    )
                    self.output["status"] = RunStatus.FAILED.value
                    return self.output
            except Exception as decorr_exc:
                # [GUARD:FAIL_CLOSED] A broken local safety check must not let a submit through.
                logger.error("In-memory decorrelation pre-check errored", exc_info=True)
                self.output = _with_event(
                    self.current,
                    "browser_submit",
                    "SUBMISSION_PREFLIGHT_REJECTED",
                    reason="DECORRELATION_PRECHECK_ERROR",
                    detail=str(decorr_exc),
                )
                self.output["status"] = RunStatus.FAILED.value
                return self.output
        return None

    def _precheck_pnl_decorrelation(self) -> GraphState | None:
        """Block submission when the daily PnL correlates with a known alpha."""
        if self.request.alpha_id and hasattr(
            self.browser, "check_candidate_decorrelation"
        ):
            try:
                self.raw_max_corr = getattr(
                    self.current.evaluation_policy, "max_self_correlation", None
                ) or getattr(
                    getattr(self.browser, "settings", None),
                    "evaluation_max_correlation",
                    None,
                )
                self.max_corr_threshold = (
                    float(self.raw_max_corr)
                    if isinstance(self.raw_max_corr, (int, float))
                    else load_settings().evaluation_max_correlation
                )
                self.is_pnl_decorr, self.max_pnl_corr, self.corr_alpha_id = (
                    self.browser.check_candidate_decorrelation(
                        self.request.alpha_id, threshold=self.max_corr_threshold
                    )
                )
                if not self.is_pnl_decorr:
                    logger.warning(
                        "Local Daily PnL self-correlation pre-check rejected alpha %s: max_corr=%.4f with %s (threshold=%.2f)",
                        self.request.alpha_id,
                        self.max_pnl_corr,
                        self.corr_alpha_id,
                        self.max_corr_threshold,
                    )
                    self.output = _with_event(
                        self.current,
                        "browser_submit",
                        "SUBMISSION_PREFLIGHT_REJECTED",
                        reason="KNOWN_SELF_CORRELATION_PRECHECK",
                        max_correlation=self.max_pnl_corr,
                        correlated_alpha_id=self.corr_alpha_id,
                    )
                    self.output["status"] = RunStatus.FAILED.value
                    return self.output
            except Exception as pnl_decorr_exc:
                # Network-backed advisory check; the platform enforces correlation on submit.
                logger.warning(
                    "Daily PnL decorrelation pre-check skipped: %s", pnl_decorr_exc
                )
        return None

    def _dispatch_submission(self) -> GraphState | None:
        """Submit the request and translate infrastructure failures into outputs."""
        try:
            self.result = self.service.submit(self.request)
        except BrowserOperationTimeoutError as exc:
            self.operation = ExternalOperation(
                operation_key=exc.operation_key,
                operation_type="SUBMIT_ALPHA",
                status=ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
                request_hash=self.request.candidate_fingerprint,
            )
            self.output = _with_event(
                self.current,
                "browser_submit",
                "EXTERNAL_RESULT_UNKNOWN",
                reason="BROWSER_TIMEOUT",
            )
            self.output.update(
                {
                    "submission": {
                        "operation_key": exc.operation_key,
                        "candidate_id": self.active_candidate.candidate_id,
                        "candidate_fingerprint": self.active_candidate.fingerprint,
                        "request_hash": self.request.candidate_fingerprint,
                        "status": SubmissionStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    },
                    "last_external_operation": self.operation.model_dump(mode="json"),
                    "graph_status": RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    "simulation_status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    "extraction_status": "UNKNOWN",
                    "evaluation_status": "SKIPPED",
                    "failure_context": make_failure_context(
                        self.current, "BROWSER_TIMEOUT"
                    ).model_dump(mode="json"),
                    "status": RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
                }
            )
            return self.output
        except QuotaExceededError:
            self.output = _with_event(
                self.current,
                "browser_submit",
                "SUBMISSION_RATE_LIMITED",
                reason="DAILY_QUOTA_EXHAUSTED",
            )
            self.output["status"] = RunStatus.RATE_LIMITED.value
            return self.output
        except EmergencyStopError:
            self.output = _with_event(
                self.current,
                "browser_submit",
                "SUBMISSION_BLOCKED",
                reason="EMERGENCY_STOP",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            return self.output
        except RunPausedError:
            self.output = _with_event(
                self.current,
                "browser_submit",
                "SUBMISSION_PAUSED",
            )
            self.output["status"] = RunStatus.PAUSED.value
            return self.output
        except BrowserAuthenticationRequiredError:
            self.output = _with_event(
                self.current,
                "browser_submit",
                "SUBMISSION_AUTH_REQUIRED",
            )
            self.output["status"] = RunStatus.AUTH_REQUIRED.value
            return self.output
        except BrowserContractError:
            self.output = _with_event(
                self.current,
                "browser_submit",
                "SUBMISSION_BLOCKED",
                reason="BROWSER_CONTRACT",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            return self.output
        return None

    def _record_submitted_pnl(self) -> None:
        """Fetch and store the daily PnL of the submitted alpha."""
        if self.sub_alpha_id and hasattr(self.browser, "fetch_alpha_daily_pnl"):
            try:
                self.pnl_series = self.browser.fetch_alpha_daily_pnl(self.sub_alpha_id)
                if self.pnl_series:
                    from sqlalchemy.orm import Session

                    from brain_research.config import load_settings
                    from brain_research.persistence.models import (
                        KnownOsDailyPnlRecord,
                    )
                    from brain_research.persistence.runtime_support import (
                        create_runtime_engine,
                    )

                    self.settings_cfg = load_settings()
                    self.metrics_map = (
                        self.current.simulation.metrics
                        if self.current.simulation
                        else {}
                    )
                    self.sim_settings = dict(
                        self.current.simulation_settings
                        or (
                            self.current.simulation.settings
                            if self.current.simulation
                            else {}
                        )
                        or {}
                    )
                    self.region_val = str(self.sim_settings.get("region", "USA"))
                    self.univ_val = str(self.sim_settings.get("universe", "TOP3000"))
                    self.engine = create_runtime_engine(self.settings_cfg)
                    with Session(self.engine) as self.db_sess:
                        self.pnl_rec = KnownOsDailyPnlRecord(
                            alpha_id=self.sub_alpha_id,
                            name=f"alpha-{self.sub_alpha_id}",
                            expression=self.request.expression
                            or self.active_candidate.expression,
                            date_submitted=utc_now(),
                            region=self.region_val,
                            universe=self.univ_val,
                            sharpe=float(self.metrics_map.get("sharpe", 0.0) or 0.0),
                            fitness=float(self.metrics_map.get("fitness", 0.0) or 0.0),
                            turnover=float(
                                self.metrics_map.get("turnover", 0.0) or 0.0
                            ),
                            returns=float(self.metrics_map.get("returns", 0.0) or 0.0),
                            daily_pnl_json=self.pnl_series,
                            trading_days_count=len(self.pnl_series),
                        )
                        self.db_sess.merge(self.pnl_rec)
                        self.db_sess.commit()
                        logger.info(
                            "Auto-persisted submitted alpha %s to known_os_daily_pnl cache (%d days)",
                            self.sub_alpha_id,
                            len(self.pnl_series),
                        )
            except Exception as sync_exc:
                logger.warning(
                    "Auto-sync of submitted alpha %s daily PnL skipped: %s",
                    self.sub_alpha_id,
                    sync_exc,
                )
