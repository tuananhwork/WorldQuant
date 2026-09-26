"""Unit tests for catalog subsetting, topic clustering, and prompt token optimization."""

from datetime import datetime, timezone

from brain_research.application.generation import (
    AlphaGenerator,
    GeneratedAlphaBatch,
    _select_prompt_fields,
)
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.domain.alpha import default_catalog
from brain_research.domain.catalog_data import (
    TOPIC_CLUSTERS,
    get_catalog_subset,
)
from brain_research.domain.models import ResearchClaim, ResearchPacket


class DummyLLMClient(OpenAICompatibleClient):
    """Fake LLM client for testing prompt structure without external network calls."""

    def __init__(self) -> None:
        self.last_system: str | None = None
        self.last_user: str | None = None
        self._last_usage: dict[str, float] = {
            "prompt_tokens": 120.0,
            "completion_tokens": 80.0,
        }

    @property
    def current_model_name(self) -> str:
        return "mock-gemini-3.6-flash"

    def complete_json(
        self,
        *,
        system: str,
        user: str,
        response_model: type[GeneratedAlphaBatch],
        temperature: float = 0.2,
    ) -> GeneratedAlphaBatch:
        self.last_system = system
        self.last_user = user
        return GeneratedAlphaBatch(
            hypothesis="Test financial hypothesis for alpha generation",
            expressions=[
                "ts_decay_linear(group_rank(roe, subindustry), 10)",
                "ts_decay_linear(group_neutralize(divide(close, vwap), subindustry), 5)",
            ],
            rationale=["Combines profitability with price volume signal."],
        )


def test_topic_clusters_definition() -> None:
    """Verify that TOPIC_CLUSTERS contains all required categories and fields."""
    assert "price_volume" in TOPIC_CLUSTERS
    assert "fundamental_ratios" in TOPIC_CLUSTERS
    assert "analyst_sentiment" in TOPIC_CLUSTERS
    assert "macro_market" in TOPIC_CLUSTERS

    assert "close" in TOPIC_CLUSTERS["price_volume"]
    assert "volume" in TOPIC_CLUSTERS["price_volume"]

    assert "assets" in TOPIC_CLUSTERS["fundamental_ratios"]
    assert "ebitda" in TOPIC_CLUSTERS["fundamental_ratios"]
    assert "cashflow_op" in TOPIC_CLUSTERS["fundamental_ratios"]

    assert "target_price" in TOPIC_CLUSTERS["analyst_sentiment"]
    assert "eps_estimate" in TOPIC_CLUSTERS["analyst_sentiment"]

    assert "market_cap" in TOPIC_CLUSTERS["macro_market"]
    assert "subindustry" in TOPIC_CLUSTERS["macro_market"]


def test_get_catalog_subset_by_topic() -> None:
    """Verify get_catalog_subset filters by topic and respects limit."""
    pv = get_catalog_subset("price_volume")
    assert "close" in pv
    assert "volume" in pv
    assert "assets" not in pv

    fr = get_catalog_subset("fundamental_ratios")
    assert "assets" in fr
    assert "ebitda" in fr
    assert "target_price" not in fr

    sentiment = get_catalog_subset("analyst_sentiment")
    assert "target_price" in sentiment
    assert "eps_estimate" in sentiment

    macro = get_catalog_subset("macro_market")
    assert "market_cap" in macro
    assert "subindustry" in macro

    # Test limit parameter
    limited = get_catalog_subset("fundamental_ratios", limit=3)
    assert len(limited) <= 3
    assert limited == TOPIC_CLUSTERS["fundamental_ratios"][:3]

    # Test fallback with topic=None
    all_subset = get_catalog_subset(None, limit=50)
    assert len(all_subset) > 0
    assert "close" in all_subset
    assert "assets" in all_subset


def test_brain_catalog_get_subset() -> None:
    """Verify BrainCatalog method get_subset works with catalog instance."""
    catalog = default_catalog()
    subset = catalog.get_subset("price_volume")
    assert "close" in subset
    assert "volume" in subset
    assert len(subset) <= 50


