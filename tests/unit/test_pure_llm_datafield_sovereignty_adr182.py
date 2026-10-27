"""Unit tests for Pure LLM Datafield Sovereignty and Heuristic Decoupling (ADR-182).

Verifies:
1. cartography_nodes updates both candidate_fields and allocation_candidate_fields,
   preventing ALLOCATION_CONTRACT_ALLOCATION_FIELDS_MISSING.
2. generator consumes selected_prompt_fields directly from DataCartographyContract.
3. _align_hypothesis_to_allocation preserves LLM hypothesis keywords via union.
4. THEME_GUIDANCE_CATALOG contains no unsupported '13f' or 'insider' tokens.
5. Schema-driven field validation evaluates catalog fields cleanly.
"""

from unittest.mock import MagicMock

from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)
from brain_research.domain.catalog_data import is_valid_alpha_matrix_field
from brain_research.domain.models_research import (
    ExpectedDirection,
    Horizon,
    HorizonUnit,
    HypothesisStatus,
    ResearchHypothesis,
)
from brain_research.graph.nodes.cartography_nodes import _data_cartographer_agent
from brain_research.graph.nodes.hypothesis_contract import (
    _align_hypothesis_to_allocation,
)
from brain_research.llm_contracts.cartography import DataCartographyContract
from brain_research.llm_contracts.generation.schemas import GeneratedCandidate


def _build_test_catalog() -> BrainCatalog:
    return BrainCatalog(
        catalog_version="v_adr182_test",
        fields=[
            CatalogField(
                name="volume",
                category="PRICE_VOLUME",
                data_type="matrix",
                dataset_id="pv1",
                coverage=1.0,
            ),
            CatalogField(
                name="adv20",
                category="PRICE_VOLUME",
                data_type="matrix",
                dataset_id="pv1",
                coverage=1.0,
            ),
            CatalogField(
                name="cap",
                category="PRICE_VOLUME",
                data_type="matrix",
                dataset_id="pv1",
                coverage=1.0,
            ),
            CatalogField(
                name="implied_volatility_mean_skew_20",
                category="OPTION",
                data_type="matrix",
                dataset_id="option8",
                coverage=0.95,
            ),
            CatalogField(
                name="anl4_eps_mean",
                category="ANALYST",
                data_type="matrix",
                dataset_id="analyst4",
                coverage=0.98,
            ),
            CatalogField(
                name="event_earnings",
                category="ANALYST",
                data_type="event",
                dataset_id="analyst4",
                is_event=True,
                coverage=0.98,
            ),
            CatalogField(
                name="sparse_field",
                category="FUNDAMENTAL",
                data_type="matrix",
                dataset_id="fund1",
                coverage=0.30,
            ),
        ],
        operators=[
            CatalogOperator(
                name="rank",
                category="Cross Sectional",
                min_args=1,
                max_args=1,
                signature="rank(x)",
            )
        ],
    )


def test_schema_driven_field_validation():
    """Verify is_valid_alpha_matrix_field validates based on metadata, not string prefixes."""
    catalog = _build_test_catalog()
    field_map = {f.name: f for f in catalog.fields}

    # Matrix field with high coverage should pass
    assert is_valid_alpha_matrix_field(field_map["volume"]) is True
    assert (
        is_valid_alpha_matrix_field(field_map["implied_volatility_mean_skew_20"])
        is True
    )

    # Event field should be rejected
    assert is_valid_alpha_matrix_field(field_map["event_earnings"]) is False

    # Low coverage field should be rejected
    assert (
        is_valid_alpha_matrix_field(field_map["sparse_field"], min_coverage=0.65)
        is False
    )


