"""Refinement lineage is anchored on the parent's data, not on exact field names.

Evidence (run34/run35): 16 of 26 refinement proposals were dropped as off-lineage. In a
replay the parent used ``cashflow_op`` while every child used ``assets``/``capex`` from the
same fundamentals dataset; in run35 the parent's fields had been withheld from the prompt
(quarantined/culprit), so no child could reuse them.
"""

from __future__ import annotations

from typing import Any

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.domain.alpha import default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.models import AlphaCandidate
from brain_research.llm_contracts.refinement import (
    AlphaRefinementResponse,
    RefinedAlphaCandidate,
)

PARENT = "group_neutralize(rank(ts_mean(sales, 20)), subindustry)"
SAME_DATASET = "group_neutralize(rank(ts_mean(capex, 20)), subindustry)"
OTHER_DATASET = "group_neutralize(rank(ts_mean(close, 20)), subindustry)"
# (dataset_id, category); equity sits in another fundamentals table, volume in another
# price-volume table, as option8/option9 split implied volatility from put-call ratios.
META = {
    "sales": ("fundamental6", "Fundamental"),
    "capex": ("fundamental6", "Fundamental"),
    "equity": ("fundamental2", "Fundamental"),
    "close": ("pv1", "Price Volume"),
    "volume": ("pv2", "Price Volume"),
}


def _catalog() -> BrainCatalog:
    base = default_catalog()
    fields = [
        f.model_copy(
            update={
                "dataset_id": META[f.name.lower()][0],
                "category": META[f.name.lower()][1],
            }
        )
        if f.name.lower() in META
        else f
        for f in base.fields
    ]
    return base.model_copy(update={"fields": fields})


class _Client:
    model_name = "fake"

    def __init__(self, child: str) -> None:
        self.child = child

    def complete_json(self, **kwargs: Any) -> Any:
        return AlphaRefinementResponse(
            refined_candidates=[RefinedAlphaCandidate(expression=self.child)]
        )


def _refine(child: str, **kwargs: Any) -> list[AlphaCandidate]:
    agent = AlphaAgent(catalog=_catalog(), client=_Client(child))
    parent = AlphaCandidate(candidate_id="p", expression=PARENT, fingerprint="fp-p")
    return agent.refine_candidate_with_llm(parent, **kwargs)


def test_child_using_another_field_of_the_parents_dataset_is_kept() -> None:
    assert len(_refine(SAME_DATASET)) == 1


def test_child_leaving_the_parents_data_entirely_is_still_rejected() -> None:
    assert _refine(OTHER_DATASET) == []


def test_parent_fields_withheld_from_the_prompt_are_not_required() -> None:
    assert len(_refine(OTHER_DATASET, quarantined_fields=["sales"])) == 1


def test_child_using_another_table_of_the_same_data_category_is_kept() -> None:
    child = "group_neutralize(rank(ts_mean(equity, 20)), subindustry)"

    assert len(_refine(child)) == 1


def test_child_replacing_a_withheld_field_within_its_category_is_kept() -> None:
    # Live case (run37): the parent's option fields were withheld from the prompt and the
    # child swapped them for another option field; its fundamentals stayed required.
    parent = "group_neutralize(subtract(rank(sales), rank(close)), subindustry)"
    child = "group_neutralize(rank(ts_mean(volume, 20)), subindustry)"
    agent = AlphaAgent(catalog=_catalog(), client=_Client(child))

    refined = agent.refine_candidate_with_llm(
        AlphaCandidate(candidate_id="p", expression=parent, fingerprint="fp-p"),
        quarantined_fields=["close"],
    )

    assert len(refined) == 1
