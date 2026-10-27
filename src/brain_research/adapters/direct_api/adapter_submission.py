"""Adapter submission: _SubmitRun, _OsPnlSync."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from sqlalchemy.orm import Session

from brain_research.application.contracts import (
    BrowserAuthenticationRequiredError,
    BrowserContractError,
)
from brain_research.application.evaluator import (
    CorrelationFeedbackParser,
)
from brain_research.application.submission import request_hash
from brain_research.domain.models_core import SubmissionStatus
from brain_research.domain.models_execution import SubmissionRecord, SubmissionRequest
from brain_research.persistence.models import KnownOsDailyPnlRecord

if TYPE_CHECKING:
    from brain_research.adapters.direct_api.adapter import BrainDirectApiAdapter

logger = logging.getLogger(__name__)


class _SubmitRun:
    """Method-object form of `BrainDirectApiAdapter._submit`: locals become attributes, phases become methods."""

    def __init__(self, owner: "BrainDirectApiAdapter") -> None:
        self.owner = owner

    def run(self, request: SubmissionRequest) -> SubmissionRecord:
        self.request = request
        if not request.alpha_id:
            raise BrowserContractError("submission requires a reconciled alpha id")
        self.alpha_id: str = request.alpha_id
        self.owner._before_external(
            "submission", self.owner.settings.wqb_daily_submission_limit
        )

        self.client_ctx = self.owner._client()
        try:
            # Step 0: Pre-check submission checks via GET /alphas/{alpha_id}/check
            self._run_precheck()

            early = self._reject_on_failed_checks()
            if early is not None:
                return early

            self._post_submit_step_one()
            self._resolve_submit_outcome()

            self._build_submission_record()

            return self.record
        finally:
            if self.owner._http_client is None:
                self.client_ctx.close()

    def _run_precheck(self) -> None:
        """Run the platform pre-submission checks and classify them."""
        if getattr(self.owner.settings, "wqb_check_submission_before_submit", True):
            self.check_data = self.owner.check_submission(
                self.alpha_id,
                client=self.client_ctx,
                poll_pending=True,
                timeout=getattr(self.owner, "submit_delay_seconds", 30.0),
            )
        else:
            self.check_data = {}

        self.is_checks = (self.check_data.get("is", {}) or {}).get("checks", [])
        if not isinstance(self.is_checks, list):
            self.is_checks = self.check_data.get("checks", [])
        if not isinstance(self.is_checks, list):
            self.is_checks = []

        self.failed_checks = [
            c
            for c in self.is_checks
            if isinstance(c, dict)
            and (
                c.get("result") in ("FAIL", "FAILED")
                or c.get("status") in ("FAIL", "FAILED")
            )
        ]
        self.pending_checks = [
            c
            for c in self.is_checks
            if isinstance(c, dict)
            and (c.get("result") == "PENDING" or c.get("status") == "PENDING")
        ]

    def _log_precheck_failure(self) -> None:
        """Log the failed or pending checks and parse correlation feedback."""
        self.failed_names = [c.get("name", "UNKNOWN") for c in self.failed_checks]
        self.pending_names = [c.get("name", "UNKNOWN") for c in self.pending_checks]
        logger.warning(
            "Submission pre-check failed for alpha %s: failed=%s, pending=%s. Aborting submit request to prevent 403.",
            self.alpha_id,
            self.failed_names,
            self.pending_names,
        )

        # Ingest correlation feedback if self-correlation or similar check failed
        if hasattr(self.check_data, "get"):
            try:
                self.feedback = CorrelationFeedbackParser.parse_submit_response(
                    alpha_id=self.alpha_id,
                    status_code=200,
                    response_json=self.check_data,
                    expression=self.request.expression or "",
                    candidate_id=self.request.candidate_id,
                )
                if self.feedback:
                    self.owner._ingest_correlation_feedback(self.feedback, self.request)
            except Exception as fb_exc:
                logger.debug("Failed parsing pre-check feedback: %s", fb_exc)

    def _reconcile_alpha_for_precheck(self) -> None:
        """Reconcile the alpha status and metrics for the rejection record."""
        self.reconciled_details = self.owner._fetch_alpha_details(
            self.client_ctx, self.alpha_id
        )
        self.date_submitted = (self.reconciled_details or {}).get("dateSubmitted")
        self.alpha_status = (self.reconciled_details or {}).get("status")
        self.alpha_stage = (self.reconciled_details or {}).get("stage", "IS")

        self.check_reasons = [f"CHECK_FAIL:{name}" for name in self.failed_names]
        if self.pending_names:
            self.check_reasons.extend(
                [f"CHECK_PENDING:{name}" for name in self.pending_names]
            )

        self.evidence = self.owner._evidence(
            {
                "operation": "submit_precheck",
                "request_key": self.request.operation_key,
                "alpha_id": self.alpha_id,
                "check_status": "FAILED",
                "failed_checks": self.failed_names,
                "pending_checks": self.pending_names,
                "date_submitted": self.date_submitted,
                "alpha_status": self.alpha_status,
                "alpha_stage": self.alpha_stage,
            }
        )
        self.evidence.extend(self.check_reasons)

        self.is_metrics = (
            (self.reconciled_details or {}).get("metrics")
            or (self.reconciled_details or {}).get("is")
            or {}
        )
        self.sharpe_val = self.is_metrics.get("sharpe")
        self.fitness_val = self.is_metrics.get("fitness")
        self.turnover_val = self.is_metrics.get("turnover")
        self.returns_val = self.is_metrics.get("returns")

    def _persist_rejection(self) -> None:
        """Build and persist the rejected submission record."""
        self.record = SubmissionRecord(
            operation_key=self.request.operation_key,
            candidate_id=self.request.candidate_id,
            candidate_fingerprint=self.request.candidate_fingerprint,
            request_hash=request_hash(self.request),
            status=SubmissionStatus.FAILED,
            external_id=self.alpha_id,
            evidence_refs=self.evidence,
            alpha_id=self.alpha_id,
            stage=self.alpha_stage or "IS",
            date_submitted=self.date_submitted,
            sharpe=float(self.sharpe_val) if self.sharpe_val is not None else None,
            fitness=float(self.fitness_val) if self.fitness_val is not None else None,
            turnover=float(self.turnover_val)
            if self.turnover_val is not None
            else None,
            returns=float(self.returns_val) if self.returns_val is not None else None,
            expression=self.request.expression,
        )
        if self.owner.submission_store is not None:
            try:
                self.owner.submission_store.update(
                    self.request.operation_key,
                    status=self.record.status,
                    external_id=self.record.external_id,
                    evidence_refs=self.record.evidence_refs,
                    alpha_id=self.record.alpha_id,
                    stage=self.record.stage,
                    date_submitted=self.record.date_submitted,
                    sharpe=self.record.sharpe,
                    fitness=self.record.fitness,
                    turnover=self.record.turnover,
                    returns=self.record.returns,
                )
            except Exception as store_exc:
                logger.warning("Failed updating submission store: %s", store_exc)

    def _reject_on_failed_checks(self) -> SubmissionRecord | None:
        """Persist a rejected submission when pre-checks fail or are pending."""
        if self.failed_checks or self.pending_checks:
            self._log_precheck_failure()

            self._reconcile_alpha_for_precheck()

            self._persist_rejection()
            return self.record
        return None

    def _post_submit_step_one(self) -> None:
        """POST the first submit step, re-authenticating once if needed."""
        if self.is_checks:
            logger.info(
                "Alpha %s passed all %d platform submission checks. Proceeding to submit...",
                self.alpha_id,
                len(self.is_checks),
            )

        # Step 1: Initial submit request POST /alphas/{alpha_id}/submit
        try:
            self.resp1 = self.owner._api_post(
                self.client_ctx, f"/alphas/{self.alpha_id}/submit", {}
            )
        except BrowserAuthenticationRequiredError:
            if (
                self.owner.settings.wqb_email
                and self.owner.settings.wqb_password
                and self.owner.settings.wqb_email.get_secret_value().strip()
                and self.owner.settings.wqb_password.get_secret_value().strip()
            ):
                self.owner.auth_session.get_cookie_header(
                    force_refresh=True, client=self.client_ctx
                )
                self.resp1 = self.owner._api_post(
                    self.client_ctx, f"/alphas/{self.alpha_id}/submit", {}
                )
            else:
                raise

    def _handle_step_one_rejection(self) -> None:
        """Reconcile a submit that the platform rejected at step one."""
        logger.warning(
            "Step 1 submit rejected with HTTP %s for alpha %s",
            self.resp1.status_code,
            self.alpha_id,
        )
        if hasattr(self.resp1, "text") and (
            "selfCorrelated" in self.resp1.text or self.resp1.status_code == 403
        ):
            try:
                self.resp1_json = (
                    self.resp1.json()
                    if callable(getattr(self.resp1, "json", None))
                    else {}
                )
                if isinstance(self.resp1_json, dict):
                    self.feedback = CorrelationFeedbackParser.parse_submit_response(
                        alpha_id=self.alpha_id,
                        status_code=self.resp1.status_code,
                        response_json=self.resp1_json,
                        expression=self.request.expression or "",
                        candidate_id=self.request.candidate_id,
                    )
                    self.owner._ingest_correlation_feedback(self.feedback, self.request)
            except Exception:
                logger.warning(
                    "Correlation feedback ingestion failed for %s",
                    self.alpha_id,
                    exc_info=True,
                )
        self.resp = self.resp1
        self.reconciled_details = self.owner._fetch_alpha_details(
            self.client_ctx, self.alpha_id
        )
        self.date_submitted = (self.reconciled_details or {}).get("dateSubmitted")
        self.alpha_status = (self.reconciled_details or {}).get("status")
        self.alpha_stage = (self.reconciled_details or {}).get("stage")
        self.is_truly_submitted = False
        self.status = SubmissionStatus.FAILED

    def _confirm_second_step(self) -> None:
        """Wait, POST the confirmation step and reconcile the alpha status."""
        logger.info(
            "Step 1 submit returned HTTP %s (queued correlation check) for alpha %s. Waiting %ss for Step 2 OS transfer confirmation...",
            self.resp1.status_code,
            self.alpha_id,
            getattr(self.owner, "submit_delay_seconds", 30.0),
        )

        # Server computes SELF_CORRELATION (wait 30s)
        self.delay = getattr(self.owner, "submit_delay_seconds", 30.0)
        if self.delay > 0:
            time.sleep(self.delay)

        # Re-open / refresh auth client context before POST step 2 if not using static http_client
        if self.owner._http_client is None:
            self.client_ctx.close()
            self.client_ctx = self.owner._client()

        # Step 2: Second submit POST to confirm transfer to OS
        try:
            self.resp2 = self.owner._api_post(
                self.client_ctx, f"/alphas/{self.alpha_id}/submit", {}
            )
        except BrowserAuthenticationRequiredError:
            if (
                self.owner.settings.wqb_email
                and self.owner.settings.wqb_password
                and self.owner.settings.wqb_email.get_secret_value().strip()
                and self.owner.settings.wqb_password.get_secret_value().strip()
            ):
                self.owner.auth_session.get_cookie_header(
                    force_refresh=True, client=self.client_ctx
                )
                self.resp2 = self.owner._api_post(
                    self.client_ctx,
                    f"/alphas/{self.alpha_id}/submit",
                    {},
                )
            else:
                raise

        self.resp = self.resp2
        self.is_http_ok = self.resp.status_code in {200, 201, 204}

        # Reconcile state via GET /alphas/{alpha_id}
        self.reconciled_details = self.owner._fetch_alpha_details(
            self.client_ctx, self.alpha_id
        )
        self.date_submitted = (self.reconciled_details or {}).get("dateSubmitted")
        self.alpha_status = (self.reconciled_details or {}).get("status")
        self.alpha_stage = (self.reconciled_details or {}).get("stage")

        self.is_truly_submitted = (
            self.date_submitted is not None
            or self.alpha_status == "ACTIVE"
            or self.alpha_stage == "OS"
        ) and self.alpha_stage != "IS"

        if self.is_truly_submitted:
            self.status = SubmissionStatus.SUCCEEDED
        elif self.resp.status_code in {400, 403, 422} or (
            self.is_http_ok and not self.is_truly_submitted
        ):
            self.status = SubmissionStatus.FAILED
            logger.warning(
                "Step 2 submission rejected for alpha %s: Step 1 returned HTTP %s (queued correlation check), but Step 2 returned HTTP %s (stage=%s, status=%s)",
                self.alpha_id,
                self.resp1.status_code,
                self.resp.status_code,
                self.alpha_stage,
                self.alpha_status,
            )
        else:
            self.status = SubmissionStatus.UNKNOWN_EXTERNAL_RESULT

    def _parse_correlation_feedback(self) -> None:
        """Extract self-correlation feedback from the final response text."""
        if hasattr(self.resp, "text") and (
            "selfCorrelated" in self.resp.text or self.resp.status_code == 403
        ):
            try:
                self.resp_json = (
                    self.resp.json()
                    if callable(getattr(self.resp, "json", None))
                    else {}
                )
                if isinstance(self.resp_json, dict):
                    self.feedback = CorrelationFeedbackParser.parse_submit_response(
                        alpha_id=self.alpha_id,
                        status_code=self.resp.status_code,
                        response_json=self.resp_json,
                        expression=self.request.expression or "",
                        candidate_id=self.request.candidate_id,
                    )
                    self.owner._ingest_correlation_feedback(self.feedback, self.request)
            except Exception:
                logger.warning(
                    "Correlation feedback ingestion failed for %s",
                    self.alpha_id,
                    exc_info=True,
                )

    def _resolve_submit_outcome(self) -> None:
        """Confirm the submit outcome from the response and the alpha details."""
        if self.resp1.status_code in {400, 403, 422}:
            self._handle_step_one_rejection()
        else:
            self._confirm_second_step()

            # Parse self-correlation feedback if present in Step 2 response
            self._parse_correlation_feedback()

    def _build_submission_record(self) -> None:
        """Build and persist the submission record."""
        self.is_metrics = (
            (self.reconciled_details or {}).get("metrics")
            or (self.reconciled_details or {}).get("is")
            or {}
        )
        self.sharpe_val = self.is_metrics.get("sharpe")
        self.fitness_val = self.is_metrics.get("fitness")
        self.turnover_val = self.is_metrics.get("turnover")
        self.returns_val = self.is_metrics.get("returns")

        self.evidence = self.owner._evidence(
            {
                "operation": "submit",
                "request_key": self.request.operation_key,
                "alpha_id": self.alpha_id,
                "status_code": self.resp.status_code,
                "date_submitted": self.date_submitted,
                "alpha_status": self.alpha_status,
                "alpha_stage": self.alpha_stage,
                "body_snippet": self.resp.text[:500]
                if hasattr(self.resp, "text")
                else None,
            }
        )

        self.record = SubmissionRecord(
            operation_key=self.request.operation_key,
            candidate_id=self.request.candidate_id,
            candidate_fingerprint=self.request.candidate_fingerprint,
            request_hash=request_hash(self.request),
            status=self.status,
            external_id=self.alpha_id,
            evidence_refs=self.evidence,
            alpha_id=self.alpha_id,
            stage=self.alpha_stage or ("OS" if self.is_truly_submitted else "IS"),
            date_submitted=self.date_submitted,
            sharpe=float(self.sharpe_val) if self.sharpe_val is not None else None,
            fitness=float(self.fitness_val) if self.fitness_val is not None else None,
            turnover=float(self.turnover_val)
            if self.turnover_val is not None
            else None,
            returns=float(self.returns_val) if self.returns_val is not None else None,
            expression=self.request.expression,
        )

        if self.owner.submission_store is not None:
            try:
                self.owner.submission_store.update(
                    self.request.operation_key,
                    status=self.status,
                    external_id=self.alpha_id,
                    evidence_refs=self.evidence,
                    alpha_id=self.alpha_id,
                    stage=self.record.stage,
                    date_submitted=self.record.date_submitted,
                    sharpe=self.record.sharpe,
                    fitness=self.record.fitness,
                    turnover=self.record.turnover,
                    returns=self.record.returns,
                    expression=self.record.expression,
                )
            except Exception as store_exc:
                logger.warning("Failed to update submission store: %s", store_exc)


class _OsPnlSync:
    """Method-object form of `BrainDirectApiAdapter.sync_os_daily_pnl`: locals become attributes, phases become methods."""

    def __init__(self, owner: "BrainDirectApiAdapter") -> None:
        self.owner = owner
        self.pnl_dict: Any = None

    def run(
        self,
        engine: Any | None = None,
        force_refresh: bool = False,
        max_alphas: int = 100,
    ) -> int:
        self.engine = engine
        self.force_refresh = force_refresh
        self.max_alphas = max_alphas
        self.synced_count = 0
        self.db_engine = self.engine or getattr(
            self.owner.simulation_store, "engine", None
        )
        # ADR-155: DB-First Strategy - Read from local submission_store first to prevent rate-limiting on startup
        self.known_alphas = self.owner.get_known_submitted_alphas(
            fetch_remote=not self.force_refresh
        )
        if self.force_refresh:
            self.fetched = self.owner.fetch_submitted_alphas(
                fail_open_on_rate_limit=True
            )
            if self.fetched:
                self.known_alphas = self.fetched

        self.client_ctx = self.owner._client()
        try:
            self.attempted_alphas = self.known_alphas[: self.max_alphas]
            for self.alpha_item in self.attempted_alphas:
                if self._sync_alpha():
                    break
            if self.synced_count < len(self.attempted_alphas):
                logger.warning(
                    "OS daily PnL sync stored %d of %d alphas; the rest returned no readable series (details at DEBUG)",
                    self.synced_count,
                    len(self.attempted_alphas),
                )
            return self.synced_count
        finally:
            if self.owner._http_client is None:
                self.client_ctx.close()

    def _skip_synced_alpha(self) -> bool | None:
        """Skip alphas without an id or already stored with PnL history."""
        self.aid = (
            self.alpha_item.get("id")
            if isinstance(self.alpha_item, dict)
            else getattr(self.alpha_item, "alpha_id", None)
            or getattr(self.alpha_item, "id", None)
        )
        if not self.aid:
            return False

        # Check if already cached in DB
        if not self.force_refresh and self.db_engine is not None:
            try:
                with Session(self.db_engine) as self.session:
                    self.existing = self.session.get(
                        KnownOsDailyPnlRecord, str(self.aid)
                    )
                    if self.existing and self.existing.trading_days_count > 0:
                        self.synced_count += 1
                        return False
            except Exception:
                logger.warning(
                    "OS daily PnL existence check failed; re-syncing", exc_info=True
                )
        return None

    def _store_daily_pnl(self) -> None:
        """Persist the downloaded daily PnL series with the alpha's metadata."""
        if self.pnl_dict and self.db_engine is not None:
            try:
                self.name_val = (
                    self.alpha_item.get("name")
                    if isinstance(self.alpha_item, dict)
                    else getattr(self.alpha_item, "name", None)
                )
                self.expr_val = (
                    self.alpha_item.get("regular", {}).get("code")
                    if isinstance(self.alpha_item, dict)
                    and isinstance(self.alpha_item.get("regular"), dict)
                    else (
                        self.alpha_item.get("expression")
                        if isinstance(self.alpha_item, dict)
                        else getattr(self.alpha_item, "expression", None)
                    )
                )
                self.is_block = (
                    self.alpha_item.get("is", {})
                    if isinstance(self.alpha_item, dict)
                    else {}
                )
                self.date_sub = (
                    self.alpha_item.get("dateSubmitted")
                    if isinstance(self.alpha_item, dict)
                    else getattr(self.alpha_item, "date_submitted", None)
                )
                self.settings_block = (
                    self.alpha_item.get("settings", {})
                    if isinstance(self.alpha_item, dict)
                    else {}
                )

                with Session(self.db_engine) as self.session:
                    self.rec = KnownOsDailyPnlRecord(
                        alpha_id=str(self.aid),
                        name=str(self.name_val) if self.name_val else None,
                        expression=str(self.expr_val) if self.expr_val else None,
                        date_submitted=(
                            datetime.fromisoformat(self.date_sub)
                            if isinstance(self.date_sub, str)
                            else self.date_sub
                        ),
                        region=self.settings_block.get("region", "USA"),
                        universe=self.settings_block.get("universe", "TOP3000"),
                        sharpe=(
                            float(self.is_block["sharpe"])
                            if self.is_block.get("sharpe") is not None
                            else None
                        ),
                        fitness=(
                            float(self.is_block["fitness"])
                            if self.is_block.get("fitness") is not None
                            else None
                        ),
                        turnover=(
                            float(self.is_block["turnover"])
                            if self.is_block.get("turnover") is not None
                            else None
                        ),
                        returns=(
                            float(self.is_block["returns"])
                            if self.is_block.get("returns") is not None
                            else None
                        ),
                        self_correlation=(
                            float(self.is_block["selfCorrelation"])
                            if self.is_block.get("selfCorrelation") is not None
                            else None
                        ),
                        daily_pnl_json=self.pnl_dict,
                        trading_days_count=len(self.pnl_dict),
                        updated_at=datetime.now(timezone.utc),
                    )
                    self.session.merge(self.rec)
                    self.session.commit()
                    self.synced_count += 1
            except Exception as db_exc:
                logger.debug("Failed saving OS daily PnL for %s: %s", self.aid, db_exc)

    def _sync_alpha(self) -> bool:
        """Run one loop iteration; True stops the loop (former ``break``)."""

        early = self._skip_synced_alpha()
        if early is not None:
            return early

        # Fetch daily PnL from API
        self.pnl_dict = self.owner.fetch_alpha_daily_pnl(
            str(self.aid), client=self.client_ctx
        )
        self._store_daily_pnl()
        return False
