"""Unit tests for Phase 1.6: Benchmark Integrity Hardening & Cross-Process Determinism."""

from __future__ import annotations

import gc
import json
import subprocess
import sys

import pytest

from brain_research.benchmark.adapter import (
    create_benchmark_environment,
)
from brain_research.benchmark.agents import RandomSearchAgent
from brain_research.benchmark.landscape import SyntheticAlphaLandscape
from brain_research.benchmark.metrics import BenchmarkMetricsCalculator
from brain_research.benchmark.scenarios import DynamicRandomizedScenario
from brain_research.domain.models import DEFAULT_SIMULATION_SETTINGS, SimulationRequest

pytestmark = pytest.mark.slow


class TestPhase16Hardening:
    """Test suite verifying architecture isolation and cross-process determinism."""

    def test_benchmark_environment_encapsulates_hidden_landscape(self) -> None:
        """Verify BenchmarkEnvironment object graph contains NO direct reference to landscape or scenario."""
        scen = DynamicRandomizedScenario(seed=42)
        landscape = SyntheticAlphaLandscape(seed=42, scenario=scen)
        env, sink = create_benchmark_environment(landscape, budget=10)

        # Direct attribute checks
        assert not hasattr(env, "landscape")
        assert not hasattr(env, "scenario")
        assert not hasattr(env, "_landscape")
        assert not hasattr(env, "_scenario")

        # Object graph referents check via gc
        referents = gc.get_referents(env)
        has_scenario_referent = any(
            isinstance(r, DynamicRandomizedScenario)
            or isinstance(r, SyntheticAlphaLandscape)
            for r in referents
        )
        assert not has_scenario_referent

    def test_public_simulation_history_contains_no_ground_truth(self) -> None:
        """Verify public simulation_history contains ONLY public metrics and NO true_sharpe or evaluation object."""
        scen = DynamicRandomizedScenario(seed=100)
        landscape = SyntheticAlphaLandscape(seed=100, scenario=scen)
        env, sink = create_benchmark_environment(landscape, budget=5)

        req = SimulationRequest(
            operation_key="op_public_test",
            candidate_id="cand_public_test",
            expression="ts_rank(close, 5)",
            settings=DEFAULT_SIMULATION_SETTINGS,
        )
        res = env.simulate(req)

        assert res.metrics is not None
        assert "sharpe" in res.metrics
        assert "true_sharpe" not in res.metrics

        public_rec = env.simulation_history[-1]
        assert "evaluation" not in public_rec
        assert "true_sharpe" not in public_rec
        assert "is_lucky" not in public_rec
        assert "is_robustness" in public_rec
        assert "metrics" in public_rec

    def test_agent_runs_successfully_via_benchmark_environment(self) -> None:
        """Verify benchmark search agents can execute using BenchmarkEnvironment directly."""
        scen = DynamicRandomizedScenario(seed=777)
        landscape = SyntheticAlphaLandscape(seed=777, scenario=scen)
        env, sink = create_benchmark_environment(landscape, budget=5)

        agent = RandomSearchAgent()
        res = agent.run(env, budget=5)

        assert res.simulations_conducted <= 5
        assert len(res.simulated_candidates) > 0

    def test_ground_truth_audit_sink_records_post_hoc(self) -> None:
        """Verify GroundTruthAuditSink captures evaluation post-hoc for metrics calculator."""
        scen = DynamicRandomizedScenario(seed=888)
        landscape = SyntheticAlphaLandscape(seed=888, scenario=scen)
        env, sink = create_benchmark_environment(landscape, budget=5)

        agent = RandomSearchAgent()
        res = agent.run(env, budget=5)

        assert len(sink.audit_records) == res.simulations_conducted
        for rec in sink.audit_records:
            assert "evaluation" in rec
            assert hasattr(rec["evaluation"], "true_sharpe")

        calc = BenchmarkMetricsCalculator(landscape)
        report = calc.calculate_metrics(res, seed=888, audit_sink=sink)
        assert report.simulations_conducted == res.simulations_conducted

    def test_cross_process_determinism(self) -> None:
        """Verify identical seed + expression in separate Python subprocesses yields identical results."""
        code = (
            "import json; "
            "from brain_research.benchmark.scenarios import DynamicRandomizedScenario; "
            "scen = DynamicRandomizedScenario(seed=12345); "
            "ev = scen.evaluate_expression('ts_rank(close, 10)'); "
            "print(json.dumps({'obs': ev.observed_sharpe, 'true': ev.true_sharpe}))"
        )

        res1 = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            check=True,
        )
        res2 = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            check=True,
        )

        data1 = json.loads(res1.stdout.strip())
        data2 = json.loads(res2.stdout.strip())

        assert data1["obs"] == data2["obs"]
        assert data1["true"] == data2["true"]
