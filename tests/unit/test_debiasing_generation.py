"""Unit tests verifying de-biasing and operator diversity across generation, catalog sync, and transformations."""

from __future__ import annotations

from datetime import datetime, timezone

from brain_research.adapters.catalog_sync import _map_recommended_operators
from brain_research.application.generation import (
    AlphaGenerator,
    generate_taxonomy_expressions,
)
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.config import Settings
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.models import ResearchClaim, ResearchPacket
from brain_research.domain.transformations import ASTGeneticEngine, MCTSMutationEngine


def _sample_packet(packet_id: str, hypothesis: str) -> ResearchPacket:
    return ResearchPacket(
        packet_id=packet_id,
        source_manifest=["source-hash-1"],
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Multi-archetype alpha diversification",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis=hypothesis,
        formula_patterns=[],
        created_at=datetime.now(timezone.utc),
    )


def test_system_prompt_contains_5_diverse_archetypes() -> None:
    """Verify system prompt contains the 5 Alpha Archetypes defined in the architectural decision."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    client = OpenAICompatibleClient(Settings())
    generator = AlphaGenerator(client=client, catalog=catalog)

    packet = _sample_packet("pkt-debias-1", "Multi-archetype alpha diversification")

    # Mock client complete_json to inspect the generated system prompt
    captured_prompts: dict[str, str] = {}

    def mock_complete_json(*args: object, **kwargs: object) -> object:
        captured_prompts["system"] = str(kwargs.get("system", ""))
        captured_prompts["user"] = str(kwargs.get("user", ""))
        model_cls: type = kwargs.get("response_model")  # type: ignore[assignment]
        return model_cls(hypothesis="Archetype exploration", expressions=["rank(close)"])

    client.complete_json = mock_complete_json  # type: ignore[assignment]
    generator.generate(packet)

    system_prompt = captured_prompts.get("system", "")
    assert "ECONOMIC INTUITIONS & DIVERSE ALPHA ARCHETYPES:" in system_prompt

    # Archetype 1: Conditional Trigger & Regime Switching
    assert "Archetype 1: Conditional Trigger & Regime Switching" in system_prompt
    assert "trade_when" in system_prompt
    assert "if_else" in system_prompt
    assert "greater" in system_prompt
    assert "less" in system_prompt

    # Archetype 2: Residual & Market Orthogonalization
    assert "Archetype 2: Residual & Market Orthogonalization" in system_prompt
    assert "ts_regression" in system_prompt
    assert "ts_corr" in system_prompt
    assert "ts_covariance" in system_prompt

    # Archetype 3: High-Order Moments & Distribution
    assert "Archetype 3: High-Order Moments & Distribution" in system_prompt
    assert "ts_skewness" in system_prompt
    assert "ts_kurtosis" in system_prompt
    assert "ts_av_diff" in system_prompt
    assert "ts_std_dev" in system_prompt

    # Archetype 4: Robust Transformation & Bounding
    assert "Archetype 4: Robust Transformation & Bounding" in system_prompt
    assert "winsorize" in system_prompt
    assert "bucket" in system_prompt
    assert "clip" in system_prompt
    assert "quantile" in system_prompt
    assert "signed_power" in system_prompt

    # Archetype 5: Multi-Factor Additive / Dispersion
    assert "Archetype 5: Multi-Factor Additive / Dispersion" in system_prompt
    assert "group_zscore" in system_prompt
    assert "group_scale" in system_prompt
    assert "group_median" in system_prompt
    assert "group_mean" in system_prompt
    assert "add" in system_prompt

    # Validate that all 5 archetype expressions in system prompt are 100% valid FASTEXPR expressions
    archetype_expressions = [
        "trade_when(greater(volume, ts_mean(volume, 20)), if_else(less(close, open), group_rank(sales, subindustry), subtract(0, group_rank(liabilities, subindustry))), -1)",
        "group_neutralize(ts_regression(returns, ts_covariance(close, volume, 20), 40), subindustry)",
        "group_rank(divide(subtract(ts_av_diff(close, 20), ts_skewness(returns, 20)), add(ts_std_dev(returns, 20), 0.001)), subindustry)",
        "bucket(clip(winsorize(signed_power(group_zscore(divide(operating_income, add(assets, 0.001)), subindustry), 2), 3), -2.5, 2.5), 10)",
        "add(group_zscore(divide(sales, add(assets, 0.001)), subindustry), group_scale(subtract(close, group_mean(close, subindustry)), subindustry))",
    ]
    for expr in archetype_expressions:
        assert expr in system_prompt, f"Expression {expr} must be present in system prompt"
        val = compiler.validate(expr)
        assert val.valid, f"Archetype expression '{expr}' failed validation: {val.errors}"


def test_expression_priority_debiasing_and_operator_family_coverage() -> None:
    """Verify _expression_priority does not unfairly privilege ts_decay_linear/group_neutralize

    and rewards operator family coverage, entropy, and AST novelty.
    """
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    client = OpenAICompatibleClient(Settings())
    packet = _sample_packet("pkt-debias-2", "Debiased ranking")

    # Two identical expressions except smoothing operator: ts_decay_linear vs ts_mean
    expr_decay = "ts_decay_linear(group_neutralize(multiply(sales, volume), subindustry), 10)"
    expr_mean = "ts_mean(group_neutralize(multiply(sales, volume), subindustry), 10)"

    # We mock client to return both expressions
    def mock_complete_json(*args: object, **kwargs: object) -> object:
        model_cls: type = kwargs.get("response_model")  # type: ignore[assignment]
        return model_cls(hypothesis="Priority testing", expressions=[expr_decay, expr_mean])

    generator_2 = AlphaGenerator(client=client, catalog=catalog, max_candidates=2)
    client.complete_json = mock_complete_json  # type: ignore[assignment]
    res = generator_2.generate(packet)
    ranked_exprs = [c.expression for c in res.candidates]

    # Both expressions should be valid
    norm_decay = compiler.validate(expr_decay).normalized_expression
    norm_mean = compiler.validate(expr_mean).normalized_expression
    assert len(ranked_exprs) == 2
    assert norm_decay in ranked_exprs
    assert norm_mean in ranked_exprs

    # Multi-family expressions spanning 3+ families should rank competitively with AST Novelty
    archetype_trigger = "trade_when(greater(volume, ts_mean(volume, 20)), if_else(less(close, open), group_rank(sales, subindustry), subtract(0, group_rank(liabilities, subindustry))), -1)"
    archetype_dispersion = "add(group_zscore(divide(sales, add(assets, 0.001)), subindustry), group_scale(subtract(close, group_mean(close, subindustry)), subindustry))"

    generator_3 = AlphaGenerator(client=client, catalog=catalog, max_candidates=3)
    def mock_archetypes(*args: object, **kwargs: object) -> object:
        model_cls: type = kwargs.get("response_model")  # type: ignore[assignment]
        return model_cls(hypothesis="Archetype testing", expressions=[archetype_trigger, expr_decay, archetype_dispersion])

    client.complete_json = mock_archetypes  # type: ignore[assignment]
    res_archetypes = generator_3.generate(packet)
    ranked_archetypes = [c.expression for c in res_archetypes.candidates]

    assert len(ranked_archetypes) == 3
    # Trigger archetype has 4 distinct families + novelty + smoothing, should rank top
    assert ranked_archetypes[0] == compiler.validate(archetype_trigger).normalized_expression


def test_taxonomy_expressions_diversity_and_validity() -> None:
    """Verify generate_taxonomy_expressions generates diverse structural patterns beyond ts_decay_linear."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    exprs = generate_taxonomy_expressions(catalog)

    assert len(exprs) >= 30, f"Expected at least 30 taxonomy expressions, got {len(exprs)}"

    # Check validity of every generated expression
    for expr in exprs:
        val = compiler.validate(expr)
        assert val.valid, f"Taxonomy expression '{expr}' failed validation: {val.errors}"

    # Verify diverse operator presence in taxonomy expressions
    has_decay_linear = any("ts_decay_linear" in e for e in exprs)
    has_group_zscore = any("group_zscore" in e for e in exprs)
    has_group_scale = any("group_scale" in e for e in exprs)
    has_winsorize = any("winsorize" in e for e in exprs)
    has_clip = any("clip" in e for e in exprs)
    has_if_else = any("if_else" in e for e in exprs)
    has_ts_mean = any("ts_mean" in e for e in exprs)
    has_ts_std_dev = any("ts_std_dev" in e for e in exprs)

    assert has_decay_linear, "Taxonomy must still include decay linear where appropriate"
    assert has_group_zscore, "Taxonomy must include group_zscore"
    assert has_group_scale, "Taxonomy must include group_scale"
    assert has_winsorize, "Taxonomy must include winsorize"
    assert has_clip, "Taxonomy must include clip"
    assert has_if_else, "Taxonomy must include if_else"
    assert has_ts_mean, "Taxonomy must include ts_mean"
    assert has_ts_std_dev, "Taxonomy must include ts_std_dev"

    # Verify ts_decay_linear does not dominate > 50% of the expressions
    decay_linear_count = sum(1 for e in exprs if "ts_decay_linear" in e)
    ratio = decay_linear_count / len(exprs)
    assert ratio < 0.40, f"ts_decay_linear ratio should be < 40%, got {ratio:.1%}"


