from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.pipeline_contracts import FieldIntentMapper
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.models import (
    CanonicalHypothesisCard,
    ResearchHypothesis,
    RunStatus,
)
from brain_research.graph.autonomous import (
    _expression_agent,
    _persist_memory,
    _route_after_expression,
)
from brain_research.graph.state import initial_state


def test_root_cause_1_expression_agent_exhausted_queue_sets_completed_without_submission():
    """Verify expression_agent sets RunStatus.COMPLETED_WITHOUT_SUBMISSION when queue is empty."""
    st = initial_state(run_id="run-iter9-empty-queue")
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-iter9-last",
        statement="Last hypothesis in empty queue",
        title="Last Hyp",
        target_categories=["PRICE_VOLUME"],
        target_field_keywords=["close", "open"],
        target_intents=["close"],
    )
    card = CanonicalHypothesisCard(
        hypothesis_id=hyp.hypothesis_id,
        lineage_id="lin-iter9-test",
        statement=hyp.statement,
        required_intents=["close"],
    )
    catalog = default_catalog()
    intent_map = FieldIntentMapper(catalog).map(card)
    st["current_hypothesis"] = hyp.model_dump(mode="json")
    st["hypothesis_card"] = card.model_dump(mode="json")
    st["field_intent_map"] = intent_map.model_dump(mode="json")
    st["hypotheses"] = [hyp.model_dump(mode="json")]
    st["hypothesis_queue"] = []
    st["candidate_queue"] = []
    st["candidate_batch"] = []
    st["candidate"] = None

    from brain_research.application.generation import GenerationResult

    mock_agent = MagicMock()
    mock_agent.generate.return_value = GenerationResult(
        candidates=[],
        prompt_version="v1",
        model_name="mock",
        prompt_hash="a" * 64,
        generated_at=datetime.now(timezone.utc),
        rejected_expressions=["expr_fail"],
        rejection_reasons={"semantic_fallback_rejection": 1},
    )

    from unittest.mock import patch
    with patch("brain_research.graph.nodes.expression_nodes._recover_fallback_candidates", return_value=[]):
        node_fn = _expression_agent(generator=None, alpha_agent=mock_agent)
        out = node_fn(st)

    # Status must be COMPLETED_WITHOUT_SUBMISSION, NOT BLOCKED!
    assert out["status"] == RunStatus.COMPLETED_WITHOUT_SUBMISSION.value

    # Routing after expression must route to persist_memory
    merged = {**st, **out}
    assert _route_after_expression(merged) == "persist_memory"

    # Persist memory must preserve COMPLETED_WITHOUT_SUBMISSION and build terminal_summary
    persist_fn = _persist_memory(persist=None)
    persisted_out = persist_fn(merged)
    assert persisted_out["status"] == RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
    assert persisted_out.get("terminal_summary") is not None
    assert persisted_out["terminal_summary"]["terminal_reason"] == "COMPLETED_WITHOUT_SUBMISSION"


def test_root_cause_2_alpha_agent_group_neutralization_for_high_pnl_or_sharpe():
    """Verify AlphaAgent.mutate automatically generates group neutralization variants for high PnL / Sharpe."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    agent = AlphaAgent(generator=MagicMock(), catalog=catalog)

    expr = "multiply(ts_delta(close,20),divide(ts_mean(returns,20),rank(cap)))"
    candidate = compiler.compile(
        candidate_id="cand-iter9-high-pnl",
        expression=expr,
        hypothesis_id="hyp-iter9-macro",
        lineage=["initial"],
    )

    # Candidate 7 achieved +$3,241,994 USD PnL and Sharpe 0.19
    mutations = agent.mutate(
        candidate,
        rejection_reasons=["LOW_SHARPE"],
        pnl=3241994.0,
        sharpe=0.19,
        limit=3,
    )

    assert len(mutations) > 0
    mutated_exprs = [m.expression for m in mutations]
    assert any("group_neutralize(" in m and "subindustry" in m for m in mutated_exprs)


def test_root_cause_3_mutation_preserves_required_intent_coverage():
    """Verify mutated candidates preserve 100% of required fields/intents from parent."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    agent = AlphaAgent(generator=MagicMock(), catalog=catalog)

    expr = "multiply(ts_delta(close,20),divide(ts_mean(returns,20),rank(cap)))"
    candidate = compiler.compile(
        candidate_id="cand-iter9-intent-preservation",
        expression=expr,
        hypothesis_id="hyp-iter9-macro",
        lineage=["initial"],
    )
    candidate = candidate.model_copy(update={"field_intents": ["close", "returns", "cap"]})

    mutations = agent.mutate(
        candidate,
        rejection_reasons=["LOW_SHARPE"],
        pnl=3241994.0,
        sharpe=0.19,
        limit=3,
    )

    parent_fields = {"close", "returns", "cap"}
    for mut in mutations:
        val = compiler.validate(mut.expression)
        assert val.valid
        mut_fields = set(val.referenced_fields)
        # All required parent fields must be preserved in mutated expression
        assert parent_fields.issubset(mut_fields), f"Mutated expression {mut.expression} lost required fields!"
        assert mut.field_intents == candidate.field_intents
