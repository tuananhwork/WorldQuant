from unittest.mock import MagicMock

from brain_research.application.context_compiler import (
    discover_theme_catalog_anchors,
    format_catalog_anchors_for_prompt,
    retrieve_fields_by_vector_descriptions,
)
from brain_research.application.generation.formatting import (
    StructuralFieldSlots,
    _format_prompt_fields,
    format_structural_slots_for_prompt,
    organize_structural_field_slots,
)
from brain_research.application.generation.generator import AlphaGenerator
from brain_research.application.generation.models import GeneratedAlphaBatch
from brain_research.domain.alpha import default_catalog


def test_discover_theme_catalog_anchors():
    """Verify discover_theme_catalog_anchors returns verified anchors for various themes."""
    cat = default_catalog()

    # Fundamental theme
    fund_anchors = discover_theme_catalog_anchors(cat, "FUNDAMENTAL_VALUATION", max_anchors=15)
    assert len(fund_anchors) >= 6
    roles = {a["role"] for a in fund_anchors}
    assert "scale_normalizer" in roles
    assert "interaction" in roles
    assert "grouping" in roles

    # Analyst theme
    analyst_anchors = discover_theme_catalog_anchors(cat, "ANALYST_REVISION", max_anchors=15)
    assert len(analyst_anchors) >= 6

    # Formatting
    formatted = format_catalog_anchors_for_prompt(fund_anchors)
    assert "VERIFIED CATALOG DATA ENTITIES" in formatted
    assert "Scale Normalizers" in formatted
    assert "Categorical Grouping" in formatted


def test_retrieve_fields_by_vector_descriptions_top_k_5_resilience(monkeypatch):
    """Verify retrieve_fields_by_vector_descriptions picks 2nd candidate when 1st is excluded."""
    cat = default_catalog()
    packet = MagicMock()
    packet.target_field_descriptions = ["operating profitability", "trading liquidity"]
    packet.target_data_descriptions = None
    packet.target_field_keywords = []
    packet.hypothesis = "Test hypothesis"
    packet.lineage_id = "test-lineage"

    # Suppose candidate 1 is an event field or non-existent, candidate 2 is a valid field
    def mock_batch_search(descriptions, top_k=5, filter_regular=True):
        assert top_k == 5
        return ["invalid_nonexistent_field_xyz", "returns", "volume", "open", "close"]

    monkeypatch.setattr(
        "brain_research.adapters.vector_store.batch_search_field_descriptions",
        mock_batch_search,
    )

    fields = retrieve_fields_by_vector_descriptions(
        catalog=cat,
        packet=packet,
        regular_inputs_only=True,
    )
    assert len(fields) >= 4
    # The valid fields from candidates should be picked
    assert "returns" in fields
    assert "volume" in fields


def test_organize_structural_field_slots():
    """Verify organize_structural_field_slots classifies fields into 4 structural roles."""
    cat = default_catalog()
    test_fields = [
        "cashflow_op",
        "enterprise_value",
        "cap",
        "adv20",
        "volume",
        "subindustry",
        "industry",
    ]

    slots = organize_structural_field_slots(test_fields, cat)
    assert isinstance(slots, StructuralFieldSlots)
    assert "cashflow_op" in slots.signal_fields
    assert "enterprise_value" in slots.scale_normalizers
    assert "cap" in slots.scale_normalizers
    assert "adv20" in slots.interaction_fields
    assert "volume" in slots.interaction_fields
    assert "subindustry" in slots.grouping_fields

    # Formatted prompt
    formatted = format_structural_slots_for_prompt(slots)
    assert "FUNCTIONAL STRUCTURAL SLOTS" in formatted
    assert "Primary Signal Metrics: cashflow_op" in formatted
    assert "Scale Normalizers (USD Denominators): cap, enterprise_value" in formatted
    assert "Liquidity & Interaction Metrics: adv20, volume" in formatted

    # Integrated _format_prompt_fields
    prompt_str = _format_prompt_fields(cat, test_fields)
    assert "FUNCTIONAL STRUCTURAL SLOTS" in prompt_str


def test_generator_system_prompt_includes_financial_ratio_mandate():
    """Verify AlphaGenerator system prompt enforces financial ratio and dimension consistency."""
    cat = default_catalog()
    mock_client = MagicMock()
    mock_client.complete_json.return_value = GeneratedAlphaBatch(
        hypothesis="Test alpha hypothesis",
        expressions=["rank(returns)"]
    )

    generator = AlphaGenerator(client=mock_client, catalog=cat)
    packet = MagicMock()
    packet.hypothesis = "Test alpha hypothesis"
    packet.claims = []
    packet.source_manifest = None
    packet.formula_patterns = []
    packet.target_field_keywords = []
    packet.target_categories = []
    packet.target_horizon_days = None
    packet.packet_id = "pkt-test-123"
    packet.hypothesis_id = "hyp-test-123"
    packet.lineage_id = "hyp-test-123"

    res = generator.generate(
        packet=packet,
        select_prompt_fields_fn=lambda *args, **kwargs: ["returns", "volume", "open", "close"],
    )
    assert len(res.candidates) == 1

    # Check complete_json call arguments
    call_args = mock_client.complete_json.call_args
    system_prompt = call_args.kwargs.get("system") or call_args[1].get("system")
    assert "FINANCIAL RATIO CONSISTENCY" in system_prompt
    assert "sales/adv20 prohibited" in system_prompt
