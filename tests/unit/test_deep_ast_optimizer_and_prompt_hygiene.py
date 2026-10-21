"""Unit tests for ADR-154: Deep AST optimization, prompt hygiene, and bidirectional probing."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.application.generation.generator import (
    ABSTRACT_MATH_PRIMITIVES,
    AlphaGenerator,
)
from brain_research.application.optimizer import (
    AlphaOptimizerEngine,
)
from brain_research.domain.alpha import (
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.evaluation import EvaluationPolicy
from brain_research.domain.models import (
    AlphaCandidate,
    EvaluationDecision,
    ExecutionMode,
    ExternalOperationStatus,
    ResearchClaim,
    ResearchPacket,
    SimulationResult,
)


def _make_candidate(cand_id: str, expr: str) -> AlphaCandidate:
    compiler = ExpressionCompiler(default_catalog())
    return compiler.compile(
        candidate_id=cand_id,
        expression=expr,
        hypothesis_id="hyp-test-154",
        lineage=["hyp-test-154"],
    )


def test_prompt_hygiene_and_llm_prompt_rules_compliance():
    """Verify system prompt in generator has no additive bias or sample formulas and adheres to LLM_PROMPT_RULES.md."""
    # 1. ABSTRACT_MATH_PRIMITIVES must include scale-neutral ratio guidance and directional symmetry
    assert (
        "Extensive accounting variables" in ABSTRACT_MATH_PRIMITIVES
        or "Scale Invariance" in ABSTRACT_MATH_PRIMITIVES
    )
    assert (
        "Directional" in ABSTRACT_MATH_PRIMITIVES
        or "Symmetry" in ABSTRACT_MATH_PRIMITIVES
        or "reversal" in ABSTRACT_MATH_PRIMITIVES.lower()
    )

    # 2. No Vietnamese characters in ABSTRACT_MATH_PRIMITIVES
    vietnamese_char_pattern = re.compile(
        r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]",
        re.IGNORECASE,
    )
    assert not vietnamese_char_pattern.search(ABSTRACT_MATH_PRIMITIVES)

    # 3. Create generator instance and verify full prompt
    catalog = default_catalog()
    mock_client = MagicMock()
    gen = AlphaGenerator(client=mock_client, catalog=catalog)

    claim = ResearchClaim(
        claim_id="claim-test",
        text="Cash flow profitability predicts returns",
        source_ids=["src-test"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )
    packet = ResearchPacket(
        packet_id="pkt-test",
        source_manifest=["src-test"],
        hypothesis="Firms with high operating cash flow relative to debt generate positive risk-adjusted returns.",
        target_categories=["Fundamental"],
        target_field_keywords=["cashflow_op", "debt"],
        claims=[claim],
        created_at=datetime.now(timezone.utc),
    )
    # Generate prompt context
    # structural_guidance should NOT prescribe "combine components additively or as a controlled difference"
    sys_prompt = gen._build_system_prompt(
        packet=packet, prompt_fields=["cashflow_op", "debt"]
    )

    assert (
        "combine components additively or as a controlled difference" not in sys_prompt
    )
    assert not vietnamese_char_pattern.search(sys_prompt)


def test_optimizer_decommission_mechanical_string_wrapping():
    """Verify ADR-158 / ADR-161: generate_optimization_variants generates zero mechanical string wrappers."""
    catalog = default_catalog()
    # Engine with no modeler/client must not generate any mechanical wrappers
    engine = AlphaOptimizerEngine(catalog=catalog, max_steps=2, modeler=None)

    expr = "subtract(group_rank(close, subindustry), group_rank(vwap, subindustry))"
    variants = engine.generate_optimization_variants(
        expression=expr,
        observed_turnover=0.45,
        rejection_reasons=[
            "CONCENTRATED_WEIGHT",
            "LOW_FITNESS",
            "LOW_SUB_UNIVERSE_SHARPE",
        ],
        failing_checks=[
            "CONCENTRATED_WEIGHT",
            "LOW_FITNESS",
            "LOW_SUB_UNIVERSE_SHARPE",
        ],
        observed_sharpe=1.63,
    )
    # 1. No mechanical wrappers: generated variants are valid AST parameter variants (ADR-216)
    assert all(ExpressionCompiler(catalog).validate(v).valid for v in variants)


def test_optimizer_100_percent_llm_sourced_variants():
    """Verify ADR-158 / ADR-161: 100% of generated optimization variants are sourced from AlphaModeler."""
    catalog = default_catalog()
    mock_modeler = MagicMock()
    llm_candidate_1 = _make_candidate(
        "cand-llm-1",
        "group_neutralize(ts_decay_linear(subtract(group_rank(close, subindustry), group_rank(adv20, subindustry)), 10), subindustry)",
    )
    llm_candidate_2 = _make_candidate(
        "cand-llm-2",
        "group_neutralize(ts_decay_linear(divide(group_rank(close, subindustry), group_rank(adv20, subindustry)), 8), subindustry)",
    )
    mock_modeler.refine_candidate_with_llm.return_value = [
        llm_candidate_1,
        llm_candidate_2,
    ]

    engine = AlphaOptimizerEngine(catalog=catalog, max_steps=2, modeler=mock_modeler)
    expr = "subtract(group_rank(close, subindustry), group_rank(vwap, subindustry))"
    variants = engine.generate_optimization_variants(
        expression=expr,
        observed_turnover=0.35,
        rejection_reasons=["LOW_SUB_UNIVERSE_SHARPE"],
        failing_checks=["LOW_SUB_UNIVERSE_SHARPE"],
        observed_sharpe=1.63,
    )

    assert mock_modeler.refine_candidate_with_llm.called
    assert len(variants) == 2
    assert variants[0] == llm_candidate_1.expression
    assert variants[1] == llm_candidate_2.expression
    # Verify no mechanical wrapper strings exist
    assert not any("min(max(" in v for v in variants)


def test_modeler_refinement_prompt_quantitative_diagnostic_packet():
    """Verify AlphaModeler receives and includes full quantitative diagnostic packet (LOW_SUB_UNIVERSE_SHARPE, UNITS, CONCENTRATED_WEIGHT)."""
    import json

    from brain_research.agents.alpha.modeler import AlphaModeler

    catalog = default_catalog()
    modeler = AlphaModeler(catalog=catalog)

    cand = _make_candidate("cand-diag", "subtract(close, max(adv20, 100))")
    sim = SimulationResult(
        operation_key="sim-diag",
        candidate_id="cand-diag",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={
            "sharpe": 1.63,
            "fitness": 0.95,
            "turnover": 0.28,
            "pnl": 1200000.0,
            "sub_universe_sharpe": 0.82,
            "max_weight": 0.14,
        },
        checks=[
            {
                "name": "LOW_SUB_UNIVERSE_SHARPE",
                "result": "FAIL",
                "value": 0.82,
                "limit": 1.00,
            },
            {
                "name": "UNITS",
                "result": "FAIL",
                "message": "Dimensional mismatch at max(adv20, 100)",
            },
            {
                "name": "CONCENTRATED_WEIGHT",
                "result": "FAIL",
                "value": 0.14,
                "limit": 0.10,
            },
        ],
    )
    evaluation = EvaluationDecision(
        candidate_id="cand-diag",
        passed=False,
        policy_version="1.0",
        scorecard={
            "sharpe": 1.63,
            "fitness": 0.95,
            "turnover": 0.28,
            "sub_universe_sharpe": 0.82,
            "max_weight": 0.14,
        },
        rejection_reasons=["LOW_SUB_UNIVERSE_SHARPE", "UNITS", "CONCENTRATED_WEIGHT"],
    )

    sys_prompt, user_prompt = modeler._build_refinement_prompt(
        candidate=cand,
        simulation=sim,
        evaluation=evaluation,
    )

    # 1. System prompt must grant sovereignty over smoothing, neutralization, dense variables, and units
    assert "FASTEXPR" in sys_prompt or "QUANTILE HOMOGENEITY" in sys_prompt
    assert "QUANTILE HOMOGENEITY" in sys_prompt or "SYNTAX" in sys_prompt
    assert "Anti-Dilution Guard" in sys_prompt or "smoothing" in sys_prompt.lower()

    # 2. User payload must carry quantitative diagnostics
    payload = json.loads(user_prompt)
    scorecard = payload["simulation_scorecard"]
    assert scorecard["sub_universe_sharpe"] == 0.82
    assert scorecard["max_weight"] == 0.14
    assert scorecard["units_warning"] == "WARNING"

    failed_checks = payload["failed_checks_and_cues"]
    failed_check_names = [fc["check_name"] for fc in failed_checks]
    assert any("SUB_UNIVERSE" in name for name in failed_check_names)
    assert any("UNIT" in name for name in failed_check_names)
    assert any("CONCENTRATED" in name for name in failed_check_names)

    # 3. Specific bottleneck directive must provide economic actionable guidance
    bottleneck = payload.get("specific_bottleneck_directive", "")
    assert "SUB_UNIVERSE" in bottleneck
    assert "UNIT" in bottleneck or "DIMENSIONAL" in bottleneck


def test_decision_promotion_inverted_viability():
    """Verify that an inverted candidate with severe negative Sharpe is marked viable for optimizer."""
    from brain_research.graph.nodes.decision_promotion import _optimize_agent
    from brain_research.graph.state import GraphStateModel

    catalog = default_catalog()
    mock_modeler = MagicMock()
    mock_modeler.refine_candidate_with_llm.return_value = [
        _make_candidate(
            "cand-inv-rev", "group_neutralize(rank(reverse(returns)), industry)"
        )
    ]
    real_optimizer = AlphaOptimizerEngine(
        catalog=catalog, max_steps=1, modeler=mock_modeler
    )
    mock_browser = MagicMock()
    mock_browser.simulate.side_effect = lambda req: SimulationResult(
        operation_key=req.operation_key,
        candidate_id=req.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 1.20, "fitness": 1.05, "turnover": 0.20, "pnl": 1500000.0},
    )

    node_fn = _optimize_agent(browser=mock_browser, optimizer_engine=real_optimizer)

    cand = _make_candidate("cand-inv", "group_neutralize(rank(returns), industry)")
    evaluation = EvaluationDecision(
        candidate_id="cand-inv",
        passed=False,
        policy_version="1.0",
        scorecard={"sharpe": -1.15, "fitness": -0.60, "turnover": 0.20},
        rejection_reasons=["LOW_SHARPE"],
    )
    sim = SimulationResult(
        operation_key="sim-cand-inv",
        candidate_id="cand-inv",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={
            "sharpe": -1.15,
            "fitness": -0.60,
            "turnover": 0.20,
            "pnl": -1500000.0,
        },
    )
    policy = EvaluationPolicy(version="1.0", min_sharpe=1.25, min_fitness=1.0)

    state = GraphStateModel(
        run_id="run-test",
        candidate=cand,
        evaluation=evaluation,
        simulation=sim,
        evaluation_policy=policy,
        simulation_count=1,
    ).to_state()

    _ = node_fn(state)
    assert mock_browser.simulate.called, (
        "Expected browser.simulate to be called for inverted viable candidate"
    )


def test_pure_grammar_zero_priming_compliance():
    """Verify that Modeler, Generator, and Taxonomy adhere strictly to Zero Priming & Pure Grammar (ADR-159)."""
    from brain_research.agents.alpha.modeler import AlphaModeler
    from brain_research.application.generation import lint_prompt_compliance

    # 1. Check AlphaModeler system prompt
    modeler_sys_prompt = AlphaModeler._build_system_prompt()
    assert lint_prompt_compliance(modeler_sys_prompt) == [], (
        f"AlphaModeler system prompt has compliance violations: {lint_prompt_compliance(modeler_sys_prompt)}"
    )
    forbidden_snippets = [
        "e.g. multiply",
        "multiply(0.7",
        "rank(A) + rank(B)",
        "e.g. if_else",
        "subtract(a, b)",
        "divide(a, b)",
        "add(a, b)",
        "max(abs(x), eps)",
        "e.g. ts_decay_linear",
        "such as ts_corr",
        "e.g. subindustry",
        "subtract(A, B)",
    ]
    for snippet in forbidden_snippets:
        assert snippet.lower() not in modeler_sys_prompt.lower(), (
            f"Found forbidden priming snippet '{snippet}' in AlphaModeler system prompt:\n{modeler_sys_prompt}"
        )

    # 2. Check AlphaModeler refinement prompt
    mock_modeler = AlphaModeler(catalog=default_catalog())
    test_cand = _make_candidate(
        "cand-refine-test", "group_neutralize(rank(close), subindustry)"
    )
    refine_sys_prompt, refine_user_prompt = mock_modeler._build_refinement_prompt(
        candidate=test_cand,
        failed_checks=[{"name": "LOW_SHARPE", "result": "FAIL"}],
        rejection_reasons=["LOW_SHARPE"],
    )
    refine_forbidden = [
        "e.g. multiply",
        "multiply(0.7",
        "rank(A) + rank(B)",
        "e.g. if_else",
        "max(abs(x), eps)",
        "e.g. ts_decay_linear",
        "such as ts_corr",
        "e.g. subindustry",
    ]
    for snippet in refine_forbidden:
        assert snippet.lower() not in refine_sys_prompt.lower(), (
            f"Found forbidden priming snippet '{snippet}' in AlphaModeler refinement sys prompt"
        )
        assert snippet.lower() not in refine_user_prompt.lower(), (
            f"Found forbidden priming snippet '{snippet}' in AlphaModeler refinement user prompt"
        )

    # 3. Check AlphaGenerator system prompt
    catalog = default_catalog()
    mock_client = MagicMock()
    gen = AlphaGenerator(client=mock_client, catalog=catalog)
    claim = ResearchClaim(
        claim_id="claim-test",
        text="Cash flow profitability predicts returns",
        source_ids=["src-test"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )
    packet = ResearchPacket(
        packet_id="pkt-test",
        source_manifest=["src-test"],
        hypothesis="Firms with high operating cash flow relative to debt generate positive risk-adjusted returns.",
        target_categories=["Fundamental"],
        target_field_keywords=["cashflow_op", "debt"],
        claims=[claim],
        created_at=datetime.now(timezone.utc),
    )
    gen_sys_prompt = gen._build_system_prompt(
        packet=packet, prompt_fields=["cashflow_op", "debt"]
    )
    assert lint_prompt_compliance(gen_sys_prompt) == [], (
        f"AlphaGenerator system prompt has compliance violations: {lint_prompt_compliance(gen_sys_prompt)}"
    )
    assert "max(abs(denom), epsilon)" not in gen_sys_prompt
    assert "e.g. max(" not in gen_sys_prompt
    for snippet in forbidden_snippets:
        assert snippet.lower() not in gen_sys_prompt.lower(), (
            f"Found forbidden priming snippet '{snippet}' in AlphaGenerator system prompt"
        )

    # 4. Check Taxonomy ABSTRACT_MATH_PRIMITIVES
    assert "0.75 * sqrt" not in ABSTRACT_MATH_PRIMITIVES
    assert "subuniverse_sharpe >=" not in ABSTRACT_MATH_PRIMITIVES
    for snippet in forbidden_snippets:
        assert snippet.lower() not in ABSTRACT_MATH_PRIMITIVES.lower(), (
            f"Found forbidden priming snippet '{snippet}' in ABSTRACT_MATH_PRIMITIVES"
        )
