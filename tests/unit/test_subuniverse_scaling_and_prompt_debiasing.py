from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.context_compiler import (
    build_abstract_operator_grammar_and_intuition,
)
from brain_research.application.dynamic_diagnostic import build_simulation_diagnostics
from brain_research.application.evaluator import LocalCorrelationProxy
from brain_research.application.generation import ABSTRACT_MATH_PRIMITIVES
from brain_research.domain.evaluation import EvaluationPolicy
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateEvaluation,
    CandidateSimulation,
    DiagnosticCategory,
    ResearchHypothesis,
)


def test_abstract_math_primitives_contains_subuniverse_scaling():
    """Verify ABSTRACT_MATH_PRIMITIVES contains qualitative sub-universe robustness without formula priming."""
    assert "Sub-Universe Robustness & Anti-Size Bias" in ABSTRACT_MATH_PRIMITIVES
    assert (
        "Ensure alpha signal variance does not concentrate solely on large-cap stocks"
        in ABSTRACT_MATH_PRIMITIVES
    )
    assert "0.75 * sqrt" not in ABSTRACT_MATH_PRIMITIVES
    assert (
        "size-inverting transformations on market capitalization"
        in ABSTRACT_MATH_PRIMITIVES
    )


def test_abstract_operator_grammar_contains_no_magic_numbers():
    """Verify build_abstract_operator_grammar_and_intuition contains no hardcoded magic numbers or prescriptive operators."""
    guidance = build_abstract_operator_grammar_and_intuition()
    assert "<0.30" not in guidance
    assert "5 to 20 days" not in guidance
    assert "(such as ts_decay_linear with lookbacks of 5 to 20 days)" not in guidance


def test_near_miss_diagnostic_is_non_prescriptive():
    """Verify dynamic diagnostic for near-miss fitness does not prescribe fixed operator scaling multipliers."""
    scorecard = {"sharpe": 1.75, "fitness": 0.85, "turnover": 0.35, "margin": 0.0004}
    checks = [{"name": "LOW_FITNESS", "result": "FAIL"}]
    diags = build_simulation_diagnostics(checks=checks, scorecard=scorecard)
    near_miss_diag = next(
        (
            d
            for d in diags
            if d.category == DiagnosticCategory.NEAR_MISS_FITNESS_TURNOVER_CHURN
        ),
        None,
    )
    assert near_miss_diag is not None
    assert "1.75x" not in near_miss_diag.summary
    assert "1.75x" not in str(
        near_miss_diag.quantitative_evidence.get("actionable_prescription", "")
    )


def test_alpha_agent_refinement_prompt_dynamic_policy_injection():
    """Verify AlphaAgent dynamically injects custom policy thresholds into prompt without hardcoding 0.07 or 1.0."""
    agent = AlphaAgent()
    cand = AlphaCandidate(
        candidate_id="cand-001",
        expression="rank(close)",
        hypothesis_id="hyp-001",
        fingerprint="fp-001",
    )
    sim = CandidateSimulation(
        candidate_id="cand-001",
        operation_key="op-001",
        status="SUCCEEDED",
        execution_mode="SIMULATED",
        metrics={
            "sharpe": 1.80,
            "fitness": 0.88,
            "turnover": 0.28,
            "margin": 0.0006,
            "pnl": 500000,
            "returns": 0.12,
        },
    )
    eval_res = CandidateEvaluation(
        candidate_id="cand-001",
        policy_version="v1",
        passed=False,
    )
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-001",
        statement="Test hypothesis",
        rationale="Test rationale",
        category="MOMENTUM",
    )
    custom_policy = EvaluationPolicy(
        version="custom-v1",
        min_fitness=1.35,
        min_sharpe=2.10,
    )
    sys_prompt, user_prompt = agent._build_refinement_prompt(
        candidate=cand,
        simulation=sim,
        evaluation=eval_res,
        failed_checks=[{"name": "LOW_FITNESS", "result": "FAIL"}],
        hypothesis=hyp,
        policy=custom_policy,
    )
    assert "Fitness >= 1.35" in user_prompt or "1.35" in user_prompt
    assert "(|Returns| >= 0.07)" not in sys_prompt
    assert "15-20 days" not in user_prompt
    assert "TO 1-8%" not in user_prompt


def test_local_correlation_proxy_supports_sharpe_upgrade_exception():
    """Verify LocalCorrelationProxy allows correlation >= 0.70 when candidate Sharpe is >= +10% over correlated alpha."""
    proxy = LocalCorrelationProxy()
    # Register an OS Alpha with daily PnL and Sharpe
    os_alpha_id = "alpha-os-001"
    daily_pnl = {f"2024-01-{i:02d}": 100.0 * i for i in range(1, 21)}
    proxy.register_os_daily_pnl(os_alpha_id, daily_pnl)
    proxy.register_os_sharpe(os_alpha_id, 2.00)

    # Candidate has identical (or very high) correlation PnL (corr ~ 1.0)
    candidate_pnl = {f"2024-01-{i:02d}": 150.0 * i for i in range(1, 21)}

    # Without Sharpe or with lower Sharpe (Sharpe 2.10 < 2.20 = 1.10 * 2.00), it fails
    is_pass_low, corr_low, corr_id = proxy.check_candidate_correlation(
        candidate_pnl, threshold=0.70, candidate_sharpe=2.10
    )
    assert is_pass_low is False
    assert corr_low > 0.95
    assert corr_id == os_alpha_id

    # With Sharpe >= 1.10 * 2.00 = 2.20 (e.g. Sharpe 2.30), it qualifies for upgrade exception
    is_pass_upgraded, corr_upgraded, corr_id_upgraded = (
        proxy.check_candidate_correlation(
            candidate_pnl, threshold=0.70, candidate_sharpe=2.30
        )
    )
    assert is_pass_upgraded is True
    assert corr_upgraded > 0.95
    assert corr_id_upgraded == os_alpha_id
