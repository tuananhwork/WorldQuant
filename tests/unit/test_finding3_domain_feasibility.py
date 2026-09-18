from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import CanonicalHypothesisCard
from brain_research.graph.nodes.hypothesis_contract import (
    check_hypothesis_catalog_feasibility,
    pivot_hypothesis_to_catalog_domain,
)


def test_check_hypothesis_catalog_feasibility_detects_unsupported_fx_sovereign():
    fx_card = CanonicalHypothesisCard(
        hypothesis_id="hyp-fx-1",
        lineage_id="hyp-fx-1",
        statement="Sovereign Spread & Currency Regime Spillover Dynamics: Foreign exchange volatility and sovereign yield differentials drive international capital flows.",
        required_intents=["sovereign_spread", "fx_volatility"],
    )
    catalog = default_catalog()
    feasible, reason = check_hypothesis_catalog_feasibility(fx_card, catalog)
    assert feasible is False
    assert "FX/Sovereign" in reason or "domain" in reason.lower()

def test_pivot_hypothesis_to_catalog_domain_removes_unsupported_domain():
    fx_card = CanonicalHypothesisCard(
        hypothesis_id="hyp-fx-1",
        lineage_id="hyp-fx-1",
        statement="Sovereign Spread & Currency Regime Spillover Dynamics: Foreign exchange volatility and sovereign yield differentials drive capital flows.",
        required_intents=["sovereign_spread", "fx_volatility"],
    )
    catalog = default_catalog()
    pivoted_card = pivot_hypothesis_to_catalog_domain(fx_card, catalog)
    feasible, _ = check_hypothesis_catalog_feasibility(pivoted_card, catalog)
    assert feasible is True
    assert "sovereign" not in pivoted_card.statement.lower()
