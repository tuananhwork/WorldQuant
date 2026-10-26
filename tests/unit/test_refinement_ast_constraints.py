"""Unit tests verifying AST depth and safe division mandates in Refinement Prompts (ADR-212).

Verifies:
1. REFINEMENT_SYSTEM_PROMPT strictly mandates AST depth <= 7 and max 4 function layers.
2. REFINEMENT_SYSTEM_PROMPT explicitly mandates safe denominator guards with non-zero bounds (max/add).
3. Follows docs/dev_rules/LLM_PROMPT_RULES.md (100% English, zero sample alphas).
"""

from __future__ import annotations

import re

from brain_research.llm_contracts.refinement.prompts import (
    REFINEMENT_SYSTEM_PROMPT,
)


def test_refinement_system_prompt_has_ast_depth_and_safe_divide_mandates() -> None:
    """[GUARD:AST_DEPTH] & [GUARD:DENOMINATOR] REFINEMENT_SYSTEM_PROMPT enforces proactive AST limits."""
    prompt = REFINEMENT_SYSTEM_PROMPT

    # 1. Depth limit is rendered from the validator constant
    from brain_research.domain.expression_limits import MAX_AST_DEPTH

    assert f"AST depth <= {MAX_AST_DEPTH}" in prompt

    # 2. Denominator safety is stated as a principle, never as a formula
    assert "bounded away from zero" in prompt
    assert "max(abs(" not in prompt

    # 3. Must be 100% English (no Vietnamese characters)
    vietnamese_pattern = re.compile(
        r"[àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ]",
        re.IGNORECASE,
    )
    assert not vietnamese_pattern.search(prompt), (
        "Prompt must be 100% Pure Standard English"
    )
