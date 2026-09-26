"""Unit tests for Multi-Generation Evolution, AST Crossover Engine, and MCTS Mutation Engine."""

from __future__ import annotations

from typing import Any

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.generation import (
    MCTSMutationEngine,
    MCTSNode,
    generate_genetic_variants,
    run_multi_generation_evolution_cycle,
)
from brain_research.application.planner import (
    ExperimentPlanner,
    detect_stagnation,
)
from brain_research.domain.alpha import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.memory import AlphaPopulation
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    EvaluationDecision,
    ExecutionMode,
    ExperimentDecision,
    ExperimentType,
    ExternalOperationStatus,
    ResearchGoal,
    ResearchHypothesis,
    SimulationResult,
)
from brain_research.domain.transformations import (
    ASTGeneticEngine,
    ASTNode,
    ast_crossover,
    ast_node_replacement,
    ast_operator_perturbation,
    ast_subtree_mutation,
    exploration_jump,
    parse_fast_expr,
)
from brain_research.graph.autonomous import _research_decision


def test_ast_crossover_f1_generation() -> None:
    """Test 1: AST Crossover between two parent expressions produces valid F1 offspring combining both parents' genes."""
    parent1_expr = "ts_rank(sales / assets, 10)"
    parent2_expr = "group_rank(close / open, sector)"

    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    engine = ASTGeneticEngine(catalog)

    subtrees1 = engine.extract_subtrees(parent1_expr)
    subtrees2 = engine.extract_subtrees(parent2_expr)
    assert len(subtrees1) > 0
    assert len(subtrees2) > 0

    offspring = engine.crossover(parent1_expr, parent2_expr)
    assert len(offspring) > 0, "AST Crossover should produce valid offspring"

    # Also verify standalone ast_crossover
    standalone_offspring = ast_crossover(parent1_expr, parent2_expr, catalog=catalog)
    assert len(standalone_offspring) > 0

    for child_expr in offspring:
        val = compiler.validate(child_expr)
        assert val.valid, (
            f"Offspring expression '{child_expr}' must be 100% statically valid: {val.errors}"
        )

    # Verify recombination of genes
    combined_genes = any(
        ("sales" in child or "assets" in child or "ts_rank" in child)
        and (
            "close" in child
            or "open" in child
            or "group_rank" in child
            or "sector" in child
        )
        for child in offspring
    )
    assert combined_genes, (
        f"F1 offspring should combine genes from both parents. Offspring: {offspring}"
    )


