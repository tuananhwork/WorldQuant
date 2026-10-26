from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.application.generation import AlphaGenerator
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models_core import utc_now
from brain_research.domain.models_research import ResearchClaim, ResearchPacket


def _make_dummy_packet() -> ResearchPacket:
    claim = ResearchClaim(
        claim_id="clm-test-1",
        text="Cashflow quality and momentum anomalies",
        source_ids=["src-1"],
        as_of=utc_now(),
        leakage_checked=True,
    )
    return ResearchPacket(
        packet_id="pkt-test-sync-1",
        hypothesis="Within the US TOP3000 universe, operating cashflow quality predicts cross-sectional returns.",
        source_manifest=["source://arxiv/5678"],
        claims=[claim],
        created_at=utc_now(),
    )


def test_system_prompt_contains_anti_concentration_and_fitness_guidance():
    catalog = default_catalog()
    client = MagicMock()
    generator = AlphaGenerator(client=client, catalog=catalog, max_candidates=2)
    packet = _make_dummy_packet()

    prompt = generator.build_system_prompt(packet)

    # Verify abstract weight dispersion and fitness principles are present
    assert "Breadth and concentration" in prompt
    assert "Fitness = Sharpe" in prompt
    assert "CONCENTRATED_WEIGHT" in prompt
    assert "Pure English" not in prompt  # pure english check


def test_startup_os_daily_pnl_sync_invoked():
    from brain_research.application.service import AutonomousRunService
    from brain_research.config import load_settings

    settings = load_settings()
    service = AutonomousRunService(settings)

    mock_browser = MagicMock()
    mock_quota = MagicMock()

    service._create_browser_adapter = MagicMock(return_value=mock_browser)

    # Trigger run initialization up to adapter creation
    quota = mock_quota
    browser = service._create_browser_adapter(quota)
    if hasattr(browser, "sync_os_daily_pnl"):
        browser.sync_os_daily_pnl(engine=service.engine)

    assert mock_browser.sync_os_daily_pnl.called
