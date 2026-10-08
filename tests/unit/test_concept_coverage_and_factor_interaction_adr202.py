"""TDD Unit Tests for ADR-202:
Enforce 100% Concept Coverage Checklist and Non-Linear Factor Interaction.
"""

from brain_research.agents.data_cartographer.prompts import (
    DATA_CARTOGRAPHER_SYSTEM_PROMPT,
)
from brain_research.agents.data_cartographer.tools import DataCartographerTools
from brain_research.domain.alpha import default_catalog
from brain_research.llm_contracts.cartography.prompts import (
    CARTOGRAPHY_SYSTEM_PROMPT,
    build_cartography_user_prompt,
)
from brain_research.llm_contracts.cartography.schemas import CartographyInput


def test_datacartographer_prompts_mandate_full_concept_coverage() -> None:
    """Verify system prompts explicitly mandate mapping EVERY target concept in the hypothesis."""
    for prompt in (CARTOGRAPHY_SYSTEM_PROMPT, DATA_CARTOGRAPHER_SYSTEM_PROMPT):
        assert "CONCEPT COVERAGE" in prompt.upper() or "EVERY" in prompt.upper()
        assert "target_concepts" in prompt or "concept" in prompt.lower()


def test_datacartographer_user_prompt_formats_numbered_checklist() -> None:
    """Verify build_cartography_user_prompt formats target concepts as a clear numbered list."""
    payload = CartographyInput(
        hypothesis_statement="Test hypothesis",
        target_concepts=[
            "Analyst consensus EPS mean revisions",
            "Out-of-the-money options implied volatility skew",
            "Twenty-day average daily trading volume",
        ],
    )
    user_prompt = build_cartography_user_prompt(payload)
    assert "1. Analyst consensus EPS mean revisions" in user_prompt
    assert "2. Out-of-the-money options implied volatility skew" in user_prompt
    assert "3. Twenty-day average daily trading volume" in user_prompt


def test_cartographer_tools_always_provide_similarity_score_and_dataset_id() -> None:
    """Verify DataCartographerTools methods always return similarity_score and dataset_id uniformly."""
    cat = default_catalog()
    tools = DataCartographerTools(cat)

    res_semantic = tools.find_fields_by_semantic_concept("operating cash flow", top_k=3)
    assert len(res_semantic) > 0
    for r in res_semantic:
        assert "similarity_score" in r, f"Missing similarity_score in result: {r}"
        assert isinstance(r["similarity_score"], (int, float))
        assert "name" in r
        assert "category" in r
        assert "dataset_id" in r

    res_exact = tools.search_fields_by_exact_terms("volume", limit=3)
    assert len(res_exact) > 0
    for r in res_exact:
        assert "similarity_score" in r, f"Missing similarity_score in exact result: {r}"
        assert "name" in r
        assert "category" in r
        assert "dataset_id" in r

def test_alpha_generator_prompt_includes_factor_interaction_guidance() -> None:
    """Verify AlphaGenerator system prompt includes factor interaction and ratio scaling directives."""
    from datetime import datetime, timezone

    from brain_research.application.generation import AlphaGenerator
    from brain_research.application.llm import OpenAICompatibleClient
    from brain_research.config import Settings
    from brain_research.domain.alpha import default_catalog
    from brain_research.domain.models import ResearchClaim, ResearchPacket

    cat = default_catalog()
    generator = AlphaGenerator(client=OpenAICompatibleClient(Settings()), catalog=cat)
    packet = ResearchPacket(
        packet_id="pkt-test-1",
        hypothesis="Test hypothesis statement",
        source_manifest=["https://arxiv.org/abs/2609.0001"],
        claims=[
            ResearchClaim(
                claim_id="clm-1",
                source_ids=["src-1"],
                text="Stock returns mean revert over 10 days.",
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        created_at=datetime.now(timezone.utc),
    )
    prompt = generator._build_system_prompt(packet, ["close", "volume"])
    assert "FACTOR INTERACTION & RATIO SCALING ARCHITECTURES" in prompt
    assert "Uncertainty Normalization" in prompt
    assert "Cross-Dimensional Modulation" in prompt

