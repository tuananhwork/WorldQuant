"""News MATRIX fields are regular cross-sections and reach field selection (ADR-133 amendment).

All 146 news12/news18 MATRIX fields had been flagged as events by a category heuristic, so
News (996 fields) was never used in 51 runs. Live simulations of three of them returned about
1,480 names per side, like any daily matrix field.
"""

from __future__ import annotations

import json
from pathlib import Path

from brain_research.domain.alpha_default_catalog import CatalogField
from brain_research.domain.catalog_data import is_valid_alpha_matrix_field

SNAPSHOT = Path(__file__).resolve().parents[2] / "data" / "fields" / "catalog_snapshot.json"


def _news_fields(data_type: str) -> list[CatalogField]:
    fields = json.loads(SNAPSHOT.read_text(encoding="utf-8"))["fields"]
    return [
        CatalogField.model_validate(f)
        for f in fields
        if "news" in str(f.get("category", "")).lower()
        and str(f.get("data_type", "")).lower() == data_type
    ]


def test_news_matrix_fields_are_not_events() -> None:
    news = _news_fields("matrix")

    assert news
    assert not any(f.is_event for f in news)


def test_covered_news_matrix_fields_pass_field_selection() -> None:
    covered = [f for f in _news_fields("matrix") if (f.coverage or 0) >= 0.65]

    assert covered
    assert all(is_valid_alpha_matrix_field(f, min_coverage=0.65) for f in covered)


def test_news_vector_fields_stay_out_of_matrix_selection() -> None:
    assert not any(is_valid_alpha_matrix_field(f) for f in _news_fields("vector"))
