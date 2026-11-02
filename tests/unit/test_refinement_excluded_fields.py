"""A refinement that uses a withheld field is dropped before it reaches simulation.

run50 (lane2): the refiner proposed an expression with `sales_growth`, a field excluded for
the hypothesis; refinement accepted it and the pre-simulation gate then blocked the batch
three times in a row with a misleading REQUIRED_INTENT_COVERAGE error.
"""

from __future__ import annotations

from typing import Any

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import AlphaCandidate
from brain_research.llm_contracts.refinement import (
    AlphaRefinementResponse,
    RefinedAlphaCandidate,
)

PARENT = "group_neutralize(rank(ts_mean(close, 20)), subindustry)"
KEEPS_FIELDS = "group_neutralize(rank(ts_mean(close, 10)), subindustry)"
USES_EXCLUDED = "group_neutralize(rank(ts_mean(vwap, 10)), subindustry)"


class _FakeClient:
    model_name = "fake"

    def complete_json(self, **kwargs: Any) -> Any:
        return AlphaRefinementResponse(
            refined_candidates=[
                RefinedAlphaCandidate(expression=USES_EXCLUDED),
                RefinedAlphaCandidate(expression=KEEPS_FIELDS),
            ]
        )


def _refine(excluded: list[str], quarantined: list[str] | None = None) -> list[str]:
    agent = AlphaAgent(catalog=default_catalog(), client=_FakeClient())
    parent = AlphaCandidate(
        candidate_id="cand-parent", expression=PARENT, fingerprint="fp-parent"
    )
    refined = agent.refine_candidate_with_llm(
        parent, excluded_field_names=excluded, quarantined_fields=quarantined
    )
    return [c.expression.replace(" ", "") for c in refined]


def test_refinement_drops_children_that_use_an_excluded_field() -> None:
    refined = _refine(["vwap"])

    assert USES_EXCLUDED.replace(" ", "") not in refined
    assert KEEPS_FIELDS.replace(" ", "") in refined


def test_refinement_keeps_the_same_child_when_nothing_is_excluded() -> None:
    assert USES_EXCLUDED.replace(" ", "") in _refine([])


def test_quarantined_fields_stay_a_prompt_hint() -> None:
    # The gate does not block quarantined or culprit fields; dropping them cut refinement
    # acceptance from ~95% to 43% in run51.
    assert USES_EXCLUDED.replace(" ", "") in _refine([], quarantined=["vwap"])
