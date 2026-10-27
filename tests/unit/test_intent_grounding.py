"""LLM-owned intent grounding: retrieval shortlist, validation and mapper integration."""

from __future__ import annotations

from typing import Any

from brain_research.application.intent_grounding import (
    IntentGroundingService,
    shortlist_fields,
)
from brain_research.application.pipeline_intent_mapper import FieldIntentMapper
from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    ExpectedDirection,
    MappingKind,
)
from brain_research.llm_contracts.intent_grounding import (
    IntentGrounding,
    IntentGroundingInput,
    IntentGroundingOutput,
)


def _field(name: str, category: str = "Fundamental", **kw: Any) -> CatalogField:
    return CatalogField(
        name=name,
        category=category,
        data_type="matrix",
        description=kw.pop("description", ""),
        region="USA",
        universe="TOP3000",
        delay=1,
        coverage=kw.pop("coverage", 1.0),
        metadata_status=kw.pop("metadata_status", "authoritative"),
        **kw,
    )


def _catalog() -> BrainCatalog:
    return BrainCatalog(
        catalog_version="grounding-test",
        fields=[
            _field("operating_income", description="Operating income of the firm"),
            _field("ebitda_margin", description="Margin before interest", coverage=0.9),
            _field("event_field", is_event=True, description="operating event"),
            _field("close", category="Price Volume", description="Closing price"),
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


class _FakeClient:
    def __init__(self, output: IntentGroundingOutput | Exception) -> None:
        self.output = output
        self.calls: list[IntentGroundingInput] = []

    def complete_json(self, **kwargs: Any) -> Any:
        self.calls.append(IntentGroundingInput.model_validate_json(kwargs["user"]))
        if isinstance(self.output, Exception):
            raise self.output
        return self.output


def test_shortlist_uses_metadata_overlap_and_only_regular_fields() -> None:
    names = [f.name for f in shortlist_fields(_catalog(), "operating_profitability")]

    assert names[0] == "operating_income"
    assert "event_field" not in names
    assert "close" in names  # padded from another category


def test_service_keeps_only_shortlisted_fields_chosen_by_the_llm() -> None:
    client = _FakeClient(
        IntentGroundingOutput(
            groundings=[
                IntentGrounding(
                    intent="operating_profitability",
                    selected_fields=[
                        "operating_income",
                        "not_in_catalog",
                        "ebitda_margin",
                    ],
                )
            ]
        )
    )

    hints = IntentGroundingService(client).ground(  # type: ignore[arg-type]
        _catalog(), ["operating_profitability"]
    )

    assert hints == {"operating_profitability": ["operating_income", "ebitda_margin"]}


def test_service_does_not_reask_known_intents_and_fails_closed() -> None:
    known = {"operating_profitability": ["operating_income"]}
    quiet = _FakeClient(IntentGroundingOutput())
    assert (
        IntentGroundingService(quiet).ground(  # type: ignore[arg-type]
            _catalog(), ["operating_profitability"], known=known
        )
        == known
    )
    assert quiet.calls == []

    failing = _FakeClient(RuntimeError("provider down"))
    assert (
        IntentGroundingService(failing).ground(  # type: ignore[arg-type]
            _catalog(), ["liquidity"], known=known
        )
        == known
    )
    assert IntentGroundingService(None).ground(_catalog(), ["liquidity"]) == {}


def test_mapper_resolves_abstract_intent_only_through_llm_hints() -> None:
    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-grounded",
        goal_id="goal-grounded",
        lineage_id="lineage-grounded",
        statement="Operating profitability predicts returns",
        economic_mechanism="profitability",
        expected_direction=ExpectedDirection.POSITIVE,
        holding_horizon_days=20,
        required_intents=["capital_productivity"],
        target_region="USA",
        target_universe="TOP3000",
    )

    ungrounded = FieldIntentMapper(_catalog(), mode="enforced").map(card)
    grounded = FieldIntentMapper(
        _catalog(),
        mode="enforced",
        intent_hints={"capital_productivity": ["operating_income"]},
    ).map(card)

    assert ungrounded.status.value != "SUPPORTED"
    assert grounded.status.value == "SUPPORTED"
    assert grounded.bindings[0].selected_fields == ["operating_income"]
    assert grounded.bindings[0].mapping_kind is MappingKind.APPROVED_PROXY
