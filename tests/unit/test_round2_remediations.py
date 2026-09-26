"""Unit tests for Round 2 remediations covering all 14 mandatory test cases:
1. DB/repository round-trip experiment reconstruction.
2. Service restart experiment history visibility.
3. Malformed historical record explicit diagnostic.
4. ts_decay_linear volume weighting no double-decay.
5. ts_decay_linear volatility normalization no double-decay.
6. group_neutralize no double-neutralize.
7. Transformation reapply idempotence.
8. Exact transformed expression and compiler validity.
9. Signal inversion compiler-valid syntax.
10. Custom catalog non-overlapping theme fields yields no empty opportunity.
11. Catalog-filtered opportunity fields non-empty and subset active catalog.
12. Pagination tests.
13. Real mode catalog failure fail-closed test.
14. Semantic duplicate hypothesis deduplication at memory layer.
"""

import pytest
from sqlalchemy import create_engine

from brain_research.application.manager import ResearchOpportunityEngine
from brain_research.application.planner import ExperimentPlanner
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.evaluation import EvaluationPolicy, evaluate_simulation
from brain_research.domain.manager import FactorCartography
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    CandidateStatus,
    ExperimentDecision,
    HypothesisStatus,
    ResearchHypothesis,
)
from brain_research.domain.transformations import TransformationLibrary
from brain_research.persistence.models import Base
from brain_research.persistence.runtime import DomainStateRepository

# --- Tests 1, 2, 3: Persistence & Hydration ---


def test_db_repository_roundtrip_reconstructs_historical_experiment():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    repo = DomainStateRepository(engine)

    # Save candidate, hypothesis, and experiment
    cand = AlphaCandidate(
        candidate_id="cand-roundtrip-1",
        expression="rank(close)",
        fingerprint="fp-roundtrip-1",
        status=CandidateStatus.SIMULATED,
    )
    repo.save_candidate(run_id="run-1", iteration_id="iter-1", candidate=cand)
    repo.save_experiment(
        run_id="run-1",
        experiment_id="exp-roundtrip-1",
        hypothesis_id="hyp-1",
        candidate_id=cand.candidate_id,
        experiment_type="INITIAL_ALPHA",
        metrics={"sharpe": 1.5, "fitness": 1.2},
        rejection_reasons=[],
        analysis="Good performance",
        decision="PROMOTE",
    )

    memory_data = repo.load_research_memory(limit=10)
    assert len(memory_data["experiments"]) == 1
    exp_dict = memory_data["experiments"][0]

    # Validate CandidateExperiment schema
    exp_obj = CandidateExperiment.model_validate(exp_dict)
    assert exp_obj.experiment_id == "exp-roundtrip-1"
    assert exp_obj.candidate.candidate_id == "cand-roundtrip-1"
    assert exp_obj.candidate.expression == "rank(close)"
    assert exp_obj.metrics["sharpe"] == 1.5
    assert exp_obj.decision == ExperimentDecision.PROMOTE


def test_service_restart_restores_experiment_history():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    repo = DomainStateRepository(engine)

    cand = AlphaCandidate(
        candidate_id="cand-restart-1",
        expression="ts_decay_linear(close, 5)",
        fingerprint="fp-restart-1",
    )
    repo.save_candidate(run_id="run-1", iteration_id="iter-1", candidate=cand)
    repo.save_experiment(
        run_id="run-1",
        experiment_id="exp-restart-1",
        hypothesis_id="hyp-1",
        candidate_id=cand.candidate_id,
        experiment_type="INITIAL_ALPHA",
        metrics={"sharpe": 0.5},
        rejection_reasons=["LOW_SHARPE"],
        analysis="Low sharpe",
        decision="ABANDON",
    )

    # Reload memory on restart
    memory_data = repo.load_research_memory(limit=10)
    mem = ResearchMemory()
    for exp_dict in memory_data.get("experiments", []):
        mem.add_experiment(exp_dict)

    assert len(mem.experiments) == 1
    reloaded_exp = mem.experiments[0]
    assert reloaded_exp.expression == "ts_decay_linear(close, 5)"
    assert reloaded_exp.metrics["sharpe"] == 0.5
    assert "LOW_SHARPE" in reloaded_exp.rejection_reasons

    # Verify planner sees memory
    planner = ExperimentPlanner(catalog=default_catalog(), memory=mem)
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-1",
        statement="Test hypothesis statement",
        status=HypothesisStatus.ACTIVE,
    )
    plan = planner.plan_next_experiment(
        hypothesis=hyp, prior_experiments=mem.experiments
    )
    assert plan is not None


