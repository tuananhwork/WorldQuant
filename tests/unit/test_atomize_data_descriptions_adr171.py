from brain_research.application.context_compiler_vector import (
    _atomize_data_descriptions,
)


def test_atomize_data_descriptions_splits_conjunctions():
    """Verify _atomize_data_descriptions splits multi-variable descriptions into atomic queries (ADR-171)."""
    compound_descriptions = [
        "Quarterly cash flow from operations, deferred taxes, and asset scale metrics from fundamental statements",
        "Consensus analyst EPS and dividend mean estimates alongside previous estimate records",
        "20-day mean implied volatility skew metrics capturing option market risk pricing",
        "Daily trading volume, closing prices, and outstanding share count",
    ]

    atomic = _atomize_data_descriptions(compound_descriptions)
    assert len(atomic) >= 6

    # Verify key individual concepts are extracted cleanly without being merged
    lower_atomic = [q.lower() for q in atomic]
    assert any("cash flow" in q for q in lower_atomic)
    assert any("deferred taxes" in q for q in lower_atomic)
    assert any("asset scale" in q or "assets" in q for q in lower_atomic)
    assert any("volume" in q for q in lower_atomic)
    assert any("closing prices" in q or "close" in q for q in lower_atomic)


def test_atomize_data_descriptions_preserves_single_variables():
    """Verify _atomize_data_descriptions preserves already-atomic single descriptions cleanly."""
    single_descriptions = [
        "Quarterly operating cash flow",
        "Total corporate assets",
        "30-day option implied volatility skew",
    ]
    atomic = _atomize_data_descriptions(single_descriptions)
    assert len(atomic) == 3
    assert atomic == single_descriptions
