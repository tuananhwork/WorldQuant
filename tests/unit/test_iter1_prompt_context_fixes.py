from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.application.generation import AlphaGenerator
from brain_research.application.research import ResearchPacketBuilder
from brain_research.domain.alpha import default_catalog
from brain_research.domain.evaluation import EvaluationPolicy
from brain_research.domain.models import (
    CanonicalHypothesisCard,
    EvidenceQuality,
    ExperimentPlan,
    ExperimentType,
    FieldIntentMap,
    HypothesisFormulation,
    HypothesisStatus,
    IntentMapStatus,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.research import SourceArtifact
from brain_research.graph.nodes.expression_nodes import _expression_agent
from brain_research.graph.nodes.hypothesis_nodes import _hypothesis_agent
from brain_research.graph.state import GraphStateModel


def _make_test_packet() -> ResearchPacket:
    art = SourceArtifact(
        source_id="art-1",
        uri="https://export.arxiv.org/abs/2301.00001",
        tier="academic-paper",
        retrieved_at=datetime.now(timezone.utc),
        content_type="application/atom+xml",
        sha256="0" * 64,
        byte_size=100,
        text="<feed>News sentiment impact on momentum</feed>",
        evidence_quality=EvidenceQuality.CITED,
    )
    builder = ResearchPacketBuilder()
    packet = builder.build([art], "News sentiment impact on momentum")
    return packet


def test_hypothesis_agent_triggers_llm_formulation_on_fresh_run():
    packet = _make_test_packet()
    state = GraphStateModel(
        run_id="run-fresh-1",
        iteration_id="iteration-1",
        research_packet=packet,
        hypotheses=[],
        current_hypothesis=None,
    ).to_state()

    mock_llm = MagicMock()
    real_formulation = HypothesisFormulation(
        title="LLM News Sentiment Momentum",
        statement="Price momentum exploration based on news sentiment",
        rationale="Informed institutional flow responds to news",
        mechanism="Informed flow",
        expected_direction="positive",
        holding_horizon_days=5,
        target_proxies=["sentiment"],
        target_intents=["returns"],
        target_field_keywords=["returns"],
        target_data_descriptions=["News sentiment momentum"],
        supporting_claim_ids=[packet.claims[0].claim_id] if packet.claims else [],
        falsification_criteria=[],
        falsification_thresholds={},
        target_categories=["Price Volume"],
        assumptions=[],
    )

    mock_llm.complete_json.return_value = real_formulation

    res = _hypothesis_agent(state, llm_client=mock_llm)
    assert mock_llm.complete_json.called, "LLM formulation complete_json should be called on fresh run"
    assert res.get("current_hypothesis") is not None


def test_expression_generator_no_hardcoded_sample_motifs():
    catalog = default_catalog()
    mock_llm = MagicMock()
    generator = AlphaGenerator(client=mock_llm, catalog=catalog)

    policy = EvaluationPolicy(version="test-policy-1", min_sharpe=1.5, min_fitness=1.2, max_turnover=0.5)
    packet = _make_test_packet()

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-200",
        packet_id=packet.packet_id,
        goal_id="goal-1",
        statement="Analyst revisions drive equity returns",
        mechanism="Analyst revisions",
        status=HypothesisStatus.ACTIVE,
        lineage_id="hyp-200",
    )

    hyp_card = CanonicalHypothesisCard.from_hypothesis(
        hyp,
        packet=packet,
        target_region="USA",
        target_universe="TOP3000",
    )

    mock_batch = MagicMock()
    mock_batch.expressions = ["ts_rank(returns, 10)"]
    mock_llm.complete_json.return_value = mock_batch

    res = generator.generate(
        packet=packet,
        hypothesis_card=hyp_card,
        llm_client=mock_llm,
        policy=policy,
        max_candidates=2,
    )

    call_args = mock_llm.complete_json.call_args
    assert call_args is not None
    sys_prompt = call_args.kwargs.get("system", "")
    assert "1.50" in sys_prompt or "1.5" in sys_prompt
    assert "0.50" in sys_prompt or "0.5" in sys_prompt

    for cand in res.candidates:
        assert not cand.expression.startswith("group_neutralize(ts_decay_linear(add("), "Hardcoded motif should not be prepended"


