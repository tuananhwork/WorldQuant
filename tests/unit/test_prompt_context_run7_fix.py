"""Unit tests for Run 7 prompt context fix: High-Performing Signal Lineage Topology."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.application.generation import AlphaGenerator
from brain_research.domain.alpha import default_catalog
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    ResearchClaim,
    ResearchPacket,
)


def _make_packet(hypothesis: str = "High-performing signal lineage topology test") -> ResearchPacket:
    return ResearchPacket(
        packet_id="pkt-run7-test",
        source_manifest=["src-manifest-run7"],
        claims=[
            ResearchClaim(
                claim_id="claim-run7-1",
                text="Historical high-performing signal lineage patterns should inform alpha generation.",
                source_ids=["src-run7-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis=hypothesis,
        mechanism="Lineage topology inheritance.",
        created_at=datetime.now(timezone.utc),
    )


def test_validated_topology_section_includes_submitted_promising_and_high_perf_experiments() -> None:
    """Verify that AlphaGenerator loads submitted_alpha_exprs, promising_alphas, and high Sharpe/PnL experiments into validated_topology_section."""
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.current_model_name = "mock-model"
    mock_client.complete_json.return_value = MagicMock(
        hypothesis="test hypothesis",
        expressions=["group_neutralize(group_rank(close, subindustry), subindustry)"],
    )

    memory = ResearchMemory()
    memory.submitted_alpha_exprs = [
        "ts_decay_linear(group_neutralize(group_rank(open, subindustry), subindustry), 5)"
    ]
    memory.promising_alphas = [
        "ts_decay_linear(group_neutralize(group_rank(volume, subindustry), subindustry), 10)"
    ]

    # Add high-performance experiment (Sharpe >= 0.80)
    exp_high_sharpe = CandidateExperiment(
        candidate=AlphaCandidate(
            candidate_id="cand-high-sharpe",
            expression="group_neutralize(group_rank(add(group_rank(eps_est, industry), group_rank(snt_buzz, industry)), subindustry), subindustry)",
            fingerprint="fp1",
            hypothesis_id="h1",
        ),
        metrics={"sharpe": 1.10, "pnl": 1455877.0},
    )

    # Add high-performance experiment (PnL >= 1,000,000)
    exp_high_pnl = CandidateExperiment(
        candidate=AlphaCandidate(
            candidate_id="cand-high-pnl",
            expression="ts_decay_linear(group_neutralize(group_rank(multiply(snt_buzz, currency_delta), subindustry), subindustry), 4)",
            fingerprint="fp2",
            hypothesis_id="h1",
        ),
        metrics={"sharpe": 0.75, "pnl": 10604518.0},
    )

    # Add low-performance experiment (should be excluded)
    exp_low_perf = CandidateExperiment(
        candidate=AlphaCandidate(
            candidate_id="cand-low-perf",
            expression="scale(ts_corr(returns, volume, 20))",
            fingerprint="fp3",
            hypothesis_id="h1",
        ),
        metrics={"sharpe": 0.11, "pnl": 50000.0},
    )

    memory.experiments = [exp_high_sharpe, exp_high_pnl, exp_low_perf]

    generator = AlphaGenerator(client=mock_client, catalog=catalog, max_candidates=2)
    packet = _make_packet("Run 7 lineage topology test")

    generator.generate(packet=packet, memory=memory)

    assert mock_client.complete_json.called, "complete_json should have been called"
    call_args = mock_client.complete_json.call_args
    user_prompt = call_args.kwargs.get("user", "")

    # Check that section header and guidance footer exist
    assert "HIGH-PERFORMING SIGNAL LINEAGE TOPOLOGY (Historical High-Sharpe / High-PnL Exemplars):" in user_prompt
    assert "Guidance: Utilize the structural insights, operator couplings, and field interactions" in user_prompt

    # Check that submitted_alpha_exprs item is present
    assert "ts_decay_linear(group_neutralize(group_rank(open, subindustry), subindustry), 5)" in user_prompt

    # Check that promising_alphas item is present
    assert "ts_decay_linear(group_neutralize(group_rank(volume, subindustry), subindustry), 10)" in user_prompt

    # Check that high-Sharpe experiment is present
    assert "group_neutralize(group_rank(add(group_rank(eps_est, industry), group_rank(snt_buzz, industry)), subindustry), subindustry)" in user_prompt

    # Check that high-PnL experiment is present
    assert "ts_decay_linear(group_neutralize(group_rank(multiply(snt_buzz, currency_delta), subindustry), subindustry), 4)" in user_prompt

    # Check that low-performance experiment is excluded
    assert "scale(ts_corr(returns, volume, 20))" not in user_prompt


def test_validated_topology_section_deduplication() -> None:
    """Verify that duplicate expressions across submitted, promising, and experiments are deduplicated."""
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.current_model_name = "mock-model"
    mock_client.complete_json.return_value = MagicMock(
        hypothesis="test hypothesis",
        expressions=["group_neutralize(group_rank(close, subindustry), subindustry)"],
    )

    dup_expr = "group_neutralize(group_rank(close, subindustry), subindustry)"

    memory = ResearchMemory()
    memory.submitted_alpha_exprs = [dup_expr]
    memory.promising_alphas = [dup_expr]

    exp_dup = CandidateExperiment(
        candidate=AlphaCandidate(
            candidate_id="cand-dup",
            expression=dup_expr,
            fingerprint="fp-dup",
            hypothesis_id="h1",
        ),
        metrics={"sharpe": 1.5, "pnl": 2000000.0},
    )
    memory.experiments = [exp_dup]

    generator = AlphaGenerator(client=mock_client, catalog=catalog, max_candidates=2)
    packet = _make_packet("Deduplication test")

    generator.generate(packet=packet, memory=memory)

    user_prompt = mock_client.complete_json.call_args.kwargs.get("user", "")

    # Count occurrences of the bullet point in user prompt
    bullet = f"- {dup_expr}"
    assert user_prompt.count(bullet) == 1, f"Expected duplicate expression to appear exactly once, got count {user_prompt.count(bullet)}"
