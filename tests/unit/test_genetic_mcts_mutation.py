"""Unit tests for Multi-Generation Evolution, AST Crossover Engine, and MCTS Mutation Engine."""

from __future__ import annotations

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.generation import (
    MCTSMutationEngine,
    run_multi_generation_evolution_cycle,
)
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.memory import AlphaPopulation
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.transformations import ASTGeneticEngine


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

    for child_expr in offspring:
        val = compiler.validate(child_expr)
        assert val.valid, f"Offspring expression '{child_expr}' must be 100% statically valid: {val.errors}"

    # Verify recombination of genes
    combined_genes = any(
        ("sales" in child or "assets" in child or "ts_rank" in child)
        and ("close" in child or "open" in child or "group_rank" in child or "sector" in child)
        for child in offspring
    )
    assert combined_genes, f"F1 offspring should combine genes from both parents. Offspring: {offspring}"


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

    assert best_mutated_expr != initial_expr, "Mutated expression should differ from original"
    assert best_score > initial_score, (
        f"MCTS mutated score ({best_score:.3f}) should exceed initial score ({initial_score:.3f})"
    )


def test_population_evolution_no_memory_leak() -> None:
    """Test 3: AlphaPopulation tournament selection and 3-generation evolution cycle run without memory bloat or hanging."""
    catalog = default_catalog()
    pop = AlphaPopulation(max_population_size=30)

    # Seed initial population of alphas (Sharpe > 1.20)
    pop.add_individual("ts_rank(sales / assets, 10)", {"sharpe": 1.25, "turnover": 0.40})
    pop.add_individual("group_rank(close / open, sector)", {"sharpe": 1.35, "turnover": 0.35})
    pop.add_individual("ts_decay_linear(divide(ebitda, cap), 10)", {"sharpe": 1.40, "turnover": 0.25})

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
    assert len(final_pop.individuals) <= 30, "Population size must remain bounded by max_population_size"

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
