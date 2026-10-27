import json
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from brain_research.application.generation import (
    AlphaGenerator,
    GeneratedAlphaBatch,
    abstract_diagnostic_culprit,
    build_remediation_feedback,
)
from brain_research.domain.alpha import ExpressionCompiler
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.models import AlphaCandidate, ExperimentPlan, ExperimentType
from brain_research.domain.models_research import (
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.expression_nodes import _expression_agent
from brain_research.llm_contracts.generation.schemas import GeneratedCandidate


@pytest.fixture
def sample_catalog():
    snapshot_path = Path("data/catalog_snapshot.json")
    if not snapshot_path.exists():
        snapshot_path = Path("data/fields/catalog_snapshot.json")
    if snapshot_path.exists():
        with open(snapshot_path) as f:
            cat_data = json.load(f)
        return BrainCatalog.model_validate(cat_data)
    from brain_research.domain.alpha import default_catalog

    return default_catalog()


def _make_packet(
    packet_id: str = "pkt-1", hypothesis: str = "Test hypothesis"
) -> ResearchPacket:
    return ResearchPacket(
        packet_id=packet_id,
        source_manifest=["source1.pdf"],
        claims=[
            ResearchClaim(
                claim_id="cl-1",
                text="claim text",
                source_ids=["source1.pdf"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis=hypothesis,
        target_field_keywords=["close", "open", "volume"],
        target_categories=["PRICE VOLUME"],
        created_at=datetime.now(timezone.utc),
    )


def test_ac1_queue_first_consumption(sample_catalog):
    """AC-1: Expression agent consumes remaining candidate from queue without calling generator."""
    compiler = ExpressionCompiler(sample_catalog)

    cand1 = compiler.compile(
        candidate_id="cand-test-1",
        expression="rank(close)",
        hypothesis_id="hyp-1",
    )
    cand2 = compiler.compile(
        candidate_id="cand-test-2",
        expression="rank(open)",
        hypothesis_id="hyp-1",
    )

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-1",
        title="Test Hyp",
        statement="Test hypothesis statement",
        mechanism="Test mechanism",
        conditioning=[],
    )
    packet = _make_packet("pkt-1", "Test hypothesis statement")
    plan = ExperimentPlan(
        plan_id="plan-1",
        experiment_type=ExperimentType.INITIAL_ALPHA,
        objective="Test objective",
        hypothesis_id="hyp-1",
    )

    state = GraphStateModel(
        run_id="run-test-1",
        catalog=sample_catalog,
        current_hypothesis=hyp,
        research_packet=packet,
        experiment_plan=plan,
        candidate=cand1,
        candidate_queue=[cand2.model_dump(mode="json")],
    ).to_state()

    mock_generator = MagicMock()
    node_fn = _expression_agent(generator=mock_generator)

    result_state = node_fn(state)
    result = GraphStateModel.from_state({**state, **result_state})

    # Candidate 2 was popped from queue
    assert result.candidate_id == "cand-test-2"
    assert result.candidate.expression == "rank(open)"
    assert len(result.candidate_queue) == 0
    # mock_generator was NOT invoked
    mock_generator.generate.assert_not_called()


def test_expression_agent_forwards_effective_pipeline_mode(sample_catalog):
    """Semantic batch admission must receive the run's enforced pipeline mode."""
    mock_generator = MagicMock()
    mock_generator.generate.return_value = MagicMock(
        candidates=[
            AlphaCandidate(
                candidate_id="cand-mode-1",
                expression="rank(close)",
                fingerprint="fp-mode-1",
            )
        ],
        prompt_version="v1",
        model_name="mock",
        prompt_hash="h" * 64,
        rejected_expressions=[],
        usage={},
    )
    packet = _make_packet("pkt-mode", "Enforced mode forwarding")
    state = GraphStateModel(
        run_id="run-mode-forwarding",
        catalog=sample_catalog,
        research_packet=packet,
        pipeline_v2_mode="enforced",
    ).to_state()

    _expression_agent(generator=mock_generator)(state)

    assert mock_generator.generate.call_args.kwargs["pipeline_v2_mode"] == "enforced"


def test_ac2_preserve_llm_ranking_order(sample_catalog):
    """AC-2: Candidate array preserves the original rank order returned by LLM."""
    mock_client = MagicMock()
    mock_client.current_model_name = "test-llm-model"
    raw_exprs = [
        "zscore(close)",
        "rank(open)",
        "ts_mean(volume, 10)",
    ]
    mock_client.complete_json.return_value = GeneratedAlphaBatch(
        hypothesis="Test hypothesis",
        candidates=[GeneratedCandidate(expression=_e) for _e in raw_exprs],
    )

    generator = AlphaGenerator(
        client=mock_client, catalog=sample_catalog, max_candidates=4
    )
    packet = _make_packet("pkt-2", "Test momentum effect")

    res = generator.generate(packet)
    assert len(res.candidates) == 3
    # First candidate must match the first expression returned by LLM
    assert res.candidates[0].expression == "zscore(close)"
    assert res.candidates[1].expression == "rank(open)"
    assert res.candidates[2].expression == "ts_mean(volume,10)"


def test_ac3_abstract_diagnostic_culprits_no_raw_formula():
    """AC-3: Raw failed FASTEXPR formulas are abstracted into qualitative directives."""
    raw_culprit_if_else = "if_else(greater(group_zscore(mean_equity_sentiment_score, sector), 1), multiply(a, b), multiply(c, d))"
    raw_culprit_group_mul = "group_neutralize(multiply(mean_entity_relevance_score, unsystematic_risk_last_30_days), sector)"
    raw_culprit_ts_div = "divide(close, ts_mean(volume, 20))"

    abs1 = abstract_diagnostic_culprit(raw_culprit_if_else)
    abs2 = abstract_diagnostic_culprit(raw_culprit_group_mul)
    abs3 = abstract_diagnostic_culprit(raw_culprit_ts_div)

    # None of the abstracted strings should contain raw formula syntax
    assert "if_else(" not in abs1
    assert "mean_equity_sentiment_score" not in abs1
    assert "group_neutralize(" not in abs2
    assert "ts_mean(" not in abs3

    # Feedback builder should use abstract versions
    feedback = build_remediation_feedback(
        diagnostic_culprits=[raw_culprit_if_else, raw_culprit_group_mul]
    )
    assert "mean_equity_sentiment_score" not in feedback
    assert "hard conditional thresholding" in feedback
    assert "multiplicative interaction under group neutralization" in feedback


def test_ac4_horizon_guidance_in_prompt(sample_catalog):
    """AC-4: User prompt contains lookback horizon alignment guidelines."""
    mock_client = MagicMock()
    mock_client.current_model_name = "test-llm-model"
    mock_client.complete_json.return_value = GeneratedAlphaBatch(
        hypothesis="Test horizon",
        candidates=[GeneratedCandidate(expression="rank(close)")],
    )

    generator = AlphaGenerator(client=mock_client, catalog=sample_catalog)
    packet = _make_packet("pkt-3", "Test ultra-short reversion over 1-day horizon")

    generator.generate(packet)
    call_kwargs = mock_client.complete_json.call_args.kwargs
    user_prompt = call_kwargs["user"]

    assert "LOOKBACK HORIZON ALIGNMENT GUIDELINES:" in user_prompt
    assert "1-2 days (Ultra-Short)" not in user_prompt


def test_ac5_ast_dimensionless_unit_inference(sample_catalog):
    """AC-5: AST Compiler correctly infers dimensionless units for ratios and ranking operators."""
    compiler = ExpressionCompiler(sample_catalog)

    # rank and zscore validate properly
    val_rank = compiler.validate("rank(close)")
    assert val_rank.valid
    assert val_rank.errors == []

    # ratio of same-unit financial fields (USD / USD) infers dimensionless, allowing subtraction of ranks
    expr_ratio_rank = "subtract(rank(divide(cashflow_op, debt)), rank(divide(interest_expense, assets)))"
    val_ratio = compiler.validate(expr_ratio_rank)
    assert val_ratio.valid
    assert val_ratio.errors == []