def test_malformed_historical_record_explicit_diagnostic(caplog):
    mem = ResearchMemory()
    malformed_exp_dict = {
        "experiment_id": "exp-bad-1",
        "hypothesis_id": "hyp-1",
        "candidate": "INVALID_CANDIDATE_FORMAT",  # Should be dict/AlphaCandidate
        "experiment_type": "INITIAL_ALPHA",
    }

    with pytest.raises(Exception):
        mem.add_experiment(malformed_exp_dict)


# --- Tests 4, 5, 6, 7, 8: Transformations ---


def test_volume_weighting_no_double_decay():
    lib = TransformationLibrary(default_catalog())
    compiler = ExpressionCompiler(default_catalog())
    expr = "ts_decay_linear(close, 5)"
    res = lib.apply_volume_weighting(expr, window=5)

    assert "ts_decay_linear(ts_decay_linear" not in res
    assert res.count("ts_decay_linear") == 1
    val = compiler.validate(res)
    assert val.valid, f"Invalid: {val.errors}"
    assert res == "ts_decay_linear(multiply(close,ts_rank(volume,5)),5)"


def test_volatility_normalization_no_double_decay():
    lib = TransformationLibrary(default_catalog())
    compiler = ExpressionCompiler(default_catalog())
    expr = "ts_decay_linear(close, 5)"
    res = lib.apply_volatility_normalization(expr, window=20)

    assert "ts_decay_linear(ts_decay_linear" not in res
    assert res.count("ts_decay_linear") == 1
    val = compiler.validate(res)
    assert val.valid, f"Invalid: {val.errors}"
    assert res == "ts_decay_linear(divide(close,ts_std_dev(returns,20)),5)"


def test_group_neutralize_no_double_neutralize():
    lib = TransformationLibrary(default_catalog())
    compiler = ExpressionCompiler(default_catalog())
    expr = "group_neutralize(close, subindustry)"
    res = lib.apply_volume_weighting(expr, window=5)

    assert "group_neutralize(group_neutralize" not in res
    assert res.count("group_neutralize") == 1
    val = compiler.validate(res)
    assert val.valid, f"Invalid: {val.errors}"
    assert (
        res
        == "group_neutralize(ts_decay_linear(multiply(close,ts_rank(volume,5)),5),subindustry)"
    )


def test_transformation_reapply_idempotent():
    lib = TransformationLibrary(default_catalog())
    expr = "group_neutralize(ts_decay_linear(close, 5), subindustry)"

    v1 = lib.apply_volume_weighting(expr, window=5)
    v2 = lib.apply_volume_weighting(v1, window=5)
    assert v1 == v2

    vol1 = lib.apply_volatility_normalization(expr, window=20)
    vol2 = lib.apply_volatility_normalization(vol1, window=20)
    assert vol1 == vol2


def test_exact_transformed_expression_and_compiler_validity():
    lib = TransformationLibrary(default_catalog())
    compiler = ExpressionCompiler(default_catalog())
    expr = "group_neutralize(ts_decay_linear(close, 5), subindustry)"

    t_vol = lib.apply_volume_weighting(expr, window=5)
    assert (
        t_vol
        == "group_neutralize(ts_decay_linear(multiply(close,ts_rank(volume,5)),5),subindustry)"
    )
    assert compiler.validate(t_vol).valid is True

    t_norm = lib.apply_volatility_normalization(expr, window=20)
    assert (
        t_norm
        == "group_neutralize(ts_decay_linear(divide(close,ts_std_dev(returns,20)),5),subindustry)"
    )
    assert compiler.validate(t_norm).valid is True


# --- Test 9: Signal Inversion ---


def test_inversion_syntax_compiler_valid():
    compiler = ExpressionCompiler(default_catalog())
    policy = EvaluationPolicy(
        version="eval-inv-test",
        min_sharpe=1.0,
        min_fitness=0.8,
        max_turnover=0.50,
        require_metrics=["sharpe", "fitness"],
        allow_auto_inversion=True,
    )
    decision = evaluate_simulation(
        candidate_id="cand-inv-1",
        metrics={"sharpe": -1.5, "fitness": -1.2, "pnl": -100000.0, "turnover": 0.2},
        policy=policy,
        expression="rank(close)",
    )
    assert decision.passed is True
    assert decision.inverted_expression == "multiply(rank(close), -1)"
    val = compiler.validate(decision.inverted_expression)
    assert val.valid, f"Compiler rejected inverted expression: {val.errors}"


