from brain_research.application.generation import lint_prompt_compliance


def test_prompt_lint_accepts_neutral_catalog_guidance() -> None:
    prompt = (
        "Use catalog-resolved fields and operators. "
        "Consider available categories and align temporal structure with the research horizon."
    )
    assert lint_prompt_compliance(prompt) == []


def test_prompt_lint_rejects_language_and_static_field_list() -> None:
    violations = lint_prompt_compliance(
        "CORE_PROMPT_FIELDS: rank(volume). Đề xuất công thức"
    )
    assert "non-English diacritic" in violations
    assert "static prompt field list" in violations
    assert any("rank\\(volume" in item for item in violations)


def test_prompt_lint_rejects_formula_examples_and_magic_guards() -> None:
    prompt = "Try add(abs(signal), 0.001), ts_decay_linear(close, 20), or use smoothing to improve it; rank(cap) remains prohibited."
    violations = lint_prompt_compliance(prompt)
    assert any("0\\.001" in item for item in violations)
    assert any("ts_decay_linear" in item for item in violations)
    assert any("rank\\(cap" in item for item in violations)
    assert any(
        "apply|use|incorporate" in item or "(?:apply|use|incorporate)" in item
        for item in violations
    )


def test_prompt_lint_rejects_formula_patterns_token() -> None:
    assert any(
        "formula_patterns" in item
        for item in lint_prompt_compliance("formula_patterns")
    )


def test_prompt_lint_rejects_formula_priming_patterns() -> None:
    test_cases = [
        "Prefer prefix (e.g. multiply(a, b))",
        "Avoid conditionals (e.g. if_else(returns > 0, 1, 0))",
        "Explicit subtract(a, b) calls",
        "Magic weights like multiply(0.7, x)",
        "Additive rank(a) + rank(b)",
        "Safe denominator max(abs(denom), epsilon)",
        "Hurdle subuniverse_sharpe >= 0.75 * sqrt",
    ]
    for prompt in test_cases:
        violations = lint_prompt_compliance(prompt)
        assert len(violations) > 0, (
            f"Expected prompt compliance violation for priming text: '{prompt}'"
        )
