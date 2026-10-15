"""Unit tests for AST hygiene and single-point smoothing/neutralization normalizer."""

from __future__ import annotations

import copy
from typing import Any

from brain_research.domain.transformations import sanitize_ast_root_wrappers


def test_unwrap_group_neutralize_case_insensitive_matching() -> None:
    """Test unwrapping group_neutralize at root when group matches settings['neutralization']."""
    # 1. Lowercase group in expression vs uppercase setting
    expr1 = "group_neutralize(rank(close), subindustry)"
    settings1: dict[str, Any] = {"neutralization": "SUBINDUSTRY"}
    clean1, res_settings1 = sanitize_ast_root_wrappers(expr1, settings1)
    assert clean1 == "rank(close)"
    assert res_settings1["neutralization"] == "SUBINDUSTRY"

    # 2. Uppercase group in expression vs lowercase setting
    expr2 = "group_neutralize(rank(close), SUBINDUSTRY)"
    settings2: dict[str, Any] = {"neutralization": "subindustry"}
    clean2, res_settings2 = sanitize_ast_root_wrappers(expr2, settings2)
    assert clean2 == "rank(close)"

    # 3. Mixed case matching (e.g. Sector vs SECTOR)
    expr3 = "group_neutralize(close, Sector)"
    settings3: dict[str, Any] = {"neutralization": "SECTOR"}
    clean3, _ = sanitize_ast_root_wrappers(expr3, settings3)
    assert clean3 == "close"

    # 4. Default neutralization fallback ("SUBINDUSTRY") when settings has no neutralization key
    expr4 = "group_neutralize(close, subindustry)"
    clean4, res_settings4 = sanitize_ast_root_wrappers(expr4, {})
    assert clean4 == "close"
    assert res_settings4.get("neutralization") == "SUBINDUSTRY"


def test_unwrap_ts_decay_linear_and_sync_window() -> None:
    """Test unwrapping ts_decay_linear at root and syncing window to settings['decay']."""
    expr = "ts_decay_linear(rank(close), 10)"
    settings: dict[str, Any] = {"decay": 4}
    clean, res_settings = sanitize_ast_root_wrappers(expr, settings)
    assert clean == "rank(close)"
    assert res_settings["decay"] == 10

    # Test with settings=None
    clean_none, res_settings_none = sanitize_ast_root_wrappers(
        "ts_decay_linear(close, 15)", None
    )
    assert clean_none == "close"
    assert res_settings_none["decay"] == 15

    # Non-integer window should NOT be unwrapped
    expr_invalid_win = "ts_decay_linear(close, invalid_window)"
    clean_inv, res_inv = sanitize_ast_root_wrappers(expr_invalid_win, {"decay": 5})
    assert clean_inv == expr_invalid_win
    assert res_inv["decay"] == 5


def test_nested_root_unwrapping() -> None:
    """Test nested root unwrapping: e.g. group_neutralize(ts_decay_linear(X, 12), subindustry) -> X."""
    # group_neutralize around ts_decay_linear with non-catalog placeholder 'X'
    expr = "group_neutralize(ts_decay_linear(X, 12), subindustry)"
    settings: dict[str, Any] = {"neutralization": "SUBINDUSTRY", "decay": 4}
    clean, res_settings = sanitize_ast_root_wrappers(expr, settings)
    assert clean == "X"
    assert res_settings["decay"] == 12
    assert res_settings["neutralization"] == "SUBINDUSTRY"

    # ts_decay_linear around group_neutralize
    expr_rev = "ts_decay_linear(group_neutralize(X, subindustry), 12)"
    clean_rev, res_settings_rev = sanitize_ast_root_wrappers(expr_rev, settings)
    assert clean_rev == "X"
    assert res_settings_rev["decay"] == 12

    # Multiple nested decay linear wrappers: outer window updated first, then inner takes precedence
    expr_multi_decay = "ts_decay_linear(ts_decay_linear(X, 5), 10)"
    clean_multi, res_settings_multi = sanitize_ast_root_wrappers(
        expr_multi_decay, {"decay": 1}
    )
    assert clean_multi == "X"
    assert res_settings_multi["decay"] == 5


