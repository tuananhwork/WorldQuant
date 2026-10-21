"""Tools engine for Autonomous DataCartographer Agent (ADR-181).

Provides 4 dedicated catalog exploration tools:
1. find_fields_by_semantic_concept: Semantic search across vector store Qdrant.
2. search_fields_by_exact_terms: Exact/lexical search matching terms across names/descriptions.
3. explore_dataset_catalog: Browse datafields belonging to a specific dataset ID.
4. inspect_field_specs: Detailed technical specification and contract inspector.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from brain_research.domain.alpha import BrainCatalog, default_catalog

logger = logging.getLogger(__name__)


class DataCartographerTools:
    """Tool execution harness for the DataCartographerAgent."""

    def __init__(self, catalog: BrainCatalog | None = None) -> None:
        self.catalog = catalog or default_catalog()
        self._field_map = {f.name.lower(): f for f in self.catalog.fields}
        self._all_names = sorted(list(self._field_map.keys()))

    def find_fields_by_semantic_concept(
        self,
        concept_query: str,
        category: str | None = None,
        min_coverage: float = 0.65,
        top_k: int = 8,
    ) -> list[dict[str, Any]]:
        """Search catalog datafields using vector semantic search matching economic concepts.

        Args:
            concept_query: Natural language description of the target financial variable
            category: Optional category filter (e.g. 'ANALYST', 'OPTION', 'PRICE_VOLUME', 'FUNDAMENTAL')
            min_coverage: Minimum required cross-sectional data coverage (default: 0.65)
            top_k: Maximum number of fields to return (default: 8)

        Returns:
            List of matching datafields with metadata dicts.
        """
        clean_query = str(concept_query or "").strip()
        if not clean_query:
            return []

        results: list[dict[str, Any]] = []
        try:
            from brain_research.adapters.vector_store import (
                get_embedding_model,
                get_vector_store_client,
                search_vector_datafields,
            )

            client = get_vector_store_client()
            model = get_embedding_model()
            raw_vfr = search_vector_datafields(
                query=clean_query,
                top_k=top_k * 3,
                filter_regular=True,
                client=client,
                model=model,
            )
            for item in raw_vfr:
                fname = (
                    item.get("name")
                    if isinstance(item, dict)
                    else getattr(item, "name", None)
                )
                if not fname:
                    continue
                f_meta = self._field_map.get(str(fname).lower())
                if not f_meta:
                    continue

                # Category filter
                if category:
                    f_cat = str(getattr(f_meta, "category", "") or "").upper()
                    if f_cat != str(category).strip().upper():
                        continue

                # Coverage filter
                cov = getattr(f_meta, "coverage", None)
                if cov is not None and float(cov) < min_coverage:
                    continue

                score = float(item.get("score", 0.0)) if isinstance(item, dict) else 0.0
                results.append(
                    {
                        "name": f_meta.name,
                        "category": str(f_meta.category or ""),
                        "dataset_id": str(getattr(f_meta, "dataset_id", "") or ""),
                        "coverage": float(f_meta.coverage)
                        if f_meta.coverage is not None
                        else 1.0,
                        "data_type": str(f_meta.data_type or "matrix"),
                        "nature": str(getattr(f_meta, "nature", "") or "MARKET_DAILY"),
                        "update_frequency": str(
                            getattr(f_meta, "update_frequency", "") or "daily"
                        ),
                        "description": str(f_meta.description or ""),
                        "similarity_score": round(score, 4),
                    }
                )
                if len(results) >= top_k:
                    break
        except Exception as exc:
            logger.debug(
                "DataCartographerTools: semantic search exception (%s), falling back to lexical",
                exc,
            )

        # Hybrid Search: prioritize exact term matches (e.g. 'volume' in query matches 'volume' field)
        lexical_matches = self.search_fields_by_exact_terms(
            terms=clean_query,
            category=category,
            limit=3,
            filter_regular=True,
        )
        combined: list[dict[str, Any]] = []
        for item in lexical_matches:
            # High-relevance lexical match (exact name match or multiple token match)
            if item.get("match_relevance", 0) >= 50:
                combined.append(item)
        for item in results:
            if not any(c["name"] == item["name"] for c in combined):
                combined.append(item)
        if len(combined) < top_k:
            for item in lexical_matches:
                if not any(c["name"] == item["name"] for c in combined):
                    combined.append(item)

        return combined[:top_k]

    def search_fields_by_exact_terms(
        self,
        terms: str,
        category: str | None = None,
        limit: int = 10,
        filter_regular: bool = True,
    ) -> list[dict[str, Any]]:
        """Search fields by exact term match across field names and descriptions.

        Ideal for finding concrete identified variables (such as 'volume', 'adv20', 'cap', 'pcr_oi').

        Args:
            terms: Space-separated keywords to search for
            category: Optional category filter
            limit: Maximum number of fields to return
            filter_regular: Exclude event-only discrete datafields (is_event == True)

        Returns:
            List of matching datafield dicts.
        """
        clean_terms = [t.lower().strip() for t in str(terms or "").split() if t.strip()]
        if not clean_terms:
            return []

        matches: list[tuple[int, dict[str, Any]]] = []
        for name in self._all_names:
            f_meta = self._field_map[name]
            is_ev = bool(getattr(f_meta, "is_event", False))
            # [GUARD:EVENT_FIELD_LEAKAGE] Filter out event-only fields for regular alpha formulas
            if filter_regular and is_ev:
                continue

            f_cat = str(getattr(f_meta, "category", "") or "").upper()
            if category and f_cat != str(category).strip().upper():
                continue

            desc = str(getattr(f_meta, "description", "") or "").lower()
            name_low = name.lower()

            # Score match relevance: exact name match > name token match > description match
            common_generic_terms = {
                "equity",
                "price",
                "return",
                "returns",
                "option",
                "options",
                "volume",
                "day",
                "days",
                "trailing",
                "quarterly",
                "annual",
                "rate",
                "value",
                "total",
                "ratio",
                "share",
                "shares",
                "open",
                "close",
                "high",
                "low",
            }
            match_score = 0
            is_exact = any(t == name_low for t in clean_terms)
            if is_exact:
                if len(clean_terms) >= 2 and name_low in common_generic_terms:
                    match_score += 5
                else:
                    match_score += 100
            if all(t in name_low for t in clean_terms):
                match_score += 50
            elif not is_exact and any(
                t in name_low or (len(t) >= 4 and name_low in t) for t in clean_terms
            ):
                match_score += 30

            clean_phrase = " ".join(clean_terms)
            if len(clean_phrase) >= 6 and clean_phrase in desc:
                match_score += 90
            elif all(t in desc for t in clean_terms if len(t) >= 4):
                match_score += 40
            elif any(t in desc for t in clean_terms if len(t) >= 4):
                match_score += 10

            if match_score > 0:
                cov = getattr(f_meta, "coverage", None)
                matches.append(
                    (
                        match_score,
                        {
                            "name": f_meta.name,
                            "category": str(f_meta.category or ""),
                            "dataset_id": str(getattr(f_meta, "dataset_id", "") or ""),
                            "coverage": float(cov) if cov is not None else 1.0,
                            "data_type": str(f_meta.data_type or "matrix"),
                            "is_event_field": is_ev,
                            "is_regular_compatible": not is_ev,
                            "nature": str(
                                getattr(f_meta, "nature", "") or "MARKET_DAILY"
                            ),
                            "update_frequency": str(
                                getattr(f_meta, "update_frequency", "") or "daily"
                            ),
                            "description": str(f_meta.description or ""),
                            "match_relevance": match_score,
                            "similarity_score": round(match_score / 100.0, 4),
                        },
                    )
                )

        matches.sort(key=lambda m: (-m[0], m[1]["name"]))
        return [m[1] for m in matches[:limit]]

    def explore_dataset_catalog(
        self,
        dataset_id: str,
        limit: int = 15,
        filter_regular: bool = True,
    ) -> list[dict[str, Any]]:
        """Browse datafields belonging directly to a specific dataset ID.

        Allows exploration of target datasets allocated by ResearchManager (e.g. 'analyst4', 'fundamental2', 'option8').

        Args:
            dataset_id: Exact dataset ID (e.g. 'pv1', 'option8', 'analyst4', 'fundamental6')
            limit: Maximum number of fields to return
            filter_regular: Exclude event-only discrete datafields (is_event == True)

        Returns:
            List of datafield dicts belonging to the dataset.
        """
        ds_clean = str(dataset_id or "").strip().lower()
        if not ds_clean:
            return []

        results: list[dict[str, Any]] = []
        for name in self._all_names:
            f_meta = self._field_map[name]
            is_ev = bool(getattr(f_meta, "is_event", False))
            # [GUARD:EVENT_FIELD_LEAKAGE] Filter out event-only fields for regular alpha formulas
            if filter_regular and is_ev:
                continue

            f_ds = str(getattr(f_meta, "dataset_id", "") or "").strip().lower()
            if f_ds == ds_clean:
                cov = getattr(f_meta, "coverage", None)
                results.append(
                    {
                        "name": f_meta.name,
                        "category": str(f_meta.category or ""),
                        "dataset_id": f_ds,
                        "coverage": float(cov) if cov is not None else 1.0,
                        "data_type": str(f_meta.data_type or "matrix"),
                        "is_event_field": is_ev,
                        "is_regular_compatible": not is_ev,
                        "nature": str(getattr(f_meta, "nature", "") or "MARKET_DAILY"),
                        "update_frequency": str(
                            getattr(f_meta, "update_frequency", "") or "daily"
                        ),
                        "description": str(f_meta.description or ""),
                    }
                )
                if len(results) >= limit:
                    break
        return results

    def inspect_field_specs(
        self,
        field_names: Sequence[str],
    ) -> list[dict[str, Any]]:
        """Inspect detailed technical contracts and specifications for candidate field names.

        Verifies coverage, data type (matrix vs vector), event status, universe support, and unit scale.

        Args:
            field_names: List of field names to inspect

        Returns:
            List of full specification dicts.
        """
        specs: list[dict[str, Any]] = []
        for name in field_names:
            clean_name = str(name or "").strip()
            f_meta = self._field_map.get(clean_name.lower())
            if not f_meta:
                specs.append(
                    {
                        "name": clean_name,
                        "is_valid_catalog_field": False,
                        "error": "Field does not exist in the active catalog",
                    }
                )
                continue

            cov = getattr(f_meta, "coverage", None)
            is_ev = bool(getattr(f_meta, "is_event", False))
            dtype = str(f_meta.data_type or "matrix")
            specs.append(
                {
                    "name": f_meta.name,
                    "is_valid_catalog_field": True,
                    "category": str(f_meta.category or ""),
                    "dataset_id": str(getattr(f_meta, "dataset_id", "") or ""),
                    "data_type": dtype,
                    "is_matrix": dtype == "matrix",
                    "is_vector": dtype in ("vector", "vector_aggregate"),
                    "requires_vector_aggregation": dtype
                    in ("vector", "vector_aggregate"),
                    "is_event_field": is_ev,
                    "is_regular_compatible": not is_ev,
                    "coverage": float(cov) if cov is not None else 1.0,
                    "delay": getattr(f_meta, "delay", 1),
                    "universe": str(getattr(f_meta, "universe", "") or "TOP3000"),
                    "nature": str(getattr(f_meta, "nature", "") or "MARKET_DAILY"),
                    "update_frequency": str(
                        getattr(f_meta, "update_frequency", "") or "daily"
                    ),
                    "unit": str(getattr(f_meta, "unit", "") or "dimensionless"),
                    "description": str(f_meta.description or ""),
                }
            )
        return specs