def test_catalog_sync_recommended_operators_diversity() -> None:
    """Verify _map_recommended_operators exposes diverse operators across categories."""
    analyst_ops = _map_recommended_operators("matrix", "analyst")
    assert "ts_regression" in analyst_ops
    assert "winsorize" in analyst_ops
    assert "group_zscore" in analyst_ops

    fundamental_ops = _map_recommended_operators("matrix", "fundamental")
    assert "group_scale" in fundamental_ops
    assert "signed_power" in fundamental_ops
    assert "ts_av_diff" in fundamental_ops

    sentiment_ops = _map_recommended_operators("matrix", "sentiment")
    assert "ts_decay_exp_window" in sentiment_ops
    assert "trade_when" in sentiment_ops
    assert "if_else" in sentiment_ops

    price_ops = _map_recommended_operators("matrix", "price")
    assert "ts_regression" in price_ops
    assert "ts_corr" in price_ops
    assert "ts_covariance" in price_ops
    assert "ts_skewness" in price_ops
    assert "ts_kurtosis" in price_ops

    vector_ops = _map_recommended_operators("vector", "market")
    assert "vec_avg" in vector_ops or "vec_sum" in vector_ops


def test_transformation_engines_extended_operator_mutations() -> None:
    """Verify ASTGeneticEngine and MCTSMutationEngine cover expanded operator mutations."""
    catalog = default_catalog()
    genetic_engine = ASTGeneticEngine(catalog)
    mcts_engine = MCTSMutationEngine(catalog)

    # 1. ASTGeneticEngine operator perturbation covers high-order moments and robust transforms
    variants_skew = genetic_engine.operator_perturbation("ts_skewness(returns, 20)")
    assert any("ts_kurtosis" in v for v in variants_skew), f"Expected ts_kurtosis variant from ts_skewness: {variants_skew}"

    variants_corr = genetic_engine.operator_perturbation("ts_corr(close, volume, 20)")
    assert any("ts_covariance" in v for v in variants_corr), f"Expected ts_covariance variant from ts_corr: {variants_corr}"

    variants_group = genetic_engine.operator_perturbation("group_rank(sales, subindustry)")
    assert any("group_scale" in v or "group_zscore" in v for v in variants_group), (
        f"Expected group_scale or group_zscore variant: {variants_group}"
    )

    # 2. MCTSMutationEngine generates step mutations across expanded operators
    mutations = mcts_engine.generate_step_mutations("group_neutralize(sales, subindustry)", step=1)
    assert any("group_zscore" in m for m in mutations), f"Expected group_zscore in mutations: {mutations}"

    step3_mutations = mcts_engine.generate_step_mutations("group_rank(sales, subindustry)", step=3)
    assert any("winsorize" in m or "ts_decay_exp_window" in m for m in step3_mutations), (
        f"Expected winsorize or ts_decay_exp_window in step 3: {step3_mutations}"
    )

