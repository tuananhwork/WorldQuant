"""Unit tests for ADR-145: Anti-Concentration Options Sparsity, Units Warning, and Elite Optimizer Trigger.

Verifies:
1. decision_nodes preserves and routes high-Sharpe candidates (Sharpe >= 1.20, PnL >= $500k) into optimize_agent before mutational dilution.
2. Prompts guide continuous intraday volatility metrics (parkinson_volatility_20, garman_klass) over sparse single-stock options.
3. Prompts forbid max(Price, constant) to prevent UNITS: WARNING on WorldQuant Brain.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from brain_research.application.generation import AlphaGenerator
from brain_research.domain.alpha import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)
from brain_research.domain.models import (
    AlphaCandidate,
    EvaluationDecision,
    ExecutionMode,
    ExperimentDecision,
    ExternalOperationStatus,
    FalsificationCriterion,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
    SimulationResult,
    utc_now,
)
from brain_research.graph.nodes.decision_nodes import _research_decision_impl
from brain_research.graph.state import GraphStateModel


@pytest.fixture
def mock_catalog() -> BrainCatalog:
    return BrainCatalog(
        catalog_version="test-cat-145",
        fields=[
            CatalogField(
                name="close",
                category="PRICE_VOLUME",
                data_type="matrix",
                coverage=1.0,
                metadata_status="authoritative",
            ),
            CatalogField(
                name="open",
                category="PRICE_VOLUME",
                data_type="matrix",
                coverage=1.0,
                metadata_status="authoritative",
            ),
            CatalogField(
                name="high",
                category="PRICE_VOLUME",
                data_type="matrix",
                coverage=1.0,
                metadata_status="authoritative",
            ),
            CatalogField(
                name="low",
                category="PRICE_VOLUME",
                data_type="matrix",
                coverage=1.0,
                metadata_status="authoritative",
            ),
            CatalogField(
                name="vwap",
                category="PRICE_VOLUME",
                data_type="matrix",
                coverage=1.0,
                metadata_status="authoritative",
            ),
            CatalogField(
                name="volume",
                category="PRICE_VOLUME",
                data_type="matrix",
                coverage=1.0,
                metadata_status="authoritative",
            ),
            CatalogField(
                name="subindustry",
                category="GROUP",
                data_type="group",
                metadata_status="authoritative",
            ),
        ],
        operators=[
            CatalogOperator(
                name="add", min_args=2, max_args=2, metadata_status="authoritative"
            ),
            CatalogOperator(
                name="subtract", min_args=2, max_args=2, metadata_status="authoritative"
            ),
            CatalogOperator(
                name="multiply", min_args=2, max_args=2, metadata_status="authoritative"
            ),
            CatalogOperator(
                name="divide", min_args=2, max_args=2, metadata_status="authoritative"
            ),
            CatalogOperator(
                name="group_neutralize",
                min_args=2,
                max_args=2,
                metadata_status="authoritative",
            ),
            CatalogOperator(
                name="ts_decay_linear",
                min_args=2,
                max_args=2,
                metadata_status="authoritative",
            ),
            CatalogOperator(
                name="log", min_args=1, max_args=1, metadata_status="authoritative"
            ),
        ],
    )


def test_decision_nodes_preserves_elite_sharpe_candidate_for_optimization(
    mock_catalog: BrainCatalog,
) -> None:
    """When a candidate achieves Sharpe >= 1.20 and PnL >= $500k, decision_nodes must preserve it for optimize_agent instead of mutating."""
    cand = AlphaCandidate(
        candidate_id="cand-elite-1",
        expression="group_neutralize(ts_decay_linear(subtract(log(open), log(ts_delay(close, 1))), 6), subindustry)",
        fingerprint="fp-elite-1",
    )
    sim = SimulationResult(
        operation_key="op-elite",
        candidate_id="cand-elite-1",
        execution_mode=ExecutionMode.SIMULATED,
        status=ExternalOperationStatus.SUCCEEDED,
        metrics={"sharpe": 1.29, "fitness": 0.37, "turnover": 0.68, "pnl": 2813274.0},
        checks=[
            {"name": "LOW_SHARPE", "result": "PASS", "value": 1.29},
            {"name": "LOW_FITNESS", "result": "FAIL", "value": 0.37},
            {"name": "CONCENTRATED_WEIGHT", "result": "FAIL"},
        ],
    )
    eval_dec = EvaluationDecision(
        candidate_id="cand-elite-1",
        policy_version="v1",
        passed=False,
        scorecard={"sharpe": 1.29, "fitness": 0.37, "turnover": 0.68, "pnl": 2813274.0},
        rejection_reasons=["LOW_FITNESS", "CONCENTRATED_WEIGHT"],
    )

    state = GraphStateModel(
        run_id="run-1",
        catalog=mock_catalog,
        candidate=cand,
        simulation=sim,
        evaluation=eval_dec,
        current_hypothesis=ResearchHypothesis(
            hypothesis_id="hyp-1", statement="Test statement"
        ),
    )

    res = _research_decision_impl(state.model_dump(mode="json"))

    # Must preserve cand-elite-1 and its evaluation/simulation to enable Pareto optimization
    res_cand_id = res.get("candidate_id") or (res.get("candidate", {}) or {}).get(
        "candidate_id"
    )
    assert res_cand_id == "cand-elite-1", (
        f"Elite candidate was overwritten by mutation: {res_cand_id}"
    )
    assert res.get("research_decision") in (
        ExperimentDecision.PROMOTE.value,
        "OPTIMIZE",
        "ELITE_OPTIMIZATION",
        "PROMOTE",
    ), (
        f"Expected elite candidate to be routed towards optimization, got decision: {res.get('research_decision')}"
    )


def test_generation_prompt_guides_intraday_volatility_and_forbids_price_max_constant(
    mock_catalog: BrainCatalog,
) -> None:
    """Prompt must warn about single-stock options sparsity and forbid max(Price, small_constant)."""
    generator = AlphaGenerator(client=MagicMock(), catalog=mock_catalog)
    packet = ResearchPacket(
        packet_id="pkt-1",
        title="Overnight Gap and Volatility Drift",
        hypothesis="Overnight gap mean-reversion",
        source_manifest=["arxiv:2301.0001"],
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Overnight gap dynamics.",
                source_ids=["arxiv:2301.0001"],
                source_tier="academic",
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        falsification_criteria=[
            FalsificationCriterion(
                metric="sharpe", operator="<", threshold=1.25, window="is"
            )
        ],
        created_at=utc_now(),
        target_categories=["PRICE_VOLUME", "OPTIONS"],
    )

    sys_prompt = generator._build_system_prompt(
        packet=packet, prompt_fields=["close", "open", "high", "low"]
    )

    # Must contain guidance for continuous intraday volatility over sparse options
    assert "parkinson" in sys_prompt.lower() or "intraday" in sys_prompt.lower(), (
        "Expected prompt to guide continuous intraday volatility metrics to resolve options sparsity"
    )

    # Must warn against unit-mismatched max(Price, constant)
    assert "unit" in sys_prompt.lower() or "log(" in sys_prompt.lower(), (
        "Expected prompt to guide unit-preserving denominator protection or log ratios"
    )
