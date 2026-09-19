"""Unit tests for Field Quarantine & Automated Alpha Inversion.

Covers:
- Dynamic Field Quarantine & Data Sparsity Defense:
  - quarantined_fields in GraphState and GraphStateModel
  - Auto-quarantine on CONCENTRATED_WEIGHT, WEIGHT_CONCENTRATION, ZERO_DIVISION, NAN
  - Exclusion of quarantined_fields in generation._select_prompt_fields
  - ASTValidator blocking direct ts_zscore over sparse derivative fields
- Automated Alpha Inversion Gate:
  - Activation when sharpe <= -0.75, broad coverage (longCount >= 300, shortCount >= 300), turnover <= 0.70
  - Inverted expression multiply(-1.0, expr) and lineage marking "automated_inversion"
  - Inverted candidate pushed to front of candidate_queue with highest priority
  - Non-activation on narrow coverage (e.g. 9 stocks)
  - Non-activation on high turnover (> 0.70) or when already inverted (no ping-pong)
"""

from __future__ import annotations

from brain_research.application.ast_validator import (
    StrictAstPreflightValidator,
)
from brain_research.application.generation import _select_prompt_fields
from brain_research.domain.alpha import (
    BrainCatalog,
    CatalogField,
    default_catalog,
)
from brain_research.domain.evaluation import DiagnosticReport
from brain_research.domain.models import (
    AlphaCandidate,
    EvaluationDecision,
    ExecutionMode,
    ExperimentDecision,
    ExternalOperationStatus,
    ResearchPacket,
    RunStatus,
    SimulationResult,
)
from brain_research.graph.nodes.common import (
    _alpha_inversion_is_warranted,
    extract_quarantine_culprits,
)
from brain_research.graph.nodes.decision_nodes import _research_decision_impl
from brain_research.graph.state import GraphStateModel, initial_state

# =========================================================================
# 1. Dynamic Field Quarantine & Data Sparsity Defense Tests
# =========================================================================


def test_graph_state_has_quarantined_fields() -> None:
    """GraphState and GraphStateModel must support quarantined_fields defaulting to []."""
    state = initial_state()
    assert "quarantined_fields" in state or hasattr(GraphStateModel.from_state(state), "quarantined_fields")
    model = GraphStateModel.from_state(state)
    assert model.quarantined_fields == []

    # Verify custom quarantined_fields roundtrip
    custom_state = initial_state()
    custom_state["quarantined_fields"] = ["analyst_revision_rank_derivative", "bad_field"]
    custom_model = GraphStateModel.from_state(custom_state)
    assert custom_model.quarantined_fields == ["analyst_revision_rank_derivative", "bad_field"]
    dumped = custom_model.to_state()
    assert "quarantined_fields" in dumped
    assert "analyst_revision_rank_derivative" in dumped["quarantined_fields"]


def test_extract_quarantine_culprits_from_expression_and_diagnostic() -> None:
    """extract_quarantine_culprits should identify sparse/derivative fields and fault_culprit."""
    # From expression with derivative field
    culprits_expr = extract_quarantine_culprits(
        expression="ts_zscore(analyst_revision_rank_derivative, 20)",
    )
    assert "analyst_revision_rank_derivative" in culprits_expr

    # From diagnostic report fault_culprit
    culprits_diag = extract_quarantine_culprits(
        expression="rank(close)",
        fault_culprit="pv13_sparse_ratio",
    )
    assert "pv13_sparse_ratio" in culprits_diag

    # Standard price/volume fields should not be quarantined
    safe_culprits = extract_quarantine_culprits(expression="rank(close)")
    assert "close" not in safe_culprits