def test_mcts_multi_step_mutation() -> None:
    """Test 2: MCTS Mutation Engine performs 3-step deep transformations yielding higher expected value than initial expression."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    engine = MCTSMutationEngine(catalog)

    initial_expr = "ts_rank(sales / assets, 10)"
    init_val = compiler.validate(initial_expr)
    assert init_val.valid

    initial_score = engine.evaluate_value(initial_expr)

    # Perform 3-step MCTS mutation
    best_mutated_expr = engine.mutate(initial_expr, depth=3, iterations=40)
    best_val = compiler.validate(best_mutated_expr)
    assert best_val.valid, f"Mutated expression '{best_mutated_expr}' must be valid"

    best_score = engine.evaluate_value(best_mutated_expr)

    assert best_mutated_expr != initial_expr, (
        "Mutated expression should differ from original"
    )
    assert best_score > initial_score, (
        f"MCTS mutated score ({best_score:.3f}) should exceed initial score ({initial_score:.3f})"
    )


def test_mcts_evaluate_value_no_named_operator_or_field_bonus() -> None:
    """Prove custom catalog operator names do not receive special score bonuses compared with equivalent expressions."""
    base_catalog = default_catalog()
    custom_operators = list(base_catalog.operators) + [
        CatalogOperator(
            name="custom_neutralize", min_args=2, max_args=2, category="Group"
        ),
        CatalogOperator(
            name="custom_group_rank", min_args=2, max_args=2, category="Group"
        ),
        CatalogOperator(name="custom_clip", min_args=2, max_args=2, category="Robust"),
        CatalogOperator(
            name="custom_winsorize", min_args=2, max_args=2, category="Robust"
        ),
    ]
    custom_fields = list(base_catalog.fields) + [
        CatalogField(name="custom_factor", category="fundamental"),
    ]
    catalog = BrainCatalog(
        catalog_version="custom-mcts-regression-v1",
        fields=custom_fields,
        operators=custom_operators,
    )
    engine = MCTSMutationEngine(catalog)

    # 1. Custom group operator vs standard group operators: no special bonus for group_neutralize/group_rank
    score_custom_neutralize = engine.evaluate_value(
        "custom_neutralize(sales / assets, sector)"
    )
    score_std_neutralize = engine.evaluate_value(
        "group_neutralize(sales / assets, sector)"
    )
    score_custom_group_rank = engine.evaluate_value(
        "custom_group_rank(sales / assets, sector)"
    )
    score_std_group_rank = engine.evaluate_value("group_rank(sales / assets, sector)")

    assert score_std_neutralize == score_custom_neutralize
    assert score_std_group_rank == score_custom_group_rank

    # 2. Custom robust operator vs standard winsorize/clip: no special bonus for winsorize
    score_custom_clip = engine.evaluate_value("custom_clip(sales / assets, 3)")
    score_custom_winsorize = engine.evaluate_value(
        "custom_winsorize(sales / assets, 3)"
    )
    assert score_custom_winsorize == score_custom_clip

    # 3. Field scaling: volume / returns vs custom factor: no named field bonus
    score_custom_field = engine.evaluate_value("ts_rank(custom_factor, 10)")
    assert engine.evaluate_value("ts_rank(volume, 10)") == score_custom_field
    assert engine.evaluate_value("ts_rank(returns, 10)") == score_custom_field

    # 4. Generic safety scoring (validity, depth, rank nesting) still applies equally
    assert engine.evaluate_value("invalid_syntax(((") == 0.0
    deep_custom = "custom_neutralize(custom_neutralize(custom_neutralize(custom_neutralize(custom_neutralize(custom_neutralize(custom_neutralize(sales, sector), sector), sector), sector), sector), sector), sector)"
    deep_std = "group_neutralize(group_neutralize(group_neutralize(group_neutralize(group_neutralize(group_neutralize(group_neutralize(sales, sector), sector), sector), sector), sector), sector), sector)"
    assert engine.evaluate_value(deep_std) == engine.evaluate_value(deep_custom)


def test_mcts_expand_node_no_volume_injection_fail_closed() -> None:
    """Verify MCTSMutationEngine node expansion does not inject hardcoded volume weighting and fails closed."""
    catalog = default_catalog()
    engine = MCTSMutationEngine(catalog)

    # 1. When volume is absent, expand_node / generate_step_mutations at step 4 must NOT inject multiply(..., ts_rank(volume, 5))
    step4_muts = engine.generate_step_mutations("close", step=4)
    assert not any("volume" in m for m in step4_muts), (
        f"Volume must not be injected in step 4 mutations: {step4_muts}"
    )
    assert not any("multiply" in m for m in step4_muts), (
        f"Multiply must not be injected in step 4 mutations: {step4_muts}"
    )

    # Group transforms are still generated if group operators are absent
    assert any(
        "group_neutralize(close,subindustry)" in m
        or "group_neutralize(close, subindustry)" in m
        for m in step4_muts
    )

    # 2. When group operators are already present and volume is absent, step 4 must fail closed (return empty list)
    grouped_expr = "group_rank(close, subindustry)"
    grouped_step4 = engine.generate_step_mutations(grouped_expr, step=4)
    assert grouped_step4 == [], (
        f"Expected fail-closed empty mutations when group transforms already present: {grouped_step4}"
    )

    # 3. Verify expand_node interface behaves consistently
    node = MCTSNode(expression=grouped_expr, step=3)
    node_muts = engine.expand_node(node, step=4)
    assert node_muts == []
    expr_muts = engine.expand_node("close", step=4)
    assert not any("volume" in m for m in expr_muts)


def test_population_evolution_no_memory_leak() -> None:
    """Test 3: AlphaPopulation tournament selection and 3-generation evolution cycle run without memory bloat or hanging."""
    catalog = default_catalog()
    pop = AlphaPopulation(max_population_size=30)

    # Seed initial population of alphas (Sharpe > 1.20)
    pop.add_individual(
        "ts_rank(sales / assets, 10)", {"sharpe": 1.25, "turnover": 0.40}
    )
    pop.add_individual(
        "group_rank(close / open, sector)", {"sharpe": 1.35, "turnover": 0.35}
    )
    pop.add_individual(
        "ts_decay_linear(divide(ebitda, cap), 10)", {"sharpe": 1.40, "turnover": 0.25}
    )

    parents = pop.select_parents_tournament(k=2, tournament_size=3)
    assert len(parents) == 2, "Tournament selection should pick exactly 2 parents"
    assert all(p.fitness_score >= 0.0 for p in parents)

    # Run 3 generations of evolution
    final_pop, best_expr = run_multi_generation_evolution_cycle(
        candidate="ts_rank(sales / assets, 10)",
        population=pop,
        max_generations=3,
        target_sharpe=1.80,
        catalog=catalog,
    )

    assert final_pop.current_generation <= 3
    assert len(final_pop.individuals) <= 30, (
        "Population size must remain bounded by max_population_size"
    )

    best_ind = final_pop.get_best_individual()
    assert best_ind is not None
    assert best_ind.expression != ""
    assert best_ind.fitness_score >= 0.0


def test_alpha_agent_genetic_integration() -> None:
    """Test AlphaAgent helper methods for crossover, MCTS mutation, and evolution."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    agent = AlphaAgent(generator=None, catalog=catalog)  # type: ignore[arg-type]

    c1 = compiler.compile(
        candidate_id="cand-1",
        expression="ts_rank(sales / assets, 10)",
    )
    c2 = compiler.compile(
        candidate_id="cand-2",
        expression="group_rank(close / open, sector)",
    )

    # Test agent.crossover
    f1_cands = agent.crossover(c1, c2, max_offspring=3)
    assert len(f1_cands) > 0
    assert all(isinstance(cand, AlphaCandidate) for cand in f1_cands)

    # Test agent.mutate_mcts
    mcts_cand = agent.mutate_mcts(c1, depth=3, iterations=20)
    assert mcts_cand is not None
    assert isinstance(mcts_cand, AlphaCandidate)

    # Test agent.run_evolution
    pop, evolved_cand = agent.run_evolution(c1, max_generations=2, target_sharpe=1.80)
    assert pop.current_generation <= 2
    assert isinstance(evolved_cand, AlphaCandidate)


