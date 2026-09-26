"""Unit tests for 'densify' operator contract, AST unit validation, and prompt guidance."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from brain_research.application.ast_validator import (
    validate_ast_expression,
    validate_densify_units,
)
from brain_research.application.generation import AlphaGenerator
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.config import Settings
from brain_research.domain.alpha import (
    CatalogField,
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.catalog_data import (
    BRAIN_OPERATORS_CATALOG,
)
from brain_research.domain.models import ResearchClaim, ResearchPacket
from brain_research.domain.unit_validation import (
    expression_validation_errors,
)


def _get_compiler_with_custom_fields(*fields: CatalogField) -> ExpressionCompiler:
    catalog = default_catalog()
    catalog.fields.extend(fields)
    return ExpressionCompiler(catalog)


def _sample_packet(packet_id: str, hypothesis: str) -> ResearchPacket:
    return ResearchPacket(
        packet_id=packet_id,
        source_manifest=["source-hash-1"],
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Multi-archetype alpha diversification",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis=hypothesis,
        formula_patterns=[],
        created_at=datetime.now(timezone.utc),
    )


def test_densify_catalog_definition_is_accurate() -> None:
    """Task 1: Verify catalog definition for 'densify' operator."""
    ops = [op for op in BRAIN_OPERATORS_CATALOG if op["name"] == "densify"]
    assert len(ops) == 1, "densify operator must exist in BRAIN_OPERATORS_CATALOG"
    densify_op = ops[0]

    assert densify_op["name"] == "densify"
    assert densify_op["category"] in {"Group", "Grouping"}
    assert densify_op["min_args"] == 1
    assert densify_op["max_args"] == 1
    assert densify_op["signature"] == "densify(group)"
    assert "Group units" in densify_op["description"]
    assert densify_op["example"] == "densify(subindustry)"


def test_densify_with_group_fields_passes_validation() -> None:
    """Verify densify(subindustry), densify(sector), etc. pass AST static validation."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    for group_field in [
        "subindustry",
        "sector",
        "industry",
        "exchange",
        "market",
        "country",
    ]:
        expr = f"densify({group_field})"
        val = compiler.validate(expr)
        assert val.valid is True, (
            f"Expected {expr} to pass validation, got errors: {val.errors}"
        )
        assert len(val.error_details) == 0

        # Also verify unit validation facade
        errors = expression_validation_errors(expr, catalog)
        assert errors == []


def test_densify_with_pe_fails_ast_validation() -> None:
    """Verify densify(pe) fails AST static validation with SEMANTIC_DENSIFY_UNIT_MISMATCH."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    val = compiler.validate("densify(pe)")
    assert val.valid is False
    assert len(val.error_details) > 0
    detail = val.error_details[0]
    assert detail.rule_code == "SEMANTIC_DENSIFY_UNIT_MISMATCH"
    assert detail.operator == "densify"
    assert detail.field == "pe"
    assert (
        "Group unit" in detail.message or "group classification field" in detail.message
    )
    assert "continuous" in detail.message or "matrix" in detail.message


def test_densify_with_fn_accrued_liab_q_fails_ast_validation() -> None:
    """Verify densify(fn_accrued_liab_q) fails AST static validation with SEMANTIC_DENSIFY_UNIT_MISMATCH."""
    compiler = _get_compiler_with_custom_fields(
        CatalogField(
            name="fn_accrued_liab_q",
            category="Fundamental",
            data_type="matrix",
            description="Accrued liabilities quarterly fundamental field",
        )
    )

    val = compiler.validate("densify(fn_accrued_liab_q)")
    assert val.valid is False
    assert len(val.error_details) > 0
    detail = val.error_details[0]
    assert detail.rule_code == "SEMANTIC_DENSIFY_UNIT_MISMATCH"
    assert detail.operator == "densify"
    assert detail.field == "fn_accrued_liab_q"


def test_densify_with_continuous_price_volume_fields_fails() -> None:
    """Verify continuous fields like close, volume, returns fail when passed to densify."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    for field in ["close", "volume", "returns", "open", "high", "low", "vwap"]:
        val = compiler.validate(f"densify({field})")
        assert val.valid is False, f"densify({field}) should fail AST validation"
        assert val.error_details[0].rule_code == "SEMANTIC_DENSIFY_UNIT_MISMATCH"


def test_alternative_backfill_operators_pass_validation() -> None:
    """Verify ts_backfill(pe, 250) and group_backfill pass validation."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    val1 = compiler.validate("ts_backfill(pe, 250)")
    assert val1.valid is True

    val2 = compiler.validate("group_backfill(sales, subindustry, 5)")
    assert val2.valid is True


def test_generation_prompt_guidance_contains_densify_and_backfill_rules() -> None:
    """Task 3: Verify LLM system prompt in generation.py clarifies densify vs backfill."""
    catalog = default_catalog()
    client = OpenAICompatibleClient(Settings())
    generator = AlphaGenerator(client=client, catalog=catalog, max_candidates=3)
    packet = _sample_packet(
        "pkt-test-01", "Testing densify prompt guidance in AlphaGenerator"
    )

    captured_prompts: dict[str, str] = {}

    def mock_complete_json(*args: Any, **kwargs: Any) -> Any:
        captured_prompts["system"] = str(kwargs.get("system", ""))
        captured_prompts["user"] = str(kwargs.get("user", ""))
        model_cls: type = kwargs.get("response_model")  # type: ignore[assignment]
        return model_cls(hypothesis="Testing densify", expressions=["rank(close)"])

    client.complete_json = mock_complete_json  # type: ignore[assignment]
    generator.generate(packet)

    system_prompt = captured_prompts.get("system", "")

    assert "densify" in system_prompt
    assert "Group units" in system_prompt or "group classification" in system_prompt
    assert "ts_backfill" in system_prompt
    assert "group_backfill" in system_prompt


def test_ast_validator_module_interface() -> None:
    """Task 4: Verify ast_validator module functions."""
    catalog = default_catalog()

    valid_res = validate_ast_expression("densify(subindustry)", catalog)
    assert valid_res.valid is True

    invalid_res = validate_ast_expression("densify(pe)", catalog)
    assert invalid_res.valid is False
    assert any(
        err.rule_code == "SEMANTIC_DENSIFY_UNIT_MISMATCH"
        for err in invalid_res.error_details
    )

    # validate_densify_units direct helper check
    is_valid, err_msg = validate_densify_units("subindustry", catalog)
    assert is_valid is True
    assert err_msg is None

    is_valid_pe, err_msg_pe = validate_densify_units("pe", catalog)
    assert is_valid_pe is False
    assert err_msg_pe is not None
    assert "SEMANTIC_DENSIFY_UNIT_MISMATCH" in err_msg_pe
