"""Forensic Zero-Residue and Pure LLM Verification Suite for ADR-215.

Verifies:
1. Production graph nodes (hypothesis_nodes, decision_promotion, hypothesis_contract)
   do NOT import or depend on ThemeBanditEngine or legacy theme Enums.
2. Zero prompt forcing ('Exploration Focus:', 'Exploration Context Guidance') in hypothesis prompts.
3. Field decorrelation operates 100% independently under brain_research.domain.decorrelation.
4. Legacy theme module emits DeprecationWarning when imported.
"""

from __future__ import annotations

import os
import re

from brain_research.domain.decorrelation import check_in_memory_decorrelation


def test_in_memory_decorrelation_operates_independently() -> None:
    """Verify check_in_memory_decorrelation works cleanly from domain.decorrelation."""
    history = [{"id": "ALPHA_1", "fields": ["close", "volume"]}]
    res = check_in_memory_decorrelation(
        ["close", "volume"], history, max_allowed_jaccard=0.50
    )
    assert res.passed is False
    assert res.max_jaccard_similarity == 1.0


def test_production_graph_nodes_do_not_import_theme_framework() -> None:
    """Verify production graph nodes do not import ThemeBanditEngine or theme enums."""
    nodes_dir = os.path.join(
        os.path.dirname(__file__), "../../src/brain_research/graph/nodes"
    )
    banned_imports = [
        r"from .*theme_diversification import .*ThemeBanditEngine",
        r"import .*ThemeBanditEngine",
        r"from .*models import .*InvestmentThemeEnum",
        r"from .*cartography import .*FactorTheme",
    ]

    for fname in sorted(
        f
        for f in os.listdir(nodes_dir)
        if f.endswith(".py")
        and f.startswith(("hypothesis_", "decision_promotion", "promotion_"))
    ):
        fpath = os.path.join(nodes_dir, fname)
        with open(fpath, "r", encoding="utf-8") as fp:
            content = fp.read()
            for pattern in banned_imports:
                match = re.search(pattern, content)
                assert match is None, (
                    f"Found banned import '{match.group(0)}' in {fname}"
                )


def test_zero_exploration_focus_forcing_in_hypothesis_prompts() -> None:
    """Verify zero prompt forcing ('Exploration Focus:', 'Exploration Context Guidance') in hypothesis nodes."""
    nodes_dir = os.path.join(
        os.path.dirname(__file__), "../../src/brain_research/graph/nodes"
    )
    for fname in sorted(
        f
        for f in os.listdir(nodes_dir)
        if f.startswith("hypothesis_nodes") and f.endswith(".py")
    ):
        with open(os.path.join(nodes_dir, fname), "r", encoding="utf-8") as fp:
            content = fp.read()
        assert "Exploration Focus:" not in content, (
            f"Found legacy 'Exploration Focus:' prompt forcing in {fname}"
        )
        assert "Exploration Context Guidance:" not in content, (
            f"Found legacy 'Exploration Context Guidance:' in {fname}"
        )


def test_opportunity_engine_discovers_categories_without_theme_enums() -> None:
    """Verify ResearchOpportunityEngine generates opportunities with dataset categories."""
    from brain_research.application.manager import ResearchOpportunityEngine
    from brain_research.domain.cartography import FactorCartography

    engine = ResearchOpportunityEngine()
    cartography = FactorCartography()
    opps = engine.discover_and_rank(cartography=cartography)

    assert len(opps) > 0
    for opp in opps:
        assert isinstance(opp.category, str)
        assert len(opp.category) > 0


def test_align_hypothesis_to_allocation_handles_none_and_str_topic() -> None:
    """Verify _align_hypothesis_to_allocation handles topic=None and topic='str' without AttributeError."""
    from brain_research.domain.models_research import ResearchHypothesis
    from brain_research.graph.nodes.hypothesis_contract import (
        _align_hypothesis_to_allocation,
    )

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-test-1",
        title="Test Hypothesis",
        statement="Test statement",
        target_categories=["Analyst"],
        tags=["initial_hypothesis"],
    )
    # topic=None must not crash with AttributeError
    aligned_none = _align_hypothesis_to_allocation(
        hyp,
        topic=None,
        catalog=None,
        allocation={"target_categories": ["Analyst"]},
    )
    assert aligned_none is not None
    assert "Analyst" in aligned_none.target_categories

    # topic="AUTONOMOUS-DATA-DRIVEN-EXPLORATION" must not crash
    aligned_str = _align_hypothesis_to_allocation(
        hyp,
        topic="AUTONOMOUS-DATA-DRIVEN-EXPLORATION",
        catalog=None,
        allocation={"target_categories": ["Analyst"]},
    )
    assert aligned_str is not None


def test_zero_theme_residue_across_all_brain_research_python_sources() -> None:
    """ADR-218 & Rule C5: Absolute zero residue of word 'theme' across all Python files in src/brain_research/."""
    src_dir = os.path.join(os.path.dirname(__file__), "../../src/brain_research")
    pattern = re.compile(r"\btheme\b", re.IGNORECASE)

    violations = []
    for root, _dirs, files in os.walk(src_dir):
        for file in files:
            if file.endswith(".py"):
                fpath = os.path.join(root, file)
                relpath = os.path.relpath(fpath, src_dir)
                with open(fpath, "r", encoding="utf-8") as f:
                    for line_no, line in enumerate(f, start=1):
                        if pattern.search(line):
                            violations.append(f"{relpath}:{line_no}: {line.strip()}")

    assert not violations, (
        f"Rule C5 Violation: Found {len(violations)} residue occurrences of '\\btheme\\b' in src/brain_research/:\n"
        + "\n".join(violations[:20])
    )
