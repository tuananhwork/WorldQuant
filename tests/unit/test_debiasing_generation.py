"""Unit tests verifying de-biasing and operator diversity across generation, catalog sync, and transformations."""

from __future__ import annotations

from datetime import datetime, timezone

from brain_research.adapters.catalog_sync import _map_recommended_operators
from brain_research.application.generation import (
    AlphaGenerator,
    generate_taxonomy_expressions,
    generate_technical_drivers,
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


def test_system_prompt_anti_bias_no_formula_examples_and_catalog_derived_constraints() -> (
    None
):
    """Verify system prompt has NO fixed formula examples, NO fixed named operator lists,
    and builds instructions dynamically from catalog metadata and dynamic safety/schema constraints.
    """
    import re

    catalog = default_catalog()
    client = OpenAICompatibleClient(Settings())
    generator = AlphaGenerator(client=client, catalog=catalog)

    packet = _sample_packet("pkt-debias-1", "Anti-bias diversification")

    captured_prompts: dict[str, str] = {}

    def mock_complete_json(*args: object, **kwargs: object) -> object:
        captured_prompts["system"] = str(kwargs.get("system", ""))
        captured_prompts["user"] = str(kwargs.get("user", ""))
        model_cls: type = kwargs.get("response_model")  # type: ignore[assignment]
        return model_cls(
            hypothesis="Hypothesis without formula bias", expressions=["rank(close)"]
        )

    client.complete_json = mock_complete_json  # type: ignore[assignment]
    generator.generate(packet)

    system_prompt = captured_prompts.get("system", "")

    # 1. Prove prompt has NO archetype formula examples
    prior_archetype_formulas = [
        "trade_when(greater(volume, ts_mean(volume, 20)), if_else(less(close, open), group_rank(sales, subindustry), subtract(0, group_rank(liabilities, subindustry))), -1)",
        "group_neutralize(ts_regression(returns, ts_covariance(close, volume, 20), 40), subindustry)",
        "group_rank(divide(subtract(ts_av_diff(close, 20), ts_skewness(returns, 20)), add(ts_std_dev(returns, 20), 0.001)), subindustry)",
        "bucket(clip(winsorize(signed_power(group_zscore(divide(operating_income, add(assets, 0.001)), subindustry), 2), 3), -2.5, 2.5), 10)",
        "add(group_zscore(divide(sales, add(assets, 0.001)), subindustry), group_scale(subtract(close, group_mean(close, subindustry)), subindustry))",
    ]
    for formula in prior_archetype_formulas:
        assert formula not in system_prompt, (
            f"Formula example '{formula}' must NOT be in system prompt"
        )

    # Generic check: no formula expressions with field arguments in system prompt
    assert not re.search(
        r"\b[a-z_][a-z0-9_]*\s*\([^)]*\b(close|open|volume|sales|returns|assets)\b[^)]*\)",
        system_prompt,
    ), "System prompt must not contain formula examples with data fields"

    # 2. Prove prompt has NO fixed named operator lists
    assert "ECONOMIC INTUITIONS & DIVERSE ALPHA ARCHETYPES:" not in system_prompt
    assert "Archetype 1: Conditional Trigger" not in system_prompt
    assert "ts_zscore, ts_delta, ts_regression" not in system_prompt
    assert "group_rank, group_neutralize, group_zscore" not in system_prompt
    assert "e.g. ts_decay_linear" not in system_prompt

    # 3. Prove instructions are built from catalog metadata and dynamic safety/schema constraints
    assert "CATALOG METADATA:" in system_prompt
    assert "Available Operator Categories:" in system_prompt
    assert "FASTEXPR SYNTAX AND SCHEMA CONSTRAINTS:" in system_prompt
    assert "DYNAMIC SAFETY AND HYGIENE CONSTRAINTS:" in system_prompt
    assert "EXPLORATION AND DIVERSITY GUIDANCE:" in system_prompt
    assert (
        f"Return 1 to {generator.max_candidates} valid, distinct FASTEXPR expressions."
        in system_prompt
    )


def test_expression_priority_does_not_favor_named_operators() -> None:
    """Verify _expression_priority does not favor specific named operators over others
    in the same category/family when AST structure and inputs are identical.
    """
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    client = OpenAICompatibleClient(Settings())
    packet = _sample_packet("pkt-debias-neutral", "Anti-bias operator neutrality")

    # Group operators comparison: group_scale vs group_rank vs group_zscore
    expr_scale = "ts_decay_linear(group_scale(sales, subindustry), 10)"
    expr_rank = "ts_decay_linear(group_rank(sales, subindustry), 10)"
    expr_zscore = "ts_decay_linear(group_zscore(sales, subindustry), 10)"

    def mock_complete_group(*args: object, **kwargs: object) -> object:
        model_cls: type = kwargs.get("response_model")  # type: ignore[assignment]
        return model_cls(
            hypothesis="Neutrality test",
            expressions=[expr_rank, expr_scale, expr_zscore],
        )

    client.complete_json = mock_complete_group  # type: ignore[assignment]
    generator = AlphaGenerator(client=client, catalog=catalog, max_candidates=3)
    res = generator.generate(packet)
    ranked = [c.expression for c in res.candidates]

    # All three must be present and valid
    assert len(ranked) == 3
    assert compiler.validate(expr_scale).normalized_expression in ranked
    assert compiler.validate(expr_rank).normalized_expression in ranked
    assert compiler.validate(expr_zscore).normalized_expression in ranked

    # Time series stats: ts_skewness vs ts_kurtosis vs ts_std_dev
    expr_skew = "ts_decay_linear(ts_skewness(returns, 20), 10)"
    expr_kurt = "ts_decay_linear(ts_kurtosis(returns, 20), 10)"
    expr_std = "ts_decay_linear(ts_std_dev(returns, 20), 10)"

    def mock_complete_stats(*args: object, **kwargs: object) -> object:
        model_cls: type = kwargs.get("response_model")  # type: ignore[assignment]
        return model_cls(
            hypothesis="Stats neutrality test",
            expressions=[expr_std, expr_skew, expr_kurt],
        )

    client.complete_json = mock_complete_stats  # type: ignore[assignment]
    res_stats = generator.generate(packet)
    ranked_stats = [c.expression for c in res_stats.candidates]
    assert len(ranked_stats) == 3
    assert compiler.validate(expr_skew).normalized_expression in ranked_stats
    assert compiler.validate(expr_kurt).normalized_expression in ranked_stats
    assert compiler.validate(expr_std).normalized_expression in ranked_stats


def test_expression_priority_debiasing_and_operator_family_coverage() -> None:
    """Verify _expression_priority does not unfairly privilege ts_decay_linear/group_neutralize

    and rewards operator family coverage, entropy, and AST novelty.
    """
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    client = OpenAICompatibleClient(Settings())
    packet = _sample_packet("pkt-debias-2", "Debiased ranking")

    # Two identical expressions except smoothing operator: ts_decay_linear vs ts_mean
    expr_decay = (
        "ts_decay_linear(group_neutralize(multiply(sales, volume), subindustry), 10)"
    )
    expr_mean = "ts_mean(group_neutralize(multiply(sales, volume), subindustry), 10)"

    # We mock client to return both expressions
    def mock_complete_json(*args: object, **kwargs: object) -> object:
        model_cls: type = kwargs.get("response_model")  # type: ignore[assignment]
        return model_cls(
            hypothesis="Priority testing", expressions=[expr_decay, expr_mean]
        )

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
    archetype_dispersion = (
        "add(group_zscore(sales, subindustry), group_zscore(returns, subindustry))"
    )

    generator_3 = AlphaGenerator(client=client, catalog=catalog, max_candidates=3)

    def mock_archetypes(*args: object, **kwargs: object) -> object:
        model_cls: type = kwargs.get("response_model")  # type: ignore[assignment]
        return model_cls(
            hypothesis="Archetype testing",
            expressions=[archetype_trigger, expr_decay, archetype_dispersion],
        )

    client.complete_json = mock_archetypes  # type: ignore[assignment]
    res_archetypes = generator_3.generate(packet)
    ranked_archetypes = [c.expression for c in res_archetypes.candidates]

    assert len(ranked_archetypes) == 3
    # Trigger archetype has 4 distinct families + novelty + smoothing, should rank top
    assert (
        ranked_archetypes[0]
        == compiler.validate(archetype_trigger).normalized_expression
    )


def test_taxonomy_expressions_diversity_and_validity() -> None:
    """Verify generate_taxonomy_expressions fails closed by default and validates explicit candidates."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    assert generate_taxonomy_expressions(catalog) == []

    explicit_candidates = [
        "divide(liabilities, assets)",
        "ts_decay_linear(close, 10)",
        "group_zscore(returns, sector)",
        "invalid_op(close, 10)",
    ]
    exprs = generate_taxonomy_expressions(catalog, expressions=explicit_candidates)
    assert len(exprs) == 3
    for expr in exprs:
        val = compiler.validate(expr)
        assert val.valid, (
            f"Taxonomy expression '{expr}' failed validation: {val.errors}"
        )
    assert "invalid_op(close, 10)" not in exprs


def test_catalog_sync_recommended_operators_diversity() -> None:
    """Coarse metadata produces no unverified operator preference."""
    for data_type, category in (
        ("matrix", "analyst"),
        ("matrix", "fundamental"),
        ("matrix", "sentiment"),
        ("matrix", "price"),
        ("vector", "market"),
    ):
        assert _map_recommended_operators(data_type, category) == []


def test_transformation_engines_extended_operator_mutations() -> None:
    """Verify ASTGeneticEngine and MCTSMutationEngine cover expanded operator mutations."""
    catalog = default_catalog()
    genetic_engine = ASTGeneticEngine(catalog)
    mcts_engine = MCTSMutationEngine(catalog)

    # 1. ASTGeneticEngine operator perturbation covers high-order moments and robust transforms
    variants_skew = genetic_engine.operator_perturbation("ts_skewness(returns, 20)")
    assert any("ts_kurtosis" in v for v in variants_skew), (
        f"Expected ts_kurtosis variant from ts_skewness: {variants_skew}"
    )

    variants_corr = genetic_engine.operator_perturbation("ts_corr(close, volume, 20)")
    assert any("ts_covariance" in v for v in variants_corr), (
        f"Expected ts_covariance variant from ts_corr: {variants_corr}"
    )

    variants_group = genetic_engine.operator_perturbation(
        "group_rank(sales, subindustry)"
    )
    assert any("group_scale" in v or "group_zscore" in v for v in variants_group), (
        f"Expected group_scale or group_zscore variant: {variants_group}"
    )

    # 2. MCTSMutationEngine generates step mutations across expanded operators
    mutations = mcts_engine.generate_step_mutations(
        "group_neutralize(sales, subindustry)", step=1
    )
    assert any("group_zscore" in m for m in mutations), (
        f"Expected group_zscore in mutations: {mutations}"
    )

    step3_mutations = mcts_engine.generate_step_mutations(
        "group_rank(sales, subindustry)", step=3
    )
    assert any(
        "winsorize" in m or "ts_decay_exp_window" in m for m in step3_mutations
    ), f"Expected winsorize or ts_decay_exp_window in step 3: {step3_mutations}"


def test_cross_dataset_pairing_engine_dynamic_and_diversified() -> None:
    """Verify CrossDatasetPairingEngine fails closed by default and validates explicit expressions."""
    from brain_research.application.generation import CrossDatasetPairingEngine

    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    # Fail closed by default without explicit expressions
    assert CrossDatasetPairingEngine.generate_paired_expressions() == []
    assert CrossDatasetPairingEngine.generate_paired_expressions(catalog) == []
    assert CrossDatasetPairingEngine.generate_paired_expressions(None) == []

    explicit_exprs = [
        # Archetype 1: Smoothing / Decay
        "ts_decay_linear(group_rank(est_eps, subindustry), 10)",
        # Archetype 2: Additive / Dispersion
        "add(group_zscore(est_eps, subindustry), group_scale(returns, subindustry))",
        # Archetype 3: Robust bounding
        "clip(winsorize(multiply(est_sales, volume)), -2.5, 2.5)",
        # Archetype 4: Conditional trigger
        "if_else(greater(returns, 0), group_rank(est_eps, subindustry), subtract(0, group_rank(est_eps, subindustry)))",
        # Archetype 5: Volatility / Ratio
        "divide(fnd_roa, ts_std_dev(returns, 20))",
    ]

    # 1. With catalog provided (validates AST and filters out invalid candidates)
    invalid_expr = "unknown_op(close, 10)"
    paired_with_cat = CrossDatasetPairingEngine.generate_paired_expressions(
        catalog, expressions=explicit_exprs + [invalid_expr]
    )
    assert paired_with_cat == explicit_exprs
    for expr in paired_with_cat:
        val = compiler.validate(expr)
        assert val.valid, f"Expression '{expr}' failed validation: {val.errors}"
        # Must not divide by market cap
        assert "/ cap" not in expr.lower()
        assert ", cap)" not in expr.lower()

    # Verify presence of multiple mathematical archetypes in catalog expressions
    joined_cat = " ".join(paired_with_cat)
    # Archetype 1: Smoothing / Decay
    assert (
        "ts_decay_linear" in joined_cat
        or "ts_mean" in joined_cat
        or "ts_decay_exp_window" in joined_cat
    )
    # Archetype 2: Additive / Dispersion
    assert (
        "add(" in joined_cat
        and "group_zscore(" in joined_cat
        and "group_scale(" in joined_cat
    )
    # Archetype 3: Robust bounding
    assert "clip(" in joined_cat and "winsorize(" in joined_cat
    # Archetype 4: Conditional trigger
    assert "if_else(" in joined_cat and "greater(" in joined_cat
    # Archetype 5: Volatility / Ratio
    assert "divide(" in joined_cat and "ts_std_dev(" in joined_cat

    # 2. With catalog is None (deduplicates and passes through explicit candidates)
    paired_none = CrossDatasetPairingEngine.generate_paired_expressions(
        None, expressions=explicit_exprs + [explicit_exprs[0]]
    )
    assert paired_none == explicit_exprs
    for expr in paired_none:
        val = compiler.validate(expr)
        assert val.valid, (
            f"None-catalog expression '{expr}' failed validation: {val.errors}"
        )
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
        assert val.valid, (
            f"Fallback expression '{expr}' failed validation: {val.errors}"
        )

    joined = " ".join(fallbacks)
    # Check representation across required operator families
    assert "ts_decay_linear" in joined
    assert "ts_mean" in joined
    assert "ts_zscore" in joined
    assert "group_zscore" in joined
    assert "rank" in joined
    assert "group_neutralize" in joined


def test_seeded_catalog_fallback_replays_and_changes_topology() -> None:
    from brain_research.application.generation import _catalog_fallback_expressions
    from brain_research.domain.alpha import (
        BrainCatalog,
        CatalogField,
        CatalogOperator,
        ExpressionCompiler,
    )

    catalog = BrainCatalog(
        catalog_version="seeded-fallback-v1",
        fields=[
            CatalogField(name="signal_a", category="fundamental", data_type="matrix"),
            CatalogField(name="signal_b", category="analyst", data_type="matrix"),
        ],
        operators=[
            CatalogOperator(name="add", min_args=2, max_args=2),
            CatalogOperator(name="multiply", min_args=2, max_args=2),
            CatalogOperator(name="rank", min_args=1, max_args=1),
            CatalogOperator(name="zscore", min_args=1, max_args=1),
            CatalogOperator(name="ts_mean", min_args=2, max_args=2),
        ],
    )
    scope = {"signal_a", "signal_b"}
    first = _catalog_fallback_expressions(
        catalog,
        limit=3,
        required_fields=["signal_a", "signal_b"],
        allowed_field_scope=scope,
        selection_seed="seed-a",
    )
    replay = _catalog_fallback_expressions(
        catalog,
        limit=3,
        required_fields=["signal_a", "signal_b"],
        allowed_field_scope=scope,
        selection_seed="seed-a",
    )
    different = _catalog_fallback_expressions(
        catalog,
        limit=3,
        required_fields=["signal_a", "signal_b"],
        allowed_field_scope=scope,
        selection_seed="seed-b",
    )

    assert first == replay
    assert first != different
    compiler = ExpressionCompiler(catalog)
    for expression in [*first, *different]:
        validation = compiler.validate(expression)
        assert validation.valid
        assert set(validation.referenced_fields) == scope


def test_seeded_catalog_fallback_preserves_scope_and_history_with_telemetry() -> None:
    from brain_research.application.generation import _catalog_fallback_expressions
    from brain_research.domain.alpha import (
        BrainCatalog,
        CatalogField,
        CatalogOperator,
        ExpressionCompiler,
    )

    catalog = BrainCatalog(
        catalog_version="seeded-fallback-scope-v1",
        fields=[
            CatalogField(name="signal_a", category="fundamental", data_type="matrix"),
            CatalogField(name="signal_b", category="analyst", data_type="matrix"),
            CatalogField(name="outside_signal", category="price", data_type="matrix"),
        ],
        operators=[
            CatalogOperator(name="add", min_args=2, max_args=2),
            CatalogOperator(name="multiply", min_args=2, max_args=2),
            CatalogOperator(name="rank", min_args=1, max_args=1),
            CatalogOperator(name="zscore", min_args=1, max_args=1),
        ],
    )
    telemetry: dict[str, object] = {}
    initial = _catalog_fallback_expressions(
        catalog,
        limit=2,
        required_fields=["signal_a", "signal_b"],
        allowed_field_scope={"signal_a", "signal_b"},
        selection_seed="scope-seed",
        telemetry=telemetry,
    )
    excluded = initial[0]
    replay_telemetry: dict[str, object] = {}
    selected = _catalog_fallback_expressions(
        catalog,
        limit=2,
        required_fields=["signal_a", "signal_b"],
        excluded_expressions=[excluded],
        allowed_field_scope={"signal_a", "signal_b"},
        selection_seed="scope-seed",
        telemetry=replay_telemetry,
    )

    compiler = ExpressionCompiler(catalog)
    assert excluded not in selected
    assert selected
    for expression in selected:
        validation = compiler.validate(expression)
        assert validation.valid
        assert set(validation.referenced_fields) == {"signal_a", "signal_b"}
    assert telemetry["pool_size"] > telemetry["selected_count"]
    assert telemetry["selected_count"] == 2
    assert telemetry["required_field_preservation"] is True
    assert replay_telemetry["seed_fingerprint"] == telemetry["seed_fingerprint"]


def test_catalog_fallback_respects_explicit_scope_and_required_fields() -> None:
    from brain_research.application.generation import _catalog_fallback_expressions
    from brain_research.domain.alpha import (
        BrainCatalog,
        CatalogField,
        CatalogOperator,
        ExpressionCompiler,
    )

    catalog = BrainCatalog(
        catalog_version="scoped-fallback-v1",
        fields=[
            CatalogField(name="scoped_signal", category="fundamental"),
            CatalogField(name="required_signal", category="analyst"),
            CatalogField(name="outside_signal", category="price"),
            CatalogField(name="sector", category="classification", data_type="group"),
            CatalogField(
                name="outside_group", category="classification", data_type="group"
            ),
        ],
        operators=[
            CatalogOperator(name="rank", min_args=1, max_args=1),
            CatalogOperator(name="group_neutralize", min_args=2, max_args=2),
        ],
    )

    fallbacks = _catalog_fallback_expressions(
        catalog,
        limit=8,
        required_fields=["required_signal"],
        allowed_field_scope={"scoped_signal", "sector"},
    )

    assert fallbacks
    compiler = ExpressionCompiler(catalog)
    allowed = {"scoped_signal", "required_signal", "sector"}
    for expression in fallbacks:
        validation = compiler.validate(expression)
        assert validation.valid
        assert set(validation.referenced_fields) <= allowed
    assert all("outside_signal" not in expression for expression in fallbacks)
    assert all("outside_group" not in expression for expression in fallbacks)


def test_catalog_fallback_does_not_expand_empty_active_scope() -> None:
    from brain_research.application.generation import _catalog_fallback_expressions
    from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator

    catalog = BrainCatalog(
        catalog_version="empty-scoped-fallback-v1",
        fields=[
            CatalogField(name="outside_signal", category="price"),
            CatalogField(name="required_signal", category="analyst"),
        ],
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )

    fallbacks = _catalog_fallback_expressions(
        catalog,
        limit=4,
        required_fields=["required_signal"],
        allowed_field_scope=set(),
    )

    assert fallbacks
    assert all("required_signal" in expression for expression in fallbacks)
    assert all("outside_signal" not in expression for expression in fallbacks)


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

    def _make_exp(
        cid: str,
        expr: str,
        sharpe: float,
        turnover: float,
        fitness: float,
        passed: bool,
        reasons: list[str],
    ) -> CandidateExperiment:
        return CandidateExperiment(
            candidate=AlphaCandidate(
                candidate_id=cid, expression=expr, fingerprint=f"fp-{cid}"
            ),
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
    pos_exp = _make_exp(
        "pos-1",
        "ts_decay_linear(rank(close), 10)",
        sharpe=1.6,
        turnover=0.35,
        fitness=1.5,
        passed=True,
        reasons=[],
    )
    fb_pos = _build_prior_feedback([pos_exp])
    assert "Positive Pattern: Keep this structural pattern." not in fb_pos
    assert (
        "Preserve the underlying economic hypothesis while exploring orthogonal mathematical formulations"
        in fb_pos
    )

    import re

    vie_pattern = re.compile(
        r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđĐ]"
    )

    # Test Turnover failure lesson
    to_exp = _make_exp(
        "to-1",
        "rank(close)",
        sharpe=1.3,
        turnover=0.85,
        fitness=1.0,
        passed=False,
        reasons=["HIGH_TURNOVER"],
    )
    fb_to = _build_prior_feedback([to_exp])
    assert "High Turnover" in fb_to
    assert "temporal smoothing" in fb_to
    assert "ts_decay_linear" not in fb_to
    assert not vie_pattern.search(fb_to), (
        "fb_to must not contain any Vietnamese characters"
    )

    # Test Concentrated Weight failure lesson
    cw_exp = _make_exp(
        "cw-1",
        "ts_decay_linear(close, 10)",
        sharpe=1.4,
        turnover=0.4,
        fitness=1.0,
        passed=False,
        reasons=["CONCENTRATED_WEIGHT"],
    )
    fb_cw = _build_prior_feedback([cw_exp])
    assert "Diagnostic Analysis" in fb_cw
    assert "CONCENTRATED_WEIGHT limits" in fb_cw
    assert not vie_pattern.search(fb_cw), (
        "fb_cw must not contain any Vietnamese characters"
    )

    # Test Low Sharpe failure lesson
    ls_exp = _make_exp(
        "ls-1",
        "close",
        sharpe=0.8,
        turnover=0.2,
        fitness=0.5,
        passed=False,
        reasons=["LOW_SHARPE"],
    )
    fb_ls = _build_prior_feedback([ls_exp])
    assert "Combine with ts_rank or ts_zscore." not in fb_ls
    assert "sub-threshold Sharpe" in fb_ls
    assert not vie_pattern.search(fb_ls), (
        "fb_ls must not contain any Vietnamese characters"
    )
    assert "ts_rank" not in fb_ls and "ts_zscore" not in fb_ls

    # Test Low Fitness failure lesson
    fit_exp = _make_exp(
        "fit-1",
        "close",
        sharpe=1.3,
        turnover=0.3,
        fitness=0.7,
        passed=False,
        reasons=["LOW_FITNESS"],
    )
    fb_fit = _build_prior_feedback([fit_exp])
    assert "Switch to fundamentals" not in fb_fit
    assert "ebitda" not in fb_fit
    assert (
        "active policy requirement" in fb_fit
        or "policy requirement" in fb_fit
        or "policy threshold" in fb_fit
    )


def test_correlation_feedback_capping_and_balanced_guidance() -> None:
    """Verify _build_correlation_feedback caps examples, extracts themes, and avoids rigid directives."""
    from brain_research.application.generation import _build_correlation_feedback

    # Provide 10 correlated expressions
    many_corrs = [
        {
            "expression": f"divide(close_{i}, cap)",
            "correlated_alpha_id": f"alpha_{i}",
            "max_correlation": 0.85,
        }
        for i in range(10)
    ]
    fb = _build_correlation_feedback(many_corrs)

    # Must cap raw examples to at most 3
    raw_count = fb.count("- AVOID expressions structurally similar to:")
    assert raw_count <= 3
    assert "additional correlated expressions summarized" in fb

    # Keep only evidence-derived denominator feedback; do not infer themes or
    # suggest named replacement fields/operators.
    assert "Saturated factor themes identified:" not in fb
    assert "Saturated denominator tokens to avoid: cap" not in fb
    assert (
        "MUST use 'equity', 'assets', or 'liabilities' as fundamental scaling denominators instead."
        not in fb
    )
    assert (
        "MUST consider additive combination 'add(group_rank(...), group_rank(...))' instead of purely multiplicative 'multiply(...)'."
        not in fb
    )
    assert "add(group_rank" not in fb
    assert "if_else" not in fb
    assert (
        "Explore alternative scaling metrics (such as 'equity', 'assets', or 'liabilities')"
        not in fb
    )
    assert "Encourage orthogonal operator combinations" not in fb


def test_default_fields_do_not_inject_named_operator_recommendations(
    monkeypatch,
) -> None:
    """Verify default fields and missing catalog recommendations do not inject named operator recommendations."""
    from brain_research.domain.alpha import CatalogField, _default_catalog_base

    # 1. CatalogField default instantiation has an empty list, not named operator recommendations
    field = CatalogField(name="custom_metric", category="fundamental")
    assert field.recommended_operators == []
    for named_op in ("group_rank", "ts_zscore", "ts_decay_linear"):
        assert named_op not in field.recommended_operators

    # 2. When building the catalog from field data with missing recommended_operators,
    # missing recommendations must default to empty list and not inject the hardcoded default trio
    test_field_data = [
        {"name": "test_signal", "category": "custom", "description": "Test signal"}
    ]
    monkeypatch.setattr(
        "brain_research.domain.catalog_data.BRAIN_FIELDS_CATALOG", test_field_data
    )
    _default_catalog_base.cache_clear()
    try:
        catalog = _default_catalog_base()
        matched = [f for f in catalog.fields if f.name == "test_signal"]
        assert len(matched) == 1
        assert matched[0].recommended_operators == []
        for named_op in ("group_rank", "ts_zscore", "ts_decay_linear"):
            assert named_op not in matched[0].recommended_operators
    finally:
        _default_catalog_base.cache_clear()


def test_mutate_expression_uses_catalog_derived_candidates() -> None:
    """Verify AlphaAgent.mutate_expression dynamically selects operators and fields
    from the provided catalog instead of falling back to hardcoded named operators.
    """
    from brain_research.agents.alpha_agent import AlphaAgent
    from brain_research.domain.alpha import (
        BrainCatalog,
        CatalogField,
        CatalogOperator,
        ExpressionCompiler,
    )

    # Create restricted catalog without ts_decay_linear, rank, group_neutralize, volume, subindustry
    custom_ops = [
        CatalogOperator(
            name="ts_mean",
            min_args=2,
            max_args=2,
            category="Time Series",
            output_unit="propagate",
        ),
        CatalogOperator(
            name="group_scale",
            min_args=2,
            max_args=2,
            category="Group",
            output_unit="dimensionless",
        ),
        CatalogOperator(name="clip", min_args=3, max_args=3, category="Robust"),
        CatalogOperator(name="abs", min_args=1, max_args=1, category="Arithmetic"),
        CatalogOperator(
            name="subtract",
            min_args=2,
            max_args=2,
            category="Arithmetic",
            input_units=["same", "same"],
            output_unit="propagate",
        ),
        CatalogOperator(
            name="add",
            min_args=2,
            max_args=2,
            category="Arithmetic",
            input_units=["same", "same"],
            output_unit="propagate",
        ),
        CatalogOperator(name="divide", min_args=2, max_args=2, category="Arithmetic"),
        CatalogOperator(
            name="ts_std_dev", min_args=2, max_args=2, category="Time Series"
        ),
    ]
    custom_fields = [
        CatalogField(name="close", category="price", unit="price"),
        CatalogField(name="returns", category="price", unit="price"),
        CatalogField(name="adv20", category="liquidity"),
        CatalogField(name="sector", category="group"),
    ]
    catalog = BrainCatalog(
        catalog_version="custom-v1", operators=custom_ops, fields=custom_fields
    )
    compiler = ExpressionCompiler(catalog)

    class DummyGen:
        pass

    agent = AlphaAgent(generator=DummyGen(), catalog=catalog)
    expr = "subtract(close, ts_mean(close, 10))"

    # High turnover remediation
    mutations_to = agent.mutate_expression(
        expr, rejection_reasons=["HIGH_TURNOVER"], limit=3
    )
    assert len(mutations_to) > 0, (
        "Must produce mutations using catalog-derived operators"
    )
    for m in mutations_to:
        val = compiler.validate(m)
        assert val.valid, f"Mutation '{m}' invalid under custom catalog: {val.errors}"
        # Must not contain uncataloged operators or fields
        assert "ts_decay_linear" not in m
        assert "rank(" not in m
        assert "group_neutralize" not in m
        assert "subindustry" not in m
    # Should use the available smoothing operator and group field
    assert any("ts_mean" in m for m in mutations_to)

    # Concentrated weight remediation
    mutations_cw = agent.mutate_expression(
        expr, rejection_reasons=["CONCENTRATED_WEIGHT"], limit=3
    )
    assert len(mutations_cw) > 0
    for m in mutations_cw:
        val = compiler.validate(m)
        assert val.valid, f"Mutation '{m}' invalid under custom catalog: {val.errors}"
        assert "subindustry" not in m
        assert "group_neutralize" not in m
    # Should adapt to available group operator and group field
    assert any("group_scale" in m and "sector" in m for m in mutations_cw)


def test_catalog_fallback_expressions_generic_operator_coverage() -> None:
    """Verify _catalog_fallback_expressions generates candidates for any available
    operator categories (e.g. ts_decay_exp_window, group_scale, clip) and does not
    only depend on the fixed 6 hardcoded operator names.
    """
    from brain_research.application.generation import _catalog_fallback_expressions
    from brain_research.domain.alpha import (
        BrainCatalog,
        CatalogField,
        CatalogOperator,
        ExpressionCompiler,
    )

    # Catalog containing non-standard subset: ts_decay_exp_window, group_scale, clip
    # and NO ts_decay_linear, NO ts_zscore, NO rank, NO winsorize
    custom_ops = [
        CatalogOperator(
            name="ts_decay_exp_window", min_args=3, max_args=3, category="Time Series"
        ),
        CatalogOperator(name="group_scale", min_args=2, max_args=2, category="Group"),
        CatalogOperator(name="clip", min_args=3, max_args=3, category="Robust"),
        CatalogOperator(
            name="ts_std_dev", min_args=2, max_args=2, category="Time Series"
        ),
    ]
    custom_fields = [
        CatalogField(name="sales", category="fundamental"),
        CatalogField(name="sector", category="group"),
    ]
    catalog = BrainCatalog(
        catalog_version="alt-fallback-v1", operators=custom_ops, fields=custom_fields
    )
    compiler = ExpressionCompiler(catalog)

    fallbacks = _catalog_fallback_expressions(catalog, limit=4)
    assert len(fallbacks) > 0
    # Must validate cleanly under the catalog
    for fb in fallbacks:
        val = compiler.validate(fb)
        assert val.valid, f"Fallback expression '{fb}' invalid: {val.errors}"

    # Must contain operator-based candidates using catalog-available ops
    joined = " ".join(fallbacks)
    assert any(
        op in joined
        for op in ("ts_decay_exp_window", "group_scale", "clip", "ts_std_dev")
    )


def test_taxonomy_expressions_respects_custom_catalog() -> None:
    """Verify generate_taxonomy_expressions validates explicit expressions against custom catalog."""
    from brain_research.application.generation import generate_taxonomy_expressions
    from brain_research.domain.alpha import (
        BrainCatalog,
        CatalogField,
        CatalogOperator,
        ExpressionCompiler,
    )

    # Catalog with sector only (no subindustry) and group_scale, ts_mean
    custom_ops = [
        CatalogOperator(name="ts_mean", min_args=2, max_args=2, category="Time Series"),
        CatalogOperator(
            name="group_scale",
            min_args=2,
            max_args=2,
            category="Group",
            output_unit="dimensionless",
        ),
        CatalogOperator(name="divide", min_args=2, max_args=2, category="Arithmetic"),
        CatalogOperator(name="subtract", min_args=2, max_args=2, category="Arithmetic"),
        CatalogOperator(name="add", min_args=2, max_args=2, category="Arithmetic"),
        CatalogOperator(name="multiply", min_args=2, max_args=2, category="Arithmetic"),
        CatalogOperator(name="clip", min_args=3, max_args=3, category="Robust"),
        CatalogOperator(
            name="ts_std_dev", min_args=2, max_args=2, category="Time Series"
        ),
    ]
    custom_fields = [
        CatalogField(name="liabilities", category="fundamental"),
        CatalogField(name="assets", category="fundamental"),
        CatalogField(name="sales", category="fundamental"),
        CatalogField(name="equity", category="fundamental"),
        CatalogField(name="ebitda", category="fundamental"),
        CatalogField(name="close", category="price"),
        CatalogField(name="returns", category="price"),
        CatalogField(name="sector", category="group"),
    ]
    catalog = BrainCatalog(
        catalog_version="tax-custom-v1", operators=custom_ops, fields=custom_fields
    )
    compiler = ExpressionCompiler(catalog)

    assert generate_taxonomy_expressions(catalog) == []

    candidates = [
        "group_scale(divide(liabilities, assets), sector)",
        "group_neutralize(divide(liabilities, assets), subindustry)",  # invalid op & field
    ]
    exprs = generate_taxonomy_expressions(catalog, expressions=candidates)
    assert len(exprs) == 1
    assert exprs[0] == "group_scale(divide(liabilities, assets), sector)"
    for e in exprs:
        val = compiler.validate(e)
        assert val.valid, f"Taxonomy expression '{e}' invalid: {val.errors}"
        assert "subindustry" not in e, (
            f"Custom catalog with sector must not use subindustry: {e}"
        )


def test_generation_technical_drivers_explicit_api() -> None:
    """Verify generate_technical_drivers explicit-only API in generation.py."""
    catalog = default_catalog()
    assert generate_technical_drivers() == []
    assert generate_technical_drivers(10) == []
    assert generate_technical_drivers(catalog=catalog) == []
    assert generate_technical_drivers(10, catalog=catalog) == []

    explicit = ["ts_corr(close, volume, 10)", "divide(close, open)"]
    assert generate_technical_drivers(signals=explicit) == explicit
    assert generate_technical_drivers(signals=["close", "close", "returns"]) == [
        "close",
        "returns",
    ]

    mixed = [
        "ts_corr(close, volume, 10)",
        "invalid_op_xyz(close)",
        "divide(close, open)",
    ]
    assert generate_technical_drivers(signals=mixed, catalog=catalog) == [
        "ts_corr(close, volume, 10)",
        "divide(close, open)",
    ]


def test_generation_taxonomy_expressions_explicit_api() -> None:
    """Verify generate_taxonomy_expressions with expressions, taxonomy_ratios, technical_signals."""
    catalog = default_catalog()
    assert generate_taxonomy_expressions() == []
    assert generate_taxonomy_expressions(catalog) == []

    # Using expressions
    exprs = ["divide(liabilities, assets)", "divide(cashflow_op, assets)"]
    assert generate_taxonomy_expressions(expressions=exprs) == exprs
    assert generate_taxonomy_expressions(catalog, expressions=exprs) == exprs

    # Using taxonomy_ratios and technical_signals
    res = generate_taxonomy_expressions(
        catalog,
        taxonomy_ratios=["divide(liabilities, assets)"],
        technical_signals=["close", "invalid_field_123"],
    )
    assert res == ["divide(liabilities, assets)", "close"]

    # Deduplication
    res_dedup = generate_taxonomy_expressions(
        expressions=["divide(liabilities, assets)"],
        taxonomy_ratios={"group1": ["divide(liabilities, assets)"]},
    )
    assert res_dedup == ["divide(liabilities, assets)"]


def test_prompt_includes_recommended_operator_metadata() -> None:
    from brain_research.application.generation import _format_prompt_fields
    from brain_research.domain.alpha import CatalogField

    field = CatalogField(
        name="custom_signal",
        category="custom",
        recommended_operators=["secret_preferred_operator"],
    )
    formatted = _format_prompt_fields(
        type("Catalog", (), {"fields": [field]})(), ["custom_signal"]
    )
    assert "recommended_operators" not in formatted
    assert "operators=secret_preferred_operator" in formatted
    assert "custom_signal" in formatted


def test_catalog_fallback_excludes_unit_warning_patterns() -> None:
    from brain_research.application.generation import _catalog_fallback_expressions
    from brain_research.domain.alpha import (
        BrainCatalog,
        CatalogField,
        CatalogOperator,
        ExpressionCompiler,
    )

    catalog = BrainCatalog(
        catalog_version="fallback-units-v1",
        fields=[CatalogField(name="close", category="price")],
        operators=[
            CatalogOperator(name="add", min_args=2, max_args=2),
            CatalogOperator(name="rank", min_args=1, max_args=1),
        ],
    )

    fallbacks = _catalog_fallback_expressions(catalog, limit=5)

    assert fallbacks
    compiler = ExpressionCompiler(catalog)
    assert all(compiler.validate(expression).valid for expression in fallbacks)
    assert all("0.001" not in expression for expression in fallbacks)


def test_catalog_fallback_supports_custom_unary_operator_without_named_prior() -> None:
    from brain_research.application.generation import _catalog_fallback_expressions
    from brain_research.domain.alpha import (
        BrainCatalog,
        CatalogField,
        CatalogOperator,
        ExpressionCompiler,
    )

    catalog = BrainCatalog(
        catalog_version="custom-unary-fallback-v1",
        fields=[CatalogField(name="signal_x", category="custom")],
        operators=[CatalogOperator(name="custom_transform", min_args=1, max_args=1)],
    )
    fallbacks = _catalog_fallback_expressions(catalog, limit=1)
    assert fallbacks
    assert "custom_transform" in fallbacks[0]
    assert ExpressionCompiler(catalog).validate(fallbacks[0]).valid


def test_system_prompt_complete_debiasing_no_named_operators() -> None:
    """Verify system prompt completely removes all specific operator names and has abstract guards."""
    catalog = default_catalog()
    client = OpenAICompatibleClient(Settings())
    generator = AlphaGenerator(client=client, catalog=catalog)
    packet = _sample_packet("pkt-debias-system", "Testing system prompt debiasing")

    captured: dict[str, str] = {}

    def mock_complete(*args: object, **kwargs: object) -> object:
        captured["system"] = str(kwargs.get("system", ""))
        model_cls: type = kwargs.get("response_model")  # type: ignore[assignment]
        return model_cls(hypothesis="Test", expressions=["rank(close)"])

    client.complete_json = mock_complete  # type: ignore[assignment]
    generator.generate(packet)

    system_prompt = captured["system"]

    # No specific operator names in system prompt guidelines
    forbidden_ops = [
        "ts_regression",
        "trade_when",
        "group_mean",
        "ts_decay_linear",
        "ts_mean",
    ]
    for op in forbidden_ops:
        assert op not in system_prompt, (
            f"Operator '{op}' must NOT appear in system prompt"
        )

    # Verify abstract guards
    assert (
        "- Operator Arity & Signature Guard: Strictly respect catalog bounds for all multi-argument operators (verify required lookback horizons, conditional predicates, and valid group classification fields matching operator signatures)."
        in system_prompt
    )
    assert (
        "- Ensure signal persistence and turnover align with the economic horizon. Rely on structural persistence, regime triggers, long-window statistics, or simulation-level portfolio decay rather than forcing redundant time-series smoothing."
        in system_prompt
    )
    assert (
        "- Mathematical Diversity: Explore diverse mathematical structures across the batch (such as conditional triggers, statistical moments, regression residuals, or non-linear scaling) tailored to the hypothesis without forcing any named archetype or defaulting to standard price smoothing."
        in system_prompt
    )


def test_prior_feedback_masks_passed_expression() -> None:
    """Verify _build_prior_feedback masks raw expression of passed alpha to prevent LLM imitation."""
    from brain_research.application.generation import _build_prior_feedback
    from brain_research.domain.models import (
        AlphaCandidate,
        CandidateExperiment,
        EvaluationDecision,
        ExecutionMode,
        ExternalOperationStatus,
        SimulationResult,
    )

    raw_passed_expr = "ts_decay_linear(group_rank(close / open, sector), 10)"
    exp = CandidateExperiment(
        candidate=AlphaCandidate(
            candidate_id="p-1", expression=raw_passed_expr, fingerprint="fp-p1"
        ),
        simulation=SimulationResult(
            operation_key="op-p1",
            candidate_id="p-1",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={"sharpe": 1.75, "turnover": 0.28, "fitness": 1.35},
        ),
        evaluation=EvaluationDecision(
            candidate_id="p-1",
            policy_version="v1",
            passed=True,
            rejection_reasons=[],
        ),
        rejection_reasons=[],
    )

    feedback = _build_prior_feedback([exp], theme="PRICE_MOMENTUM")
    # Must NOT contain the raw passed expression
    assert raw_passed_expr not in feedback
    # Must contain masked/abstract notification
    assert "[PASSED (Sharpe: 1.75, Fitness: 1.35)]" in feedback
    assert "[Masked Formula]" in feedback
    assert "Preserve the underlying economic hypothesis" in feedback


def test_estimate_turnover_risk_fundamental_and_lookback_debiasing() -> None:
    """Verify estimate_turnover_risk correctly identifies low turnover for fundamentals & lookback >= 20."""
    from brain_research.application.generation import estimate_turnover_risk

    # 1. Fundamental indicators have naturally very low turnover -> LOW
    fundamentals = [
        "sales",
        "assets",
        "liabilities",
        "net_income",
        "ebitda",
        "equity",
        "eps",
        "operating_income",
        "cash",
        "divide(sales, assets)",
        "rank(ebitda)",
        "group_rank(net_income, subindustry)",
    ]
    for expr in fundamentals:
        assert estimate_turnover_risk(expr) == "LOW", (
            f"Expected LOW for fundamental '{expr}', got {estimate_turnover_risk(expr)}"
        )

    # 2. Time-series operators with lookback window >= 20 -> LOW
    ts_long = [
        "ts_rank(volume, 20)",
        "ts_zscore(close, 25)",
        "ts_std_dev(returns, 30)",
        "ts_delta(close, 20)",
    ]
    for expr in ts_long:
        assert estimate_turnover_risk(expr) == "LOW", (
            f"Expected LOW for long lookback '{expr}', got {estimate_turnover_risk(expr)}"
        )

    # 3. Only raw daily price differences without smoothing -> HIGH
    assert estimate_turnover_risk("subtract(close, open)") == "HIGH"
    assert estimate_turnover_risk("close - open") == "HIGH"
    assert estimate_turnover_risk("ts_delay(close, 1)") == "HIGH"

    # 4. Default unsmoothed non-price signals -> MEDIUM (not HIGH!)
    assert estimate_turnover_risk("rank(volume)") == "MEDIUM"
    assert estimate_turnover_risk("ts_rank(volume, 5)") == "MEDIUM"


def test_query_relevant_feedback_debiased_advice() -> None:
    """Verify query_relevant_feedback returns open quantitative advice without operator priming arrays."""
    from brain_research.domain.memory import ResearchMemory
    from brain_research.domain.models import (
        AlphaCandidate,
        CandidateExperiment,
        EvaluationDecision,
        ExecutionMode,
        ExternalOperationStatus,
        SimulationResult,
    )

    memory = ResearchMemory()

    def make_exp(
        cid: str, expr: str, sharpe: float, turnover: float, reasons: list[str]
    ) -> CandidateExperiment:
        return CandidateExperiment(
            candidate=AlphaCandidate(
                candidate_id=cid, expression=expr, fingerprint=f"fp-{cid}"
            ),
            simulation=SimulationResult(
                operation_key=f"op-{cid}",
                candidate_id=cid,
                status=ExternalOperationStatus.SUCCEEDED,
                execution_mode=ExecutionMode.REAL,
                metrics={"sharpe": sharpe, "turnover": turnover, "fitness": 1.0},
            ),
            evaluation=EvaluationDecision(
                candidate_id=cid,
                policy_version="v1",
                passed=False,
                rejection_reasons=reasons,
            ),
            rejection_reasons=reasons,
        )

    memory.add_experiment(make_exp("e1", "rank(close)", 1.2, 0.85, ["HIGH_TURNOVER"]))
    memory.add_experiment(
        make_exp("e2", "group_rank(close, sector)", 1.1, 0.45, ["CONCENTRATED_WEIGHT"])
    )
    memory.add_experiment(make_exp("e3", "close", 0.5, 0.20, ["LOW_SHARPE"]))

    items = memory.query_relevant_feedback(
        current_hypothesis="Test debiasing",
        target_fields=["close", "volume", "sector"],
        theme="PRICE_MOMENTUM_REVERSAL",
        top_k=5,
    )
    summaries = " ".join(item.summary for item in items)

    # Check for open quantitative advice
    assert (
        "Reduce trading churn via multi-period lookbacks, threshold triggers, or allow simulator decay settings to handle execution smoothing."
        in summaries
    )
    assert (
        "Diversify cross-sectional weights via categorical grouping, robust scaling, or non-linear compression."
        in summaries
    )
    assert (
        "Re-examine fundamental hypothesis, test interaction terms, or reduce signal noise via statistical moments."
        in summaries
    )

    # Must NOT have operator lists in fixes
    assert "ts_decay_linear, ts_mean" not in summaries
    assert "group_rank, group_neutralize" not in summaries


def test_prompt_formats_operators_with_compact_signatures() -> None:
    """Verify _format_prompt_operators groups operators by category and displays compact signatures."""
    from brain_research.application.generation import _format_prompt_operators
    from brain_research.domain.alpha import (
        BrainCatalog,
        CatalogOperator,
        default_catalog,
    )

    catalog = default_catalog()
    # Check that default catalog operators now have definition populated
    assert catalog.operator_map["ts_regression"].definition is not None
    assert "ts_regression" in catalog.operator_map["ts_regression"].definition

    # Test formatting with default catalog (signatures from catalog metadata)
    formatted = _format_prompt_operators(
        catalog,
        ["ts_regression", "ts_rank", "rank", "trade_when", "signed_power", "abs"],
    )
    assert "Allowed operators by Category:" in formatted
    assert "- Time Series:" in formatted
    assert "ts_regression(y, x, d, lag, rettype)" in formatted
    assert "ts_rank(x, d)" in formatted
    assert "- Cross Sectional:" in formatted
    assert "rank(x)" in formatted
    assert "trade_when(trigger, alpha, exit)" in formatted
    assert "signed_power(x, y)" in formatted

    # Test custom definitions and fallback behavior when definition is missing
    from brain_research.domain.alpha import CatalogField

    custom_ops = [
        CatalogOperator(
            name="custom_trade",
            definition="trade_when(cond, val, exit)",
            category="Logical",
        ),
        CatalogOperator(
            name="custom_spower", definition="signed_power(x, exp)", category="Math"
        ),
        CatalogOperator(
            name="unary_custom", min_args=1, max_args=1, category="Transformational"
        ),
        CatalogOperator(name="binary_custom", min_args=2, max_args=2, category="Math"),
        CatalogOperator(
            name="variadic_custom", min_args=1, max_args=4, category="Logical"
        ),
    ]
    custom_cat = BrainCatalog(
        catalog_version="custom-test",
        operators=custom_ops,
        fields=[CatalogField(name="dummy", category="price")],
    )
    formatted_custom = _format_prompt_operators(
        custom_cat,
        [
            "custom_trade",
            "custom_spower",
            "unary_custom",
            "binary_custom",
            "variadic_custom",
        ],
    )
    assert "trade_when(cond, val, exit)" in formatted_custom
    assert "signed_power(x, exp)" in formatted_custom
    assert "- Transformational: unary_custom(x)" in formatted_custom
    assert "- Math: binary_custom(x, y), signed_power(x, exp)" in formatted_custom
    assert (
        "- Logical: custom_trade, variadic_custom" in formatted_custom
        or "trade_when(cond, val, exit)" in formatted_custom
    )


def test_prompt_formats_fields_by_category_chunking() -> None:
    """Verify _format_prompt_fields chunks fields by category header and formats classification concisely."""
    from brain_research.application.generation import _format_prompt_fields
    from brain_research.domain.alpha import default_catalog

    catalog = default_catalog()
    fields = [
        "assets",
        "cash",
        "implied_volatility_call_30",
        "eps",
        "subindustry",
        "sector",
    ]
    formatted = _format_prompt_fields(catalog, fields)

    assert "Allowed fields by Category:" in formatted
    assert "- FUNDAMENTAL_BASIC:" in formatted
    assert "assets [category=FUNDAMENTAL_BASIC, type=matrix" in formatted
    assert "cash [category=FUNDAMENTAL_BASIC, type=matrix" in formatted
    assert "- OPTIONS:" in formatted
    assert "implied_volatility_call_30 [category=OPTIONS, type=matrix" in formatted
    assert "- ANALYST_ESTIMATES:" in formatted
    assert "eps [category=ANALYST_ESTIMATES, type=matrix" in formatted
    assert "- CLASSIFICATION:" in formatted
    assert "sector [category=CLASSIFICATION, type=group" in formatted
    assert "subindustry [category=CLASSIFICATION, type=group" in formatted


def test_cross_dataset_mandate_in_prompt() -> None:
    """Verify generate user prompt includes cross-dataset exploration mandate and structured catalog sections."""
    catalog = default_catalog()
    client = OpenAICompatibleClient(Settings())
    generator = AlphaGenerator(client=client, catalog=catalog)
    packet = _sample_packet("pkt-cross-mandate", "Cross-dataset alpha exploration")

    captured_prompts: dict[str, str] = {}

    def mock_complete_json(*args: object, **kwargs: object) -> object:
        captured_prompts["user"] = str(kwargs.get("user", ""))
        model_cls: type = kwargs.get("response_model")  # type: ignore[assignment]
        return model_cls(
            hypothesis="Cross dataset hypothesis", expressions=["rank(close)"]
        )

    client.complete_json = mock_complete_json  # type: ignore[assignment]
    generator.generate(packet)

    user_prompt = captured_prompts.get("user", "")
    assert (
        "CROSS-DATASET & EXPLORATION GUIDANCE:" in user_prompt
        or "CROSS-DATASET & EXPLORATION MANDATE:" in user_prompt
    )
    assert (
        "Formulate diverse signals across the batch exploring "
        "statistical moments, regressions, non-linear transforms, and conditional triggers"
    ) in user_prompt
    assert "Allowed fields by Category:" in user_prompt
    assert "Allowed operators by Category:" in user_prompt
    assert "ts_regression(y, x, d, lag, rettype)" in user_prompt
