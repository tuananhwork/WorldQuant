"""Field curation, GICS grouping, and thematic field resolution for alpha research."""

from __future__ import annotations

import logging
import re
from typing import Any, Sequence

logger = logging.getLogger(__name__)

def _curate_grouping_fields(catalog: Any, max_fields: int = 8) -> list[str]:
    """Curate a concise list of common categorical grouping fields to prevent token bloat.

    Limits to at most max_fields (default 8) common groupings (e.g. subindustry, industry, sector,
    market, exchange, country) while filtering out synthetic / granular classification fields (pv13_...).
    """
    if not hasattr(catalog, "grouping_fields"):
        return []
    raw_fields: list[str] = getattr(catalog, "grouping_fields", []) or []
    canonical_priority = [
        "subindustry",
        "industry",
        "sector",
        "market",
        "exchange",
        "country",
    ]
    curated: list[str] = []
    raw_lower_map = {str(f).lower(): str(f) for f in raw_fields}
    for p in canonical_priority:
        if p in raw_lower_map and raw_lower_map[p] not in curated:
            curated.append(raw_lower_map[p])

    for f in raw_fields:
        f_str = str(f)
        if f_str not in curated and not f_str.lower().startswith("pv13_"):
            curated.append(f_str)
        if len(curated) >= max_fields:
            break

    if not curated:
        for f in raw_fields:
            f_str = str(f)
            if f_str not in curated:
                curated.append(f_str)
            if len(curated) >= max_fields:
                break

    return curated[:max_fields]


