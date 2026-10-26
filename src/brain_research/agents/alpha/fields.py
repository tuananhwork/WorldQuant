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


class _ThematicFieldResolution:
    """Method-object form of `_resolve_thematic_fields`: locals become attributes, phases become methods."""

    def __init__(
        self,
        catalog: Any,
        hypothesis: Any | None,
        packet: Any | None,
        max_fields: int,
        excluded_field_names: Sequence[str] | set[str] | None,
        reflection_directives: Sequence[str] | None,
        economic_diagnosis: str | None,
        candidate_expression: str | None,
    ) -> None:
        self.catalog = catalog
        self.hypothesis = hypothesis
        self.packet = packet
        self.max_fields = max_fields
        self.excluded_field_names = excluded_field_names
        self.reflection_directives = reflection_directives
        self.economic_diagnosis = economic_diagnosis
        self.candidate_expression = candidate_expression

    def run(self) -> list[str]:
        if self.catalog is None:
            return []

        self.field_map = getattr(self.catalog, "field_map", {})
        self.all_names = sorted(list(getattr(self.catalog, "field_names", [])))
        if not self.all_names and hasattr(self.catalog, "fields"):
            self.all_names = sorted(
                [getattr(f, "name", str(f)) for f in self.catalog.fields]
            )

        self.excluded_set = {
            str(f).lower().strip() for f in (self.excluded_field_names or []) if f
        }

        # Extract search query components
        self._build_query_text()

        # 1. Try vector store search if query is present
        self._vector_candidates()

        from brain_research.application.context_compiler_support import (
            CANONICAL_FUNDAMENTAL_FIELDS,
        )

        self.target_cats: set[str] = set()
        self._resolve_target_categories()
        # ADR-178: Dataset-Level Diversity Quota (Scalable across unlimited datasets)
        # Never allow any single dataset_id to monopolize thematic_fields.
        self.max_fields_per_dataset = 4
        self.dataset_field_counts: dict[str, int] = {}
        self.stem_counts: dict[str, int] = {}
        self.selected_fields: list[str] = []

        # 1. Vector RAG Search Results (Semantic Relevance)
        for self.name in self.vector_field_names:
            if len(self.selected_fields) >= self.max_fields:
                break
            self.f_obj = (
                self.field_map.get(self.name)
                if isinstance(self.field_map, dict)
                else None
            )
            if self._can_add_field(self.name, self.f_obj):
                self._record_field(self.name, self.f_obj)

        # 2. Canonical Fundamental Anchors (Core Accounting Primitives)
        for self.name in self.all_names:
            if len(self.selected_fields) >= self.max_fields:
                break
            if self.name.lower() in CANONICAL_FUNDAMENTAL_FIELDS:
                self.f_obj = (
                    self.field_map.get(self.name)
                    if isinstance(self.field_map, dict)
                    else None
                )
                if self._can_add_field(self.name, self.f_obj):
                    self._record_field(self.name, self.f_obj)

        # 3. Category-Aligned Exploration Fields (Target Hypothesis Categories)
        if self.target_cats:
            for self.name in self.all_names:
                if len(self.selected_fields) >= self.max_fields:
                    break
                self.f_obj = (
                    self.field_map.get(self.name)
                    if isinstance(self.field_map, dict)
                    else None
                )
                if self.f_obj is not None:
                    self.f_cat = str(getattr(self.f_obj, "category", "") or "").lower()
                    if any(tc in self.f_cat for tc in self.target_cats):
                        if self._can_add_field(self.name, self.f_obj):
                            self._record_field(self.name, self.f_obj)

        # ADR-178: Truncate at Empty (Quality Over Quantity)
        # Completely eliminated Alphabetical Remainder dumping ('regular' list).
        # If vector search and category alignment only yield N < max_fields relevant fields,
        # return exactly N fields. Never dump arbitrary A-Z catalog fields into context.
        return self.selected_fields[: self.max_fields]

    def _build_query_text(self) -> None:
        """Compose the semantic query from the hypothesis, packet and directives."""
        self.query_parts: list[str] = []
        if self.hypothesis:
            self.statement = getattr(self.hypothesis, "statement", None) or (
                self.hypothesis.get("statement")
                if isinstance(self.hypothesis, dict)
                else None
            )
            if self.statement:
                self.query_parts.append(str(self.statement))
            self.category = (
                getattr(self.hypothesis, "category", None)
                or getattr(self.hypothesis, "anomaly_name", None)
                or (
                    self.hypothesis.get("category")
                    if isinstance(self.hypothesis, dict)
                    else None
                )
            )
            if self.category:
                self.query_parts.append(str(self.category))

        if self.packet:
            self.title = getattr(self.packet, "title", None) or (
                self.packet.get("title") if isinstance(self.packet, dict) else None
            )
            if self.title:
                self.query_parts.append(str(self.title))
            self.hyp = getattr(self.packet, "hypothesis", None) or (
                self.packet.get("hypothesis") if isinstance(self.packet, dict) else None
            )
            if self.hyp and self.hyp not in self.query_parts:
                self.query_parts.append(str(self.hyp))

        if self.economic_diagnosis:
            self.query_parts.append(str(self.economic_diagnosis))

        if self.reflection_directives:
            for self.rd in self.reflection_directives:
                if self.rd:
                    self.query_parts.append(str(self.rd))

        self.query_text = " ".join(self.query_parts).strip()

    def _vector_candidates(self) -> None:
        """Search vector-indexed datafields for the query."""
        self.vector_field_names: list[str] = []
        if self.query_text:
            try:
                from brain_research.adapters.vector_store import (
                    search_vector_datafields,
                )

                self.v_results = search_vector_datafields(
                    self.query_text, top_k=self.max_fields * 2
                )
                for self.item in self.v_results:
                    self.f_name = self.item.get("name")
                    if (
                        self.f_name
                        and self.f_name.lower() not in self.excluded_set
                        and self.f_name in self.all_names
                    ):
                        if self.f_name not in self.vector_field_names:
                            self.vector_field_names.append(self.f_name)
            except Exception:
                logger.debug(
                    "Suppressed exception in _resolve_thematic_fields()", exc_info=True
                )
                pass

    def _resolve_target_categories(self) -> None:
        """Collect target categories from the hypothesis or packet."""
        if self.hypothesis:
            self.cats = (
                getattr(self.hypothesis, "target_categories", None)
                or (
                    self.hypothesis.get("target_categories")
                    if isinstance(self.hypothesis, dict)
                    else None
                )
                or []
            )
            self.target_cats.update(str(c).lower() for c in self.cats if c)
        if self.packet and not self.target_cats:
            self.cats = (
                getattr(self.packet, "target_categories", None)
                or (
                    self.packet.get("target_categories")
                    if isinstance(self.packet, dict)
                    else None
                )
                or []
            )
            self.target_cats.update(str(c).lower() for c in self.cats if c)

    def _can_add_field(self, field_name: str, field_obj: Any) -> bool:
        from brain_research.application.context_compiler_support import _metric_stem

        if (
            not field_name
            or field_name.lower() in self.excluded_set
            or field_name in self.selected_fields
        ):
            return False
        if _is_invalid_thematic_field(field_name, field_obj):
            return False
        # 1. Stem diversity guard: at most 2 fields sharing the same metric stem
        stem = _metric_stem(field_name)
        if self.stem_counts.get(stem, 0) >= 2:
            return False
        # 2. Dataset-level diversity quota: at most 4 fields per dataset_id
        ds_id = str(getattr(field_obj, "dataset_id", "") or "").strip().lower()
        if not ds_id:
            # Fallback to category namespace if dataset_id is missing
            cat_val = str(getattr(field_obj, "category", "") or "").strip().lower()
            ds_id = f"cat_{cat_val}" if cat_val else "general"
        if self.dataset_field_counts.get(ds_id, 0) >= self.max_fields_per_dataset:
            return False
        return True

    def _record_field(self, field_name: str, field_obj: Any) -> None:
        from brain_research.application.context_compiler_support import _metric_stem

        self.selected_fields.append(field_name)
        stem = _metric_stem(field_name)
        self.stem_counts[stem] = self.stem_counts.get(stem, 0) + 1
        ds_id = str(getattr(field_obj, "dataset_id", "") or "").strip().lower()
        if not ds_id:
            cat_val = str(getattr(field_obj, "category", "") or "").strip().lower()
            ds_id = f"cat_{cat_val}" if cat_val else "general"
        self.dataset_field_counts[ds_id] = self.dataset_field_counts.get(ds_id, 0) + 1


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
    return _ThematicFieldResolution(
        catalog=catalog,
        hypothesis=hypothesis,
        packet=packet,
        max_fields=max_fields,
        excluded_field_names=excluded_field_names,
        reflection_directives=reflection_directives,
        economic_diagnosis=economic_diagnosis,
        candidate_expression=candidate_expression,
    ).run()
