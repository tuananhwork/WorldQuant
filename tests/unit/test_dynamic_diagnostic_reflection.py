"""Unit tests for Dynamic Diagnostic Reflection Loop (Huong A).

Verifies detection of 5 core WQB simulation error categories, operator family
recommendations, and zero-template academic English prompt formatting.
"""

from __future__ import annotations

from brain_research.application.dynamic_diagnostic import (
    build_simulation_diagnostics,
    format_diagnostic_cues_for_prompt,
)
from brain_research.domain.models import (
    DiagnosticCategory,
    DiagnosticSeverity,
)


class TestDynamicDiagnosticEngine:
    """Tests for build_simulation_diagnostics."""

    def test_diagnose_concentrated_weight_check_fail(self) -> None:
        """Should detect CONCENTRATED_WEIGHT when check result is FAIL."""
        checks = [
            {
                "name": "CONCENTRATED_WEIGHT",
                "result": "FAIL",
                "details": "Weight limit violated: max_weight = 0.45 (limit: 0.10)",
            }
        ]
        scorecard = {"sharpe": 1.50, "turnover": 0.25, "fitness": 1.40}

        diagnostics = build_simulation_diagnostics(checks, scorecard)

        assert len(diagnostics) == 1
        diag = diagnostics[0]
        assert diag.category == DiagnosticCategory.CONCENTRATED_WEIGHT
        assert diag.severity == DiagnosticSeverity.FATAL
        assert any(
            rec.family_name == "Ranking / Distribution Bounding"
            for rec in diag.recommended_operator_families
        )
        assert any(
            rec.family_name == "Safe Denominator Offset"
            for rec in diag.recommended_operator_families
        )
        # Verify recommended operators
        ranking_rec = next(
            r
            for r in diag.recommended_operator_families
            if r.family_name == "Ranking / Distribution Bounding"
        )
        assert set(["group_rank", "rank", "quantile", "winsorize"]).issubset(
            set(ranking_rec.suggested_operators)
        )
        safe_div_rec = next(
            r
            for r in diag.recommended_operator_families
            if r.family_name == "Safe Denominator Offset"
        )
        assert "add" in safe_div_rec.suggested_operators
        assert "abs" in safe_div_rec.suggested_operators
        assert not any("(" in op for op in safe_div_rec.suggested_operators)

    def test_diagnose_concentrated_weight_metrics(self) -> None:
        """Should detect CONCENTRATED_WEIGHT if longCount/shortCount < 50 or weight > 0.10."""
        # Case A: weight > 0.10
        diag_a = build_simulation_diagnostics(
            [], {"weight": 0.14, "sharpe": 1.5, "turnover": 0.2, "fitness": 1.2}
        )
        assert any(d.category == DiagnosticCategory.CONCENTRATED_WEIGHT for d in diag_a)

        # Case B: longCount < 50
        diag_b = build_simulation_diagnostics(
            [],
            {
                "longCount": 35,
                "shortCount": 100,
                "sharpe": 1.5,
                "turnover": 0.2,
                "fitness": 1.2,
            },
        )
        assert any(d.category == DiagnosticCategory.CONCENTRATED_WEIGHT for d in diag_b)

        # Case C: shortCount < 50
        diag_c = build_simulation_diagnostics(
            [],
            {
                "longCount": 100,
                "shortCount": 20,
                "sharpe": 1.5,
                "turnover": 0.2,
                "fitness": 1.2,
            },
        )
        assert any(d.category == DiagnosticCategory.CONCENTRATED_WEIGHT for d in diag_c)

    def test_diagnose_low_sub_universe_sharpe(self) -> None:
        """Should detect LOW_SUB_UNIVERSE_SHARPE if check FAIL or sub_universe_sharpe < 0.37."""
        # Via check
        checks = [{"name": "SUB_UNIVERSE_SHARPE", "result": "FAIL"}]
        scorecard = {
            "sharpe": 1.35,
            "sub_universe_sharpe": 0.15,
            "turnover": 0.25,
            "fitness": 1.1,
        }
        diagnostics = build_simulation_diagnostics(checks, scorecard)

        diag = next(
            (
                d
                for d in diagnostics
                if d.category == DiagnosticCategory.LOW_SUB_UNIVERSE_SHARPE
            ),
            None,
        )
        assert diag is not None
        assert diag.severity in (DiagnosticSeverity.CRITICAL, DiagnosticSeverity.FATAL)

        # Check operator family recommendations
        family_names = [r.family_name for r in diag.recommended_operator_families]
        assert "Group Neutralization / Relative Demotion" in family_names
        rec = next(
            r
            for r in diag.recommended_operator_families
            if r.family_name == "Group Neutralization / Relative Demotion"
        )
        assert "group_neutralize" in rec.suggested_operators
        assert "group_zscore" in rec.suggested_operators
        assert (
            "sector" in rec.rationale.lower()
            or "industry" in rec.rationale.lower()
            or "small-cap" in rec.rationale.lower()
        )

        assert "Liquidity / Capitalization Scaling" in family_names
        liq_rec = next(
            r
            for r in diag.recommended_operator_families
            if r.family_name == "Liquidity / Capitalization Scaling"
        )
        assert "rank" in liq_rec.suggested_operators
        assert "multiply" in liq_rec.suggested_operators
        assert not any("(" in op for op in liq_rec.suggested_operators)

    def test_diagnose_low_sharpe(self) -> None:
        """Should detect LOW_SHARPE if sharpe < 1.25."""
        checks: list[dict] = []
        scorecard = {"sharpe": 0.85, "turnover": 0.25, "fitness": 1.1}
        diagnostics = build_simulation_diagnostics(checks, scorecard)

        diag = next(
            (d for d in diagnostics if d.category == DiagnosticCategory.LOW_SHARPE),
            None,
        )
        assert diag is not None
        family_names = [r.family_name for r in diag.recommended_operator_families]
        assert "Multi-factor Orthogonal Integration" in family_names
        assert "Time-Series Signal Filtering" in family_names

        filtering_rec = next(
            r
            for r in diag.recommended_operator_families
            if r.family_name == "Time-Series Signal Filtering"
        )
        assert "ts_decay_linear" in filtering_rec.suggested_operators
        assert "ts_mean" in filtering_rec.suggested_operators

    def test_diagnose_low_fitness(self) -> None:
        """Should detect LOW_FITNESS if fitness < 1.0."""
        checks: list[dict] = []
        scorecard = {"sharpe": 1.30, "turnover": 0.65, "fitness": 0.45}
        diagnostics = build_simulation_diagnostics(checks, scorecard)

        diag = next(
            (d for d in diagnostics if d.category == DiagnosticCategory.LOW_FITNESS),
            None,
        )
        assert diag is not None
        family_names = [r.family_name for r in diag.recommended_operator_families]
        assert "Temporal Turnover Smoothing" in family_names
        rec = next(
            r
            for r in diag.recommended_operator_families
            if r.family_name == "Temporal Turnover Smoothing"
        )
        assert "ts_decay_linear" in rec.suggested_operators
        assert "trade_when" in rec.suggested_operators

    def test_diagnose_turnover_anomalies(self) -> None:
        """Should detect HIGH_TURNOVER (> 0.70) and LOW_TURNOVER (< 0.01)."""
        # High turnover
        diag_high = build_simulation_diagnostics(
            [], {"sharpe": 1.3, "turnover": 0.85, "fitness": 1.1}
        )
        high = next(
            (d for d in diag_high if d.category == DiagnosticCategory.HIGH_TURNOVER),
            None,
        )
        assert high is not None
        assert any(
            "ts_decay_linear" in r.suggested_operators
            for r in high.recommended_operator_families
        )

        # Low turnover
        diag_low = build_simulation_diagnostics(
            [], {"sharpe": 1.3, "turnover": 0.005, "fitness": 1.1}
        )
        low = next(
            (d for d in diag_low if d.category == DiagnosticCategory.LOW_TURNOVER), None
        )
        assert low is not None
        assert any(
            r.family_name == "Lookback Window Shortening"
            or "Differential Dynamic Operators" in r.family_name
            for r in low.recommended_operator_families
        )

    def test_all_passing_metrics_yield_no_diagnostics(self) -> None:
        """Should return empty list when all checks pass and metrics meet criteria."""
        checks = [
            {"name": "CONCENTRATED_WEIGHT", "result": "PASS"},
            {"name": "SUB_UNIVERSE_SHARPE", "result": "PASS"},
            {"name": "TURNOVER", "result": "PASS"},
        ]
        scorecard = {
            "sharpe": 1.55,
            "fitness": 1.30,
            "turnover": 0.25,
            "sub_universe_sharpe": 0.65,
            "max_weight": 0.05,
            "longCount": 800,
            "shortCount": 800,
        }
        diagnostics = build_simulation_diagnostics(checks, scorecard)
        assert diagnostics == []

    def test_multi_violation_diagnostic_hierarchy(self) -> None:
        """Multiple violations should be ordered according to quantitative risk priority."""
        scorecard = {
            "weight": 0.25,
            "sub_universe_sharpe": 0.10,
            "turnover": 0.85,
            "sharpe": 0.90,
            "fitness": 0.40,
        }
        diagnostics = build_simulation_diagnostics([], scorecard)
        categories = [d.category for d in diagnostics]

        # Ensure all 5 categories are identified
        assert DiagnosticCategory.CONCENTRATED_WEIGHT in categories
        assert DiagnosticCategory.LOW_SUB_UNIVERSE_SHARPE in categories
        assert DiagnosticCategory.HIGH_TURNOVER in categories
        assert DiagnosticCategory.LOW_SHARPE in categories
        assert DiagnosticCategory.LOW_FITNESS in categories

        # CONCENTRATED_WEIGHT should be prioritized first
        assert categories[0] == DiagnosticCategory.CONCENTRATED_WEIGHT

    def test_dynamic_policy_thresholds_override(self) -> None:
        """Dynamic policy thresholds should override default values."""
        from types import SimpleNamespace

        # Policy with stricter turnover (max 0.40, min 0.05) and higher sharpe (1.50) / fitness (1.20)
        custom_policy = SimpleNamespace(
            max_turnover=0.40,
            min_turnover=0.05,
            min_sharpe=1.50,
            min_fitness=1.20,
        )
        scorecard = {
            "sharpe": 1.35,  # Passes default 1.25, fails custom 1.50
            "turnover": 0.45,  # Passes default 0.70, fails custom 0.40
            "fitness": 1.10,  # Passes default 1.00, fails custom 1.20
        }
        diagnostics = build_simulation_diagnostics([], scorecard, policy=custom_policy)
        categories = {d.category for d in diagnostics}

        assert DiagnosticCategory.HIGH_TURNOVER in categories
        assert DiagnosticCategory.LOW_SHARPE in categories
        assert DiagnosticCategory.LOW_FITNESS in categories

        to_diag = next(
            d for d in diagnostics if d.category == DiagnosticCategory.HIGH_TURNOVER
        )
        assert to_diag.cues[0].threshold_value == 0.40

        sh_diag = next(
            d for d in diagnostics if d.category == DiagnosticCategory.LOW_SHARPE
        )
        assert sh_diag.cues[0].threshold_value == 1.50

        fit_diag = next(
            d for d in diagnostics if d.category == DiagnosticCategory.LOW_FITNESS
        )
        assert fit_diag.cues[0].threshold_value == 1.20


