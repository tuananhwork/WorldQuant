"""Liquidity tilt repairs LOW_SUB_UNIVERSE_SHARPE on strong alphas (ADR-219 amendment).

Evidence: 13 alphas at Sharpe 1.3-2.0 failed only LOW_SUB_UNIVERSE_SHARPE; LLM refinement
and optimizer children kept Sharpe but never cleared the check. Live: re-weighting toward
liquid names moved sub-universe Sharpe 0.72 -> 0.82 (limit 0.83) with rank(cap) and to 0.90
(limit 0.74, all IS checks passing) with power(rank(cap), 2).
"""

from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.application.optimizer import AlphaOptimizerEngine
from brain_research.domain.alpha import default_catalog
from brain_research.domain.ast.liquidity_tilt import (
    LIQUIDITY_TILT_CHECK,
    liquidity_tilt_variants,
)
from brain_research.domain.ast.parser import parse_fast_expr

BASE = "group_neutralize(rank(ts_mean(returns, 20)), subindustry)"


def _call(node: object) -> tuple[str, list[object]]:
    name = str(getattr(node, "value", "") or getattr(node, "name", "")).lower()
    return name, list(
        getattr(node, "children", None) or getattr(node, "args", None) or []
    )


def _tilt_field(variant: str) -> str:
    """Field the variant tilts by; asserts the variant is multiply(BASE, <tilt>)."""
    name, args = _call(parse_fast_expr(variant))
    assert name == "multiply" and len(args) == 2
    assert args[0].to_expr().replace(" ", "") == BASE.replace(" ", "")  # type: ignore[attr-defined]
    return _fields(args[1])[0]


def _fields(node: object) -> list[str]:
    if getattr(node, "kind", "") == "field":
        return [str(getattr(node, "value", "") or getattr(node, "name", ""))]
    return [f for child in _call(node)[1] for f in _fields(child)]


def test_tilts_keep_the_signal_and_weight_it_by_a_liquidity_field() -> None:
    variants = liquidity_tilt_variants(BASE, {"cap", "adv20"})

    assert len(variants) == 2
    assert {_tilt_field(v) for v in variants} == {"cap", "adv20"}


def test_tilts_only_use_fields_the_catalog_has() -> None:
    assert {_tilt_field(v) for v in liquidity_tilt_variants(BASE, {"adv20"})} == {
        "adv20"
    }
    assert liquidity_tilt_variants(BASE, set()) == []


def _engine() -> AlphaOptimizerEngine:
    modeler = MagicMock()
    modeler.refine_candidate_with_llm.return_value = []
    return AlphaOptimizerEngine(catalog=default_catalog(), modeler=modeler)


def test_optimizer_tries_tilts_first_when_the_sub_universe_check_fails() -> None:
    variants = _engine().generate_optimization_variants(
        BASE, failing_checks=[LIQUIDITY_TILT_CHECK], max_variants=4
    )

    assert {_tilt_field(v) for v in variants[:2]} == {"cap", "adv20"}


def test_optimizer_does_not_tilt_when_the_check_passes() -> None:
    variants = _engine().generate_optimization_variants(
        BASE, failing_checks=["LOW_SHARPE"], max_variants=4
    )

    assert not any(v.replace(" ", "").startswith("multiply(") for v in variants)


def test_optimize_node_simulates_the_tilts_and_still_the_llm_variant() -> None:
    from brain_research.domain.evaluation_submission import EvaluationPolicy
    from brain_research.domain.models import AlphaCandidate, CandidateExperiment
    from brain_research.domain.models_core import (
        ExecutionMode,
        ExternalOperationStatus,
    )
    from brain_research.domain.models_execution import (
        EvaluationDecision,
        SimulationResult,
    )
    from brain_research.domain.run_state import GraphStateModel
    from brain_research.graph.nodes.decision_promotion import _optimize_agent

    fresh = "group_neutralize(rank(ts_zscore(returns, 60)), subindustry)"

    def sim(cid: str, sharpe: float) -> SimulationResult:
        return SimulationResult(
            operation_key=f"op-{cid}",
            candidate_id=cid,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={"sharpe": sharpe, "fitness": 1.0, "turnover": 0.1},
        )

    parent = AlphaCandidate(candidate_id="cand-p", expression=BASE, fingerprint="fp-p")
    modeler = MagicMock()
    modeler.refine_candidate_with_llm.return_value = [
        AlphaCandidate(candidate_id="cand-f", expression=fresh, fingerprint="fp-f")
    ]
    engine = AlphaOptimizerEngine(
        catalog=default_catalog(), max_steps=1, modeler=modeler
    )
    browser = MagicMock()
    browser.simulate_batch.side_effect = AttributeError
    browser.simulate.side_effect = lambda req: sim(req.candidate_id, 1.0)
    state = GraphStateModel(
        run_id="run-tilt",
        candidate=parent,
        experiments=[
            CandidateExperiment(candidate=parent, simulation=sim("cand-p", 1.7))
        ],
        evaluation=EvaluationDecision(
            candidate_id="cand-p",
            policy_version="p",
            passed=False,
            scorecard={"sharpe": 1.7, "fitness": 1.05, "turnover": 0.15},
            rejection_reasons=[f"WQ_CHECK_FAILED:{LIQUIDITY_TILT_CHECK}"],
        ),
        simulation=sim("cand-p", 1.7),
        evaluation_policy=EvaluationPolicy(
            version="p", min_sharpe=1.25, min_fitness=1.0
        ),
        simulation_count=2,
    ).to_state()

    _optimize_agent(browser=browser, optimizer_engine=engine)(state)

    simulated = [c.args[0].expression for c in browser.simulate.call_args_list]
    assert {
        _tilt_field(v) for v in simulated if v.replace(" ", "").startswith("multiply(")
    } == {
        "cap",
        "adv20",
    }
    assert fresh.replace(" ", "") in [v.replace(" ", "") for v in simulated]