def test_ast_parse_and_unparse() -> None:
    """Test ASTNode tree construction, node properties, and lossless unparsing."""
    expr = "ts_decay_linear(close, 10)"
    node = parse_fast_expr(expr)

    assert node.name == "ts_decay_linear"
    assert node.node_type == "operator"
    assert len(node.args) == 2
    assert node.args[0].name == "close"
    assert node.args[0].node_type == "field"
    assert node.args[1].name == "10"
    assert node.args[1].node_type == "constant"
    assert node.to_expr() == "ts_decay_linear(close, 10)"

    # Direct construction with spec attributes
    custom_node = ASTNode(
        name="ts_zscore",
        args=[
            ASTNode(name="volume", node_type="field"),
            ASTNode(name="20", node_type="constant"),
        ],
        node_type="operator",
    )
    assert custom_node.to_expr() == "ts_zscore(volume, 20)"
    assert custom_node.kind == "function"
    assert len(custom_node.children) == 2


def test_ast_node_replacement() -> None:
    """Test ast_node_replacement swaps target node correctly."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    expr = "ts_rank(close, 10)"
    res1 = ast_node_replacement(expr, "close", "open", catalog=catalog)
    val1 = compiler.validate(res1)
    assert val1.valid
    assert "open" in res1
    assert "close" not in res1

    res2 = ast_node_replacement(expr, "10", "20", catalog=catalog)
    val2 = compiler.validate(res2)
    assert val2.valid
    assert "20" in res2


def test_ast_subtree_mutation() -> None:
    """Test ast_subtree_mutation generates valid WorldQuant expressions with new fingerprints and balanced brackets."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    expr = "ts_mean(close, 10)"
    variants = ast_subtree_mutation(expr, catalog=catalog, max_variants=6)

    assert len(variants) > 0
    for v in variants:
        val = compiler.validate(v)
        assert val.valid, f"Variant '{v}' must be valid: {val.errors}"
        assert v.count("(") == v.count(")")
        assert v != expr


