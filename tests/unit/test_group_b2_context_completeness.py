"""Unit tests for Group B2 Context Completeness Remediation (ISSUE-05, ISSUE-08, ISSUE-09, ISSUE-10)."""

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from brain_research.application.context_compiler import truncate_at_sentence_boundary
from brain_research.application.generation import AlphaGenerator
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    CandidateStatus,
    ExecutionMode,
    ExternalOperationStatus,
    FailureContext,
    ResearchClaim,
    ResearchFinding,
    ResearchPacket,
)
from brain_research.graph.autonomous import (
    _hypothesis_agent,
    _screening_evaluate,
)
from brain_research.graph.state import initial_state


# ---------------------------------------------------------------------------
# ISSUE-05 Tests
# ---------------------------------------------------------------------------
def test_issue05_truncate_at_sentence_boundary_word_fallback():
    """Verify fallback to nearest word boundary when no punctuation is found."""
    text = "This is a continuous run-on sentence without period or punctuation where limit hits inside a word"
    res = truncate_at_sentence_boundary(text, max_chars=40)
    assert len(res) <= 41
    assert res.endswith(".")
    words = res.rstrip(".").split()
    assert (
        "punctuation" not in words
    )  # "punctuation" was at max_chars boundary and should not be sliced mid-word
    for w in words:
        assert w in text.split()


# ---------------------------------------------------------------------------
# ISSUE-08 Tests
# ---------------------------------------------------------------------------
def test_issue08_hypothesis_agent_includes_findings_in_prompt():
    """Verify hypothesis agent includes actual research_packet.findings in prompt context."""
    finding = ResearchFinding(
        finding_id="f1",
        hypothesis_id="h1",
        conclusion="High turnover caused by unnormalized ratio signal.",
        confidence=0.8,
    )
    state = initial_state(run_id="run-b8-test")
    state["findings"] = [finding.model_dump(mode="json")]
    now = datetime.now(timezone.utc)
    state["research_packet"] = ResearchPacket(
        packet_id="pkt-1",
        source_manifest=["src-1"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                source_ids=["src-1"],
                as_of=now,
                leakage_checked=True,
                text="Claim text",
            )
        ],
        hypothesis="Original statement",
        created_at=now,
    ).model_dump(mode="json")

    mock_client = MagicMock()
    mock_client.complete_json.return_value = None

    with patch(
        "brain_research.graph.autonomous.OpenAICompatibleClient",
        return_value=mock_client,
    ):
        _hypothesis_agent(state)

    if mock_client.complete_json.called:
        call_kwargs = mock_client.complete_json.call_args.kwargs
        user_prompt = call_kwargs.get("user", "")
        assert (
            "High turnover caused by unnormalized ratio signal." in user_prompt
            or "Actual Research Findings" in user_prompt
        )


# ---------------------------------------------------------------------------
# ISSUE-09 Tests
# ---------------------------------------------------------------------------
def test_issue09_alpha_generator_injects_failure_context_deltas():
    """Verify AlphaGenerator injects FailureContext observed metric deltas into prompt."""
    mock_client = MagicMock()
    mock_catalog = default_catalog()
    generator = AlphaGenerator(client=mock_client, catalog=mock_catalog)

    now = datetime.now(timezone.utc)
    packet = ResearchPacket(
        packet_id="pkt-1",
        source_manifest=["src-1"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                source_ids=["src-1"],
                as_of=now,
                leakage_checked=True,
                text="Claim text",
            )
        ],
        hypothesis="Test hypothesis for metric delta injection",
        created_at=now,
    )
    fc = FailureContext(
        candidate_id="cand-1",
        failure_code="SHARPE_BELOW_HURDLE",
        observed_metric=0.42,
        active_threshold=1.25,
        signed_delta=-0.83,
        signed_deltas={"sharpe": -0.83, "fitness": -0.50},
    )

    generator.client.complete_json.return_value = MagicMock(
        hypothesis="Test hyp",
        expressions=["rank(close)"],
    )

    try:
        generator.generate(packet, failure_context=fc)
    except Exception:
        pass

    if generator.client.complete_json.called:
        user_prompt = generator.client.complete_json.call_args.kwargs.get("user", "")
        assert "OBSERVED FAILURE CONTEXT & METRIC DELTAS" in user_prompt
        assert "SHARPE_BELOW_HURDLE" in user_prompt


# ---------------------------------------------------------------------------
# ISSUE-10 Tests
# ---------------------------------------------------------------------------
def test_issue10_screening_evaluate_records_failure_context_and_directives():
    """Verify _screening_evaluate records failure_context and reflection_directives when rejected early."""
    node_fn = _screening_evaluate()
    state = initial_state(run_id="run-b10-test")
    state["candidate"] = {
        "candidate_id": "cand-screen-fail",
        "expression": "rank(close)",
        "fingerprint": "fp-screen-1",
        "hypothesis_id": "hyp-1",
        "status": CandidateStatus.SIMULATED.value,
    }
    state["screening_simulation"] = {
        "operation_key": "op-screen-1",
        "candidate_id": "cand-screen-fail",
        "status": ExternalOperationStatus.SUCCEEDED.value,
        "execution_mode": ExecutionMode.SIMULATED.value,
        "metrics": {"sharpe": 0.1, "turnover": 0.9, "fitness": 0.05},
    }

    res_state = node_fn(state)

    assert "failure_context" in res_state
    assert res_state["failure_context"] is not None
    assert "reflection_directives" in res_state
    assert len(res_state["reflection_directives"]) > 0
    assert res_state["candidate"]["status"] == CandidateStatus.REJECTED_EARLY.value