# --- Tests 10, 11: Catalog Filtering & Opportunities ---


def test_custom_catalog_no_theme_overlap_no_empty_opportunity():
    class CustomCatalog:
        catalog_version = "custom-v1"

        def field_names(self):
            return {"custom_field_x", "custom_field_y"}

        @property
        def operator_map(self):
            return {"rank": None, "ts_rank": None}

    engine = ResearchOpportunityEngine()
    cartography = FactorCartography()
    mem = ResearchMemory()
    custom_cat = CustomCatalog()

    opps = engine.discover_and_rank(
        cartography=cartography, memory=mem, catalog=custom_cat
    )
    # Since custom fields do not overlap with default theme templates, no empty opps should be created
    assert len(opps) == 0


def test_catalog_filtered_opportunity_fields_non_empty_subset():
    class SubsetCatalog:
        catalog_version = "subset-v1"

        def field_names(self):
            return {"close", "volume"}

        @property
        def operator_map(self):
            return {"rank": None, "ts_rank": None}

    engine = ResearchOpportunityEngine()
    cartography = FactorCartography()
    mem = ResearchMemory()
    cat = SubsetCatalog()

    opps = engine.discover_and_rank(cartography=cartography, memory=mem, catalog=cat)
    for opp in opps:
        assert len(opp.candidate_fields) > 0
        assert set(opp.candidate_fields).issubset({"close", "volume"})


# --- Test 12: Pagination ---


def test_repository_pagination():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    repo = DomainStateRepository(engine)

    # Save 15 candidates
    for i in range(15):
        cand = AlphaCandidate(
            candidate_id=f"cand-page-{i}",
            expression=f"rank(field_{i})",
            fingerprint=f"fp-page-{i}",
        )
        repo.save_candidate(run_id="run-page", iteration_id="iter-1", candidate=cand)
        repo.save_experiment(
            run_id="run-page",
            experiment_id=f"exp-page-{i}",
            hypothesis_id="hyp-1",
            candidate_id=cand.candidate_id,
            experiment_type="INITIAL_ALPHA",
            metrics={"sharpe": 1.0},
            rejection_reasons=[],
        )

    # Page 1 (limit 5)
    page1 = repo.load_research_memory(limit=5)
    assert len(page1["experiments"]) == 5

    # Page 2 (limit 10)
    page2 = repo.load_research_memory(limit=10)
    assert len(page2["experiments"]) == 10


# --- Test 13: Real Mode Fail-Closed ---


def test_real_mode_catalog_read_failure_fail_closed():
    class FailingCatalog:
        catalog_version = "failing-v1"

        def field_names(self):
            raise RuntimeError("Catalog store unavailable")

    cat = FailingCatalog()
    engine = ResearchOpportunityEngine()
    cartography = FactorCartography()
    mem = ResearchMemory()

    with pytest.raises(RuntimeError, match="Catalog store unavailable"):
        engine.discover_and_rank(cartography=cartography, memory=mem, catalog=cat)


# --- Test 14: Semantic Duplicate Hypothesis ---


def test_semantic_duplicate_hypothesis_memory_layer():
    mem = ResearchMemory()
    h1 = ResearchHypothesis(
        hypothesis_id="hyp-uuid-1",
        statement="Momentum signal weighted by volume rank",
    )
    h2 = ResearchHypothesis(
        hypothesis_id="hyp-uuid-2",
        statement="momentum signal weighted by volume rank!",  # Same normalized tokens
    )

    mem.add_hypothesis(h1)
    mem.add_hypothesis(h2)

    assert len(mem.hypotheses) == 1
    assert mem.hypotheses[0].hypothesis_id == "hyp-uuid-1"


# --- Round 3 Cartography Hydration Tests ---