def test_cross_dataset_pairing_engine_dynamic_and_diversified() -> None:
    """Verify CrossDatasetPairingEngine produces dynamic, diverse expressions across archetypes."""
    from brain_research.application.generation import CrossDatasetPairingEngine

    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    # 1. With catalog provided
    paired_with_cat = CrossDatasetPairingEngine.generate_paired_expressions(catalog)
    assert len(paired_with_cat) >= 20
    for expr in paired_with_cat:
        val = compiler.validate(expr)
        assert val.valid, f"Expression '{expr}' failed validation: {val.errors}"
        # Must not divide by market cap
        assert "/ cap" not in expr.lower()
        assert ", cap)" not in expr.lower()

    # Verify presence of multiple mathematical archetypes in catalog expressions
    joined_cat = " ".join(paired_with_cat)
    # Archetype 1: Smoothing / Decay
    assert "ts_decay_linear" in joined_cat or "ts_mean" in joined_cat or "ts_decay_exp_window" in joined_cat
    # Archetype 2: Additive / Dispersion
    assert "add(" in joined_cat and "group_zscore(" in joined_cat and "group_scale(" in joined_cat
    # Archetype 3: Robust bounding
    assert "clip(" in joined_cat and "winsorize(" in joined_cat
    # Archetype 4: Conditional trigger
    assert "if_else(" in joined_cat and "greater(" in joined_cat
    # Archetype 5: Volatility / Ratio
    assert "divide(" in joined_cat and "ts_std_dev(" in joined_cat

    # 2. With catalog is None
    paired_none = CrossDatasetPairingEngine.generate_paired_expressions(None)
    assert len(paired_none) >= 20
    for expr in paired_none:
        val = compiler.validate(expr)
        assert val.valid, f"None-catalog expression '{expr}' failed validation: {val.errors}"
        assert "/ cap" not in expr.lower()
        assert ", cap)" not in expr.lower()

    joined_none = " ".join(paired_none)
    assert "ts_decay_linear" in joined_none or "ts_mean" in joined_none
    assert "add(" in joined_none and "group_zscore(" in joined_none
    assert "clip(" in joined_none and "winsorize(" in joined_none
    assert "if_else(" in joined_none and "greater(" in joined_none
    assert "divide(" in joined_none and "ts_std_dev(" in joined_none


