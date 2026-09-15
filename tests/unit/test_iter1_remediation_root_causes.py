"""Targeted unit tests for Iteration 1 Root Causes Remediation."""

from __future__ import annotations

from datetime import datetime, timezone

from brain_research.adapters.direct_api import _PoolRateLimiter
from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.agents.research_agent import ResearchAgent
from brain_research.application.generation import _resolve_catalog_fields
from brain_research.config import Settings
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    ExecutionMode,
    ExternalOperationStatus,
    ResearchClaim,
    ResearchPacket,
    SimulationResult,
    SubmissionRecord,
    SubmissionStatus,
)


def test_root_cause_1_pydantic_hydration_sanitizer() -> None:
    """Verify checks field sanitizes string elements into dicts with UNKNOWN result."""
    sim = SimulationResult(
        operation_key="op-hydr-1",
        candidate_id="cand-hydr-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        checks=["RECONCILED_FROM_API", {"name": "CHECK_PASSED", "result": "PASS"}],
    )
    assert len(sim.checks) == 2
    assert sim.checks[0] == {"name": "RECONCILED_FROM_API", "result": "UNKNOWN"}
    assert sim.checks[1] == {"name": "CHECK_PASSED", "result": "PASS"}

    sub = SubmissionRecord(
        operation_key="sub-op-1",
        candidate_fingerprint="fp-1",
        request_hash="hash-1",
        status=SubmissionStatus.SUCCEEDED,
        checks=["RECONCILED_FROM_API"],
    )
    assert sub.checks == [{"name": "RECONCILED_FROM_API", "result": "UNKNOWN"}]


def test_root_cause_2_rate_limiter_backoff() -> None:
    """Verify _PoolRateLimiter backoff configuration."""
    limiter = _PoolRateLimiter(initial_backoff=30.0, max_backoff=120.0)
    assert limiter._backoff > 0
    assert limiter._initial_backoff > 0


def test_root_cause_3_field_intent_resolution() -> None:
    """Verify field intent and proxy keyword resolution against catalog."""
    catalog = default_catalog()
    raw_keywords = ["SALES", "capital_efficiency", "operating_profitability", "close", "cashflow"]
    resolved, unresolved = _resolve_catalog_fields(catalog, raw_keywords)
    assert "sales" in resolved
    assert "close" in resolved
    assert any(f in resolved for f in ("operating_income", "ebitda", "roic", "assets"))
    assert not unresolved


def test_root_cause_4_research_agent_novelty() -> None:
    """Verify research agent builds dynamic fallback text without identical static text."""
    class DummyBuilder:
        def build(self, artifacts, hypothesis, **kwargs):
            return ResearchPacket(
                packet_id="pkt-dyn-1",
                source_manifest=["src-1"],
                claims=[
                    ResearchClaim(
                        claim_id="c-dyn-1",
                        text=artifacts[0].text,
                        source_ids=["src-1"],
                        as_of=datetime.now(timezone.utc),
                        leakage_checked=True,
                    )
                ],
                hypothesis=hypothesis,
                created_at=datetime.now(timezone.utc),
            )

    agent = ResearchAgent(
        settings=Settings(),
        allowed_hosts={"arxiv.org"},
        packet_builder=DummyBuilder(),
    )

    packet1 = agent.build_packet([], hypothesis="Hypothesis 1", iteration_id="iter-1")
    packet2 = agent.build_packet([], hypothesis="Hypothesis 1", iteration_id="iter-2")
    assert packet1.claims[0].text != packet2.claims[0].text


def test_root_cause_5_alpha_agent_structural_negative_guidance() -> None:
    """Verify alpha agent extracts structural fingerprints for negative constraints."""
    from unittest.mock import MagicMock
    generator_mock = MagicMock()
    catalog = default_catalog()
    agent = AlphaAgent(generator=generator_mock, catalog=catalog)

    packet = ResearchPacket(
        packet_id="pkt-fp-1",
        source_manifest=["src-1"],
        claims=[
            ResearchClaim(
                claim_id="c-fp-1",
                text="Test claim text",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Explore price reversal",
        created_at=datetime.now(timezone.utc),
    )

    excluded = ["group_neutralize(ts_decay_linear(open, 5), industry)"]
    agent.generate(packet, excluded_expressions=excluded)

    call_kwargs = generator_mock.generate.call_args[1]
    assert "negative_constraints" in call_kwargs
    neg_text = str(call_kwargs["negative_constraints"])
    assert "STRICT NEGATIVE CONSTRAINTS" in neg_text
    assert "Structural Fingerprint:" in neg_text
    assert "group_neutralize" in neg_text