def test_preserve_group_neutralize_when_group_differs() -> None:
    """Test preserving group_neutralize when group differs (e.g. group="market" vs setting="SUBINDUSTRY")."""
    expr = "group_neutralize(close, market)"
    settings: dict[str, Any] = {"neutralization": "SUBINDUSTRY"}
    clean, res_settings = sanitize_ast_root_wrappers(expr, settings)
    assert clean == "group_neutralize(close, market)"
    assert res_settings["neutralization"] == "SUBINDUSTRY"

    # Preserving inner differing group in nested structure
    nested_differ = "group_neutralize(group_neutralize(close, market), subindustry)"
    clean_nd, res_nd = sanitize_ast_root_wrappers(nested_differ, settings)
    assert clean_nd == "group_neutralize(close, market)"


def test_strictly_preserve_inner_group_neutralize_subtrees() -> None:
    """Test strictly preserving inner subtrees: e.g. divide(group_neutralize(sales, sector), price)."""
    expr = "divide(group_neutralize(sales, sector), price)"
    settings: dict[str, Any] = {"neutralization": "SECTOR"}
    clean, res_settings = sanitize_ast_root_wrappers(expr, settings)
    assert clean == expr
    assert res_settings["neutralization"] == "SECTOR"


def test_strictly_preserve_inner_ts_decay_linear_subtrees() -> None:
    """Test strictly preserving ts_decay_linear inside subtrees: e.g. divide(ts_decay_linear(close, 5), open)."""
    expr = "divide(ts_decay_linear(close, 5), open)"
    settings: dict[str, Any] = {"decay": 10}
    clean, res_settings = sanitize_ast_root_wrappers(expr, settings)
    assert clean == expr
    assert (
        res_settings["decay"] == 10
    )  # Decay must NOT be overwritten by inner subtree!


def test_safe_fallback_on_invalid_or_empty() -> None:
    """Test safe fallback when expression is invalid or empty."""
    # Empty string
    clean_empty, s_empty = sanitize_ast_root_wrappers("", {"decay": 5})
    assert clean_empty == ""
    assert s_empty["decay"] == 5

    # Whitespace only
    clean_ws, s_ws = sanitize_ast_root_wrappers("   ", {"decay": 5})
    assert clean_ws == "   "

    # Syntax error / broken expression
    clean_err, s_err = sanitize_ast_root_wrappers(
        "group_neutralize(,", {"neutralization": "SUBINDUSTRY"}
    )
    assert clean_err == "group_neutralize(,"
    assert s_err["neutralization"] == "SUBINDUSTRY"

    # Unbalanced parentheses
    clean_unbal, _ = sanitize_ast_root_wrappers("(((((", {})
    assert clean_unbal == "((((("


def test_immutability_of_settings() -> None:
    """Test that original settings dictionary is never mutated in-place."""
    orig_settings: dict[str, Any] = {"neutralization": "SUBINDUSTRY", "decay": 4}
    copied_settings = copy.deepcopy(orig_settings)

    clean, new_settings = sanitize_ast_root_wrappers(
        "group_neutralize(ts_decay_linear(close, 10), subindustry)", orig_settings
    )
    assert new_settings["decay"] == 10
    assert orig_settings == copied_settings
    assert orig_settings["decay"] == 4


