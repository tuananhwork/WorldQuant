# tests/unit/test_pure_llm_subuniverse_remediation.py
"""Unit tests verifying elimination of hardcoded SubUniverseStabilizer templates."""

from __future__ import annotations

from brain_research.domain.alpha import default_catalog
from brain_research.domain.transformations import (
    SubUniverseStabilizer,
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


