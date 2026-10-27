"""Unit tests for ADR-142: Prompt Architecture Audit Remediation & Catalog/Vector Alignment."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.ast_validator import StrictAstPreflightValidator
from brain_research.application.context_compiler import (
    build_abstract_operator_grammar_and_intuition,
)
from brain_research.application.context_compiler_compression import PRIMITIVE_OPERATORS
from brain_research.application.generation import (
    AlphaGenerator,
    GeneratedAlphaBatch,
    _format_prompt_fields,
    synthesize_remediation_directives,
)
from brain_research.domain.alpha import default_catalog, resolve_active_catalog
from brain_research.domain.catalog_inference import (
    infer_field_characteristics,
    infer_field_nature,
)
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_research import ResearchClaim, ResearchPacket
from brain_research.llm_contracts.generation.schemas import GeneratedCandidate


def _make_packet() -> ResearchPacket:
    claim = ResearchClaim(
        claim_id="claim-adr142",
        text="Fundamental profitability and analyst revisions predict cross-sectional returns",
        source_ids=["src-1"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )
    return ResearchPacket(
        packet_id="pkt-adr142",
        source_manifest=["src-1"],
        hypothesis="Fundamental profitability and analyst revisions predict cross-sectional returns",
        mechanism="Institutional underreaction to operating profitability improvements.",
        target_categories=["FUNDAMENTAL", "ANALYST"],
        target_field_keywords=["ebit", "assets", "sales"],
        claims=[claim],
        created_at=datetime.now(timezone.utc),
        context_snapshot_hash=hashlib.sha256(b"adr142").hexdigest(),
    )


def test_vector_fields_nature_and_characteristics_require_vec_aggregation() -> None:
    """CRITICAL-01: Vector fields must be classified as VECTOR_AGGREGATE and require vec_avg/vec_sum."""
    assert (
        infer_field_nature("anl4_ads1detailafv110_estvalue", "Analyst", "vector")
        == "VECTOR_AGGREGATE"
    )
    hint = infer_field_characteristics(
        "anl4_ads1detailafv110_estvalue", "Analyst", "VECTOR_AGGREGATE"
    )
    assert "vec_avg" in hint and "vec_sum" in hint

    rc = resolve_active_catalog()
    formatted = _format_prompt_fields(rc, ["anl4_ads1detailafv110_estvalue"])
    assert "nature=VECTOR_AGGREGATE" in formatted
    assert "vec_avg" in formatted

    # Non-group fields with 'exchange', 'market', 'currency' substrings must NOT be GROUP_CLASSIFICATION
    for non_group_field, dtype, cat in [
        ("exchange_rate_effect_on_cash", "matrix", "Fundamental"),
        ("foreign_currency_translation_adjustment_net", "matrix", "Fundamental"),
        ("vwap_pre_market", "vector", "News"),
        ("actuals_reporting_currency", "vector", "Analyst"),
    ]:
        nature = infer_field_nature(non_group_field, cat, dtype)
        assert nature != "GROUP_CLASSIFICATION", (
            f"Field {non_group_field} (type={dtype}) was falsely classified as GROUP_CLASSIFICATION"
        )

    # Canonical group fields must remain GROUP_CLASSIFICATION
    for grp_field in (
        "subindustry",
        "industry",
        "sector",
        "market",
        "exchange",
        "country",
    ):
        assert (
            infer_field_nature(grp_field, "Price Volume", "group")
            == "GROUP_CLASSIFICATION"
        )


def test_ast_validator_rejects_raw_vector_field_in_matrix_operators() -> None:
    """CRITICAL-01: StrictAstPreflightValidator must reject un-aggregated vector fields in matrix operators."""
    rc = resolve_active_catalog()
    validator = StrictAstPreflightValidator(rc)

    # Raw vector field inside ts_mean -> invalid
    ok_raw, errors_raw = validator.validate_expression(
        "ts_mean(anl4_ads1detailafv110_estvalue, 20)"
    )
    assert not ok_raw
    assert any("INCOMPATIBLE_VECTOR_OPERATOR" in err for err in errors_raw)

    # Vector field properly aggregated with vec_avg -> valid
    ok_agg, errors_agg = validator.validate_expression(
        "ts_mean(vec_avg(anl4_ads1detailafv110_estvalue), 20)"
    )
    assert ok_agg, f"Expected valid expression with vec_avg, got errors: {errors_agg}"


def test_no_phantom_operators_in_refinement_prompt_and_primitive_operators() -> None:
    """CRITICAL-02: Prompts and PRIMITIVE_OPERATORS must not contain phantom operators absent from data/operators/operators.json."""
    ops_data = json.loads(
        Path("data/operators/operators.json").read_text(encoding="utf-8")
    )
    official_66_ops = {item["name"] for item in ops_data}

    # PRIMITIVE_OPERATORS must be a strict subset of the 66 official WorldQuant operators
    phantom_in_primitives = PRIMITIVE_OPERATORS - official_66_ops
    assert not phantom_in_primitives, (
        f"PRIMITIVE_OPERATORS contains phantom operators not in official 66: {phantom_in_primitives}"
    )

    # AlphaAgent refinement prompt must not instruct LLM to use ts_decay_exp_window
    agent = AlphaAgent(catalog=resolve_active_catalog())
    cand = AlphaCandidate(
        candidate_id="cand-142",
        expression="rank(close)",
        fingerprint=hashlib.sha256(b"cand-142").hexdigest(),
    )
    sys_prompt, user_prompt = agent._build_refinement_prompt(candidate=cand)
    assert "ts_decay_exp_window" not in sys_prompt
    assert "ts_decay_exp_window" not in user_prompt


def test_llm_prompt_rules_no_add_abs_denom_or_prescriptive_templates() -> None:
    """HIGH-02 & HIGH-03: System prompts and grammar guidelines must not contain banned formula samples or hardcoded 0.70."""
    gen = AlphaGenerator(catalog=default_catalog(), client=MagicMock())
    gen.client.complete_json.return_value = GeneratedAlphaBatch(
        hypothesis="Test",
        candidates=[GeneratedCandidate(expression="rank(close)")],
    )
    pkt = _make_packet()

    sys_p1 = gen.build_system_prompt(pkt)
    assert "add(abs(denom)" not in sys_p1
    assert "0.001" not in sys_p1

    gen.generate(packet=pkt)
    call_args = gen.client.complete_json.call_args
    sys_p2 = call_args.kwargs.get("system") or call_args[1].get("system", "")
    assert "add(abs(denom)" not in sys_p2
    assert "0.001" not in sys_p2

    grammar = build_abstract_operator_grammar_and_intuition()
    assert "group_rank(..., subindustry)" not in grammar
    assert "group_neutralize(..., subindustry)" not in grammar

    directives = synthesize_remediation_directives(["turnover churn"])
    assert all("> 0.70" not in d for d in directives)