def test_ast_operator_perturbation() -> None:
    """Test ast_operator_perturbation replaces compatible operators."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    expr = "ts_rank(close, 10)"
    perts = ast_operator_perturbation(expr, catalog=catalog)
    assert any("ts_zscore" in p for p in perts)
    for p in perts:
        val = compiler.validate(p)
        assert val.valid, f"Perturbation '{p}' must be valid: {val.errors}"


def test_exploration_jump_novelty() -> None:
    """Test exploration_jump injects an orthogonal factor from catalog into the expression."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    expr = "ts_rank(close, 10)"
    jump_expr = exploration_jump(expr, catalog=catalog)
    val = compiler.validate(jump_expr)
    assert val.valid, f"Exploration jump '{jump_expr}' must be valid: {val.errors}"
    assert jump_expr != expr
    # No fixed ts_zscore or fixed window/0.3 or decay fallback injected
    assert "ts_zscore" not in jump_expr
    first_unused = sorted(catalog.field_names - {"close"})[0]
    assert first_unused in jump_expr

    # Explicit unexplored field
    explicit_jump = exploration_jump(expr, unexplored_field="ebitda", catalog=catalog)
    val_explicit = compiler.validate(explicit_jump)
    assert val_explicit.valid
    assert "ebitda" in explicit_jump

    # Explicit invalid unexplored field fails closed to clean_expr
    invalid_jump = exploration_jump(
        expr, unexplored_field="unknown_nonexistent_field", catalog=catalog
    )
    assert invalid_jump == compiler.validate(expr).normalized_expression

    # Explicit operator and window configuration
    configured_jump = exploration_jump(
        expr,
        unexplored_field="ebitda",
        catalog=catalog,
        operator="ts_decay_linear",
        window=15,
    )
    val_conf = compiler.validate(configured_jump)
    assert val_conf.valid
    assert "ts_decay_linear(ebitda,15)" in val_conf.normalized_expression


def test_detect_stagnation_and_planner_jump() -> None:
    """Test stagnation detection over 3 generations and planner exploration jump planning."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    planner = ExperimentPlanner(catalog=catalog)

    cand1 = compiler.compile(candidate_id="c1", expression="ts_rank(close, 10)")
    cand2 = compiler.compile(candidate_id="c2", expression="ts_rank(close, 15)")
    cand3 = compiler.compile(candidate_id="c3", expression="ts_rank(close, 20)")

    stagnant_exps = [
        CandidateExperiment(
            candidate=cand1,
            metrics={"sharpe": 1.10, "fitness": 0.80},
            experiment_type=ExperimentType.MUTATION,
        ),
        CandidateExperiment(
            candidate=cand2,
            metrics={"sharpe": 1.12, "fitness": 0.81},
            experiment_type=ExperimentType.MUTATION,
        ),
        CandidateExperiment(
            candidate=cand3,
            metrics={"sharpe": 1.11, "fitness": 0.80},
            experiment_type=ExperimentType.MUTATION,
        ),
    ]

    assert (
        detect_stagnation(stagnant_exps, min_generations=3, min_improvement=0.05)
        is True
    )

    improving_exps = [
        CandidateExperiment(
            candidate=cand1,
            metrics={"sharpe": 1.10, "fitness": 0.80},
            experiment_type=ExperimentType.MUTATION,
        ),
        CandidateExperiment(
            candidate=cand2,
            metrics={"sharpe": 1.18, "fitness": 0.85},
            experiment_type=ExperimentType.MUTATION,
        ),
        CandidateExperiment(
            candidate=cand3,
            metrics={"sharpe": 1.25, "fitness": 0.90},
            experiment_type=ExperimentType.MUTATION,
        ),
    ]
    assert (
        detect_stagnation(improving_exps, min_generations=3, min_improvement=0.05)
        is False
    )

    # Test planner planning EXPLORATION_JUMP
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-1",
        goal_id="g-1",
        title="Momentum",
        statement="Price momentum signals",
    )
    jump_plan = planner.plan_next_experiment(
        hypothesis=hyp,
        prior_experiments=stagnant_exps,
        decision=ExperimentDecision.EXPLORATION_JUMP,
        base_expression=cand3.expression,
    )
    assert jump_plan.experiment_type == ExperimentType.EXPLORATION_JUMP
    assert jump_plan.proposed_expression is not None
    val = compiler.validate(jump_plan.proposed_expression)
    assert val.valid

    # Test planner planning CROSSOVER
    cross_plan = planner.plan_next_experiment(
        hypothesis=hyp,
        prior_experiments=stagnant_exps,
        decision=ExperimentDecision.CROSSOVER,
        base_expression=cand3.expression,
    )
    assert cross_plan.experiment_type == ExperimentType.CROSSOVER
    assert cross_plan.proposed_expression is not None
    val_cross = compiler.validate(cross_plan.proposed_expression)
    assert val_cross.valid


def test_generate_genetic_variants() -> None:
    """Test generate_genetic_variants produces combined crossover and subtree mutations."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    variants = generate_genetic_variants(
        expression="ts_rank(sales / assets, 10)",
        partner_expression="group_rank(close / open, sector)",
        catalog=catalog,
        max_variants=6,
    )
    assert len(variants) > 0
    for v in variants:
        val = compiler.validate(v)
        assert val.valid, f"Generated variant '{v}' must be valid: {val.errors}"


