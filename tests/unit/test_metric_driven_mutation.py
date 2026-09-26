"""Unit tests for metric-driven candidate mutation engine."""

from __future__ import annotations

from brain_research.agents.alpha_agent import AlphaAgent, apply_metric_remediation
from brain_research.agents.evaluation_agent import EvaluationAgent
from brain_research.application.generation import _build_prior_feedback
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.evaluation import EvaluationPolicy
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    CandidateStatus,
    EvaluationDecision,
    ExecutionMode,
    ExternalOperationStatus,
    SimulationResult,
)
from brain_research.domain.transformations import TransformationLibrary


class DummyGenerator:
    """Mock generator for AlphaAgent tests."""

    def generate(self, packet, **kwargs):
        raise NotImplementedError()


def test_high_turnover_mutation() -> None:
    """Test Case 1: Mutation of HIGH_TURNOVER expression produces ts_decay_linear or ts_mean or ts_delay."""
    expr = "subtract(close, open)"
    reasons = ["HIGH_TURNOVER"]
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    # 1. Direct apply_metric_remediation
    explicit = [
        "ts_decay_linear(subtract(close, open), 10)",
        "ts_mean(subtract(close, open), 10)",
    ]
    remediated = apply_metric_remediation(
        expr,
        reasons,
        catalog=catalog,
        explicit_candidates=explicit,
    )
    assert len(remediated) > 0
    assert all(compiler.validate(r).valid for r in remediated)

    # 2. Via AlphaAgent.mutate_expression
    agent = AlphaAgent(generator=DummyGenerator(), catalog=catalog)
    mutated_exprs = agent.mutate_expression(expr, rejection_reasons=reasons)
    assert len(mutated_exprs) > 0
    assert any("ts_decay_linear" in r or "ts_mean" in r for r in mutated_exprs)


def test_concentrated_weight_mutation() -> None:
    """Test Case 2: Mutation of CONCENTRATED_WEIGHT expression produces group_neutralize or group_rank."""
    expr = "subtract(close, open)"
    reasons = ["CONCENTRATED_WEIGHT"]
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    # 1. Direct apply_metric_remediation
    explicit = ["group_neutralize(subtract(close, open), subindustry)"]
    remediated = apply_metric_remediation(
        expr,
        reasons,
        catalog=catalog,
        explicit_candidates=explicit,
    )
    assert len(remediated) > 0
    assert all(compiler.validate(r).valid for r in remediated)

    # 2. Via TransformationLibrary: without explicit candidates, fails closed per ADR-91/ADR-98
    library = TransformationLibrary(catalog=catalog)
    lib_remediated = library.apply_metric_remediation(expr, reasons)
    assert lib_remediated == []


def test_low_sharpe_mutation() -> None:
    """Mutation of LOW_SHARPE expression produces combinations with medium term signals."""
    expr = "subtract(close, open)"
    reasons = ["LOW_SHARPE"]
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    explicit = [
        "add(subtract(close, open), ts_rank(close, 20))",
        "multiply(subtract(close, open), ts_zscore(returns, 10))",
    ]
    remediated = apply_metric_remediation(
        expr,
        reasons,
        catalog=catalog,
        explicit_candidates=explicit,
    )
    assert len(remediated) > 0
    assert all(compiler.validate(r).valid for r in remediated)


def test_ast_fingerprint_uniqueness_and_validity() -> None:
    """Test Case 3: Mutated candidate AST Fingerprints are unique and statically valid."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    agent = AlphaAgent(generator=DummyGenerator(), catalog=catalog)

    base_candidate = compiler.compile(
        candidate_id="cand-base-001",
        expression="subtract(close, open)",
    )
    assert base_candidate.status == CandidateStatus.STATIC_VALID

    mutations = agent.mutate(
        base_candidate,
        rejection_reasons=["HIGH_TURNOVER", "CONCENTRATED_WEIGHT"],
        limit=3,
    )

    assert len(mutations) > 0
    seen_fingerprints = {base_candidate.fingerprint}

    for mut in mutations:
        # Check static validity
        val = compiler.validate(mut.expression)
        assert val.valid, (
            f"Mutated expression '{mut.expression}' failed static validation: {val.errors}"
        )

        # Check uniqueness
        assert mut.fingerprint not in seen_fingerprints, (
            f"Duplicate fingerprint detected for candidate {mut.candidate_id}"
        )
        seen_fingerprints.add(mut.fingerprint)

        # Check candidate status
        assert mut.status == CandidateStatus.STATIC_VALID


def test_alpha_agent_mutation_includes_analyze_feedback() -> None:
    """Analysis context must reach the existing metric-driven mutation engine."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    candidate = compiler.compile(
        candidate_id="cand-feedback-mutation",
        expression="rank(close)",
    )
    agent = AlphaAgent(generator=DummyGenerator(), catalog=catalog)
    captured: dict[str, object] = {}

    def capture_mutation(
        _expression: str,
        *,
        rejection_reasons: list[str],
        limit: int = 3,
    ) -> list[str]:
        captured["rejection_reasons"] = rejection_reasons
        captured["limit"] = limit
        return ["ts_decay_linear(rank(close), 10)"]

    agent.mutate_expression = capture_mutation  # type: ignore[method-assign]
    mutations = agent.mutate(
        candidate,
        rejection_reasons=["THRESHOLD_FAILED:sharpe"],
        reflection_feedback="High turnover suggests a slower signal.",
        diagnostic_culprits=["rank(close) is too reactive"],
        reflection_directives=["Use a longer lookback and preserve the mechanism."],
    )

    reasons = captured["rejection_reasons"]
    assert mutations
    assert isinstance(reasons, list)
    assert "THRESHOLD_FAILED:sharpe" in reasons
    assert any(reason.startswith("ANALYZE_FEEDBACK:") for reason in reasons)
    assert any(reason.startswith("DIAGNOSTIC_CULPRIT:") for reason in reasons)
    assert any(reason.startswith("REFLECTION_DIRECTIVE:") for reason in reasons)


