"""TDD Unit Tests for ADR-200:
Eliminate Rigid Theme Legacy and Enforce True Multi-Domain Data Exploration.
"""

from brain_research.application.manager import (
    ResearchManager,
    ThemeSelector,
)
from brain_research.domain.cartography import FactorTheme
from brain_research.domain.models import ResearchGoal
from brain_research.graph.state import GraphStateModel


def test_theme_selector_does_not_hardcode_price_momentum_when_themes_empty() -> None:
    """Verify ThemeSelector selects dynamically across full universe of themes
    instead of hardcoding FactorTheme.PRICE_MOMENTUM_REVERSAL when list is empty.
    """
    selector = ThemeSelector(themes=[])
    selected = selector.select_next_theme(iteration_index=1)
    assert selected in list(FactorTheme)
    # Consecutive selections across different iterations should rotate, not get stuck
    selected_2 = selector.select_next_theme(iteration_index=2)
    selected_3 = selector.select_next_theme(iteration_index=3)
    themes_picked = {selected, selected_2, selected_3}
    assert len(themes_picked) >= 2, f"Expected diverse theme picking across iterations, got {themes_picked}"


def test_research_manager_saturation_penalty_avoids_repeated_themes() -> None:
    """Verify that when a theme has been allocated in recent iterations,
    Theme Saturation Penalty applies and forces ResearchManager to allocate an alternative theme.
    """
    mgr = ResearchManager()
    goal = ResearchGoal(goal_id="goal-1", description="Multi-theme alpha discovery", max_hypotheses=5)

    # First allocation: might pick any theme
    alloc1 = mgr.allocate(goal=goal, hypotheses=[], experiments=[], preferred_theme=None)
    first_theme = alloc1.selected_theme
    assert first_theme is not None

    # Second allocation right after: must apply saturation penalty on first_theme and rotate away
    from brain_research.domain.models import ResearchHypothesis
    mock_hyp = ResearchHypothesis(
        hypothesis_id="hyp-1",
        statement="First theme hypothesis",
        theme=first_theme,
        target_categories=["Price Volume"],
        target_data_descriptions=["Daily close prices"],
    )

    alloc2 = mgr.allocate(
        goal=goal,
        hypotheses=[mock_hyp],
        experiments=[],
        preferred_theme=None,
    )
    second_theme = alloc2.selected_theme

    assert second_theme != first_theme, f"Expected theme to pivot away from {first_theme}, but got {second_theme}"


def test_graph_state_default_topic_is_data_driven_not_price_signal() -> None:
    """Verify GraphStateModel default research_topic is generic autonomous exploration,
    not locked to 'market-neutral price signal'.
    """
    state = GraphStateModel.from_state({"run_id": "test-run"})
    assert state.research_topic != "market-neutral price signal"
    assert "data-driven" in state.research_topic or "autonomous" in state.research_topic

def test_enforce_non_price_field_quota_ensures_alternative_fields() -> None:
    """Verify enforce_non_price_field_quota prevents all-price selections and ensures
    at least 50% non-price fields are included.
    """
    from brain_research.application.manager import enforce_non_price_field_quota

    fields = ["close", "open", "high", "low", "volume", "adv20", "operating_cash_flow", "enterprise_value"]
    result = enforce_non_price_field_quota(fields, min_ratio=0.50)

    price_set = {"close", "open", "high", "low", "volume", "vwap", "returns", "adv20", "turnover", "volume_usd"}
    non_price = [f for f in result if f.lower() not in price_set]

    assert len(non_price) >= len(result) * 0.50, f"Expected >= 50% non-price fields, got {non_price} out of {result}"

