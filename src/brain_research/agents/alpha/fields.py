"""Field curation, GICS grouping, and thematic field resolution for alpha research."""

from __future__ import annotations

import logging
from typing import Any, Sequence

from brain_research.domain.alpha import EVENT_TYPE_FIELDS
from brain_research.domain.catalog_data import is_valid_alpha_matrix_field

logger = logging.getLogger(__name__)


def _is_invalid_thematic_field(name: str, obj: Any = None) -> bool:
    """[GUARD:THEMATIC_FIELDS] Filter out event fields, synthetic rank derivatives, and noisy datasets."""
    if obj is not None and not is_valid_alpha_matrix_field(obj, min_coverage=0.65):
        return True
    f_low = name.lower().strip()
    if (
        name in EVENT_TYPE_FIELDS
        or f_low.startswith(("fn_", "fnd2_", "fnd6_new", "fnd6_cptnew", "pv13_"))
        or f_low.endswith(
            (
                "_flag",
                "_ft",
                "_currency",
                "_code",
                "_person",
                "_bk",
                "_company_count",
                "_rank_derivative",
                "_derivative",
            )
        )
        or "deferred_tax" in f_low
    ):
        return True
    if obj is not None:
        ds_id = str(getattr(obj, "dataset_id", "") or "").lower()
        subcat = str(getattr(obj, "subcategory", "") or "").lower()
        desc_low = str(getattr(obj, "description", "") or "").lower()
        cat_low = str(getattr(obj, "category", "") or "").lower()
        if (
            ds_id == "fundamental2"
            or ds_id == "model16"
            or ds_id.startswith("model")
            or "footnote" in subcat
            or "forecast type" in desc_low
            or (cat_low == "model" and f_low.endswith("_derivative"))
        ):
            return True
    return False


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
        category = (
            getattr(hypothesis, "category", None)
            or getattr(hypothesis, "anomaly_name", None)
            or (hypothesis.get("category") if isinstance(hypothesis, dict) else None)
        )
        if category:
            query_parts.append(str(category))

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
            logger.debug(
                "Suppressed exception in _resolve_thematic_fields()", exc_info=True
            )
            pass

    from brain_research.application.context_compiler import (
        CANONICAL_FUNDAMENTAL_FIELDS,
        _metric_stem,
    )

    target_cats: set[str] = set()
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
    if packet and not target_cats:
        cats = (
            getattr(packet, "target_categories", None)
            or (packet.get("target_categories") if isinstance(packet, dict) else None)
            or []
        )
        target_cats.update(str(c).lower() for c in cats if c)

    # ADR-178: Dataset-Level Diversity Quota (Scalable across unlimited datasets)
    # Never allow any single dataset_id to monopolize thematic_fields.
    max_fields_per_dataset = 4
    dataset_field_counts: dict[str, int] = {}
    stem_counts: dict[str, int] = {}
    selected_fields: list[str] = []

    def _can_add_field(field_name: str, field_obj: Any) -> bool:
        if (
            not field_name
            or field_name.lower() in excluded_set
            or field_name in selected_fields
        ):
            return False
        if _is_invalid_thematic_field(field_name, field_obj):
            return False
        # 1. Stem diversity guard: at most 2 fields sharing the same metric stem
        stem = _metric_stem(field_name)
        if stem_counts.get(stem, 0) >= 2:
            return False
        # 2. Dataset-level diversity quota: at most 4 fields per dataset_id
        ds_id = str(getattr(field_obj, "dataset_id", "") or "").strip().lower()
        if not ds_id:
            # Fallback to category namespace if dataset_id is missing
            cat_val = str(getattr(field_obj, "category", "") or "").strip().lower()
            ds_id = f"cat_{cat_val}" if cat_val else "general"
        if dataset_field_counts.get(ds_id, 0) >= max_fields_per_dataset:
            return False
        return True

    def _record_field(field_name: str, field_obj: Any) -> None:
        selected_fields.append(field_name)
        stem = _metric_stem(field_name)
        stem_counts[stem] = stem_counts.get(stem, 0) + 1
        ds_id = str(getattr(field_obj, "dataset_id", "") or "").strip().lower()
        if not ds_id:
            cat_val = str(getattr(field_obj, "category", "") or "").strip().lower()
            ds_id = f"cat_{cat_val}" if cat_val else "general"
        dataset_field_counts[ds_id] = dataset_field_counts.get(ds_id, 0) + 1

    # 1. Vector RAG Search Results (Semantic Relevance)
    for name in vector_field_names:
        if len(selected_fields) >= max_fields:
            break
        f_obj = field_map.get(name) if isinstance(field_map, dict) else None
        if _can_add_field(name, f_obj):
            _record_field(name, f_obj)

    # 2. Canonical Fundamental Anchors (Core Accounting Primitives)
    for name in all_names:
        if len(selected_fields) >= max_fields:
            break
        if name.lower() in CANONICAL_FUNDAMENTAL_FIELDS:
            f_obj = field_map.get(name) if isinstance(field_map, dict) else None
            if _can_add_field(name, f_obj):
                _record_field(name, f_obj)

    # 3. Category-Aligned Exploration Fields (Target Hypothesis Categories)
    if target_cats:
        for name in all_names:
            if len(selected_fields) >= max_fields:
                break
            f_obj = field_map.get(name) if isinstance(field_map, dict) else None
            if f_obj is not None:
                f_cat = str(getattr(f_obj, "category", "") or "").lower()
                if any(tc in f_cat for tc in target_cats):
                    if _can_add_field(name, f_obj):
                        _record_field(name, f_obj)

    # ADR-178: Truncate at Empty (Quality Over Quantity)
    # Completely eliminated Alphabetical Remainder dumping ('regular' list).
    # If vector search and category alignment only yield N < max_fields relevant fields,
    # return exactly N fields. Never dump arbitrary A-Z catalog fields into context.
    return selected_fields[:max_fields]
