"""Simulation Result Cache indexed by AST Fingerprint and Settings Hash."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from brain_research.config import Settings
from brain_research.domain.models_core import ExternalOperationStatus
from brain_research.domain.models_execution import SimulationResult
from brain_research.persistence.models import SimulationRecord

logger = logging.getLogger(__name__)


def compute_ast_fingerprint(expression: str | None) -> str:
    """Compute deterministic SHA-256 fingerprint for AST-equivalent expressions."""
    if not expression or not expression.strip():
        return ""
    pattern = re.compile(
        r"\s*(?:(?P<name>[A-Za-z_][A-Za-z0-9_.]*)|"
        r"(?P<number>(?:\d+(?:\.\d*)?|\.\d+))|"
        r"(?P<punct>[(),+\-*/]))"
    )
    tokens: list[str] = []
    pos = 0
    expr = expression.strip()
    while pos < len(expr):
        match = pattern.match(expr, pos)
        if not match:
            norm = " ".join(expr.split())
            return hashlib.sha256(norm.encode("utf-8")).hexdigest()
        pos = match.end()
        kind = match.lastgroup
        if kind is None:
            continue
        val = match.group(kind)
        if val is None:
            continue
        if kind == "number":
            try:
                num = float(val)
                val = format(num, ".15g")
            except ValueError:
                pass
        tokens.append(val)
    canonical = "".join(tokens)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_settings_hash(
    settings: dict[str, Any] | None,
    app_settings: Settings | None = None,
) -> str:
    """Compute deterministic SHA-256 digest of normalized simulation settings."""
    from brain_research.domain.simulation_settings import _normalize_settings

    norm = _normalize_settings(settings, app_settings=app_settings)
    serialized = json.dumps(norm, sort_keys=True)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


class SimulationCache:
    """In-memory and DB-backed cache for simulation results by AST fingerprint and settings hash."""

    def __init__(self, engine: Engine | None = None) -> None:
        self.engine = engine
        self._memory_cache: dict[tuple[str, str], SimulationResult] = {}

    def get(
        self,
        ast_fingerprint: str,
        settings_hash: str,
        *,
        max_age_days: float = 30.0,
        now: datetime | None = None,
    ) -> SimulationResult | None:
        """Return unexpired cached SimulationResult if available."""
        if not ast_fingerprint or not settings_hash:
            return None

        key = (ast_fingerprint, settings_hash)
        current_time = now or datetime.now(timezone.utc)
        cutoff = current_time - timedelta(days=max_age_days)

        # 1. Check in-memory cache
        if key in self._memory_cache:
            res = self._memory_cache[key]
            res_time = res.observed_at
            if res_time.tzinfo is None:
                res_time = res_time.replace(tzinfo=timezone.utc)
            if res_time >= cutoff and res.status == ExternalOperationStatus.SUCCEEDED:
                return res
            # Expired or non-successful in memory
            del self._memory_cache[key]

        # 2. Check DB engine if available
        if self.engine is not None:
            try:
                with Session(self.engine) as session:
                    record = (
                        session.execute(
                            select(SimulationRecord)
                            .where(SimulationRecord.ast_fingerprint == ast_fingerprint)
                            .where(SimulationRecord.settings_hash == settings_hash)
                            .where(
                                SimulationRecord.status
                                == ExternalOperationStatus.SUCCEEDED.value
                            )
                            .order_by(SimulationRecord.observed_at.desc())
                        )
                        .scalars()
                        .first()
                    )

                    if record is not None and record.result_json:
                        res = SimulationResult.model_validate(record.result_json)
                        res_time = res.observed_at
                        if res_time.tzinfo is None:
                            res_time = res_time.replace(tzinfo=timezone.utc)
                        if res_time >= cutoff:
                            self._memory_cache[key] = res
                            return res
            except Exception as exc:
                logger.debug("Failed to query DB simulation cache: %s", exc)

        return None

    def put(
        self,
        ast_fingerprint: str,
        settings_hash: str,
        result: SimulationResult,
    ) -> None:
        """Store SimulationResult in cache if status is SUCCEEDED."""
        if not ast_fingerprint or not settings_hash:
            return
        if result.status != ExternalOperationStatus.SUCCEEDED:
            return

        key = (ast_fingerprint, settings_hash)
        self._memory_cache[key] = result

        if self.engine is not None:
            try:
                with Session(self.engine) as session, session.begin():
                    record = session.execute(
                        select(SimulationRecord).where(
                            SimulationRecord.operation_key == result.operation_key
                        )
                    ).scalar_one_or_none()
                    if record is not None:
                        record.ast_fingerprint = ast_fingerprint
                        record.settings_hash = settings_hash
            except Exception as exc:
                logger.debug("Failed to update DB simulation cache record: %s", exc)
