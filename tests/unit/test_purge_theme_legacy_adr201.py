"""TDD Unit Tests for ADR-201:
Complete Purge of FactorTheme Legacy and Static Thematic Mappings.
"""

import os
import re

from brain_research.application.context_compiler import (
    is_field_incompatible_with_short_horizon,
)
from brain_research.application.manager import ResearchOpportunityEngine
from brain_research.application.thematic_research import build_thematic_sources
from brain_research.domain.cartography import FactorCartography


def test_static_dictionaries_completely_removed_from_catalog_data() -> None:
    """Verify that TOPIC_CLUSTERS and THEME_CATEGORY_MAPPING are completely removed from catalog_data."""
    import brain_research.domain.catalog_data as cd

    assert not hasattr(cd, "TOPIC_CLUSTERS"), "TOPIC_CLUSTERS must be purged from catalog_data"
    assert not hasattr(cd, "THEME_CATEGORY_MAPPING"), "THEME_CATEGORY_MAPPING must be purged from catalog_data"


def test_research_opportunity_engine_discovers_from_actual_datasets() -> None:
    """Verify ResearchOpportunityEngine discovers opportunities directly from dataset categories."""
    engine = ResearchOpportunityEngine()
    cartography = FactorCartography()

    opps = engine.discover_and_rank(cartography=cartography)
    assert len(opps) > 0

    # Ensure opportunities span multiple distinct categories directly from datasets
    cats = {opp.target_categories[0] for opp in opps if opp.target_categories}
    assert len(cats) >= 2, f"Expected multi-category opportunities, got {cats}"


def test_short_horizon_filter_does_not_purge_fundamental_fields() -> None:
    """Verify ADR-201: is_field_incompatible_with_short_horizon no longer purges fundamental fields."""
    fundamental_fields = ["sales", "assets", "operating_cash_flow", "enterprise_value", "working_capital"]
    for f in fundamental_fields:
        is_blocked = is_field_incompatible_with_short_horizon(
            name=f,
            meta=None,
            is_pure_liquidity_topic=True,
        )
        assert is_blocked is False, f"Field '{f}' must NOT be blocked for short horizon research"


def test_build_thematic_sources_prioritizes_dynamic_keywords() -> None:
    """Verify build_thematic_sources uses dynamic keywords directly in arXiv queries."""
    uris = build_thematic_sources(
        theme="PRICE_MOMENTUM_REVERSAL",
        dynamic_keywords=["accruals anomaly", "operating cashflow"],
    )
    assert any("arxiv.org" in u for u in uris)
    arxiv_uri = next(u for u in uris if "arxiv.org" in u)
    assert "accruals" in arxiv_uri.lower() or "operating" in arxiv_uri.lower()


def test_codebase_zero_legacy_static_mapping_residue() -> None:
    """Verify that no active usage of purged static dicts remains in src/brain_research."""
    patterns = {
        "TOPIC_CLUSTERS": r"\bTOPIC_CLUSTERS\b",
        "THEME_CATEGORY_MAPPING": r"\bTHEME_CATEGORY_MAPPING\b",
        "theme_category_map": r"\btheme_category_map\b",
        "target_cats_map": r"\btarget_cats_map\b",
        "DEFAULT_THEME_CYCLE": r"\bDEFAULT_THEME_CYCLE\b",
    }

    found = []
    src_dir = os.path.join(os.path.dirname(__file__), "../../src/brain_research")

    for root, _, files in os.walk(src_dir):
        if "__pycache__" in root:
            continue
        for f in files:
            if not f.endswith(".py"):
                continue
            fpath = os.path.join(root, f)
            with open(fpath, "r", encoding="utf-8", errors="ignore") as fp:
                for lno, line in enumerate(fp, 1):
                    stripped = line.strip()
                    if stripped.startswith("#"):
                        continue
                    for name, pat in patterns.items():
                        if re.search(pat, line):
                            found.append(f"{os.path.relpath(fpath, src_dir)}:L{lno} -> {name}")

    assert not found, f"Found unexpected residual legacy static mappings in codebase: {found}"
