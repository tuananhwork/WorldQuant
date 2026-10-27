"""Load stored out-of-sample daily PnL series into a correlation proxy."""

from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from brain_research.domain.correlation_proxy import LocalCorrelationProxy
from brain_research.persistence.models import KnownOsDailyPnlRecord

logger = logging.getLogger(__name__)


def load_os_daily_pnl_from_db(
    proxy: LocalCorrelationProxy, engine_or_session: Any
) -> int:
    """Register every ``known_os_daily_pnl`` series on ``proxy``; returns the count."""
    loaded_count = 0
    try:
        if isinstance(engine_or_session, Session):
            for rec in engine_or_session.scalars(select(KnownOsDailyPnlRecord)).all():
                if rec.alpha_id and rec.daily_pnl_json:
                    proxy.register_os_daily_pnl(rec.alpha_id, rec.daily_pnl_json)
                    loaded_count += 1
        elif hasattr(engine_or_session, "connect"):
            with engine_or_session.connect() as conn:
                result = conn.execute(
                    text("SELECT alpha_id, daily_pnl_json FROM known_os_daily_pnl")
                )
                for alpha_id, pnl_raw in ((row[0], row[1]) for row in result):
                    pnl_map = (
                        json.loads(pnl_raw) if isinstance(pnl_raw, str) else pnl_raw
                    )
                    if alpha_id and isinstance(pnl_map, dict):
                        proxy.register_os_daily_pnl(alpha_id, pnl_map)
                        loaded_count += 1
    except Exception:
        logger.warning("Loading OS daily PnL from the database failed", exc_info=True)
    return loaded_count
