from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.application.generation import AlphaGenerator
from brain_research.application.optimizer import AlphaOptimizerEngine
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import ResearchClaim, ResearchPacket, utc_now


def _make_dummy_packet() -> ResearchPacket:
    claim = ResearchClaim(
        claim_id="clm-adr120-1",
        text="Idiosyncratic volatility and earnings momentum",
        source_ids=["src-1"],
        as_of=utc_now(),
        leakage_checked=True,
    )
    return ResearchPacket(
        packet_id="pkt-test-adr120-1",
        hypothesis="Within the US TOP3000 universe, multi-factor dispersion combines with short-term price momentum.",
        source_manifest=["source://arxiv/9999"],
        claims=[claim],
        created_at=utc_now(),
    )


def test_system_prompt_contains_dispersion_topology_and_return_scaling():
    catalog = default_catalog()
    client = MagicMock()
    generator = AlphaGenerator(client=client, catalog=catalog, max_candidates=3)
    packet = _make_dummy_packet()

    prompt = generator._build_system_prompt(
        packet, ["returns", "close", "volume", "cap"]
    )

    # Verify abstract principles are present without sample alpha formulas
    assert "Multi-Factor" in prompt or "Weight Dispersion" in prompt
    assert "Fitness Optimization" in prompt
    assert "CONCENTRATED_WEIGHT" in prompt


def test_optimizer_generates_reuniformization_variants_for_multi_rank_multiplication():
    from unittest.mock import MagicMock

    from brain_research.domain.alpha import resolve_active_catalog
    from brain_research.domain.models import AlphaCandidate

    catalog = resolve_active_catalog()
    mock_modeler = MagicMock()
    mock_modeler.refine_candidate_with_llm.return_value = [
        AlphaCandidate(
            candidate_id="cand-reunif-opt",
            expression="group_neutralize(group_rank(multiply(group_rank(unsystematic_risk_last_60_days, subindustry), group_rank(ts_backfill(earnings_per_share_maximum, 60), subindustry)), subindustry), subindustry)",
            fingerprint="fp-reunif",
        )
    ]
    engine = AlphaOptimizerEngine(catalog=catalog, max_steps=1, modeler=mock_modeler)

    # Multi-rank product formula that previously triggered CONCENTRATED_WEIGHT
    expr = "scale(multiply(group_rank(unsystematic_risk_last_60_days, subindustry), group_rank(ts_backfill(earnings_per_share_maximum, 60), subindustry)))"
    variants = engine.generate_optimization_variants(expr)

    assert len(variants) > 0
    # Must generate variants wrapped with group_rank and group_neutralize to re-uniformize distribution
    assert any("group_rank(" in v and "group_neutralize(" in v for v in variants), (
        f"Expected re-uniformized group_rank variant in: {variants}"
    )
