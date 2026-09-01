"""Acceptance tests for Holdout Generalization Validation suite and report generation."""

from __future__ import annotations

import pytest

from brain_research.benchmark.agents import FROZEN_STRATEGY_FINGERPRINT
from brain_research.benchmark.protocol import PreRegisteredProtocol
from brain_research.benchmark.report import (
    HoldoutValidationReport,
    ScientificVerdict,
)
from brain_research.benchmark.runner import BenchmarkRunner


@pytest.mark.slow
def test_holdout_validation_suite_acceptance() -> None:
    """Benchmark runner executes pre-registered holdout validation suite and generates full report."""
    runner = BenchmarkRunner()

    # Pre-registered protocol subset for fast acceptance test
    protocol = PreRegisteredProtocol(
        budgets=[5],
        seeds=[42],
        development_scenarios=["MOMENTUM_FRIENDLY"],
        holdout_scenarios=["DELAYED_SIGNAL_EMERGENCE"],
    )

    val_report = runner.run_holdout_validation_suite(
        protocol=protocol, fast_acceptance=True
    )

    assert isinstance(val_report, HoldoutValidationReport)
    assert val_report.strategy_fingerprint == FROZEN_STRATEGY_FINGERPRINT
    assert isinstance(val_report.verdict, ScientificVerdict)
    assert len(val_report.generalization_gaps) >= 1

    markdown_text = val_report.to_markdown()
    assert (
        "# Holdout Generalization Validation & Empirical Audit Report" in markdown_text
    )
    assert (
        f"**Strategy Version / Fingerprint**: `{FROZEN_STRATEGY_FINGERPRINT}`"
        in markdown_text
    )
    assert "## 3. Generalization Gap Analysis" in markdown_text
    assert "## 5. Memory Counterfactual Evaluation" in markdown_text
    assert "## 6. Full Component Ablation" in markdown_text
    assert "## 7. Failure Taxonomy & Generalization Analysis" in markdown_text

    json_dict = val_report.to_dict()
    assert json_dict["strategy_fingerprint"] == FROZEN_STRATEGY_FINGERPRINT
    assert json_dict["verdict"] in [v.value for v in ScientificVerdict]
