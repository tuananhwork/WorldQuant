"""Unit tests for Generation Polarity, Concept Mapping, and Guard Invariants (ADR-202).

Tests adhere strictly to TESTING_RULES.md:
- Black-box testing via GenerationRequest and AlphaGenerator.generate()
- Compile-time contract checking on AlphaGenerationInput and FieldSpecification
- Semantic invariants testing over fragile string matching
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.application.generation.generator import AlphaGenerator
from brain_research.application.generation.models import (
    GenerationRequest,
    GenerationResult,
)
from brain_research.application.hypothesis_planning import (
    EvidenceDossier,
    EvidenceDossierClaim,
    normalize_hypothesis_formulation,
    normalize_hypothesis_universe,
)
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import HypothesisFormulation
from brain_research.domain.models_research import (
    EvidenceQuality,
    ExpectedDirection,
    ResearchClaim,
    ResearchPacket,
)
from brain_research.llm_contracts.cartography.schemas import (
    DataCartographyConceptMapping,
    DataCartographyContract,
    FieldSpecification,
)
from brain_research.llm_contracts.generation.prompts import build_generation_user_prompt
from brain_research.llm_contracts.generation.schemas import (
    AlphaGenerationInput,
    GeneratedAlphaBatch,
    GeneratedCandidate,
)


def _sample_packet(
    hypothesis: str = "High gross margins with low SG&A relative to sales yield excess returns",
    direction: ExpectedDirection = ExpectedDirection.POSITIVE,
) -> ResearchPacket:
    return ResearchPacket(
        packet_id="pkt-polarity-test",
        source_manifest=["src-manifest-1"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                text="Operating efficiency predicts forward cross-sectional returns",
                source_ids=["src1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis=hypothesis,
        mechanism="Firms reducing overhead relative to gross profits display persistent outperformance",
        expected_direction=direction,
        created_at=datetime.now(timezone.utc),
    )


def test_alpha_generation_input_contract_and_prompt_builder():
    """Verify AlphaGenerationInput schema and JSON serialization invariants."""
    gen_input = AlphaGenerationInput(
        hypothesis_statement="Short selling high borrow cost equities yields alpha",
        hypothesis_id="hyp-123",
        expected_direction="NEGATIVE",
        candidate_fields=["fee_rate", "loan_utilization"],
        concept_mappings={
            "borrow_pressure": ["fee_rate"],
            "utilization": ["loan_utilization"],
        },
        field_specifications={
            "fee_rate": FieldSpecification(
                name="fee_rate",
                cadence="DAILY",
                unit="RATIO",
                is_sparse=True,
                coverage=0.45,
            )
        },
        target_universe="TOP3000",
        target_region="USA",
        market_delay=1,
    )

    prompt = build_generation_user_prompt(gen_input)
    assert "Expected Direction = NEGATIVE" in prompt
    assert "LOWER algebraic scores" in prompt

    # Prompt must contain parseable JSON payload adhering to schema
    json_start = prompt.find("{")
    json_end = prompt.rfind("}") + 1
    raw_json = prompt[json_start:json_end]
    parsed = json.loads(raw_json)

    assert parsed["hypothesis"]["expected_direction"] == "NEGATIVE"
    assert (
        "borrow_pressure"
        in parsed["available_catalog_context"]["concept_to_field_mapping"]
    )
    assert (
        parsed["available_catalog_context"]["field_specifications"]["fee_rate"][
            "is_sparse"
        ]
        is True
    )


def test_generator_polarity_directive_negative_and_neutral():
    """Verify AlphaGenerator injects proper trade polarity directives based on expected_direction."""
    mock_client = MagicMock()
    mock_client.complete_json.return_value = GeneratedAlphaBatch(
        hypothesis="Negative momentum test",
        expressions=["-rank(fee_rate)"],
        candidates=[GeneratedCandidate(expression="-rank(fee_rate)")],
    )

    generator = AlphaGenerator(client=mock_client, catalog=default_catalog())

    # 1. Negative Direction
    req_neg = GenerationRequest(
        packet=_sample_packet(direction=ExpectedDirection.NEGATIVE),
        mode="exploration",
        expected_direction="NEGATIVE",
        region="USA",
        universe="TOP3000",
    )
    res_neg = generator.generate(req_neg)
    assert isinstance(res_neg, GenerationResult)
    assert mock_client.complete_json.called

    call_args = mock_client.complete_json.call_args
    prompt_text = call_args.kwargs.get("user") or str(call_args)
    assert "TRADE POLARITY DIRECTIVE [GUARD:TRADE_POLARITY]:" in prompt_text
    assert "NEGATIVE (Short / Inverse Return Target)" in prompt_text

    # 2. Neutral Direction
    req_neu = GenerationRequest(
        packet=_sample_packet(direction=ExpectedDirection.NULL),
        mode="exploration",
        expected_direction="NEUTRAL",
        region="USA",
        universe="TOP3000",
    )
    generator.generate(req_neu)
    call_args_neu = mock_client.complete_json.call_args
    prompt_text_neu = call_args_neu.kwargs.get("user") or str(call_args_neu)
    assert "NEUTRAL (Dispersion / Relative Dislocation Target)" in prompt_text_neu


def test_generator_concept_mappings_injection():
    """Verify DataCartographyContract concept mappings are preserved and injected into generator prompt."""
    cartography = DataCartographyContract(
        cartography_status="COMPLETED",
        reasoning_summary="Mapped sales growth against operating overhead",
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="operating_overhead",
                selected_fields=["sga_expense"],
                rationale="Selling, general and admin expense",
            ),
            DataCartographyConceptMapping(
                concept_name="profitability_scale",
                selected_fields=["gross_profit", "sales"],
                rationale="Scale denominators",
            ),
        ],
        final_selected_fields=["sga_expense", "gross_profit", "sales"],
    )

    mock_client = MagicMock()
    mock_client.complete_json.return_value = GeneratedAlphaBatch(
        hypothesis="Efficiency ratio test",
        expressions=["rank(gross_profit / sga_expense)"],
        candidates=[GeneratedCandidate(expression="rank(gross_profit / sga_expense)")],
    )

    generator = AlphaGenerator(client=mock_client, catalog=default_catalog())
    req = GenerationRequest(
        packet=_sample_packet(),
        cartography=cartography,
        mode="exploration",
        region="USA",
        universe="TOP3000",
    )
    generator.generate(req)

    call_args = mock_client.complete_json.call_args
    prompt_text = call_args.kwargs.get("user") or str(call_args)
    assert (
        "CONCEPT-TO-DATAFIELD INTERACTION MAP [GUARD:CONCEPT_MAPPINGS]:" in prompt_text
    )
    assert "Concept 'operating_overhead': sga_expense" in prompt_text
    assert "Concept 'profitability_scale': gross_profit, sales" in prompt_text


def test_generator_sparsity_and_concentration_guard():
    """Verify [GUARD:CONCENTRATION] is triggered when multiple sparse fields are present."""
    cartography = DataCartographyContract(
        cartography_status="COMPLETED",
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="sparse_sentiment",
                selected_fields=["sparse_sentiment_field"],
            ),
            DataCartographyConceptMapping(
                concept_name="sparse_analyst",
                selected_fields=["sparse_analyst_field"],
            ),
        ],
        final_selected_fields=["sparse_sentiment_field", "sparse_analyst_field"],
        field_specifications={
            "sparse_sentiment_field": FieldSpecification(
                name="sparse_sentiment_field",
                coverage=0.40,
                is_sparse=True,
            ),
            "sparse_analyst_field": FieldSpecification(
                name="sparse_analyst_field",
                coverage=0.55,
                is_sparse=True,
            ),
        },
    )

    mock_client = MagicMock()
    mock_client.complete_json.return_value = GeneratedAlphaBatch(
        hypothesis="Sparse interaction test",
        expressions=["rank(sparse_sentiment_field) + rank(sparse_analyst_field)"],
        candidates=[
            GeneratedCandidate(
                expression="rank(sparse_sentiment_field) + rank(sparse_analyst_field)"
            )
        ],
    )

    generator = AlphaGenerator(client=mock_client, catalog=default_catalog())
    req = GenerationRequest(
        packet=_sample_packet(),
        cartography=cartography,
        selected_prompt_fields=["sparse_sentiment_field", "sparse_analyst_field"],
        mode="exploration",
        region="USA",
        universe="TOP3000",
    )
    generator.generate(req)

    call_args = mock_client.complete_json.call_args
    prompt_text = call_args.kwargs.get("user") or str(call_args)
    assert "[GUARD:CONCENTRATION]" in prompt_text
    assert "sparse_sentiment_field" in prompt_text
    assert "sparse_analyst_field" in prompt_text


def test_universe_parity_guard_normalization():
    """Verify [GUARD:UNIVERSE_PARITY] sanitizes conflicting universe tokens in hypothesis statements."""
    statement_conflicted = (
        "In the TOP200 US equity universe, operating leverage predicts outperformance."
    )
    normalized = normalize_hypothesis_universe(statement_conflicted, "TOP3000")
    assert "TOP3000" in normalized
    assert "TOP200" not in normalized

    # Full formulation normalization
    dossier = EvidenceDossier(
        dossier_id="dossier-test",
        evidence_quality=EvidenceQuality.AUTHORITATIVE,
        source_manifest=["source-1"],
        claims=[
            EvidenceDossierClaim(
                claim_id="claim-1",
                source_id="source-1",
                source_tier="academic",
                as_of=datetime.now(timezone.utc),
                evidence="Fundamental operating leverage drives alpha.",
            )
        ],
        data_intents=["operating_leverage"],
    )

    formulation = HypothesisFormulation(
        title="Operating Leverage Signal",
        statement=statement_conflicted,
        rationale="Firms with high operating leverage benefit disproportionately from margin expansion.",
        expected_direction="positive",
        holding_horizon_days=20,
        supporting_claim_ids=["claim-1"],
        assumptions=["Focus exclusively on TOP200 liquid universe"],
    )

    normalized_formulation = normalize_hypothesis_formulation(
        formulation, dossier, target_universe="TOP3000"
    )

    assert "TOP3000" in normalized_formulation.statement
    assert "TOP200" not in normalized_formulation.statement
    assert all("TOP200" not in a for a in normalized_formulation.assumptions)
    assert any("TOP3000" in a for a in normalized_formulation.assumptions)
