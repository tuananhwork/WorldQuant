"""Unit tests for Self-Correlation Gate, Promising Candidate Refinement, and Cartography Prompting."""

from brain_research.application.generation import _build_cartography_feedback
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.cartography import FactorCartography, FactorTheme
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    CandidateStatus,
    EvaluationDecision,
    ExecutionMode,
    ExternalOperationStatus,
    HypothesisStatus,
    PolicySnapshot,
    ResearchHypothesis,
    RunStatus,
    SimulationResult,
)
from brain_research.graph.autonomous import _research_decision, _submit_preflight_full
from brain_research.graph.state import GraphStateModel, initial_state


def test_research_memory_self_correlation_tracking():
    memory = ResearchMemory()
    expr = "group_neutralize(ts_decay_linear(multiply(rank(open), rank(volume)), 6), subindustry)"
    memory.record_actual_correlation(
        expression=expr,
        max_correlation=0.9855,
        correlated_alpha_id="d5j3GP7E",
        fingerprint="fp-test-corr",
    )

    is_corr, max_corr, corr_id = memory.is_known_correlated(expr, threshold=0.70)
    assert is_corr is True
    assert max_corr == 1.0
    assert corr_id == "d5j3GP7E"

    # Test unknown expression
    is_corr_unknown, _, _ = memory.is_known_correlated("rank(close)", threshold=0.70)
    assert is_corr_unknown is False

    # Test non-exact structurally similar expression (AST similarity >= 0.70)
    # Different constant (e.g. 10 instead of 6) abstracts to CONST, having high AST similarity
    similar_expr = "group_neutralize(ts_decay_linear(multiply(rank(open), rank(volume)), 10), subindustry)"
    is_corr_sim, sim_corr_val, sim_corr_id = memory.is_known_correlated(similar_expr, threshold=0.70)
    assert is_corr_sim is True
    assert sim_corr_val == 0.9855
    assert sim_corr_id == "d5j3GP7E"


def test_submit_preflight_self_correlation_gate():
    compiler = ExpressionCompiler(default_catalog())
    expr = "group_neutralize(ts_decay_linear(divide(subtract(open, close), subtract(high, low)), 6), subindustry)"
    memory = ResearchMemory()
    memory.record_actual_correlation(
        expression=expr,
        max_correlation=0.9855,
        correlated_alpha_id="d5j3GP7E",
    )

    candidate = compiler.compile(candidate_id="cand-gate-1", expression=expr)
    state = initial_state(
        run_id="run-gate-test",
        candidate=candidate,
        policy=PolicySnapshot(
            version="policy-v1",
            submit_contract_verified=True,
            autonomous_submit_enabled=True,
        ),
    )
    model = GraphStateModel.from_state(state)
    model.research_memory = memory.model_dump(mode="json")
    model.evaluation = EvaluationDecision(
        candidate_id="cand-gate-1",
        policy_version="v1",
        passed=True,
    )
    model.simulation = SimulationResult(
        operation_key="sim-gate-1",
        candidate_id="cand-gate-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.5, "fitness": 1.1},
        alpha_id="alpha-gate-1",
    )

    out_state = _submit_preflight_full(model.to_state())
    assert out_state["status"] == RunStatus.BLOCKED.value
    assert any(
        e.get("event_type") == "SUBMISSION_BLOCKED"
        and e.get("payload", {}).get("reason") == "KNOWN_SELF_CORRELATION_PRECHECK"
        for e in out_state.get("audit_events", [])
    )


def test_promising_candidate_local_refinement_loop():
    compiler = ExpressionCompiler(default_catalog())
    expr = "group_neutralize(ts_decay_linear(divide(subtract(open, close), subtract(high, low)), 8), subindustry)"
    candidate = compiler.compile(
        candidate_id="cand-promising-1",
        expression=expr,
    )
    candidate = candidate.model_copy(update={"status": CandidateStatus.EVALUATED})
    state = initial_state(
        run_id="run-promising-test",
        candidate=candidate,
    )
    model = GraphStateModel.from_state(state)
    model.current_hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-promising-1",
        goal_id="goal-1",
        title="Test Promising",
        statement="Test intraday reversal with volume weighting",
        status=HypothesisStatus.ACTIVE,
    )
    model.simulation = SimulationResult(
        operation_key="sim-prom-1",
        candidate_id="cand-promising-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.5, "fitness": 0.85, "turnover": 0.28},
    )
    model.evaluation = EvaluationDecision(
        candidate_id="cand-promising-1",
        policy_version="v1",
        passed=False,
        rejection_reasons=["LOW_FITNESS"],
    )

    out_state = _research_decision(model.to_state())
    assert out_state["research_decision"] == "MUTATE_CANDIDATE"
    assert out_state["next_candidate_queued"] is True
    assert out_state["candidate"]["expression"] != expr
    assert out_state["candidate"]["expression"] != expr


