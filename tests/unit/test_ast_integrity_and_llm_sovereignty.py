# tests/unit/test_ast_integrity_and_llm_sovereignty.py
"""Comprehensive battery verifying AST integrity, formula sovereignty, and diagnostic feedback.

Core invariants enforced:
1. 100% of mathematical alpha formula decisions belong to the LLM. Zero deterministic auto-repair / auto-wrapping.
2. AST Compiler accurately handles matrix - scalar combinations without false positives.
3. Operator 'bucket' produces 'Group' output unit, allowing 'densify(bucket(...))'.
4. Tokenizer supports string range parameters and boolean arguments.
5. Static division by zero is rejected with STATIC_DIVISION_BY_ZERO.
6. Operators 'winsorize' and 'scale' enforce exact arity (1 argument) without silent stripping.
7. Unconstrained denominators are detected statically by inspector and repaired through LLM refinement feedback.
8. SubUniverseStabilizer and apply_metric_remediation contain zero hardcoded formula templates.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.ast_validator import (
    validate_densify_units,
)
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateStatus,
    RefinedAlphaCandidate,
    SyntaxRepairResponse,
)
from brain_research.domain.transformations import (
    SubUniverseStabilizer,
    apply_metric_remediation,
    find_unconstrained_denominators,
    is_denominator_stabilized,
    stabilize_unstable_denominators,
)
from brain_research.graph.nodes.expression_nodes import _static_validate
from brain_research.graph.state import GraphStateModel


@pytest.fixture
def compiler() -> ExpressionCompiler:
    return ExpressionCompiler(default_catalog())


# ==============================================================================
# SECTION 1: AST Compiler Integrity & Operator Semantics
# ==============================================================================


def test_ast_matrix_minus_scalar_allowed(compiler: ExpressionCompiler) -> None:
    """close - 10, subtract(close, 10), volume - 1000 succeed with matrix units preserved."""
    v1 = compiler.validate("close - 10")
    assert v1.valid is True, f"Failed: {v1.errors}"
    assert v1.unit == "price"

    v2 = compiler.validate("subtract(close, 10)")
    assert v2.valid is True, f"Failed: {v2.errors}"
    assert v2.unit == "price"

    v3 = compiler.validate("volume - 1000")
    assert v3.valid is True, f"Failed: {v3.errors}"
    assert v3.unit == "volume"

    v4 = compiler.validate("close + 5.5")
    assert v4.valid is True, f"Failed: {v4.errors}"
    assert v4.unit == "price"

    v5 = compiler.validate("add(5.5, close)")
    assert v5.valid is True, f"Failed: {v5.errors}"
    assert v5.unit == "price"


def test_ast_bucket_output_unit_is_group(compiler: ExpressionCompiler) -> None:
    """Operator 'bucket' yields unit 'Group'."""
    v = compiler.validate("bucket(rank(close), 5)")
    assert v.valid is True, f"Failed: {v.errors}"
    assert v.unit == "Group"


def test_ast_densify_accepts_bucket_output(compiler: ExpressionCompiler) -> None:
    """densify(bucket(rank(close), 5)) passes static unit validation."""
    expr = "densify(bucket(rank(close), 5))"
    v = compiler.validate(expr)
    assert v.valid is True, f"Failed: {v.errors}"
    assert v.unit == "Group"

    valid, err = validate_densify_units("bucket(rank(close), 5)")
    assert valid is True, f"Expected valid densify operand, got error: {err}"


def test_ast_bucket_string_and_bool_parameters(compiler: ExpressionCompiler) -> None:
    """bucket(x, \"0, 1, 0.1\") and bucket(x, 5, false, false) parse successfully."""
    v1 = compiler.validate('bucket(rank(close), "0, 1, 0.1")')
    assert v1.valid is True, f"Failed: {v1.errors}"

    v2 = compiler.validate("bucket(rank(close), 5, false, false)")
    assert v2.valid is True, f"Failed: {v2.errors}"


def test_ast_static_divide_by_zero_rejected(compiler: ExpressionCompiler) -> None:
    """divide(close, 0) and close / 0 are rejected with STATIC_DIVISION_BY_ZERO."""
    v1 = compiler.validate("divide(close, 0)")
    assert v1.valid is False
    assert any(
        "STATIC_DIVISION_BY_ZERO" in err or "division by zero" in err.lower()
        for err in v1.errors
    )

    v2 = compiler.validate("divide(close, 0.0)")
    assert v2.valid is False
    assert any(
        "STATIC_DIVISION_BY_ZERO" in err or "division by zero" in err.lower()
        for err in v2.errors
    )

    v3 = compiler.validate("close / 0")
    assert v3.valid is False
    assert any(
        "STATIC_DIVISION_BY_ZERO" in err or "division by zero" in err.lower()
        for err in v3.errors
    )


def test_ast_winsorize_and_scale_arity_enforcement(
    compiler: ExpressionCompiler,
) -> None:
    """winsorize(x, 3) and scale(x, 1) throw ARITY_MISMATCH, not silently stripped."""
    v1 = compiler.validate("winsorize(close, 3)")
    assert v1.valid is False
    assert any("ARITY_MISMATCH" in err for err in v1.errors)
    assert any("clip(x, low, high)" in err.remediation for err in v1.error_details)

    v2 = compiler.validate("scale(close, 1)")
    assert v2.valid is False
    assert any("ARITY_MISMATCH" in err for err in v2.errors)

    v3 = compiler.validate("winsorize(close)")
    assert v3.valid is True

    v4 = compiler.validate("scale(close)")
    assert v4.valid is True


def test_ast_depth_limit_is_10(compiler: ExpressionCompiler) -> None:
    """Expressions with operator depth up to 10 are valid."""
    expr_depth_9 = "rank(ts_min(abs(sign(zscore(ts_decay_linear(ts_rank(rank(close), 10), 5)))), 10))"
    v = compiler.validate(expr_depth_9)
    assert v.valid is True, f"Failed: {v.errors}"
    assert v.operator_depth <= 10
    assert v.depth <= 10


# ==============================================================================
# SECTION 2: Denominator Inspector & Passthrough Sovereignty
# ==============================================================================


def test_find_unconstrained_denominators_accuracy() -> None:
    """Inspector detects raw denominators without false negatives."""
    assert find_unconstrained_denominators("divide(close, open)") == ["open"]
    assert find_unconstrained_denominators("divide(sales, assets)") == ["assets"]
    assert len(find_unconstrained_denominators("close / (high - low)")) == 1

    # Protected denominators return empty list
    assert find_unconstrained_denominators("divide(close, add(abs(open), 0.001))") == []
    assert find_unconstrained_denominators("divide(close, max(abs(open), 1e-4))") == []
    assert find_unconstrained_denominators("divide(close, rank(volume))") == [
        "rank(volume)"
    ]
    assert find_unconstrained_denominators("divide(close, 10)") == []


def test_is_denominator_stabilized_patterns() -> None:
    """Normalization alone is not a nonzero denominator guarantee."""
    assert is_denominator_stabilized("add(abs(x), 0.001)") is True
    assert is_denominator_stabilized("max(abs(x), 1e-4)") is True
    assert is_denominator_stabilized("add(x, 0.0001)") is False
    assert is_denominator_stabilized("rank(x)") is False
    assert is_denominator_stabilized("group_rank(x, subindustry)") is False
    assert is_denominator_stabilized("ts_rank(x, 10)") is False
    assert is_denominator_stabilized("ts_zscore(x, 20)") is False
    assert is_denominator_stabilized("group_zscore(x, sector)") is False
    assert is_denominator_stabilized("10") is True
    assert is_denominator_stabilized("100.0") is True

    # Unprotected patterns
    assert is_denominator_stabilized("open") is False
    assert is_denominator_stabilized("assets") is False
    assert is_denominator_stabilized("subtract(high, low)") is False
    assert is_denominator_stabilized("0") is False
    assert is_denominator_stabilized("0.0") is False


def test_stabilize_unstable_denominators_is_passthrough() -> None:
    """stabilize_unstable_denominators preserves LLM expressions verbatim."""
    raw = "divide(sales, assets)"
    assert stabilize_unstable_denominators(raw) == raw


# ==============================================================================
# SECTION 3: SubUniverseStabilizer & Metric Remediation Zero Templates
# ==============================================================================


def test_sub_universe_stabilizer_zero_hardcoded_templates() -> None:
    """SubUniverseStabilizer fails closed without explicit candidates from LLM."""
    stabilizer = SubUniverseStabilizer(catalog=default_catalog())
    expr = "rank(close / open)"
    variants = stabilizer.generate_stabilized_variants(expr, explicit_candidates=None)
    assert variants == []

    explicit = ["group_neutralize(rank(close), subindustry)"]
    valid_variants = stabilizer.generate_stabilized_variants(
        expr, explicit_candidates=explicit
    )
    assert len(valid_variants) == 1
    assert "group_neutralize(rank(close)" in valid_variants[0]


def test_apply_metric_remediation_zero_hardcoded_templates() -> None:
    """apply_metric_remediation fails closed without explicit candidates from LLM."""
    res = apply_metric_remediation(
        "rank(close)",
        failure_reasons=["LOW_SUB_UNIVERSE_SHARPE", "CONCENTRATED_WEIGHT"],
        catalog=default_catalog(),
        explicit_candidates=None,
    )
    assert res == []


# ==============================================================================
# SECTION 4: Pipeline Node Static Validation Formula Sovereignty
# ==============================================================================


def test_static_validation_node_preserves_raw_expression() -> None:
    """Node _static_validate never mutates candidate expression."""
    raw_expr = "divide(close, open)"
    cand = AlphaCandidate(
        candidate_id="cand-raw-1",
        expression=raw_expr,
        fingerprint="fp-1",
        status=CandidateStatus.GENERATED,
    )
    state = GraphStateModel(
        run_id="run-sovereignty-test",
        candidate=cand,
        candidate_batch=[cand],
        catalog=default_catalog(),
    )

    out = _static_validate(state)

    out_cand = out["candidate"]
    cand_expr = (
        out_cand["expression"] if isinstance(out_cand, dict) else out_cand.expression
    )
    cand_status = out_cand["status"] if isinstance(out_cand, dict) else out_cand.status

    assert cand_expr == raw_expr, "Expression must remain 100% unmutated"
    assert cand_status == CandidateStatus.BLOCKED
    assert out["static_validation_failed"] is True
    assert any("UNCONSTRAINED_DIVIDE" in err for err in out["errors"])


# ==============================================================================
# SECTION 5: AlphaAgent Refinement Diagnostic Self-Repair Loop
# ==============================================================================


def test_alpha_agent_refines_unconstrained_denominator_via_diagnostics() -> None:
    """AlphaAgent prompts LLM with diagnostic hints, LLM self-repairs denominator."""
    mock_client = MagicMock()
    mock_client.current_model_name = "test-model"

    call_count = 0

    def mock_complete_json(*args: Any, **kwargs: Any) -> Any:
        nonlocal call_count
        call_count += 1
        model_cls = kwargs["response_model"]
        if call_count == 1:
            return model_cls(
                refined_candidates=[
                    RefinedAlphaCandidate(
                        expression="divide(sales, assets)",
                        rationale="Unconstrained division",
                    )
                ],
            )
        else:
            user_prompt = kwargs.get("user", "")
            assert (
                "UNCONSTRAINED" in user_prompt or "denominator" in user_prompt.lower()
            )
            if model_cls == SyntaxRepairResponse:
                return SyntaxRepairResponse(
                    expression="divide(sales, add(abs(assets), 0.001))"
                )
            return model_cls(
                refined_candidates=[
                    RefinedAlphaCandidate(
                        expression="divide(sales, add(abs(assets), 0.001))",
                        rationale="Safeguarded division",
                    )
                ],
            )

    mock_client.complete_json = mock_complete_json
    agent = AlphaAgent(client=mock_client)
    agent.compiler = ExpressionCompiler(default_catalog())

    parent_cand = AlphaCandidate(
        candidate_id="cand-parent-1",
        expression="rank(sales)",
        fingerprint="fp-parent-1",
        status=CandidateStatus.EVALUATED,
    )

    results = agent.refine_candidate_with_llm(
        candidate=parent_cand,
        rejection_reasons=["LOW_SHARPE"],
    )

    assert len(results) >= 1
    assert (
        "add(abs(assets),0.001)" in results[0].expression
        or "add(abs(assets), 0.001)" in results[0].expression
    )
    assert call_count >= 2


def test_alpha_agent_refines_arity_mismatch_via_diagnostics() -> None:
    """AlphaAgent prompts LLM with diagnostic hints, LLM self-repairs operator arity."""
    mock_client = MagicMock()
    mock_client.current_model_name = "test-model"

    call_count = 0

    def mock_complete_json(*args: Any, **kwargs: Any) -> Any:
        nonlocal call_count
        call_count += 1
        model_cls = kwargs["response_model"]
        if call_count == 1:
            return model_cls(
                refined_candidates=[
                    RefinedAlphaCandidate(
                        expression="winsorize(close, 3)",
                        rationale="Arity error",
                    )
                ],
            )
        else:
            user_prompt = kwargs.get("user", "")
            assert "ARITY" in user_prompt or "winsorize" in user_prompt
            if model_cls == SyntaxRepairResponse:
                return SyntaxRepairResponse(expression="winsorize(close)")
            return model_cls(
                refined_candidates=[
                    RefinedAlphaCandidate(
                        expression="winsorize(close)",
                        rationale="Fixed arity",
                    )
                ],
            )

    mock_client.complete_json = mock_complete_json
    agent = AlphaAgent(client=mock_client)
    agent.compiler = ExpressionCompiler(default_catalog())

    parent_cand = AlphaCandidate(
        candidate_id="cand-parent-2",
        expression="rank(close)",
        fingerprint="fp-parent-2",
        status=CandidateStatus.EVALUATED,
    )

    results = agent.refine_candidate_with_llm(
        candidate=parent_cand,
        rejection_reasons=["LOW_SHARPE"],
    )

    assert len(results) >= 1
    assert "winsorize(close)" in results[0].expression
    assert call_count >= 2