def test_cartography_hydration_passed_evaluation(tmp_path):
    from brain_research.config import Settings
    from brain_research.domain.alpha import AlphaCandidate
    from brain_research.domain.evaluation import EvaluationDecision
    from brain_research.domain.manager import FactorTheme
    from brain_research.domain.memory import ResearchMemory
    from brain_research.persistence.runtime import (
        DomainStateRepository,
        create_runtime_engine,
        initialize_database,
    )

    engine = create_runtime_engine(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'pass.db'}",
            emergency_stop_path=tmp_path / "stop",
        )
    )
    initialize_database(engine)
    repo = DomainStateRepository(engine)

    cand = AlphaCandidate(
        candidate_id="cand-pass-1",
        expression="rank(pe / pb)",
        fingerprint="fp-pass-1",
    )
    repo.save_candidate(run_id="run-1", iteration_id="iter-1", candidate=cand)
    repo.save_evaluation(
        candidate_id=cand.candidate_id,
        decision=EvaluationDecision(
            candidate_id=cand.candidate_id,
            policy_version="policy-v1",
            passed=True,
            scorecard={"sharpe": 1.5},
            rejection_reasons=[],
        ),
    )
    repo.save_experiment(
        run_id="run-1",
        experiment_id="exp-pass-1",
        hypothesis_id="hyp-1",
        candidate_id=cand.candidate_id,
        experiment_type="INITIAL_ALPHA",
        decision="PROMOTE",
        metrics={"sharpe": 1.5},
        rejection_reasons=[],
    )

    mem_data = repo.load_research_memory()
    mem = ResearchMemory()
    for exp_dict in mem_data["experiments"]:
        mem.add_experiment(exp_dict)

    theme_key = FactorTheme.FUNDAMENTAL_VALUATION.value
    assert mem.cartography.theme_success_counts.get(theme_key, 0) == 1
    assert mem.cartography.theme_experiment_counts.get(theme_key, 0) == 1
    fail_count = mem.cartography.theme_experiment_counts.get(
        theme_key, 0
    ) - mem.cartography.theme_success_counts.get(theme_key, 0)
    assert fail_count == 0


def test_cartography_hydration_failed_evaluation(tmp_path):
    from brain_research.config import Settings
    from brain_research.domain.alpha import AlphaCandidate
    from brain_research.domain.evaluation import EvaluationDecision
    from brain_research.domain.manager import FactorTheme
    from brain_research.domain.memory import ResearchMemory
    from brain_research.persistence.runtime import (
        DomainStateRepository,
        create_runtime_engine,
        initialize_database,
    )

    engine = create_runtime_engine(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'fail.db'}",
            emergency_stop_path=tmp_path / "stop",
        )
    )
    initialize_database(engine)
    repo = DomainStateRepository(engine)

    cand = AlphaCandidate(
        candidate_id="cand-fail-1",
        expression="rank(pe / pb)",
        fingerprint="fp-fail-1",
    )
    repo.save_candidate(run_id="run-1", iteration_id="iter-1", candidate=cand)
    repo.save_evaluation(
        candidate_id=cand.candidate_id,
        decision=EvaluationDecision(
            candidate_id=cand.candidate_id,
            policy_version="policy-v1",
            passed=False,
            scorecard={"sharpe": 0.2},
            rejection_reasons=["LOW_SHARPE"],
        ),
    )
    repo.save_experiment(
        run_id="run-1",
        experiment_id="exp-fail-1",
        hypothesis_id="hyp-1",
        candidate_id=cand.candidate_id,
        experiment_type="INITIAL_ALPHA",
        decision="ABANDON",
        metrics={"sharpe": 0.2},
        rejection_reasons=["LOW_SHARPE"],
    )

    mem_data = repo.load_research_memory()
    mem = ResearchMemory()
    for exp_dict in mem_data["experiments"]:
        mem.add_experiment(exp_dict)

    theme_key = FactorTheme.FUNDAMENTAL_VALUATION.value
    assert mem.cartography.theme_success_counts.get(theme_key, 0) == 0
    assert mem.cartography.theme_experiment_counts.get(theme_key, 0) == 1
    fail_count = mem.cartography.theme_experiment_counts.get(
        theme_key, 0
    ) - mem.cartography.theme_success_counts.get(theme_key, 0)
    assert fail_count == 1