def test_compile_plan_preserves_root_wrappers() -> None:
    """Compilation validates without silently rewriting a planned signal."""
    from brain_research.agents.alpha_agent import AlphaAgent
    from brain_research.domain.alpha import default_catalog
    from brain_research.domain.models import ExperimentPlan, ExperimentType

    catalog = default_catalog()
    agent = AlphaAgent(generator=None, catalog=catalog)  # type: ignore[arg-type]

    plan = ExperimentPlan(
        plan_id="plan-test-1",
        hypothesis_id="hyp-1",
        objective="Test unwrapping",
        experiment_type=ExperimentType.INITIAL_ALPHA,
        proposed_expression="group_neutralize(rank(close), subindustry)",
        settings={"neutralization": "SUBINDUSTRY"},
    )
    candidate = agent.compile_plan(plan)
    assert candidate is not None
    assert candidate.expression == "group_neutralize(rank(close),subindustry)"


def test_mutate_alpha_on_failure_smoothing_group_neutralize_hygiene() -> None:
    """Test mutate_expression avoids combining group_neutralize with smoothing operators."""
    from brain_research.agents.alpha_agent import AlphaAgent
    from brain_research.domain.alpha import default_catalog

    catalog = default_catalog()
    agent = AlphaAgent(generator=None, catalog=catalog)  # type: ignore[arg-type]

    mutations = agent.mutate_expression(
        "rank(close)", rejection_reasons=["HIGH_TURNOVER"], limit=30
    )
    assert len(mutations) > 0
    for expr in mutations:
        assert "group_neutralize(ts_decay_linear(" not in expr
        assert "group_neutralize(ts_decay_exp_window(" not in expr
        assert "ts_decay_linear(group_neutralize(" not in expr
        assert "ts_decay_exp_window(group_neutralize(" not in expr


def test_generate_neutralization_variants_skips_redundant_setting() -> None:
    """Test generate_neutralization_variants skips group_neutralize matching the baseline neutralization setting."""
    from brain_research.domain.alpha import default_catalog
    from brain_research.domain.robustness import RobustnessSuite

    catalog = default_catalog()
    suite = RobustnessSuite(catalog=catalog, context={"neutralization": "SUBINDUSTRY"})

    cand = suite.compiler.compile(candidate_id="cand-base", expression="rank(close)")
    variants = suite.generate_neutralization_variants(
        cand,
        groups=["subindustry", "sector"],
        operator=["group_neutralize"],
    )
    variant_exprs = [v.expression for v in variants]
    assert "group_neutralize(rank(close),sector)" in variant_exprs
    assert "group_neutralize(rank(close), subindustry)" not in variant_exprs


def test_autonomous_simulation_preserves_validated_root_wrappers() -> None:
    """Both simulation boundaries preserve the validated signal and execution settings."""
    from unittest.mock import MagicMock

    from brain_research.domain.alpha import ExpressionCompiler, default_catalog
    from brain_research.domain.models import (
        ExecutionMode,
        ExternalOperationStatus,
        SimulationResult,
    )
    from brain_research.graph.autonomous import _browser_simulate, _screening_simulate
    from brain_research.graph.state import GraphStateModel

    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    cand = compiler.compile(
        candidate_id="cand-1", expression="ts_decay_linear(rank(close), 15)"
    )

    state_dict = GraphStateModel(
        run_id="run-1",
        iteration_id="iter-1",
        candidate=cand,
        candidate_batch=[cand],
        catalog=catalog,
    ).to_state()

    sim_res = SimulationResult(
        operation_key="op-1",
        candidate_id="cand-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 1.5, "turnover": 0.2},
    )
    mock_browser = MagicMock()
    mock_browser.simulate.return_value = sim_res
    mock_browser.simulate_batch.return_value = [sim_res]

    # Test _screening_simulate
    screen_node = _screening_simulate(mock_browser)
    screen_node(state_dict)

    screen_req = mock_browser.simulate.call_args[0][0]
    assert screen_req.expression == cand.expression
    assert screen_req.settings.get("decay") != 15

    # Test _browser_simulate
    sim_node = _browser_simulate(mock_browser)
    sim_node(state_dict)

    batch_reqs = mock_browser.simulate_batch.call_args[0][0]
    assert len(batch_reqs) == 1
    assert batch_reqs[0].expression == cand.expression
    assert batch_reqs[0].settings.get("decay") == state_dict["simulation_settings"].get("decay")


