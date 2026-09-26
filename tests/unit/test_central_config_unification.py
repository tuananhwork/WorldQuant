from __future__ import annotations

import pytest

from brain_research.application.dynamic_diagnostic import (
    DiagnosticCategory,
    build_simulation_diagnostics,
)
from brain_research.application.tracing import (
    compute_model_cost,
)
from brain_research.config import Settings, load_settings
from brain_research.domain.alpha import default_catalog
from brain_research.domain.evaluation import EvaluationPolicy
from brain_research.domain.promotion import AlphaPromotionPolicy


def test_settings_overrides_via_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("EVALUATION_MIN_SHARPE", "1.65")
    monkeypatch.setenv("TURNOVER_TIER3_MAX", "0.38")
    monkeypatch.setenv("ELITE_ALPHA_PNL_THRESHOLD", "2000000.0")
    monkeypatch.setenv("PRICING_GEMINI_PROMPT_PER_1M", "0.25")

    settings = load_settings()
    assert settings.evaluation_min_sharpe == 1.65
    assert settings.turnover_tier3_max == 0.38
    assert settings.elite_alpha_pnl_threshold == 2_000_000.0
    assert settings.pricing_gemini_prompt_per_1m == 0.25


def test_promotion_policy_inherits_central_config():
    custom_settings = Settings(
        evaluation_min_sharpe=1.55,
        evaluation_min_fitness=0.85,
        evaluation_max_turnover=0.45,
        evaluation_optimal_correlation=0.40,
    )
    policy = AlphaPromotionPolicy.from_settings(custom_settings)
    assert policy.min_sharpe == 1.55
    assert policy.min_fitness == 0.85
    assert policy.max_turnover == 0.45
    assert policy.max_portfolio_correlation == 0.40


def test_pricing_matrix_computes_cost_from_settings():
    custom_settings = Settings(
        pricing_gemini_prompt_per_1m=0.20,
        pricing_gemini_completion_per_1m=0.80,
    )
    cost = compute_model_cost(
        "gemini-3.7-flash-high",
        prompt_tokens=1_000_000,
        completion_tokens=1_000_000,
        settings=custom_settings,
    )
    assert cost["input"] == pytest.approx(0.20)
    assert cost["output"] == pytest.approx(0.80)
    assert cost["total"] == pytest.approx(1.00)


def test_dynamic_diagnostics_uses_central_config(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("EVALUATION_MIN_SHARPE", "1.40")
    monkeypatch.setenv("CHURN_TIER3_MIN_SHARPE", "1.40")

    policy = EvaluationPolicy(version="test-v1", min_sharpe=1.40, min_fitness=1.00)
    checks = [{"name": "LOW_FITNESS", "result": "FAIL", "limit": 1.00, "value": 0.80}]
    scorecard = {"sharpe": 1.45, "fitness": 0.80, "turnover": 0.32, "margin": 0.0008}

    diagnostics = build_simulation_diagnostics(
        checks=checks,
        scorecard=scorecard,
        policy=policy,
        catalog=default_catalog(),
    )
    # Since turnover 0.32 is below extreme 0.40, sharpe 1.45 >= 1.40, and margin 8 bps >= 4.5 bps, no churn flag
    churn_diag = next(
        (
            d
            for d in diagnostics
            if d.category == DiagnosticCategory.NEAR_MISS_FITNESS_TURNOVER_CHURN
        ),
        None,
    )
    assert churn_diag is None
