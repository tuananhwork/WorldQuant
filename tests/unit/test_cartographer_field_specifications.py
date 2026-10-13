"""Tests verifying DataCartographer field specifications enrichment (ADR-206)."""

from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.agents.data_cartographer.agent import DataCartographerAgent
from brain_research.domain.alpha import default_catalog


def test_cartographer_infers_field_specifications() -> None:
    """Verify that DataCartographerAgent infers cadence, unit, and subuniverse suitability."""
    catalog = default_catalog()
    agent = DataCartographerAgent(llm_client=MagicMock(), catalog=catalog)

    fields = ["sales", "assets", "anl4_afv4_eps_mean", "implied_volatility_call_30", "adv20"]
    specs = agent._infer_field_specifications(fields)

    assert "sales" in specs
    assert specs["sales"].cadence == "QUARTERLY"
    assert specs["sales"].unit == "CURRENCY"

    assert "anl4_afv4_eps_mean" in specs
    assert specs["anl4_afv4_eps_mean"].cadence == "ANNUAL"
    assert specs["anl4_afv4_eps_mean"].unit == "DOLLAR_PER_SHARE"

    assert "implied_volatility_call_30" in specs
    assert specs["implied_volatility_call_30"].cadence == "DAILY"
    assert specs["implied_volatility_call_30"].subuniverse_suitability == "LARGE_CAP_ONLY"

    assert "adv20" in specs
    assert specs["adv20"].cadence == "DAILY"
    assert specs["adv20"].unit == "SHARE_COUNT"
