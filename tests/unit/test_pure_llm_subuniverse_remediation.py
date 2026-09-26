# tests/unit/test_pure_llm_subuniverse_remediation.py
"""Unit tests verifying elimination of hardcoded SubUniverseStabilizer templates."""

from __future__ import annotations

from brain_research.domain.alpha import default_catalog
from brain_research.domain.transformations import (
    SubUniverseStabilizer,
    apply_metric_remediation,
)


def test_sub_universe_stabilizer_no_hardcoded_templates() -> None:
    """generate_stabilized_variants returns [] when explicit_candidates is None."""
    stabilizer = SubUniverseStabilizer(catalog=default_catalog())
    expr = "rank(close / open)"

    # Must NOT generate hardcoded template formulas
    variants = stabilizer.generate_stabilized_variants(expr, explicit_candidates=None)
    assert variants == [], (
        "SubUniverseStabilizer must not fabricate hardcoded formula templates"
    )

    # With explicit candidates provided by LLM, validates them
    explicit = ["group_neutralize(rank(close), subindustry)"]
    valid_variants = stabilizer.generate_stabilized_variants(
        expr, explicit_candidates=explicit
    )
    assert len(valid_variants) == 1
    assert "group_neutralize(rank(close)" in valid_variants[0]


def test_apply_metric_remediation_no_hardcoded_templates() -> None:
    """apply_metric_remediation returns [] when explicit_candidates is None."""
    res = apply_metric_remediation(
        "rank(close)",
        failure_reasons=["LOW_SUB_UNIVERSE_SHARPE", "CONCENTRATED_WEIGHT"],
        catalog=default_catalog(),
        explicit_candidates=None,
    )
    assert res == [], (
        "apply_metric_remediation must return empty list without LLM explicit candidates"
    )