def test_cartography_feedback_formatting():
    cart = FactorCartography()
    for _ in range(20):
        cart.record_experiment(
            FactorTheme.PRICE_MOMENTUM_REVERSAL,
            passed=False,
            rejection_reasons=["SELF_CORRELATION"],
        )
    cart.record_experiment(
        FactorTheme.VOLUME_LIQUIDITY, passed=True, fields_used=["volume", "adv20"]
    )

    feedback = _build_cartography_feedback(cart)
    assert "PRICE_MOMENTUM_REVERSAL" in feedback
    assert "volume" in feedback


def test_core_prompt_fields_and_field_mapping():
    from datetime import datetime, timezone

    from brain_research.application.generation import (
        CORE_PROMPT_FIELDS,
        FIELD_MAPPINGS,
        _select_prompt_fields,
    )
    from brain_research.domain.models import ResearchClaim, ResearchPacket

    assert len(CORE_PROMPT_FIELDS) > 0
    assert "fcf" in CORE_PROMPT_FIELDS or "free_cash_flow" in CORE_PROMPT_FIELDS
    assert FIELD_MAPPINGS.get("free_cash_flow") == "fcf"

    compiler = ExpressionCompiler(default_catalog())
    packet = ResearchPacket(
        packet_id="pkt-fields",
        source_manifest=["s1"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                text="Test free_cash_flow and momentum",
                source_ids=["s1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Free cash flow yield alpha",
        created_at=datetime.now(timezone.utc),
    )

    selected = _select_prompt_fields(compiler.catalog, packet)
    assert "fcf" in selected
    assert "close" in selected


def test_catalog_field_metadata_prompt_is_bounded_and_selected():
    from brain_research.application.generation import _format_prompt_fields
    from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator
    catalog = BrainCatalog(catalog_version="test", fields=[
        CatalogField(name="close", category="price", data_type="float", description="Closing price", recommended_operators=["rank", "ts_rank"]),
        CatalogField(name="secret", category="private", description="do not send"),
    ], operators=[CatalogOperator(name="rank", min_args=1, max_args=1)])
    rendered = _format_prompt_fields(catalog, ["close"])
    assert rendered == "close [category=price, type=float, operators=rank|ts_rank, description=Closing price]"
    assert "secret" not in rendered and "123.45" not in rendered


def test_catalog_field_prompt_includes_scope_and_dataset_metadata():
    from brain_research.application.generation import _format_prompt_fields
    from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator

    catalog = BrainCatalog(
        catalog_version="rich-metadata",
        fields=[CatalogField(
            name="short_interest",
            category="NEWS",
            data_type="matrix",
            unit="ratio",
            dataset_id="short-lending-v2",
            subcategory="securities_lending",
            region="USA",
            delay=1,
            universe="TOP3000",
            coverage=0.87,
            date_coverage=0.92,
            is_event=False,
            recommended_operators=["rank"],
        )],
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )

    rendered = _format_prompt_fields(catalog, ["short_interest"])

    assert "dataset=short-lending-v2" in rendered
    assert "subcategory=securities_lending" in rendered
    assert "region=USA" in rendered
    assert "delay=1" in rendered
    assert "universe=TOP3000" in rendered
    assert "coverage=0.87" in rendered
    assert "date_coverage=0.92" in rendered
    assert "unit=ratio" in rendered
    assert "operators=rank" in rendered


def test_catalog_field_metadata_normalizes_missing_and_malformed_values():
    from brain_research.adapters.direct_api import _field_specs
    fields = _field_specs({"data": [{"name": "close", "category": {"raw": "x"}, "description": 7, "type": "float", "operators": ["rank", 3]}]})
    assert fields[0].name == "close"
    assert fields[0].category == "PRICE_VOLUME"
    assert bool(fields[0].description)
    assert fields[0].data_type == "float"
    assert fields[0].recommended_operators == ["rank"]


def test_known_correlation_prompt_feedback():
    from brain_research.application.generation import (
        _build_cartography_feedback,
        _build_correlation_feedback,
    )
    from brain_research.domain.memory import ResearchMemory

    memory = ResearchMemory()
    expr = "group_neutralize(ts_decay_linear(rank(close), 5), subindustry)"
    memory.record_actual_correlation(
        expression=expr,
        max_correlation=0.95,
        correlated_alpha_id="alpha-123",
    )

    feedback = _build_correlation_feedback(memory)
    assert "Known High Self-Correlation Directives" in feedback
    assert "group_neutralize(ts_decay_linear(rank(...)))" in feedback
    assert "alpha-123" in feedback

    cart_feedback = _build_cartography_feedback(
        None, known_correlations=memory.known_correlations
    )
    assert "group_neutralize(ts_decay_linear(rank(...)))" in cart_feedback