def test_select_prompt_fields_with_topic() -> None:
    """Verify _select_prompt_fields integrates topic clustering."""
    catalog = default_catalog()
    packet = ResearchPacket(
        packet_id="pkt-topic-1",
        source_manifest=["s1"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                text="Analyst target price revisions predict near-term drift",
                source_ids=["s1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Analyst sentiment signal",
        created_at=datetime.now(timezone.utc),
    )

    fields_sentiment = _select_prompt_fields(catalog, packet, topic="analyst_sentiment")
    assert (
        "target_price" in fields_sentiment
        or "eps_estimate" in fields_sentiment
        or "est_eps" in fields_sentiment
        or "scl12_sentiment" in fields_sentiment
    )

    fields_fundamental = _select_prompt_fields(
        catalog, packet, topic="fundamental_ratios"
    )
    assert "assets" in fields_fundamental or "ebitda" in fields_fundamental


def test_select_prompt_fields_is_strict_for_custom_catalog_and_topics() -> None:
    """Topic/static hints must not leak fields absent from a live catalog."""
    from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator

    catalog = BrainCatalog(
        catalog_version="obfuscated-v1",
        fields=[
            CatalogField(name="live_signal_a", category="custom"),
            CatalogField(name="live_signal_b", category="custom"),
        ],
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )
    packet = ResearchPacket(
        packet_id="pkt-strict-catalog",
        source_manifest=["s1"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                text="close volume free_cash_flow target_price",
                source_ids=["s1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Analyst sentiment and price volume",
        created_at=datetime.now(timezone.utc),
    )

    for topic in (
        "price_volume",
        "fundamental_ratios",
        "analyst_sentiment",
        "unknown-topic",
    ):
        selected = _select_prompt_fields(catalog, packet, topic=topic)
        assert set(selected) <= catalog.field_names
        assert selected == sorted(selected)


def test_select_prompt_fields_uses_regular_input_gate() -> None:
    from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator

    catalog = BrainCatalog(
        catalog_version="regular-prompt-v1",
        fields=[
            CatalogField(name="regular_signal", category="fundamental"),
            CatalogField(name="event_signal", category="news", is_event=True),
            CatalogField(name="sector", category="classification", data_type="group"),
        ],
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )
    packet = ResearchPacket(
        packet_id="pkt-regular-prompt",
        source_manifest=["s1"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                text="Event news and fundamental signal",
                source_ids=["s1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Regular cross-sectional signal",
        created_at=datetime.now(timezone.utc),
    )

    selected = _select_prompt_fields(catalog, packet, topic="news_sentiment")

    assert "event_signal" not in selected
    assert "regular_signal" in selected
    assert "sector" in selected
    assert selected.telemetry["regular_inputs_only"] is True


def test_select_prompt_fields_only_uses_alias_when_target_is_live() -> None:
    """Aliases are accepted only when their destination is catalog-bound."""
    from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator

    catalog = BrainCatalog(
        catalog_version="alias-v1",
        fields=[CatalogField(name="fcf", category="custom")],
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )
    packet = ResearchPacket(
        packet_id="pkt-alias-catalog",
        source_manifest=["s1"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                text="free_cash_flow",
                source_ids=["s1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Free cash flow",
        created_at=datetime.now(timezone.utc),
    )

    selected = _select_prompt_fields(catalog, packet, topic="fundamental_ratios")
    assert selected == ["fcf"]
    assert set(selected) <= catalog.field_names


def test_alpha_generator_prompt_tokens_under_limit_and_json_structure() -> None:
    """Verify that AlphaGenerator generates prompts < 5,000 tokens and valid JSON structure."""
    client = DummyLLMClient()
    catalog = default_catalog()
    generator = AlphaGenerator(client=client, catalog=catalog)

    packet = ResearchPacket(
        packet_id="pkt-token-test",
        source_manifest=["s1", "s2"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                text="High operating cashflow to assets indicates quality earnings",
                source_ids=["s1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Cashflow operational profitability alpha",
        formula_patterns=["group_neutralize(divide(cashflow_op, assets), subindustry)"],
        created_at=datetime.now(timezone.utc),
    )

    result = generator.generate(packet, topic="fundamental_ratios")

    # Verify JSON output structure
    assert result.prompt_version == "alpha-generation-v2"
    assert len(result.candidates) > 0
    assert result.candidates[0].candidate_id.startswith("candidate-pkt-token-test")

    # Verify system and user prompt was passed
    assert client.last_system is not None
    assert client.last_user is not None

    full_prompt = f"{client.last_system}\n\n{client.last_user}"
    word_count = len(full_prompt.split())
    # Standard token estimation: 1 word ~ 1.3 tokens
    estimated_tokens = word_count * 1.3

    # CRITICAL ACCEPTANCE REQUIREMENT: Prompt tokens MUST be < 5,000 tokens
    assert estimated_tokens < 5000, (
        f"Prompt token count estimated at {estimated_tokens}, expected < 5000"
    )
    assert result.usage.get("prompt_tokens_est", 0.0) < 5000.0
