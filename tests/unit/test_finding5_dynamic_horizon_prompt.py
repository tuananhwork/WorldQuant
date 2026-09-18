from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.application.generation import AlphaGenerator
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import ResearchPacket
from brain_research.domain.research import ResearchClaim


def test_generation_prompts_have_no_hardcoded_lookback_buckets():
    generator = AlphaGenerator(client=MagicMock(), catalog=default_catalog())
    sha = "a" * 64
    now = datetime.now(timezone.utc)
    packet = ResearchPacket(
        packet_id="pkt-1",
        source_manifest=[sha],
        claims=[ResearchClaim(claim_id="c1", text="claim text", source_ids=["s1"], as_of=now, content_hash=sha, leakage_checked=True)],
        hypothesis="Test hypothesis for dynamic horizon",
        created_at=now,
    )

    sys_prompt = generator._build_system_prompt(packet=packet, prompt_fields=["close", "returns"])
    assert len(sys_prompt) > 0

    import inspect
    gen_source = inspect.getsource(AlphaGenerator)
    assert "1-2 days (Ultra-Short)" not in gen_source
    assert "5-10 days (Short)" not in sys_prompt
    assert "20-60 days (Medium)" not in sys_prompt
