"""Unit tests for WorldQuant Brain knowledge alignment and AST root wrapper unwrapping."""

from __future__ import annotations

from typing import Any

from brain_research.application.generation.feedback import lint_prompt_compliance
from brain_research.domain.ast.sanitizers import sanitize_ast_root_wrappers
from brain_research.llm_contracts.generation.prompts import GENERATION_SYSTEM_PROMPT
from brain_research.llm_contracts.refinement.prompts import REFINEMENT_SYSTEM_PROMPT


def test_sanitize_ast_unifies_any_outer_group_neutralize_to_settings() -> None:
    """Verify sanitize_ast_root_wrappers unwraps matching outer group_neutralize wrapper
    (market, sector, industry, subindustry) and preserves differing group_neutralize wrappers.
    """
    # 1. Matching sector neutralization
    sector_settings: dict[str, Any] = {"neutralization": "SECTOR", "decay": 10}
    expr_sector = "group_neutralize(rank(close), sector)"
    clean_expr, clean_settings = sanitize_ast_root_wrappers(
        expr_sector, sector_settings
    )
    assert clean_expr == "rank(close)"
    assert clean_settings["neutralization"] == "SECTOR"
    # Verify immutability of original settings
    assert sector_settings["neutralization"] == "SECTOR"

    # 2. Differing group preserves wrapper per test_ast_hygiene
    subind_settings: dict[str, Any] = {"neutralization": "SUBINDUSTRY", "decay": 10}
    clean_diff, clean_diff_settings = sanitize_ast_root_wrappers(
        expr_sector, subind_settings
    )
    assert clean_diff == "group_neutralize(rank(close), sector)"
    assert clean_diff_settings["neutralization"] == "SUBINDUSTRY"

    # 3. Matching market neutralization
    market_settings: dict[str, Any] = {"neutralization": "MARKET", "decay": 10}
    expr_market = "group_neutralize(rank(close), market)"
    clean_expr_m, clean_settings_m = sanitize_ast_root_wrappers(
        expr_market, market_settings
    )
    assert clean_expr_m == "rank(close)"
    assert clean_settings_m["neutralization"] == "MARKET"

    # 4. Matching industry neutralization
    ind_settings: dict[str, Any] = {"neutralization": "INDUSTRY", "decay": 10}
    expr_ind = "group_neutralize(rank(close), industry)"
    clean_expr_i, clean_settings_i = sanitize_ast_root_wrappers(expr_ind, ind_settings)
    assert clean_expr_i == "rank(close)"
    assert clean_settings_i["neutralization"] == "INDUSTRY"

    # 5. Chained ts_decay_linear and matching group_neutralize(..., sector)
    chained_expr = "ts_decay_linear(group_neutralize(rank(close), sector), 6)"
    clean_chain_expr, clean_chain_settings = sanitize_ast_root_wrappers(
        chained_expr, sector_settings
    )
    assert clean_chain_expr == "rank(close)"
    assert clean_chain_settings["neutralization"] == "SECTOR"
    assert clean_chain_settings["decay"] == 6


def test_prompts_contain_group_hierarchy_alignment_guideline() -> None:
    """Verify GENERATION and REFINEMENT system prompts instruct LLM on group hierarchy
    alignment (sector vs subindustry) to prevent LOW_SUB_UNIVERSE_SHARPE.
    """
    assert "group hierarchy" in GENERATION_SYSTEM_PROMPT.lower()
    assert (
        "low_sub_universe_sharpe" in GENERATION_SYSTEM_PROMPT.lower()
        or "sub-universe" in GENERATION_SYSTEM_PROMPT.lower()
    )

    assert "group hierarchy" in REFINEMENT_SYSTEM_PROMPT.lower()
    assert (
        "low_sub_universe_sharpe" in REFINEMENT_SYSTEM_PROMPT.lower()
        or "sub-universe" in REFINEMENT_SYSTEM_PROMPT.lower()
    )


def test_prompts_pass_strict_lint_prompt_compliance() -> None:
    """Verify that all system prompts pass LLM_PROMPT_RULES compliance without violations."""
    gen_violations = lint_prompt_compliance(GENERATION_SYSTEM_PROMPT)
    assert not gen_violations, f"Generation prompt violations: {gen_violations}"

    ref_violations = lint_prompt_compliance(REFINEMENT_SYSTEM_PROMPT)
    assert not ref_violations, f"Refinement prompt violations: {ref_violations}"
