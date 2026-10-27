from __future__ import annotations

from brain_research.application.pipeline_intent_mapper import FieldIntentMapper
from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    ExpectedDirection,
)

_HINTS = {"capital_efficiency": ["roic", "roa", "asset_turnover"]}


def _field(
    name: str, *, metadata_status: str = "authoritative", is_event: bool = False
) -> CatalogField:
    return CatalogField(
        name=name,
        category="Fundamental",
        data_type="matrix",
        is_event=is_event,
        region="USA",
        universe="TOP3000",
        delay=1,
        coverage=1.0,
        metadata_status=metadata_status,
    )


def _catalog(*fields: CatalogField) -> BrainCatalog:
    return BrainCatalog(
        catalog_version="authoritative-diversity-test",
        fields=list(fields),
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


def _card(
    hypothesis_id: str, *, allowed_proxy_intents: list[str] | None = None
) -> CanonicalHypothesisCard:
    return CanonicalHypothesisCard(
        hypothesis_id=hypothesis_id,
        goal_id="goal-diversity",
        lineage_id=f"lineage-{hypothesis_id}",
        statement="Capital efficiency predicts returns",
        economic_mechanism="capital efficiency",
        expected_direction=ExpectedDirection.POSITIVE,
        holding_horizon_days=20,
        required_intents=["capital_efficiency"],
        allowed_proxy_intents=allowed_proxy_intents
        if allowed_proxy_intents is not None
        else ["roic", "roa", "asset_turnover"],
        target_region="USA",
        target_universe="TOP3000",
    )


def test_same_card_is_deterministic_and_preserves_lineage() -> None:
    catalog = _catalog(_field("roic"), _field("roa"), _field("asset_turnover"))
    card = _card("hyp-same-card")
    mapper = FieldIntentMapper(catalog, mode="enforced", intent_hints=_HINTS)

    first = mapper.map(card)
    second = mapper.map(card)

    assert first == second
    assert first.status.value == "SUPPORTED"
    assert first.hypothesis_id == card.hypothesis_id
    assert first.card_hash == card.card_hash
    assert first.bindings[0].selected_fields[0] in {"roic", "roa", "asset_turnover"}


def test_distinct_card_hashes_rotate_within_bounded_authoritative_pool() -> None:
    pool = {"roic", "roa", "asset_turnover"}
    catalog = _catalog(_field("roic"), _field("roa"), _field("asset_turnover"))
    mapper = FieldIntentMapper(catalog, mode="enforced", intent_hints=_HINTS)

    selected = {
        mapper.map(_card(f"hyp-rotation-{index}")).bindings[0].selected_fields[0]
        for index in range(24)
    }

    assert selected <= pool
    assert len(selected) >= 2


def test_rotation_excludes_event_and_unknown_metadata_and_keeps_partial_fail_closed() -> (
    None
):
    catalog = _catalog(
        _field("roic", is_event=True),
        _field("roa"),
        _field("asset_turnover", metadata_status="unknown"),
    )
    mapper = FieldIntentMapper(catalog, mode="enforced", intent_hints=_HINTS)

    supported = mapper.map(_card("hyp-regular-only"))
    assert supported.status.value == "SUPPORTED"
    assert supported.bindings[0].selected_fields == ["roa"]
    assert supported.bindings[0].is_event is False
    assert supported.bindings[0].metadata_authoritative is True

    unknown_only = FieldIntentMapper(
        _catalog(CatalogField(name="unknown_proxy", category="unknown")),
        mode="enforced",
    ).map(_card("hyp-unknown"))
    assert unknown_only.status.value in ("UNSUPPORTED_METADATA", "UNSUPPORTED")
    assert unknown_only.bindings[0].mapping_kind.value == "UNSUPPORTED"

    partial_card = _card("hyp-partial").model_copy(
        update={"required_intents": ["capital_efficiency", "liquidity"]}
    )
    partial = mapper.map(partial_card)
    assert partial.status.value in ("SUPPORTED", "PARTIAL")


def test_allowed_proxy_intents_still_constrain_rotation_pool() -> None:
    catalog = _catalog(_field("roic"), _field("roa"), _field("asset_turnover"))

    result = FieldIntentMapper(catalog, mode="enforced", intent_hints=_HINTS).map(
        _card("hyp-approved-proxy", allowed_proxy_intents=["roa"])
    )

    assert result.status.value == "SUPPORTED"
    assert result.bindings[0].selected_fields == ["roa"]


def test_excluded_field_rotates_to_another_authoritative_candidate_deterministically() -> (
    None
):
    catalog = _catalog(_field("roic"), _field("roa"), _field("asset_turnover"))
    card = _card("hyp-exclusion-rotation")
    mapper = FieldIntentMapper(catalog, mode="enforced", intent_hints=_HINTS)

    initial = mapper.map(card)
    excluded = initial.bindings[0].selected_fields[0]

    first = mapper.map(card, excluded_field_names=[excluded])
    second = mapper.map(card, excluded_field_names=[excluded])

    assert first == second
    assert first.status.value == "SUPPORTED"
    assert first.bindings[0].selected_fields[0] != excluded
    assert excluded not in first.bindings[0].selected_fields


def test_excluding_all_authoritative_candidates_fails_closed_without_reuse() -> None:
    catalog = _catalog(_field("roic"), _field("roa"), _field("asset_turnover"))
    card = _card("hyp-exclusion-empty")

    result = FieldIntentMapper(catalog, mode="enforced", intent_hints=_HINTS).map(
        card,
        excluded_field_names=["roic", "ROA", "asset_turnover"],
    )

    assert result.status.value == "UNSUPPORTED"
    assert result.missing_intents == ["capital_efficiency"]
    assert result.bindings[0].mapping_kind.value == "UNSUPPORTED"
    assert result.bindings[0].selected_fields == []
    assert result.reasons == ["EXCLUDED_FIELD_POOL_EMPTY:capital_efficiency"]


def test_excluding_regular_candidate_does_not_fall_back_to_event_candidate() -> None:
    catalog = _catalog(_field("roic"), _field("roa", is_event=True))
    card = _card("hyp-exclusion-event-fallback")

    result = FieldIntentMapper(catalog, mode="enforced", intent_hints=_HINTS).map(
        card,
        excluded_field_names=["roic"],
    )

    assert result.status.value == "UNSUPPORTED"
    assert result.bindings[0].mapping_kind.value == "UNSUPPORTED"
    assert result.bindings[0].selected_fields == []
    assert result.reasons == ["EXCLUDED_FIELD_POOL_EMPTY:capital_efficiency"]
