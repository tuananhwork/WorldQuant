"""Unit tests for ADR-216: Mathematical Fitness Diagnostics, Deterministic Optimizer & Anchoring Purge."""

from __future__ import annotations

import pytest

from brain_research.domain.diagnostics import (
    FitnessBottleneckType,
    MathematicalDiagnosticContext,
    compute_fitness_mathematical_diagnostic,
)


def test_fitness_diagnostic_identifies_return_deficit_when_turnover_low() -> None:
    """When turnover is low (e.g. 12.5%) and fitness is sub-threshold (<1.0),

    diagnostic must classify as RETURN_DEFICIT and compute exact required returns.
    """
    # Synthetic candidate combining a price signal with volatility scaling.
    # Sharpe: 1.25, Returns: 0.065 (6.5%), Turnover: 0.125 (12.5%)
    # Fitness = 1.25 * sqrt(0.065 / 0.125) = 1.25 * 0.721 = 0.90
    diag: MathematicalDiagnosticContext = compute_fitness_mathematical_diagnostic(
        sharpe=1.25,
        fitness=0.90,
        turnover=0.125,
        returns=0.065,
        target_fitness=1.0,
        target_sharpe=1.25,
    )

    assert diag.bottleneck == FitnessBottleneckType.RETURN_DEFICIT
    # R_req = (1.0^2 * 0.125) / 1.25^2 = 0.125 / 1.5625 = 0.080 (8.0%)
    assert pytest.approx(diag.required_returns, rel=1e-3) == 0.080
    assert pytest.approx(diag.return_deficit, rel=1e-3) == 0.015
    assert "RETURN DEFICIT" in diag.mathematical_directive
    assert "Trade-off analysis" in diag.mathematical_directive


def test_fitness_diagnostic_identifies_turnover_churn_when_turnover_high() -> None:
    """When turnover is high (e.g. 35%) and returns are healthy (12%),

    diagnostic must classify as TURNOVER_CHURN and compute max tolerable turnover.
    """
    diag = compute_fitness_mathematical_diagnostic(
        sharpe=1.30,
        fitness=0.76,
        turnover=0.35,
        returns=0.12,
        target_fitness=1.0,
        target_sharpe=1.25,
    )

    assert diag.bottleneck == FitnessBottleneckType.TURNOVER_CHURN
    # TO_max = 1.30^2 * 0.12 / 1.0^2 = 1.69 * 0.12 = 0.2028 (20.3%)
    assert pytest.approx(diag.max_tolerable_turnover, rel=1e-2) == 0.2028
    assert "turnover below" in diag.mathematical_directive.lower()
    assert "ts_decay_linear" not in diag.mathematical_directive


def test_fitness_diagnostic_identifies_healthy_alpha() -> None:
    """When alpha passes both Sharpe and Fitness targets,

    diagnostic must classify as HEALTHY.
    """
    # Metrics above both policy hurdles must be classified as healthy.
    diag = compute_fitness_mathematical_diagnostic(
        sharpe=1.33,
        fitness=1.02,
        turnover=0.1287,
        returns=0.0753,
        target_fitness=1.0,
        target_sharpe=1.25,
    )

    assert diag.bottleneck == FitnessBottleneckType.HEALTHY
    assert diag.return_deficit == 0.0
    assert diag.turnover_excess == 0.0


def test_compact_historical_experiments_anti_anchoring_diversity() -> None:
    """compact_historical_experiments must enforce factor diversity and category filtering.

    Must not allow 3 variants of the same field combination to monopolize top_k_sharpe.
    """
    from brain_research.application.hypothesis_planning import (
        compact_historical_experiments,
    )

    experiments = [
        # 3 variants of anl4_eps + iv_skew (high Sharpe)
        {
            "experiment_id": "exp-1",
            "candidate_id": "cand-1",
            "expression": "group_neutralize(ts_delta(anl4_eps, 65) - iv_skew, subindustry)",
            "metrics": {"sharpe": 1.33, "fitness": 1.02},
            "category": "ANALYST",
            "passed": True,
        },
        {
            "experiment_id": "exp-2",
            "candidate_id": "cand-2",
            "expression": "group_neutralize(ts_delta(anl4_eps, 60) - iv_skew, subindustry)",
            "metrics": {"sharpe": 1.29, "fitness": 0.81},
            "category": "ANALYST",
            "passed": False,
        },
        {
            "experiment_id": "exp-3",
            "candidate_id": "cand-3",
            "expression": "group_neutralize(ts_delta(anl4_eps, 55) - iv_skew, subindustry)",
            "metrics": {"sharpe": 1.28, "fitness": 0.94},
            "category": "ANALYST",
            "passed": False,
        },
        # 1 variant of volume momentum (medium Sharpe)
        {
            "experiment_id": "exp-4",
            "candidate_id": "cand-4",
            "expression": "group_neutralize(ts_delta(volume, 20), subindustry)",
            "metrics": {"sharpe": 1.10, "fitness": 0.75},
            "category": "VOLUME",
            "passed": False,
        },
    ]

    # Test 1: Category-filtered compaction
    vol_compacted = compact_historical_experiments(
        experiments, top_k_sharpe=3, category="VOLUME"
    )
    # Should only return VOLUME experiments, not polluted with ANALYST
    assert len(vol_compacted) == 1
    assert vol_compacted[0]["candidate_id"] == "cand-4"

    # Test 2: Diversity-guarded compaction (preventing single factor family monopoly)
    all_compacted = compact_historical_experiments(
        experiments, top_k_sharpe=3, enforce_factor_diversity=True
    )
    # Only 1 variant of anl4_eps should be retained, allowing exp-4 (VOLUME) to enter top 2
    cands = [item["candidate_id"] for item in all_compacted]
    assert "cand-1" in cands
    assert "cand-4" in cands
    # Must NOT have all 3 anl4 variants
    assert not ("cand-1" in cands and "cand-2" in cands and "cand-3" in cands)