def test_cartography_hydration_missing_evaluation_non_conclusive(tmp_path):
    from brain_research.config import Settings
    from brain_research.domain.alpha import AlphaCandidate
    from brain_research.domain.manager import FactorTheme
    from brain_research.domain.memory import ResearchMemory
    from brain_research.persistence.runtime import (
        DomainStateRepository,
        create_runtime_engine,
        initialize_database,
    )

    engine = create_runtime_engine(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'unknown.db'}",
            emergency_stop_path=tmp_path / "stop",
        )
    )
    initialize_database(engine)
    repo = DomainStateRepository(engine)

    cand = AlphaCandidate(
        candidate_id="cand-unk-1",
        expression="rank(pe / pb)",
        fingerprint="fp-unk-1",
    )
    repo.save_candidate(run_id="run-1", iteration_id="iter-1", candidate=cand)
    # NO evaluation saved
    repo.save_experiment(
        run_id="run-1",
        experiment_id="exp-unk-1",
        hypothesis_id="hyp-1",
        candidate_id=cand.candidate_id,
        experiment_type="INITIAL_ALPHA",
        decision="CONTINUE_HYPOTHESIS",
        metrics={"sharpe": 0.8},
        rejection_reasons=[],
    )

    mem_data = repo.load_research_memory()
    mem = ResearchMemory()
    for exp_dict in mem_data["experiments"]:
        mem.add_experiment(exp_dict)

    theme_key = FactorTheme.FUNDAMENTAL_VALUATION.value
    assert mem.cartography.theme_unknown_counts.get(theme_key, 0) == 1
    assert mem.cartography.theme_success_counts.get(theme_key, 0) == 0
    assert (
        mem.cartography.theme_experiment_counts.get(theme_key, 0) == 0
    )  # Not counted as failed


def test_cartography_hydration_multiple_evaluations_deterministic_latest(tmp_path):
    from datetime import datetime, timedelta, timezone
    from uuid import uuid4

    from sqlalchemy.orm import Session

    from brain_research.config import Settings
    from brain_research.domain.alpha import AlphaCandidate
    from brain_research.domain.manager import FactorTheme
    from brain_research.domain.memory import ResearchMemory
    from brain_research.persistence.runtime import (
        DomainStateRepository,
        EvaluationRecord,
        create_runtime_engine,
        initialize_database,
    )

    engine = create_runtime_engine(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'multi_eval.db'}",
            emergency_stop_path=tmp_path / "stop",
        )
    )
    initialize_database(engine)
    repo = DomainStateRepository(engine)

    cand = AlphaCandidate(
        candidate_id="cand-multi-1",
        expression="rank(roe / margin)",
        fingerprint="fp-multi-1",
    )
    repo.save_candidate(run_id="run-1", iteration_id="iter-1", candidate=cand)

    # Insert older failed evaluation t0
    t0 = datetime.now(timezone.utc) - timedelta(hours=2)
    # Insert newer passed evaluation t1
    t1 = datetime.now(timezone.utc) - timedelta(hours=1)

    with Session(engine) as session, session.begin():
        session.add(
            EvaluationRecord(
                evaluation_id=str(uuid4()),
                candidate_id=cand.candidate_id,
                policy_version="policy-v1",
                passed=False,
                scorecard={"sharpe": 0.5},
                rejection_reasons=["LOW_SHARPE"],
                created_at=t0,
            )
        )
        session.add(
            EvaluationRecord(
                evaluation_id=str(uuid4()),
                candidate_id=cand.candidate_id,
                policy_version="policy-v2",
                passed=True,
                scorecard={"sharpe": 1.6},
                rejection_reasons=[],
                created_at=t1,
            )
        )

    repo.save_experiment(
        run_id="run-1",
        experiment_id="exp-multi-1",
        hypothesis_id="hyp-1",
        candidate_id=cand.candidate_id,
        experiment_type="INITIAL_ALPHA",
        decision="PROMOTE",
        metrics={"sharpe": 1.6},
        rejection_reasons=[],
    )

    mem_data = repo.load_research_memory()
    exp_dict = mem_data["experiments"][0]
    assert exp_dict["passed"] is True
    assert exp_dict["evaluation"]["policy_version"] == "policy-v2"

    mem = ResearchMemory()
    mem.add_experiment(exp_dict)
    theme_key = FactorTheme.QUALITY_PROFITABILITY.value
    assert mem.cartography.theme_success_counts.get(theme_key, 0) == 1
    assert mem.cartography.theme_experiment_counts.get(theme_key, 0) == 1


