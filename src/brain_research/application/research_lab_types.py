"""Research lab types helpers split from research_lab_run."""

from __future__ import annotations

import logging
from enum import StrEnum
from typing import TYPE_CHECKING

from pydantic import Field

from brain_research.domain.models_core import StrictModel

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)


class ResearchLane(StrEnum):
    """Orthogonal starting points for opportunity discovery."""

    LITERATURE_MECHANISM = "literature_mechanism"
    PORTFOLIO_GAP = "portfolio_gap"
    CATALOG_GAP = "catalog_gap"
    FAILURE_REVERSAL = "failure_reversal"
    REGIME_CONDITIONED = "regime_conditioned"


class NoveltyConflict(StrictModel):
    """Explain why a proposal is too close to an admitted thesis."""

    prior_turn_id: str
    prior_title: str
    concept_overlap: float = Field(ge=0.0, le=1.0)
    intent_overlap: float = Field(ge=0.0, le=1.0)
    reason: str