def test_robustness_service_sanitizes_before_simulation() -> None:
    """Test run_progressive_suite applies sanitize_ast_root_wrappers before creating SimulationRequest.

    Robustness decay variants wrap ts_decay_linear(expr, window) at expression level.
    Before calling browser.simulate(), run_progressive_suite MUST sanitize so that:
    - SimulationRequest.expression = inner expression (not wrapped)
    - SimulationRequest.settings["decay"] = window value
    This prevents double-decay (ts_decay_linear in expr + decay in settings).
    """
    from unittest.mock import MagicMock

    from brain_research.application.robustness import RobustnessService
    from brain_research.domain.alpha import ExpressionCompiler, default_catalog
    from brain_research.domain.models import (
        DEFAULT_SIMULATION_SETTINGS,
        ExecutionMode,
        ExternalOperationStatus,
        SimulationResult,
    )

    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    # Base candidate with a simple expression
    base_cand = compiler.compile(candidate_id="cand-rob-1", expression="rank(close)")

    # Base settings with decay=10
    base_settings: dict[str, Any] = dict(DEFAULT_SIMULATION_SETTINGS)
    base_settings["decay"] = 10
    base_settings["neutralization"] = "SUBINDUSTRY"

    # Mock browser - returns a valid result for all simulate calls
    def make_sim_result(cand_id: str) -> SimulationResult:
        return SimulationResult(
            operation_key=f"op-{cand_id}",
            candidate_id=cand_id,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.SIMULATED,
            metrics={"sharpe": 1.5, "turnover": 0.25, "fitness": 0.85},
        )

    mock_browser = MagicMock()
    mock_browser.simulate.side_effect = lambda req: make_sim_result(req.candidate_id)

    service = RobustnessService(catalog)
    # Run progressive suite with explicit decay windows so decay variants are generated
    report, experiments = service.run_progressive_suite(
        base_cand,
        mock_browser,
        base_sharpe=1.5,
        base_settings=base_settings,
        run_id="run-sanitize-test",
        iteration_id="iter-1",
        decay_windows=[15, 20],
    )

    # Verify all simulate calls had sanitized expressions (no ts_decay_linear at root)
    all_simulate_calls = mock_browser.simulate.call_args_list
    assert len(all_simulate_calls) > 0, "Expected at least one simulate call"

    for mock_call in all_simulate_calls:
        req = mock_call[0][0]
        # No root ts_decay_linear or group_neutralize wrapper should remain
        assert not req.expression.startswith("ts_decay_linear("), (
            f"Found double-decay (ts_decay_linear at root) in request: {req.expression!r}, "
            f"settings={req.settings}"
        )
        assert not req.expression.startswith(
            "group_neutralize(rank(close), subindustry)"
        ), f"Found double-neutralization at root: {req.expression!r}"


