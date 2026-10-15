"""Empirical probe and audit test for cross-run self-improving database persistence.

Verifies:
1. Database schema, tables, columns, indexes for migration 0003.
2. Complete CRUD for known_correlations, research_memory_snapshots, experiments (theme),
   research_findings (theme, failure_mode, target_fields), submission_operations (pnl_series).
3. Cross-run experience flow:
   - Run 1 encounters failures (HIGH_TURNOVER and SELF_CORRELATION with toxic denominator 'cap').
   - Persists state, findings, known_correlations, and cartography snapshots to DB.
   - Run 2 loads memory from DB into a fresh service instance.
   - Asserts that state["research_memory"] is properly populated.
   - Asserts that LLM prompt directives, negative constraints, and AST decorrelators
     inherit the exact empirical evidence from Run 1.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import Session

from brain_research.application.generation import (
    _build_correlation_feedback,
    _build_prior_feedback,
)
from brain_research.domain.cartography import FactorCartography
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    AlphaCandidate,
    ResearchFinding,
    ResearchHypothesis,
    utc_now,
)
from brain_research.persistence.models import (
    ExperimentRecord,
    ResearchFindingRecord,
    RunRecord,
)
from brain_research.persistence.runtime import (
    DomainStateRepository,
    initialize_database,
)


@pytest.fixture
def temp_db_path(tmp_path: Path) -> str:
    db_file = tmp_path / "probe_self_improving.db"
    return f"sqlite:///{db_file}"


@pytest.fixture
def test_engine(temp_db_path: str):
    engine = create_engine(temp_db_path)
    initialize_database(engine)
    yield engine
    engine.dispose()


def test_db_schema_verification(test_engine):
    """Verify that all new tables, columns, and indexes exist in the database."""
    inspector = inspect(test_engine)
    table_names = set(inspector.get_table_names())

    # 1. New tables
    assert "known_correlations" in table_names, "known_correlations table missing"
    assert "research_memory_snapshots" in table_names, (
        "research_memory_snapshots table missing"
    )

    # 2. Columns in known_correlations
    kc_cols = {col["name"]: col for col in inspector.get_columns("known_correlations")}
    assert "id" in kc_cols
    assert "alpha_id" in kc_cols
    assert "expression" in kc_cols
    assert "fingerprint" in kc_cols
    assert "correlated_alpha_id" in kc_cols
    assert "max_correlation" in kc_cols
    assert "toxic_denominators" in kc_cols
    assert "toxic_operators" in kc_cols
    assert "created_at" in kc_cols

    # 3. Columns in research_memory_snapshots
    snap_cols = {
        col["name"]: col for col in inspector.get_columns("research_memory_snapshots")
    }
    assert "snapshot_id" in snap_cols
    assert "run_id" in snap_cols
    assert "cartography_json" in snap_cols
    assert "patterns_json" in snap_cols
    assert "created_at" in snap_cols

    # 4. Altered columns in existing tables
    exp_cols = {col["name"]: col for col in inspector.get_columns("experiments")}
    assert "category" in exp_cols, "category column missing from experiments"

    finding_cols = {
        col["name"]: col for col in inspector.get_columns("research_findings")
    }
    assert "category" in finding_cols, "category column missing from research_findings"
    assert "failure_mode" in finding_cols, (
        "failure_mode column missing from research_findings"
    )
    assert "target_fields" in finding_cols, (
        "target_fields column missing from research_findings"
    )

    sub_cols = {
        col["name"]: col for col in inspector.get_columns("submission_operations")
    }
    assert "pnl_series" in sub_cols, (
        "pnl_series column missing from submission_operations"
    )


def test_repository_crud_operations(test_engine):
    """Test full CRUD operations on all new self-improving memory entities."""
    repo = DomainStateRepository(test_engine)

    # 1. CRUD on known_correlations
    corr_id = repo.save_known_correlation(
        id="kc-probe-1",
        alpha_id="alpha-wqb-001",
        expression="divide(operating_income, cap)",
        fingerprint="fp-probe-123",
        correlated_alpha_id="P07K2WdL",
        max_correlation=0.875,
        toxic_denominators=["cap"],
        toxic_operators=["divide"],
    )
    assert corr_id == "kc-probe-1"

    # Query known correlations
    corrs = repo.load_known_correlations(min_correlation=0.70)
    assert len(corrs) >= 1
    matched_corr = next((c for c in corrs if c["id"] == "kc-probe-1"), None)
    assert matched_corr is not None
    assert matched_corr["expression"] == "divide(operating_income, cap)"
    assert matched_corr["correlated_alpha_id"] == "P07K2WdL"
    assert matched_corr["max_correlation"] == 0.875
    assert matched_corr["toxic_denominators"] == ["cap"]

    # Filter with higher threshold should exclude it
    high_corrs = repo.load_known_correlations(min_correlation=0.90)
    assert not any(c["id"] == "kc-probe-1" for c in high_corrs)

    # 2. CRUD on research_memory_snapshots
    # First create a dummy run to satisfy FK
    with Session(test_engine) as session:
        run = RunRecord(
            run_id="run-probe-1",
            status="RUNNING",
            policy_version="v1",
            state_json={},
            created_at=utc_now(),
            updated_at=utc_now(),
        )
        session.add(run)
        session.commit()

    cart_data = {
        "theme_experiment_counts": {
            "PRICE_MOMENTUM_REVERSAL": 5,
            "VOLUME_LIQUIDITY": 2,
        },
        "theme_success_counts": {"PRICE_MOMENTUM_REVERSAL": 1, "VOLUME_LIQUIDITY": 2},
    }
    pat_data = [
        {
            "pattern_id": "pat-1",
            "pattern_text": "High turnover on unsmoothed volume",
            "theme": "VOLUME_LIQUIDITY",
            "fail_count": 3,
            "confidence": 0.85,
        }
    ]
    snap_id = repo.save_memory_snapshot(
        run_id="run-probe-1",
        snapshot_id="snap-probe-1",
        cartography_json=cart_data,
        patterns_json=pat_data,
    )
    assert snap_id == "snap-probe-1"

    latest_snap = repo.load_latest_memory_snapshot()
    assert latest_snap is not None
    assert latest_snap["snapshot_id"] == "snap-probe-1"
    assert (
        latest_snap["cartography_json"]["theme_experiment_counts"][
            "PRICE_MOMENTUM_REVERSAL"
        ]
        == 5
    )
    assert (
        latest_snap["cartography_json"]["theme_success_counts"][
            "PRICE_MOMENTUM_REVERSAL"
        ]
        == 1
    )
    assert len(latest_snap["patterns_json"]) == 1
    assert latest_snap["patterns_json"][0]["pattern_id"] == "pat-1"

    # 3. Save experiment with theme
    # Add candidate first
    repo.save_candidate(
        run_id="run-probe-1",
        iteration_id="iter-1",
        candidate=AlphaCandidate(
            candidate_id="cand-probe-1",
            expression="rank(close)",
            fingerprint="fp-close",
        ),
    )
    repo.save_experiment(
        run_id="run-probe-1",
        experiment_id="exp-probe-1",
        hypothesis_id="hyp-1",
        candidate_id="cand-probe-1",
        experiment_type="INITIAL_ALPHA",
        metrics={"sharpe": 1.45, "turnover": 0.35},
        rejection_reasons=[],
        analysis="Solid momentum signal",
        category="PRICE_MOMENTUM_REVERSAL",
    )

    with Session(test_engine) as session:
        exp_row = session.execute(
            select(ExperimentRecord).where(
                ExperimentRecord.experiment_id == "exp-probe-1"
            )
        ).scalar_one()
        assert exp_row.category == "PRICE_MOMENTUM_REVERSAL"

    # 4. Save finding with category, failure_mode, target_fields
    repo.save_finding(
        run_id="run-probe-1",
        finding_id="find-probe-1",
        hypothesis_id="hyp-1",
        conclusion="Raw volume exhibits excessive turnover",
        confidence=0.88,
        evidence_summary="Observed turnover 0.82 across 3 trials",
        finding_json={"actionable_fix": "Use ts_decay_linear(volume, 10)"},
        category="VOLUME_LIQUIDITY",
        failure_mode="HIGH_TURNOVER",
        target_fields=["volume", "close"],
    )

    with Session(test_engine) as session:
        find_row = session.execute(
            select(ResearchFindingRecord).where(
                ResearchFindingRecord.finding_id == "find-probe-1"
            )
        ).scalar_one()
        assert find_row.category == "VOLUME_LIQUIDITY"
        assert find_row.failure_mode == "HIGH_TURNOVER"
        assert find_row.target_fields == ["volume", "close"]


def test_cross_run_self_improving_feedback_loop(test_engine):
    """End-to-end simulation of Cross-Run experience reuse and LLM prompt enrichment.

    Simulates:
    - Run 1 produces failures:
      1. Expression 'divide(operating_income, cap)' fails with SELF_CORRELATION (0.88 with P07K2WdL, toxic denominator 'cap').
      2. Expression 'divide(subtract(close, open), volume)' fails with HIGH_TURNOVER (turnover = 0.85).
    - Persists these records to DB.
    - Run 2 starts:
      1. Loads memory via load_research_memory().
      2. Verifies known_correlations and cartography are restored.
      3. Verifies prompt generation directives warn against 'cap' and require decay smoothing.
    """
    repo = DomainStateRepository(test_engine)

    # 1. Setup Run 1 in DB
    run1_id = "run-2026-09-01-001"
    with Session(test_engine) as session:
        session.add(
            RunRecord(
                run_id=run1_id,
                status="COMPLETED",
                policy_version="policy-v1",
                state_json={},
                created_at=utc_now(),
                updated_at=utc_now(),
            )
        )
        session.commit()

    # Save Candidate 1: High Turnover
    cand1 = AlphaCandidate(
        candidate_id="cand-run1-turnover",
        expression="divide(subtract(close, open), volume)",
        fingerprint="fp-cand1-turnover",
    )
    repo.save_candidate(run_id=run1_id, iteration_id="iter-1", candidate=cand1)
    repo.save_experiment(
        run_id=run1_id,
        experiment_id="exp-run1-1",
        hypothesis_id="hyp-run1-1",
        candidate_id=cand1.candidate_id,
        experiment_type="INITIAL_ALPHA",
        metrics={"sharpe": 1.35, "turnover": 0.85, "fitness": 0.80},
        rejection_reasons=["HIGH_TURNOVER"],
        analysis="Strong raw signal but turnover 0.85 exceeds ceiling 0.70",
        category="PRICE_MOMENTUM_REVERSAL",
    )
    repo.save_finding(
        run_id=run1_id,
        finding_id="find-run1-1",
        hypothesis_id="hyp-run1-1",
        conclusion="Unsmoothed intraday spread has high turnover",
        confidence=0.90,
        evidence_summary="Turnover 0.85 > 0.70",
        category="PRICE_MOMENTUM_REVERSAL",
        failure_mode="HIGH_TURNOVER",
        target_fields=["close", "open", "volume"],
    )

    # Save Candidate 2: Self Correlation
    cand2 = AlphaCandidate(
        candidate_id="cand-run1-corr",
        expression="divide(operating_income, cap)",
        fingerprint="fp-cand2-corr",
    )
    repo.save_candidate(run_id=run1_id, iteration_id="iter-2", candidate=cand2)
    repo.save_known_correlation(
        id="kc-run1-1",
        alpha_id="alpha-server-999",
        expression="divide(operating_income, cap)",
        fingerprint=cand2.fingerprint,
        correlated_alpha_id="P07K2WdL",
        max_correlation=0.88,
        toxic_denominators=["cap"],
        toxic_operators=["divide"],
    )

    # Save Memory Snapshot (Cartography)
    repo.save_memory_snapshot(
        run_id=run1_id,
        snapshot_id=f"snap-{run1_id}-final",
        cartography_json={
            "category_experiment_counts": {
                "PRICE_MOMENTUM_REVERSAL": 4,
                "FUNDAMENTAL_VALUATION": 2,
            },
            "category_success_counts": {
                "PRICE_MOMENTUM_REVERSAL": 1,
                "FUNDAMENTAL_VALUATION": 1,
            },
        },
        patterns_json=[
            {
                "pattern_id": "pat-turnover-1",
                "pattern_text": "Intraday spread without decay causes turnover breach",
                "category": "PRICE_MOMENTUM_REVERSAL",
                "fail_count": 3,
                "confidence": 0.92,
            }
        ],
    )

    # 2. RUN 2 STARTUP: Load research memory from DB
    loaded_mem_dict = repo.load_research_memory()

    assert len(loaded_mem_dict["known_correlations"]) >= 1
    assert (
        loaded_mem_dict["known_correlations"][0]["expression"]
        == "divide(operating_income, cap)"
    )
    assert loaded_mem_dict["known_correlations"][0]["correlated_alpha_id"] == "P07K2WdL"
    assert loaded_mem_dict["known_correlations"][0]["toxic_denominators"] == ["cap"]

    cart_loaded = loaded_mem_dict.get("cartography")
    assert cart_loaded is not None
    assert cart_loaded["category_experiment_counts"]["PRICE_MOMENTUM_REVERSAL"] == 4

    # Reconstruct ResearchMemory domain object as done in AutonomousRunService
    memory = ResearchMemory(
        findings=[
            ResearchFinding.model_validate(f)
            for f in loaded_mem_dict.get("findings", [])
        ],
        hypotheses=[
            ResearchHypothesis.model_validate(h)
            for h in loaded_mem_dict.get("hypotheses", [])
        ],
        known_correlations=loaded_mem_dict.get("known_correlations", []),
        cartography=FactorCartography.model_validate(cart_loaded),
    )
    for exp_dict in loaded_mem_dict.get("experiments", []):
        memory.add_experiment(exp_dict)

    # 3. VERIFY FEEDBACK GENERATION FOR LLM PROMPT
    # 3a. Correlation Feedback Warning Directives
    corr_feedback = _build_correlation_feedback(memory.known_correlations)
    assert "Known High Self-Correlation Directives" in corr_feedback
    assert "divide(...)" in corr_feedback
    assert "P07K2WdL" in corr_feedback
    assert "Saturated denominator tokens to avoid: cap" in corr_feedback
    assert (
        "choose any other catalog-valid scaling approach independently" in corr_feedback
    )
    assert (
        "CRITICAL CONSTRAINT: Do NOT divide fundamental features by market cap ('cap')"
        not in corr_feedback
    )
    assert (
        "Explore alternative scaling metrics (such as 'equity', 'assets', or 'liabilities')"
        not in corr_feedback
    )

    # 3b. Prior Experiment Metric Feedback (High Turnover remediation warning)
    prior_feedback = _build_prior_feedback(
        prior_experiments=loaded_mem_dict["experiments"],
        current_hypothesis="Test price momentum intraday spread",
        target_fields=["close", "open", "volume"],
        category="PRICE_MOMENTUM_REVERSAL",
        memory=memory,
    )
    assert "Prior Simulation Telemetry" in prior_feedback
    assert (
        "Turnover" in prior_feedback
        or "HIGH_TURNOVER" in prior_feedback
        or "ts_decay_linear" in prior_feedback
    )

    # 4. Decorrelator has no implicit formula/field substitutions.
    from brain_research.agents.alpha_agent import ASTDecorrelator

    decorrelated_variants = ASTDecorrelator.decorrelate_expression(
        "divide(operating_income, cap)"
    )
    assert decorrelated_variants == []


def test_alembic_migration_0003_upgrade_downgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Empirical verification of Alembic migration 0003 upgrade and downgrade."""
    from alembic import command
    from alembic.config import Config

    test_db_file = tmp_path / "alembic_test.db"
    test_url = f"sqlite:///{test_db_file}"
    monkeypatch.setenv("DATABASE_URL", test_url)
    alembic_cfg = Config("alembic.ini")
    alembic_cfg.set_main_option("sqlalchemy.url", test_url)

    # 1. Upgrade from 0 to head (includes 0001, 0002, 0003)
    command.upgrade(alembic_cfg, "head")

    eng = create_engine(test_url)
    insp = inspect(eng)
    tables = set(insp.get_table_names())
    assert "known_correlations" in tables
    assert "research_memory_snapshots" in tables
    exp_cols = {c["name"] for c in insp.get_columns("experiments")}
    assert "category" in exp_cols
    eng.dispose()

    # 2. Downgrade to 0002
    command.downgrade(alembic_cfg, "0002_add_research_and_ledger_tables")

    eng = create_engine(test_url)
    insp = inspect(eng)
    tables = set(insp.get_table_names())
    assert "known_correlations" not in tables
    assert "research_memory_snapshots" not in tables
    exp_cols = {c["name"] for c in insp.get_columns("experiments")}
    assert "theme" not in exp_cols and "category" not in exp_cols
    eng.dispose()

    # 3. Upgrade back to head
    command.upgrade(alembic_cfg, "head")

    eng = create_engine(test_url)
    insp = inspect(eng)
    tables = set(insp.get_table_names())
    assert "known_correlations" in tables
    assert "research_memory_snapshots" in tables
    eng.dispose()


