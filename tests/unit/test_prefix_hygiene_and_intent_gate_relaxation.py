"""Unit tests for Prefix Operator Hygiene in Prompts and Intent Validation Gate Relaxation."""

from __future__ import annotations

from brain_research.application.generation.feedback import lint_prompt_compliance
from brain_research.application.pipeline_feasibility import ExpressionFeasibilityGate
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    FieldIntentBinding,
    FieldIntentMap,
    IntentMapStatus,
    MappingKind,
)
from brain_research.llm_contracts.generation.prompts import GENERATION_SYSTEM_PROMPT
from brain_research.llm_contracts.refinement.prompts import (
    REFINEMENT_SYSTEM_PROMPT,
    SYNTAX_REPAIR_SYSTEM_PROMPT,
)


def test_prompts_enforce_prefix_operator_hygiene_without_lint_violations() -> None:
    """Verify that generation, refinement, and syntax repair prompts require prefix operators

    (subtract, divide, add) and prohibit raw infix mathematical operators with parentheses.
    """
    # 1. Generation prompt
    assert "prefix" in GENERATION_SYSTEM_PROMPT.lower()
    assert "subtract" in GENERATION_SYSTEM_PROMPT.lower()
    assert "divide" in GENERATION_SYSTEM_PROMPT.lower()
    assert "add" in GENERATION_SYSTEM_PROMPT.lower()
    assert "infix" in GENERATION_SYSTEM_PROMPT.lower()
    assert lint_prompt_compliance(GENERATION_SYSTEM_PROMPT) == []

    # 2. Refinement prompt
    assert "prefix" in REFINEMENT_SYSTEM_PROMPT.lower()
    assert "subtract" in REFINEMENT_SYSTEM_PROMPT.lower()
    assert "divide" in REFINEMENT_SYSTEM_PROMPT.lower()
    assert "add" in REFINEMENT_SYSTEM_PROMPT.lower()
    assert "infix" in REFINEMENT_SYSTEM_PROMPT.lower()
    assert lint_prompt_compliance(REFINEMENT_SYSTEM_PROMPT) == []

    # 3. Syntax repair prompt
    assert "prefix" in SYNTAX_REPAIR_SYSTEM_PROMPT.lower()
    assert "subtract" in SYNTAX_REPAIR_SYSTEM_PROMPT.lower()
    assert "divide" in SYNTAX_REPAIR_SYSTEM_PROMPT.lower()
    assert "add" in SYNTAX_REPAIR_SYSTEM_PROMPT.lower()
    assert "infix" in SYNTAX_REPAIR_SYSTEM_PROMPT.lower()
    assert lint_prompt_compliance(SYNTAX_REPAIR_SYSTEM_PROMPT) == []


def test_intent_validation_gate_relaxes_when_majority_unsupported() -> None:
    """Verify REQUIRED_INTENT_COVERAGE gate is relaxed when majority of intents are UNSUPPORTED,

    preventing a single isolated supported intent from blocking valid catalog formulas.
    """
    catalog = default_catalog()
    gate = ExpressionFeasibilityGate(catalog, mode="enforced")

    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-test-lean-01",
        lineage_id="lin-test-lean-01",
        statement="Firms with high inventory turnover and operating cash flow outperform peers.",
        economic_mechanism="Operating efficiency drives relative performance.",
        required_intents=[
            "operating_cash_flow",
            "cash_flow",
            "cross_sectional_factor",
            "liquidity",
        ],
    )

    # 3 out of 4 intents are UNSUPPORTED in catalog mapping; only cross_sectional_factor is mapped to 'returns'
    intent_map = FieldIntentMap(
        hypothesis_id=card.hypothesis_id,
        card_hash=card.card_hash,
        required_intents=card.required_intents,
        status=IntentMapStatus.PARTIAL,
        covered_intents=["cross_sectional_factor"],
        missing_intents=["operating_cash_flow", "cash_flow", "liquidity"],
        bindings=[
            FieldIntentBinding(
                intent="operating_cash_flow",
                selected_fields=["anl4_cfo_mean"],
                mapping_kind=MappingKind.UNSUPPORTED,
            ),
            FieldIntentBinding(
                intent="cash_flow",
                selected_fields=["anl4_cfo_mean"],
                mapping_kind=MappingKind.UNSUPPORTED,
            ),
            FieldIntentBinding(
                intent="cross_sectional_factor",
                selected_fields=["returns"],
                mapping_kind=MappingKind.APPROVED_PROXY,
            ),
            FieldIntentBinding(
                intent="liquidity",
                selected_fields=["adv20"],
                mapping_kind=MappingKind.UNSUPPORTED,
            ),
        ],
    )

    # Expression uses valid catalog fundamental fields (inventory, cashflow_op)
    # but does NOT use 'returns' or market fields (the only supported proxy intent)
    expr = (
        "ts_decay_linear("
        "group_neutralize("
        "subtract(group_rank(inventory, subindustry), group_rank(ts_backfill(cashflow_op, 252), subindustry)), "
        "subindustry"
        "), "
        "21"
        ")"
    )

    result = gate.check(card, expr, field_intent_map=intent_map)

    # The gate must relax and pass admission rather than blocking with EXPRESSION_MISSING_ALL_INTENTS
    assert result.passed is True
    assert result.blocking_gate is None
    assert "EXPRESSION_MISSING_ALL_INTENTS" not in result.reasons
    assert any("RELAXED_UNSUPPORTED_MAJORITY" in r for r in result.reasons)


def test_intent_validation_gate_enforces_when_majority_supported() -> None:
    """Verify REQUIRED_INTENT_COVERAGE gate still strictly enforces when majority of intents are supported."""
    catalog = default_catalog()
    gate = ExpressionFeasibilityGate(catalog, mode="enforced")

    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-test-strict-01",
        lineage_id="lin-test-strict-01",
        statement="Testing strict intent enforcement.",
        economic_mechanism="Price volume dynamics drive alpha.",
        required_intents=["volume_liquidity", "momentum", "market_cap"],
    )

    # All 3 intents are supported in the catalog
    intent_map = FieldIntentMap(
        hypothesis_id=card.hypothesis_id,
        card_hash=card.card_hash,
        required_intents=card.required_intents,
        status=IntentMapStatus.SUPPORTED,
        covered_intents=["volume_liquidity", "momentum", "market_cap"],
        missing_intents=[],
        bindings=[
            FieldIntentBinding(
                intent="volume_liquidity",
                selected_fields=["volume"],
                mapping_kind=MappingKind.DIRECT,
            ),
            FieldIntentBinding(
                intent="momentum",
                selected_fields=["returns"],
                mapping_kind=MappingKind.APPROVED_PROXY,
            ),
            FieldIntentBinding(
                intent="market_cap",
                selected_fields=["cap"],
                mapping_kind=MappingKind.DIRECT,
            ),
        ],
    )

    # Expression uses completely unrelated fields (pb), missing all required intents
    expr = "group_neutralize(rank(pb), subindustry)"

    result = gate.check(card, expr, field_intent_map=intent_map)

    # Must be blocked strictly
    assert result.passed is False
    assert result.blocking_gate == "REQUIRED_INTENT_COVERAGE"
    assert "EXPRESSION_MISSING_ALL_INTENTS" in result.reasons