def test_robustness_service_decay_variant_settings_sync() -> None:
    """Test decay variant simulation syncs window to settings["decay"] via sanitize.

    When a decay variant ts_decay_linear(rank(close), 20) is generated and simulated,
    the SimulationRequest should have expression=rank(close) and settings["decay"]=20.
    """
    from unittest.mock import MagicMock

    from brain_research.application.robustness import RobustnessService
    from brain_research.domain.alpha import ExpressionCompiler, default_catalog
    from brain_research.domain.models import (
        DEFAULT_SIMULATION_SETTINGS,
        ExecutionMode,
        ExternalOperationStatus,
        SimulationResult,
    )

    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    base_cand = compiler.compile(
        candidate_id="cand-decay-sync", expression="rank(close)"
    )

    base_settings: dict[str, Any] = dict(DEFAULT_SIMULATION_SETTINGS)
    base_settings["decay"] = 10  # Base decay = 10

    seen_decay_windows: list[int] = []

    def capture_and_return(req: object) -> SimulationResult:
        from brain_research.domain.models import SimulationResult

        settings = getattr(req, "settings", {})
        decay_val = settings.get("decay")
        if decay_val is not None:
            seen_decay_windows.append(int(decay_val))
        return SimulationResult(
            operation_key=f"op-{getattr(req, 'candidate_id', 'x')}",
            candidate_id=getattr(req, "candidate_id", "x"),
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.SIMULATED,
            metrics={"sharpe": 1.5, "turnover": 0.25, "fitness": 0.85},
        )

    mock_browser = MagicMock()
    mock_browser.simulate.side_effect = capture_and_return

    service = RobustnessService(catalog)
    service.run_progressive_suite(
        base_cand,
        mock_browser,
        base_sharpe=1.5,
        base_settings=base_settings,
        run_id="run-decay-sync",
        iteration_id="iter-2",
        decay_windows=[20],  # Only test decay=20 variant
    )

    # After sanitization, the decay=20 variant should have settings["decay"]=20
    # NOT double-apply decay=10 from base_settings + ts_decay_linear(expr,20) in expression
    assert 20 in seen_decay_windows, (
        f"Expected decay=20 in simulation settings after sanitize, got: {seen_decay_windows}"
    )


def test_preserve_binary_multiplication_group_neutralize() -> None:
    """ADR 107: preserve group_neutralize inside mathematical binary operations."""
    expr = "(rank(close) + rank(volume)) * group_neutralize(returns, subindustry)"
    settings: dict[str, Any] = {"neutralization": "SUBINDUSTRY"}
    clean, res_settings = sanitize_ast_root_wrappers(expr, settings)
    assert clean == expr
    assert res_settings["neutralization"] == "SUBINDUSTRY"


def test_preserve_binary_addition_group_neutralize() -> None:
    """ADR 107: preserve multiple group_neutralize inside binary addition expression."""
    expr = "group_neutralize(sales, subindustry) + group_neutralize(cash, subindustry)"
    settings: dict[str, Any] = {"neutralization": "SUBINDUSTRY"}
    clean, res_settings = sanitize_ast_root_wrappers(expr, settings)
    assert clean == expr
    assert res_settings["neutralization"] == "SUBINDUSTRY"


def test_preserve_binary_subtraction_ts_decay_linear() -> None:
    """ADR 107: preserve ts_decay_linear inside subtraction and keep settings['decay']."""
    expr = "(close - ts_decay_linear(open, 10))"
    settings: dict[str, Any] = {"decay": 4}
    clean, res_settings = sanitize_ast_root_wrappers(expr, settings)
    assert clean == expr
    assert res_settings["decay"] == 4


def test_preserve_mixed_groups_in_binary_op() -> None:
    """ADR 107: preserve group_neutralize within binary operations."""
    expr = "group_neutralize(sales, sector) + group_neutralize(cash, subindustry)"
    settings: dict[str, Any] = {"neutralization": "SUBINDUSTRY"}
    clean, res_settings = sanitize_ast_root_wrappers(expr, settings)
    assert clean == expr
    assert res_settings["neutralization"] == "SUBINDUSTRY"


def test_root_spine_decay_unwrapped_while_internal_decay_preserved() -> None:
    """ADR 107: root ts_decay_linear unwraps and sets settings['decay'], while internal decay is strictly preserved."""
    expr = "ts_decay_linear(multiply(group_rank(close, sector), ts_decay_linear(ts_zscore(returns, 20), 10)), 15)"
    settings: dict[str, Any] = {"decay": 5}
    clean, res_settings = sanitize_ast_root_wrappers(expr, settings)
    assert (
        clean
        == "multiply(group_rank(close, sector), ts_decay_linear(ts_zscore(returns, 20), 10))"
    )
    assert res_settings["decay"] == 15