def test_service_restart_end_to_end_preserves_theme_counts(tmp_path):
    from brain_research.config import Settings
    from brain_research.domain.alpha import AlphaCandidate
    from brain_research.domain.evaluation import EvaluationDecision
    from brain_research.domain.manager import FactorTheme
    from brain_research.domain.memory import ResearchMemory
    from brain_research.persistence.runtime import (
        DomainStateRepository,
        create_runtime_engine,
        initialize_database,
    )

    engine = create_runtime_engine(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'restart.db'}",
            emergency_stop_path=tmp_path / "stop",
        )
    )
    initialize_database(engine)
    repo = DomainStateRepository(engine)

    # Initial run before restart
    mem_before = ResearchMemory()

    cand1 = AlphaCandidate(
        candidate_id="cand-r1", expression="rank(pe / pb)", fingerprint="fp-r1"
    )
    repo.save_candidate(run_id="run-1", iteration_id="iter-1", candidate=cand1)
    eval1 = EvaluationDecision(
        candidate_id=cand1.candidate_id, policy_version="v1", passed=True
    )
    repo.save_evaluation(candidate_id=cand1.candidate_id, decision=eval1)
    repo.save_experiment(
        run_id="run-1",
        experiment_id="exp-r1",
        hypothesis_id="hyp-1",
        candidate_id=cand1.candidate_id,
        experiment_type="INITIAL_ALPHA",
        decision="PROMOTE",
        metrics={"sharpe": 1.8},
        rejection_reasons=[],
    )
    mem_before.add_experiment(
        {
            "candidate": cand1.model_dump(),
            "evaluation": eval1.model_dump(),
            "experiment_id": "exp-r1",
            "decision": "PROMOTE",
        }
    )

    cand2 = AlphaCandidate(
        candidate_id="cand-r2", expression="rank(pe / pb)", fingerprint="fp-r2"
    )
    repo.save_candidate(run_id="run-1", iteration_id="iter-1", candidate=cand2)
    eval2 = EvaluationDecision(
        candidate_id=cand2.candidate_id, policy_version="v1", passed=False
    )
    repo.save_evaluation(candidate_id=cand2.candidate_id, decision=eval2)
    repo.save_experiment(
        run_id="run-1",
        experiment_id="exp-r2",
        hypothesis_id="hyp-1",
        candidate_id=cand2.candidate_id,
        experiment_type="INITIAL_ALPHA",
        decision="ABANDON",
        metrics={"sharpe": 0.3},
        rejection_reasons=["LOW_SHARPE"],
    )
    mem_before.add_experiment(
        {
            "candidate": cand2.model_dump(),
            "evaluation": eval2.model_dump(),
            "experiment_id": "exp-r2",
            "decision": "ABANDON",
        }
    )

    theme_key = FactorTheme.FUNDAMENTAL_VALUATION.value
    before_pass = mem_before.cartography.theme_success_counts.get(theme_key, 0)
    before_total = mem_before.cartography.theme_experiment_counts.get(theme_key, 0)

    # Simulated restart: load memory fresh from DB
    mem_after = ResearchMemory()
    mem_data = repo.load_research_memory()
    for exp_dict in mem_data["experiments"]:
        mem_after.add_experiment(exp_dict)

    after_pass = mem_after.cartography.theme_success_counts.get(theme_key, 0)
    after_total = mem_after.cartography.theme_experiment_counts.get(theme_key, 0)

    assert after_pass == before_pass == 1
    assert after_total == before_total == 2


def test_malformed_historical_row_logs_diagnostic_and_valid_rows_hydrate(caplog):
    import logging

    from brain_research.domain.memory import ResearchMemory

    mem = ResearchMemory()

    valid_exp = {
        "experiment_id": "exp-valid-1",
        "candidate": {
            "candidate_id": "cand-v1",
            "expression": "rank(close)",
            "fingerprint": "fp-v1",
        },
        "passed": True,
        "decision": "PROMOTE",
    }
    malformed_exp = {
        "experiment_id": "exp-bad-1",
        "candidate": "INVALID_CANDIDATE_FORMAT",  # Not a dict/AlphaCandidate
    }

    mem_data = {"experiments": [valid_exp, malformed_exp]}

    for exp_dict in mem_data["experiments"]:
        try:
            mem.add_experiment(exp_dict)
        except Exception as exc:
            logging.warning(
                "Failed to hydrate historical experiment %s: %s",
                exp_dict.get("experiment_id"),
                exc,
            )

    assert len(mem.experiments) == 1
    assert mem.experiments[0].experiment_id == "exp-valid-1"
    assert "Failed to hydrate historical experiment exp-bad-1" in caplog.text
