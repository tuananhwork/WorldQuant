from __future__ import annotations

from unittest.mock import patch

from brain_research.llm_contracts.generation.schemas import GeneratedAlphaBatch
from brain_research.agents.alpha_agent import (
    EXTENDED_DATASET_FIELDS,
    assess_expression_diversity,
)
from brain_research.agents.research_agent import ResearchAgent
from brain_research.application.generation import (
    CORE_PROMPT_FIELDS,
    _select_prompt_fields,
)
from brain_research.config import Settings
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.catalog_data import DatasetCategory


def test_options_fields_in_catalog() -> None:
    """Verify DatasetCategory.OPTIONS and all 6 options fields exist in default catalog."""
    assert hasattr(DatasetCategory, "OPTIONS")
    assert DatasetCategory.OPTIONS.value == "OPTIONS"

    cat = default_catalog()
    field_names = set(cat.field_names)

    expected_fields = {
        "iv_skew",
        "implied_volatility_call_30",
        "implied_volatility_put_30",
        "call_breakeven",
        "put_call_ratio",
        "option_volume",
    }
    for field in expected_fields:
        assert field in field_names, f"Missing {field} in default_catalog()"
        assert field in EXTENDED_DATASET_FIELDS, (
            f"Missing {field} in EXTENDED_DATASET_FIELDS"
        )
        assert field in CORE_PROMPT_FIELDS, f"Missing {field} in CORE_PROMPT_FIELDS"

    # Verify category metadata
    by_name = {f.name: f for f in cat.fields}
    for field in expected_fields:
        assert by_name[field].category == DatasetCategory.OPTIONS.value
        assert by_name[field].data_type == "matrix"


def test_options_expression_compilation() -> None:
    """Verify ExpressionCompiler successfully validates expressions containing options fields and high-order operators."""
    cat = default_catalog()
    compiler = ExpressionCompiler(cat)

    expressions = [
        "group_rank(iv_skew, subindustry)",
        "rank(iv_skew)",
        "signed_power(ts_zscore(put_call_ratio, 20), 0.5)",
        "ts_regression(returns, group_neutralize(returns, market), 60, 1)",
        "trade_when(greater(option_volume, adv20), rank(returns), -1)",
        "ts_skewness(implied_volatility_call_30, 30)",
        "ts_kurtosis(iv_skew, 60)",
        "bucket(rank(call_breakeven), 10)",
    ]

    for expr in expressions:
        res = compiler.validate(expr)
        assert res.valid, f"Expression '{expr}' failed validation: {res.errors}"


def test_select_prompt_fields_includes_options() -> None:
    """Verify vector-semantic selection includes relevant options fields."""
    cat = default_catalog()
    settings = Settings()
    agent = ResearchAgent(settings, allowed_hosts=set())
    packet = agent.build_packet(
        [], hypothesis="Volatility risk anomalies and options skew"
    )

    with patch(
        "brain_research.application.context_compiler.retrieve_fields_by_vector_descriptions",
        return_value=[
            "iv_skew",
            "implied_volatility_call_30",
            "option_volume",
            "subindustry",
        ],
    ):
        selected = _select_prompt_fields(cat, packet, max_fields=60)
    assert len(selected) > 0

    by_name = {f.name: f.category for f in cat.fields}
    categories = {by_name.get(f) for f in selected}
    assert DatasetCategory.OPTIONS.value in categories

    options_selected = [
        f for f in selected if by_name.get(f) == DatasetCategory.OPTIONS.value
    ]
    assert len(options_selected) >= 1


def test_assess_expression_diversity_with_options() -> None:
    """Verify assess_expression_diversity captures options category and structural metrics."""
    cat = default_catalog()
    expressions = [
        "group_rank(iv_skew)",
        "ts_skewness(returns, 30)",
        "trade_when(greater(volume, adv20), group_rank(returns), -1)",
        "ts_regression(returns, adv20, 20, 0)",
    ]

    diversity = assess_expression_diversity(expressions, catalog=cat)
    assert diversity["total"] == 4
    assert diversity["category_count"] >= 2
    assert "OPTIONS" in diversity["categories"] or "options" in diversity["categories"]
    assert diversity["structural_diversity"] > 0.0
    assert "non_price_field_ratio" in diversity
    assert diversity["non_price_field_ratio"] > 0.0


def test_prompt_expression_neutrality() -> None:
    """Verify system prompt guides exploration without forcing named archetypes."""
    from unittest.mock import MagicMock

    from brain_research.application.generation import AlphaGenerator

    cat = default_catalog()
    mock_client = MagicMock()
    mock_client.current_model_name = "test-model"
    mock_client.last_usage = {}
    generator = AlphaGenerator(client=mock_client, catalog=cat)

    settings = Settings()
    agent = ResearchAgent(settings, allowed_hosts=set())
    packet = agent.build_packet(
        [], hypothesis="Volatility risk anomalies and options skew"
    )

    # Capture complete_json arguments
    mock_client.complete_json.return_value = GeneratedAlphaBatch(
        hypothesis="test", expressions=["rank(returns)"]
    )
    with patch(
        "brain_research.application.context_compiler.retrieve_fields_by_vector_descriptions",
        return_value=[
            "iv_skew",
            "implied_volatility_call_30",
            "option_volume",
            "subindustry",
        ],
    ):
        generator.generate(packet)

    call_args = mock_client.complete_json.call_args
    assert call_args is not None
    system_prompt = call_args.kwargs.get("system", "")
    user_prompt = call_args.kwargs.get("user", "")

    # Ensure no forced named archetypes
    assert "Archetype 1" not in system_prompt
    assert "Archetype 2" not in system_prompt
    assert "without requiring any named archetype" in user_prompt
