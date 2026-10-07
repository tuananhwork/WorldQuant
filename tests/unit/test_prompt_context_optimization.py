from brain_research.application.analysis import AlphaDiagnosticEngine
from brain_research.application.manager import ResearchOpportunityEngine
from brain_research.config import Settings
from brain_research.domain.transformations import is_denominator_stabilized


def test_is_denominator_stabilized_flexible_epsilon():
    # AC-6: Positive float epsilons must be recognized as stabilized
    assert is_denominator_stabilized("max(abs(volatility), 0.05)") is True
    assert is_denominator_stabilized("add(abs(risk), 0.02)") is True
    assert is_denominator_stabilized("add(risk, 1.0)") is True
    assert is_denominator_stabilized("max(risk, 0.005)") is True
    assert (
        is_denominator_stabilized("max(group_rank(unsystematic_risk, industry), 0.05)")
        is True
    )

    # Negative / unconstrained must remain False
    assert is_denominator_stabilized("raw_unbounded_field") is False
    assert is_denominator_stabilized("0") is False
    assert is_denominator_stabilized("0.0") is False


def test_circuit_breaker_rollback_ceiling_defaults():
    # AC-2: Rollback ceilings can be customized via config to prevent deadlocks
    from brain_research.domain.models import AlphaCandidate, CandidateExperiment
    from brain_research.graph.nodes.decision_nodes import (
        compute_adaptive_rollback_ceiling,
    )

    cand = AlphaCandidate(
        candidate_id="c-test", expression="rank(close)", fingerprint="fp-test"
    )
    exp = CandidateExperiment(
        candidate=cand, metrics={"sharpe": 0.70, "pnl": 1_200_000.0}
    )

    # Default moderate ceiling is 5
    default_settings = Settings()
    assert compute_adaptive_rollback_ceiling(exp, default_settings) == 5

    # Reduced via config (Khắc phục 2)
    custom_settings = Settings(circuit_breaker_rollback_ceiling_moderate=2)
    assert compute_adaptive_rollback_ceiling(exp, custom_settings) == 2


def test_analysis_does_not_mark_root_expression_as_denominator():
    # AC-1: Outer wrapper containing division must NOT be marked as toxic denominator
    engine = AlphaDiagnosticEngine()
    expr = "group_neutralize(ts_decay_linear(divide(close, max(abs(returns), 0.001)), 10), industry)"
    metrics = {"sharpe": -0.5, "turnover": 0.15, "drawdown": 0.40}
    attributions, fault_culprit, fault_reason, root_cause, prescription = (
        engine.attribute_faults(
            expression=expr,
            metrics=metrics,
            failure_modes=["HIGH_DRAWDOWN"],
        )
    )
    # The fault culprit must NOT be the root group_neutralize expression!
    assert "group_neutralize" not in (fault_culprit or "")
    for attr in attributions:
        if attr.component_expression.startswith("group_neutralize"):
            assert attr.role != "Noise / Toxic Denominator"
            assert attr.fault_reason != "UNSTABLE_DENOMINATOR"


def test_manager_opportunity_engine_uses_valid_dataset_categories():
    # AC-4 (updated for Phase 1 refactor): discover_and_rank() must produce opportunities
    # with valid WQ Brain dataset categories only.
    # DYNAMIC_THEME_TEMPLATES has been removed (Phase 1 refactor).
    from brain_research.domain.cartography import FactorCartography
    from brain_research.domain.memory import ResearchMemory

    assert not hasattr(ResearchOpportunityEngine, "DYNAMIC_THEME_TEMPLATES"), (
        "DYNAMIC_THEME_TEMPLATES must be removed (Phase 1 refactor)."
    )

    # Valid dataset categories from datasets.json
    allowed_categories = {
        "fundamental", "analyst", "news", "pv", "model", "option", "socialmedia",
        # Also accept legacy WQ Brain display names in case catalog supplies them
        "Fundamental", "Analyst", "News", "Price Volume", "Model", "Option", "Social Media",
    }
    engine = ResearchOpportunityEngine()
    cartography = FactorCartography()
    memory = ResearchMemory()
    opps = engine.discover_and_rank(cartography=cartography, memory=memory)
    for opp in opps:
        for c in (opp.target_categories or []):
            assert c in allowed_categories, (
                f"Invalid category '{c}' in opportunity for theme {opp.theme}. "
                f"Must be a valid WQ Brain dataset category."
            )


def test_syntax_repair_response_schema():
    # AC-3: Lightweight SyntaxRepairResponse schema exists
    from brain_research.domain.alpha import SyntaxRepairResponse

    repair = SyntaxRepairResponse(
        expression="group_neutralize(close, industry)",
    )
    assert repair.expression == "group_neutralize(close, industry)"


def test_deduplicate_failed_checks_and_cues():
    # AC-5: Deduplicate redundant check codes and remove meaningless string diagnostic messages
    from brain_research.graph.nodes.decision_nodes import (
        _extract_failed_checks_and_cues,
    )

    scorecard = {
        "is_sharpe": -0.36,
        "is_fitness": -0.11,
        "is_turnover": 0.22,
        "long_count": 20,
        "short_count": 25,
    }
    rejection_reasons = [
        "LOW_SHARPE",
        "THRESHOLD_FAILED:sharpe",
        "WQ_CHECK_FAILED:LOW_SHARPE",
        "LOW_FITNESS",
        "THRESHOLD_FAILED:fitness",
        "WQ_CHECK_FAILED:LOW_FITNESS",
        "CONCENTRATED_WEIGHT",
        "WQ_CHECK_FAILED:CONCENTRATED_WEIGHT",
    ]
    cues = _extract_failed_checks_and_cues(scorecard, rejection_reasons)

    # Check that root reasons are not triplicated
    assert len(cues) <= 4
    # No items with "FAIL" as observed_value
    for c in cues:
        assert c["observed_value"] != "FAIL"
        assert any(
            term in c["check_name"]
            for term in ("SHARPE", "FITNESS", "CONCENTRATED_WEIGHT", "TURNOVER")
        )
