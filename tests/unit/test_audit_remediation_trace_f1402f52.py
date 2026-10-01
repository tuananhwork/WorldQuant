"""Unit tests for audit remediation of trace f1402f52cb772830c2b04b797ea1e90e.

Verifies:
1. Batch evaluation extracts and updates quarantined_fields in state.
2. Thematic fields resolution and refinement prompt strictly purge quarantined_fields.
3. Fallback expressions never generate divide(rank, ...) or nested divide constructs.
4. AST validator rejects unstable timeseries (ts_delta/ts_zscore) on discrete derivative fields.
5. AST validator rejects excessive group operator nesting depth (> 2).
6. Fitness mechanics and multi-horizon prompt directives in AlphaAgent are updated.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest

from brain_research.agents.alpha_agent import (
    AlphaAgent,
    _resolve_thematic_fields,
)
from brain_research.application.ast_validator import (
    StrictAstPreflightValidator,
)
from brain_research.application.generation import _catalog_fallback_expressions
from brain_research.domain.alpha import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)
from brain_research.domain.models import (
    AlphaCandidate,
    EvaluationDecision,
    ExecutionMode,
    ExternalOperationStatus,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
    SimulationResult,
    utc_now,
)
from brain_research.graph.nodes.evaluation_nodes import _evaluate_impl
from brain_research.graph.state import GraphStateModel


@pytest.fixture
def test_catalog() -> BrainCatalog:
    return BrainCatalog(
        catalog_version="test-1",
        fields=[
            CatalogField(name="ebitda", data_type="matrix", category="FUNDAMENTAL"),
            CatalogField(name="debt", data_type="matrix", category="FUNDAMENTAL"),
            CatalogField(name="assets", data_type="matrix", category="FUNDAMENTAL"),
            CatalogField(name="sales", data_type="matrix", category="FUNDAMENTAL"),
            CatalogField(
                name="analyst_revision_rank_derivative",
                data_type="matrix",
                category="ANALYST",
            ),
            CatalogField(
                name="growth_potential_rank_derivative",
                data_type="matrix",
                category="ANALYST",
            ),
            CatalogField(
                name="cashflow_efficiency_rank_derivative",
                data_type="matrix",
                category="ANALYST",
            ),
            CatalogField(name="close", data_type="matrix", category="PRICE_VOLUME"),
            CatalogField(name="subindustry", data_type="group", category="GROUP"),
            CatalogField(name="industry", data_type="group", category="GROUP"),
            CatalogField(name="sector", data_type="group", category="GROUP"),
        ],
        operators=[
            CatalogOperator(name="add", min_args=2, max_args=2),
            CatalogOperator(name="subtract", min_args=2, max_args=2),
            CatalogOperator(name="multiply", min_args=2, max_args=2),
            CatalogOperator(name="divide", min_args=2, max_args=2),
            CatalogOperator(name="rank", min_args=1, max_args=1),
            CatalogOperator(name="zscore", min_args=1, max_args=1),
            CatalogOperator(name="group_rank", min_args=2, max_args=2),
            CatalogOperator(name="group_zscore", min_args=2, max_args=2),
            CatalogOperator(name="group_neutralize", min_args=2, max_args=2),
            CatalogOperator(name="ts_decay_linear", min_args=2, max_args=2),
            CatalogOperator(name="ts_delta", min_args=2, max_args=2),
            CatalogOperator(name="ts_zscore", min_args=2, max_args=2),
            CatalogOperator(name="abs", min_args=1, max_args=1),
        ],
    )


def test_batch_evaluation_extracts_and_updates_quarantined_fields(test_catalog: BrainCatalog) -> None:
    """Batch evaluation must extract culprits and update quarantined_fields upon CONCENTRATED_WEIGHT."""
    cand1 = AlphaCandidate(
        candidate_id="cand-1",
        expression="group_neutralize(ts_delta(analyst_revision_rank_derivative, 5), subindustry)",
        fingerprint="fp-1",
    )
    sim1 = SimulationResult(
        operation_key="op-1",
        candidate_id="cand-1",
        execution_mode=ExecutionMode.SIMULATED,
        status=ExternalOperationStatus.SUCCEEDED,
        metrics={"sharpe": 0.4, "fitness": 0.2, "turnover": 0.15, "pnl": 50000.0},
        checks=[{"name": "CONCENTRATED_WEIGHT", "result": "FAIL", "passed": False}],
    )

    state = GraphStateModel(
        run_id="run-test",
        catalog=test_catalog,
        candidate_batch=[cand1],
        simulation_batch=[sim1],
        current_hypothesis=ResearchHypothesis(hypothesis_id="hyp-1", statement="Test statement"),
        quarantined_fields=[],
    )

    eval_agent = MagicMock()
    eval_agent.evaluate.return_value = EvaluationDecision(
        candidate_id="cand-1",
        policy_version="v1",
        passed=False,
        rejection_reasons=["CONCENTRATED_WEIGHT"],
    )

    result = _evaluate_impl(state.model_dump(mode="json"), evaluation_agent=eval_agent)
    quarantined = result.get("quarantined_fields") or []

    assert "analyst_revision_rank_derivative" in quarantined, (
        f"Expected analyst_revision_rank_derivative in quarantined_fields, got {quarantined}"
    )


def test_thematic_fields_and_refinement_prompt_exclude_quarantined_fields(test_catalog: BrainCatalog) -> None:
    """Thematic fields and prompt builders must strictly exclude quarantined_fields."""
    quarantined = ["analyst_revision_rank_derivative", "growth_potential_rank_derivative"]
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-1",
        statement="Analyst revision momentum hypothesis",
        target_field_keywords=["ebitda", "analyst_revision_rank_derivative", "debt"],
        target_categories=["FUNDAMENTAL", "ANALYST"],
    )
    packet = ResearchPacket(
        packet_id="pkt-1",
        title="Test Packet",
        hypothesis="Analyst revision and ebitda synergy",
        source_manifest=["arxiv:2301.0001"],
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Analyst revision improves fundamental alpha quality.",
                source_ids=["arxiv:2301.0001"],
                source_tier="academic",
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        created_at=utc_now(),
        target_categories=["FUNDAMENTAL", "ANALYST"],
    )

    thematic = _resolve_thematic_fields(
        test_catalog,
        hypothesis=hyp,
        packet=packet,
        max_fields=20,
        excluded_field_names=quarantined,
    )

    for qf in quarantined:
        assert qf not in thematic, f"Quarantined field '{qf}' leaked into thematic fields: {thematic}"

    # Also test AlphaAgent refinement prompt generation
    agent = AlphaAgent(catalog=test_catalog)
    cand = AlphaCandidate(candidate_id="cand-test", expression="divide(ebitda, debt)", fingerprint="fp-test")
    sys_prompt, user_prompt_str = agent._build_refinement_prompt(
        candidate=cand,
        hypothesis=hyp,
        packet=packet,
        quarantined_fields=quarantined,
    )
    user_payload = json.loads(user_prompt_str)
    prompt_thematic = user_payload.get("available_catalog_context", {}).get("thematic_fields", [])

    for qf in quarantined:
        assert qf not in prompt_thematic, f"Quarantined field '{qf}' leaked into user prompt thematic_fields: {prompt_thematic}"


def test_catalog_fallback_never_generates_divide_rank_expressions(test_catalog: BrainCatalog) -> None:
    """_catalog_fallback_expressions must never combine rank/zscore via raw divide."""
    fallback_exprs = _catalog_fallback_expressions(
        test_catalog,
        required_fields=["ebitda", "debt", "assets"],
        limit=50,
    )
    assert len(fallback_exprs) > 0

    for expr in fallback_exprs:
        # Check no divide(rank(..., divide(zscore(..., etc.
        assert "divide(divide(" not in expr.replace(" ", ""), (
            f"Illegal nested divide expression in fallback pool: {expr}"
        )
        assert "divide(rank(" not in expr.replace(" ", ""), (
            f"Illegal divide(rank(...) expression in fallback pool: {expr}"
        )
        assert "divide(group_rank(" not in expr.replace(" ", ""), (
            f"Illegal divide(group_rank(...) expression in fallback pool: {expr}"
        )


def test_ast_validator_rejects_unstable_derivative_timeseries(test_catalog: BrainCatalog) -> None:
    """Validator must reject ts_delta/ts_zscore directly wrapping discrete derivative fields."""
    validator = StrictAstPreflightValidator(test_catalog)

    # Direct discrete derivative inside ts_delta or ts_zscore -> MUST FAIL
    bad_expr1 = "ts_delta(analyst_revision_rank_derivative, 5)"
    is_valid1, errors1 = validator.validate_expression(bad_expr1)
    assert not is_valid1
    assert any("SPARSE_DERIVATIVE" in e or "DISCRETE_DERIVATIVE" in e for e in errors1), errors1

    bad_expr2 = "ts_zscore(growth_potential_rank_derivative, 10)"
    is_valid2, errors2 = validator.validate_expression(bad_expr2)
    assert not is_valid2
    assert any("SPARSE_DERIVATIVE" in e or "DISCRETE_DERIVATIVE" in e for e in errors2), errors2

    # When smoothed via ts_decay_linear or ts_mean -> SHOULD BE ADMITTED (if valid)
    good_expr = "ts_zscore(ts_decay_linear(analyst_revision_rank_derivative, 5), 20)"
    is_valid3, errors3 = validator.validate_expression(good_expr)
    assert is_valid3, f"Expected smoothed derivative to pass validator, got: {errors3}"


def test_ast_validator_rejects_excessive_group_operator_nesting(test_catalog: BrainCatalog) -> None:
    """Validator must reject expressions nesting group operators more than 2 levels deep."""
    validator = StrictAstPreflightValidator(test_catalog)

    # 3 nested group operators: group_neutralize -> group_rank -> group_zscore -> MUST FAIL
    excessive_expr = "group_neutralize(group_rank(group_zscore(ebitda, subindustry), industry), sector)"
    is_valid, errors = validator.validate_expression(excessive_expr)
    assert not is_valid
    assert any("EXCESSIVE_GROUP_OPERATOR_NESTING" in e for e in errors), errors

    # 2 nested group operators: group_neutralize(group_zscore(ebitda, subindustry), industry) -> ALLOWED
    allowed_expr = "group_neutralize(group_zscore(ebitda, subindustry), industry)"
    is_valid_allowed, errors_allowed = validator.validate_expression(allowed_expr)
    assert is_valid_allowed, f"Expected 2-level group operator to pass, got: {errors_allowed}"


def test_fitness_mechanics_prompt_directives_updated(test_catalog: BrainCatalog) -> None:
    """Prompts in AlphaAgent must contain updated Fitness floor 0.125 and Anti-Frankenstein directives."""
    agent = AlphaAgent(catalog=test_catalog)
    cand = AlphaCandidate(candidate_id="cand-test", expression="divide(ebitda, debt)", fingerprint="fp-test")
    hyp = ResearchHypothesis(hypothesis_id="hyp-1", statement="Test statement")

    sys_p, _ = agent._build_refinement_prompt(candidate=cand, hypothesis=hyp)

    # Must state that turnover < 12.5% is NOT penalized
    assert "not penalized" in sys_p.lower() or "never penalized" in sys_p.lower()

    # Must warn against Frankenstein Expressions (mixing fundamental with raw derivatives without smoothing)
    assert "low-frequency" in sys_p.lower() or "fundamental" in sys_p.lower()
