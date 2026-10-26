from __future__ import annotations

import re
from unittest.mock import MagicMock

from brain_research.application.generation import AlphaGenerator
from brain_research.domain.alpha import default_catalog
from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.models_core import utc_now
from brain_research.domain.models_research import ResearchClaim, ResearchPacket


def _make_dummy_packet() -> ResearchPacket:
    claim = ResearchClaim(
        claim_id="clm-1",
        text="Sales growth predictability and momentum",
        source_ids=["src-1"],
        as_of=utc_now(),
        leakage_checked=True,
    )
    return ResearchPacket(
        packet_id="pkt-test-prompt-1",
        hypothesis="Within the US TOP3000 universe, equities with accelerating sales growth decouple from historical volatility.",
        source_manifest=["source://arxiv/1234"],
        claims=[claim],
        created_at=utc_now(),
    )


def test_system_prompt_pure_english_and_no_sample_alphas():
    catalog = default_catalog()
    client = MagicMock()
    generator = AlphaGenerator(client=client, catalog=catalog, max_candidates=3)
    packet = _make_dummy_packet()

    system_prompt = generator.build_system_prompt(packet)

    # 1. English Purity (No Vietnamese Unicode characters)
    vietnamese_char_pattern = re.compile(
        r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]",
        re.IGNORECASE,
    )
    assert not vietnamese_char_pattern.search(system_prompt), (
        "System prompt must not contain Vietnamese characters"
    )

    # 2. No Sample Alpha Formulas
    sample_alpha_patterns = [
        r"rank\s*\(\s*volume\s*\)",
        r"rank\s*\(\s*close\s*\)",
        r"add\s*\(\s*abs\s*\(",
        r"ts_decay_linear\s*\(\s*volume\s*/",
    ]
    for pattern in sample_alpha_patterns:
        assert not re.search(pattern, system_prompt, flags=re.IGNORECASE), (
            f"System prompt must not contain sample formula matching {pattern}"
        )

    # 3. Abstract Mathematical Principles Presence
    lowered = system_prompt.lower()
    assert "scale invariance" in lowered
    assert "level versus change" in lowered
    assert "cadence" in lowered
    assert "regimes" in lowered

    # 4. Intra-batch diversity is requested without named archetypes
    assert "BATCH DIVERSITY" in system_prompt
    assert "archetype" in lowered


def test_dynamic_policy_thresholds_in_prompt():
    catalog = default_catalog()
    client = MagicMock()
    generator = AlphaGenerator(client=client, catalog=catalog, max_candidates=2)
    packet = _make_dummy_packet()

    custom_policy = EvaluationPolicy(
        version="custom-v1",
        min_sharpe=1.35,
        min_fitness=1.10,
        max_turnover=0.60,
    )

    prompt = generator.build_system_prompt(packet, policy=custom_policy)
    assert "Sharpe >= 1.35" in prompt
    assert "Fitness >= 1.1" in prompt
    assert "Turnover <= 0.6" in prompt
