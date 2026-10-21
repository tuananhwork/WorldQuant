"""Unit tests for ADR-152: Context Purification, Anti-Magic Weights, and Parsimonious Alpha Primitives.

Verifies:
1. _select_prompt_fields filters out multi-year/irrelevant fields (*1080*, *720*, *360*) when topic is VOLUME_LIQUIDITY.
2. StrictAstPreflightValidator rejects arbitrary magic weights (e.g. multiply(0.7, ...) + multiply(0.3, ...)).
3. StrictAstPreflightValidator rejects nested piecewise if_else on returns.
4. AlphaModeler and generation prompt directives strictly prohibit magic weights and piecewise step-function formulas.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from brain_research.agents.alpha.modeler import AlphaModeler
from brain_research.application.ast_validator import StrictAstPreflightValidator
from brain_research.application.generation.formatting import _select_prompt_fields
from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator
from brain_research.domain.models import ResearchClaim, ResearchPacket, utc_now


@pytest.fixture
def sample_catalog() -> BrainCatalog:
    return BrainCatalog(
        catalog_version="test-cat-152",
        fields=[
            CatalogField(
                name="volume",
                category="PRICE_VOLUME",
                data_type="matrix",
                coverage=0.99,
                metadata_status="authoritative",
            ),
            CatalogField(
                name="vwap",
                category="PRICE_VOLUME",
                data_type="matrix",
                coverage=0.99,
                metadata_status="authoritative",
            ),
            CatalogField(
                name="returns",
                category="PRICE_VOLUME",
                data_type="matrix",
                coverage=0.99,
                metadata_status="authoritative",
            ),
            CatalogField(
                name="adv20",
                category="PRICE_VOLUME",
                data_type="matrix",
                coverage=0.99,
                metadata_status="authoritative",
            ),
            CatalogField(
                name="option_breakeven_1080",
                category="OPTION",
                data_type="matrix",
                coverage=0.50,
                metadata_status="authoritative",
            ),
            CatalogField(
                name="forward_price_90",
                category="OPTION",
                data_type="matrix",
                coverage=0.50,
                metadata_status="authoritative",
            ),
            CatalogField(
                name="anl4_fs_detail_estimates_advanced_af_nd_totassets_low",
                category="ANALYST",
                data_type="matrix",
                coverage=0.50,
                metadata_status="authoritative",
            ),
            CatalogField(
                name="subindustry",
                category="GROUP",
                data_type="group",
                coverage=1.0,
                metadata_status="authoritative",
            ),
        ],
        operators=[
            CatalogOperator(
                name="rank",
                min_args=1,
                max_args=1,
                category="Cross Sectional",
                signature="rank(x)",
                metadata_status="authoritative",
            ),
            CatalogOperator(
                name="add",
                min_args=2,
                max_args=2,
                category="Arithmetic",
                signature="add(x,y)",
                metadata_status="authoritative",
            ),
            CatalogOperator(
                name="subtract",
                min_args=2,
                max_args=2,
                category="Arithmetic",
                signature="subtract(x,y)",
                metadata_status="authoritative",
            ),
            CatalogOperator(
                name="multiply",
                min_args=2,
                max_args=2,
                category="Arithmetic",
                signature="multiply(x,y)",
                metadata_status="authoritative",
            ),
            CatalogOperator(
                name="divide",
                min_args=2,
                max_args=2,
                category="Arithmetic",
                signature="divide(x,y)",
                metadata_status="authoritative",
            ),
            CatalogOperator(
                name="if_else",
                min_args=3,
                max_args=3,
                category="Logical",
                signature="if_else(c,t,f)",
                metadata_status="authoritative",
            ),
            CatalogOperator(
                name="greater",
                min_args=2,
                max_args=2,
                category="Logical",
                signature="greater(x,y)",
                metadata_status="authoritative",
            ),
            CatalogOperator(
                name="less",
                min_args=2,
                max_args=2,
                category="Logical",
                signature="less(x,y)",
                metadata_status="authoritative",
            ),
            CatalogOperator(
                name="group_neutralize",
                min_args=2,
                max_args=2,
                category="Group",
                signature="group_neutralize(x,y)",
                metadata_status="authoritative",
            ),
            CatalogOperator(
                name="ts_decay_linear",
                min_args=2,
                max_args=2,
                category="Time Series",
                signature="ts_decay_linear(x,d)",
                metadata_status="authoritative",
            ),
        ],
    )


def test_thematic_horizon_filtering_excludes_multi_year_fields_for_volume_liquidity(
    sample_catalog: BrainCatalog,
) -> None:
    """When topic is VOLUME_LIQUIDITY, multi-year and balance sheet fields must be strictly excluded from prompt."""
    packet = ResearchPacket(
        packet_id="pkt-152",
        title="Volume Liquidity Elasticity",
        hypothesis="High volume price elasticity predicts returns",
        source_manifest=["arxiv:2301.0001"],
        claims=[
            ResearchClaim(
                claim_id="c-1",
                text="Volume elasticity claim",
                source_ids=["arxiv:2301.0001"],
                source_tier="academic",
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        created_at=utc_now(),
        target_categories=["PRICE_VOLUME"],
    )

    selected = _select_prompt_fields(
        sample_catalog,
        packet=packet,
        topic="VOLUME_LIQUIDITY",
        max_fields=10,
    )

    selected_names = [f.lower() for f in selected]
    # Core liquidity fields must be included
    assert "volume" in selected_names
    # 3-year option fields must be excluded
    assert "option_breakeven_1080" not in selected_names


def test_ast_validator_rejects_nested_if_else_on_returns(
    sample_catalog: BrainCatalog,
) -> None:
    """AST validator must reject formulas containing excessive piecewise if_else conditioning on returns."""
    validator = StrictAstPreflightValidator(sample_catalog)

    # Discontinuous 4-clause piecewise expression like candidate c38c79cf
    bad_expr = (
        "add("
        "divide(if_else(greater(returns, 0), returns, 0), add(abs(volume), 1)), "
        "divide(if_else(less(returns, 0), returns, 0), add(abs(volume), 1))"
        ")"
    )

    is_valid, errors = validator.validate_expression(bad_expr)
    assert not is_valid
    assert any("PIECEWISE" in err or "IF_ELSE" in err for err in errors)


def test_ast_validator_rejects_arbitrary_magic_weights(
    sample_catalog: BrainCatalog,
) -> None:
    """AST validator must reject formulas using arbitrary magic constant multipliers like multiply(0.7, X)."""
    validator = StrictAstPreflightValidator(sample_catalog)

    # Magic weight 0.7 and 0.3 multiplying factor components
    bad_expr = "add(multiply(0.7, rank(volume)), multiply(0.3, rank(vwap)))"

    is_valid, errors = validator.validate_expression(bad_expr)
    assert not is_valid
    assert any("MAGIC_WEIGHT" in err or "ARBITRARY_CONSTANT" in err for err in errors)


def test_modeler_prompt_bans_magic_weights_and_piecewise_if_else(
    sample_catalog: BrainCatalog,
) -> None:
    """AlphaModeler system prompt must explicitly ban arbitrary magic weights and piecewise step functions."""
    mock_client = MagicMock()
    modeler = AlphaModeler(client=mock_client, catalog=sample_catalog)

    sys_prompt = modeler._build_system_prompt()
    assert "MAGIC" in sys_prompt.upper() or "WEIGHT" in sys_prompt.upper()
    assert (
        "PIECEWISE" in sys_prompt.upper()
        or "STEP-FUNCTION" in sys_prompt.upper()
        or "IF_ELSE" in sys_prompt.upper()
    )
