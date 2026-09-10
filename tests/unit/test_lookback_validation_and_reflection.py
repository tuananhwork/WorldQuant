"""Unit tests for lookback parameter validation on AST and error reflection loop."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.generation import (
    build_remediation_feedback,
    synthesize_remediation_directives,
)
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.models import ResearchClaim, ResearchPacket


def test_ts_regression_lag_zero_passes() -> None:
    compiler = ExpressionCompiler(default_catalog())
    validation = compiler.validate("ts_regression(returns, adv20, 15, 0)")
    assert validation.valid
    assert not any(e.rule_code == "SEMANTIC_LOOKBACK_POSITIVE_REQUIRED" for e in validation.error_details)


def test_scalar_clamp_on_normalized_signal_is_rejected() -> None:
    compiler = ExpressionCompiler(default_catalog())

    validation = compiler.validate("max(if_else(greater(returns, 0), ts_zscore(close, 20), group_zscore(volume, sector)), 20)")

    assert not validation.valid
    assert any(
        detail.rule_code == "SEMANTIC_SCALAR_CLAMP_NORMALIZED_SIGNAL"
        for detail in validation.error_details
    )


def test_ts_regression_lag_positive_passes() -> None:
    compiler = ExpressionCompiler(default_catalog())
    validation = compiler.validate("ts_regression(returns, adv20, 15, 1)")
    assert validation.valid
    assert not any(e.rule_code == "SEMANTIC_LOOKBACK_POSITIVE_REQUIRED" for e in validation.error_details)


def test_ts_regression_d_zero_fails_lookback_check() -> None:
    compiler = ExpressionCompiler(default_catalog())
    validation = compiler.validate("ts_regression(returns, adv20, 0, 1)")
    assert not validation.valid
    assert any(e.rule_code == "SEMANTIC_LOOKBACK_POSITIVE_REQUIRED" for e in validation.error_details)


def test_ts_mean_lookback_zero_fails() -> None:
    compiler = ExpressionCompiler(default_catalog())
    validation = compiler.validate("ts_mean(close, 0)")
    assert not validation.valid
    assert any(e.rule_code == "SEMANTIC_LOOKBACK_POSITIVE_REQUIRED" for e in validation.error_details)


def test_ts_decay_linear_negative_fails() -> None:
    compiler = ExpressionCompiler(default_catalog())
    validation = compiler.validate("ts_decay_linear(close, -5)")
    assert not validation.valid
    assert any(e.rule_code == "SEMANTIC_LOOKBACK_POSITIVE_REQUIRED" for e in validation.error_details)


def test_ts_corr_lookback_zero_fails() -> None:
    compiler = ExpressionCompiler(default_catalog())
    validation = compiler.validate("ts_corr(returns, adv20, 0)")
    assert not validation.valid
    assert any(e.rule_code == "SEMANTIC_LOOKBACK_POSITIVE_REQUIRED" for e in validation.error_details)


def test_trade_when_positive_numeric_exit_fails() -> None:
    compiler = ExpressionCompiler(default_catalog())
    validation = compiler.validate("trade_when(greater(close, open), returns, 20)")
    assert not validation.valid
    assert any(e.rule_code == "SEMANTIC_TRADE_WHEN_INVALID_EXIT" for e in validation.error_details)


def test_trade_when_exit_negative_one_allowed() -> None:
    compiler = ExpressionCompiler(default_catalog())
    validation = compiler.validate("trade_when(greater(close, open), returns, -1)")
    assert not any(e.rule_code == "SEMANTIC_LOOKBACK_POSITIVE_REQUIRED" for e in validation.error_details)


def test_synthesize_remediation_directives_lookback_and_event() -> None:
    raw_errors = [
        'Simulation failed: Got invalid value "0" for attribute "lookback", should be a positive integer',
        "Operator 'ts_mean' does not support event inputs",
    ]
    directives = synthesize_remediation_directives(raw_errors)
    assert len(directives) == 2
    assert "All lookback, window, and lag parameters (e.g., in 'ts_regression', 'ts_mean') must be positive integers (>= 1). Never pass 0 as lookback or lag." in directives
    assert "Event-type fields cannot be passed directly to time-series or cross-sectional operators. Wrap event fields with 'ts_backfill(field, lookback)' before downstream processing." in directives


def test_build_remediation_feedback_with_lookback_reflection() -> None:
    feedback = build_remediation_feedback(
        reflection_directives=['Got invalid value "0" for attribute "lookback", should be a positive integer']
    )
    assert "STRUCTURAL REMEDIATION DIRECTIVES FROM PRIOR EXPERIMENTS:" in feedback
    assert "All lookback, window, and lag parameters (e.g., in 'ts_regression', 'ts_mean') must be positive integers (>= 1). Never pass 0 as lookback or lag." in feedback


def test_build_remediation_feedback_with_event_reflection() -> None:
    feedback = build_remediation_feedback(
        reflection_directives=["does not support event inputs"]
    )
    assert "STRUCTURAL REMEDIATION DIRECTIVES FROM PRIOR EXPERIMENTS:" in feedback
    assert "Event-type fields cannot be passed directly to time-series or cross-sectional operators. Wrap event fields with 'ts_backfill(field, lookback)' before downstream processing." in feedback


def test_build_remediation_feedback_with_raw_simulation_errors() -> None:
    feedback = build_remediation_feedback(
        simulation_errors=[
            'Got invalid value "0" for attribute "lookback", should be a positive integer',
            "does not support event inputs",
        ]
    )
    assert "All lookback, window, and lag parameters (e.g., in 'ts_regression', 'ts_mean') must be positive integers (>= 1). Never pass 0 as lookback or lag." in feedback
    assert "Event-type fields cannot be passed directly to time-series or cross-sectional operators. Wrap event fields with 'ts_backfill(field, lookback)' before downstream processing." in feedback


def test_alpha_agent_generate_synthesizes_reflection_directives() -> None:
    mock_generator = MagicMock()
    mock_generator.generate.return_value = MagicMock()
    agent = AlphaAgent(mock_generator)

    packet = ResearchPacket(
        packet_id="test-packet-1",
        source_manifest=["src-1"],
        claims=[
            ResearchClaim(
                claim_id="claim-test-1",
                text="Test research claim for reflection test.",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        created_at=datetime.now(timezone.utc),
        hypothesis="test hypothesis",
    )
    raw_directives = ['Got invalid value "0" for attribute "lookback", should be a positive integer']
    agent.generate(packet, reflection_directives=raw_directives)

    mock_generator.generate.assert_called_once()
    called_directives = mock_generator.generate.call_args.kwargs.get("reflection_directives")
    assert called_directives is not None
    assert "All lookback, window, and lag parameters (e.g., in 'ts_regression', 'ts_mean') must be positive integers (>= 1). Never pass 0 as lookback or lag." in called_directives