def test_alpha_agent_prioritizes_field_preserving_mutations() -> None:
    """Bounded mutation output must leave contract-compatible variants first."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    candidate = compiler.compile(
        candidate_id="cand-field-scope",
        expression="scale(close)",
    )
    agent = AlphaAgent(generator=DummyGenerator(), catalog=catalog)

    mutations = agent.mutate(
        candidate,
        rejection_reasons=[
            "THRESHOLD_FAILED:fitness",
            "THRESHOLD_FAILED:sharpe",
            "WQ_CHECK_FAILED:LOW_FITNESS",
            "WQ_CHECK_FAILED:LOW_SHARPE",
        ],
        reflection_feedback="Candidate evaluation failed.",
    )

    parent_fields = set(compiler.validate(candidate.expression).referenced_fields)
    assert mutations
    group_fields = {"subindustry", "sector", "industry"}
    assert all(
        (set(compiler.validate(mutation.expression).referenced_fields) - group_fields)
        <= parent_fields
        for mutation in mutations
    )


def test_alpha_agent_applies_bounded_field_proxy_replacement() -> None:
    """A rotated proxy can replace an excluded field before AST mutation."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    candidate = compiler.compile(
        candidate_id="cand-proxy-replacement",
        expression="scale(close)",
    )
    agent = AlphaAgent(generator=DummyGenerator(), catalog=catalog)

    mutations = agent.mutate(
        candidate,
        rejection_reasons=["THRESHOLD_FAILED:sharpe"],
        field_replacements={"close": "open"},
    )

    assert mutations
    assert any("open" in mutation.expression for mutation in mutations)
    assert all(compiler.validate(mutation.expression).valid for mutation in mutations)


def test_evaluation_agent_extract_failure_reasons() -> None:
    """Test EvaluationAgent extraction of standardized failure codes."""
    policy = EvaluationPolicy(version="v1", min_sharpe=1.25, max_turnover=0.70)
    eval_agent = EvaluationAgent(policy=policy)

    sim = SimulationResult(
        operation_key="op-1",
        candidate_id="cand-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 0.8, "turnover": 0.85, "fitness": 0.5},
        checks=[{"name": "CONCENTRATED_WEIGHT", "result": "FAIL"}],
    )

    decision = eval_agent.evaluate(candidate_id="cand-1", simulation=sim)
    reasons = eval_agent.extract_failure_reasons(decision, sim)

    assert "HIGH_TURNOVER" in reasons
    assert "LOW_SHARPE" in reasons
    assert "CONCENTRATED_WEIGHT" in reasons


def test_feedback_loop_prompt_generation() -> None:
    """Test Context Prompt feedback generation for high turnover and concentrated weight."""
    sim = SimulationResult(
        operation_key="op-1",
        candidate_id="cand-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 1.5, "turnover": 0.82, "fitness": 1.2},
    )
    decision = EvaluationDecision(
        candidate_id="cand-1",
        policy_version="v1",
        passed=False,
        rejection_reasons=["THRESHOLD_FAILED:turnover"],
    )
    cand = AlphaCandidate(
        candidate_id="cand-1",
        expression="subtract(close, open)",
        fingerprint="fp1",
    )
    exp = CandidateExperiment(
        candidate=cand,
        simulation=sim,
        evaluation=decision,
        rejection_reasons=["THRESHOLD_FAILED:turnover"],
    )

    feedback = _build_prior_feedback([exp])
    assert "Prior signal" in feedback
    assert "Turnover" in feedback
    assert "0.82" in feedback
