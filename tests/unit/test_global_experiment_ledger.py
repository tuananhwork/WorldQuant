"""Unit tests for the Global Experiment Ledger and trial accounting."""

from __future__ import annotations

import tempfile
from datetime import datetime
from pathlib import Path

from brain_research.config import Settings
from brain_research.domain.ledger import (
    GlobalExperimentLedger,
    GlobalLedgerReport,
    LedgerEntry,
    LedgerEventType,
    TrialAccountingMethod,
    TrialAccountingPolicy,
)
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    CandidateStatus,
    EvaluationDecision,
    ExperimentDecision,
    ExperimentType,
    SimulationResult,
)
from brain_research.domain.robustness import (
    DeflatedSharpeCalculator,
    RobustnessAnalyzer,
    RobustnessTestType,
)
from brain_research.persistence.runtime import (
    DomainStateRepository,
    create_runtime_engine,
    initialize_database,
)


def test_ledger_event_tracking_and_diagnostics() -> None:
    """Verify that ledger records the funnel events and computes diagnostics."""
    ledger = GlobalExperimentLedger()

    # 1. Run start
    ledger.record_event(
        LedgerEntry(
            entry_id="e1",
            run_id="run-101",
            event_type=LedgerEventType.RUN_STARTED,
        )
    )

    # 2. Hypotheses
    ledger.record_event(
        LedgerEntry(
            entry_id="e2",
            run_id="run-101",
            event_type=LedgerEventType.HYPOTHESIS_GENERATED,
            hypothesis_id="h1",
            metadata={"title": "Momentum reversion in Tech"},
        )
    )

    # 3. Candidate generations
    for i in range(5):
        ledger.record_event(
            LedgerEntry(
                entry_id=f"e_gen_{i}",
                run_id="run-101",
                event_type=LedgerEventType.CANDIDATE_GENERATED,
                candidate_id=f"c_{i}",
                expression=f"ts_rank(close, {10 + i * 5})",
                fingerprint=f"fp_{i}",
                factor_family="MOMENTUM",
            )
        )

    # 4. Compilations and Duplicates
    ledger.record_event(
        LedgerEntry(
            entry_id="e_dup",
            run_id="run-101",
            event_type=LedgerEventType.CANDIDATE_DUPLICATE,
            candidate_id="c_dup",
            expression="ts_rank(close, 10)",
            fingerprint="fp_0",
            factor_family="MOMENTUM",
        )
    )

    # 5. Simulations (3 success, 1 failure)
    for i in range(3):
        ledger.record_event(
            LedgerEntry(
                entry_id=f"e_sim_{i}",
                run_id="run-101",
                event_type=LedgerEventType.SIMULATION_COMPLETED,
                candidate_id=f"c_{i}",
                metrics={"sharpe": 1.5 + 0.1 * i, "turnover": 0.15},
                universe="TOP3000",
                region="USA",
            )
        )
    ledger.record_event(
        LedgerEntry(
            entry_id="e_sim_fail",
            run_id="run-101",
            event_type=LedgerEventType.SIMULATION_FAILED,
            candidate_id="c_3",
            rejection_reasons=["LOW_SHARPE"],
            universe="TOP3000",
            region="USA",
        )
    )

    # 6. Promotion
    ledger.record_event(
        LedgerEntry(
            entry_id="e_prom",
            run_id="run-101",
            event_type=LedgerEventType.CANDIDATE_PROMOTED,
            candidate_id="c_0",
            metrics={"sharpe": 1.7},
        )
    )

    diag = ledger.compute_diagnostics()
    assert diag.total_runs == 1
    assert diag.funnel_counts["raw_generated"] == 5
    assert diag.funnel_counts["simulations_completed"] == 3
    assert diag.funnel_counts["simulations_failed"] == 1
    assert diag.funnel_counts["promoted"] == 1
    assert diag.duplicate_rate > 0.0
    assert "MOMENTUM" in diag.factor_family_saturation


def test_hierarchical_trial_accounting_methods() -> None:
    """Verify raw, unique, simulated, and effective trial count calculations."""
    ledger = GlobalExperimentLedger()

    # Generate 10 entries across 2 factor themes
    for i in range(6):
        ledger.record_event(
            LedgerEntry(
                entry_id=f"mom_{i}",
                run_id="run-1",
                event_type=LedgerEventType.CANDIDATE_GENERATED,
                candidate_id=f"cand_mom_{i}",
                expression=f"ts_rank(close, {10+i})",
                fingerprint=f"fp_mom_{i}",
                factor_family="MOMENTUM",
            )
        )
    for i in range(4):
        ledger.record_event(
            LedgerEntry(
                entry_id=f"rev_{i}",
                run_id="run-1",
                event_type=LedgerEventType.CANDIDATE_GENERATED,
                candidate_id=f"cand_rev_{i}",
                expression=f"ts_zscore(returns, {5+i})",
                fingerprint=f"fp_rev_{i}",
                factor_family="REVERSION",
            )
        )

    # 3 completed simulations
    for i in range(3):
        ledger.record_event(
            LedgerEntry(
                entry_id=f"sim_{i}",
                run_id="run-1",
                event_type=LedgerEventType.SIMULATION_COMPLETED,
                candidate_id=f"cand_mom_{i}",
                metrics={"sharpe": 1.2 + i * 0.1},
            )
        )

    # Policy 1: RAW_ATTEMPTS
    p_raw = TrialAccountingPolicy(method=TrialAccountingMethod.RAW_ATTEMPTS)
    res_raw = ledger.compute_trial_accounting(p_raw)
    assert res_raw.raw_attempts == 10
    assert res_raw.effective_trials == 10

    # Policy 2: UNIQUE_CANDIDATES
    p_uniq = TrialAccountingPolicy(method=TrialAccountingMethod.UNIQUE_CANDIDATES)
    res_uniq = ledger.compute_trial_accounting(p_uniq)
    assert res_uniq.unique_candidates == 10
    assert res_uniq.effective_trials == 10

    # Policy 3: SIMULATED_TRIALS
    p_sim = TrialAccountingPolicy(method=TrialAccountingMethod.SIMULATED_TRIALS)
    res_sim = ledger.compute_trial_accounting(p_sim)
    assert res_sim.simulation_trials == 3
    assert res_sim.effective_trials == 3

    # Policy 4: CONSERVATIVE_ADAPTIVE (family correlation + exploitation penalty)
    p_adapt = TrialAccountingPolicy(
        method=TrialAccountingMethod.CONSERVATIVE_ADAPTIVE,
        default_intra_family_correlation=0.30,
        adaptive_search_penalty_multiplier=1.2,
    )
    res_adapt = ledger.compute_trial_accounting(p_adapt)
    assert res_adapt.effective_trials >= 8