def test_auto_quarantine_on_concentrated_weight_in_decision() -> None:
    """When a candidate fails with CONCENTRATED_WEIGHT, culprit fields are quarantined."""
    candidate = AlphaCandidate(
        candidate_id="cand-conc-01",
        expression="rank(analyst_revision_rank_derivative)",
        fingerprint="fp-conc-01",
    )
    sim = SimulationResult(
        operation_key="op-conc-01",
        candidate_id=candidate.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 0.10, "turnover": 0.20, "pnl": 50000.0},
        checks=[{"name": "CONCENTRATED_WEIGHT", "result": "FAIL"}],
    )
    eval_dec = EvaluationDecision(
        candidate_id=candidate.candidate_id,
        policy_version="policy-test",
        passed=False,
        scorecard={"sharpe": 0.10, "fitness": 0.10},
        rejection_reasons=["CONCENTRATED_WEIGHT"],
    )
    diag_rep = DiagnosticReport(
        candidate_id=candidate.candidate_id,
        expression=candidate.expression,
        fault_culprit="analyst_revision_rank_derivative",
        root_cause_attribution="Discrete step-variance in analyst revisions caused portfolio weight concentration",
    )
    model = GraphStateModel(
        run_id="run-quarantine-01",
        candidate=candidate,
        simulation=sim,
        evaluation=eval_dec,
        diagnostic_report=diag_rep,
        status=RunStatus.RUNNING,
    )

    out = _research_decision_impl(model.to_state())
    assert "quarantined_fields" in out
    assert "analyst_revision_rank_derivative" in out["quarantined_fields"]

    # Check that FIELD_QUARANTINED audit event was recorded
    events = out.get("audit_events", [])
    quarantine_events = [e for e in events if (e.get("event_type") if isinstance(e, dict) else getattr(e, "event_type", None)) == "FIELD_QUARANTINED"]
    assert len(quarantine_events) >= 1
    assert quarantine_events[0].get("quarantined_field") == "analyst_revision_rank_derivative" or quarantine_events[0].get("payload", {}).get("quarantined_field") == "analyst_revision_rank_derivative"


def test_auto_quarantine_on_zero_division_nan_in_decision() -> None:
    """When a candidate fails with ZERO_DIVISION or NAN, culprit fields are quarantined."""
    candidate = AlphaCandidate(
        candidate_id="cand-nan-01",
        expression="divide(close, pv13_debt_diff)",
        fingerprint="fp-nan-01",
    )
    sim = SimulationResult(
        operation_key="op-nan-01",
        candidate_id=candidate.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 0.0, "turnover": 0.0},
    )
    eval_dec = EvaluationDecision(
        candidate_id=candidate.candidate_id,
        policy_version="policy-test",
        passed=False,
        scorecard={"sharpe": 0.0},
        rejection_reasons=["ZERO_DIVISION_NAN_VALUES"],
    )
    model = GraphStateModel(
        run_id="run-quarantine-02",
        candidate=candidate,
        simulation=sim,
        evaluation=eval_dec,
        status=RunStatus.RUNNING,
    )

    out = _research_decision_impl(model.to_state())
    assert "quarantined_fields" in out
    assert "pv13_debt_diff" in out["quarantined_fields"]


