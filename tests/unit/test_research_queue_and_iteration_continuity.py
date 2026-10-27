"""Research queue admission, near-pass recovery, and iteration continuity.

Verifies:
1. _expression_agent does NOT trigger EXPRESSION_GATE_UNSUPPORTED_QUEUE_EXHAUSTED when intent status is PARTIAL with supported intents > 0.
2. _route_after_research_decision and _optimize_agent rescue near-pass candidates with Sharpe >= 1.25, Fitness >= 0.70, Turnover <= 0.45.
3. AlphaGenerator does NOT generate mechanical fallback formulas when semantic gate rejects candidates.
4. _static_validate synchronizes candidate_queue atomically.
5. AutonomousRunService.run_loop preserves and accumulates experiments across iterations.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from brain_research.application.generation import AlphaGenerator, GeneratedAlphaBatch
from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)
from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_core import (
    CandidateStatus,
    ExecutionMode,
    RunStatus,
    utc_now,
)
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    FieldIntentBinding,
    FieldIntentMap,
    IntentMapStatus,
    MappingKind,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.expression_nodes import (
    _expression_agent,
    _static_validate,
)
from brain_research.graph.nodes.persistence_routes import _route_after_research_decision
from brain_research.llm_contracts.generation.schemas import GeneratedCandidate


@pytest.fixture
def sample_catalog() -> BrainCatalog:
    return BrainCatalog(
        catalog_version="test-cat-149",
        fields=[
            CatalogField(
                name="sales",
                category="FUNDAMENTAL_BASIC",
                data_type="matrix",
                coverage=0.85,
                description="Total sales",
                metadata_status="authoritative",
            ),
            CatalogField(
                name="ebitda",
                category="FUNDAMENTAL_BASIC",
                data_type="matrix",
                coverage=0.80,
                description="EBITDA",
                metadata_status="authoritative",
            ),
            CatalogField(
                name="vwap",
                category="PRICE_VOLUME",
                data_type="matrix",
                coverage=0.99,
                description="Volume weighted average price",
                metadata_status="authoritative",
            ),
            CatalogField(
                name="close",
                category="PRICE_VOLUME",
                data_type="matrix",
                coverage=0.99,
                description="Close price",
                metadata_status="authoritative",
            ),
            CatalogField(
                name="subindustry",
                category="GROUP",
                data_type="group",
                coverage=1.0,
                description="GICS Subindustry",
                metadata_status="authoritative",
            ),
        ],
        operators=[
            CatalogOperator(
                name="rank",
                min_args=1,
                max_args=1,
                category="Cross Sectional",
                signature="rank(x)",
                metadata_status="authoritative",
            ),
            CatalogOperator(
                name="add",
                min_args=2,
                max_args=2,
                category="Arithmetic",
                signature="add(x,y)",
                metadata_status="authoritative",
            ),
            CatalogOperator(
                name="subtract",
                min_args=2,
                max_args=2,
                category="Arithmetic",
                signature="subtract(x,y)",
                metadata_status="authoritative",
            ),
            CatalogOperator(
                name="group_neutralize",
                min_args=2,
                max_args=2,
                category="Group",
                signature="group_neutralize(x,y)",
                metadata_status="authoritative",
            ),
            CatalogOperator(
                name="ts_decay_linear",
                min_args=2,
                max_args=2,
                category="Time Series",
                signature="ts_decay_linear(x,d)",
                metadata_status="authoritative",
            ),
        ],
    )


def test_expression_agent_allows_partial_intent_mapping(
    sample_catalog: BrainCatalog,
) -> None:
    """When intent_map status is PARTIAL but contains >= 1 supported intent, _expression_agent must NOT block."""
    mock_generator = MagicMock()
    mock_generator.generate.return_value = MagicMock(
        candidates=[
            AlphaCandidate(
                candidate_id="cand-1",
                expression="group_neutralize(rank(sales),subindustry)",
                fingerprint="fp-1",
                status=CandidateStatus.GENERATED,
            )
        ],
        rejected_expressions=[],
        rejection_reasons={},
        rejection_diagnostics=[],
        historical_exclusion_count=0,
        selected_prompt_fields=["sales", "subindustry"],
        allocation_candidate_fields=[],
        required_intent_fields=["sales"],
        unresolved_allocation_fields=[],
        authoritative_scope_fields=["sales"],
        prompt_version="test",
        model_name="test",
        prompt_hash="h123",
        hypothesis=None,
        usage={},
    )

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-149",
        statement="Sales growth with unknown revision predicts returns",
        target_intents=["sales"],
    )

    packet = ResearchPacket(
        packet_id="pkt-149",
        title="Test Packet",
        hypothesis=hyp.statement,
        source_manifest=["arxiv:2301.0001"],
        claims=[
            ResearchClaim(
                claim_id="c-1",
                text="claim",
                source_ids=["arxiv:2301.0001"],
                source_tier="academic",
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        created_at=utc_now(),
    )

    card = CanonicalHypothesisCard.from_hypothesis(
        hyp,
        packet=packet,
        target_region="USA",
        target_universe="TOP3000",
        target_delay="1",
    )

    # Intent map is PARTIAL: sales is DIRECT, unknown_revision_intent is UNSUPPORTED
    partial_intent_map = FieldIntentMap(
        hypothesis_id=card.hypothesis_id,
        card_hash=card.card_hash,
        status=IntentMapStatus.PARTIAL,
        required_intents=["sales"],
        covered_intents=["sales"],
        missing_intents=["unknown_revision_intent"],
        bindings=[
            FieldIntentBinding(
                intent="sales",
                selected_fields=["sales"],
                mapping_kind=MappingKind.DIRECT,
            ),
            FieldIntentBinding(
                intent="unknown_revision_intent",
                selected_fields=[],
                mapping_kind=MappingKind.UNSUPPORTED,
            ),
        ],
    )

    state = GraphStateModel(
        run_id="run-149",
        iteration_id="iter-1",
        catalog=sample_catalog,
        research_packet=packet,
        current_hypothesis=hyp,
        hypothesis_card=card,
        field_intent_map=partial_intent_map,
        workflow_mode="autonomous",
        adapter_mode="direct_api",
    )

    node_fn = _expression_agent(generator=mock_generator)
    output = node_fn(state.to_state())

    # Must NOT block run or produce BLOCKED candidate
    assert output.get("status") != RunStatus.BLOCKED.value
    audit_types = [e.get("event_type") for e in output.get("audit_events", [])]
    assert "EXPRESSION_GATE_UNSUPPORTED_QUEUE_EXHAUSTED" not in audit_types
    assert output.get("candidate_id") == "cand-1"


def test_route_after_research_decision_rescues_near_pass_high_sharpe(
    sample_catalog: BrainCatalog,
) -> None:
    """When a candidate achieves Sharpe >= 1.25, Fitness >= 0.70, Turnover <= 0.45, it routes to optimize_agent."""
    cand = AlphaCandidate(
        candidate_id="cand-near-pass",
        expression="group_neutralize(rank(subtract(vwap,close)),subindustry)",
        fingerprint="fp-near-pass",
        status=CandidateStatus.SIMULATED,
    )
    sim = SimulationResult(
        candidate_id=cand.candidate_id,
        operation_key="op-1",
        status="SUCCEEDED",
        execution_mode=ExecutionMode.REAL,
        metrics={
            "sharpe": 1.42,
            "fitness": 0.85,  # Below 1.00 threshold!
            "turnover": 0.2077,  # Below 0.45!
            "pnl": 3691192.0,
            "returns": 0.0746,
            "drawdown": 0.0759,
            "margin": 0.000718,
        },
    )
    eval_dec = EvaluationDecision(
        candidate_id=cand.candidate_id,
        passed=False,
        policy_version="policy-test",
        rejection_reasons=["LOW_FITNESS"],
    )

    state = GraphStateModel(
        run_id="run-149",
        iteration_id="iter-1",
        catalog=sample_catalog,
        candidate=cand,
        simulation=sim,
        evaluation=eval_dec,
        workflow_mode="autonomous",
    )

    next_node = _route_after_research_decision(state.to_state())
    assert next_node == "optimize_agent", (
        f"Expected optimize_agent for near-pass alpha, got {next_node}"
    )


def test_alpha_generator_no_mechanical_fallback(sample_catalog: BrainCatalog) -> None:
    """AlphaGenerator must return candidates = [] when semantic gate fails, without mechanical formulas."""
    mock_client = MagicMock()
    mock_client.complete_json.return_value = GeneratedAlphaBatch(
        hypothesis="test",
        candidates=[GeneratedCandidate(expression="rank(sales)")],
    )

    generator = AlphaGenerator(client=mock_client, catalog=sample_catalog)

    packet = ResearchPacket(
        packet_id="pkt-149",
        title="Test Title",
        hypothesis="Test hypothesis",
        source_manifest=["arxiv:2301.0001"],
        claims=[
            ResearchClaim(
                claim_id="c-1",
                text="claim",
                source_ids=["arxiv:2301.0001"],
                source_tier="academic",
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        created_at=utc_now(),
    )

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-149",
        statement="Test hypothesis requiring profitability",
        target_intents=["unsupported_operating_profitability"],
    )

    card = CanonicalHypothesisCard.from_hypothesis(
        hyp,
        packet=packet,
        target_region="USA",
        target_universe="TOP3000",
        target_delay="1",
    )

    res = generator.generate(
        packet,
        canonical_hypothesis_card=card,
        pipeline_v2_mode="enforced",
        external_simulation=True,
    )

    assert len(res.candidates) == 0


def test_static_validate_atomic_queue_sync(sample_catalog: BrainCatalog) -> None:
    """_static_validate must synchronize candidate_queue atomically."""
    c1 = AlphaCandidate(
        candidate_id="cand-1",
        expression="rank(sales)",
        fingerprint="fp-1",
        status=CandidateStatus.GENERATED,
    )
    c2 = AlphaCandidate(
        candidate_id="cand-2",
        expression="invalid_syntax((",
        fingerprint="fp-2",
        status=CandidateStatus.GENERATED,
    )
    c3 = AlphaCandidate(
        candidate_id="cand-3",
        expression="rank(ebitda)",
        fingerprint="fp-3",
        status=CandidateStatus.GENERATED,
    )

    state = GraphStateModel(
        run_id="run-149",
        iteration_id="iter-1",
        catalog=sample_catalog,
        candidate=c1,
        candidate_batch=[c1, c2, c3],
        candidate_queue=[c2, c3],
    )

    output = _static_validate(state.to_state())

    valid_batch = output.get("candidate_batch", [])
    assert len(valid_batch) == 2
    assert [c["candidate_id"] for c in valid_batch] == ["cand-1", "cand-3"]

    queue = output.get("candidate_queue", [])
    assert len(queue) == 1
    assert queue[0]["candidate_id"] == "cand-3"


def test_research_decision_preserves_near_pass_for_optimizer_when_queue_not_empty(
    sample_catalog: BrainCatalog,
) -> None:
    """_research_decision must NOT pop next queue candidate if current candidate is viable for optimize_agent."""
    from brain_research.graph.nodes.decision_nodes import _research_decision

    cand1 = AlphaCandidate(
        candidate_id="cand-elite-1",
        expression="group_neutralize(rank(sales),subindustry)",
        fingerprint="fp-elite-1",
        status=CandidateStatus.SIMULATED,
    )
    cand2 = AlphaCandidate(
        candidate_id="cand-queue-2",
        expression="group_neutralize(rank(ebitda),subindustry)",
        fingerprint="fp-queue-2",
        status=CandidateStatus.GENERATED,
    )
    sim1 = SimulationResult(
        candidate_id=cand1.candidate_id,
        operation_key="op-elite",
        status="SUCCEEDED",
        execution_mode=ExecutionMode.REAL,
        metrics={
            "sharpe": 1.48,
            "fitness": 0.95,
            "turnover": 0.2059,
            "pnl": 4159535.0,
            "returns": 0.0841,
        },
    )
    eval1 = EvaluationDecision(
        candidate_id=cand1.candidate_id,
        passed=False,
        policy_version="policy-test",
        rejection_reasons=["LOW_FITNESS"],
    )

    state = GraphStateModel(
        run_id="run-149",
        iteration_id="iter-1",
        catalog=sample_catalog,
        candidate=cand1,
        simulation=sim1,
        evaluation=eval1,
        candidate_queue=[cand2],
        workflow_mode="autonomous",
    )

    output = _research_decision(state.to_state())

    merged = {**state.to_state(), **output}

    # Candidate must remain cand-elite-1, evaluation must NOT be cleared, queue must remain intact
    assert merged.get("candidate_id") == "cand-elite-1"
    assert merged.get("evaluation") is not None
    assert merged.get("simulation") is not None

    # Next node must be optimize_agent, not persist_memory or static_validate!
    next_node = _route_after_research_decision(merged)
    assert next_node == "optimize_agent"


def test_run_loop_accumulates_prior_experiments(sample_catalog: BrainCatalog) -> None:
    """run_loop must pass accumulated prior experiments into subsequent run_once calls."""
    from brain_research.application.service import AutonomousRunService
    from brain_research.config import load_settings

    settings = load_settings()
    service = AutonomousRunService(settings)

    exp1 = CandidateExperiment(
        candidate=AlphaCandidate(
            candidate_id="cand-iter-1",
            expression="rank(sales)",
            fingerprint="fp-1",
            status=CandidateStatus.SIMULATED,
        ),
        simulation=SimulationResult(
            candidate_id="cand-iter-1",
            operation_key="op-1",
            status="SUCCEEDED",
            execution_mode=ExecutionMode.REAL,
            metrics={"sharpe": 1.1},
        ),
    )

    recorded_priors: list[Any] = []

    def mock_run_once(*args, **kwargs):
        priors = kwargs.get("prior_experiments")
        recorded_priors.append(list(priors) if priors else [])
        ret = MagicMock()
        ret.status = RunStatus.COMPLETED
        ret.experiments = [exp1] if len(recorded_priors) == 1 else []
        ret.audit_events = []
        return ret

    service.run_once = mock_run_once
    service.run_loop(max_iterations=2)

    assert len(recorded_priors) == 2
    # First iteration has empty priors
    assert len(recorded_priors[0]) == 0
    # Second iteration receives experiments accumulated from first iteration!
    assert len(recorded_priors[1]) == 1
    assert recorded_priors[1][0].candidate.candidate_id == "cand-iter-1"
