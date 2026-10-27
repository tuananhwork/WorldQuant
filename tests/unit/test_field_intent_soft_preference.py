"""Unit tests for Soft Intent Guidance and Debiaised Generation Prompting (Remediation 2026-09-28 Part 1)."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.application.generation import (
    AlphaGenerator,
    GeneratedAlphaBatch,
)
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models_research import (
    FieldIntentBinding,
    FieldIntentMap,
    IntentMapStatus,
    MappingKind,
    ResearchClaim,
    ResearchPacket,
)
from brain_research.llm_contracts.generation.schemas import GeneratedCandidate


def _make_test_packet() -> ResearchPacket:
    claim = ResearchClaim(
        claim_id="claim-soft-intent-1",
        text="Operating margin efficiency and debt leverage anomaly",
        source_ids=["src-1"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )
    return ResearchPacket(
        packet_id="pkt-soft-intent-test",
        source_manifest=["src-1"],
        hypothesis="Operating margin efficiency and debt leverage anomaly",
        mechanism="Institutional underreaction to persistent cash earnings quality.",
        target_categories=["FUNDAMENTAL_BASIC", "MODEL"],
        target_field_keywords=["operating_income", "sales", "debt", "assets"],
        claims=[claim],
        created_at=datetime.now(timezone.utc),
        context_snapshot_hash=hashlib.sha256(b"soft-intent").hexdigest(),
    )


def test_soft_intent_guidance_does_not_force_irrelevant_fields():
    """Verify that a noisy or accidental intent field (e.g., earnings_per_share_maximum)

    is not treated as an authoritative mandatory filter that rejects valid economic formulas.
    """
    catalog = default_catalog()

    mock_client = MagicMock()
    mock_client.complete_json.return_value = GeneratedAlphaBatch(
        hypothesis="Operating margin efficiency relative to assets",
        candidates=[
            GeneratedCandidate(
                expression="group_neutralize(divide(operating_income, max(sales, 1000)), subindustry)"
            ),
            GeneratedCandidate(
                expression="group_neutralize(divide(subtract(operating_income, debt), max(assets, 1000)), subindustry)"
            ),
        ],
    )

    service = AlphaGenerator(catalog=catalog, client=mock_client)
    packet = _make_test_packet()

    noisy_intent_map = FieldIntentMap(
        hypothesis_id="hyp-1",
        card_hash=hashlib.sha256(b"card-1").hexdigest(),
        status=IntentMapStatus.SUPPORTED,
        bindings=[
            FieldIntentBinding(
                intent="operating_margin",
                selected_fields=["operating_income", "sales"],
                mapping_kind=MappingKind.DIRECT,
            ),
            FieldIntentBinding(
                intent="accidental_eps_max",
                selected_fields=["earnings_per_share_maximum"],
                mapping_kind=MappingKind.DIRECT,
            ),
        ],
    )

    result = service.generate(
        packet=packet,
        field_intent_map=noisy_intent_map,
        target_categories=["FUNDAMENTAL_BASIC"],
    )

    assert len(result.candidates) > 0
    expressions = [c.expression for c in result.candidates]
    assert any("operating_income" in e for e in expressions)

    call_args = mock_client.complete_json.call_args
    user_prompt = call_args.kwargs.get("user") or call_args[1].get("user", "")
    system_prompt = call_args.kwargs.get("system") or call_args[1].get("system", "")

    # Prompt must provide recommended guidance rather than forcing rigid exclusion
    assert (
        "RECOMMENDED INTENT GUIDANCE" in user_prompt
        or "RECOMMENDED INTENT GUIDANCE" in system_prompt
    )
