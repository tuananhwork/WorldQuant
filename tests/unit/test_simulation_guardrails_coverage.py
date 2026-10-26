"""Unit tests for Simulation Guardrails and Pre-Simulation Field Coverage Gate.

Tests check_field_coverage and lint_safe_division under Hướng B.
"""

from __future__ import annotations

import ast

import pytest

from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)
from brain_research.domain.ast_evaluator import (
    FieldNode,
    Node,
    auto_shield_division_expression,
    check_field_coverage,
    lint_safe_division,
    parse_ast,
)
from brain_research.domain.models import CoverageGateAction


@pytest.fixture
def mock_catalog() -> BrainCatalog:
    """Fixture providing a mock BrainCatalog with known coverage metadata."""
    fields = [
        CatalogField(
            name="sales",
            category="FUNDAMENTAL",
            coverage=0.80,
            date_coverage=0.90,
            data_type="matrix",
        ),
        CatalogField(
            name="equity",
            category="FUNDAMENTAL",
            coverage=0.75,
            date_coverage=0.85,
            data_type="matrix",
        ),
        CatalogField(
            name="sparse_debt",
            category="FUNDAMENTAL_DETAILED",
            coverage=0.20,
            date_coverage=0.30,
            data_type="matrix",
        ),
        CatalogField(
            name="earnings_announcement",
            category="EVENT",
            coverage=0.15,
            date_coverage=0.25,
            is_event=True,
            data_type="event",
        ),
        CatalogField(
            name="subindustry",
            category="CLASSIFICATION",
            data_type="group",
            coverage=None,
        ),
        CatalogField(
            name="unknown_coverage_field",
            category="ALTERNATIVE",
            coverage=None,
            data_type="matrix",
        ),
    ]
    operators = [
        CatalogOperator(name="divide", min_args=2, max_args=2),
        CatalogOperator(name="add", min_args=2, max_args=2),
        CatalogOperator(name="abs", min_args=1, max_args=1),
        CatalogOperator(name="ts_rank", min_args=2, max_args=2),
        CatalogOperator(name="if_else", min_args=3, max_args=3),
    ]
    return BrainCatalog(
        catalog_version="test-catalog-v1",
        fields=fields,
        operators=operators,
    )


def test_check_field_coverage_sparse_field_blocked(mock_catalog: BrainCatalog) -> None:
    """Test check_field_coverage with sparse field (0.20 < 0.35) -> BLOCK."""
    # Test via Node
    node = Node(name="sparse_debt", node_type="field")
    result = check_field_coverage(node, mock_catalog, min_coverage=0.35)

    assert result.passed is False
    assert result.action == CoverageGateAction.BLOCK
    assert result.min_coverage == 0.35
    assert len(result.violating_fields) == 1
    assert result.violating_fields[0]["field_name"] == "sparse_debt"
    assert result.violating_fields[0]["coverage"] == 0.20
    assert "sparse_debt" in result.message


def test_check_field_coverage_sparse_field_via_parsed_ast(
    mock_catalog: BrainCatalog,
) -> None:
    """Test check_field_coverage with an expression containing sparse field -> BLOCK."""
    ast_tree = parse_ast("ts_rank(sparse_debt, 10)")
    result = check_field_coverage(ast_tree, mock_catalog, min_coverage=0.35)

    assert result.passed is False
    assert result.action == CoverageGateAction.BLOCK
    assert len(result.violating_fields) == 1
    assert result.violating_fields[0]["field_name"] == "sparse_debt"


def test_check_field_coverage_dense_field_allowed(mock_catalog: BrainCatalog) -> None:
    """Test check_field_coverage with dense field (0.80 >= 0.35) -> ALLOW."""
    # Test via Node
    node = Node(name="sales", node_type="field")
    result = check_field_coverage(node, mock_catalog, min_coverage=0.35)

    assert result.passed is True
    assert result.action == CoverageGateAction.ALLOW
    assert result.min_coverage == 0.35
    assert len(result.violating_fields) == 0


def test_check_field_coverage_dense_field_via_parsed_ast(
    mock_catalog: BrainCatalog,
) -> None:
    """Test check_field_coverage with dense expression -> ALLOW."""
    ast_tree = parse_ast("ts_rank(sales, 10)")
    result = check_field_coverage(ast_tree, mock_catalog, min_coverage=0.35)

    assert result.passed is True
    assert result.action == CoverageGateAction.ALLOW
    assert len(result.violating_fields) == 0


