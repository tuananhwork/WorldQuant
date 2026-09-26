"""Service to synchronize submitted alphas from WorldQuant BRAIN API into local durable storage."""

from __future__ import annotations

import hashlib
import logging
import time
from datetime import datetime, timezone

from brain_research.adapters.direct_api import BrainDirectApiAdapter
from brain_research.domain.models import SubmissionRecord, SubmissionStatus
from brain_research.persistence.simulation_cache import compute_ast_fingerprint
from brain_research.persistence.submissions import SqlAlchemySubmissionStore

logger = logging.getLogger(__name__)


def _compute_str_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class SubmittedAlphaSyncService:
    """Synchronizes submitted stage OS/PROD alphas from WQB into the local database."""

    def __init__(
        self,
        direct_api_adapter: BrainDirectApiAdapter,
        submission_store: SqlAlchemySubmissionStore,
    ) -> None:
        self.adapter = direct_api_adapter
        self.submission_store = submission_store

    def sync_submitted_alphas(
        self,
        force_refresh_details: bool = False,
        delay_between_requests: float = 0.3,
    ) -> list[SubmissionRecord]:
        """Fetch all submitted OS stage alphas from WQB API and sync into local DB.

        Returns the list of synced SubmissionRecords.
        """
        client = self.adapter._client()
        synced_records: list[SubmissionRecord] = []

        try:
            raw_submitted = self.adapter.fetch_submitted_alphas()
            logger.info(
                "Found %d submitted alphas on WorldQuant BRAIN.", len(raw_submitted)
            )

            for item in raw_submitted:
                alpha_id = item.get("id") or item.get("alpha_id")
                if not alpha_id:
                    continue

                # Check if already synced
                existing = self.submission_store.get_by_alpha_id(alpha_id)
                if (
                    existing is not None
                    and not force_refresh_details
                    and existing.expression
                ):
                    synced_records.append(existing)
                    continue

                # Fetch full alpha detail
                detail = self.adapter._api_get(client, f"/alphas/{alpha_id}")
                if not isinstance(detail, dict):
                    continue

                # Extract formula & properties
                reg = detail.get("regular", {})
                code = reg.get("code") if isinstance(reg, dict) else str(reg or "")
                if not code and isinstance(item.get("regular"), dict):
                    code = item["regular"].get("code", "")
                if not code:
                    code = detail.get("code") or item.get("code") or ""
                code = (
                    code.strip() if isinstance(code, str) else str(code or "").strip()
                )

                is_block = detail.get("is") or {}
                sharpe = is_block.get("sharpe")
                fitness = is_block.get("fitness")
                turnover = is_block.get("turnover")
                returns = is_block.get("returns")
                self_corr = is_block.get("selfCorrelation")
                checks = is_block.get("checks", [])
                settings = detail.get("settings") or {}
                date_sub_raw = detail.get("dateSubmitted") or item.get("dateSubmitted")

                # Parse date submitted
                ds_val: datetime | None = None
                if date_sub_raw:
                    try:
                        ds_val = datetime.fromisoformat(date_sub_raw)
                    except ValueError:
                        ds_val = None

                fp = compute_ast_fingerprint(code) if code else f"fp_{alpha_id}"
                req_hash = _compute_str_hash(f"{code}:{alpha_id}")

                # Migrated/synced alphas from platform do not originate from local candidate
                # generation in the current run, so candidate_id must be None to satisfy
                # foreign key constraints on candidates table.
                record = SubmissionRecord(
                    operation_key=f"wqb-migrated-{alpha_id}",
                    candidate_id=None,
                    candidate_fingerprint=fp,
                    request_hash=req_hash,
                    status=SubmissionStatus.SUCCEEDED,
                    external_id=alpha_id,
                    alpha_id=alpha_id,
                    stage=detail.get("stage") or "OS",
                    date_submitted=ds_val,
                    sharpe=float(sharpe) if sharpe is not None else None,
                    fitness=float(fitness) if fitness is not None else None,
                    turnover=float(turnover) if turnover is not None else None,
                    returns=float(returns) if returns is not None else None,
                    expression=code,
                    checks=list(checks) if isinstance(checks, list) else [],
                    self_correlation=float(self_corr)
                    if self_corr is not None
                    else None,
                    settings=dict(settings) if isinstance(settings, dict) else {},
                    raw_payload=detail,
                    evidence_refs=[f"direct-api://alphas/{alpha_id}"],
                    created_at=datetime.now(timezone.utc),
                    updated_at=datetime.now(timezone.utc),
                )

                saved = self.submission_store.upsert_submitted_alpha(record)
                synced_records.append(saved)
                logger.debug("Synced submitted alpha %s to local DB.", alpha_id)

                if delay_between_requests > 0:
                    time.sleep(delay_between_requests)

            logger.info(
                "Successfully synced %d submitted alphas into local DB.",
                len(synced_records),
            )
            return synced_records

        finally:
            if self.adapter._http_client is None:
                client.close()
