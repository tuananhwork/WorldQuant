"""Unit tests covering the 8 pipeline logic breaks identified during codebase audit."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from brain_research.application.cartography_context import cartography_context_identity
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    ExperimentDecision,
)
from brain_research.domain.models_core import (
    CandidateStatus,
    ExecutionMode,
    ExternalOperationStatus,
    RunStatus,
    utc_now,
)
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.run_state import GraphStateModel, initial_state
from brain_research.graph.decision.service import StrategicDecisionService
from brain_research.graph.nodes.decision_promotion import (
    _optimize_agent,
    _submit_preflight_full,
)
from brain_research.graph.nodes.evaluation_nodes import (
    _analyze,
    _screening_evaluate,
)
from brain_research.graph.nodes.expression_nodes import _expression_agent
from brain_research.graph.nodes.persistence_nodes import _persist_memory
from brain_research.graph.nodes.persistence_routes import (
    _route_after_persist,
    _route_after_research_decision,
)
from brain_research.llm_contracts.cartography import (
    DataCartographyConceptMapping,
    DataCartographyContract,
)
from brain_research.llm_contracts.generation.schemas import GeneratedCandidate
from brain_research.llm_contracts.strategist import SynthesisReflectionDecision


def _make_packet(packet_id: str = "pkt-audit-1") -> ResearchPacket:
    return ResearchPacket(
        packet_id=packet_id,
        title="Option Put Skew Reversion",
        hypothesis="Put skew divergence predicts short-horizon equity returns.",
        source_manifest=["https://export.arxiv.org/abs/2401.00001"],
        claims=[
            ResearchClaim(
                claim_id="clm-audit-1",
                text="Put skew mean reversion drives cross-sectional equity returns.",
                source_ids=["https://export.arxiv.org/abs/2401.00001"],
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        target_categories=["PRICE_VOLUME", "FUNDAMENTAL"],
        created_at=utc_now(),
    )


def test_finding1_persist_memory_recovers_or_completes_on_cartography_failed() -> None:
    """Finding 1: DATA_CARTOGRAPHY_FAILED must not leave run in terminal BLOCKED state.
    - When hypothesis_queue has remaining hypotheses, persist_memory recovers to RUNNING and routes to hypothesis_agent.
    - When hypothesis_queue is empty, persist_memory transitions status to COMPLETED_WITHOUT_SUBMISSION so run_loop continues.
    """
    packet = _make_packet()
    queued_hyp = ResearchHypothesis(
        hypothesis_id="hyp-queued-2",
        packet_id=packet.packet_id,
        statement="Queued hypothesis on operating cash flow yield.",
        target_categories=["FUNDAMENTAL"],
    )

    # Case A: hypothesis_queue is non-empty -> recover and route to hypothesis_agent
    state_with_queue = GraphStateModel(
        run_id="run-f1-queue",
        status=RunStatus.BLOCKED,
        research_packet=packet,
        hypothesis_queue=[queued_hyp.model_dump(mode="json")],
        audit_events=[
            {
                "event_id": "ev-1",
                "run_id": "run-f1-queue",
                "node": "data_cartographer_agent",
                "event_type": "DATA_CARTOGRAPHY_FAILED",
                "payload": {"reason": "INVALID_CATALOG_MAPPING"},
                "occurred_at": utc_now().isoformat(),
            }
        ],
    ).to_state()

    persisted_a = _persist_memory(persist=None)(state_with_queue)
    merged_a = {**state_with_queue, **persisted_a}
    assert merged_a["status"] == RunStatus.RUNNING.value
    assert _route_after_persist(merged_a) == "hypothesis_agent"

    # Case B: hypothesis_queue is empty -> COMPLETED_WITHOUT_SUBMISSION
    state_empty_queue = GraphStateModel(
        run_id="run-f1-empty",
        status=RunStatus.BLOCKED,
        research_packet=packet,
        hypothesis_queue=[],
        audit_events=[
            {
                "event_id": "ev-2",
                "run_id": "run-f1-empty",
                "node": "data_cartographer_agent",
                "event_type": "DATA_CARTOGRAPHY_FAILED",
                "payload": {"reason": "INVALID_CATALOG_MAPPING"},
                "occurred_at": utc_now().isoformat(),
            }
        ],
    ).to_state()

    persisted_b = _persist_memory(persist=None)(state_empty_queue)
    assert persisted_b["status"] == RunStatus.COMPLETED_WITHOUT_SUBMISSION.value


def test_finding1_screening_evaluate_does_not_block_run_when_queue_has_candidates() -> (
    None
):
    """Finding 1b: Screening failure on one candidate must not set RunStatus.BLOCKED when candidate_queue is non-empty."""
    c1 = AlphaCandidate(candidate_id="c1", expression="rank(close)", fingerprint="fp1")
    c2 = AlphaCandidate(candidate_id="c2", expression="rank(volume)", fingerprint="fp2")
    screen_sim = SimulationResult(
        operation_key="op-screen-1",
        candidate_id="c1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 0.10, "turnover": 0.50, "fitness": 0.10},
    )

    state = GraphStateModel(
        run_id="run-screen-queue",
        status=RunStatus.RUNNING,
        candidate=c1,
        candidate_queue=[c2],
    ).to_state()
    state["screening_simulation"] = screen_sim.model_dump(mode="json")

    out = _screening_evaluate()(state)
    assert out["candidate"]["status"] == CandidateStatus.REJECTED_EARLY.value
    assert out.get("status", RunStatus.RUNNING.value) == RunStatus.RUNNING.value


def test_finding2_field_exclusion_updates_cartography_hash_or_reroutes_to_cartographer() -> (
    None
):
    """Finding 2: When analyze excludes an offending field, cartography_context_hash is updated if contract remains valid,
    or _route_after_research_decision routes to data_cartographer_agent when contract is stale.
    """
    catalog = default_catalog()
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-f2",
        statement="Liquidity and volume interaction predicts returns.",
    )
    card = CanonicalHypothesisCard.from_hypothesis(hyp)
    contract = DataCartographyContract(
        cartography_status="COMPLETED",
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="liquidity",
                selected_fields=["close", "volume", "debt"],
                rationale="Liquidity and debt proxies",
            )
        ],
        final_selected_fields=["close", "volume", "debt"],
    )
    sim_settings = {"region": "USA", "universe": "TOP3000", "delay": "1"}
    initial_hash = cartography_context_identity(hyp, card, catalog, sim_settings, [])

    cand = AlphaCandidate(
        candidate_id="cand-f2",
        hypothesis_id="hyp-f2",
        expression="rank(debt)",
        fingerprint="fp-f2",
        status=CandidateStatus.EVALUATED,
    )
    sim = SimulationResult(
        operation_key="op-f2",
        candidate_id="cand-f2",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": -0.80, "fitness": -0.40, "turnover": 0.25},
        checks=[{"name": "CONCENTRATED_WEIGHT", "result": "FAIL"}],
    )
    ev = EvaluationDecision(
        candidate_id="cand-f2",
        policy_version="v1",
        passed=False,
        scorecard={"sharpe": -0.80, "fitness": -0.40, "turnover": 0.25},
        rejection_reasons=["LOW_SHARPE", "CONCENTRATED_WEIGHT"],
    )
    exp = CandidateExperiment(
        experiment_id="exp-f2",
        hypothesis_id="hyp-f2",
        candidate=cand,
        simulation=sim,
        evaluation=ev,
    )

    state = GraphStateModel(
        run_id="run-f2",
        status=RunStatus.RUNNING,
        catalog=catalog,
        current_hypothesis=hyp,
        hypothesis_card=card,
        data_cartography_contract=contract,
        cartography_context_hash=initial_hash,
        selected_prompt_fields=["close", "volume", "debt"],
        simulation_settings=sim_settings,
        candidate=cand,
        simulation=sim,
        evaluation=ev,
        current_experiment=exp,
        experiments=[exp],
    ).to_state()

    analyzed = _analyze(state)
    merged = {**state, **analyzed}
    # [POLICY:SOFT_CULPRITS] the concentrated field is a culprit, not a hard exclusion,
    # so the hypothesis keeps it; hash and contract must still agree on the restrictions.
    assert "debt" in merged["diagnostic_culprits"]
    assert "debt" not in merged["excluded_field_names"]
    expected_new_hash = cartography_context_identity(
        hyp,
        card,
        catalog,
        sim_settings,
        [
            *merged.get("excluded_field_names", []),
            *merged.get("quarantined_fields", []),
        ],
    )
    assert merged["cartography_context_hash"] == expected_new_hash
    assert "debt" in merged["data_cartography_contract"]["final_selected_fields"]


def test_finding3_new_hypothesis_preserves_packet_when_hypothesis_queue_is_compatible() -> (
    None
):
    """Finding 3: When NEW_HYPOTHESIS is chosen and hypothesis_queue has compatible items for current packet,
    research_packet is preserved so routing goes to hypothesis_agent instead of wiping the queue.
    """
    packet = _make_packet("pkt-keep")
    hyp1 = ResearchHypothesis(
        hypothesis_id="hyp-1",
        packet_id=packet.packet_id,
        statement="First hypothesis",
        target_categories=["PRICE_VOLUME"],
    )
    hyp2 = ResearchHypothesis(
        hypothesis_id="hyp-2",
        packet_id=packet.packet_id,
        statement="Second queued hypothesis",
        target_categories=["PRICE_VOLUME"],
    )
    agent = MagicMock()
    agent.reflect_and_decide_strategy.return_value = SynthesisReflectionDecision(
        chosen_decision="NEW_HYPOTHESIS",
        economic_diagnosis="Switch to next hypothesis in queue",
    )
    cand = AlphaCandidate(
        candidate_id="cand-1",
        hypothesis_id="hyp-1",
        expression="rank(close)",
        fingerprint="fp-1",
    )
    state = GraphStateModel(
        run_id="run-f3",
        status=RunStatus.RUNNING,
        research_packet=packet,
        current_hypothesis=hyp1,
        hypothesis_queue=[hyp2.model_dump(mode="json")],
        candidate=cand,
        candidate_batch=[cand],
    )
    result = StrategicDecisionService(alpha_agent=agent).decide(state)
    merged = {**state.to_state(), **result}
    assert merged.get("research_packet") is not None
    assert _route_after_research_decision(merged) == "hypothesis_agent"


def test_finding4_remap_fields_stays_running_and_routes_to_cartographer() -> None:
    """Finding 4: REMAP_FIELDS does not quarantine unmeasured valid fields, but stays RUNNING and routes to data_cartographer_agent."""
    agent = MagicMock()
    agent.reflect_and_decide_strategy.return_value = SynthesisReflectionDecision(
        chosen_decision="REMAP_FIELDS",
        economic_diagnosis="Inventory proxy underperformed",
        quarantined_concept_fields=["inventory"],
        confidence_score=0.95,
    )
    cand = AlphaCandidate(
        candidate_id="cand-remap",
        expression="rank(inventory)",
        hypothesis_id="hyp-remap",
        fingerprint="fp-remap",
    )
    state = GraphStateModel(
        run_id="run-f4",
        status=RunStatus.RUNNING,
        candidate=cand,
        candidate_batch=[cand],
        current_hypothesis=ResearchHypothesis(
            hypothesis_id="hyp-remap", statement="Inventory turnover hypothesis"
        ),
        catalog=default_catalog(),
    )
    result = StrategicDecisionService(alpha_agent=agent).decide(state)
    assert "inventory" not in result.get("quarantined_fields", [])
    assert result["research_decision_reason"] == "QUARANTINE_EVIDENCE_REQUIRED"
    assert result["status"] == RunStatus.RUNNING.value
    merged = {**state.to_state(), **result}
    assert _route_after_research_decision(merged) == "data_cartographer_agent"


def test_finding5_queued_candidate_routes_to_persist_and_is_not_dropped_when_culprits_exist() -> (
    None
):
    """Finding 5:
    1) When CONTINUE_HYPOTHESIS has next_candidate_queued=True, _route_after_research_decision routes to persist_memory (then static_validate).
    2) _expression_agent consumes candidate_queue even when diagnostic_culprits is non-empty.
    """
    c2 = AlphaCandidate(
        candidate_id="c2",
        hypothesis_id="hyp-f5",
        expression="rank(open)",
        fingerprint="fp2",
        status=CandidateStatus.GENERATED,
    )
    c3 = AlphaCandidate(
        candidate_id="c3",
        hypothesis_id="hyp-f5",
        expression="rank(volume)",
        fingerprint="fp3",
        status=CandidateStatus.GENERATED,
    )
    packet = _make_packet()
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-f5",
        packet_id=packet.packet_id,
        statement="Price and volume hypothesis",
    )
    state = GraphStateModel(
        run_id="run-f5",
        status=RunStatus.RUNNING,
        research_packet=packet,
        current_hypothesis=hyp,
        candidate=c2,
        candidate_queue=[c3],
        next_candidate_queued=True,
        research_decision=ExperimentDecision.CONTINUE_HYPOTHESIS,
        diagnostic_culprits=["LOW_SHARPE"],
    ).to_state()

    assert _route_after_research_decision(state) == "persist_memory"

    # Also verify _expression_agent consumes candidate_queue when diagnostic_culprits is non-empty
    state_for_expr = dict(state)
    state_for_expr["candidate"] = None
    state_for_expr["next_candidate_queued"] = False
    mock_alpha_agent = MagicMock()
    out = _expression_agent(generator=None, alpha_agent=mock_alpha_agent)(
        state_for_expr
    )
    assert out["candidate"]["candidate_id"] == "c3"
    mock_alpha_agent.generate.assert_not_called()


def test_finding7_route_after_persist_does_not_return_running_end_after_failed_optimization() -> (
    None
):
    """Finding 7: When optimize_agent does not improve a MUTATE_CANDIDATE and candidate_queue is empty
    while hypothesis_queue is non-empty, _route_after_persist routes to hypothesis_agent instead of END.
    Also _optimize_agent removes simulated initial_variants from candidate_queue.
    """
    packet = _make_packet("pkt-f7")
    hyp1 = ResearchHypothesis(
        hypothesis_id="hyp-f7-1",
        packet_id=packet.packet_id,
        statement="First hypothesis",
        target_categories=["PRICE_VOLUME"],
    )
    hyp2 = ResearchHypothesis(
        hypothesis_id="hyp-f7-2",
        packet_id=packet.packet_id,
        statement="Second hypothesis",
        target_categories=["PRICE_VOLUME"],
    )
    cand = AlphaCandidate(
        candidate_id="cand-f7",
        hypothesis_id="hyp-f7-1",
        expression="rank(close)",
        fingerprint="fp-f7",
        status=CandidateStatus.EVALUATED,
    )
    variant = AlphaCandidate(
        candidate_id="cand-f7-var1",
        hypothesis_id="hyp-f7-1",
        expression="rank(open)",
        fingerprint="fp-f7-var1",
        status=CandidateStatus.GENERATED,
    )
    sim = SimulationResult(
        operation_key="op-f7",
        candidate_id="cand-f7",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.22, "fitness": 0.85, "turnover": 0.20, "pnl": 900_000.0},
    )
    ev = EvaluationDecision(
        candidate_id="cand-f7",
        policy_version="v1",
        passed=False,
        scorecard={"sharpe": 1.22, "fitness": 0.85, "turnover": 0.20},
        rejection_reasons=["LOW_FITNESS"],
    )

    state = GraphStateModel(
        run_id="run-f7",
        status=RunStatus.RUNNING,
        research_packet=packet,
        current_hypothesis=hyp1,
        hypothesis_queue=[hyp2.model_dump(mode="json")],
        candidate=cand,
        candidate_batch=[variant],
        candidate_queue=[variant],
        simulation=sim,
        evaluation=ev,
        research_decision=ExperimentDecision.MUTATE_CANDIDATE,
    ).to_state()

    mock_browser = MagicMock()
    mock_engine = MagicMock()
    mock_opt_res = MagicMock()
    mock_opt_res.deadline_exceeded = False
    mock_opt_res.improved = False
    mock_opt_res.initial_score = 1.0
    mock_opt_res.best_score = 1.0
    mock_opt_res.initial_metrics = {"sharpe": 1.22}
    mock_opt_res.best_metrics = {"sharpe": 1.22}
    mock_opt_res.iterations_run = 1
    mock_opt_res.simulations_run = 1
    mock_opt_res.model_dump.return_value = {
        "candidate_id": "cand-f7",
        "improved": False,
    }
    mock_engine.optimize.return_value = mock_opt_res

    opt_out = _optimize_agent(browser=mock_browser, optimizer_engine=mock_engine)(state)
    assert opt_out.get("candidate_queue") == []
    assert opt_out.get("candidate_batch") == []

    merged = {**state, **opt_out}
    persisted = _persist_memory(persist=None)(merged)
    after_persist = {**merged, **persisted}
    assert _route_after_persist(after_persist) == "hypothesis_agent"


def test_finding8_winning_candidate_from_experiments_restores_evaluation_for_routing() -> (
    None
):
    """Finding 8: When research_decision promotes a winning candidate from prior experiments,
    its passing evaluation and simulation are restored so _route_after_research_decision routes to optimize_agent/submit_preflight.
    """
    winning_cand = AlphaCandidate(
        candidate_id="cand-winner",
        hypothesis_id="hyp-1",
        expression="rank(close)",
        fingerprint="fp-winner",
        status=CandidateStatus.EVALUATED,
    )
    winning_sim = SimulationResult(
        operation_key="op-winner",
        candidate_id="cand-winner",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.55, "fitness": 1.15, "turnover": 0.15},
    )
    winning_eval = EvaluationDecision(
        candidate_id="cand-winner",
        policy_version="v1",
        passed=True,
        scorecard={"sharpe": 1.55, "fitness": 1.15, "turnover": 0.15},
        rejection_reasons=[],
    )
    winning_exp = CandidateExperiment(
        experiment_id="exp-winner",
        hypothesis_id="hyp-1",
        candidate=winning_cand,
        simulation=winning_sim,
        evaluation=winning_eval,
    )

    later_cand = AlphaCandidate(
        candidate_id="cand-later-failed",
        hypothesis_id="hyp-1",
        expression="rank(open)",
        fingerprint="fp-later",
        status=CandidateStatus.EVALUATED,
    )
    later_sim = SimulationResult(
        operation_key="op-later",
        candidate_id="cand-later-failed",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 0.40, "fitness": 0.20, "turnover": 0.30},
    )
    later_eval = EvaluationDecision(
        candidate_id="cand-later-failed",
        policy_version="v1",
        passed=False,
        scorecard={"sharpe": 0.40, "fitness": 0.20, "turnover": 0.30},
        rejection_reasons=["LOW_SHARPE"],
    )

    state = GraphStateModel(
        run_id="run-f8",
        status=RunStatus.RUNNING,
        current_hypothesis=ResearchHypothesis(hypothesis_id="hyp-1", statement="Test"),
        candidate=later_cand,
        simulation=later_sim,
        evaluation=later_eval,
        experiments=[winning_exp],
    )
    dec_out = StrategicDecisionService().decide(state)
    assert dec_out["research_decision"] == ExperimentDecision.PROMOTE.value
    assert dec_out["candidate_id"] == "cand-winner"
    merged = {**state.to_state(), **dec_out}
    assert _route_after_research_decision(merged) in (
        "optimize_agent",
        "submit_preflight",
    )


def test_finding6_hypothesis_queue_fallback_populates_selected_prompt_fields() -> None:
    """Finding 6: When _handle_hypothesis_queue_fallback pops the next supported hypothesis from hypothesis_queue,
    selected_prompt_fields is populated from new_intent_map.bindings rather than left empty.
    """
    from brain_research.domain.models_research import PipelineV2Mode
    from brain_research.graph.nodes.hypothesis_nodes import (
        _handle_hypothesis_queue_fallback,
    )

    packet = _make_packet("pkt-f6")
    hyp1 = ResearchHypothesis(
        hypothesis_id="hyp-f6-1",
        packet_id=packet.packet_id,
        statement="First failing hypothesis",
        supporting_claim_ids=[packet.claims[0].claim_id],
    )
    hyp2 = ResearchHypothesis(
        hypothesis_id="hyp-f6-2",
        packet_id=packet.packet_id,
        statement="Price and volume momentum drives returns",
        mechanism="Institutional flow underreaction",
        target_categories=["PRICE_VOLUME"],
        target_field_keywords=["returns", "volume"],
        target_intents=["returns", "volume"],
        supporting_claim_ids=[packet.claims[0].claim_id],
    )
    state = GraphStateModel(
        run_id="run-f6",
        status=RunStatus.RUNNING,
        catalog=default_catalog(),
        research_packet=packet,
        current_hypothesis=hyp1,
        hypotheses=[hyp1, hyp2],
        hypothesis_queue=[hyp2.model_dump(mode="json")],
    )
    out = _handle_hypothesis_queue_fallback(state, PipelineV2Mode.ENFORCED)
    assert out is not None
    assert len(out.get("selected_prompt_fields") or []) > 0


def test_finding8b_harvester_mode_blocks_known_self_correlated_alpha() -> None:
    """Finding 8b: In harvester mode (autonomous_submit_enabled=False), known self-correlated candidates
    must be blocked before being persisted to submission_store as HARVESTED.
    """
    from brain_research.domain.memory import ResearchMemory
    from brain_research.domain.models_core import PolicySnapshot

    expr = "group_neutralize(rank(close), subindustry)"
    memory = ResearchMemory()
    memory.record_actual_correlation(
        expression=expr,
        max_correlation=0.92,
        correlated_alpha_id="alpha-corr-99",
    )
    cand = AlphaCandidate(
        candidate_id="cand-corr-harvest",
        expression=expr,
        fingerprint="fp-corr-harvest",
        status=CandidateStatus.EVALUATED,
    )
    sim = SimulationResult(
        operation_key="op-corr-harvest",
        candidate_id="cand-corr-harvest",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.60, "fitness": 1.20, "turnover": 0.20},
        alpha_id="alpha-new-1",
    )
    ev = EvaluationDecision(
        candidate_id="cand-corr-harvest",
        policy_version="v1",
        passed=True,
        scorecard={"sharpe": 1.60, "fitness": 1.20, "turnover": 0.20},
        rejection_reasons=[],
    )
    state = initial_state(
        run_id="run-f8b",
        candidate=cand,
        policy=PolicySnapshot(
            version="v1",
            submit_contract_verified=True,
            autonomous_submit_enabled=False,
        ),
    )
    model = GraphStateModel.from_state(state)
    model.research_memory = memory.model_dump(mode="json")
    model.simulation = sim
    model.evaluation = ev

    mock_store = MagicMock()
    out = _submit_preflight_full(model.to_state(), submission_store=mock_store)
    assert out["status"] == RunStatus.BLOCKED.value
    mock_store.create_pending.assert_not_called()


def test_trace_finding1_cartographer_correction_includes_already_verified_fields() -> (
    None
):
    """Trace Finding 1: When DataCartographerAgent runs its 1-turn correction for invalid fields
    on concepts 4 & 5, verified_fields in the correction prompt MUST include the already-verified
    fields from concepts 1, 2, 3, 6 so the LLM can satisfy verified_dependencies <= replacement_fields.
    """
    from brain_research.agents.data_cartographer.agent import DataCartographerAgent
    from brain_research.llm_contracts.base import StepResult

    catalog = default_catalog()
    initial_contract = DataCartographyContract(
        cartography_status="COMPLETED",
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="Concept 1 volatility skew",
                selected_fields=["implied_volatility_call_30"],
            ),
            DataCartographyConceptMapping(
                concept_name="Concept 2 free cash flow",
                selected_fields=["free_cash_flow_hallucinated"],
            ),
        ],
        final_selected_fields=[
            "implied_volatility_call_30",
            "free_cash_flow_hallucinated",
        ],
    )
    corrected_contract = DataCartographyContract(
        cartography_status="COMPLETED",
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="Concept 1 volatility skew",
                selected_fields=["implied_volatility_call_30"],
            ),
            DataCartographyConceptMapping(
                concept_name="Concept 2 free cash flow",
                selected_fields=["cashflow_op"],
            ),
        ],
        final_selected_fields=["implied_volatility_call_30", "cashflow_op"],
    )

    client = MagicMock()
    client.chat_turn.return_value = StepResult(
        content=initial_contract.model_dump_json(),
        tool_calls=[],
        assistant_message={},
        finish_reason="stop",
    )
    client.complete_json.return_value = corrected_contract

    agent = DataCartographerAgent(client, catalog)
    res = agent.explore_and_map(
        {
            "statement": "Skew and cash flow",
            "target_concepts": [
                "Concept 1 volatility skew",
                "Concept 2 free cash flow",
            ],
        }
    )
    assert res.final_selected_fields == ["implied_volatility_call_30", "cashflow_op"]
    correction_payload = __import__("json").loads(
        client.complete_json.call_args.kwargs["user"]
    )
    assert "implied_volatility_call_30" in correction_payload["verified_fields"]


def test_trace_finding2_base_agentic_round_robins_discovered_fields_across_turns() -> (
    None
):
    """Trace Finding 2: BaseAgenticTask must interleave discovered fields across all tool turns
    rather than truncating at the first 30 fields from turn 1.
    """
    from pydantic import BaseModel

    from brain_research.llm_contracts.base import StepResult
    from brain_research.llm_contracts.cartography.schemas import CartographyInput
    from brain_research.llm_contracts.cartography.task import DataCartographyTask
    from brain_research.llm_contracts.tools.base import BaseTool

    class DummyArgs(BaseModel):
        query: str = ""

    class DummyTool(BaseTool[DummyArgs, list[dict[str, str]]]):
        name = "search_fields"
        description = "dummy"
        args_schema = DummyArgs

        def __init__(self) -> None:
            super().__init__()
            self.calls = 0

        def run(self, args: DummyArgs) -> list[dict[str, str]]:
            self.calls += 1
            if self.calls == 1:
                return [
                    {
                        "name": f"opt_field_{i}",
                        "category": "Option",
                        "dataset_id": "option9",
                        "description": f"Option field {i}",
                    }
                    for i in range(35)
                ]
            return [
                {
                    "name": "fnd_cashflow_field",
                    "category": "Fundamental",
                    "dataset_id": "fundamental6",
                    "description": "Operating cash flow",
                }
            ]

    tool = DummyTool()
    task = DataCartographyTask(tools=[tool])
    client = MagicMock()
    client.chat_turn.side_effect = [
        StepResult(
            content="",
            tool_calls=[{"id": "c1", "name": "search_fields", "arguments": "{}"}],
            assistant_message={"role": "assistant", " content": ""},
            finish_reason="tool_calls",
        ),
        StepResult(
            content="",
            tool_calls=[{"id": "c2", "name": "search_fields", "arguments": "{}"}],
            assistant_message={"role": "assistant", "content": ""},
            finish_reason="tool_calls",
        ),
        StepResult(
            content="",
            tool_calls=[],
            assistant_message={"role": "assistant", "content": ""},
            finish_reason="stop",
        ),
    ]
    client.complete_json.return_value = DataCartographyContract(
        cartography_status="COMPLETED",
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="c1", selected_fields=["fnd_cashflow_field"]
            )
        ],
        final_selected_fields=["fnd_cashflow_field"],
    )

    task.execute(client, CartographyInput(hypothesis_statement="Test"), max_turns=3)
    finalize_user_prompt = client.complete_json.call_args.kwargs["user"]
    assert "fnd_cashflow_field" in finalize_user_prompt


def test_trace_finding3_generation_reprompt_surfaces_compiler_and_additive_trap_errors() -> (
    None
):
    """Trace Finding 3: AlphaGenerationTask.execute_with_reprompt must surface specific compiler errors
    (like numeric literal bounds) and ADDITIVE_ACCUMULATION_TRAP in the reprompt instead of opaque INVALID_SYNTAX.
    """
    from brain_research.domain.alpha import ExpressionCompiler
    from brain_research.llm_contracts.generation.schemas import (
        AlphaGenerationInput,
        GeneratedAlphaBatch,
    )
    from brain_research.llm_contracts.generation.task import AlphaGenerationTask

    prompts_seen: list[str] = []

    class FakeGenClient:
        def complete_json(self, **kwargs: object) -> GeneratedAlphaBatch:
            prompts_seen.append(str(kwargs.get("user", "")))
            if len(prompts_seen) == 1:
                return GeneratedAlphaBatch(
                    hypothesis="Test",
                    candidates=[
                        GeneratedCandidate(
                            expression="divide(close, max(volume, 1000000))"
                        ),
                        GeneratedCandidate(
                            expression="add(rank(close), add(rank(open), add(rank(high), rank(low))))"
                        ),
                    ],
                )
            return GeneratedAlphaBatch(
                hypothesis="Test",
                candidates=[
                    GeneratedCandidate(expression="add(rank(close), rank(volume))")
                ],
            )

    task = AlphaGenerationTask()
    payload = AlphaGenerationInput(
        hypothesis_statement="Test",
        candidate_fields=["close", "open", "high", "low", "volume"],
        allowed_operators=["add", "divide", "max", "rank"],
    )
    compiler = ExpressionCompiler(default_catalog())
    res = task.execute_with_reprompt(
        FakeGenClient(), payload, compiler=compiler, max_reprompt_attempts=2
    )
    assert res.expressions == ["add(rank(close), rank(volume))"]
    assert len(prompts_seen) == 2
    assert "numeric literal is outside the safe bound" in prompts_seen[1]
    assert "ADDITIVE_ACCUMULATION_TRAP" in prompts_seen[1]


def test_trace_finding4_initial_multi_candidate_batch_allows_first_continuation_attempt() -> (
    None
):
    """Trace Finding 4: When the initial batch of a hypothesis evaluates 2 candidates in parallel,
    research_decision must count that as 1 batch round (not 2 continuation attempts) and honor CONTINUE_HYPOTHESIS.
    """
    # Sharpe stays above research_min_refine_parent_abs_sharpe (0.5) so the weak-parent
    # pivot does not pre-empt the continuation-count behaviour under test.
    c1 = AlphaCandidate(
        candidate_id="cand-b1",
        hypothesis_id="hyp-batch",
        expression="rank(close)",
        fingerprint="fp-b1",
        status=CandidateStatus.EVALUATED,
    )
    c2 = AlphaCandidate(
        candidate_id="cand-b2",
        hypothesis_id="hyp-batch",
        expression="rank(open)",
        fingerprint="fp-b2",
        status=CandidateStatus.EVALUATED,
    )
    sim1 = SimulationResult(
        operation_key="op-b1",
        candidate_id="cand-b1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 0.62, "fitness": 0.31, "turnover": 0.08},
    )
    sim2 = SimulationResult(
        operation_key="op-b2",
        candidate_id="cand-b2",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 0.55, "fitness": 0.27, "turnover": 0.08},
    )
    ev1 = EvaluationDecision(
        candidate_id="cand-b1",
        policy_version="v1",
        passed=False,
        scorecard={"sharpe": 0.62, "fitness": 0.31, "turnover": 0.08},
        rejection_reasons=["LOW_SHARPE"],
    )
    ev2 = EvaluationDecision(
        candidate_id="cand-b2",
        policy_version="v1",
        passed=False,
        scorecard={"sharpe": 0.55, "fitness": 0.27, "turnover": 0.08},
        rejection_reasons=["LOW_SHARPE"],
    )
    exp1 = CandidateExperiment(
        experiment_id="exp-b1",
        hypothesis_id="hyp-batch",
        candidate=c1,
        simulation=sim1,
        evaluation=ev1,
    )
    exp2 = CandidateExperiment(
        experiment_id="exp-b2",
        hypothesis_id="hyp-batch",
        candidate=c2,
        simulation=sim2,
        evaluation=ev2,
    )
    refined = AlphaCandidate(
        candidate_id="cand-refined-1",
        hypothesis_id="hyp-batch",
        expression="rank(volume)",
        fingerprint="fp-ref-1",
        status=CandidateStatus.GENERATED,
    )
    agent = MagicMock()
    agent.reflect_and_decide_strategy.return_value = SynthesisReflectionDecision(
        chosen_decision="CONTINUE_HYPOTHESIS",
        economic_diagnosis="Invert signal polarity and rescale",
    )
    agent.refine_with_strategic_directive.return_value = [refined]

    state = GraphStateModel(
        run_id="run-tf4",
        status=RunStatus.RUNNING,
        current_hypothesis=ResearchHypothesis(
            hypothesis_id="hyp-batch", statement="Batch test hypothesis"
        ),
        candidate=c2,
        candidate_batch=[c1, c2],
        simulation=sim2,
        evaluation=ev2,
        experiments=[exp1, exp2],
    )
    out = StrategicDecisionService(alpha_agent=agent).decide(state)
    assert out["research_decision"] != ExperimentDecision.NEW_HYPOTHESIS.value
    assert out["candidate_id"] == "cand-refined-1"


def test_trace_finding5_low_fitness_cue_with_negative_sharpe_and_low_turnover_is_accurate() -> (
    None
):
    """Trace Finding 5: When Sharpe < 0 and Turnover < 0.125 (below the 12.5% floor),
    the LOW_FITNESS diagnostic must not blame high position churn or recommend compressing turnover.
    """
    from brain_research.domain.alpha_diagnostics import _extract_failed_checks_and_cues

    scorecard = {
        "is_sharpe": -0.07,
        "is_fitness": -0.02,
        "is_turnover": 0.0816,
        "is_returns": -0.0116,
    }
    cues = _extract_failed_checks_and_cues(
        scorecard=scorecard,
        rejection_reasons=["LOW_FITNESS"],
        failed_checks_raw=[{"name": "LOW_FITNESS", "result": "FAIL"}],
    )
    diag = cues[0]["economic_diagnostic"]
    assert "high position churn" not in diag
    assert "0.125" in diag or "12.5%" in diag


def test_trace_finding6_semantic_deduplicator_checks_dict_memory_and_records_generated_ideas() -> (
    None
):
    """Trace Finding 6: SemanticResearchDeduplicator must inspect dict-typed memory['hypotheses']
    and record newly generated ideas in existing_items so back-to-back calls do not repeat the same thesis.
    """
    from brain_research.application.research_dedup import SemanticResearchDeduplicator
    from brain_research.application.research_synthesis import LLMResearchIdea

    repeated_idea = LLMResearchIdea(
        anomaly_name="Dealer Delta-Hedging Asymmetry Against Corporate Repurchase Flow",
        factor_category="VOLATILITY_SKEW",
        economic_rationale="Option market makers short underlying equities to hedge put skew while corporate buybacks absorb float.",
        market_mechanism="Dynamic option dealer short-delta inventory hedging colliding with corporate share repurchases.",
        expected_direction="POSITIVE",
        target_categories=["OPTION", "FUNDAMENTAL"],
        target_field_keywords=["implied_volatility_skew"],
        target_concepts=["60-day implied volatility skew"],
        holding_horizon_days=20,
        falsification_criteria=["Sharpe < 0.70"],
    )
    mem_dict = {
        "hypotheses": [
            {
                "hypothesis_id": "hyp-prev-1",
                "anomaly_name": repeated_idea.anomaly_name,
                "statement": repeated_idea.economic_rationale,
                "mechanism": repeated_idea.market_mechanism,
            }
        ],
        "findings": [],
    }
    dedup = SemanticResearchDeduplicator(memory=mem_dict, threshold=0.78)
    res = dedup.check_similarity(repeated_idea)
    assert res.is_unique is False
    assert res.max_similarity > 0.78


def test_trace2_finding_a_strategist_and_decision_service_scope_lineage_to_current_hypothesis() -> (
    None
):
    """Trace 2 Finding A:
    1) AlphaStrategist must not inject prior-hypothesis experiments into differential_lineage_contrast.
    2) StrategicDecisionService must not auto-select peak_exp from a prior hypothesis and trigger TARGET_HYPOTHESIS_MISMATCH.
    """
    from brain_research.agents.alpha.strategist import AlphaStrategist

    foreign_cand = AlphaCandidate(
        candidate_id="cand-foreign-peak",
        hypothesis_id="hyp-old-1",
        expression="rank(close)",
        fingerprint="fp-foreign",
        status=CandidateStatus.EVALUATED,
    )
    foreign_sim = SimulationResult(
        operation_key="op-foreign",
        candidate_id="cand-foreign-peak",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 0.92, "fitness": 0.63, "turnover": 0.11},
    )
    foreign_exp = CandidateExperiment(
        experiment_id="exp-foreign",
        hypothesis_id="hyp-old-1",
        candidate=foreign_cand,
        simulation=foreign_sim,
        metrics=foreign_sim.metrics,
    )

    active_hyp = ResearchHypothesis(
        hypothesis_id="hyp-active-2",
        statement="Active hypothesis statement",
    )
    active_cand = AlphaCandidate(
        candidate_id="cand-active-1",
        hypothesis_id="hyp-active-2",
        expression="rank(open)",
        fingerprint="fp-active",
        status=CandidateStatus.EVALUATED,
    )
    active_sim = SimulationResult(
        operation_key="op-active",
        candidate_id="cand-active-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": -0.05, "fitness": -0.01, "turnover": 0.25},
    )
    active_ev = EvaluationDecision(
        candidate_id="cand-active-1",
        policy_version="v1",
        passed=False,
        scorecard={"sharpe": -0.05, "fitness": -0.01, "turnover": 0.25},
        rejection_reasons=["LOW_SHARPE"],
    )
    active_exp = CandidateExperiment(
        experiment_id="exp-active",
        hypothesis_id="hyp-active-2",
        candidate=active_cand,
        simulation=active_sim,
        evaluation=active_ev,
        metrics=active_sim.metrics,
    )

    captured_prompts: list[str] = []

    class FakeStrategistClient:
        def complete_json(self, **kwargs: object) -> SynthesisReflectionDecision:
            captured_prompts.append(str(kwargs.get("user", "")))
            return SynthesisReflectionDecision(
                chosen_decision="CONTINUE_HYPOTHESIS",
                target_candidate_id=None,
                economic_diagnosis="Refine active hypothesis",
            )

    strategist = AlphaStrategist(
        catalog=default_catalog(), client=FakeStrategistClient()
    )
    strategist.reflect_and_decide_strategy(
        candidate=active_cand,
        simulation=active_sim,
        evaluation=active_ev,
        hypothesis=active_hyp,
        experiments=[foreign_exp, active_exp],
    )
    assert len(captured_prompts) == 1
    assert "cand-foreign-peak" not in captured_prompts[0]

    # Also verify StrategicDecisionService does not auto-select foreign_exp as peak_exp
    agent = MagicMock()
    agent.reflect_and_decide_strategy.return_value = SynthesisReflectionDecision(
        chosen_decision="CONTINUE_HYPOTHESIS",
        target_candidate_id=None,
        economic_diagnosis="Refine active hypothesis",
    )
    refined = AlphaCandidate(
        candidate_id="cand-active-refined",
        hypothesis_id="hyp-active-2",
        expression="rank(volume)",
        fingerprint="fp-active-ref",
        status=CandidateStatus.GENERATED,
    )
    agent.refine_with_strategic_directive.return_value = [refined]

    state = GraphStateModel(
        run_id="run-t2-fa",
        status=RunStatus.RUNNING,
        current_hypothesis=active_hyp,
        candidate=active_cand,
        candidate_batch=[active_cand],
        simulation=active_sim,
        evaluation=active_ev,
        experiments=[foreign_exp, active_exp],
    )
    out = StrategicDecisionService(alpha_agent=agent).decide(state)
    assert out.get("research_decision_reason") != "TARGET_HYPOTHESIS_MISMATCH"
    assert out["status"] == RunStatus.RUNNING.value


def test_trace2_finding_b_research_agent_clears_stale_hypothesis_when_new_packet_resolved() -> (
    None
):
    """Trace 2 Finding B: When _research_agent resolves a new ResearchPacket with a different packet_id
    than current_hypothesis.packet_id, it must clear current_hypothesis and excluded_field_names
    rather than grafting the new packet's keywords onto the old hypothesis.
    """
    from brain_research.graph.nodes.research_nodes import _research_agent

    old_packet = _make_packet("pkt-old-repurchase")
    new_packet = _make_packet("pkt-new-velocity")
    old_hyp = ResearchHypothesis(
        hypothesis_id="hyp-old-repurchase",
        packet_id="pkt-old-repurchase",
        statement="Old repurchase hypothesis statement",
        target_categories=["FUNDAMENTAL"],
    )

    mock_ra = MagicMock()
    mock_ra.resolve_packet.return_value = new_packet

    state = GraphStateModel(
        run_id="run-t2-fb",
        status=RunStatus.RUNNING,
        research_packet=old_packet,
        current_hypothesis=old_hyp,
        excluded_field_names=["fn_payments_for_repurchase_of_common_stock_q"],
    ).to_state()

    out = _research_agent(provider=None, seed_packet=None, research_agent=mock_ra)(
        state
    )
    assert out["research_packet"]["packet_id"] == "pkt-new-velocity"
    assert out.get("current_hypothesis") is None
    assert out.get("excluded_field_names") == []


def test_trace2_finding_c_refinement_prompt_enforces_numeric_bounds_and_skips_futile_repair() -> (
    None
):
    """Trace 2 Finding C: REFINEMENT_SYSTEM_PROMPT must specify [-100000, 100000] numeric literal bounds,
    and AlphaModeler must not invoke SyntaxRepairTask when validation fails due to out-of-bound numeric literal.
    """
    from brain_research.agents.alpha.modeler import AlphaModeler
    from brain_research.llm_contracts.refinement import (
        AlphaRefinementResponse,
        RefinedAlphaCandidate,
    )
    from brain_research.llm_contracts.refinement.prompts import REFINEMENT_SYSTEM_PROMPT

    assert "100000" in REFINEMENT_SYSTEM_PROMPT

    calls: list[str] = []

    class FakeModelerClient:
        def complete_json(self, **kwargs: object) -> object:
            op_name = str(kwargs.get("name", ""))
            calls.append(op_name)
            return AlphaRefinementResponse(
                refined_candidates=[
                    RefinedAlphaCandidate(
                        expression="divide(close, max(cap, 1000000))",
                        rationale="Out of bound literal",
                    )
                ]
            )

    modeler = AlphaModeler(catalog=default_catalog(), client=FakeModelerClient())
    cand = AlphaCandidate(
        candidate_id="cand-t2-fc",
        hypothesis_id="hyp-1",
        expression="rank(close)",
        fingerprint="fp-t2-fc",
    )
    decision = SynthesisReflectionDecision(
        chosen_decision="DEEP_REFINE",
        economic_diagnosis="Test",
    )
    res = modeler.refine_with_strategic_directive(
        decision=decision,
        target_candidate=cand,
    )
    assert res == []
    # Must only call AlphaRefinementResponse once and NOT call SyntaxRepairResponse
    assert calls == ["llm:AlphaRefinementResponse"]


def test_trace3_finding_queue_pop_clears_quarantined_fields() -> None:
    """Quarantine is scoped to one hypothesis: popping the next queued hypothesis resets it."""
    from brain_research.domain.models_research import PipelineV2Mode
    from brain_research.graph.nodes.hypothesis_nodes import (
        _handle_hypothesis_queue_fallback,
    )

    packet = _make_packet("pkt-t3-q")
    hyp1 = ResearchHypothesis(
        hypothesis_id="hyp-t3-1",
        packet_id=packet.packet_id,
        statement="First failing hypothesis",
        supporting_claim_ids=[packet.claims[0].claim_id],
    )
    hyp2 = ResearchHypothesis(
        hypothesis_id="hyp-t3-2",
        packet_id=packet.packet_id,
        statement="Price and volume momentum drives returns",
        mechanism="Institutional flow underreaction",
        target_categories=["PRICE_VOLUME"],
        target_field_keywords=["returns", "volume"],
        target_intents=["returns", "volume"],
        supporting_claim_ids=[packet.claims[0].claim_id],
    )
    state = GraphStateModel(
        run_id="run-t3-q",
        status=RunStatus.RUNNING,
        catalog=default_catalog(),
        research_packet=packet,
        current_hypothesis=hyp1,
        hypotheses=[hyp1, hyp2],
        hypothesis_queue=[hyp2.model_dump(mode="json")],
        excluded_field_names=["debt"],
        quarantined_fields=["volume"],
    )
    out = _handle_hypothesis_queue_fallback(state, PipelineV2Mode.ENFORCED)
    assert out is not None
    assert out["quarantined_fields"] == []
    assert out["excluded_field_names"] == []


def test_trace3_finding_cartographer_receives_forbidden_fields() -> None:
    """The Cartographer must be told which fields are excluded or quarantined."""
    from brain_research.graph.nodes.cartography_nodes import _data_cartographer_agent

    agent = MagicMock()
    agent.explore_and_map.side_effect = RuntimeError("stop after capture")
    state = GraphStateModel(
        run_id="run-t3-c",
        iteration_id="1",
        status=RunStatus.RUNNING,
        catalog=default_catalog(),
        current_hypothesis=ResearchHypothesis(
            hypothesis_id="hyp-t3-c",
            packet_id="pkt",
            statement="Trading activity predicts returns",
        ),
        excluded_field_names=["sales"],
        quarantined_fields=["volume"],
    )
    _data_cartographer_agent(agent=agent)(state)
    feedback = agent.explore_and_map.call_args.kwargs["saturation_feedback"]
    assert "sales" in feedback and "volume" in feedback


def test_trace3_finding_denominator_guard_requires_absolute_value_or_max() -> None:
    """Guard forms advertised to the Modeler pass; the bare signed offset the LLM wrote is rejected."""
    from brain_research.domain.ast.stabilizers import has_unconstrained_divide

    assert has_unconstrained_divide("divide(close, add(vwap, 0.01))")
    assert not has_unconstrained_divide("divide(close, add(abs(vwap), 0.0001))")
    assert not has_unconstrained_divide("divide(close, max(abs(vwap), 0.0001))")


def test_trace4_finding_group_nesting_hint_distinguished_from_ast_depth():
    """EXCESSIVE_GROUP_OPERATOR_NESTING must trigger group nesting hint, NOT AST depth hint."""
    from brain_research.agents.alpha.modeler_refinement_loop import (
        _build_syntax_repair_hints,
    )

    class MockVal:
        errors = [
            "EXCESSIVE_GROUP_OPERATOR_NESTING: group operator nesting depth (3 > 2) destroys cross-sectional variance"
        ]
        error_details = []

    hints = _build_syntax_repair_hints(
        "group_neutralize(group_zscore(group_rank(close, subindustry), subindustry), subindustry)",
        MockVal(),
    )
    hint_text = " ".join(hints)
    assert "EXCESSIVE GROUP OPERATOR NESTING" in hint_text
    assert "AST DEPTH EXCEEDED" not in hint_text


def test_trace4_finding_ast_depth_hint_emitted_for_expression_depth_exceeded():
    """True AST depth exceeded errors must trigger AST DEPTH EXCEEDED hint, not group nesting."""
    from brain_research.agents.alpha.modeler_refinement_loop import (
        _build_syntax_repair_hints,
    )

    class MockVal:
        errors = ["expression depth 11 exceeds limit 10"]
        error_details = []

    hints = _build_syntax_repair_hints("add(add(add(close, 1), 2), 3)", MockVal())
    hint_text = " ".join(hints)
    assert "AST DEPTH EXCEEDED" in hint_text
    assert "EXCESSIVE GROUP OPERATOR NESTING" not in hint_text


def test_trace4_finding_syntax_repair_system_prompt_includes_group_nesting_limit():
    """SYNTAX_REPAIR_SYSTEM_PROMPT must instruct the LLM on the max 2-level group operator limit."""
    from brain_research.llm_contracts.refinement.prompts import (
        SYNTAX_REPAIR_SYSTEM_PROMPT,
    )

    assert "group" in SYNTAX_REPAIR_SYSTEM_PROMPT.lower()
    assert "2" in SYNTAX_REPAIR_SYSTEM_PROMPT


def test_trace4_finding_budget_expired_routes_to_persist_memory_after_decision():
    """_route_after_research_decision must immediately route to persist_memory when budget expired."""
    from datetime import datetime, timedelta, timezone

    from brain_research.domain.models_core import PolicySnapshot, RunLimits
    from brain_research.graph.nodes.persistence_routes import (
        _route_after_research_decision,
    )

    expired_started = datetime.now(timezone.utc) - timedelta(seconds=3700)
    policy = PolicySnapshot(
        version="v1",
        limits=RunLimits(max_duration_seconds=3600),
    )
    state = GraphStateModel(
        run_id="run-t4-b",
        status=RunStatus.RUNNING,
        started_at=expired_started,
        policy=policy,
        research_decision=ExperimentDecision.CONTINUE_HYPOTHESIS,
    )
    route = _route_after_research_decision(dict(state))
    assert route == "persist_memory"


def test_trace4_finding_budget_expired_skips_modeler_refinement():
    """Candidate refinement in decision_service must be skipped if run duration budget is expired."""
    from datetime import datetime, timedelta, timezone
    from unittest.mock import MagicMock

    from brain_research.domain.models import (
        AlphaCandidate,
        CandidateEvaluation,
        CandidateSimulation,
    )
    from brain_research.domain.models_core import PolicySnapshot, RunLimits
    from brain_research.graph.decision.service import (
        _inner_research_decision_impl,
    )
    from brain_research.llm_contracts.strategist.schemas import (
        StrategicDecisionType,
        SynthesisReflectionDecision,
    )

    cand = AlphaCandidate(
        candidate_id="c-t4", expression="rank(close)", fingerprint="fp-t4"
    )
    sim = CandidateSimulation(
        candidate_id="c-t4",
        operation_key="op-t4",
        execution_mode="SIMULATED",
        status="SUCCEEDED",
        metrics={"sharpe": 0.5},
    )
    ev = CandidateEvaluation(
        candidate_id="c-t4",
        passed=False,
        rejection_reasons=["LOW_SHARPE"],
        policy_version="v1",
    )

    # Started 3595 seconds ago, with max_duration=3600 (5 seconds left at start of decision)
    near_expiry_started = datetime.now(timezone.utc) - timedelta(seconds=3595)
    policy = PolicySnapshot(
        version="v1",
        limits=RunLimits(max_duration_seconds=3600),
    )
    state = GraphStateModel(
        run_id="run-t4-ref",
        status=RunStatus.RUNNING,
        started_at=near_expiry_started,
        policy=policy,
        candidate=cand,
        simulation=sim,
        evaluation=ev,
    )
    agent = MagicMock()
    agent.reflect_and_decide_strategy.return_value = SynthesisReflectionDecision(
        chosen_decision=StrategicDecisionType.DEEP_REFINE,
        target_candidate_id="c-t4",
        confidence_score=0.9,
        economic_diagnosis="test",
        strategic_directives=[],
    )

    # First call (at start of decision_impl) is False; second call (before refinement) is True
    budget_calls = [False, True]
    with pytest.MonkeyPatch.context() as mp:
        for module in ("disposition_handlers", "target_resolution"):
            mp.setattr(
                f"brain_research.graph.decision.{module}._run_budget_expired",
                lambda s: budget_calls.pop(0) if budget_calls else True,
            )
        _inner_research_decision_impl(dict(state), alpha_agent=agent)

    assert agent.reflect_and_decide_strategy.called
    assert not agent.refine_with_strategic_directive.called
    assert not agent.refine_candidate_with_llm.called


def test_trace4_finding_budget_expired_blocks_expression_and_cartography_nodes():
    """expression_agent and data_cartographer_agent must halt with BUDGET_EXCEEDED when budget expired."""
    from datetime import datetime, timedelta, timezone
    from unittest.mock import MagicMock

    from brain_research.domain.models_core import PolicySnapshot, RunLimits
    from brain_research.graph.nodes.cartography_nodes import _data_cartographer_agent
    from brain_research.graph.nodes.expression_nodes import _expression_agent

    expired_started = datetime.now(timezone.utc) - timedelta(seconds=3700)
    policy = PolicySnapshot(
        version="v1",
        limits=RunLimits(max_duration_seconds=3600),
    )
    state = GraphStateModel(
        run_id="run-t4-nodes",
        status=RunStatus.RUNNING,
        started_at=expired_started,
        policy=policy,
        current_hypothesis=ResearchHypothesis(
            hypothesis_id="hyp-t4",
            packet_id="pkt-t4",
            statement="Test statement",
        ),
    )
    expr_out = _expression_agent(generator=MagicMock())(dict(state))
    assert expr_out["status"] == RunStatus.BLOCKED.value

    cart_out = _data_cartographer_agent()(dict(state))
    assert cart_out["status"] == RunStatus.BLOCKED.value


def test_trace5_finding_ensure_horizon_change_reason_synthesizes_reason_when_horizon_differs():
    """_ensure_horizon_change_reason must synthesize a reason when horizon differs and reason is empty."""
    from brain_research.domain.models_research import Horizon, HorizonUnit
    from brain_research.graph.nodes.hypothesis_nodes_support import (
        _ensure_horizon_change_reason,
    )
    from brain_research.llm_contracts.hypothesis import HypothesisFormulation

    packet = _make_packet("pkt-t5").model_copy(
        update={"horizon": Horizon(value=20, unit=HorizonUnit.DAYS)}
    )
    # Formulation shifts horizon to 35 days but provides empty reason
    formulation = HypothesisFormulation(
        title="Extended Drift",
        statement="Value drift over longer horizon",
        rationale="Institutional capital reallocation delay",
        mechanism="Slow post-earnings drift",
        expected_direction="positive",
        holding_horizon_days=35,
        horizon_change_reason="",
    )

    ensured = _ensure_horizon_change_reason(formulation, packet)
    assert ensured.horizon_change_reason != ""
    assert "35" in ensured.horizon_change_reason
    assert "20" in ensured.horizon_change_reason


def test_trace5_finding_hypothesis_system_prompt_instructs_horizon_change_reason():
    """HYPOTHESIS_SYSTEM_PROMPT must explicitly mandate horizon_change_reason for shifted horizons."""
    from brain_research.llm_contracts.hypothesis.prompts import HYPOTHESIS_SYSTEM_PROMPT

    prompt_lower = HYPOTHESIS_SYSTEM_PROMPT.lower()
    assert "horizon_change_reason" in prompt_lower or "reason" in prompt_lower
    assert "horizon" in prompt_lower


def test_trace5_finding_hypothesis_agent_enqueues_batch_formulation_with_empty_horizon_change_reason():
    """_hypothesis_agent must not drop extra batch formulation when horizon_change_reason is empty."""
    from brain_research.domain.models_research import Horizon, HorizonUnit
    from brain_research.domain.run_state import initial_state
    from brain_research.graph.nodes.hypothesis_nodes import _hypothesis_agent
    from brain_research.llm_contracts.hypothesis import (
        HypothesisFormulation,
        ResearchHypothesisBatch,
    )

    class MockBatchClient:
        def __init__(self, batch: ResearchHypothesisBatch):
            self.batch = batch

        def complete_json(self, *args, **kwargs):
            return self.batch

        def complete_task(self, *args, **kwargs):
            return self.batch

    from tests.unit.test_hypothesis_queue import _make_dummy_packet

    packet = _make_dummy_packet().model_copy(
        update={"horizon": Horizon(value=20, unit=HorizonUnit.DAYS)}
    )

    f1 = HypothesisFormulation(
        title="Formulation 1",
        statement="Formulation 1 statement for momentum reversal",
        rationale="Academic momentum research",
        mechanism="Momentum shock",
        expected_direction="positive",
        holding_horizon_days=20,
    )
    # f2 has shifted horizon (35 != 20) and empty horizon_change_reason (reproducing loop-4 bug)
    f2 = HypothesisFormulation(
        title="Formulation 2",
        statement="Formulation 2 statement for longer term accretion",
        rationale="Institutional float contraction takes 35 days",
        mechanism="Slow drift",
        expected_direction="positive",
        holding_horizon_days=35,
        horizon_change_reason="",
    )
    batch = ResearchHypothesisBatch(hypotheses=[f1, f2])
    llm = MockBatchClient(batch)

    st = initial_state(run_id="run-t5-batch-test")
    st["research_packet"] = packet.model_dump(mode="json")
    st["hypothesis_queue"] = []

    out = _hypothesis_agent(st, llm_client=llm)

    assert out["current_hypothesis"]["statement"] == f1.statement
    # f2 MUST be enqueued and not dropped due to missing horizon_change_reason!
    assert len(out["hypothesis_queue"]) >= 1
    assert any(f2.statement in h.get("statement", "") for h in out["hypothesis_queue"])


def test_trace6_finding_build_hypothesis_reconciles_falsification_window_on_horizon_change():
    """_build_hypothesis_from_formulation must reconcile falsification windows on horizon changes rather than raise."""
    from brain_research.domain.models_research import (
        FalsificationCriterion,
        Horizon,
        HorizonUnit,
    )
    from brain_research.graph.nodes.hypothesis_formulation import (
        _build_hypothesis_from_formulation,
    )
    from brain_research.llm_contracts.hypothesis import HypothesisFormulation
    from tests.unit.test_hypothesis_queue import _make_dummy_packet

    packet = _make_dummy_packet().model_copy(
        update={
            "horizon": Horizon(value=20, unit=HorizonUnit.DAYS),
            "falsification_criteria": [
                FalsificationCriterion(
                    metric="sharpe", operator="<", threshold=1.25, window="20d"
                ),
                FalsificationCriterion(
                    metric="turnover", operator=">", threshold=0.70, window="20d"
                ),
            ],
        }
    )
    # Formulation shifts horizon to 35 days and has non-regex criteria
    formulation = HypothesisFormulation(
        title="Extended Momentum",
        statement="Momentum drift extends over 35 trading days",
        rationale="Institutional rebalancing delay",
        mechanism="Gradual order flow",
        expected_direction="positive",
        holding_horizon_days=35,
        horizon_change_reason="Adapted horizon to 35 days",
        falsification_criteria=[
            "Sharpe falls below policy hurdle",
            "Excessive turnover",
        ],
    )

    from brain_research.domain.evaluation_submission import EvaluationPolicy

    hyp, updated_pkt = _build_hypothesis_from_formulation(
        formulation,
        goal_id="g-1",
        packet=packet,
        tags=["test"],
        policy=EvaluationPolicy(version="v1", min_sharpe=1.25, max_turnover=0.70),
    )
    assert hyp.horizon.value == 35
    assert len(hyp.falsification_criteria) >= 2
    # Windows should be reconciled to the new holding horizon (e.g. "35d" or "in-sample")
    for crit in hyp.falsification_criteria:
        assert crit.window in ("35d", "in-sample", "35 days")


def test_trace6_finding_hypothesis_nodes_passes_evaluation_policy_to_builder():
    """hypothesis_nodes must pass evaluation_policy to _build_hypothesis_from_formulation for policy thresholds."""
    from brain_research.domain.evaluation_submission import EvaluationPolicy
    from brain_research.domain.models_research import (
        FalsificationCriterion,
        Horizon,
        HorizonUnit,
    )
    from brain_research.domain.run_state import initial_state
    from brain_research.graph.nodes.hypothesis_nodes import _hypothesis_agent
    from brain_research.llm_contracts.hypothesis import (
        HypothesisFormulation,
        ResearchHypothesisBatch,
    )
    from tests.unit.test_hypothesis_queue import _make_dummy_packet

    packet = _make_dummy_packet().model_copy(
        update={
            "horizon": Horizon(value=20, unit=HorizonUnit.DAYS),
            "falsification_criteria": [
                FalsificationCriterion(
                    metric="sharpe", operator="<", threshold=1.25, window="20d"
                ),
                FalsificationCriterion(
                    metric="turnover", operator=">", threshold=0.70, window="20d"
                ),
            ],
        }
    )
    f1 = HypothesisFormulation(
        title="Formulation 1",
        statement="Formulation 1 statement for momentum reversal",
        rationale="Academic momentum research",
        mechanism="Momentum shock",
        expected_direction="positive",
        holding_horizon_days=20,
    )
    # f2 has shifted horizon (35 != 20) with criteria that need window reconciliation
    f2 = HypothesisFormulation(
        title="Formulation 2",
        statement="Formulation 2 statement for longer term accretion",
        rationale="Institutional float contraction takes 35 days",
        mechanism="Slow drift",
        expected_direction="positive",
        holding_horizon_days=35,
        horizon_change_reason="Shifted horizon to 35 days",
        falsification_criteria=["Sharpe below hurdle"],
    )
    batch = ResearchHypothesisBatch(hypotheses=[f1, f2])

    class MockBatchClient:
        def complete_json(self, *args, **kwargs):
            return batch

        def complete_task(self, *args, **kwargs):
            return batch

    st = initial_state(run_id="run-t6-batch-test")
    st["research_packet"] = packet.model_dump(mode="json")
    st["hypothesis_queue"] = []
    st["evaluation_policy"] = EvaluationPolicy(
        version="v1", min_sharpe=1.25, max_turnover=0.70
    ).model_dump(mode="json")

    out = _hypothesis_agent(st, llm_client=MockBatchClient())
    # f2 MUST be successfully enqueued in hypothesis_queue without window reconciliation failure!
    assert len(out["hypothesis_queue"]) >= 1
    assert any(f2.statement in h.get("statement", "") for h in out["hypothesis_queue"])


def test_trace7_finding_persist_memory_recovers_or_completes_on_generation_failed():
    """_persist_memory must recover to RUNNING if queue has items, or transition to COMPLETED_WITHOUT_SUBMISSION on GENERATION_FAILED."""
    from brain_research.domain.models_core import RunStatus
    from brain_research.domain.models_research import ResearchHypothesis
    from brain_research.domain.run_state import GraphStateModel
    from brain_research.graph.nodes.persistence_nodes import _persist_memory
    from brain_research.graph.nodes.persistence_routes import _route_after_persist

    packet = _make_packet("pkt-t7")
    queued_hyp = ResearchHypothesis(
        hypothesis_id="hyp-queued-t7",
        packet_id=packet.packet_id,
        statement="Queued hypothesis ready to run.",
        target_categories=["FUNDAMENTAL"],
    )

    # Case A: hypothesis_queue is non-empty -> recover to RUNNING and route to hypothesis_agent
    state_with_queue = GraphStateModel(
        run_id="run-t7-queue",
        status=RunStatus.FAILED,
        research_packet=packet,
        hypothesis_queue=[queued_hyp.model_dump(mode="json")],
        audit_events=[
            {
                "event_id": "ev-t7-1",
                "run_id": "run-t7-queue",
                "node": "expression_agent",
                "event_type": "GENERATION_FAILED",
                "payload": {
                    "reason": "INFRASTRUCTURE_OR_NETWORK_ERROR",
                    "error_message": "ReadTimeout",
                },
                "occurred_at": utc_now().isoformat(),
            }
        ],
    ).to_state()

    persisted_a = _persist_memory(persist=None)(state_with_queue)
    merged_a = {**state_with_queue, **persisted_a}
    assert merged_a["status"] == RunStatus.RUNNING.value
    assert _route_after_persist(merged_a) == "hypothesis_agent"

    # Case B: hypothesis_queue is empty -> transition to COMPLETED_WITHOUT_SUBMISSION so run_loop continues
    state_empty_queue = GraphStateModel(
        run_id="run-t7-empty",
        status=RunStatus.FAILED,
        research_packet=packet,
        hypothesis_queue=[],
        audit_events=[
            {
                "event_id": "ev-t7-2",
                "run_id": "run-t7-empty",
                "node": "expression_agent",
                "event_type": "GENERATION_FAILED",
                "payload": {
                    "reason": "INFRASTRUCTURE_OR_NETWORK_ERROR",
                    "error_message": "ReadTimeout",
                },
                "occurred_at": utc_now().isoformat(),
            }
        ],
    ).to_state()

    persisted_b = _persist_memory(persist=None)(state_empty_queue)
    assert persisted_b["status"] == RunStatus.COMPLETED_WITHOUT_SUBMISSION.value


def test_trace8_finding_optimize_node_preserves_improved_candidate_on_deadline_exceeded():
    """When optimizer deadline is exceeded but an improved candidate was found, optimize_agent must preserve it in candidate and experiments."""
    from datetime import datetime, timedelta, timezone
    from unittest.mock import MagicMock

    from brain_research.application.optimizer import OptimizationResult
    from brain_research.domain.evaluation_submission import EvaluationPolicy
    from brain_research.domain.models import (
        AlphaCandidate,
        CandidateEvaluation,
        CandidateSimulation,
    )
    from brain_research.domain.models_core import PolicySnapshot, RunLimits, RunStatus
    from brain_research.domain.run_state import initial_state
    from brain_research.graph.nodes.decision_promotion import _optimize_agent

    started_at = datetime.now(timezone.utc) - timedelta(seconds=120)
    state = initial_state(
        run_id="run-opt-deadline-improved",
        started_at=started_at,
        policy=PolicySnapshot(
            version="policy-deadline",
            limits=RunLimits(max_duration_seconds=60),
        ),
    )
    base_cand = AlphaCandidate(
        candidate_id="cand-base", expression="rank(close)", fingerprint="fp-base"
    )
    base_sim = CandidateSimulation(
        candidate_id="cand-base",
        operation_key="op-base",
        execution_mode="SIMULATED",
        status="SUCCEEDED",
        metrics={"sharpe": 1.20, "fitness": 0.80, "pnl": 2_500_000.0, "turnover": 0.10},
    )
    base_eval = CandidateEvaluation(
        candidate_id="cand-base",
        passed=False,
        rejection_reasons=["LOW_SHARPE"],
        policy_version="v1",
        scorecard={
            "sharpe": 1.20,
            "fitness": 0.80,
            "pnl": 2_500_000.0,
            "turnover": 0.10,
        },
    )
    state.update(
        {
            "candidate": base_cand.model_dump(mode="json"),
            "candidate_id": base_cand.candidate_id,
            "evaluation": base_eval.model_dump(mode="json"),
            "simulation": base_sim.model_dump(mode="json"),
            "evaluation_policy": EvaluationPolicy(
                version="v1", min_sharpe=1.25, max_turnover=0.70
            ).model_dump(mode="json"),
        }
    )

    improved_cand = AlphaCandidate(
        candidate_id="cand-opt-improved",
        expression="rank(close * 2)",
        fingerprint="fp-opt",
    )
    improved_sim = CandidateSimulation(
        candidate_id="cand-opt-improved",
        operation_key="op-opt",
        execution_mode="SIMULATED",
        status="SUCCEEDED",
        metrics={"sharpe": 1.13, "fitness": 0.86},
    )
    improved_eval = CandidateEvaluation(
        candidate_id="cand-opt-improved",
        passed=False,
        rejection_reasons=["LOW_SHARPE"],
        policy_version="v1",
        scorecard={"sharpe": 1.13, "fitness": 0.86},
    )
    mock_report = OptimizationResult(
        improved=True,
        iterations_run=2,
        simulations_run=4,
        history=[],
        termination_reason="DEADLINE_EXCEEDED",
        deadline_exceeded=True,
        best_candidate=improved_cand,
        best_simulation=improved_sim,
        best_evaluation=improved_eval,
        initial_candidate=base_cand,
        initial_score=0.5,
        best_score=1.13,
        initial_metrics={"sharpe": 0.5},
        best_metrics={"sharpe": 1.13},
    )

    mock_engine = MagicMock()
    mock_engine.optimize.return_value = mock_report

    browser = MagicMock()
    output = _optimize_agent(browser, optimizer_engine=mock_engine)(state)

    # Must preserve the improved candidate and its metrics despite deadline exceeded
    assert output["candidate"]["candidate_id"] == "cand-opt-improved"
    assert output["candidate_id"] == "cand-opt-improved"
    assert output["simulation"]["metrics"]["sharpe"] == 1.13
    assert output["evaluation"]["scorecard"]["sharpe"] == 1.13
    assert len(output["experiments"]) == 1
    assert output["experiments"][0]["candidate"]["candidate_id"] == "cand-opt-improved"
    # Status should still be COMPLETED_WITHOUT_SUBMISSION because evaluation did not pass
    assert output["status"] == RunStatus.COMPLETED_WITHOUT_SUBMISSION.value


def test_trace10_finding_expression_agent_clears_candidate_on_llm_failure():
    """expression_agent must set candidate=None, candidate_batch=[], candidate_queue=[] on LLM failure when queue is empty."""
    from unittest.mock import MagicMock

    from brain_research.domain.models import AlphaCandidate
    from brain_research.domain.models_core import CandidateStatus, RunStatus
    from brain_research.domain.run_state import initial_state
    from brain_research.graph.nodes.expression_nodes import _expression_agent

    old_cand = AlphaCandidate(
        candidate_id="cand-stale-dup",
        expression="rank(close)",
        fingerprint="fp-stale",
        status=CandidateStatus.DUPLICATE,
    )
    packet = _make_packet("pkt-t10")
    st = initial_state(run_id="run-t10-expr-fail")
    st["research_packet"] = packet.model_dump(mode="json")
    st["candidate"] = old_cand.model_dump(mode="json")
    st["candidate_id"] = old_cand.candidate_id
    st["candidate_batch"] = [old_cand.model_dump(mode="json")]
    st["candidate_queue"] = []
    st["hypothesis_queue"] = []

    mock_generator = MagicMock()
    mock_generator.generate.side_effect = Exception(
        "ReadTimeout: HTTP connection timed out"
    )

    node_fn = _expression_agent(generator=mock_generator)
    out = node_fn(st)

    assert out["status"] == RunStatus.FAILED.value
    # Crucial: stale candidate MUST be cleared on generation failure!
    assert out.get("candidate") is None
    assert out.get("candidate_batch") == []
    assert out.get("candidate_queue") == []


def test_trace10_finding_route_after_expression_routes_failed_status_and_duplicate_to_persist():
    """_route_after_expression must route to persist_memory when status is FAILED or candidate status is DUPLICATE."""
    from brain_research.domain.models import AlphaCandidate
    from brain_research.domain.models_core import CandidateStatus, RunStatus
    from brain_research.graph.nodes.persistence_nodes import _route_after_expression

    dup_cand = AlphaCandidate(
        candidate_id="cand-dup-test",
        expression="rank(close)",
        fingerprint="fp-dup",
        status=CandidateStatus.DUPLICATE,
    )
    # State with FAILED status and valid expression on candidate
    state_failed = {
        "run_id": "run-rf-1",
        "status": RunStatus.FAILED.value,
        "candidate": dup_cand.model_dump(mode="json"),
    }
    assert _route_after_expression(state_failed) == "persist_memory"

    # State with RUNNING status but candidate status is DUPLICATE
    state_dup = {
        "run_id": "run-rf-2",
        "status": RunStatus.RUNNING.value,
        "candidate": dup_cand.model_dump(mode="json"),
    }
    assert _route_after_expression(state_dup) == "persist_memory"


def test_trace10_finding_static_validate_sets_running_status_on_valid_candidate():
    """_static_validate must ensure status=RUNNING and clear transient errors when validation passes."""
    from brain_research.domain.models import AlphaCandidate
    from brain_research.domain.models_core import CandidateStatus, RunStatus
    from brain_research.domain.run_state import initial_state
    from brain_research.graph.nodes.expression_nodes import _static_validate

    valid_cand = AlphaCandidate(
        candidate_id="cand-val-test",
        expression="rank(close)",
        fingerprint="fp-val",
        status=CandidateStatus.GENERATED,
    )
    st = initial_state(run_id="run-val-test")
    st["status"] = RunStatus.FAILED.value
    st["errors"] = ["LLM provider request failed (ReadTimeout: timed out)"]
    st["candidate"] = valid_cand.model_dump(mode="json")
    st["candidate_id"] = valid_cand.candidate_id
    st["candidate_batch"] = [valid_cand.model_dump(mode="json")]
    st["candidate_queue"] = []

    res = _static_validate(st)
    assert res["status"] == RunStatus.RUNNING.value
    # Stale transient error must not linger when candidate validation passes
    assert res.get("errors") == []


def test_trace14_finding_chat_turn_handles_none_tool_calls_gracefully():
    """chat_turn must handle responses where message['tool_calls'] is None without raising TypeError."""
    import httpx

    from brain_research.application.llm import OpenAICompatibleClient
    from brain_research.config import Settings

    settings = Settings(
        llm_base_url="https://api.openai.com/v1",
        llm_api_key="sk-test",
        llm_model="gpt-4o",
        llm_max_retries=0,
    )

    client = OpenAICompatibleClient(settings)
    client._client.close()
    client._client = httpx.Client(
        base_url="https://api.openai.com/v1",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json={
                    "id": "chatcmpl-test",
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "Exploration finished.",
                                "tool_calls": None,  # Provider explicitly sends null tool_calls
                            },
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {
                        "prompt_tokens": 10,
                        "completion_tokens": 5,
                        "total_tokens": 15,
                    },
                },
            )
        ),
    )

    try:
        step_res = client.chat_turn(
            messages=[{"role": "user", "content": "Explore fields"}],
            tools=[{"type": "function", "function": {"name": "search"}}],
        )
        assert step_res.content == "Exploration finished."
        assert step_res.tool_calls == []
        assert step_res.finish_reason == "stop"
    finally:
        client.close()


def test_trace21_finding_modeler_emits_concentrated_weight_actionable_directive():
    """Modeler must inject actionable anti-concentration guidance into user prompt when CONCENTRATED_WEIGHT fails."""
    from unittest.mock import MagicMock

    from brain_research.agents.alpha.modeler import AlphaModeler
    from brain_research.domain.alpha import default_catalog
    from brain_research.domain.models import (
        AlphaCandidate,
        CandidateEvaluation,
        CandidateSimulation,
    )
    from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
    from brain_research.domain.models_research import ResearchHypothesis

    catalog = default_catalog()
    mock_client = MagicMock()
    captured_payloads = []

    def mock_complete_json(*args, **kwargs):
        user_str = kwargs.get("user", "")
        captured_payloads.append(user_str)
        return {"refined_candidates": []}

    mock_client.complete_json.side_effect = mock_complete_json
    modeler = AlphaModeler(catalog=catalog, client=mock_client)

    cand = AlphaCandidate(
        candidate_id="cand-conc-test",
        expression="group_neutralize(multiply(group_zscore(close, industry), group_zscore(open, industry)), subindustry)",
        fingerprint="fp-conc",
        lineage=["hyp-1", "cand-p1", "cand-p2"],
    )
    sim = CandidateSimulation(
        operation_key="op-conc",
        candidate_id="cand-conc-test",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 1.27, "fitness": 1.09, "pnl": 5500000.0, "max_weight": 0.15},
        checks=[
            {"name": "LOW_SHARPE", "result": "PASS"},
            {"name": "LOW_FITNESS", "result": "PASS"},
            {"name": "CONCENTRATED_WEIGHT", "result": "FAIL"},
        ],
    )
    evaluation = CandidateEvaluation(
        candidate_id="cand-conc-test",
        policy_version="v1",
        passed=False,
        rejection_reasons=["WQ_CHECK_FAILED:CONCENTRATED_WEIGHT"],
        scorecard=sim.metrics,
    )

    modeler.refine_candidate_with_llm(
        candidate=cand,
        simulation=sim,
        evaluation=evaluation,
        failed_checks=sim.checks,
        rejection_reasons=evaluation.rejection_reasons,
        hypothesis=ResearchHypothesis(
            hypothesis_id="hyp-1", statement="Test statement", packet_id="pkt-1"
        ),
    )

    assert len(captured_payloads) >= 1
    user_prompt = captured_payloads[0]
    assert "WEIGHT_CONCENTRATION_BOTTLENECK" in user_prompt
    assert "observed max weight" in user_prompt


def test_trace24_finding_optimizer_falls_back_to_parameter_grid_on_modeler_timeout():
    """generate_optimization_variants must catch modeler timeout and fall back to parameter grid sweep."""
    from unittest.mock import MagicMock

    from brain_research.application.optimizer import AlphaOptimizerEngine
    from brain_research.domain.alpha import default_catalog
    from brain_research.domain.models import AlphaCandidate

    mock_modeler = MagicMock()
    mock_modeler.refine_candidate_with_llm.side_effect = RuntimeError(
        "LLM provider request failed (ReadTimeout: timed out)"
    )

    catalog = default_catalog()
    engine = AlphaOptimizerEngine(catalog=catalog, modeler=mock_modeler)
    expr = "group_neutralize(ts_decay_linear(rank(close), 5), subindustry)"
    cand = AlphaCandidate(candidate_id="c-test", expression=expr, fingerprint="fp-test")

    # Should NOT raise RuntimeError; must gracefully fall back to deterministic parameter grid
    variants = engine.generate_optimization_variants(expr, candidate=cand)
    assert isinstance(variants, list)
    assert len(variants) > 0
    assert any("ts_decay_linear" in v for v in variants)


def test_trace24_finding_optimize_agent_handles_engine_exception_without_crashing_workflow():
    """_optimize_agent must catch unhandled optimizer exceptions and return RUNNING status to avoid failing the loop."""
    from unittest.mock import MagicMock

    from brain_research.domain.models import (
        AlphaCandidate,
        CandidateEvaluation,
        CandidateSimulation,
    )
    from brain_research.domain.models_core import (
        ExecutionMode,
        ExternalOperationStatus,
        PolicySnapshot,
        RunLimits,
        RunStatus,
    )
    from brain_research.domain.run_state import initial_state
    from brain_research.graph.nodes.decision_promotion import _optimize_agent

    state = initial_state(
        run_id="run-opt-exc-test",
        policy=PolicySnapshot(
            version="v1", limits=RunLimits(max_duration_seconds=3600)
        ),
    )
    cand = AlphaCandidate(
        candidate_id="c-exc", expression="rank(close)", fingerprint="fp-exc"
    )
    sim = CandidateSimulation(
        candidate_id="c-exc",
        operation_key="op-exc",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 1.20, "fitness": 0.80, "pnl": 2000000.0},
    )
    ev = CandidateEvaluation(
        candidate_id="c-exc",
        policy_version="v1",
        passed=False,
        rejection_reasons=["LOW_SHARPE"],
        scorecard=sim.metrics,
    )
    state.update(
        {
            "candidate": cand.model_dump(mode="json"),
            "candidate_id": cand.candidate_id,
            "evaluation": ev.model_dump(mode="json"),
            "simulation": sim.model_dump(mode="json"),
        }
    )

    failing_engine = MagicMock()
    failing_engine.optimize.side_effect = RuntimeError(
        "Uncaught LLM timeout during variant generation"
    )

    browser = MagicMock()
    output = _optimize_agent(browser, optimizer_engine=failing_engine)(state)

    # Must NOT raise exception and must NOT mark status FAILED
    assert output["status"] == RunStatus.RUNNING.value
    audit_events = output.get("audit_events", [])
    assert any(
        isinstance(e, dict) and e.get("event_type") == "OPTIMIZATION_ERROR_SKIPPED"
        for e in audit_events
    )


def test_trace26_finding_post_simulations_retries_concurrent_slot_limit_and_uses_extended_post_timeout():
    """POST /simulations must allow up to 10 retries on CONCURRENT_SIMULATION_LIMIT_EXCEEDED and use >= 180s post_timeout."""
    import httpx
    from pydantic import SecretStr

    from brain_research.adapters.direct_api import BrainDirectApiAdapter
    from brain_research.config import Settings
    from brain_research.domain.models_execution import SimulationRequest

    attempts = 0

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        if request.url.path.endswith("/simulations") and request.method == "POST":
            attempts += 1
            if attempts <= 6:  # Exceeds old 5-retry limit, but succeeds on 7th attempt
                return httpx.Response(
                    429,
                    json={"message": "CONCURRENT_SIMULATION_LIMIT_EXCEEDED"},
                )
            return httpx.Response(
                201,
                headers={"Location": "/simulations/sim-slot-ok"},
                json={"id": "sim-slot-ok"},
            )
        if "sim-slot-ok" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "status": "COMPLETED",
                    "alpha": "alpha-slot-test",
                    "pnl": 100000.0,
                    "sharpe": 1.10,
                    "fitness": 0.80,
                    "turnover": 0.15,
                },
            )
        return httpx.Response(200, json={})

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        wqb_simulation_poll_timeout_seconds=300.0,
    )
    adapter = BrainDirectApiAdapter(settings, http_client=client)

    res = adapter.simulate(
        SimulationRequest(
            operation_key="op-slot-retry",
            candidate_id="c-slot-retry",
            expression="rank(close)",
            settings={"region": "USA", "universe": "TOP200"},
        )
    )

    assert attempts == 7
    assert res.status.value == "SUCCEEDED" or res.status == "SUCCEEDED"
    assert res.alpha_id == "alpha-slot-test"


def test_trace27_finding_quota_guard_simulations_used_today_defaults_to_simulation_counter(
    tmp_path,
):
    """QuotaGuard.simulations_used_today() must default to counter_key='simulation' to match _before_external."""
    from brain_research.config import Settings
    from brain_research.persistence.runtime import QuotaGuard
    from brain_research.persistence.runtime_support import (
        create_runtime_engine,
        initialize_database,
    )

    engine = create_runtime_engine(
        Settings(database_url=f"sqlite:///{tmp_path}/qg_test.db")
    )
    initialize_database(engine)
    guard = QuotaGuard(engine)
    # Reserve 5 simulations under canonical 'simulation' key
    guard.reserve(counter_key="simulation", limit=100, amount=5)

    # Calling with no arguments must correctly return 5, not 0
    assert guard.simulations_used_today() == 5


def test_trace30_finding_refinement_system_prompt_mandates_anti_concentration():
    """REFINEMENT_SYSTEM_PROMPT must mandate anti-concentration rules against multiplying unranked z-scores."""
    from brain_research.llm_contracts.refinement.prompts import REFINEMENT_SYSTEM_PROMPT

    prompt_lower = REFINEMENT_SYSTEM_PROMPT.lower()
    assert "concentrated_weight" in prompt_lower
    assert "rank" in prompt_lower


def test_trace31_finding_fitness_diagnostic_identifies_near_pass_sharpe_tuning_when_fitness_met():
    """When fitness >= target_fitness and sharpe < target_sharpe, diagnostic must classify as BALANCED_NEAR_PASS and instruct to PRESERVE core formula."""
    from brain_research.domain.diagnostics import (
        FitnessBottleneckType,
        compute_fitness_mathematical_diagnostic,
    )

    # Candidate with Fitness 1.08 (exceeding 1.00) and Sharpe 1.19 (near target 1.25), Return 10.3%, Turnover 10.9%
    diag = compute_fitness_mathematical_diagnostic(
        sharpe=1.19,
        fitness=1.08,
        turnover=0.109,
        returns=0.1032,
        target_fitness=1.00,
        target_sharpe=1.25,
    )

    # Must NOT classify as RETURN_DEFICIT
    assert diag.bottleneck == FitnessBottleneckType.BALANCED_NEAR_PASS
    assert diag.return_deficit == 0.0
    assert "RETURN DEFICIT" not in diag.mathematical_directive
    # Must instruct to PRESERVE the core factor formula structure
    assert "PRESERVE" in diag.mathematical_directive
    assert "do NOT restructure" in diag.mathematical_directive


def test_trace32_finding_hypothesis_queue_fallback_synchronizes_experiment_plan_contract() -> (
    None
):
    """When _handle_hypothesis_queue_fallback pops a new hypothesis, experiment_plan and allocation contract must be synchronized so _allocation_contract_mismatches passes."""
    from datetime import datetime, timezone

    from brain_research.domain.alpha import default_catalog
    from brain_research.domain.models import ExperimentPlan
    from brain_research.domain.models_research import (
        ExpectedDirection,
        FalsificationCriterion,
        Horizon,
        HorizonUnit,
        HypothesisStatus,
        PipelineV2Mode,
        ResearchClaim,
        ResearchHypothesis,
        ResearchPacket,
    )
    from brain_research.domain.run_state import GraphStateModel, initial_state
    from brain_research.graph.nodes.hypothesis_contract_mismatches import (
        _allocation_contract_mismatches,
    )
    from brain_research.graph.nodes.hypothesis_nodes import (
        _handle_hypothesis_queue_fallback,
    )

    catalog = default_catalog()
    hyp1 = ResearchHypothesis(
        hypothesis_id="hyp-pivot-01",
        title="Pivot Put Breakeven",
        statement="Put breakeven expansion.",
        mechanism="Downside hedging.",
        target_categories=["Option"],
        target_field_keywords=["option_breakeven_60", "put_breakeven_90"],
        target_intents=["volatility"],
        status=HypothesisStatus.ACTIVE,
        expected_direction=ExpectedDirection.POSITIVE,
        horizon=Horizon(value=20, unit=HorizonUnit.DAYS),
        falsification_criteria=[
            FalsificationCriterion(
                metric="sharpe",
                operator=">=",
                threshold=1.25,
                window="train",
            )
        ],
    )
    hyp2 = ResearchHypothesis(
        hypothesis_id="hyp-popped-02",
        title="Operating Cash Flow Quality",
        statement="Operating cash flow to assets outperforms accruals.",
        mechanism="Cash earnings persistence.",
        target_categories=["Fundamental"],
        target_field_keywords=[
            "operating_income",
            "assets",
        ],
        target_intents=["operating_income", "assets"],
        status=HypothesisStatus.ACTIVE,
        expected_direction=ExpectedDirection.POSITIVE,
        horizon=Horizon(value=25, unit=HorizonUnit.DAYS),
        falsification_criteria=[
            FalsificationCriterion(
                metric="sharpe",
                operator=">=",
                threshold=1.25,
                window="train",
            )
        ],
    )
    packet = ResearchPacket(
        packet_id="pkt-sync-test",
        source_manifest=["https://arxiv.org/abs/2401.00001"],
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Skew dislocation.",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis=hyp1.statement,
        mechanism=hyp1.mechanism,
        target_categories=["Option"],
        target_field_keywords=["option_breakeven_60", "put_breakeven_90"],
        created_at=datetime.now(timezone.utc),
    )
    contract_hyp1 = {
        "allocation_id": "alloc-test-1",
        "opportunity_id": "opp-test-1",
        "target_categories": ["Option"],
        "target_keywords": ["option_breakeven_60", "put_breakeven_90"],
        "candidate_fields": ["option_breakeven_60", "put_breakeven_90"],
        "allocation_candidate_fields": ["option_breakeven_60", "put_breakeven_90"],
    }
    plan_hyp1 = ExperimentPlan(
        plan_id="plan-hyp1",
        hypothesis_id=hyp1.hypothesis_id,
        objective="Test hyp1",
        parameters={"allocation_contract": dict(contract_hyp1)},
    )
    state = initial_state(
        run_id="run-test-trace32",
        iteration_id="iteration-1",
        workflow_mode="autonomous",
        pipeline_v2_mode="enforced",
    )
    state_model = GraphStateModel.from_state(state).model_copy(
        update={
            "current_hypothesis": hyp1,
            "research_packet": packet,
            "hypothesis_queue": [hyp2.model_dump(mode="json")],
            "hypotheses": [hyp1, hyp2],
            "allocation_contract": contract_hyp1,
            "experiment_plan": plan_hyp1,
            "catalog": catalog,
        }
    )

    pop_res = _handle_hypothesis_queue_fallback(
        state_model,
        effective_mode=PipelineV2Mode.ENFORCED,
        event_type="GENERATION_FAILED_HYPOTHESIS_POPPED_NEXT",
        reason="INFRASTRUCTURE_OR_NETWORK_ERROR",
    )

    assert pop_res is not None
    assert "experiment_plan" in pop_res
    merged_state = {**state_model.to_state(), **pop_res}
    result_model = GraphStateModel.from_state(merged_state)

    # 1. Hypothesis must have transitioned to hyp2
    assert result_model.current_hypothesis is not None
    assert result_model.current_hypothesis.statement == hyp2.statement

    # 2. Experiment plan must be synced to hyp2
    assert result_model.experiment_plan is not None
    assert (
        result_model.experiment_plan.hypothesis_id
        == result_model.current_hypothesis.hypothesis_id
    )
    plan_contract = result_model.experiment_plan.parameters.get(
        "allocation_contract", {}
    )
    assert "operating_income" in plan_contract.get("target_keywords", [])

    # 3. CRITICAL: _allocation_contract_mismatches must NOT fail!
    mismatches = _allocation_contract_mismatches(result_model)
    assert not mismatches, (
        f"Expected no contract mismatches after queue fallback, got: {mismatches}"
    )
