"""Research allocation, generation isolation, and evaluation persistence contracts."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock

from sqlalchemy.orm import Session

from brain_research.agents.alpha_agent import _resolve_curated_fields
from brain_research.application.generation import AlphaGenerator
from brain_research.application.manager import ResearchManager
from brain_research.domain.alpha import default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog, CatalogField
from brain_research.domain.manager import ResearchAction, ResearchBudget
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_core import ExecutionMode
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    ExpectedDirection,
    ResearchClaim,
    ResearchGoal,
    ResearchHypothesis,
    ResearchPacket,
    TransferabilityStatus,
)
from brain_research.graph.nodes.decision_nodes import _research_decision
from brain_research.graph.nodes.hypothesis_contract import (
    _align_hypothesis_to_allocation,
)
from brain_research.graph.nodes.persistence_routes import _route_after_research_decision
from brain_research.graph.nodes.planning_nodes import _planner_agent
from brain_research.llm_contracts.generation.schemas import (
    GeneratedAlphaBatch,
    GeneratedCandidate,
)
from brain_research.llm_contracts.hypothesis import HypothesisFormulation
from brain_research.persistence.models import EvaluationRecord
from brain_research.persistence.runtime import DomainStateRepository


def _make_packet(
    packet_id: str = "pkt-1",
    category: str = "QUALITY_PROFITABILITY",
    hypothesis: str = "Operating cash flow accrual anomaly generates alpha",
    categories: list[str] | None = None,
    keywords: list[str] | None = None,
    card_hash: str | None = None,
) -> ResearchPacket:
    return ResearchPacket(
        packet_id=packet_id,
        source_manifest=["src-manifest-1"],
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Operating cash flows provide high quality forward returns signal.",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis=hypothesis,
        mechanism="Cash flow accrual divergence.",
        category=category,
        target_categories=categories or ["Fundamental"],
        target_field_keywords=keywords or ["roe", "profitability"],
        card_hash=card_hash,
        created_at=datetime.now(timezone.utc),
    )


def test_manager_preserves_fresh_packet_theme_when_run_has_prior_experiments() -> None:
    """Phase 1: ResearchManager preserves fresh packet category even if prior experiments exist."""
    memory = ResearchMemory()
    cartography = memory.cartography
    cartography.category_failure_patterns["QUALITY_PROFITABILITY"] = [
        "FAILURE_THRESHOLD"
    ] * 10

    budget = ResearchBudget(max_total_experiments=50, experiments_consumed=5)
    manager = ResearchManager(memory=memory, budget=budget)

    # Prior experiments in the run (unpassed to allow new opportunity exploration)
    exp = MagicMock()
    exp.experiment_id = "exp-prior-1"
    exp.evaluation = MagicMock()
    exp.evaluation.passed = False

    packet = _make_packet(
        packet_id="pkt-fresh-1",
        category="QUALITY_PROFITABILITY",
        categories=["Fundamental"],
        keywords=["roe", "profitability"],
    )

    allocation = manager.allocate(
        experiments=[exp] * 5,
        hypotheses=[],
        findings=[],
        catalog=default_catalog(),
        goal=ResearchGoal(goal_id="g-1", description="test goal", max_hypotheses=10),
        packet=packet,
    )

    assert allocation.action == ResearchAction.EXPLORE_NEW_HYPOTHESIS
    assert allocation.category == "QUALITY_PROFITABILITY"


def test_align_hypothesis_merges_llm_intents_with_catalog_seeds() -> None:
    """Phase 2: _align_hypothesis_to_allocation preserves valid catalog-backed LLM intents."""
    catalog = default_catalog()
    raw_hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-test-1",
        statement="Test statement",
        target_categories=["Fundamental", "Option"],
        target_field_keywords=[
            "short_term_debt",
            "interest_expense",
            "implied_volatility_skew",
        ],
        target_intents=["volatility", "debt_equity", "revision_velocity"],
    )

    aligned = _align_hypothesis_to_allocation(
        raw_hypothesis,
        topic="institutional_flow",
        catalog=catalog,
        allocation=None,
    )

    # The aligned hypothesis merges the LLM intents with catalog-derived seeds.
    assert "volatility" in aligned.target_intents
    assert "debt_equity" in aligned.target_intents
    assert len(aligned.target_intents) <= 8


def test_planner_sovereign_pivot_updates_research_packet_card_parity() -> None:
    """Phase 3: planner_agent synchronizes research_packet when sovereign keywords are pivoted."""
    catalog = default_catalog()
    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-sov-1",
        goal_id="goal-sov",
        lineage_id="hyp-sov-1",
        statement="Sovereign spread and yield curve slope divergence alpha",
        economic_mechanism="Macro interest rate sensitivity",
        expected_direction=ExpectedDirection.POSITIVE,
        holding_horizon_days=20,
        required_intents=["returns", "volume"],
        target_categories=["Price Volume"],
        target_region="USA",
        target_universe="TOP3000",
        transferability_status=TransferabilityStatus.DIRECT,
    )

    packet = _make_packet(
        packet_id="pkt-sov-1",
        hypothesis="Sovereign spread and yield curve slope divergence alpha",
        category="PRICE_MOMENTUM_REVERSAL",
        categories=["Price Volume"],
        keywords=["returns", "volume"],
        card_hash=card.card_hash,
    )

    state = {
        "run_id": "run-test-sov",
        "iteration_id": "iter-1",
        "pipeline_v2_mode": "enforced",
        "hypothesis_card": card.model_dump(mode="json"),
        "research_packet": packet.model_dump(mode="json"),
        "current_hypothesis": {
            "hypothesis_id": "hyp-sov-1",
            "statement": "Sovereign spread and yield curve slope divergence alpha",
            "title": "Sovereign Test",
            "target_categories": ["Price Volume"],
            "target_field_keywords": ["returns", "volume"],
            "target_intents": ["returns", "volume"],
        },
        "allocation_contract": {
            "category": "PRICE_MOMENTUM_REVERSAL",
            "target_categories": ["Price Volume"],
            "target_keywords": ["returns", "volume"],
        },
        "catalog": catalog.model_dump(mode="json"),
        "simulation_settings": {},
    }

    planner_node = _planner_agent()
    result = planner_node(state)

    updated_pkt = result.get("research_packet")
    updated_card = result.get("hypothesis_card")
    assert updated_pkt is not None
    assert updated_card is not None
    assert result["status"] == "BLOCKED"
    assert updated_card["statement"] == card.statement
    assert updated_pkt["hypothesis"] == updated_card["statement"]
    assert updated_pkt["card_hash"] == updated_card["card_hash"]


def test_generation_allocation_contract_lists_only_allowed_prompt_fields() -> None:
    """Phase 4: Candidate fields in contract section are strictly a subset of prompt fields."""
    catalog = default_catalog()
    gen = AlphaGenerator(client=MagicMock(), catalog=catalog)

    packet = _make_packet(
        packet_id="pkt-gen-test",
        category="FUNDAMENTAL_VALUATION",
        hypothesis="Operating cash flow yield spread generates alpha",
        categories=["Fundamental"],
        keywords=["operating_income", "assets", "sales"],
    )

    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-gen-test",
        goal_id="goal-test",
        lineage_id="hyp-gen-test",
        statement="Operating cash flow yield spread generates alpha",
        economic_mechanism="Cash flow multiples",
        expected_direction=ExpectedDirection.POSITIVE,
        holding_horizon_days=20,
        required_intents=["earnings"],
        target_categories=["Fundamental"],
        target_region="USA",
        target_universe="TOP3000",
        transferability_status=TransferabilityStatus.DIRECT,
    )

    mock_client = MagicMock()
    mock_client.complete_json.return_value = GeneratedAlphaBatch(
        candidates=[
            GeneratedCandidate(expression="group_rank(operating_income, subindustry)")
        ],
        hypothesis="test",
    )
    gen.client = mock_client

    gen.generate(
        packet=packet,
        card=card,
        allocation_contract={
            "category": "FUNDAMENTAL_VALUATION",
            "target_categories": ["Fundamental"],
            "target_keywords": [
                "operating_income",
                "assets",
                "sales",
                "non_existent_field_12345",
            ],
            "candidate_fields": [
                "operating_income",
                "assets",
                "sales",
                "non_existent_field_12345",
            ],
        },
    )

    assert mock_client.complete_json.called
    user_prompt = mock_client.complete_json.call_args.kwargs["user"]
    cand_fields_match = re.search(r"- Candidate fields:\s*([^\n]+)", user_prompt)
    assert cand_fields_match is not None
    cand_fields = [f.strip() for f in cand_fields_match.group(1).split(",")]
    assert "non_existent_field_12345" not in cand_fields
    for cf in cand_fields:
        assert cf in user_prompt


def test_generation_does_not_reject_novel_packet_expressions_due_to_unrelated_historical_fingerprints() -> (
    None
):
    """Fix: Historical skeletons from past hypotheses must not ban standard wrappers in fresh packets."""
    catalog = default_catalog()
    gen = AlphaGenerator(client=MagicMock(), catalog=catalog)

    fresh_packet = _make_packet(
        packet_id="pkt-brand-new",
        category="VOLATILITY_RISK",
        hypothesis="Variance risk premium in equity options predicts return drift",
        categories=["Option", "Price Volume"],
        keywords=["implied_volatility_call_30", "parkinson_volatility_10", "adv20"],
    )

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-brand-new",
        statement=fresh_packet.hypothesis,
        mechanism=fresh_packet.mechanism,
        target_categories=["Option", "Price Volume"],
        target_field_keywords=["iv_skew", "adv20"],
        target_intents=["volatility", "liquidity"],
        packet_id=fresh_packet.packet_id,
    )

    card = CanonicalHypothesisCard.from_hypothesis(
        hyp,
        packet=fresh_packet,
        target_region="USA",
        target_universe="TOP3000",
    )

    # Historical expressions from old, completed runs/hypotheses using the standard skeleton
    old_skeleton_expr = (
        "group_neutralize(ts_decay_linear(subtract(close, open), 10), subindustry)"
    )
    excluded_expressions = [old_skeleton_expr] * 5

    # Prior experiments belonging to an unrelated past hypothesis
    prior_experiments = [
        CandidateExperiment(
            candidate=AlphaCandidate(
                candidate_id="c_old_1",
                expression=old_skeleton_expr,
                fingerprint="fp_old_1",
                hypothesis_id="hyp-unrelated-past",
            ),
            hypothesis_id="hyp-unrelated-past",
        )
    ]

    # LLM produces a brand-new quantitative expression for the fresh hypothesis using default_catalog fields
    llm_expression = "group_neutralize(ts_decay_linear(subtract(rank(iv_skew), rank(adv20)), 15), subindustry)"

    mock_client = MagicMock()
    mock_client.complete_json.return_value = GeneratedAlphaBatch(
        candidates=[GeneratedCandidate(expression=llm_expression)],
        hypothesis=fresh_packet.hypothesis,
    )
    gen.client = mock_client

    result = gen.generate(
        packet=fresh_packet,
        canonical_hypothesis_card=card,
        excluded_expressions=excluded_expressions,
        prior_experiments=prior_experiments,
    )

    # Must NOT be rejected as structural_repeat
    assert "structural_repeat" not in result.rejection_reasons
    # Candidate must be the LLM expression, NOT a catalog fallback (-fb-)
    assert len(result.candidates) >= 1
    assert "-fb-" not in result.candidates[0].candidate_id
    assert re.sub(r"\s+", "", result.candidates[0].expression) == re.sub(
        r"\s+", "", llm_expression
    )


def test_post_eval_routing_and_optimization_report_scoping() -> None:
    """Phase 5A: Mutated candidates reset simulation/evaluation; passing candidates optimize correctly."""
    cand_a = AlphaCandidate(
        candidate_id="cand-a", expression="rank(close)", fingerprint="fp-a"
    )
    sim_a = SimulationResult(
        candidate_id="cand-a",
        operation_key="op-a",
        execution_mode=ExecutionMode.SIMULATED,
        status="SUCCEEDED",
        metrics={"sharpe": 0.85, "fitness": 0.50, "pnl": 100000.0, "turnover": 0.20},
    )
    eval_a = EvaluationDecision(
        candidate_id="cand-a",
        policy_version="v1",
        passed=False,
        rejection_reasons=["LOW_FITNESS"],
        scorecard={"sharpe": 0.85, "fitness": 0.50, "pnl": 100000.0},
    )

    state = {
        "run_id": "run-post-eval",
        "iteration_id": "iter-1",
        "candidate": cand_a.model_dump(mode="json"),
        "candidate_id": "cand-a",
        "simulation": sim_a.model_dump(mode="json"),
        "evaluation": eval_a.model_dump(mode="json"),
        "candidate_queue": [],
        "candidate_batch": [],
        "experiments": [],
        "hypotheses": [],
        "audit_events": [],
        "policy": {
            "version": "v1",
            "limits": {"max_duration_seconds": 3600, "max_iterations": 10},
        },
        "evaluation_policy": {
            "version": "evaluation-adaptive-v3",
            "min_sharpe": 1.25,
            "min_fitness": 1.0,
            "max_turnover": 0.7,
        },
    }

    # Simulate research_decision mutating candidate A into candidate B_0
    mock_agent = MagicMock()
    cand_b = AlphaCandidate(
        candidate_id="cand-b",
        expression="group_rank(close, subindustry)",
        fingerprint="fp-b",
    )
    mock_agent.refine_with_strategic_directive.return_value = [cand_b]

    output = _research_decision(state, alpha_agent=mock_agent)
    assert output["candidate"]["candidate_id"] == "cand-b"
    assert output["simulation"] is None
    assert output["evaluation"] is None
    assert output["optimization_report"] is None

    # Verify routing: unsimulated candidate B must route to persist_memory, NOT optimize_agent
    merged_state = {**state, **output}
    route_b = _route_after_research_decision(merged_state)
    assert route_b == "persist_memory"

    # Now simulate cand-b passes IS evaluation
    eval_b_pass = EvaluationDecision(
        candidate_id="cand-b",
        policy_version="v1",
        passed=True,
        rejection_reasons=[],
        scorecard={"sharpe": 1.80, "fitness": 1.20, "turnover": 0.25},
    )
    pass_state = {
        **merged_state,
        "evaluation": eval_b_pass.model_dump(mode="json"),
        "candidate": cand_b.model_dump(mode="json"),
        # Stale optimization report from candidate A
        "optimization_report": {"candidate_id": "cand-a", "improved": False},
    }

    # Should route to optimize_agent because cand-b itself has NOT been optimized yet
    route_pass = _route_after_research_decision(pass_state)
    assert route_pass == "optimize_agent"


def test_dedupe_persistence_and_runtime_save_evaluation_update(tmp_path: Any) -> None:
    """Phase 5B: save_evaluation updates existing records if new outcome is passed=True."""
    db_file = tmp_path / "test_eval.db"
    db_url = f"sqlite:///{db_file}"
    repo = DomainStateRepository(db_url)

    # Step 1: Pre-simulation failure is recorded
    fail_decision = EvaluationDecision(
        candidate_id="cand-best-1",
        policy_version="v1",
        passed=False,
        rejection_reasons=["LOW_FITNESS"],
        scorecard={"sharpe": 1.67, "fitness": 0.81},
    )
    repo.save_evaluation(candidate_id="cand-best-1", decision=fail_decision)

    # Step 2: Later, real simulation passes with Sharpe 1.96, Fitness 1.04
    pass_decision = EvaluationDecision(
        candidate_id="cand-best-1",
        policy_version="v1",
        passed=True,
        rejection_reasons=[],
        scorecard={"sharpe": 1.96, "fitness": 1.04, "pnl": 6771622.0},
    )
    repo.save_evaluation(candidate_id="cand-best-1", decision=pass_decision)

    # Query DB directly to verify passed=True was updated
    with Session(repo.engine) as session:
        rec = (
            session.query(EvaluationRecord)
            .filter_by(candidate_id="cand-best-1")
            .first()
        )
        assert rec is not None
        assert rec.passed is True
        assert rec.scorecard["sharpe"] == 1.96


def test_curated_fields_excludes_vector_data_type() -> None:
    """Phase 6A: _resolve_curated_fields in alpha_agent filters out vector event fields."""
    cat = BrainCatalog(
        catalog_version="test-cat",
        operators=default_catalog().operators[:5],
        fields=[
            CatalogField(
                name="anl4_adxqfv110_pu",
                category="Analyst",
                data_type="vector",
                coverage=0.70,
            ),
            CatalogField(
                name="anl4_adxqfv110_down",
                category="Analyst",
                data_type="vector",
                coverage=0.70,
            ),
            CatalogField(
                name="interest_expense",
                category="Fundamental",
                data_type="matrix",
                coverage=0.90,
            ),
            CatalogField(
                name="anl4_afv4_median_eps",
                category="Analyst",
                data_type="matrix",
                coverage=0.90,
            ),
            CatalogField(
                name="subindustry",
                category="Price Volume",
                data_type="group",
                coverage=1.0,
            ),
        ],
    )

    resolved = _resolve_curated_fields(
        catalog=cat,
        hypothesis=MagicMock(
            target_categories=["Analyst", "Fundamental"],
            target_field_keywords=["interest_expense"],
        ),
        packet=None,
        max_fields=10,
    )

    assert "anl4_adxqfv110_pu" not in resolved
    assert "anl4_adxqfv110_down" not in resolved
    assert "interest_expense" in resolved
    assert "anl4_afv4_median_eps" in resolved


def test_hypothesis_target_intents_auto_truncation() -> None:
    """Phase 6B: HypothesisFormulation automatically truncates target_intents > 8 without error."""
    raw_data = {
        "title": "Test Title",
        "statement": "Test Statement for multi-factor alpha",
        "rationale": "Economic rationale",
        "holding_horizon_days": 15,
        "target_intents": [
            "returns",
            "volume",
            "liquidity",
            "volatility",
            "earnings",
            "operating_cash_flow",
            "adv20",
            "close",
            "debt_equity",
            "revision_velocity",  # 10 items
        ],
        "expected_direction": "positive: " + "a" * 300,  # > 256 chars
    }

    formulation = HypothesisFormulation.model_validate(raw_data)
    assert len(formulation.target_intents) == 8
    assert len(formulation.expected_direction) <= 256
