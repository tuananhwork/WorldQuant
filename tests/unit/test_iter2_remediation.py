"""Unit tests verifying remediation fixes from Iteration 2 Audit Report."""

from datetime import datetime, timezone
import pytest

from brain_research.application.ast_validator import StrictAstPreflightValidator
from brain_research.domain.models import (
    ResearchClaim,
    ResearchPacket,
)
from brain_research.graph.autonomous import (
    _hypothesis_agent,
)
from brain_research.graph.state import initial_state
from brain_research.agents.research_agent import ResearchAgent
from brain_research.config import Settings


def test_remediation_reset_directives_and_excluded_fields_on_hypothesis_pivot():
    """Verify both excluded_field_names and reflection_directives are reset to [] on hypothesis pivot."""
    now = datetime.now(timezone.utc)
    packet = ResearchPacket(
        packet_id="pkt-test",
        hypothesis="Test hypothesis statement",
        source_manifest=["src-01"],
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Operating income predicts cross-sectional stock returns",
                source_ids=["src-01"],
                as_of=now,
                leakage_checked=True,
            )
        ],
        created_at=now,
    )
    state = initial_state(run_id="run-pivot-test")
    state.update({
        "research_packet": packet.model_dump(mode="json"),
        "reflection_directives": ["Old directive 1", "Old directive 2"],
        "excluded_field_names": ["sales", "ebitda"],
        "research_decision": "NEW_HYPOTHESIS",
    })

    out = _hypothesis_agent(state)
    assert out["excluded_field_names"] == []
    assert out["reflection_directives"] == []


def test_remediation_ast_gate_rejects_add_accumulation():
    """Verify AST validator rejects expressions with >= 3 raw add operators."""
    validator = StrictAstPreflightValidator()
    # 3 add operators
    expr_3add = "add(add(add(sales, working_capital), ebitda), operating_income)"
    is_valid, errors = validator.validate_expression(expr_3add)
    assert is_valid is False
    assert any("ADDITIVE_ACCUMULATION_TRAP" in err for err in errors)

    # 2 add operators should be valid
    expr_2add = "add(add(sales, working_capital), ebitda)"
    is_valid_2, _ = validator.validate_expression(expr_2add)
    assert is_valid_2 is True


def test_remediation_ast_gate_rejects_logical_operators_on_group_fields():
    """Verify AST validator rejects logical/comparison operators directly on group/industry fields."""
    validator = StrictAstPreflightValidator()
    expr_and_subind = "and(add(snt_social_value_fast_d1, volume), subindustry)"
    is_valid, errors = validator.validate_expression(expr_and_subind)
    assert is_valid is False
    assert any("SEMANTIC_LOGICAL_GROUP_MISMATCH" in err for err in errors)

    expr_equal_subind = "equal(returns, subindustry)"
    is_valid_eq, errors_eq = validator.validate_expression(expr_equal_subind)
    assert is_valid_eq is False
    assert any("SEMANTIC_LOGICAL_GROUP_MISMATCH" in err for err in errors_eq)


def test_remediation_research_agent_novelty_filter():
    """Verify ResearchAgent excludes previously seen source URIs and generates novel URIs."""
    settings = Settings()
    agent = ResearchAgent(
        settings=settings,
        allowed_hosts={"export.arxiv.org", "fred.stlouisfed.org", "quantpedia.com"},
        load_memory_on_init=False,
    )
    # Mark standard fixed URIs as seen
    seen_uri = "https://export.arxiv.org/api/query?search_query=cat:q-fin.PM&start=0&max_results=3"
    agent._seen_uris.add(seen_uri.lower())

    pkt = agent.build_packet(
        source_uris=[seen_uri],
        hypothesis="Cross-sectional momentum and reversal",
        theme="PRICE_MOMENTUM_REVERSAL",
        seen_ids=[seen_uri],
    )
    assert pkt is not None
    # Source manifest should contain novel URIs, not the seen one
    manifest = getattr(pkt, "source_manifest", [])
    assert manifest
    assert all(u.lower() != seen_uri.lower() for u in manifest if isinstance(u, str))
