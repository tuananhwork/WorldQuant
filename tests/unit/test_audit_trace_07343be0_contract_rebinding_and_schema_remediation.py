"""Unit tests for remediating logic fractures and schema inefficiencies

identified in trace 07343be0ccd3bc52684e96c350e8cb9a:
1. _bind_candidate_to_current_contract inherits active_intent_map and relaxes coverage gates.
2. [GUARD:CARTOGRAPHY_PRIMACY] preserved during rebinding.
3. resolve_active_catalog replaces static default_catalog() in node workflows.
4. Purge legacy selected_theme serialization from Cartographer prompts and schemas.
5. Migrate HypothesisInput / ResearchHypothesis to ADR-218 category taxonomy with backward compatibility.
6. Consolidate target_concepts in HypothesisFormulation and drop duplicate expressions in GeneratedAlphaBatch schema.
"""

from __future__ import annotations

from brain_research.domain.models import (
    AlphaCandidate,
    CanonicalHypothesisCard,
    FieldIntentBinding,
    FieldIntentMap,
    IntentMapStatus,
    MappingKind,
    PipelineV2Mode,
    ResearchHypothesis,
)
from brain_research.graph.nodes.common import _bind_candidate_to_current_contract
from brain_research.graph.state import GraphStateModel
from brain_research.llm_contracts.cartography.prompts import (
    build_cartography_user_prompt,
)
from brain_research.llm_contracts.cartography.schemas import CartographyInput
from brain_research.llm_contracts.generation.schemas import (
    GeneratedAlphaBatch,
    GeneratedCandidate,
)
from brain_research.llm_contracts.hypothesis.prompts import (
    build_hypothesis_user_prompt,
)
from brain_research.llm_contracts.hypothesis.schemas import (
    HypothesisFormulation,
    HypothesisInput,
)


def test_bind_candidate_inherits_active_intent_map_and_admits_relaxed_intent_coverage() -> None:
    """Verify _bind_candidate_to_current_contract admits candidate with partial intent coverage."""
    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-trace073-01",
        lineage_id="lin-trace073-01",
        statement="Firms with high cash flow to debt outperform peers under tightening credit.",
        economic_mechanism="Credit buffer resilience",
        required_intents=["operating_cash_flow", "cross_sectional_factor"],
    )
    # Map where cross_sectional_factor is covered (mapped to returns) and operating_cash_flow is unmapped
    intent_map = FieldIntentMap(
        hypothesis_id=card.hypothesis_id,
        card_hash=card.card_hash,
        required_intents=card.required_intents,
        status=IntentMapStatus.PARTIAL,
        covered_intents=["cross_sectional_factor"],
        missing_intents=["operating_cash_flow"],
        bindings=[
            FieldIntentBinding(
                intent="cross_sectional_factor",
                selected_fields=["returns"],
                mapping_kind=MappingKind.APPROVED_PROXY,
            ),
            FieldIntentBinding(
                intent="operating_cash_flow",
                selected_fields=["anl4_cfo_mean"],
                mapping_kind=MappingKind.UNSUPPORTED,
            ),
        ],
    )

    state = GraphStateModel(
        run_id="run-trace073-test",
        hypothesis_card=card,
        field_intent_map=intent_map,
        selected_prompt_fields=["returns", "close"],
        pipeline_v2_mode=PipelineV2Mode.ENFORCED,
    )

    candidate = AlphaCandidate(
        candidate_id="cand-trace073-01",
        expression="rank(returns)",
        fingerprint="fp-trace073-01",
        hypothesis_id=card.hypothesis_id,
    )

    # Calling rebinding with active_intent_map passed directly
    bound = _bind_candidate_to_current_contract(
        state, candidate, active_intent_map=intent_map
    )
    assert bound is not None, "Candidate must not be blocked when active_intent_map has partial coverage"
    assert bound.hypothesis_id == card.hypothesis_id
    assert bound.card_hash == card.card_hash

    # Calling rebinding without explicit active_intent_map should inherit state.field_intent_map
    bound_from_state = _bind_candidate_to_current_contract(state, candidate)
    assert bound_from_state is not None, "Candidate must inherit state.field_intent_map when omitted"


def test_bind_candidate_preserves_cartography_primacy_guard() -> None:
    """Verify [GUARD:CARTOGRAPHY_PRIMACY] preserves SUPPORTED status during rebinding."""
    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-trace073-02",
        lineage_id="lin-trace073-02",
        statement="Analyst revisions predict momentum spread.",
        economic_mechanism="Information diffusion",
        required_intents=["analyst_estimates", "returns"],
    )
    # Intent map initially UNSUPPORTED because of strict heuristic mapper
    intent_map = FieldIntentMap(
        hypothesis_id=card.hypothesis_id,
        card_hash=card.card_hash,
        required_intents=card.required_intents,
        status=IntentMapStatus.UNSUPPORTED,
        covered_intents=["returns"],
        missing_intents=["analyst_estimates"],
        bindings=[
            FieldIntentBinding(
                intent="returns",
                selected_fields=["returns"],
                mapping_kind=MappingKind.APPROVED_PROXY,
            ),
        ],
    )

    # Cartographer has selected multiple authoritative fields
    state = GraphStateModel(
        run_id="run-trace073-primacy",
        hypothesis_card=card,
        field_intent_map=intent_map,
        selected_prompt_fields=["anl4_cfo_mean", "returns"],
        pipeline_v2_mode=PipelineV2Mode.ENFORCED,
    )

    candidate = AlphaCandidate(
        candidate_id="cand-trace073-02",
        expression="rank(returns)",
        fingerprint="fp-trace073-02",
        hypothesis_id=card.hypothesis_id,
    )

    bound = _bind_candidate_to_current_contract(state, candidate)
    assert bound is not None, "Cartography primacy must prevent rejection during rebinding"


