"""Unit tests for Pure Vector-Semantic Field Retrieval (VFR) and target field descriptions."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from brain_research.adapters.vector_store import (
    _extract_field_info,
    batch_search_field_descriptions,
    search_vector_datafields,
)
from brain_research.application.context_compiler import (
    retrieve_fields_by_vector_descriptions,
)
from brain_research.application.generation.formatting import (
    _select_prompt_fields,
)
from brain_research.application.generation.models import CatalogContextUnsupportedError
from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)
from brain_research.domain.models import HypothesisFormulation
from brain_research.domain.models_research import (
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
)


@pytest.fixture
def mock_catalog() -> BrainCatalog:
    """Create a catalog with representative test fields."""
    fields = [
        CatalogField(
            name="volume",
            category="PRICE_VOLUME",
            description="Daily continuous stock trading volume",
            data_type="FLOAT",
            is_event=False,
            coverage=1.0,
        ),
        CatalogField(
            name="adv20",
            category="PRICE_VOLUME",
            description="Average daily volume in past 20 days",
            data_type="FLOAT",
            is_event=False,
            coverage=1.0,
        ),
        CatalogField(
            name="implied_volatility_mean_skew_30",
            category="OPTION",
            description="30-day option implied volatility skew",
            data_type="FLOAT",
            is_event=False,
            coverage=0.9,
        ),
        CatalogField(
            name="implied_volatility_mean_skew_1080",
            category="OPTION",
            description="1080-day 3-year option implied volatility skew",
            data_type="FLOAT",
            is_event=False,
            coverage=0.7,
        ),
        CatalogField(
            name="inventory_turnover",
            category="FUNDAMENTAL",
            description="Quarterly balance sheet inventory turnover ratio",
            data_type="FLOAT",
            is_event=False,
            coverage=0.8,
        ),
        CatalogField(
            name="news_sentiment_event_shock",
            category="NEWS",
            description="Real-time breaking news sentiment shock event",
            data_type="FLOAT",
            is_event=True,
            coverage=0.5,
        ),
        CatalogField(
            name="subindustry",
            category="CLASSIFICATION",
            description="GICS subindustry classification grouping code",
            data_type="GROUP",
            field_role="GROUP",
            is_event=False,
            coverage=1.0,
        ),
    ]
    return BrainCatalog(
        catalog_version="1.0",
        fields=fields,
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )


def test_models_support_target_field_descriptions() -> None:
    """HypothesisFormulation, ResearchPacket, and ResearchHypothesis must support target_field_descriptions."""
    form = HypothesisFormulation(
        title="Test Liquidity Alpha",
        statement="High intraday volume shock relative to adv20 predicts short-term returns.",
        target_field_descriptions=[
            "Daily stock trading volume",
            "Average daily volume in past 20 days",
            "30-day option implied volatility skew",
            "Subindustry classification grouping",
        ],
    )
    assert len(form.target_field_descriptions) == 4
    assert form.target_field_descriptions[0] == "Daily stock trading volume"

    # Alias / backward-compatibility check with target_data_descriptions
    assert (
        form.target_data_descriptions == form.target_field_descriptions
        or len(form.target_data_descriptions) > 0
    )

    claim = ResearchClaim(
        claim_id="clm-001",
        text="Volume shock anomalies persist across liquid equities.",
        source_ids=["synthetic://test"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )
    packet = ResearchPacket(
        packet_id="pkt-001",
        source_manifest=["test"],
        claims=[claim],
        hypothesis=form.statement,
        created_at=datetime.now(timezone.utc),
        target_field_descriptions=form.target_field_descriptions,
    )
    assert len(packet.target_field_descriptions) == 4

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-001",
        statement=form.statement,
        target_field_descriptions=form.target_field_descriptions,
    )
    assert len(hyp.target_field_descriptions) == 4


def test_batch_search_field_descriptions_mocked() -> None:
    """batch_search_field_descriptions returns precise unique field names per description."""
    descriptions = [
        "Daily continuous stock trading volume",
        "Average daily volume in past 20 days",
        "30-day option implied volatility skew",
        "Subindustry classification grouping",
    ]

    mock_search_results = [
        [{"name": "volume", "score": 0.82, "is_event": False}],
        [{"name": "adv20", "score": 0.79, "is_event": False}],
        [{"name": "implied_volatility_mean_skew_30", "score": 0.88, "is_event": False}],
        [{"name": "subindustry", "score": 0.75, "is_event": False}],
    ]

    with patch(
        "brain_research.adapters.vector_store.search_vector_datafields"
    ) as mock_search:
        mock_search.side_effect = mock_search_results

        res = batch_search_field_descriptions(
            descriptions, top_k=1, filter_regular=True
        )

        assert res == [
            "volume",
            "adv20",
            "implied_volatility_mean_skew_30",
            "subindustry",
        ]
        # Verify no 3-year multi-year or quarterly balance sheet fields returned
        assert not any("1080" in f for f in res)
        assert not any("inventory" in f for f in res)


def test_vector_index_payload_preserves_unknown_event_status() -> None:
    assert (
        _extract_field_info({"name": "metadata_missing", "category": "NEWS"})[
            "is_event"
        ]
        is None
    )


def test_batch_search_field_descriptions_drops_unknown_event_status() -> None:
    with (
        patch("brain_research.adapters.vector_store.get_vector_store_client"),
        patch("brain_research.adapters.vector_store.get_embedding_model"),
        patch(
            "brain_research.adapters.vector_store.search_vector_datafields",
            return_value=[
                {"name": "unknown", "is_event": None},
                {"name": "regular", "is_event": False},
            ],
        ),
    ):
        assert batch_search_field_descriptions(
            ["regular field description"], top_k=2, filter_regular=True
        ) == ["regular"]


def test_search_vector_datafields_filter_regular_excludes_events() -> None:
    """filter_regular=True ensures is_event == True points are filtered out."""
    with (
        patch(
            "brain_research.adapters.vector_store.get_vector_store_client"
        ) as mock_client_getter,
        patch(
            "brain_research.adapters.vector_store.get_embedding_model"
        ) as mock_model_getter,
        patch("brain_research.adapters.vector_store.ensure_catalog_indexed"),
    ):
        mock_client = MagicMock()
        mock_client_getter.return_value = mock_client
        mock_model = MagicMock()
        mock_model.encode.return_value.tolist.return_value = [0.1] * 384
        mock_model_getter.return_value = mock_model

        pt1 = MagicMock()
        pt1.id = 1
        pt1.score = 0.90
        pt1.payload = {"name": "volume", "is_event": False}

        pt2 = MagicMock()
        pt2.id = 2
        pt2.score = 0.95
        pt2.payload = {"name": "news_event_shock", "is_event": True}

        response = MagicMock()
        response.points = [pt1, pt2]
        mock_client.query_points.return_value = response

        results = search_vector_datafields(
            query="trading volume shock",
            top_k=10,
            filter_regular=True,
            client=mock_client,
            model=mock_model,
        )

        names = [r["name"] for r in results]
        assert "volume" in names
        assert "news_event_shock" not in names


def test_retrieve_fields_by_vector_descriptions_count_and_grouping(
    mock_catalog: BrainCatalog,
) -> None:
    """retrieve_fields_by_vector_descriptions returns 4 to 6 elite fields with grouping."""
    claim = ResearchClaim(
        claim_id="clm-002",
        text="Empirical testing of volume shocks across subindustries.",
        source_ids=["synthetic://test"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )
    packet = ResearchPacket(
        packet_id="pkt-002",
        source_manifest=["test"],
        claims=[claim],
        hypothesis="Intraday volume shock scaled by adv20.",
        created_at=datetime.now(timezone.utc),
        target_field_descriptions=[
            "Daily continuous stock trading volume",
            "Average daily volume in past 20 days",
            "30-day option implied volatility skew",
        ],
    )

    with patch(
        "brain_research.adapters.vector_store.batch_search_field_descriptions"
    ) as mock_batch_search:
        # Simulate returning 3 signal fields
        mock_batch_search.return_value = [
            "volume",
            "adv20",
            "implied_volatility_mean_skew_30",
        ]

        fields = retrieve_fields_by_vector_descriptions(mock_catalog, packet)

        # Must be in [4, 6] range
        assert 4 <= len(fields) <= 6
        assert "volume" in fields
        assert "adv20" in fields
        assert "implied_volatility_mean_skew_30" in fields
        # Must automatically include grouping field (subindustry or industry)
        assert any(f in fields for f in ("subindustry", "industry", "sector"))
        # Must not contain quota stuffed quarterly fundamental fields
        assert "inventory_turnover" not in fields


def test_select_prompt_fields_uses_vfr_compact(mock_catalog: BrainCatalog) -> None:
    """_select_prompt_fields returns 4-6 elite fields when packet has target_field_descriptions."""
    claim = ResearchClaim(
        claim_id="clm-003",
        text="Volume shock hypothesis test.",
        source_ids=["synthetic://test"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )
    packet = ResearchPacket(
        packet_id="pkt-003",
        source_manifest=["test"],
        claims=[claim],
        hypothesis="Volume shock test.",
        created_at=datetime.now(timezone.utc),
        target_field_descriptions=[
            "Daily continuous stock trading volume",
            "Average daily volume in past 20 days",
            "30-day option implied volatility skew",
            "Subindustry classification grouping",
        ],
    )

    with patch(
        "brain_research.adapters.vector_store.batch_search_field_descriptions"
    ) as mock_batch:
        mock_batch.return_value = [
            "volume",
            "adv20",
            "implied_volatility_mean_skew_30",
            "subindustry",
        ]

        selected = _select_prompt_fields(mock_catalog, packet, topic="VOLUME_LIQUIDITY")

        assert 4 <= len(selected) <= 6
        assert "volume" in selected
        assert "adv20" in selected
        assert "subindustry" in selected
        assert "inventory_turnover" not in selected


def test_real_catalog_batch_search_field_descriptions() -> None:
    """Verify live Qdrant search correctly identifies target fields without multi-year or quarterly leakage."""
    from pathlib import Path

    cat_path = Path("data/qdrant_datafield_catalog")
    if not cat_path.exists():
        pytest.skip("Local Qdrant datafield catalog not present")

    from brain_research.adapters.vector_store import get_vector_store_client

    try:
        client = get_vector_store_client(cat_path)
    except RuntimeError as lock_exc:
        if "already accessed by another instance" in str(lock_exc):
            pytest.skip(f"Qdrant lock held by active worker run: {lock_exc}")
        raise

    descriptions = [
        "Daily continuous stock trading volume",
        "Average daily volume in past 20 days",
        "30-day option implied volatility skew",
        "Subindustry classification grouping",
    ]

    res = batch_search_field_descriptions(
        descriptions, top_k=1, filter_regular=True, client=client
    )
    if not res:
        pytest.skip("Qdrant returned empty result (in-memory fallback active)")
    assert len(res) >= 3
    # Check that high-precision matches are identified
    assert any("volume" in f.lower() or "shares" in f.lower() for f in res)
    assert any("adv" in f.lower() or "volume" in f.lower() for f in res)
    # Check zero multi-year skew 1080 or balance-sheet inventory turnover leakage
    assert not any("1080" in f for f in res)
    assert not any("inventory" in f.lower() for f in res)


def test_select_prompt_fields_uses_vfr_with_target_data_descriptions(
    mock_catalog: BrainCatalog,
) -> None:
    """_select_prompt_fields activates VFR when packet only has target_data_descriptions."""
    claim = ResearchClaim(
        claim_id="clm-004",
        text="Volume shock hypothesis test with data descriptions.",
        source_ids=["synthetic://test"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )
    packet = ResearchPacket(
        packet_id="pkt-004",
        source_manifest=["test"],
        claims=[claim],
        hypothesis="Volume shock test.",
        created_at=datetime.now(timezone.utc),
        target_data_descriptions=[
            "Daily continuous stock trading volume",
            "Average daily volume in past 20 days",
            "30-day option implied volatility skew",
        ],
    )

    with patch(
        "brain_research.adapters.vector_store.batch_search_field_descriptions"
    ) as mock_batch:
        mock_batch.return_value = ["volume", "adv20", "implied_volatility_mean_skew_30"]

        selected = _select_prompt_fields(mock_catalog, packet, topic="VOLUME_LIQUIDITY")

        assert 4 <= len(selected) <= 6
        assert "volume" in selected
        assert "adv20" in selected


@pytest.mark.parametrize(
    "vfr_fields",
    [[], ["volume", "adv20", "implied_volatility_mean_skew_30"]],
    ids=["empty", "underfilled"],
)
def test_vfr_raises_unsupported_for_fewer_than_four_fields(
    mock_catalog: BrainCatalog, vfr_fields: list[str]
) -> None:
    claim = ResearchClaim(
        claim_id="clm-vfr-underfilled",
        text="Volume signal.",
        source_ids=["synthetic://test"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )
    packet = ResearchPacket(
        packet_id="pkt-vfr-underfilled",
        source_manifest=["test"],
        claims=[claim],
        hypothesis="Volume behavior",
        created_at=datetime.now(timezone.utc),
        target_data_descriptions=["Daily stock trading volume"],
    )

    with patch(
        "brain_research.application.context_compiler.retrieve_fields_by_vector_descriptions",
        return_value=vfr_fields,
    ):
        with pytest.raises(CatalogContextUnsupportedError):
            _select_prompt_fields(mock_catalog, packet)


def test_is_short_horizon_context_expansion() -> None:
    """is_short_horizon_context correctly identifies horizons up to 30 days and volatility topics."""
    from brain_research.application.context_compiler_vector import (
        is_short_horizon_context,
    )

    assert is_short_horizon_context(target_horizon_days=20) is True
    assert is_short_horizon_context(target_horizon_days=30) is True
    assert is_short_horizon_context(target_horizon_days=45) is False
    assert is_short_horizon_context(topic="VOLATILITY_RISK") is True
    assert is_short_horizon_context(topic="VOLUME_LIQUIDITY") is True


def test_simulation_semantic_errors_admits_partial_intent_coverage() -> None:
    """_simulation_semantic_errors admits candidates with partial intent coverage instead of blocking."""
    from brain_research.application.pipeline_contracts import CanonicalHypothesisCard
    from brain_research.application.pipeline_intent_mapper import FieldIntentMapper
    from brain_research.domain.alpha import default_catalog
    from brain_research.domain.models import AlphaCandidate
    from brain_research.domain.models_research import PipelineV2Mode
    from brain_research.domain.run_state import GraphStateModel
    from brain_research.graph.nodes.simulation_nodes_support import (
        _simulation_semantic_errors,
    )

    catalog = default_catalog()
    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-partial-ok",
        goal_id="goal-v2",
        lineage_id="lineage-v2",
        statement="Dispersion and liquidity predict cross-sectional returns",
        economic_mechanism="dispersion and liquidity information",
        expected_direction="positive",
        holding_horizon_days=20,
        required_intents=["volatility", "liquidity"],
        target_region="USA",
        target_universe="TOP3000",
        supporting_claim_ids=["claim-1"],
    )
    intent_map = FieldIntentMapper(catalog, mode=PipelineV2Mode.ENFORCED.value).map(
        card, regular_only=False
    )

    # Expression covers volatility (returns) but omits liquidity (adv20)
    cand_partial = AlphaCandidate(
        candidate_id="cand-partial-ok",
        expression="group_neutralize(ts_decay_linear(returns, 10), subindustry)",
        fingerprint="fp-partial-ok",
        field_intents=["volatility"],
    )
    state = GraphStateModel(
        run_id="run-partial-ok",
        iteration_id="iteration-1",
        catalog=catalog,
        hypothesis_card=card,
        field_intent_map=intent_map,
        current_hypothesis=None,
        candidate=cand_partial,
        simulation_settings={"region": "USA", "universe": "TOP3000", "delay": "1"},
    )

    errors = _simulation_semantic_errors(state)
    # Must NOT contain blocking REQUIRED_INTENT_COVERAGE error
    assert not any("EXPRESSION_GATE:REQUIRED_INTENT_COVERAGE" in err for err in errors)
    assert not any("EXPRESSION_MISSING_ALL_INTENTS" in err for err in errors)


def test_vfr_rejects_scope_event_and_unknown_fields_including_grouping_fallback(
    mock_catalog: BrainCatalog,
) -> None:
    claim = ResearchClaim(
        claim_id="clm-vfr-gates",
        text="Volume signal with scope constraints.",
        source_ids=["synthetic://test"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )
    mock_catalog.fields = [
        field.model_copy(update={"region": "EUR", "delay": 2, "universe": "TOP1000"})
        if field.name == "volume"
        else field.model_copy(update={"is_event": None})
        if field.name == "subindustry"
        else field
        for field in mock_catalog.fields
    ]
    packet = ResearchPacket(
        packet_id="pkt-vfr-gates",
        source_manifest=["test"],
        claims=[claim],
        hypothesis="Volume behavior",
        created_at=datetime.now(timezone.utc),
        target_field_descriptions=["Daily stock trading volume"],
    )

    with patch(
        "brain_research.adapters.vector_store.batch_search_field_descriptions",
        return_value=["volume", "news_sentiment_event_shock", "not_in_catalog"],
    ):
        fields = retrieve_fields_by_vector_descriptions(
            mock_catalog,
            packet,
            region="USA",
            delay=1,
            universe="TOP3000",
            excluded_field_names={"adv20"},
            regular_inputs_only=True,
        )

    assert "volume" not in fields
    assert "news_sentiment_event_shock" not in fields
    assert "not_in_catalog" not in fields
    assert "subindustry" not in fields
    assert "adv20" not in fields


def test_vfr_rejects_stale_lineage_before_search(mock_catalog: BrainCatalog) -> None:
    claim = ResearchClaim(
        claim_id="clm-vfr-stale",
        text="Volume signal.",
        source_ids=["synthetic://test"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )
    packet = ResearchPacket(
        packet_id="pkt-vfr-stale",
        source_manifest=["test"],
        claims=[claim],
        hypothesis="Volume behavior",
        created_at=datetime.now(timezone.utc),
        target_field_descriptions=["Daily stock trading volume"],
        lineage_id="lineage-old",
        context_snapshot_hash="o" * 64,
    )

    with patch(
        "brain_research.adapters.vector_store.batch_search_field_descriptions"
    ) as mock_search:
        with pytest.raises(ValueError, match="stale hypothesis lineage context"):
            retrieve_fields_by_vector_descriptions(
                mock_catalog,
                packet,
                expected_lineage_id="lineage-current",
                expected_context_snapshot_hash="snapshot-current",
            )

    mock_search.assert_not_called()


def test_vfr_rejects_stale_context_snapshot_before_search(
    mock_catalog: BrainCatalog,
) -> None:
    claim = ResearchClaim(
        claim_id="clm-vfr-stale-snapshot",
        text="Volume signal.",
        source_ids=["synthetic://test"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )
    packet = ResearchPacket(
        packet_id="pkt-vfr-stale-snapshot",
        source_manifest=["test"],
        claims=[claim],
        hypothesis="Volume behavior",
        created_at=datetime.now(timezone.utc),
        target_field_descriptions=["Daily stock trading volume"],
        lineage_id="lineage-current",
        context_snapshot_hash="a" * 64,
    )

    with patch(
        "brain_research.adapters.vector_store.batch_search_field_descriptions"
    ) as mock_search:
        with pytest.raises(ValueError, match="stale hypothesis context snapshot"):
            retrieve_fields_by_vector_descriptions(
                mock_catalog,
                packet,
                expected_lineage_id="lineage-current",
                expected_context_snapshot_hash="b" * 64,
            )

    mock_search.assert_not_called()


def test_vfr_honors_minimum_coverage_gate(mock_catalog: BrainCatalog) -> None:
    claim = ResearchClaim(
        claim_id="clm-vfr-coverage",
        text="Volume signal.",
        source_ids=["synthetic://test"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )
    mock_catalog.fields = [
        field.model_copy(update={"coverage": 0.2}) if field.name == "volume" else field
        for field in mock_catalog.fields
    ]
    packet = ResearchPacket(
        packet_id="pkt-vfr-coverage",
        source_manifest=["test"],
        claims=[claim],
        hypothesis="Volume behavior",
        created_at=datetime.now(timezone.utc),
        target_field_descriptions=["Daily stock trading volume"],
    )
    with patch(
        "brain_research.adapters.vector_store.batch_search_field_descriptions",
        return_value=["volume"],
    ):
        with pytest.raises(CatalogContextUnsupportedError):
            _select_prompt_fields(
                mock_catalog, packet, min_coverage=0.9, regular_inputs_only=True
            )


def test_vfr_rejects_unknown_coverage_when_minimum_is_required(
    mock_catalog: BrainCatalog,
) -> None:
    claim = ResearchClaim(
        claim_id="clm-vfr-unknown-coverage",
        text="Volume signal.",
        source_ids=["synthetic://test"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )
    mock_catalog.fields = [
        field.model_copy(update={"coverage": None}) if field.name == "volume" else field
        for field in mock_catalog.fields
    ]
    packet = ResearchPacket(
        packet_id="pkt-vfr-unknown-coverage",
        source_manifest=["test"],
        claims=[claim],
        hypothesis="Volume behavior",
        created_at=datetime.now(timezone.utc),
        target_field_descriptions=["Daily stock trading volume"],
    )
    with patch(
        "brain_research.adapters.vector_store.batch_search_field_descriptions",
        return_value=["volume"],
    ):
        with pytest.raises(CatalogContextUnsupportedError):
            _select_prompt_fields(
                mock_catalog, packet, min_coverage=0.9, regular_inputs_only=True
            )


def test_select_prompt_fields_forwards_vfr_context_gates(
    mock_catalog: BrainCatalog,
) -> None:
    claim = ResearchClaim(
        claim_id="clm-vfr-forwarding",
        text="Volume signal.",
        source_ids=["synthetic://test"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )
    packet = ResearchPacket(
        packet_id="pkt-vfr-forwarding",
        source_manifest=["test"],
        claims=[claim],
        hypothesis="Volume behavior",
        created_at=datetime.now(timezone.utc),
        target_data_descriptions=["Daily stock trading volume"],
    )
    with patch(
        "brain_research.application.context_compiler.retrieve_fields_by_vector_descriptions",
        return_value=[],
    ) as retrieve:
        with pytest.raises(CatalogContextUnsupportedError):
            _select_prompt_fields(
                mock_catalog,
                packet,
                region="USA",
                delay=1,
                universe="TOP3000",
                excluded_field_names={"volume"},
                expected_lineage_id="lineage-expected",
                expected_context_snapshot_hash="c" * 64,
                regular_inputs_only=True,
            )

    retrieve.assert_called_once_with(
        catalog=mock_catalog,
        packet=packet,
        topic=None,
        region="USA",
        delay=1,
        universe="TOP3000",
        min_coverage=None,
        excluded_field_names=["volume"],
        expected_lineage_id="lineage-expected",
        expected_context_snapshot_hash="c" * 64,
        regular_inputs_only=True,
    )


def test_filtered_vector_search_fallback_fails_closed_on_unknown_events() -> None:
    with (
        patch(
            "brain_research.adapters.vector_store.get_vector_store_client"
        ) as client_getter,
        patch(
            "brain_research.adapters.vector_store.get_embedding_model"
        ) as model_getter,
        patch("brain_research.adapters.vector_store.ensure_catalog_indexed"),
    ):
        client = MagicMock()
        client_getter.return_value = client
        fallback_response = MagicMock()
        fallback_response.points = [
            MagicMock(id=1, score=0.9, payload={"name": "regular", "is_event": False}),
            MagicMock(id=2, score=0.8, payload={"name": "event", "is_event": True}),
            MagicMock(id=3, score=0.7, payload={"name": "unknown"}),
        ]
        client.query_points.side_effect = [
            RuntimeError("filter unsupported"),
            fallback_response,
        ]
        model = MagicMock()
        model.encode.return_value.tolist.return_value = [0.1] * 384
        model_getter.return_value = model

        results = search_vector_datafields(
            "daily regular signal", filter_regular=True, client=client, model=model
        )

    assert [item["name"] for item in results] == ["regular"]
    assert client.query_points.call_count == 2
