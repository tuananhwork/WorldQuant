"""Unit tests for Iteration 8 remediation root cause fixes.

Root Cause 1: expression_agent queue fallback when candidate generation fails.
Root Cause 2: group neutralization for CONCENTRATED_WEIGHT and high PnL candidates.
"""

from __future__ import annotations

from datetime import datetime, timezone

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.planner import ExperimentPlanner
from brain_research.application.research import ResearchPacketBuilder
from brain_research.domain.alpha import (
    CatalogField,
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.models import (
    AlphaCandidate,
    EvidenceQuality,
    Experiment,
    FalsificationCriterion,
    Horizon,
    HorizonUnit,
    ResearchHypothesis,
    ResearchPacket,
    RunStatus,
)
from brain_research.domain.research import SourceArtifact
from brain_research.graph.autonomous import (
    _expression_agent,
    _route_after_expression,
    _route_after_persist,
)
from brain_research.graph.state import initial_state


def _make_dummy_packet() -> ResearchPacket:
    art = SourceArtifact(
        source_id="art-1",
        uri="https://export.arxiv.org/abs/2301.00001",
        tier="academic-paper",
        retrieved_at=datetime.now(timezone.utc),
        content_type="application/atom+xml",
        sha256="0" * 64,
        byte_size=100,
        text="<feed>mock</feed>",
        evidence_quality=EvidenceQuality.CITED,
    )
    builder = ResearchPacketBuilder()
    packet = builder.build([art], "Price momentum exploration")
    return packet.model_copy(
        update={
            "falsification_criteria": [
                FalsificationCriterion(
                    metric="sharpe",
                    operator="<",
                    threshold=1.25,
                    window="in-sample",
                ),
            ],
            "mechanism": "Price momentum drives cross-sectional returns.",
            "expected_direction": "positive",
            "horizon": Horizon(unit=HorizonUnit.DAYS, value=20),
        }
    )


def test_root_cause_1_expression_agent_queue_fallback_does_not_block_run():
    """Verify expression_agent pops next hypothesis from hypothesis_queue without setting status to BLOCKED."""
    packet = _make_dummy_packet()
    hyp1 = ResearchHypothesis(
        hypothesis_id="hyp-iter8-fail-1",
        statement="Failing hypothesis 1",
        title="Fail 1",
        supporting_claim_ids=[packet.claims[0].claim_id],
    )
    hyp2 = ResearchHypothesis(
        hypothesis_id="hyp-iter8-queued-2",
        statement="Queued hypothesis 2 ready for recovery",
        title="Queued 2",
        target_categories=["PRICE_VOLUME"],
        target_field_keywords=["open", "close"],
        target_intents=["close"],
        supporting_claim_ids=[packet.claims[0].claim_id],
    )

    st = initial_state(run_id="run-iter8-queue-fallback")
    st["research_packet"] = packet.model_dump(mode="json")
    st["current_hypothesis"] = hyp1.model_dump(mode="json")
    st["hypotheses"] = [hyp1.model_dump(mode="json")]
    st["hypothesis_queue"] = [hyp2.model_dump(mode="json")]

    from brain_research.application.generation import GenerationResult

    class FailingGenerator:
        def generate(self, *args, **kwargs):
            return GenerationResult(candidates=[], prompt_version="v1", model_name="mock", prompt_hash="a" * 64)

    node_fn = _expression_agent(generator=FailingGenerator())
    out = node_fn(st)

    # Status must stay RUNNING, NOT BLOCKED!
    assert out["status"] == RunStatus.RUNNING.value
    # Next hypothesis must be popped and made active
    assert out["current_hypothesis"]["statement"] == hyp2.statement
    assert out["hypothesis_queue"] == []
    assert out["candidate"] is None
    # Allocation contract must be synced with hypothesis 2
    assert out.get("allocation_contract") is not None

    # Routing must continue to persist_memory -> expression_agent
    merged = {**st, **out}
    assert _route_after_expression(merged) == "persist_memory"
    assert _route_after_persist(merged) == "expression_agent"


def test_root_cause_2_alpha_agent_group_neutralization_positional_syntax():
    """Verify alpha_agent generates valid positional group_neutralize/group_rank expressions without 'group=' kwarg."""
    cat = default_catalog()
    compiler = ExpressionCompiler(cat)
    agent = AlphaAgent(generator=None, catalog=cat)

    expr = "zscore(ts_corr(close, volume, 20))"
    mutations = agent.mutate_expression(
        expr,
        rejection_reasons=["WQ_CHECK_FAILED:CONCENTRATED_WEIGHT", "LOW_SHARPE"],
        limit=5,
    )

    # Ensure positional group neutralization expressions are present and valid
    has_group_neut = any("group_neutralize(" in m and "subindustry" in m for m in mutations)
    assert has_group_neut, f"Expected positional group_neutralize in mutations: {mutations}"

    # Ensure NO invalid 'group=' keyword arguments exist in generated mutations
    for m in mutations:
        assert "group=" not in m, f"Found invalid 'group=' keyword argument in mutation: {m}"
        val = compiler.validate(m)
        assert val.valid, f"Generated mutation expression was invalid for catalog: {m} (error: {val.errors})"


def test_root_cause_2_planner_concentrated_weight_and_high_pnl_mutation():
    """Verify ExperimentPlanner generates positional group_neutralize for CONCENTRATED_WEIGHT and high PnL candidates."""
    cat = default_catalog()
    # Add dynamic field to catalog for validation
    cat.fields.append(CatalogField(name="anl4_fs_detail_estimates_basic_af_v4_nd_currency", category="MATRIX", data_type="matrix"))
    cat.fields.append(CatalogField(name="snt_buzz", category="MATRIX", data_type="matrix"))

    planner = ExperimentPlanner(catalog=cat)
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-high-pnl",
        statement="High PnL candidate hypothesis",
        title="High PnL Hyp",
    )
    cand_expr = "zscore(ts_corr(anl4_fs_detail_estimates_basic_af_v4_nd_currency, snt_buzz, 20))"
    cand = AlphaCandidate(
        candidate_id="cand-high-pnl-1",
        expression=cand_expr,
        hypothesis_id=hyp.hypothesis_id,
        fingerprint="fp-high-pnl",
    )
    exp = Experiment(
        experiment_id="exp-high-pnl-1",
        hypothesis_id=hyp.hypothesis_id,
        candidate=cand,
        passed=False,
        rejection_reasons=["WQ_CHECK_FAILED:CONCENTRATED_WEIGHT"],
        metrics={"pnl": 8367082.0, "sharpe": 0.28, "returns": 0.1692},
    )

    plan = planner.plan_next_experiment(
        hypothesis=hyp,
        prior_experiments=[exp],
        base_expression=cand_expr,
    )

    assert plan.proposed_expression is not None
    assert "group_neutralize" in plan.proposed_expression or "group_rank" in plan.proposed_expression
    assert "subindustry" in plan.proposed_expression
    assert "group=" not in plan.proposed_expression