def test_cartographer_prompt_and_schema_purge_legacy_selected_theme() -> None:
    """Verify CartographyInput and build_cartography_user_prompt purge legacy selected_theme."""
    alloc_with_legacy = {
        "allocation_id": "alloc-01",
        "category": "Fundamental",
        "selected_theme": "Fundamental",
        "target_categories": ["Fundamental"],
        "target_datasets": ["fs_annual"],
    }

    input_payload = CartographyInput(
        hypothesis_statement="Cash flow growth predicts equity returns.",
        allocation_contract=alloc_with_legacy,
    )

    # Schema must purge selected_theme
    assert "selected_theme" not in input_payload.allocation_contract
    assert input_payload.allocation_contract["category"] == "Fundamental"

    # User prompt must not contain selected_theme
    prompt_str = build_cartography_user_prompt(input_payload)
    assert "selected_theme" not in prompt_str
    assert "Fundamental" in prompt_str


def test_hypothesis_input_and_model_adr218_category_taxonomy() -> None:
    """Verify category taxonomy migration with backward compatibility on HypothesisInput and ResearchHypothesis."""
    # 1. HypothesisInput with category only
    h_input_cat = HypothesisInput(
        target_universe="TOP3000",
        target_region="USA",
        category="Price Volume",
        category_guidance="Focus on turnover dynamics",
    )
    assert h_input_cat.category == "Price Volume"
    assert h_input_cat.active_theme == "Price Volume"
    assert h_input_cat.theme_guidance == "Focus on turnover dynamics"

    # 2. HypothesisInput with legacy active_theme only
    h_input_theme = HypothesisInput(
        target_universe="TOP3000",
        target_region="USA",
        active_theme="Analyst Estimates",
        theme_guidance="Focus on dispersion",
    )
    assert h_input_theme.category == "Analyst Estimates"
    assert h_input_theme.active_theme == "Analyst Estimates"

    # 3. Prompt builder incorporates category
    prompt_cat = build_hypothesis_user_prompt(h_input_cat)
    assert "Focus Topic / Domain of Interest: Price Volume" in prompt_cat

    # 4. ResearchHypothesis domain model synchronization
    rh = ResearchHypothesis(
        hypothesis_id="hyp-adr218-01",
        statement="Operating efficiency generates alpha.",
        category="Fundamental",
        target_concepts=["operating cash flow", "interest coverage"],
    )
    assert rh.category == "Fundamental"
    assert rh.theme == "Fundamental"
    assert rh.target_concepts == ["operating cash flow", "interest coverage"]
    assert "operating cash flow" in rh.target_data_descriptions


def test_schema_consolidation_and_generated_alpha_batch_token_optimization() -> None:
    """Verify target_concepts consolidation in HypothesisFormulation and token-optimized GeneratedAlphaBatch."""
    # 1. HypothesisFormulation consolidates target_concepts
    hf = HypothesisFormulation(
        title="Consolidated Concept Test",
        statement="Capital discipline predicts margin expansion.",
        target_concepts=["free cash flow", "capex intensity"],
    )
    assert hf.target_concepts == ["free cash flow", "capex intensity"]
    assert hf.target_data_descriptions == ["free cash flow", "capex intensity"]
    assert hf.target_atomic_concepts == ["free cash flow", "capex intensity"]

    # 2. GeneratedAlphaBatch validation schema does not duplicate expressions
    validation_schema = GeneratedAlphaBatch.model_json_schema(mode="validation")
    val_properties = validation_schema.get("properties", {})
    assert "candidates" in val_properties, "candidates array must be in validation schema"
    assert "expressions" not in val_properties, "duplicate expressions array must be excluded from validation schema"

    # 3. GeneratedAlphaBatch still provides .expressions property and model_dump serialization
    batch = GeneratedAlphaBatch(
        hypothesis="Test hypothesis",
        candidates=[
            GeneratedCandidate(expression="rank(close)", rationale="Momentum"),
            GeneratedCandidate(expression="rank(volume)", rationale="Liquidity"),
        ],
    )
    assert batch.expressions == ["rank(close)", "rank(volume)"]
    dumped = batch.model_dump()
    assert dumped["expressions"] == ["rank(close)", "rank(volume)"]

    # 4. Backward compatibility: instantiating with expressions kwarg maps to candidates
    batch_legacy = GeneratedAlphaBatch(
        hypothesis="Legacy kwarg test",
        expressions=["rank(returns)", "rank(vwap)"],
    )
    assert batch_legacy.expressions == ["rank(returns)", "rank(vwap)"]
    assert len(batch_legacy.candidates) == 2
    assert batch_legacy.candidates[0].expression == "rank(returns)"
