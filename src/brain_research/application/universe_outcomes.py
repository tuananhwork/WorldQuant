"""Per-profile simulation outcomes used to route new research cycles."""

from __future__ import annotations

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from brain_research.persistence.models import SimulationRecord

__all__ = ["profile_key", "profile_outcomes"]


def profile_key(universe: object, decay: object) -> str:
    """Stable key for a simulation profile: ``UNIVERSE|decay``."""
    return f"{str(universe or '').strip().upper()}|{str(decay or '').strip()}"


def profile_outcomes(engine: Engine) -> dict[str, tuple[int, int]]:
    """``profile -> (succeeded simulations, simulations that passed every WQ check)``."""
    outcomes: dict[str, tuple[int, int]] = {}
    with Session(engine) as session:
        rows = session.execute(
            select(
                SimulationRecord.settings,
                SimulationRecord.result_json,
                SimulationRecord.status,
            )
        )
        for settings, result, status in rows:
            if str(status).upper() != "SUCCEEDED":
                continue
            checks = (result or {}).get("checks") or []
            clean = bool(checks) and not any(
                str(check.get("result", "")).upper() == "FAIL"
                for check in checks
                if isinstance(check, dict)
            )
            key = profile_key(
                (settings or {}).get("universe"), (settings or {}).get("decay")
            )
            total, passed = outcomes.get(key, (0, 0))
            outcomes[key] = (total + 1, passed + int(clean))
    return outcomes
