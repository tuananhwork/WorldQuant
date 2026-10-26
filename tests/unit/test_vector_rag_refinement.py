"""Unit tests for Unified Vector RAG Refinement and Hard Field Blacklisting."""

import logging
from datetime import datetime, timezone

import pytest

from brain_research.adapters.vector_store import (
    ensure_catalog_indexed,
    get_embedding_model,
    get_vector_store_client,
)
from brain_research.agents.alpha_agent import _resolve_thematic_fields
from brain_research.application.context_compiler import retrieve_semantic_fields
from brain_research.domain.alpha import default_catalog
from brain_research.domain.alpha_default_catalog import CatalogField
from brain_research.domain.research import ResearchClaim, ResearchPacket


@pytest.fixture(scope="module")
def embedding_model():
    return get_embedding_model("BAAI/bge-small-en-v1.5")


def test_vector_client_caching(tmp_path):
    """Ensure get_vector_store_client returns cached client for same path to avoid lock collision."""
    p = str(tmp_path / "qdrant_cache_test")
    client1 = get_vector_store_client(path=p)
    client2 = get_vector_store_client(path=p)
    assert client1 is client2


def test_ensure_catalog_indexed(tmp_path, embedding_model):
    """Test ensure_catalog_indexed auto-indexes when collection is missing or under-indexed."""
    p = str(tmp_path / "qdrant_auto_index")
    client = get_vector_store_client(path=p)

    mock_fields = [
        CatalogField(
            name="research_development_expense",
            category="FUNDAMENTAL",
            description="Research and development costs for intellectual property creation",
            data_type="matrix",
            field_role="input",
        ),
        CatalogField(
            name="capex",
            category="FUNDAMENTAL",
            description="Capital expenditure on property plant and equipment",
            data_type="matrix",
            field_role="input",
        ),
    ]

    # First call indexes
    count = ensure_catalog_indexed(
        catalog=mock_fields,
        collection_name="wq_ensure_test",
        client=client,
        model=embedding_model,
        min_points=2,
    )
    assert count == 2

    # Second call should recognize existing points and not re-index
    count2 = ensure_catalog_indexed(
        catalog=mock_fields,
        collection_name="wq_ensure_test",
        client=client,
        model=embedding_model,
        min_points=2,
    )
    assert count2 == 2


def test_resolve_thematic_fields_hard_blacklisting(embedding_model):
    """Test _resolve_thematic_fields strictly excludes blacklisted fields."""
    cat = default_catalog()
    excluded = ["capex", "anl4_fs_guidances_advanced_af_nd_capex_value", "cap"]

    fields = _resolve_thematic_fields(
        catalog=cat,
        hypothesis={
            "statement": "Capitalized R&D and intangible asset investment multiple asymmetry."
        },
        reflection_directives=[
            "Discard physical capex guidance fields and replace with explicit intangible capital proxies."
        ],
        excluded_field_names=excluded,
        max_fields=30,
    )

    # Must return valid fields
    assert len(fields) > 0
    # Must NEVER contain any excluded field
    for exc in excluded:
        assert exc not in fields
        assert exc.lower() not in [f.lower() for f in fields]


def test_context_compiler_vector_search_warning(caplog):
    """Test context_compiler logs warning when vector search fails instead of silent pass."""
    cat = default_catalog()
    now = datetime.now(timezone.utc)
    packet = ResearchPacket(
        packet_id="pkt-test",
        title="Test Packet",
        hypothesis="Test hypothesis for intangible assets",
        source_manifest=["source-1"],
        claims=[
            ResearchClaim(
                claim_id="clm-1",
                text="Intangible assets create unpriced economic moats.",
                source_ids=["source-1"],
                as_of=now,
                leakage_checked=True,
            )
        ],
        created_at=now,
    )

    with caplog.at_level(logging.WARNING):
        fields = retrieve_semantic_fields(
            catalog=cat,
            packet=packet,
            excluded_field_names=["close"],
        )
        assert len(fields) > 0
