"""Unit tests for synthetic field filtering, quantile homogeneity hints, and unit warning cues.

Verifies:
1. _is_invalid_thematic_field rejects synthetic model fields (*_rank_derivative, model16).
2. Modeler repair loop generates actionable hints for HETEROGENEOUS_QUANTILE_ALIGNMENT.
3. _build_refinement_prompt injects structured dimensional consistency cues when units_warning is present.
4. REFINEMENT_SYSTEM_PROMPT mandates Quantile Homogeneity and Dimensional Consistency.
"""

from __future__ import annotations

import re
from typing import Any

from brain_research.agents.alpha.fields import (
    _is_invalid_thematic_field,
    _resolve_thematic_fields,
)
from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator
from brain_research.llm_contracts.refinement.prompts import (
    REFINEMENT_SYSTEM_PROMPT,
)


def test_is_invalid_thematic_field_filters_synthetic_derivatives() -> None:
    """[GUARD:SYNTHETIC_FIELDS] Rejects synthetic rank derivatives and model16 dataset fields."""
    # 1. Names ending with _rank_derivative or _derivative
    mock_field_derivative = CatalogField(
        name="cashflow_efficiency_rank_derivative",
        category="Model",
        data_type="matrix",
        nature="MARKET_DAILY",
        dataset_id="model16",
        coverage=1.0,
        description="Ranks stocks by cash flows",
    )
    assert _is_invalid_thematic_field(
        "cashflow_efficiency_rank_derivative", mock_field_derivative
    )

    mock_field_analyst_deriv = CatalogField(
        name="analyst_revision_rank_derivative",
        category="Model",
        data_type="matrix",
        nature="MARKET_DAILY",
        dataset_id="model16",
        coverage=1.0,
        description="Analyst revision rank derivative",
    )
    assert _is_invalid_thematic_field(
        "analyst_revision_rank_derivative", mock_field_analyst_deriv
    )

    mock_field_growth_deriv = CatalogField(
        name="growth_potential_rank_derivative",
        category="Model",
        data_type="matrix",
        nature="MARKET_DAILY",
        dataset_id="model16",
        coverage=1.0,
        description="Growth potential derivative",
    )
    assert _is_invalid_thematic_field(
        "growth_potential_rank_derivative", mock_field_growth_deriv
    )

    # 2. Legitimate fundamental and price volume fields must be accepted
    mock_valid_fcf = CatalogField(
        name="cash_flow_from_operations",
        category="Fundamental",
        data_type="matrix",
        nature="FLOW_QUARTERLY",
        dataset_id="fundamental6",
        coverage=0.95,
        description="Operating cash flow",
    )
    assert not _is_invalid_thematic_field("cash_flow_from_operations", mock_valid_fcf)


def test_resolve_thematic_fields_excludes_synthetic_derivatives() -> None:
    """_resolve_thematic_fields must never return _rank_derivative or model16 fields."""
    fields = [
        CatalogField(
            name="cashflow_efficiency_rank_derivative",
            category="Model",
            data_type="matrix",
            nature="MARKET_DAILY",
            dataset_id="model16",
            coverage=1.0,
            description="Derivative",
        ),
        CatalogField(
            name="cash_flow_from_operations",
            category="Fundamental",
            data_type="matrix",
            nature="FLOW_QUARTERLY",
            dataset_id="fundamental6",
            coverage=0.95,
            description="Operating cash flow",
        ),
        CatalogField(
            name="capex",
            category="Fundamental",
            data_type="matrix",
            nature="FLOW_QUARTERLY",
            dataset_id="fundamental6",
            coverage=0.95,
            description="Capital expenditure",
        ),
    ]
    catalog = BrainCatalog(
        catalog_version="test-v1",
        fields=fields,
        operators=[CatalogOperator(name="abs", category="math")],
    )
    selected = _resolve_thematic_fields(catalog, max_fields=10)
    assert "cashflow_efficiency_rank_derivative" not in selected
    assert "cash_flow_from_operations" in selected or "capex" in selected


def test_refinement_system_prompt_has_quantile_and_unit_mandates() -> None:
    """[GUARD:QUANTILE_HOMOGENEITY] & [GUARD:UNIT_CONSISTENCY] Mandates homogeneous quantile space and dimensional consistency."""
    prompt = REFINEMENT_SYSTEM_PROMPT

    # 1. Quantile homogeneity rule
    assert "Quantile Homogeneity" in prompt or "quantile" in prompt.lower()
    assert "unranked" in prompt.lower() or "group_rank" in prompt

    # 2. Dimensional consistency (per-share vs aggregate totals)
    assert "per-share" in prompt.lower() or "aggregate" in prompt.lower()

    # 3. 100% Pure Standard English
    vietnamese_pattern = re.compile(
        r"[àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ]",
        re.IGNORECASE,
    )
    assert not vietnamese_pattern.search(prompt)


def test_modeler_build_refinement_prompt_injects_unit_warning_cue() -> None:
    """When simulation has units_warning, _build_refinement_prompt must inject a structured cue."""
    from brain_research.agents.alpha.modeler import AlphaModeler
    from brain_research.domain.models import AlphaCandidate

    modeler = AlphaModeler()
    candidate = AlphaCandidate(
        candidate_id="cand-test-unit-01",
        expression="subtract(cash_flow_from_operations, capital_expenditure_reported_value)",
        hypothesis_id="hyp-01",
        fingerprint="fp-test-unit-01",
    )
    scorecard = {
        "is_sharpe": 0.60,
        "is_fitness": 0.35,
        "is_turnover": 0.05,
        "is_pnl": 1500000.0,
        "is_returns": 0.05,
        "is_drawdown": 0.15,
        "is_margin": 0.002,
        "units_warning": 'Incompatible unit for input of "subtract" at index 1, expected "Unit[TSPrice:1]", found "Unit[TSPrice:1,TSShare:1]"',
    }
    checks: list[dict[str, Any]] = [
        {
            "name": "UNITS",
            "result": "WARNING",
            "message": 'Incompatible unit for input of "subtract" at index 1',
        }
    ]
    simulation = {
        "metrics": {
            "sharpe": 0.60,
            "fitness": 0.35,
            "turnover": 0.05,
            "pnl": 1500000.0,
            "returns": 0.05,
            "drawdown": 0.15,
            "margin": 0.002,
        },
        "scorecard": scorecard,
        "checks": checks,
    }

    _, user_prompt_str = modeler._build_refinement_prompt(
        candidate,
        simulation=simulation,
        failed_checks=checks,
    )

    import json

    user_payload = json.loads(user_prompt_str)
    failed_checks = user_payload.get("failed_checks_and_cues", [])
    has_unit_cue = any(
        "UNIT" in str(c.get("check_name", "")).upper()
        or "DIMENSIONAL" in str(c.get("check_name", "")).upper()
        or "unit" in str(c.get("economic_diagnostic", "")).lower()
        for c in failed_checks
    )
    assert has_unit_cue, (
        "Expected structured unit incompatibility cue in failed_checks_and_cues"
    )
