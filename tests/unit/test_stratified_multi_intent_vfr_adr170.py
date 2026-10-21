from unittest.mock import MagicMock

from brain_research.application.context_compiler import (
    retrieve_fields_by_vector_descriptions,
)
from brain_research.domain.alpha import default_catalog


def test_stratified_multi_intent_vfr_allocation(monkeypatch):
    """Verify retrieve_fields_by_vector_descriptions allocates fields across multiple distinct descriptions (ADR-170)."""
    cat = default_catalog()
    packet = MagicMock()
    packet.target_field_descriptions = [
        "Analyst consensus earnings per share revisions drift",
        "Equity options implied volatility skew metrics",
    ]
    packet.target_data_descriptions = None
    packet.target_field_keywords = []
    packet.hypothesis = "Test hypothesis"
    packet.lineage_id = "test-lineage"

    def mock_search_vector_datafields(query, top_k=8, filter_regular=True, **kwargs):
        q_low = query.lower()
        if "analyst" in q_low or "earnings" in q_low:
            return [
                {"name": "sales", "is_event": False},
                {"name": "equity", "is_event": False},
            ]
        elif "option" in q_low or "skew" in q_low:
            return [
                {"name": "returns", "is_event": False},
                {"name": "volume", "is_event": False},
            ]
        return [{"name": "close", "is_event": False}]

    monkeypatch.setattr(
        "brain_research.adapters.vector_store.search_vector_datafields",
        mock_search_vector_datafields,
    )
    monkeypatch.setattr(
        "brain_research.adapters.vector_store.get_vector_store_client",
        lambda: MagicMock(),
    )
    monkeypatch.setattr(
        "brain_research.adapters.vector_store.get_embedding_model",
        lambda: MagicMock(),
    )

    fields = retrieve_fields_by_vector_descriptions(
        catalog=cat,
        packet=packet,
        regular_inputs_only=True,
    )

    assert len(fields) >= 4
    # Both descriptions must be represented in the final selection
    assert "sales" in fields or "equity" in fields
    assert "returns" in fields or "volume" in fields


def test_dynamic_frequency_catalytic_pairing(monkeypatch):
    """Verify dynamic frequency catalytic pairing injects a daily trading metric when only quarterly fields are selected (ADR-170)."""
    cat = default_catalog()
    packet = MagicMock()
    # Query only requests quarterly accounting metrics
    packet.target_field_descriptions = [
        "Quarterly corporate sales turnover",
    ]
    packet.target_data_descriptions = None
    packet.target_field_keywords = []
    packet.hypothesis = "Test hypothesis"
    packet.lineage_id = "test-lineage"

    def mock_search_vector_datafields(query, top_k=8, filter_regular=True, **kwargs):
        return [
            {"name": "sales", "is_event": False},
            {"name": "equity", "is_event": False},
        ]

    monkeypatch.setattr(
        "brain_research.adapters.vector_store.search_vector_datafields",
        mock_search_vector_datafields,
    )
    monkeypatch.setattr(
        "brain_research.adapters.vector_store.get_vector_store_client",
        lambda: MagicMock(),
    )
    monkeypatch.setattr(
        "brain_research.adapters.vector_store.get_embedding_model",
        lambda: MagicMock(),
    )

    fields = retrieve_fields_by_vector_descriptions(
        catalog=cat,
        packet=packet,
        regular_inputs_only=True,
    )

    # Must contain quarterly fields PLUS at least one daily catalytic metric (returns, volume, adv20, vwap, close)
    assert "sales" in fields
    daily_catalysts = {"returns", "volume", "adv20", "vwap", "close"}
    assert any(c in fields for c in daily_catalysts), (
        "Must inject at least one daily market catalyst"
    )