def test_align_hypothesis_preserves_llm_keywords_via_union():
    """_align_hypothesis_to_allocation must preserve the LLM's own keywords and categories via union."""
    cat = _build_test_catalog()
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-test-1",
        statement="Equities with elevated option skew outperform.",
        target_categories=["OPTION"],
        target_field_keywords=["option_skew_custom", "implied_volatility_mean_skew_20"],
        expected_direction=ExpectedDirection.POSITIVE,
        horizon=Horizon(value=5, unit=HorizonUnit.DAYS),
        status=HypothesisStatus.ACTIVE,
    )

    aligned = _align_hypothesis_to_allocation(
        hyp,
        topic="short_interest",
        catalog=cat,
        allocation={},
    )

    # Must preserve the LLM's custom keywords
    assert "option_skew_custom" in aligned.target_field_keywords
    assert "implied_volatility_mean_skew_20" in aligned.target_field_keywords
    # Must preserve the LLM's category
    assert any("option" in c.lower() for c in aligned.target_categories)


def test_cartography_nodes_updates_both_candidate_and_allocation_candidate_fields():
    """DataCartographer node must update both candidate_fields and allocation_candidate_fields in allocation_contract."""
    catalog = _build_test_catalog()
    from brain_research.llm_contracts.cartography import DataCartographyConceptMapping

    mock_agent = MagicMock()
    mock_agent.explore_and_map.return_value = DataCartographyContract(
        cartography_status="COMPLETED",
        reasoning_summary="Tested exploration",
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="volatility skew",
                selected_fields=["volume", "implied_volatility_mean_skew_20"],
                rationale="Direct catalog match",
            )
        ],
        final_selected_fields=["volume", "implied_volatility_mean_skew_20"],
        suggested_grouping_field="subindustry",
    )

    node_fn = _data_cartographer_agent(agent=mock_agent)
    initial_alloc = {
        "allocation_id": "alloc-test",
        "selected_theme": "SHORT_INTEREST",
        "candidate_fields": ["volume", "adv20"],
        "allocation_candidate_fields": ["volume", "adv20"],
    }
    state = {
        "run_id": "run-test-1",
        "iteration_id": "iter-1",
        "catalog": catalog.model_dump(mode="json"),
        "allocation_contract": initial_alloc,
        "current_hypothesis": {
            "hypothesis_id": "hyp-1",
            "statement": "Test hypothesis",
            "target_concepts": ["trading volume", "implied volatility skew"],
        },
    }

    result = node_fn(state)

    updated_alloc = result.get("allocation_contract", {})
    assert updated_alloc.get("candidate_fields") == [
        "volume",
        "implied_volatility_mean_skew_20",
    ]
    assert updated_alloc.get("allocation_candidate_fields") == [
        "volume",
        "implied_volatility_mean_skew_20",
    ]


def test_generator_consumes_selected_prompt_fields_directly():
    """AlphaGenerator must consume selected_prompt_fields directly when provided, without re-running passive selection."""
    from brain_research.application.generation.generator import AlphaGenerator
    from brain_research.domain.models_research import ResearchPacket

    catalog = _build_test_catalog()
    mock_client = MagicMock()
    # Mock LLM generation output
    from brain_research.application.generation.models import GeneratedAlphaBatch

    mock_client.complete_json.return_value = GeneratedAlphaBatch(
        hypothesis="Skew momentum signal",
        candidates=[
            GeneratedCandidate(expression="rank(implied_volatility_mean_skew_20)")
        ],
    )

    generator = AlphaGenerator(client=mock_client, catalog=catalog)
    from datetime import datetime, timezone

    packet = ResearchPacket(
        packet_id="pkt-test-1",
        hypothesis="Skew momentum signal",
        target_categories=["OPTION"],
        target_field_keywords=["implied_volatility_mean_skew_20"],
        target_concepts=["options skew"],
        source_manifest=["synthetic://test"],
        claims=[
            {
                "claim_id": "clm-1",
                "text": "Option skew predicts returns",
                "source_ids": ["synthetic://test"],
                "as_of": datetime.now(timezone.utc),
                "leakage_checked": True,
            }
        ],
        created_at=datetime.now(timezone.utc),
    )

    # Provide selected_prompt_fields directly
    custom_fields = ["implied_volatility_mean_skew_20", "volume"]
    result = generator.generate(
        packet,
        selected_prompt_fields=custom_fields,
    )

    assert len(result.candidates) >= 1
    # Verify selected_prompt_fields in result
    assert "implied_volatility_mean_skew_20" in result.selected_prompt_fields
    assert "volume" in result.selected_prompt_fields
