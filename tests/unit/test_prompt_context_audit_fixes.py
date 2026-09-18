"""Unit tests for the 5 findings identified in audit report audit_prompt_context_run_dd4c80b6.md."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.agents.alpha_agent import FUNDAMENTAL_TAXONOMY as AA_TAXONOMY
from brain_research.application.analysis import ExperimentAnalyzer
from brain_research.application.context_compiler import extract_academic_math_context
from brain_research.application.generation import (
    FUNDAMENTAL_TAXONOMY as GEN_TAXONOMY,
)
from brain_research.application.generation import (
    AlphaGenerator,
)
from brain_research.application.research import ResearchPacketBuilder
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    CanonicalHypothesisCard,
    HypothesisStatus,
    ResearchHypothesis,
)
from brain_research.domain.research import SourceArtifact
from brain_research.graph.nodes.hypothesis_nodes import (
    _enforce_hypothesis_intent_feasibility,
)

# ---------------------------------------------------------------------------
# Finding 1 Tests: Eliminate hardcoded sample formulas from prompts & taxonomy
# ---------------------------------------------------------------------------

def test_extract_academic_math_context_no_hardcoded_formulas() -> None:
    """Finding 1: Ensure extract_academic_math_context has no static hardcoded formulas."""
    class DummyPacket:
        mechanism = "Downside semivariance and macro yield curve steepening with analyst revision"
        hypothesis = "Test hypothesis"
        conditioning = []
        claims = []

    context = extract_academic_math_context(DummyPacket())
    # Should not contain hardcoded concrete sample formula strings
    assert "ts_std_dev(min(returns, 0), window)" not in context
    assert "divide(ebitda, add(abs(enterprise_value), 1e-4))" not in context
    assert "ts_delta(yield_curve_slope, 20)" not in context
    assert "ts_step(eps_revision_consensus, 5)" not in context
    # Should contain generic quantitative mechanism directives / signatures
    assert "ACADEMIC MATHEMATICAL FORMULAS & QUANTITATIVE OPERATORS:" in context


def test_fundamental_taxonomy_uses_generic_signatures() -> None:
    """Finding 1: Ensure FUNDAMENTAL_TAXONOMY uses generic templates, not hardcoded field formulas."""
    for category in ["leverage_assets", "cashflow_profit", "efficiency_turnover"]:
        assert category in GEN_TAXONOMY
        assert category in AA_TAXONOMY
        for formula in GEN_TAXONOMY[category]:
            assert "divide(liabilities, add(abs(assets), 0.001))" not in formula
            assert "divide(ebitda, add(abs(assets), 0.001))" not in formula


# ---------------------------------------------------------------------------
# Finding 2 Tests: Mutation prompts suggest non-linear interaction terms
# ---------------------------------------------------------------------------

def test_mutation_directives_suggest_nonlinear_transformations() -> None:
    """Finding 2: Ensure mutation telemetry suggests non-linear interactions for Sharpe near 0.85-0.87."""
    catalog = default_catalog()
    client = MagicMock()
    generator = AlphaGenerator(client=client, catalog=catalog)

    parent_exp = CandidateExperiment(
        experiment_id="exp-stuck-087",
        candidate=AlphaCandidate(candidate_id="cand-087", expression="add(rank(sales_estimate_average), rank(snt_buzz_ret))", fingerprint="a" * 64),
        metrics={"sharpe": 0.87, "turnover": 0.20, "fitness": 0.52},
        rejection_reasons=["THRESHOLD_FAILED:sharpe"],
    )

    telemetry = generator._build_parent_telemetry(
        parent_candidate=parent_exp,
        policy=None,
    )
    assert any(term in telemetry.lower() for term in ["signed_power", "ts_zscore", "multiply", "non-linear", "volatility ratio", "volatility scale ratio"])


# ---------------------------------------------------------------------------
# Finding 3 Tests: Feasibility Gate in hypothesis_agent
# ---------------------------------------------------------------------------

def test_hypothesis_feasibility_gate_filters_unresolvable_intents() -> None:
    """Finding 3: Ensure Feasibility Gate replaces/filters unresolvable required_intents."""
    catalog = default_catalog()
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-feas-1",
        statement="Test hypothesis statement for feasibility gate",
        status=HypothesisStatus.ACTIVE,
    )

    card = CanonicalHypothesisCard.from_hypothesis(hyp).model_copy(
        update={"required_intents": ["returns", "invalid_intent_xyz_123"]}
    )

    reconciled_card = _enforce_hypothesis_intent_feasibility(card, catalog)

    # 100% of required_intents in output card must resolve in catalog
    assert "invalid_intent_xyz_123" not in reconciled_card.required_intents
    assert len(reconciled_card.required_intents) > 0


# ---------------------------------------------------------------------------
# Finding 4 Tests: ResearchPacketBuilder populates title, abstract, target_categories
# ---------------------------------------------------------------------------

def test_research_packet_builder_populates_title_abstract_categories() -> None:
    """Finding 4: Ensure ResearchPacketBuilder cleanly populates title, abstract, and target_categories."""
    builder = ResearchPacketBuilder()
    now = datetime.now(timezone.utc)
    sha = "a" * 64
    artifact = SourceArtifact(
        source_id="src-1",
        uri="https://arxiv.org/abs/2609.12345",
        text="Study on momentum and sentiment anomaly in equity returns.",
        sha256=sha,
        tier="academic-paper",
        retrieved_at=now,
        content_type="text/plain",
        byte_size=100,
    )

    packet = builder.build(
        artifacts=[artifact],
        hypothesis="Momentum and news sentiment interaction",
    )

    assert packet.title is not None
    assert len(packet.title) > 0
    assert packet.abstract is not None
    assert len(packet.abstract) > 0
    assert packet.mechanism is not None
    assert len(packet.target_categories) > 0


# ---------------------------------------------------------------------------
# Finding 5 Tests: Synthesis Reflection reports only active unresolved rejection reasons
# ---------------------------------------------------------------------------

def test_synthesis_reflection_reports_only_active_unresolved_rejections() -> None:
    """Finding 5: Ensure synthesis reflection reports active unresolved rejection reasons from latest candidate."""
    analyzer = ExperimentAnalyzer()

    exp1 = CandidateExperiment(
        experiment_id="exp-1",
        candidate=AlphaCandidate(candidate_id="c1", expression="rank(sales_estimate_average)", fingerprint="a" * 64),
        metrics={"sharpe": 0.13, "turnover": 0.23, "fitness": 0.03},
        rejection_reasons=["LOW_SHARPE", "LOW_SUB_UNIVERSE_SHARPE"],
    )

    exp5 = CandidateExperiment(
        experiment_id="exp-5",
        candidate=AlphaCandidate(candidate_id="c5", expression="add(rank(sales_estimate_average), rank(snt_buzz_ret))", fingerprint="b" * 64),
        metrics={"sharpe": 0.87, "turnover": 0.19, "fitness": 0.52},
        rejection_reasons=["THRESHOLD_FAILED:sharpe"],
    )

    active_failures = analyzer._get_unresolved_failure_reasons([exp1, exp5])

    assert "LOW_SUB_UNIVERSE_SHARPE" not in active_failures
    assert "THRESHOLD_FAILED:sharpe" in active_failures
