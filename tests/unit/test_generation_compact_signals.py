"""Opt-in compact-signal directive for initial generation (A/B switch).

Evidence (runs 31-46): 96% of initial candidates combined four or more catalog fields,
usually spanning three categories, and only 4% reached |Sharpe| >= 1.0. History holds
almost no compact seeds, so the directive ships behind a flag for a live comparison.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock

from brain_research.application.generation import AlphaGenerator
from brain_research.application.generation.generator_prompt_sections import (
    COMPACT_SIGNAL_DIRECTIVE,
)
from brain_research.config import Settings
from brain_research.domain.alpha import default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.models_research import ResearchClaim, ResearchPacket
from brain_research.llm_contracts.generation.schemas import GeneratedCandidate


def _catalog() -> BrainCatalog:
    return default_catalog()


def _packet() -> ResearchPacket:
    now = datetime.now(timezone.utc)
    return ResearchPacket(
        packet_id="pkt-compact",
        title="Volume shock reversal",
        hypothesis="Abnormal volume precedes short-term price reversal",
        source_manifest=["arxiv:test"],
        claims=[
            ResearchClaim(
                claim_id="claim-compact",
                text="Abnormal volume precedes short-term price reversal",
                source_ids=["arxiv:test"],
                source_tier="academic",
                as_of=now,
                leakage_checked=True,
            )
        ],
        created_at=now,
    )


def _user_prompt(compact: bool) -> str:
    client = MagicMock()
    client.settings = Settings(generation_compact_signals=compact)
    captured: dict[str, str] = {}

    def complete_json(*args: Any, **kwargs: Any) -> Any:
        captured["user"] = str(kwargs.get("user", ""))
        return kwargs["response_model"](
            hypothesis="Volume shock reversal",
            candidates=[GeneratedCandidate(expression="rank(divide(volume, adv20))")],
        )

    client.complete_json = complete_json
    AlphaGenerator(client=client, catalog=_catalog()).generate(
        _packet(), topic="VOLUME"
    )
    return captured["user"]


def test_compact_directive_is_off_by_default() -> None:
    assert Settings().generation_compact_signals is False
    assert COMPACT_SIGNAL_DIRECTIVE not in _user_prompt(compact=False)


def test_compact_directive_reaches_the_generation_prompt_when_enabled() -> None:
    assert COMPACT_SIGNAL_DIRECTIVE in _user_prompt(compact=True)
