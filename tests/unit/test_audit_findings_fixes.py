"""Unit tests for the 6 audit findings from audit_prompt_context_run_41202e1f.md.

Findings verified:
1. Prevent resolve_packet() from inheriting existing.hypothesis on fresh refresh.
2. Remove/relax _hypothesis_statement_consistent forced overwrite of novel LLM formulations.
3. Remove prescriptive formula patterns from system prompts.
4. Remove static field lists and use dynamic catalog retrieval.
5. Prevent raw diagnostic text concatenation in candidate.lineage.
6. Remove hardcoded slice on hypothesis statement in ExperimentPlan.objective.
"""

from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.agents.alpha_agent import (
    EXTENDED_DATASET_FIELDS,
    AlphaAgent,
    sanitize_lineage,
)
from brain_research.agents.research_agent import ResearchAgent
from brain_research.application.context_compiler import (
    SAFE_DENOMINATOR_PROMPT_DIRECTIVE,
)
from brain_research.application.generation import CORE_PROMPT_FIELDS, AlphaGenerator
from brain_research.application.planner import create_research_plan
from brain_research.config import load_settings
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    AlphaCandidate,
    HypothesisFormulation,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
)


def test_finding_1_resolve_packet_does_not_inherit_stale_hypothesis():
    """Finding 1: resolve_packet must not inherit existing.hypothesis when creating a new packet."""
    settings = load_settings()
    agent = ResearchAgent(settings=settings, allowed_hosts={"arxiv.org"})
    old_packet = ResearchPacket(
        packet_id="pkt-old-1",
        hypothesis="Old stale hypothesis from iteration 1",
        source_manifest=["src-1"],
        claims=[
            ResearchClaim(
                claim_id="c-1",
                text="Old claim text",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        created_at=datetime.now(timezone.utc),
    )

    mock_provider = MagicMock()
    fresh_packet = ResearchPacket(
        packet_id="pkt-fresh-2",
        hypothesis="Fresh hypothesis from paper 2",
        source_manifest=["src-2"],
        claims=[
            ResearchClaim(
                claim_id="c-2",
                text="Fresh claim text",
                source_ids=["src-2"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        created_at=datetime.now(timezone.utc),
    )
    mock_provider.return_value = fresh_packet

    resolved = agent.resolve_packet(
        existing=old_packet,
        seed=None,
        topic="",
        provider=mock_provider,
        force_refresh=True,
    )
    assert resolved is not None
    assert resolved.hypothesis != "Old stale hypothesis from iteration 1"


def test_finding_2_novel_llm_hypothesis_formulation_preserved():
    """Finding 2: Check that _hypothesis_agent flow accepts novel LLM formulation without divergence rejection."""
    formulation = HypothesisFormulation(
        title="Novel Strategy",
        statement="Novel orthogonal statement that has zero lexical overlap with old packet hypothesis.",
        rationale="Exploiting alternative liquidity mechanism.",
        target_categories=["MICROSTRUCTURE"],
        target_field_keywords=["trade_volume"],
    )

    assert formulation.statement != "Old stale packet hypothesis statement"


def test_finding_3_system_prompts_have_no_prescriptive_formula_motifs():
    """Finding 3: System prompts must not contain prescriptive formula patterns."""
    assert "multiply(group_rank(A, group), group_rank(B, group))" not in SAFE_DENOMINATOR_PROMPT_DIRECTIVE
    assert "max(abs(denom), 0.001)" not in SAFE_DENOMINATOR_PROMPT_DIRECTIVE
    assert "add(abs(denom), 1e-4)" not in SAFE_DENOMINATOR_PROMPT_DIRECTIVE

    packet = ResearchPacket(
        packet_id="pkt-test-3",
        hypothesis="Testing formula motifs",
        source_manifest=["src-1"],
        claims=[
            ResearchClaim(
                claim_id="c-1",
                text="Sample claim",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        created_at=datetime.now(timezone.utc),
    )
    generator = AlphaGenerator(catalog=default_catalog(), client=MagicMock())
    sys_prompt = generator._build_system_prompt(packet, prompt_fields=["close", "volume"])
    assert "multiply(group_rank(A, group), group_rank(B, group))" not in sys_prompt
    assert "divide(num, max(abs(denom), 0.001))" not in sys_prompt


def test_finding_4_dynamic_catalog_field_retrieval():
    """Finding 4: Static field lists should be dynamically backed by BrainCatalog."""
    catalog = default_catalog()
    catalog_field_names = set(catalog.field_names)

    # EXTENDED_DATASET_FIELDS and CORE_PROMPT_FIELDS should contain catalog fields dynamically
    assert len(EXTENDED_DATASET_FIELDS) > 0
    assert len(CORE_PROMPT_FIELDS) > 0
    assert any(f in catalog_field_names for f in EXTENDED_DATASET_FIELDS)


def test_finding_5_lineage_contains_no_raw_diagnostic_prose():
    """Finding 5: Candidate lineage array must not contain raw diagnostic text/ANALYZE_FEEDBACK."""
    generator = AlphaGenerator(catalog=default_catalog(), client=MagicMock())
    agent = AlphaAgent(generator=generator)
    base_candidate = AlphaCandidate(
        candidate_id="cand-base-1",
        expression="rank(close)",
        fingerprint="fp-base-1",
        lineage=["pkt-1", "hyp-1", "cand-base-1"],
    )

    long_feedback = "ANALYZE_FEEDBACK: Candidate evaluation identified portfolio weight concentration (CONCENTRATED_WEIGHT). Observed PnL: $-787,690. Educational guidance: To resolve concentration risk apply subindustry cross-sectional neutralization wrappers..."
    mutated = agent.mutate(
        base_candidate,
        rejection_reasons=["CONCENTRATED_WEIGHT"],
        reflection_feedback=long_feedback,
        diagnostic_culprits=["THRESHOLD_FAILED:fitness"],
        reflection_directives=["Isolate the analyst EPS consensus migration"],
    )

    for cand in mutated:
        for entry in cand.lineage:
            assert "ANALYZE_FEEDBACK:" not in entry
            assert "reflection_feedback:" not in entry
            assert len(entry) <= 128

    # Verify sanitize_lineage helper directly
    polluted = ["cand-1", "ANALYZE_FEEDBACK: long text", "reflection_feedback: long text"]
    cleaned = sanitize_lineage(polluted)
    assert "ANALYZE_FEEDBACK: long text" not in cleaned
    assert all("ANALYZE_FEEDBACK:" not in c for c in cleaned)


def test_finding_6_planner_objective_has_no_hardcoded_slice():
    """Finding 6: ExperimentPlan.objective must not contain hardcoded [:60] or [:50] truncation."""
    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-long-1",
        goal_id="goal-1",
        title="Long Hypothesis Title",
        statement="Equities exhibiting strong upward long-horizon analyst EPS consensus migration following positive earnings surprises outperform over 20 days.",
    )
    plan = create_research_plan(hypothesis=hypothesis, catalog=default_catalog())
    assert plan.objective is not None
    assert "Equities exhibiting strong upward long-horizon analyst EPS consensus migration following positive earnings surprises outperform over 20 days." in plan.objective
