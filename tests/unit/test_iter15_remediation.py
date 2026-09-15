"""Unit tests for Iteration 15 remediations.

Verifies:
1. Research Manager resets processed candidates in GraphState and avoids short-circuit loops.
2. Mutation logic applies inner subterm transformations (ts_decay_linear, ts_mean, window adjustments)
   to prevent SEMANTIC_DUPLICATE traps.
3. Research Agent re-trigger rotates arXiv queries and paginates start_index by 20.
"""

from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.agents.research_agent import ResearchAgent
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.models import CandidateStatus, ResearchClaim, ResearchPacket
from brain_research.graph.nodes.persistence_nodes import _route_after_manager
from brain_research.graph.nodes.research_nodes import _research_manager
from brain_research.graph.state import initial_state


def test_research_manager_resets_processed_candidate():
    compiler = ExpressionCompiler(default_catalog())
    cand = compiler.compile(candidate_id="cand-old", expression="rank(close)")
    cand = cand.model_copy(update={"status": CandidateStatus.EVALUATED})

    state = initial_state(
        run_id="run-test-reset",
        candidate=cand,
    )

    manager_node = _research_manager()
    res = manager_node(state)

    # Output must reset candidate to None when it was evaluated/processed
    assert res.get("candidate") is None
    assert res.get("candidate_id") is None

    # Routing after manager must go to hypothesis_agent, not static_validate
    merged_state = {**state, **res}
    route = _route_after_manager(merged_state)
    assert route == "hypothesis_agent"


def test_route_after_manager_routes_to_hypothesis_when_candidate_processed():
    compiler = ExpressionCompiler(default_catalog())
    cand = compiler.compile(candidate_id="cand-eval", expression="rank(open)")
    cand = cand.model_copy(update={"status": CandidateStatus.EVALUATED})

    state = initial_state(
        run_id="run-test-route",
        candidate=cand,
    )
    route = _route_after_manager(state)
    assert route == "hypothesis_agent"


def test_mutations_apply_inner_subterm_transformations():
    compiler = ExpressionCompiler(default_catalog())
    candidate = compiler.compile(candidate_id="cand-base", expression="rank(close)")
    agent = AlphaAgent(generator=MagicMock(), catalog=default_catalog())

    mutations = agent.mutate(candidate, rejection_reasons=["CONCENTRATED_WEIGHT"])
    assert len(mutations) > 0

    pure_wrappers = {
        f"group_neutralize(group_rank({candidate.expression}, subindustry), subindustry)",
        f"group_neutralize({candidate.expression}, subindustry)",
    }
    for m in mutations:
        assert m.expression not in pure_wrappers
        if "group_neutralize" in m.expression:
            assert any(op in m.expression for op in ("ts_decay_linear", "ts_mean", "zscore", "ts_zscore"))


def test_research_agent_retrigger_paginates_arxiv_and_rotates_queries():
    from brain_research.config import Settings
    settings = Settings(
        research_allowed_hosts=["export.arxiv.org", "fred.stlouisfed.org", "quantpedia.com", "nber.org", "www.nber.org"],
    )
    agent = ResearchAgent(
        settings=settings,
        allowed_hosts=set(settings.research_allowed_hosts),
        load_memory_on_init=False,
    )

    pkt1 = ResearchPacket(
        packet_id="pkt-1",
        hypothesis="Analyst Consensus Revisions",
        source_manifest=["https://export.arxiv.org/api/query?search_query=test&start=0"],
        claims=[
            ResearchClaim(
                claim_id="c-1",
                text="Analyst target price revisions predict cross-sectional stock returns",
                source_ids=["source-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        target_categories=["ANALYST_SENTIMENT"],
        created_at=datetime.now(timezone.utc).isoformat(),
    )

    # First re-trigger with rejection reasons
    pkt_re1 = agent.resolve_packet(
        existing=pkt1,
        seed=None,
        topic="ANALYST_SENTIMENT",
        rejection_reasons=["HIGH_TURNOVER"],
    )

    assert pkt_re1 is not None
    assert agent._retrigger_count == 1
    arxiv_sources = list(pkt_re1.source_urls.values())
    assert any("start=20" in src for src in arxiv_sources)

    # Second re-trigger
    pkt_re2 = agent.resolve_packet(
        existing=pkt_re1,
        seed=None,
        topic="ANALYST_SENTIMENT",
        rejection_reasons=["CONCENTRATED_WEIGHT"],
    )
    assert pkt_re2 is not None
    assert agent._retrigger_count == 2
    arxiv_sources2 = list(pkt_re2.source_urls.values())
    assert any("start=40" in src for src in arxiv_sources2)
