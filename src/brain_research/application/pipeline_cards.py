"""Pipeline cards: CardParityResult, validate_card_parity."""

from __future__ import annotations

import logging
from typing import Any

from pydantic import Field

from brain_research.application.pipeline_intent_phases import _norm
from brain_research.domain.models_core import StrictModel
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    ResearchHypothesis,
    ResearchPacket,
)

logger = logging.getLogger(__name__)


class CardParityResult(StrictModel):
    """Result of checking that every structured view agrees with the card."""

    passed: bool
    reasons: list[str] = Field(default_factory=list)
    hypothesis_id: str | None = None
    card_hash: str | None = None


def validate_card_parity(
    card: CanonicalHypothesisCard,
    *,
    structured_hypothesis: ResearchHypothesis | dict[str, Any] | None = None,
    packet: ResearchPacket | dict[str, Any] | None = None,
) -> CardParityResult:
    """Reject a structured view that diverges from the immutable card."""

    reasons: list[str] = []
    for label, value in (
        ("structured_hypothesis", structured_hypothesis),
        ("research_packet", packet),
    ):
        if value is None:
            continue
        raw = (
            value.model_dump(mode="json")
            if isinstance(value, StrictModel)
            else dict(value)
        )
        identifier = raw.get("hypothesis_id")
        if identifier and str(identifier) != card.hypothesis_id:
            reasons.append(f"{label.upper()}_HYPOTHESIS_ID_MISMATCH")
        lineage = raw.get("lineage_id")
        if lineage and str(lineage) != card.lineage_id:
            reasons.append(f"{label.upper()}_LINEAGE_ID_MISMATCH")
        statement = raw.get("statement") or raw.get("hypothesis")
        if statement and str(statement).strip() != card.statement.strip():
            reasons.append(f"{label.upper()}_STATEMENT_MISMATCH")
        mechanism = raw.get("mechanism") or raw.get("economic_mechanism")
        if (
            mechanism
            and card.economic_mechanism
            and _norm(mechanism) != _norm(card.economic_mechanism)
        ):
            reasons.append(f"{label.upper()}_MECHANISM_MISMATCH")
        direction = raw.get("expected_direction")
        if isinstance(direction, dict):
            direction = direction.get("value")
        if direction and str(direction).lower() != str(card.expected_direction).lower():
            reasons.append(f"{label.upper()}_DIRECTION_MISMATCH")
        horizon = raw.get("holding_horizon_days")
        if horizon is None and isinstance(raw.get("horizon"), dict):
            horizon = raw["horizon"].get("value")
        if horizon is not None and int(horizon) != card.holding_horizon_days:
            reasons.append(f"{label.upper()}_HORIZON_MISMATCH")
        supplied_hash = raw.get("card_hash")
        if supplied_hash and str(supplied_hash) != card.card_hash:
            reasons.append(f"{label.upper()}_CARD_HASH_MISMATCH")
    return CardParityResult(
        passed=not reasons,
        reasons=list(dict.fromkeys(reasons)),
        hypothesis_id=card.hypothesis_id,
        card_hash=card.card_hash,
    )