def test_catalog_fallback_expressions_diversity() -> None:
    """Verify _catalog_fallback_expressions generates economically diverse operator families."""
    from brain_research.application.generation import _catalog_fallback_expressions

    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    fallbacks = _catalog_fallback_expressions(catalog, limit=12)
    assert len(fallbacks) == 12

    for expr in fallbacks:
        val = compiler.validate(expr)
        assert val.valid, f"Fallback expression '{expr}' failed validation: {val.errors}"

    joined = " ".join(fallbacks)
    # Check representation across required operator families
    assert "ts_decay_linear" in joined
    assert "ts_mean" in joined
    assert "ts_zscore" in joined
    assert "group_zscore" in joined
    assert "rank" in joined
    assert "winsorize" in joined


def test_prior_feedback_guidance_and_failure_lessons() -> None:
    """Verify _build_prior_feedback guidance encourages orthogonal exploration and diverse operators."""
    from brain_research.application.generation import _build_prior_feedback
    from brain_research.domain.models import (
        AlphaCandidate,
        CandidateExperiment,
        EvaluationDecision,
        ExecutionMode,
        ExternalOperationStatus,
        SimulationResult,
    )

    def _make_exp(cid: str, expr: str, sharpe: float, turnover: float, fitness: float, passed: bool, reasons: list[str]) -> CandidateExperiment:
        return CandidateExperiment(
            candidate=AlphaCandidate(candidate_id=cid, expression=expr, fingerprint=f"fp-{cid}"),
            simulation=SimulationResult(
                operation_key=f"op-{cid}",
                candidate_id=cid,
                status=ExternalOperationStatus.SUCCEEDED,
                execution_mode=ExecutionMode.REAL,
                metrics={"sharpe": sharpe, "turnover": turnover, "fitness": fitness},
            ),
            evaluation=EvaluationDecision(
                candidate_id=cid,
                policy_version="p1",
                passed=passed,
                rejection_reasons=reasons,
            ),
            rejection_reasons=reasons,
        )

    # Test positive item
    pos_exp = _make_exp("pos-1", "ts_decay_linear(rank(close), 10)", sharpe=1.6, turnover=0.35, fitness=1.5, passed=True, reasons=[])
    fb_pos = _build_prior_feedback([pos_exp])
    assert "Positive Pattern: Keep this structural pattern." not in fb_pos
    assert "Preserve the underlying economic hypothesis while exploring orthogonal mathematical formulations" in fb_pos

    # Test Turnover failure lesson
    to_exp = _make_exp("to-1", "rank(close)", sharpe=1.3, turnover=0.85, fitness=1.0, passed=False, reasons=["HIGH_TURNOVER"])
    fb_to = _build_prior_feedback([to_exp])
    assert "toán tử làm mịn đa dạng" in fb_to

    # Test Concentrated Weight failure lesson
    cw_exp = _make_exp("cw-1", "ts_decay_linear(close, 10)", sharpe=1.4, turnover=0.4, fitness=1.0, passed=False, reasons=["CONCENTRATED_WEIGHT"])
    fb_cw = _build_prior_feedback([cw_exp])
    assert "toán tử phân bổ/chuẩn hóa đa dạng" in fb_cw
    assert "clip" in fb_cw or "winsorize" in fb_cw

    # Test Low Sharpe failure lesson
    ls_exp = _make_exp("ls-1", "close", sharpe=0.8, turnover=0.2, fitness=0.5, passed=False, reasons=["LOW_SHARPE"])
    fb_ls = _build_prior_feedback([ls_exp])
    assert "Combine with ts_rank or ts_zscore." not in fb_ls
    assert "diverse operator families" in fb_ls


