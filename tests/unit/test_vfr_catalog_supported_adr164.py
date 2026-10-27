from unittest.mock import MagicMock

from brain_research.application.generation.formatting import _select_prompt_fields
from brain_research.application.generation.generator import AlphaGenerator
from brain_research.application.generation.models import (
    CompatibleFieldList,
    GeneratedAlphaBatch,
)
from brain_research.domain.alpha import default_catalog
from brain_research.llm_contracts.generation.schemas import GeneratedCandidate


def test_vfr_compatibility_sets_catalog_supported(monkeypatch):
    """Verify that _select_prompt_fields sets catalog_supported=True in compatibility dict when VFR succeeds."""
    cat = default_catalog()
    packet = MagicMock()
    packet.target_concepts = [
        "operating cash flow",
        "asset turnover",
        "capital expenditure",
        "liabilities",
    ]
    packet.target_field_keywords = []
    packet.target_categories = []
    packet.target_horizon_days = None
    packet.packet_id = "pkt-test-123"
    packet.hypothesis_id = "hyp-test-123"
    packet.lineage_id = "hyp-test-123"
    packet.hypothesis = "Test hypothesis"
    packet.lineage_id = "test-lineage"

    # Mock retrieve_fields_by_vector_descriptions to return 4 valid fields
    monkeypatch.setattr(
        "brain_research.application.context_compiler.retrieve_fields_by_vector_descriptions",
        lambda **kwargs: ["returns", "volume", "open", "close"],
    )

    fields = _select_prompt_fields(cat, packet)
    assert len(fields) >= 4
    compat = getattr(fields, "compatibility", {})
    assert compat.get("is_supported") is True
    assert compat.get("catalog_supported") is True


def test_generator_does_not_block_when_vfr_fields_provided_with_allocation_contract(
    monkeypatch,
):
    """Verify AlphaGenerator.generate_batch does not raise CatalogContextUnsupportedError when VFR fields are supported."""
    cat = default_catalog()
    mock_client = MagicMock()
    mock_client.complete_json.return_value = GeneratedAlphaBatch(
        hypothesis="Test alpha hypothesis",
        candidates=[GeneratedCandidate(expression="rank(returns)")],
    )

    generator = AlphaGenerator(client=mock_client, catalog=cat)
    packet = MagicMock()
    packet.hypothesis = "Test alpha hypothesis"
    packet.claims = []
    packet.source_manifest = None
    packet.formula_patterns = []
    packet.mechanism = ""
    packet.conditioning = []
    packet.target_field_keywords = []
    packet.target_categories = []
    packet.target_horizon_days = None
    packet.packet_id = "pkt-test-123"
    packet.hypothesis_id = "hyp-test-123"
    packet.lineage_id = "hyp-test-123"

    # CompatibleFieldList with is_supported=True and catalog_supported=True
    vfr_fields = CompatibleFieldList(
        ["returns", "volume", "open", "close"],
        compatibility={
            "compatibility_score": 1.0,
            "is_supported": True,
            "catalog_supported": True,
            "matched_proxies": ["returns", "volume", "open", "close"],
            "unmatched_proxies": [],
        },
    )

    allocation_contract_data = {
        "allocation_id": "alloc-test-123",
        "target_categories": ["Price Volume"],
        "target_keywords": ["returns", "volume"],
    }

    # Mock _select_prompt_fields used internally by generator
    monkeypatch.setattr(
        "brain_research.application.generation._select_prompt_fields",
        lambda *args, **kwargs: vfr_fields,
    )

    # Should not raise CatalogContextUnsupportedError
    result = generator.generate(
        packet=packet,
        allocation_contract=allocation_contract_data,
    )
    assert len(result.candidates) == 1
    assert result.candidates[0].expression == "rank(returns)"


def test_generator_tolerates_missing_catalog_supported_flag_when_is_supported_is_true(
    monkeypatch,
):
    """Verify AlphaGenerator.generate tolerates missing catalog_supported flag if is_supported is True."""
    cat = default_catalog()
    mock_client = MagicMock()
    mock_client.complete_json.return_value = GeneratedAlphaBatch(
        hypothesis="Test alpha hypothesis",
        candidates=[GeneratedCandidate(expression="rank(returns)")],
    )

    generator = AlphaGenerator(client=mock_client, catalog=cat)
    packet = MagicMock()
    packet.hypothesis = "Test alpha hypothesis"
    packet.claims = []
    packet.source_manifest = None
    packet.formula_patterns = []
    packet.mechanism = ""
    packet.conditioning = []
    packet.target_field_keywords = []
    packet.target_categories = []
    packet.target_horizon_days = None
    packet.packet_id = "pkt-test-123"
    packet.hypothesis_id = "hyp-test-123"
    packet.lineage_id = "hyp-test-123"

    # CompatibleFieldList with is_supported=True BUT MISSING catalog_supported!
    vfr_fields = CompatibleFieldList(
        ["returns", "volume", "open", "close"],
        compatibility={
            "compatibility_score": 1.0,
            "is_supported": True,
            # catalog_supported omitted!
            "matched_proxies": ["returns", "volume", "open", "close"],
            "unmatched_proxies": [],
        },
    )

    allocation_contract_data = {
        "allocation_id": "alloc-test-123",
        "target_categories": ["Price Volume"],
        "target_keywords": ["returns", "volume"],
    }

    monkeypatch.setattr(
        "brain_research.application.generation._select_prompt_fields",
        lambda *args, **kwargs: vfr_fields,
    )

    # Before fix, this raises CatalogContextUnsupportedError!
    result = generator.generate(
        packet=packet,
        allocation_contract=allocation_contract_data,
    )
    assert len(result.candidates) == 1
