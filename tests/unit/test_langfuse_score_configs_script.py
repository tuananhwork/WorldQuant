"""The score-config plan must cover every score name the tracer emits (ADR-222)."""

from __future__ import annotations

from brain_research.application import tracing_names as names
from scripts.langfuse_score_configs import desired_score_configs, missing_configs


def test_every_numeric_and_verdict_score_has_a_config() -> None:
    configured = {c["name"] for c in desired_score_configs()}
    evaluate_scores = {
        names.SCORE_VERDICT,
        names.SCORE_SHARPE,
        names.SCORE_FITNESS,
        names.SCORE_TURNOVER,
        names.SCORE_MARGIN,
        names.SCORE_MAX_DRAWDOWN,
        names.SCORE_RETURNS,
        names.SCORE_COMPOSITE,
        names.SCORE_SELF_CORRELATION,
    }
    optimizer_scores = {
        names.stage_score_name(names.SCORE_STAGE_OPTIMIZER, n)
        for n in evaluate_scores - {names.SCORE_SELF_CORRELATION}
    } | {
        names.stage_score_name(names.SCORE_STAGE_OPTIMIZER, names.SCORE_OPTIMIZER_WINNER)
    }
    cycle_scores = {names.SCORE_CYCLE_IS_PASSES, names.SCORE_CYCLE_BEST_SHARPE}
    assert evaluate_scores | optimizer_scores | cycle_scores <= configured


def test_configs_are_unique_and_typed() -> None:
    configs = desired_score_configs()
    assert len({c["name"] for c in configs}) == len(configs)
    for config in configs:
        assert config["dataType"] in {"NUMERIC", "CATEGORICAL"}
        if config["dataType"] == "CATEGORICAL":
            assert {c["label"] for c in config["categories"]} == {"PASSED", "REJECTED"}


def test_missing_configs_skips_existing_names() -> None:
    todo = missing_configs({"sharpe_ratio", "evaluation_verdict"})
    todo_names = {c["name"] for c in todo}
    assert "sharpe_ratio" not in todo_names
    assert "evaluation_verdict" not in todo_names
    assert "fitness" in todo_names