def test_correlation_feedback_capping_and_balanced_guidance() -> None:
    """Verify _build_correlation_feedback caps examples, extracts themes, and avoids rigid directives."""
    from brain_research.application.generation import _build_correlation_feedback

    # Provide 10 correlated expressions
    many_corrs = [
        {"expression": f"divide(close_{i}, cap)", "correlated_alpha_id": f"alpha_{i}", "max_correlation": 0.85}
        for i in range(10)
    ]
    fb = _build_correlation_feedback(many_corrs)

    # Must cap raw examples to at most 3
    raw_count = fb.count("- AVOID expressions structurally similar to:")
    assert raw_count <= 3
    assert "additional correlated expressions summarized" in fb

    # Must extract saturated factor themes and tokens
    assert "Saturated factor themes identified:" in fb
    assert "Saturated denominator tokens to avoid: cap" in fb

    # Rigid directives must be absent
    assert "MUST use 'equity', 'assets', or 'liabilities' as fundamental scaling denominators instead." not in fb
    assert "MUST consider additive combination 'add(group_rank(...), group_rank(...))' instead of purely multiplicative 'multiply(...)'." not in fb

    # Balanced guidance must be present
    assert "Explore alternative scaling metrics (such as 'equity', 'assets', or 'liabilities')" in fb
    assert "Encourage orthogonal operator combinations" in fb