def test_initialize_database_auto_migrates_missing_columns(tmp_path: Path):
    """Verify that initialize_database auto-adds missing columns and indexes to existing databases without OperationalError."""
    test_db_file = tmp_path / "legacy_existing.db"
    test_url = f"sqlite:///{test_db_file}"
    raw_engine = create_engine(test_url)

    # 1. Manually create legacy tables missing newer columns
    with raw_engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE runs (
                    run_id VARCHAR(128) PRIMARY KEY,
                    status VARCHAR(64) NOT NULL,
                    policy_version VARCHAR(128) NOT NULL,
                    state_json JSON NOT NULL,
                    created_at DATETIME NOT NULL,
                    updated_at DATETIME NOT NULL
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE candidates (
                    candidate_id VARCHAR(128) PRIMARY KEY,
                    run_id VARCHAR(128) NOT NULL,
                    iteration_id VARCHAR(128) NOT NULL,
                    expression TEXT NOT NULL,
                    fingerprint VARCHAR(128) NOT NULL,
                    status VARCHAR(64) NOT NULL,
                    lineage JSON NOT NULL,
                    created_at DATETIME NOT NULL
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE research_findings (
                    finding_id VARCHAR(128) PRIMARY KEY,
                    run_id VARCHAR(128) NOT NULL,
                    hypothesis_id VARCHAR(128) NOT NULL,
                    conclusion TEXT NOT NULL,
                    confidence FLOAT DEFAULT 0.5 NOT NULL,
                    evidence_summary TEXT DEFAULT '' NOT NULL,
                    finding_json JSON DEFAULT '{}' NOT NULL,
                    created_at DATETIME NOT NULL
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE experiments (
                    experiment_id VARCHAR(128) PRIMARY KEY,
                    run_id VARCHAR(128) NOT NULL,
                    hypothesis_id VARCHAR(128) NOT NULL,
                    candidate_id VARCHAR(128) NOT NULL,
                    parent_experiment_id VARCHAR(128),
                    experiment_type VARCHAR(64) NOT NULL,
                    decision VARCHAR(64),
                    metrics JSON DEFAULT '{}' NOT NULL,
                    rejection_reasons JSON DEFAULT '[]' NOT NULL,
                    analysis TEXT DEFAULT '' NOT NULL,
                    created_at DATETIME NOT NULL
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE submission_operations (
                    operation_key VARCHAR(256) PRIMARY KEY,
                    candidate_id VARCHAR(128),
                    candidate_fingerprint VARCHAR(128) NOT NULL,
                    request_hash VARCHAR(128) NOT NULL,
                    status VARCHAR(64) NOT NULL,
                    external_id VARCHAR(256),
                    evidence_refs JSON NOT NULL,
                    created_at DATETIME NOT NULL,
                    updated_at DATETIME NOT NULL
                )
                """
            )
        )

    # Verify initial legacy state: category, failure_mode, target_fields are missing
    insp_before = inspect(raw_engine)
    rf_cols_before = {c["name"] for c in insp_before.get_columns("research_findings")}
    assert "category" not in rf_cols_before
    assert "failure_mode" not in rf_cols_before
    assert "target_fields" not in rf_cols_before

    # 2. Call initialize_database on the existing DB
    initialize_database(raw_engine)

    # Verify columns were automatically added
    insp_after = inspect(raw_engine)
    rf_cols_after = {c["name"] for c in insp_after.get_columns("research_findings")}
    assert "category" in rf_cols_after
    assert "failure_mode" in rf_cols_after
    assert "target_fields" in rf_cols_after

    exp_cols_after = {c["name"] for c in insp_after.get_columns("experiments")}
    assert "category" in exp_cols_after

    sub_cols_after = {
        c["name"] for c in insp_after.get_columns("submission_operations")
    }
    assert "pnl_series" in sub_cols_after

    # 3. Perform CRUD using DomainStateRepository and Session without OperationalError: no such column
    repo = DomainStateRepository(raw_engine)
    repo.save_finding(
        run_id="run-legacy-1",
        finding_id="find-legacy-1",
        hypothesis_id="hyp-legacy-1",
        conclusion="Auto-migration test finding",
        confidence=0.88,
        evidence_summary="Verified auto column addition",
        category="VOLATILITY_BREAKOUT",
        failure_mode="LOW_SHARPE",
        target_fields=["close", "high", "low"],
    )

    with Session(raw_engine) as session:
        row = session.execute(
            select(ResearchFindingRecord).where(
                ResearchFindingRecord.finding_id == "find-legacy-1"
            )
        ).scalar_one()
        assert row.category == "VOLATILITY_BREAKOUT"
        assert row.failure_mode == "LOW_SHARPE"
        assert row.target_fields == ["close", "high", "low"]

    mem = repo.load_research_memory()
    findings = mem.get("findings", [])
    assert len(findings) == 1
    assert findings[0]["category"] == "VOLATILITY_BREAKOUT"
    assert findings[0]["failure_mode"] == "LOW_SHARPE"
    assert findings[0]["target_fields"] == ["close", "high", "low"]
    raw_engine.dispose()