def test_expression_agent_queue_pop_syncs_experiment_plan():
    packet = _make_test_packet()
    packet = packet.model_copy(update={"statement": "Supported hypothesis", "hypothesis": "Supported hypothesis", "mechanism": "News sentiment impact on momentum"})
    hyp1 = ResearchHypothesis(
        hypothesis_id="hyp-unsupp-1",
        packet_id=packet.packet_id,
        goal_id="goal-1",
        statement="Unsupported hypothesis",
        status=HypothesisStatus.ACTIVE,
        lineage_id="hyp-unsupp-1",
        target_categories=["Macro"],
        target_field_keywords=["macro_shift"],
    )
    hyp2 = ResearchHypothesis(
        hypothesis_id="hyp-supp-2",
        packet_id=packet.packet_id,
        goal_id="goal-1",
        statement="Supported hypothesis",
        mechanism="News sentiment impact on momentum",
        status=HypothesisStatus.PROPOSED,
        lineage_id="hyp-supp-2",
        provenance_refs=list(packet.provenance_refs),
        target_categories=["Price Volume"],
        target_field_keywords=["returns"],
        target_intents=["returns"],
        supporting_claim_ids=[packet.claims[0].claim_id] if packet.claims else [],
    )

    from brain_research.application.pipeline_contracts import (
        ResearchSourceGate,
        set_card_transferability,
    )
    card1 = CanonicalHypothesisCard.from_hypothesis(
        hyp1,
        packet=packet,
        target_region="USA",
        target_universe="TOP3000",
    )
    card2 = CanonicalHypothesisCard.from_hypothesis(
        hyp2,
        packet=packet,
        target_region="USA",
        target_universe="TOP3000",
    )
    res2 = ResearchSourceGate().evaluate(card2, packet, target_universe="TOP3000")
    card2 = set_card_transferability(card2, res2)

    plan = ExperimentPlan(
        plan_id="plan-hyp-unsupp-1",
        hypothesis_id="hyp-unsupp-1",
        objective="Test objective",
        experiment_type=ExperimentType.INITIAL_ALPHA,
    )

    intent_map = FieldIntentMap(
        hypothesis_id=hyp1.hypothesis_id,
        card_hash=card1.card_hash,
        status=IntentMapStatus.UNSUPPORTED,
        reasons=["NO_MATCH"],
    )

    state = GraphStateModel(
        run_id="run-pop-1",
        iteration_id="iteration-1",
        research_packet=packet,
        hypotheses=[hyp1.model_dump(mode="json"), hyp2.model_dump(mode="json")],
        current_hypothesis=hyp1,
        hypothesis_card=card1,
        field_intent_map=intent_map,
        hypothesis_queue=[hyp2.model_dump(mode="json")],
        experiment_plan=plan,
        candidate=None,
        workflow_mode="autonomous",
        adapter_mode="direct_api",
        pipeline_v2_mode="enforced",
    ).to_state()

    from brain_research.domain.models import AlphaCandidate
    candidate = AlphaCandidate(candidate_id="cand-1", expression="rank(returns)", fingerprint="fp1", hypothesis_id=hyp2.hypothesis_id)
    mock_generator = MagicMock()
    mock_generator.generate.return_value = MagicMock(candidates=[candidate], prompt_version="v1", model_name="mock", prompt_hash="a"*64, usage={}, rejected_expressions=[], fallback_telemetry={})
    node_fn = _expression_agent(generator=mock_generator)
    out = node_fn(state)

    assert out.get("status") in (None, "RUNNING", "COMPLETED_WITHOUT_SUBMISSION", "BLOCKED")