def test_modeler_refinement_prompt_contains_exact_mathematical_diagnostic() -> None:
    """_build_refinement_prompt must inject MathematicalDiagnosticContext and forbid decay increase when TO <= 18%."""
    from brain_research.agents.alpha.modeler import AlphaModeler
    from brain_research.domain.alpha import default_catalog
    from brain_research.domain.models import AlphaCandidate

    modeler = AlphaModeler(catalog=default_catalog())
    cand = AlphaCandidate(
        candidate_id="cand-test-1",
        expression="group_neutralize(ts_delta(anl4_eps, 65), subindustry)",
        fingerprint="fp-1",
    )
    # Near-pass metrics exercise the optimizer's recovery policy.
    sim_data = {
        "metrics": {
            "sharpe": 1.25,
            "fitness": 0.85,
            "turnover": 0.13,
            "returns": 0.065,
            "pnl": 2500000,
        },
        "checks": [{"name": "LOW_FITNESS", "result": "FAIL"}],
    }

    sys_prompt, user_prompt = modeler._build_refinement_prompt(
        candidate=cand,
        simulation=sim_data,
        rejection_reasons=["THRESHOLD_FAILED:fitness"],
    )

    # 1. System prompt must emphasize positional-only, no infix, no keyword args
    assert "STRICT POSITIONAL-ONLY" in sys_prompt or "positional" in sys_prompt.lower()
    assert "infix" in sys_prompt.lower() or "prefix" in sys_prompt.lower()

    # 2. User prompt must contain exact mathematical diagnostic and required returns
    assert "mathematical_fitness_diagnostic" in user_prompt
    assert (
        "DO NOT increase decay smoothing" in user_prompt
        or "RETURN DEFICIT" in user_prompt
    )


def test_optimizer_engine_generates_deterministic_grid_variants() -> None:
    """Optimizer engine must combine deterministic AST parameter grid variants alongside LLM variants."""
    from brain_research.application.optimizer import AlphaOptimizerEngine
    from brain_research.domain.alpha import default_catalog

    catalog = default_catalog()
    engine = AlphaOptimizerEngine(catalog=catalog)

    expr = "group_neutralize(ts_decay_linear(ts_delta(close, 20), 10), subindustry)"
    variants = engine.generate_optimization_variants(
        expression=expr,
        observed_sharpe=1.25,
        observed_turnover=0.15,
        max_variants=6,
    )

    # Must produce valid variants even without LLM modeler (using deterministic AST grid search)
    assert len(variants) > 0
    # Every variant must be valid in the catalog
    compiler = engine.compiler
    for v in variants:
        val = compiler.validate(v)
        assert val.valid is True
    # At least one variant must explore an alternative decay (e.g. 4, 6, 8, 15)
    decays_explored = any("ts_decay_linear" in v for v in variants)
    assert decays_explored is True


def test_pure_llm_zero_theme_sovereignty_adr218() -> None:
    """ADR-218: Verify behavior of Pure LLM exploration without theme fallback shackles."""
    from brain_research.application.service import AutonomousRunService
    from brain_research.config import load_settings
    from brain_research.llm_contracts.hypothesis.prompts import (
        build_hypothesis_user_prompt,
    )
    from brain_research.llm_contracts.hypothesis.schemas import HypothesisInput

    # 1. Hypothesis prompt must NOT force active_theme or theme guidance
    h_input = HypothesisInput(
        target_universe="TOP3000",
        target_region="USA",
        is_pivot=False,
    )
    prompt = build_hypothesis_user_prompt(h_input)
    assert "Active Research Theme:" not in prompt
    assert "Theme Guidance:" not in prompt
    assert "Formulate 1 to 3 distinct, falsifiable hypotheses" in prompt

    # 2. Service run_loop must operate cleanly without hardcoded theme fallback
    service = AutonomousRunService(load_settings())
    try:
        resolved_sources = service._resolve_sources(topic=None)
        assert len(resolved_sources) > 0
        # Sources should be generic academic / macro without rigid theme query forcing
        assert any("export.arxiv.org" in s for s in resolved_sources)
    finally:
        service.close()