def test_autonomous_research_decision_exploration_jump_on_stagnation() -> None:
    """Test graph _research_decision triggers EXPLORATION_JUMP when experiments stagnate."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    cand1 = compiler.compile(candidate_id="c1", expression="ts_rank(close, 10)")
    cand2 = compiler.compile(candidate_id="c2", expression="ts_rank(close, 15)")
    cand3 = compiler.compile(candidate_id="c3", expression="ts_rank(close, 20)")

    stagnant_exps = [
        CandidateExperiment(
            candidate=cand1,
            metrics={"sharpe": 1.10, "fitness": 0.80},
            experiment_type=ExperimentType.MUTATION,
        ),
        CandidateExperiment(
            candidate=cand2,
            metrics={"sharpe": 1.12, "fitness": 0.81},
            experiment_type=ExperimentType.MUTATION,
        ),
        CandidateExperiment(
            candidate=cand3,
            metrics={"sharpe": 1.11, "fitness": 0.80},
            experiment_type=ExperimentType.MUTATION,
        ),
    ]

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-test",
        goal_id="goal-test",
        title="Test Hyp",
        statement="Test stagnation hypothesis",
    )
    goal = ResearchGoal(
        goal_id="goal-test",
        description="Goal description",
        max_experiments_per_hypothesis=10,
    )

    state: dict[str, Any] = {
        "run_id": "run-test-stagnation",
        "research_topic": "Test Stagnation",
        "status": "RUNNING",
        "current_hypothesis": hyp.model_dump(mode="json"),
        "hypotheses": [hyp.model_dump(mode="json")],
        "candidate": cand3.model_dump(mode="json"),
        "candidate_id": cand3.candidate_id,
        "candidate_queue": [],
        "experiments": [e.model_dump(mode="json") for e in stagnant_exps],
        "current_experiment": stagnant_exps[-1].model_dump(mode="json"),
        "simulation": SimulationResult(
            operation_key="sim-test-stagnation",
            candidate_id=cand3.candidate_id,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.SIMULATED,
            metrics={"sharpe": 1.11, "fitness": 0.80, "turnover": 0.30},
        ).model_dump(mode="json"),
        "evaluation": EvaluationDecision(
            candidate_id=cand3.candidate_id,
            policy_version="test-policy-v1",
            passed=False,
            rejection_reasons=["LOW_SHARPE"],
        ).model_dump(mode="json"),
        "research_goal": goal.model_dump(mode="json"),
        "catalog": catalog.model_dump(mode="json"),
    }

    out = _research_decision(state)  # type: ignore[arg-type]
    assert out["research_decision"] == ExperimentDecision.EXPLORATION_JUMP.value
    assert out["next_candidate_queued"] is True
    assert out["candidate"] is not None
    first_unused = sorted(catalog.field_names - {"close"})[0]
    assert first_unused in out["candidate"]["expression"]
    assert "ts_zscore" not in out["candidate"]["expression"]