def test_select_prompt_fields_excludes_quarantined_fields() -> None:
    """_select_prompt_fields strictly excludes all fields in quarantined_fields."""
    from datetime import datetime, timezone

    from brain_research.domain.models import ResearchClaim

    base_cat = default_catalog()
    catalog = BrainCatalog(
        catalog_version="v1",
        operators=base_cat.operators,
        fields=[
            CatalogField(name="open", data_type="float", category="price"),
            CatalogField(name="close", data_type="float", category="price"),
            CatalogField(name="volume", data_type="float", category="volume"),
            CatalogField(name="analyst_revision_rank_derivative", data_type="float", category="analyst"),
            CatalogField(name="roe", data_type="float", category="fundamental"),
            CatalogField(name="fcf", data_type="float", category="fundamental"),
        ],
    )
    claim = ResearchClaim(
        claim_id="claim-q-1",
        text="Analyst estimate revisions and fundamental momentum",
        source_ids=["src-1"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )
    packet = ResearchPacket(
        packet_id="pkt-quarantine-test",
        source_manifest=["src-1"],
        claims=[claim],
        hypothesis="Analyst revisions signal",
        target_categories=["analyst", "fundamental", "price"],
        target_field_keywords=["analyst", "revision", "rank"],
        created_at=datetime.now(timezone.utc),
    )

    # When no quarantine, analyst_revision_rank_derivative may be selected
    fields_no_quarantine = _select_prompt_fields(
        catalog=catalog,
        packet=packet,
        max_fields=10,
    )

    # When quarantined, analyst_revision_rank_derivative MUST NOT be selected
    fields_with_quarantine = _select_prompt_fields(
        catalog=catalog,
        packet=packet,
        max_fields=10,
        quarantined_fields=["analyst_revision_rank_derivative"],
    )

    assert "analyst_revision_rank_derivative" not in fields_with_quarantine
    if "analyst_revision_rank_derivative" in fields_no_quarantine:
        assert "analyst_revision_rank_derivative" not in fields_with_quarantine


def test_ast_validator_blocks_direct_derivative_zscore() -> None:
    """StrictAstPreflightValidator blocks ts_zscore applied directly on sparse/derivative fields."""
    base_cat = default_catalog()
    custom_catalog = BrainCatalog(
        catalog_version="v1",
        operators=base_cat.operators,
        fields=list(base_cat.fields) + [
            CatalogField(name="analyst_revision_rank_derivative", data_type="float", category="analyst", unit="dimensionless"),
            CatalogField(name="price_diff", data_type="float", category="price", unit="dimensionless"),
            CatalogField(name="fcf_change", data_type="float", category="fundamental", unit="dimensionless"),
        ],
    )
    validator = StrictAstPreflightValidator(custom_catalog)

    # Direct ts_zscore over derivative / diff / change fields MUST fail
    valid1, errs1 = validator.validate_expression("ts_zscore(analyst_revision_rank_derivative, 20)")
    assert not valid1
    assert any("SPARSE_DERIVATIVE_ZSCORE" in e for e in errs1)

    valid2, errs2 = validator.validate_expression("ts_zscore(price_diff, 10)")
    assert not valid2
    assert any("SPARSE_DERIVATIVE_ZSCORE" in e for e in errs2)

    valid3, errs3 = validator.validate_expression("ts_zscore(fcf_change, 5)")
    assert not valid3
    assert any("SPARSE_DERIVATIVE_ZSCORE" in e for e in errs3)

    # Safe transformations (ts_rank, smoothing with ts_decay_linear, regularized add) MUST pass
    valid4, errs4 = validator.validate_expression("ts_rank(analyst_revision_rank_derivative, 20)")
    assert valid4, f"Unexpected failure: {errs4}"

    valid5, errs5 = validator.validate_expression("ts_zscore(ts_decay_linear(analyst_revision_rank_derivative, 5), 20)")
    assert valid5, f"Unexpected failure: {errs5}"

    valid6, errs6 = validator.validate_expression("ts_zscore(add(analyst_revision_rank_derivative, 0.001), 20)")
    assert valid6, f"Unexpected failure: {errs6}"

    # Normal continuous field MUST pass
    valid7, errs7 = validator.validate_expression("ts_zscore(close, 20)")
    assert valid7, f"Unexpected failure: {errs7}"


# =========================================================================
# 2. Automated Alpha Inversion Gate Tests
# =========================================================================


def test_automated_alpha_inversion_triggers_on_deep_negative_sharpe_and_broad_coverage() -> None:
    """AC-8: Candidate with Sharpe <= -0.75, longCount >= 300, shortCount >= 300, turnover <= 0.70 triggers Inversion."""
    candidate = AlphaCandidate(
        candidate_id="cand-neg-broad",
        expression="rank(ts_delta(close, 5))",
        fingerprint="fp-neg-broad",
        lineage=["seed_candidate"],
    )
    sim = SimulationResult(
        operation_key="op-neg-broad",
        candidate_id=candidate.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={
            "sharpe": -0.88,
            "turnover": 0.28,
            "longCount": 620,
            "shortCount": 590,
            "pnl": -350000.0,
        },
    )
    eval_dec = EvaluationDecision(
        candidate_id=candidate.candidate_id,
        policy_version="policy-test",
        passed=False,
        scorecard={"sharpe": -0.88, "turnover": 0.28},
        rejection_reasons=["LOW_SHARPE"],
    )
    model = GraphStateModel(
        run_id="run-inversion-01",
        candidate=candidate,
        simulation=sim,
        evaluation=eval_dec,
        candidate_queue=[],
        status=RunStatus.RUNNING,
    )

    # 1. Verify predicate function
    assert _alpha_inversion_is_warranted(model) is True

    # 2. Execute decision implementation
    out = _research_decision_impl(model.to_state())

    # 3. Verify decision, reason, and candidate queue
    assert out["research_decision"] == ExperimentDecision.MUTATE_CANDIDATE.value
    assert out["research_decision_reason"] == "DEEP_NEGATIVE_SHARPE_INVERSION"
    assert out["next_candidate_queued"] is True

    # Inverted candidate at front of queue
    queue = out.get("candidate_queue", [])
    assert len(queue) >= 1
    inv_cand = queue[0]
    inv_expr = inv_cand["expression"]
    assert "multiply(-1.0," in inv_expr or "subtract(0," in inv_expr or "multiply(-1," in inv_expr
    assert "automated_inversion" in inv_cand["lineage"]

    # Candidate field itself is also updated
    assert out["candidate"]["candidate_id"] == inv_cand["candidate_id"]

    # 4. Verify audit event
    events = out.get("audit_events", [])
    inversion_events = [
        e for e in events
        if (e.get("event_type") if isinstance(e, dict) else getattr(e, "event_type", None)) == "ALPHA_INVERSION_TRIGGERED"
    ]
    assert len(inversion_events) >= 1
    iev = inversion_events[0]
    payload = iev.get("payload", {}) if isinstance(iev, dict) else getattr(iev, "payload", {})
    assert payload.get("original_sharpe") == -0.88
    assert payload.get("expected_inverted_pnl") == 350000.0


def test_automated_alpha_inversion_does_not_trigger_on_narrow_coverage() -> None:
    """Inversion must NOT trigger if stock coverage is narrow (e.g. only 9 stocks)."""
    candidate = AlphaCandidate(
        candidate_id="cand-neg-narrow",
        expression="rank(close)",
        fingerprint="fp-neg-narrow",
        lineage=["seed_candidate"],
    )
    sim = SimulationResult(
        operation_key="op-neg-narrow",
        candidate_id=candidate.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={
            "sharpe": -1.20,
            "turnover": 0.20,
            "longCount": 9,
            "shortCount": 9,
            "pnl": -50000.0,
        },
    )
    eval_dec = EvaluationDecision(
        candidate_id=candidate.candidate_id,
        policy_version="policy-test",
        passed=False,
        scorecard={"sharpe": -1.20, "turnover": 0.20},
        rejection_reasons=["LOW_SHARPE"],
    )
    model = GraphStateModel(
        run_id="run-inversion-02",
        candidate=candidate,
        simulation=sim,
        evaluation=eval_dec,
        candidate_queue=[],
        status=RunStatus.RUNNING,
    )

    # 1. Verify predicate returns False
    assert _alpha_inversion_is_warranted(model) is False

    # 2. Decision must NOT be Inversion
    out = _research_decision_impl(model.to_state())
    assert out.get("research_decision_reason") != "DEEP_NEGATIVE_SHARPE_INVERSION"
    queue = out.get("candidate_queue", [])
    if queue:
        assert not any("automated_inversion" in c.get("lineage", []) for c in queue)


def test_automated_alpha_inversion_does_not_trigger_on_high_turnover() -> None:
    """Inversion must NOT trigger if turnover > 0.70 even with deep negative Sharpe."""
    candidate = AlphaCandidate(
        candidate_id="cand-neg-high-to",
        expression="rank(ts_delta(close, 1))",
        fingerprint="fp-neg-high-to",
        lineage=["seed_candidate"],
    )
    sim = SimulationResult(
        operation_key="op-neg-high-to",
        candidate_id=candidate.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={
            "sharpe": -0.95,
            "turnover": 0.85,  # Exceeds 0.70 limit
            "longCount": 600,
            "shortCount": 600,
            "pnl": -400000.0,
        },
    )
    eval_dec = EvaluationDecision(
        candidate_id=candidate.candidate_id,
        policy_version="policy-test",
        passed=False,
        scorecard={"sharpe": -0.95, "turnover": 0.85},
        rejection_reasons=["HIGH_TURNOVER"],
    )
    model = GraphStateModel(
        run_id="run-inversion-03",
        candidate=candidate,
        simulation=sim,
        evaluation=eval_dec,
        status=RunStatus.RUNNING,
    )

    assert _alpha_inversion_is_warranted(model) is False
    out = _research_decision_impl(model.to_state())
    assert out.get("research_decision_reason") != "DEEP_NEGATIVE_SHARPE_INVERSION"


def test_automated_alpha_inversion_prevents_ping_pong() -> None:
    """Candidate already marked 'automated_inversion' must NOT trigger inversion again."""
    candidate = AlphaCandidate(
        candidate_id="cand-already-inverted",
        expression="multiply(-1.0, rank(close))",
        fingerprint="fp-already-inverted",
        lineage=["cand-orig", "automated_inversion"],
    )
    sim = SimulationResult(
        operation_key="op-already-inverted",
        candidate_id=candidate.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={
            "sharpe": -0.80,
            "turnover": 0.30,
            "longCount": 500,
            "shortCount": 500,
            "pnl": -100000.0,
        },
    )
    eval_dec = EvaluationDecision(
        candidate_id=candidate.candidate_id,
        policy_version="policy-test",
        passed=False,
        scorecard={"sharpe": -0.80, "turnover": 0.30},
        rejection_reasons=["LOW_SHARPE"],
    )
    model = GraphStateModel(
        run_id="run-inversion-04",
        candidate=candidate,
        simulation=sim,
        evaluation=eval_dec,
        status=RunStatus.RUNNING,
    )

    assert _alpha_inversion_is_warranted(model) is False
