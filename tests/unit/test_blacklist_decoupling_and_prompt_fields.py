"""Unit tests for Blacklist Decoupling from Hypothesis and Excluded Fields Propagation."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.generation import AlphaGenerator
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import ResearchClaim, ResearchPacket


def _make_sample_packet(hypothesis: str = "Test hypothesis on earnings quality") -> ResearchPacket:
    return ResearchPacket(
        packet_id="packet-1",
        source_manifest=["test-src"],
        claims=[
            ResearchClaim(
                claim_id="c-1",
                text="Operating efficiency improves future returns",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis=hypothesis,
        created_at=datetime.now(timezone.utc),
    )


def test_alpha_agent_keeps_hypothesis_clean_and_passes_negative_constraints_and_excluded_fields() -> None:
    mock_generator = MagicMock()
    mock_generator.temperature = 0.60
    catalog = default_catalog()
    agent = AlphaAgent(mock_generator, catalog=catalog)

    raw_hypothesis = "Test hypothesis on earnings quality and capex efficiency"
    packet = _make_sample_packet(hypothesis=raw_hypothesis)

    excluded = ["ts_decay_linear(anl4_capex_std, 5)", "ts_zscore(shares_sold_short, 10)"]
    agent.generate(
        packet,
        excluded_expressions=excluded,
        temperature=0.85,
        force_subspace=True,
    )

    # Verify generator call args
    call_args, call_kwargs = mock_generator.generate.call_args
    called_packet = call_args[0]

    # 1. Packet hypothesis MUST remain clean!
    assert called_packet.hypothesis == raw_hypothesis
    assert "STRICT NEGATIVE CONSTRAINTS" not in called_packet.hypothesis
    assert "SUBSPACE FORCING MANDATE" not in called_packet.hypothesis
    assert "ts_decay_linear" not in called_packet.hypothesis

    # 2. negative_constraints passed via kwargs
    assert "negative_constraints" in call_kwargs
    neg_constraints = call_kwargs["negative_constraints"]
    assert "STRICT NEGATIVE CONSTRAINTS (STRUCTURAL FINGERPRINTS ONLY):" in str(neg_constraints)
    assert "ts_decay_linear(anl4_capex_std, 5)" not in str(neg_constraints)
    assert "SUBSPACE FORCING MANDATE" not in str(neg_constraints)
    assert "DIVERSITY EXPLORATION GUIDANCE:" in str(neg_constraints)

    # 3. excluded_field_names extracted and passed via kwargs
    assert "excluded_field_names" in call_kwargs
    excluded_fields = set(call_kwargs["excluded_field_names"])
    # Tokens matching catalog field identifiers should be present
    assert "anl4_capex_std" in excluded_fields or "shares_sold_short" in excluded_fields


def test_alpha_generator_incorporates_negative_constraints_and_excludes_fields() -> None:
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.current_model_name = "test-model-4o"
    captured_prompts: dict[str, str] = {}

    def mock_complete_json(*args: object, **kwargs: object) -> object:
        captured_prompts["system"] = str(kwargs.get("system", ""))
        captured_prompts["user"] = str(kwargs.get("user", ""))
        model_cls: type = kwargs.get("response_model")  # type: ignore[assignment]
        return model_cls(hypothesis="Test output hypothesis", expressions=["rank(sales)"])

    mock_client.complete_json = mock_complete_json
    generator = AlphaGenerator(client=mock_client, catalog=catalog)

    packet = _make_sample_packet(hypothesis="Explore short interest and volume indicators")

    negative_constraints = (
        "STRICT NEGATIVE CONSTRAINTS (STRUCTURAL FINGERPRINTS ONLY):\n"
        "- structural fingerprint opaque-123; token_count=4\n"
        "Explore catalog-supported fields and mathematical structures."
    )
    excluded_fields = ["shares_sold_short", "short_interest"]

    result = generator.generate(
        packet,
        negative_constraints=negative_constraints,
        excluded_field_names=excluded_fields,
    )

    sys_prompt = captured_prompts["system"]
    user_prompt = captured_prompts["user"]

    # Negative constraints should be present in the prompt (user prompt or system prompt)
    full_prompt = sys_prompt + "\n" + user_prompt
    assert "STRICT NEGATIVE CONSTRAINTS (STRUCTURAL FINGERPRINTS ONLY):" in full_prompt
    assert "ts_zscore(shares_sold_short, 10)" not in full_prompt
    assert "SUBSPACE FORCING MANDATE" not in full_prompt

    # Excluded fields must NOT be in the Allowed fields section of user_prompt
    assert "Allowed fields by Category:" in user_prompt
    allowed_fields_part = user_prompt.split("Allowed fields by Category:")[1].split("Allowed operators by Category:")[0]
    assert "shares_sold_short" not in allowed_fields_part
    assert "short_interest" not in allowed_fields_part
    assert "shares_sold_short" not in result.selected_prompt_fields
    assert "short_interest" not in result.selected_prompt_fields


def test_alpha_agent_extracts_all_fields_from_complex_formulas() -> None:
    mock_generator = MagicMock()
    catalog = default_catalog()
    agent = AlphaAgent(mock_generator, catalog=catalog)

    packet = _make_sample_packet()
    excluded = [
        "ts_decay_linear(subtract(anl4_capex_std, fn_op_lease_min_pay_due_after_5y_a), 10)",
        "trade_when(greater(short_interest, 0.05), rank(fnd2_a_dbplannpicbnfcst), -1)",
    ]

    agent.generate(packet, excluded_expressions=excluded)

    call_args, call_kwargs = mock_generator.generate.call_args
    assert "excluded_field_names" in call_kwargs
    excluded_fields = set(call_kwargs["excluded_field_names"])

    # Check that individual identifiers are extracted
    assert "anl4_capex_std" in excluded_fields
    assert "fn_op_lease_min_pay_due_after_5y_a" in excluded_fields
    assert "short_interest" in excluded_fields
    assert "fnd2_a_dbplannpicbnfcst" in excluded_fields
    # Check that operators are NOT treated as fields
    assert "ts_decay_linear" not in excluded_fields
    assert "subtract" not in excluded_fields
    assert "trade_when" not in excluded_fields
    assert "greater" not in excluded_fields
    assert "rank" not in excluded_fields


def test_alpha_agent_without_catalog_falls_back_gracefully() -> None:
    mock_generator = MagicMock()
    agent = AlphaAgent(mock_generator, catalog=None)

    packet = _make_sample_packet()
    excluded = ["ts_decay_linear(custom_field_x, 5)"]

    agent.generate(packet, excluded_expressions=excluded)

    call_args, call_kwargs = mock_generator.generate.call_args
    assert "excluded_field_names" in call_kwargs
    excluded_fields = set(call_kwargs["excluded_field_names"])
    assert "custom_field_x" in excluded_fields
    assert "ts_decay_linear" not in excluded_fields