class TestDiagnosticCuesPromptFormatting:
    """Tests for format_diagnostic_cues_for_prompt."""

    def test_zero_template_mandate_in_prompt(self) -> None:
        """Output prompt text must NOT contain hardcoded wrapper templates."""
        scorecard = {
            "weight": 0.35,
            "sub_universe_sharpe": 0.12,
            "turnover": 0.82,
            "sharpe": 0.75,
            "fitness": 0.35,
        }
        diagnostics = build_simulation_diagnostics(
            [], scorecard, expression="divide(close, volume)"
        )
        prompt_text = format_diagnostic_cues_for_prompt(diagnostics)

        # Must be non-empty academic English
        assert len(prompt_text) > 100
        assert "DIAGNOSTIC" in prompt_text.upper()

        # Zero-Template checks: No directive forcing a specific code wrapper
        forbidden_patterns = [
            "wrap your expression",
            "group_neutralize(ts_decay_linear(",
            "apply the following template",
            "replace your expression with",
        ]
        for pattern in forbidden_patterns:
            assert pattern not in prompt_text.lower()

    def test_operator_families_diversity_and_tradeoffs(self) -> None:
        """Prompt must expose at least two operator families with rationale and trade-offs."""
        scorecard = {"sharpe": 0.80, "turnover": 0.20, "fitness": 1.2}
        diagnostics = build_simulation_diagnostics([], scorecard)
        prompt_text = format_diagnostic_cues_for_prompt(diagnostics)

        assert "Trade-offs" in prompt_text or "tradeoff" in prompt_text.lower()
        assert "Multi-factor Orthogonal Integration" in prompt_text
        assert "Time-Series Signal Filtering" in prompt_text

    def test_empty_diagnostics_returns_empty_string(self) -> None:
        """Empty diagnostics list produces empty string."""
        assert format_diagnostic_cues_for_prompt([]) == ""