def test_check_field_coverage_event_field_exempt(mock_catalog: BrainCatalog) -> None:
    """Test check_field_coverage with sparse event field (0.15 < 0.35, is_event=True) -> ALLOW."""
    node = FieldNode(name="earnings_announcement")
    result = check_field_coverage(node, mock_catalog, min_coverage=0.35)

    assert result.passed is True
    assert result.action == CoverageGateAction.ALLOW
    assert len(result.violating_fields) == 0


def test_check_field_coverage_mixed_fields(mock_catalog: BrainCatalog) -> None:
    """Test expression with both dense and sparse fields -> BLOCK due to sparse field."""
    ast_tree = parse_ast("divide(sales, sparse_debt)")
    result = check_field_coverage(ast_tree, mock_catalog, min_coverage=0.35)

    assert result.passed is False
    assert result.action == CoverageGateAction.BLOCK
    assert len(result.violating_fields) == 1
    assert result.violating_fields[0]["field_name"] == "sparse_debt"


def test_check_field_coverage_unknown_coverage_permissive(
    mock_catalog: BrainCatalog,
) -> None:
    """Test field with coverage=None is permitted under permissive policy."""
    node = FieldNode(name="unknown_coverage_field")
    result = check_field_coverage(node, mock_catalog, min_coverage=0.35)

    assert result.passed is True
    assert result.action == CoverageGateAction.ALLOW


def test_check_field_coverage_accepts_python_ast(mock_catalog: BrainCatalog) -> None:
    """Test check_field_coverage directly accepts Python stdlib ast.AST object."""
    py_tree = ast.parse("ts_rank(sales, 10)", mode="eval")
    result = check_field_coverage(py_tree, mock_catalog, min_coverage=0.35)

    assert result.passed is True
    assert result.action == CoverageGateAction.ALLOW


def test_lint_safe_division_unprotected() -> None:
    """Test lint_safe_division with 'divide(sales, equity)' -> is_safe=False, warnings and shielded."""
    expr = "divide(sales, equity)"
    result = lint_safe_division(expr)

    assert result.is_safe is False
    assert result.unprotected_div_count == 1
    assert len(result.warnings) > 0
    assert "equity" in result.warnings[0]
    assert result.shielded_expression == "divide(sales, add(abs(equity), 0.001))"


def test_lint_safe_division_protected_add_abs() -> None:
    """Test lint_safe_division with 'divide(sales, add(abs(equity), 0.001))' -> is_safe=True."""
    expr = "divide(sales, add(abs(equity), 0.001))"
    result = lint_safe_division(expr)

    assert result.is_safe is True
    assert result.unprotected_div_count == 0
    assert len(result.warnings) == 0


def test_lint_safe_division_protected_add_linear() -> None:
    """Test lint_safe_division with 'divide(sales, add(equity, 0.001))' -> is_safe=True."""
    expr = "divide(sales, add(equity, 0.001))"
    result = lint_safe_division(expr)

    assert result.is_safe is True
    assert result.unprotected_div_count == 0
    assert len(result.warnings) == 0


def test_lint_safe_division_constant_denominator() -> None:
    """Test division by a positive constant -> is_safe=True."""
    result1 = lint_safe_division("divide(sales, 10.0)")
    assert result1.is_safe is True

    result2 = lint_safe_division("sales / 100")
    assert result2.is_safe is True


def test_lint_safe_division_if_else_protected() -> None:
    """Test division wrapped inside if_else guard -> is_safe=True."""
    expr = "if_else(equity == 0, 0, divide(sales, equity))"
    result = lint_safe_division(expr)

    assert result.is_safe is True
    assert result.unprotected_div_count == 0


def test_lint_safe_division_infix_slash_unprotected() -> None:
    """Test infix 'sales / equity' -> is_safe=False and shielded."""
    expr = "sales / equity"
    result = lint_safe_division(expr)

    assert result.is_safe is False
    assert result.unprotected_div_count == 1
    assert len(result.warnings) > 0
    assert result.shielded_expression == "divide(sales, add(abs(equity), 0.001))"


def test_auto_shield_division_expression() -> None:
    """Test auto_shield_division_expression helper."""
    shielded = auto_shield_division_expression("divide(sales, equity)")
    assert shielded == "divide(sales, add(abs(equity), 0.001))"

    already_safe = "divide(sales, add(abs(equity), 0.001))"
    assert auto_shield_division_expression(already_safe) == already_safe