def _resolve_thematic_fields(
    catalog: Any,
    hypothesis: Any | None = None,
    packet: Any | None = None,
    max_fields: int = 50,
    *,
    excluded_field_names: Sequence[str] | set[str] | None = None,
    reflection_directives: Sequence[str] | None = None,
    economic_diagnosis: str | None = None,
    candidate_expression: str | None = None,
) -> list[str]:
    """Resolve thematic fields using Vector/Hybrid semantic search and strict blacklisting."""
    if catalog is None:
        return []

    from brain_research.domain.alpha import EVENT_TYPE_FIELDS

    field_map = getattr(catalog, "field_map", {})
    all_names = sorted(list(getattr(catalog, "field_names", [])))
    if not all_names and hasattr(catalog, "fields"):
        all_names = sorted([getattr(f, "name", str(f)) for f in catalog.fields])

    excluded_set = {str(f).lower().strip() for f in (excluded_field_names or []) if f}

    # Extract search query components
    query_parts: list[str] = []
    if hypothesis:
        statement = getattr(hypothesis, "statement", None) or (
            hypothesis.get("statement") if isinstance(hypothesis, dict) else None
        )
        if statement:
            query_parts.append(str(statement))
        theme = (
            getattr(hypothesis, "theme", None)
            or getattr(hypothesis, "anomaly_name", None)
            or (hypothesis.get("theme") if isinstance(hypothesis, dict) else None)
        )
        if theme:
            query_parts.append(str(theme))

    if packet:
        title = getattr(packet, "title", None) or (
            packet.get("title") if isinstance(packet, dict) else None
        )
        if title:
            query_parts.append(str(title))
        hyp = getattr(packet, "hypothesis", None) or (
            packet.get("hypothesis") if isinstance(packet, dict) else None
        )
        if hyp and hyp not in query_parts:
            query_parts.append(str(hyp))

    if economic_diagnosis:
        query_parts.append(str(economic_diagnosis))

    if reflection_directives:
        for rd in reflection_directives:
            if rd:
                query_parts.append(str(rd))

    query_text = " ".join(query_parts).strip()

    # 1. Try vector store search if query is present
    vector_field_names: list[str] = []
    if query_text:
        try:
            from brain_research.adapters.vector_store import search_vector_datafields

            v_results = search_vector_datafields(query_text, top_k=max_fields * 2)
            for item in v_results:
                f_name = item.get("name")
                if (
                    f_name
                    and f_name.lower() not in excluded_set
                    and f_name in all_names
                ):
                    if f_name not in vector_field_names:
                        vector_field_names.append(f_name)
        except Exception:
            pass

    from brain_research.application.context_compiler import (
        CANONICAL_FUNDAMENTAL_FIELDS,
        _metric_stem,
    )

    def _is_invalid_thematic_field(name: str, obj: Any) -> bool:
        f_low = name.lower()
        if (
            name in EVENT_TYPE_FIELDS
            or f_low.startswith(("fn_", "fnd2_", "fnd6_new", "fnd6_cptnew", "pv13_"))
            or f_low.endswith(("_flag", "_ft", "_currency", "_code", "_person", "_bk", "_company_count"))
            or "deferred_tax" in f_low
        ):
            return True
        if obj is not None:
            if getattr(obj, "is_event", False) or getattr(obj, "event", False):
                return True
            dtype = (
                str(getattr(obj, "data_type", getattr(obj, "type", "")) or "")
                .strip()
                .lower()
            )
            if dtype in {"event", "event_type", "event-type", "vector", "group", "classification"}:
                return True
            ds_id = str(getattr(obj, "dataset_id", "") or "").lower()
            subcat = str(getattr(obj, "subcategory", "") or "").lower()
            desc_low = str(getattr(obj, "description", "") or "").lower()
            if ds_id == "fundamental2" or "footnote" in subcat or "forecast type" in desc_low:
                return True
            cov = getattr(obj, "coverage", None)
            if cov is not None:
                eff_cov = (
                    0.90
                    if f_low in CANONICAL_FUNDAMENTAL_FIELDS and float(cov) >= 0.50
                    else float(cov)
                )
                if eff_cov < 0.65:
                    return True
        return False

    target_cats: set[str] = set()
    target_kws: set[str] = set()
    if hypothesis:
        cats = (
            getattr(hypothesis, "target_categories", None)
            or (
                hypothesis.get("target_categories")
                if isinstance(hypothesis, dict)
                else None
            )
            or []
        )
        target_cats.update(str(c).lower() for c in cats if c)
        kws = (
            getattr(hypothesis, "target_field_keywords", None)
            or (
                hypothesis.get("target_field_keywords")
                if isinstance(hypothesis, dict)
                else None
            )
            or []
        )
        for k in kws:
            if k:
                k_low = str(k).lower().strip()
                if k_low not in excluded_set:
                    target_kws.add(k_low)
                    k_snake = re.sub(r"[^a-z0-9]+", "_", k_low).strip("_")
                    if k_snake and k_snake not in excluded_set:
                        target_kws.add(k_snake)
    if packet and not target_cats:
        cats = (
            getattr(packet, "target_categories", None)
            or (packet.get("target_categories") if isinstance(packet, dict) else None)
            or []
        )
        target_cats.update(str(c).lower() for c in cats if c)

    prioritized: list[str] = []
    regular: list[str] = []
    stem_counts: dict[str, int] = {}

    # First add vector search results if valid and not stem-saturated
    for name in vector_field_names:
        if name.lower() in excluded_set:
            continue
        f_obj = field_map.get(name) if isinstance(field_map, dict) else None
        if _is_invalid_thematic_field(name, f_obj):
            continue
        stem = _metric_stem(name)
        if stem_counts.get(stem, 0) >= 2:
            continue
        prioritized.append(name)
        stem_counts[stem] = stem_counts.get(stem, 0) + 1

    # Then check metadata matches from all_names (canonical fundamental fields and keyword matches first)
    sorted_all_names = sorted(
        all_names,
        key=lambda n: (
            0 if n.lower() in CANONICAL_FUNDAMENTAL_FIELDS else 1,
            0 if target_kws and any(kw in n.lower() for kw in target_kws) else 1,
            n,
        ),
    )
    for name in sorted_all_names:
        if name.lower() in excluded_set or name in prioritized:
            continue
        f_obj = field_map.get(name) if isinstance(field_map, dict) else None
        if _is_invalid_thematic_field(name, f_obj):
            continue
        f_cat = str(getattr(f_obj, "category", "") or "").lower()
        is_match = False
        if target_cats and any(tc in f_cat for tc in target_cats):
            is_match = True
        if target_kws and any(kw in name.lower() for kw in target_kws):
            is_match = True

        if is_match:
            stem = _metric_stem(name)
            if stem_counts.get(stem, 0) < 2:
                prioritized.append(name)
                stem_counts[stem] = stem_counts.get(stem, 0) + 1
        else:
            regular.append(name)

    combined = [f for f in (prioritized + regular) if f.lower() not in excluded_set]
    return combined[:max_fields]


