"""Unit tests for pre-simulation decorrelation gating at the dedupe node (ADR-215)."""

from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import CandidateStatus
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.expression_nodes import _dedupe


def test_dedupe_blocks_candidate_correlated_with_os_alpha():
    """Verify that a candidate sharing > 60% fields with an OS alpha in memory is rejected as duplicate."""
    # Memory has an OS alpha using returns and volume
    memory = ResearchMemory()
    memory.submitted_alphas = [
        {
            "alpha_id": "OS_ALPHA_RET_VOL",
            "expression": "group_neutralize(rank(ts_corr(returns, volume, 10)), subindustry)",
            "fields": ["returns", "volume"],
            "sharpe": 1.5,
            "fitness": 1.1,
        }
    ]

    # Candidate uses returns and volume (100% overlap)
    cand_dup = AlphaCandidate(
        candidate_id="cand-dup-1",
        expression="group_neutralize(subtract(group_rank(returns, subindustry), group_rank(volume, subindustry)), subindustry)",
        fingerprint="fp-dup-1",
    )

    state = GraphStateModel(
        run_id="test-run-decorr",
        iteration_id="iteration-1",
        candidate=cand_dup,
        candidate_batch=[cand_dup],
        research_memory=memory,
        evaluation_policy=EvaluationPolicy(
            version="eval-v1",
            max_self_correlation=0.60,
        ),
    )

    dedupe_fn = _dedupe(duplicate_check=None)
    output = dedupe_fn(state.to_state())

    # Candidate should be rejected as duplicate
    assert output["candidate"] is not None
    assert output["candidate"]["status"] == CandidateStatus.DUPLICATE
    assert len(output["candidate_batch"]) == 0
    assert len(output["candidate_queue"]) == 0
    assert output["consecutive_duplicates"] == 1


def test_dedupe_allows_orthogonal_candidate():
    """Verify that a candidate with distinct orthogonal fields passes dedupe successfully."""
    memory = ResearchMemory()
    memory.submitted_alphas = [
        {
            "alpha_id": "OS_ALPHA_RET_VOL",
            "expression": "group_neutralize(rank(ts_corr(returns, volume, 10)), subindustry)",
            "fields": ["returns", "volume"],
            "sharpe": 1.5,
            "fitness": 1.1,
        }
    ]

    # Candidate uses capex, ppent, depre_amort (0% overlap with returns, volume)
    cand_unique = AlphaCandidate(
        candidate_id="cand-unique-1",
        expression="group_neutralize(divide(ts_backfill(capex, 60), max(ts_backfill(depre_amort, 60), 1.0)), subindustry)",
        fingerprint="fp-unique-1",
    )

    state = GraphStateModel(
        run_id="test-run-decorr-2",
        iteration_id="iteration-1",
        candidate=cand_unique,
        candidate_batch=[cand_unique],
        research_memory=memory,
        evaluation_policy=EvaluationPolicy(
            version="eval-v1",
            max_self_correlation=0.60,
        ),
    )

    dedupe_fn = _dedupe(duplicate_check=None)
    output = dedupe_fn(state.to_state())

    # Candidate should pass as unique
    assert output["candidate"] is not None
    assert output["candidate"]["candidate_id"] == "cand-unique-1"
    assert len(output["candidate_batch"]) == 1
    assert output["consecutive_duplicates"] == 0


def test_dedupe_filters_only_correlated_candidate_in_mixed_batch():
    """Verify that in a batch with mixed candidates, only the correlated candidate is dropped."""
    memory = ResearchMemory()
    memory.submitted_alphas = [
        {
            "alpha_id": "OS_ALPHA_RET_VOL",
            "expression": "group_neutralize(rank(ts_corr(returns, volume, 10)), subindustry)",
            "fields": ["returns", "volume"],
            "sharpe": 1.5,
            "fitness": 1.1,
        }
    ]

    cand_corr = AlphaCandidate(
        candidate_id="cand-corr",
        expression="group_neutralize(subtract(rank(volume), rank(returns)), subindustry)",
        fingerprint="fp-corr",
    )
    cand_ortho = AlphaCandidate(
        candidate_id="cand-ortho",
        expression="group_neutralize(rank(divide(capex, depre_amort)), subindustry)",
        fingerprint="fp-ortho",
    )

    state = GraphStateModel(
        run_id="test-run-decorr-mixed",
        iteration_id="iteration-1",
        candidate=cand_corr,
        candidate_batch=[cand_corr, cand_ortho],
        research_memory=memory,
        evaluation_policy=EvaluationPolicy(
            version="eval-v1",
            max_self_correlation=0.60,
        ),
    )

    dedupe_fn = _dedupe(duplicate_check=None)
    output = dedupe_fn(state.to_state())

    # Only cand-ortho survives
    assert len(output["candidate_batch"]) == 1
    assert output["candidate"]["candidate_id"] == "cand-ortho"
    assert output["consecutive_duplicates"] == 0