def test_dsr_consuming_global_ledger_evidence() -> None:
    """Verify DSR calculation consumes cross-run evidence from Global Experiment Ledger."""
    ledger = GlobalExperimentLedger()

    # Populate ledger with 50 completed simulations across prior runs
    for i in range(50):
        ledger.record_event(
            LedgerEntry(
                entry_id=f"hist_{i}",
                run_id=f"run-{i // 10}",
                event_type=LedgerEventType.SIMULATION_COMPLETED,
                candidate_id=f"hist_cand_{i}",
                expression=f"ts_rank(close, {5 + i})",
                metrics={"sharpe": 0.5 + 0.05 * (i % 15)},
            )
        )

    # Compute DSR with global ledger vs isolated batch
    report = DeflatedSharpeCalculator.compute_dsr_with_ledger(
        observed_sharpe=1.35,
        ledger=ledger,
        candidate_id="cand-target",
    )

    assert report.historical_sharpe_count == 50
    assert report.trial_accounting.effective_trials > 1
    assert 0.0 <= report.deflated_sharpe_ratio <= 1.0
    assert len(report.statistical_limitations) >= 3


def test_durability_across_persistence_runs() -> None:
    """Verify ledger persistence across database restart / reconnect."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test_ledger.db"
        settings = Settings(database_url=f"sqlite:///{db_path}")

        engine1 = create_runtime_engine(settings)
        initialize_database(engine1)
        repo1 = DomainStateRepository(engine1)

        # Record events in repo1
        e1 = LedgerEntry(
            entry_id="dur-1",
            run_id="run-a",
            event_type=LedgerEventType.HYPOTHESIS_GENERATED,
            hypothesis_id="h-dur",
        )
        e2 = LedgerEntry(
            entry_id="dur-2",
            run_id="run-a",
            event_type=LedgerEventType.CANDIDATE_COMPILED,
            candidate_id="c-dur",
            expression="rank(close)",
            fingerprint="fp-dur",
            factor_family="MOMENTUM",
        )
        repo1.save_ledger_entry(e1)
        repo1.save_ledger_entry(e2)

        # Connect new engine/repository (simulating process restart)
        engine2 = create_runtime_engine(settings)
        repo2 = DomainStateRepository(engine2)

        reloaded_ledger = repo2.load_global_ledger()
        assert len(reloaded_ledger.entries) == 2
        entry_ids = {e.entry_id for e in reloaded_ledger.entries}
        assert "dur-1" in entry_ids
        assert "dur-2" in entry_ids


def test_robustness_analyzer_with_ledger_integration() -> None:
    """Verify RobustnessAnalyzer integrates GlobalExperimentLedger in reports."""
    analyzer = RobustnessAnalyzer()

    cand_id = "cand-rob-test"
    base_expr = "ts_rank(close, 20)"

    exps = [
        CandidateExperiment(
            experiment_id="e1",
            hypothesis_id="h1",
            candidate=AlphaCandidate(
                candidate_id=f"{cand_id}-d3",
                expression="ts_decay_linear(ts_rank(close, 20), 3)",
                fingerprint="fp-d3",
            ),
            metrics={"sharpe": 1.6, "turnover": 0.15},
            evaluation=EvaluationDecision(
                candidate_id=f"{cand_id}-d3",
                passed=True,
                policy_version="v1",
                scorecard={"sharpe": 1.6},
            ),
        ),
        CandidateExperiment(
            experiment_id="e2",
            hypothesis_id="h1",
            candidate=AlphaCandidate(
                candidate_id=f"{cand_id}-d5",
                expression="ts_decay_linear(ts_rank(close, 20), 5)",
                fingerprint="fp-d5",
            ),
            metrics={"sharpe": 1.5, "turnover": 0.14},
            evaluation=EvaluationDecision(
                candidate_id=f"{cand_id}-d5",
                passed=True,
                policy_version="v1",
                scorecard={"sharpe": 1.5},
            ),
        ),
    ]

    ledger = GlobalExperimentLedger()

    report = analyzer.analyze(
        candidate_id=cand_id,
        base_expression=base_expr,
        test_type=RobustnessTestType.DECAY,
        experiments=exps,
        ledger=ledger,
    )

    assert report.passed is True
    assert report.global_ledger_report is not None
    assert report.effective_trials >= 1
    assert "N_eff" in report.summary
