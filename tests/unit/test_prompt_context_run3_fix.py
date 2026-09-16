"""Unit tests for Run 3 prompt context refactoring and motif field subsetting fix."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.application.generation import AlphaGenerator
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    FieldIntentBinding,
    FieldIntentMap,
    IntentMapStatus,
    MappingKind,
    ResearchClaim,
    ResearchPacket,
)


def _make_packet(hypothesis: str = "Operating cash flow accrual anomaly") -> ResearchPacket:
    return ResearchPacket(
        packet_id="pkt-run3-test",
        source_manifest=["src-manifest-1"],
        claims=[
            ResearchClaim(
                claim_id="claim-run3-1",
                text="Capital efficiency factors provide quality return signal.",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis=hypothesis,
        mechanism="Capital efficiency ratio interaction.",
        created_at=datetime.now(timezone.utc),
    )


def test_field_subset_selection_directive_in_system_prompt() -> None:
    """Ensure _build_system_prompt includes the Field Subset Selection Directive."""
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.current_model_name = "mock-model"
    generator = AlphaGenerator(client=mock_client, catalog=catalog, max_candidates=4)

    packet = _make_packet("Test hypothesis for Field Subset Selection Directive")

    sys_prompt = generator._build_system_prompt(packet=packet, prompt_fields=["sales", "ebitda", "assets"])

    expected_directive = (
        "Field Subset Selection: When multiple candidate fields are available, "
        "construct each candidate expression using a focused, economically complementary "
        "subset of 2 to 3 fields rather than combining all available fields into a single "
        "multi-term expression. Compact 2 to 3 field interactions maximize signal-to-noise ratio and backtest Sharpe."
    )

    assert expected_directive in sys_prompt


def test_motif_generator_limits_fields_to_max_three() -> None:
    """Ensure motif generator limits required_intent_fields to at most 3 fields when > 3 fields provided."""
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.current_model_name = "mock-model"
    generator = AlphaGenerator(client=mock_client, catalog=catalog, max_candidates=4)

    packet = _make_packet("Test hypothesis for motif generator truncation")

    # 7 catalog-supported fields plus subindustry so group_field is resolved
    catalog_fields = [
        "sales",
        "ebitda",
        "assets",
        "equity",
        "operating_income",
        "working_capital",
        "net_income",
        "subindustry",
    ]
    intent_bindings = [
        FieldIntentBinding(
            intent=f"intent_{f}",
            selected_fields=[f],
            mapping_kind=MappingKind.DIRECT,
        )
        for f in catalog_fields
    ]

    intent_map = FieldIntentMap(
        hypothesis_id="hyp-motif-test",
        card_hash="hash-run3-test",
        status=IntentMapStatus.SUPPORTED,
        bindings=intent_bindings,
    )

    # Empty expressions returned by client to force reliance on the inserted fallback motif
    mock_client.complete_json.return_value = MagicMock(
        hypothesis="h",
        expressions=[],
    )

    result = generator.generate(packet=packet, field_intent_map=intent_map)

    # The fallback motif should be among valid candidates
    assert len(result.candidates) > 0
    motif = result.candidates[0].expression

    # Check that group_rank is applied to at most 3 fields in the motif
    group_rank_count = motif.count("group_rank(")
    assert group_rank_count <= 3, f"Motif generator created {group_rank_count} fields, expected <= 3: {motif}"
