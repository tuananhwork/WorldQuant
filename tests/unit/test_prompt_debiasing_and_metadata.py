"""Unit tests for Architecture Decision 81: LLM Prompt De-biasing & Catalog Metadata Enrichment.

Tests:
1. Zero hardcoded sample alphas / formula exemplars in prompt templates.
2. Dynamic field catalog injection with structured category, nature (flow vs stock), and safe preprocessing hints.
3. Context compaction pruning historical experiments to top 5 Sharpe + top 3 failure summaries.
4. Bounded prompt sizes in late iterations (under 6,000 tokens / 25 KB).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.context_compiler import (
    build_abstract_operator_grammar_and_intuition,
)
from brain_research.application.generation import (
    AlphaGenerator,
    _format_prompt_fields,
    lint_prompt_compliance,
)
from brain_research.application.hypothesis_planning import (
    compact_historical_experiments,
)
from brain_research.application.research_synthesis import (
    PureLLMResearchGenerator,
    compact_research_memory_summary,
)
from brain_research.config import Settings
from brain_research.domain.alpha import default_catalog
from brain_research.domain.catalog_inference import (
    infer_field_characteristics,
    infer_field_nature,
)
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_core import (
    CandidateStatus,
    ExecutionMode,
    ExternalOperationStatus,
)
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import (
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.llm_contracts.generation.schemas import GeneratedCandidate


class MockLLMClient:
    """Mock client capturing system and user prompts."""

    def __init__(self, response: Any = None) -> None:
        self.last_system: str | None = None
        self.last_user: str | None = None
        self.response = response

    def complete_json(
        self,
        *,
        system: str,
        user: str,
        response_model: type,
        temperature: float = 0.7,
        **_kwargs: object,
    ) -> Any:
        self.last_system = system
        self.last_user = user
        if self.response is not None:
            return self.response
        return response_model(
            hypothesis="Test anomaly hypothesis",
            candidates=[GeneratedCandidate(expression="rank(close)")],
        )


def _make_sample_packet() -> ResearchPacket:
    return ResearchPacket(
        packet_id="packet-deb-01",
        lineage_id="lin-deb-01",
        hypothesis="High cashflow growth combined with low valuation yields persistent alpha.",
        category="CASHFLOW_VALUE",
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="High cashflow growth combined with low valuation yields persistent alpha.",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        source_manifest=["src-1"],
        created_at=datetime.now(timezone.utc),
        target_field_keywords=["operating_cash", "ebitda", "sales", "assets", "close"],
        target_categories=["Fundamental", "Price Volume"],
    )


# ============================================================================
# 1. Zero Sample Alpha Formula Hardcoding / De-biasing
# ============================================================================


def test_no_high_performing_signal_topology_block_in_generation_prompts() -> None:
    """Verify HIGH-PERFORMING SIGNAL LINEAGE TOPOLOGY block and concrete formulas are removed."""
    client = MockLLMClient()
    catalog = default_catalog()
    generator = AlphaGenerator(client=client, catalog=catalog)

    # Memory with high-performing historical alphas
    memory = ResearchMemory()
    memory.submitted_alpha_exprs = [
        "rank(group_neutralize(ts_decay_linear(group_rank(sales, sector), 10), industry))",
        "group_rank(divide(operating_cash, max(abs(assets), 1e-4)), sector)",
    ]
    memory.promising_alphas = [
        "ts_rank(divide(ebitda, max(abs(sales), 1e-4)), 20)",
    ]

    packet = _make_sample_packet()
    _ = generator.generate(packet, memory=memory)

    assert client.last_user is not None
    assert client.last_system is not None

    # Forbidden blocks and concrete sample alpha formulas must NOT be present
    assert "HIGH-PERFORMING SIGNAL LINEAGE TOPOLOGY" not in client.last_user
    assert "Historical High-Sharpe / High-PnL Exemplars" not in client.last_user
    assert "sales, sector" not in client.last_user
    assert "group_rank(sales" not in client.last_user

    # Lint check must pass cleanly
    assert lint_prompt_compliance(client.last_system) == []
    assert lint_prompt_compliance(client.last_user) == []


def test_abstract_operator_grammar_and_economic_intuition_guidelines() -> None:
    """Verify abstract FASTEXPR operator grammar and economic intuition guidelines exist without sample formulas."""
    guidance = build_abstract_operator_grammar_and_intuition()
    assert "FASTEXPR GRAMMAR GUIDANCE" in guidance
    # Guidance stays structure-agnostic: no predefined economic archetypes.
    for archetype in (
        "Quality & Profitability",
        "Value & Multiples",
        "Momentum & Trend",
    ):
        assert archetype not in guidance
    # Must not contain concrete formula recipes
    assert lint_prompt_compliance(guidance) == []


def test_pure_llm_research_generator_prompt_debiased() -> None:
    """Verify PureLLMResearchGenerator prompts contain no formula exemplars or Vietnamese text."""
    client = MockLLMClient()
    settings = Settings()
    generator = PureLLMResearchGenerator(client=client, settings=settings)

    sys_prompt, user_prompt = generator.build_research_prompt(topic="MOMENTUM_QUALITY")
    assert lint_prompt_compliance(sys_prompt) == []
    assert lint_prompt_compliance(user_prompt) == []
    assert "Do not prescribe static formulas or sample alphas" in sys_prompt


# ============================================================================
# 2. Dynamic Field Catalog Metadata Enrichment (Category, Nature, Hints)
# ============================================================================


def test_infer_field_nature_classification() -> None:
    """Verify infer_field_nature accurately distinguishes flow, stock, market daily, options, analyst, and group."""
    # Quarterly flows
    assert infer_field_nature("sales") == "FLOW_QUARTERLY"
    assert infer_field_nature("actual_eps_value_quarterly") == "FLOW_QUARTERLY"
    assert infer_field_nature("operating_cash") == "FLOW_QUARTERLY"
    assert infer_field_nature("net_income") == "FLOW_QUARTERLY"
    assert infer_field_nature("capex") == "FLOW_QUARTERLY"

    # Balance sheet stock
    assert infer_field_nature("assets") == "POINT_IN_TIME_STOCK"
    assert infer_field_nature("working_capital") == "POINT_IN_TIME_STOCK"
    assert infer_field_nature("debt") == "POINT_IN_TIME_STOCK"
    assert infer_field_nature("equity") == "POINT_IN_TIME_STOCK"
    assert infer_field_nature("inventory") == "POINT_IN_TIME_STOCK"

    # Market daily
    assert infer_field_nature("close") == "MARKET_DAILY"
    assert infer_field_nature("volume") == "MARKET_DAILY"
    assert infer_field_nature("returns") == "MARKET_DAILY"
    assert infer_field_nature("adv20") == "MARKET_DAILY"

    # Options & Volatility
    assert infer_field_nature("implied_volatility_call_30") in (
        "OPTIONS_IMPLIED_VOLATILITY",
        "OPTIONS_MARKET",
    )
    assert infer_field_nature("options_skew") in (
        "OPTIONS_IMPLIED_VOLATILITY",
        "OPTIONS_MARKET",
    )

    # Analyst estimates
    assert infer_field_nature("eps_estimate") == "POINT_IN_TIME_ESTIMATE"
    assert infer_field_nature("target_price") == "POINT_IN_TIME_ESTIMATE"

    # News & sentiment
    assert infer_field_nature("snt_social_value_fast_d1") == "DAILY_HIGH_NOISE"

    # Classification
    assert infer_field_nature("sector") == "GROUP_CLASSIFICATION"
    assert infer_field_nature("subindustry") == "GROUP_CLASSIFICATION"


_OPERATOR_NAMES = ("ts_backfill", "ts_decay_linear", "ts_mean", "group_zscore", "rank")


def test_infer_field_characteristics_describe_data_without_operators() -> None:
    """Characteristics state observable data properties and never recommend operators."""
    cases = [
        ("sales", "FUNDAMENTAL_BASIC", "FLOW_QUARTERLY", "quarterly"),
        ("assets", "FUNDAMENTAL_BASIC", "POINT_IN_TIME_STOCK", "balance-sheet"),
        ("close", "PRICE_VOLUME", "MARKET_DAILY", "daily"),
        ("sector", "CLASSIFICATION", "GROUP_CLASSIFICATION", "grouping"),
    ]
    for name, category, nature, keyword in cases:
        text = infer_field_characteristics(name, category, nature)
        assert keyword in text.lower()
        assert not any(op in text for op in _OPERATOR_NAMES)


def test_format_prompt_fields_includes_enriched_nature_and_characteristics() -> None:
    """_format_prompt_fields injects structured nature and characteristics into prompt context."""
    catalog = default_catalog()
    fields = [
        "sales",
        "assets",
        "close",
        "implied_volatility_call_30",
        "sector",
    ]
    formatted = _format_prompt_fields(catalog, fields)

    assert "Allowed fields by Category:" in formatted
    assert (
        "nature=FLOW_QUARTERLY" in formatted
        or "nature=POINT_IN_TIME_STOCK" in formatted
    )
    assert "characteristics=" in formatted
    assert not any(op in formatted for op in ("ts_backfill", "max(abs("))
    assert "sector [category=CLASSIFICATION" in formatted


# ============================================================================
# 3. Context Compaction (Top 5 Sharpe + Top 3 Failure Summaries)
# ============================================================================


def _create_mock_experiments(count: int = 25) -> list[CandidateExperiment]:
    experiments: list[CandidateExperiment] = []
    for i in range(count):
        cand = AlphaCandidate(
            candidate_id=f"cand-{i:03d}",
            expression=f"rank(ts_delta(field_{i}, 5))",
            fingerprint=f"fp-{i:03d}",
            status=CandidateStatus.EVALUATED,
        )
        # Some high-Sharpe, some low-Sharpe, some failures
        if i % 3 == 0:
            sharpe = 1.50 + (i * 0.05)
            passed = True
            reasons: list[str] = []
        elif i % 3 == 1:
            sharpe = 0.80 - (i * 0.02)
            passed = False
            reasons = ["WQ_CHECK_FAILED:HIGH_TURNOVER"]
        else:
            sharpe = -0.50 - (i * 0.01)
            passed = False
            reasons = [f"WQ_CHECK_FAILED:CONCENTRATED_WEIGHT_{i % 2}"]

        sim = SimulationResult(
            operation_key=f"op-{i}",
            candidate_id=f"cand-{i:03d}",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={
                "sharpe": sharpe,
                "fitness": sharpe * 0.8,
                "turnover": 0.35,
                "pnl": sharpe * 100000,
            },
            checks=[],
        )
        eval_dec = EvaluationDecision(
            candidate_id=f"cand-{i:03d}",
            policy_version="runtime-2026-09-23",
            passed=passed,
            rejection_reasons=reasons,
        )
        exp = CandidateExperiment(
            candidate=cand,
            simulation=sim,
            evaluation=eval_dec,
            experiment_id=f"exp-{i:03d}",
        )
        experiments.append(exp)
    return experiments


def test_compact_historical_experiments_limits_to_top_sharpe_and_failures() -> None:
    """Verify compact_historical_experiments prunes 25 experiments to at most 5 top Sharpe + 3 failure summaries."""
    raw_experiments = _create_mock_experiments(count=25)
    compacted = compact_historical_experiments(
        raw_experiments, top_k_sharpe=5, top_k_failures=3
    )

    # Must be bounded to at most 8 items total
    assert len(compacted) <= 8
    assert len(compacted) >= 5

    # Check top performers are included
    sharpes = [float(e["metrics"].get("sharpe", 0.0)) for e in compacted]
    # Max sharpe from 25 items should be in compacted
    assert max(sharpes) >= 2.0


def test_compact_research_memory_summary() -> None:
    """Verify compact_research_memory_summary extracts concise executive summary without dumping raw JSON."""
    memory = ResearchMemory()
    for i in range(20):
        memory.add_hypothesis(
            ResearchHypothesis(
                hypothesis_id=f"hyp-{i}",
                goal_id="goal-01",
                statement=f"Hypothesis {i} statement about factor dynamics",
                rationale=f"Rationale {i} based on economic intuition",
                target_categories=["Fundamental"],
                target_intents=[f"intent_{i}"],
                target_field_keywords=[f"kw_{i}"],
            )
        )
    summary = compact_research_memory_summary(memory, max_hypotheses=5, max_findings=3)
    assert isinstance(summary, dict)
    assert "hypotheses_count" in summary or "recent_hypotheses" in summary
    assert len(summary.get("recent_hypotheses", [])) <= 5


def test_reflect_and_decide_strategy_context_bounded_in_late_iterations() -> None:
    """Verify reflect_and_decide_strategy produces a compact user prompt payload even with 30 prior experiments."""
    client = MockLLMClient()
    agent = AlphaAgent(generator=None, client=client, catalog=default_catalog())

    large_experiment_history = _create_mock_experiments(count=30)
    current_cand = AlphaCandidate(
        candidate_id="cand-late-30",
        expression="group_neutralize(rank(operating_cash), sector)",
        fingerprint="fp-late-30",
    )

    _ = agent.reflect_and_decide_strategy(
        candidate=current_cand,
        experiments=large_experiment_history,
        rejection_reasons=["WQ_CHECK_FAILED:HIGH_TURNOVER"],
    )

    assert client.last_user is not None
    # User prompt must not explode: must be well below 25 KB / 6,000 tokens
    prompt_bytes = len(client.last_user.encode("utf-8"))
    assert prompt_bytes < 25_000, (
        f"Prompt size {prompt_bytes} bytes exceeded 25 KB limit"
    )

    # Lineage experiment history inside user prompt should contain <= 8 items
    user_data = json.loads(client.last_user)
    history = user_data.get("lineage_experiment_history", [])
    assert len(history) <= 8
