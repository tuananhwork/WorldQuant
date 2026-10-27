"""Context compiler vector: is_short_horizon_context, _atomize_data_descriptions, _VectorDescriptionRetrieval."""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from typing import Any

from brain_research.application.context_compiler_support import (
    _universe_covers,
    is_field_incompatible_with_short_horizon,
)
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.models_research import ResearchPacket
from brain_research.domain.transformations import (
    parse_fast_expr as parse_fast_expr,
)

logger = logging.getLogger(__name__)


SHORT_HORIZON_TOPICS: tuple[str, ...] = (
    "VOLUME_LIQUIDITY",
    "PRICE_MOMENTUM_REVERSAL",
    "INTRADAY",
    "VOLATILITY_RISK",
)


def is_short_horizon_context(
    topic: str | None = None,
    target_horizon_days: int | None = None,
    packet: ResearchPacket | Any | None = None,
) -> bool:
    """Check if execution context is short/medium-horizon (horizon <= 30 days or liquidity/momentum/intraday/volatility topics)."""
    if target_horizon_days is not None and target_horizon_days <= 30:
        return True
    if packet is not None:
        if hasattr(packet, "horizon") and packet.horizon:
            val = getattr(packet.horizon, "value", None)
            if isinstance(val, int) and val <= 30:
                return True
        h_days = getattr(packet, "target_horizon_days", None)
        if isinstance(h_days, int) and h_days <= 30:
            return True
        p_topic = getattr(packet, "topic", None)
        if p_topic and any(t in str(p_topic).upper() for t in SHORT_HORIZON_TOPICS):
            return True
    if topic and any(t in str(topic).upper() for t in SHORT_HORIZON_TOPICS):
        return True
    return False


def _atomize_data_descriptions(descriptions: Sequence[str]) -> list[str]:
    """Split compound descriptions into single-variable atomic queries (ADR-171).

    Prevents embedding centroid drift when LLM groups multiple accounting or market metrics
    into a single long prose clause.
    """
    if not descriptions:
        return []

    atomic_queries: list[str] = []
    split_pattern = re.compile(
        r";\s*|,\s*(?:and|as well as|alongside|with)\s+|\s+(?:as well as|alongside)\s+|,\s*",
        re.IGNORECASE,
    )

    for d in descriptions:
        d_clean = str(d).strip()
        if not d_clean:
            continue
        parts = split_pattern.split(d_clean)
        expanded_parts: list[str] = []
        for p in parts:
            if " and " in p and not any(
                term in p.lower()
                for term in (
                    "profit and loss",
                    "research and development",
                    "bid and ask",
                )
            ):
                expanded_parts.extend(re.split(r"\s+and\s+", p, flags=re.IGNORECASE))
            else:
                expanded_parts.append(p)

        for p in expanded_parts:
            p_strip = p.strip()
            p_strip = re.sub(
                r"^(?:and|with|as well as|alongside|or)\s+",
                "",
                p_strip,
                flags=re.IGNORECASE,
            ).strip()
            p_strip = re.sub(
                r"\s+(?:and|with|as well as|alongside|or)$",
                "",
                p_strip,
                flags=re.IGNORECASE,
            ).strip()
            if len(p_strip) >= 6:
                atomic_queries.append(p_strip)

    seen: set[str] = set()
    result: list[str] = []
    for q in atomic_queries:
        q_low = q.lower()
        if q_low not in seen:
            seen.add(q_low)
            result.append(q)
    return result or [str(d).strip() for d in descriptions if str(d).strip()]


class _VectorDescriptionRetrieval:
    """Method-object form of `retrieve_fields_by_vector_descriptions`: locals become attributes, phases become methods."""

    def __init__(
        self,
        catalog: BrainCatalog | Any,
        packet: ResearchPacket,
        topic: str | None,
        region: str | None,
        delay: int | None,
        universe: str | None,
        min_coverage: float | None,
        excluded_field_names: list[str] | set[str] | None,
        expected_lineage_id: str | None,
        expected_context_snapshot_hash: str | None,
        regular_inputs_only: bool,
    ) -> None:
        self.catalog = catalog
        self.packet = packet
        self.topic = topic
        self.region = region
        self.delay = delay
        self.universe = universe
        self.min_coverage = min_coverage
        self.excluded_field_names = excluded_field_names
        self.expected_lineage_id = expected_lineage_id
        self.expected_context_snapshot_hash = expected_context_snapshot_hash
        self.regular_inputs_only = regular_inputs_only

    def run(self) -> list[str]:
        self._check_lineage()

        self._collect_descriptions()
        self._index_catalog_fields()
        self._prepare_vector_search()

        # ADR-179: Concept-by-Concept Stratified Atomic Allocation
        # Guaranteed representation: ensure every atomic description in descriptions contributes
        # at least 1-2 representative fields, preventing options from monopolizing volume/analyst.
        if self.descriptions:
            self._search_per_description()

        # Global fallback if fewer than 3 fields selected across all descriptions
        self._search_combined_fallback()

        # Check if a classification / grouping field is present
        self._ensure_group_and_frequency_mix()

        # Return between 4 and 8 fields for balanced, parsimonious context
        return self.selected[:8]

    def field_value(self, meta: Any, key: str, default: Any = None) -> Any:
        return (
            meta.get(key, default)
            if isinstance(meta, dict)
            else getattr(meta, key, default)
        )

    def try_add(self, f: str) -> bool:
        self.f_clean = str(f).strip()
        self.f_low = self.f_clean.lower()
        self.meta_item = self.field_meta_by_name.get(self.f_low)
        if (
            not self.f_clean
            or self.f_low in self.seen
            or self.f_low in self.excluded_set
            or self.meta_item is None
            or self.f_low
            not in {name.lower() for name in self.available_catalog_fields}
        ):
            return False
        # ADR-178 / ADR-179: Dataset-Level Diversity Quota (<= 4 fields per dataset_id)
        self.ds_id = (
            str(self.field_value(self.meta_item, "dataset_id") or "").strip().lower()
        )
        if not self.ds_id:
            self.cat_val = (
                str(self.field_value(self.meta_item, "category") or "").strip().lower()
            )
            self.ds_id = f"cat_{self.cat_val}" if self.cat_val else "general"
        if self.dataset_field_counts.get(self.ds_id, 0) >= self.max_fields_per_dataset:
            return False
        if (
            self.regular_inputs_only
            and self.field_value(self.meta_item, "is_event") is True
        ):
            return False
        if self.region:
            self.field_region = self.field_value(self.meta_item, "region")
            if not self.field_region or str(self.field_region).upper() not in {
                str(self.region).upper(),
                "GLO",
                "GLOBAL",
            }:
                return False
        if self.delay is not None:
            self.field_delay = self.field_value(self.meta_item, "delay")
            self.min_delay = self.field_value(self.meta_item, "min_delay")
            self.max_delay = self.field_value(self.meta_item, "max_delay")
            if self.field_delay is not None and int(self.field_delay) != int(
                self.delay
            ):
                return False
            if (
                self.field_delay is None
                and self.min_delay is not None
                and int(self.delay) < int(self.min_delay)
            ):
                return False
            if (
                self.field_delay is None
                and self.max_delay is not None
                and int(self.delay) > int(self.max_delay)
            ):
                return False
            if (
                self.field_delay is None
                and self.min_delay is None
                and self.max_delay is None
            ):
                return False
        if self.universe:
            self.field_universe = self.field_value(self.meta_item, "universe")
            if not self.field_universe or not _universe_covers(
                self.field_universe, self.universe
            ):
                return False
        self.coverage = self.field_value(self.meta_item, "coverage")
        if self.min_coverage is not None and (
            self.coverage is None or float(self.coverage) < self.min_coverage
        ):
            return False
        if self.short_horizon and is_field_incompatible_with_short_horizon(
            self.f_clean, self.meta_item, is_pure_liquidity_topic=self.pure_liquidity
        ):
            return False
        self.canonical_name = str(
            self.field_value(self.meta_item, "name")
            or self.field_value(self.meta_item, "field_name")
            or self.f_clean
        )
        self.selected.append(self.canonical_name)
        self.seen.add(self.f_low)
        self.dataset_field_counts[self.ds_id] = (
            self.dataset_field_counts.get(self.ds_id, 0) + 1
        )
        return True

    def _check_lineage(self) -> None:
        """Reject stale lineage/snapshot requests."""
        self.lineage_id = getattr(self.packet, "lineage_id", None)
        self.snapshot_hash = getattr(self.packet, "context_snapshot_hash", None)
        if (
            self.expected_lineage_id is not None
            and self.lineage_id != self.expected_lineage_id
        ):
            raise ValueError("stale hypothesis lineage context")
        if (
            self.expected_context_snapshot_hash is not None
            and self.snapshot_hash != self.expected_context_snapshot_hash
        ):
            raise ValueError("stale hypothesis context snapshot")

    def _collect_descriptions(self) -> None:
        """Collect atomized target data descriptions and catalog names."""
        self.raw_names = getattr(self.catalog, "field_names", ())
        self.names_value = (
            self.raw_names() if callable(self.raw_names) else self.raw_names
        )
        if isinstance(self.names_value, (set, list, tuple, frozenset)):
            self.available_catalog_fields = {str(n) for n in self.names_value if str(n)}
        else:
            self.available_catalog_fields = set()

        self.excluded_set = {str(f).lower() for f in (self.excluded_field_names or [])}

        self.raw_descriptions: list[str] = []
        if (
            hasattr(self.packet, "target_field_descriptions")
            and self.packet.target_field_descriptions
        ):
            self.raw_descriptions.extend(
                str(d) for d in self.packet.target_field_descriptions if d
            )
        elif (
            hasattr(self.packet, "target_data_descriptions")
            and self.packet.target_data_descriptions
        ):
            self.raw_descriptions.extend(
                str(d) for d in self.packet.target_data_descriptions if d
            )
        elif (
            hasattr(self.packet, "target_field_keywords")
            and self.packet.target_field_keywords
        ):
            self.raw_descriptions.extend(
                str(k) for k in self.packet.target_field_keywords if k
            )
        elif getattr(self.packet, "hypothesis", None):
            self.raw_descriptions.append(str(self.packet.hypothesis))

        self.descriptions: list[str] = _atomize_data_descriptions(self.raw_descriptions)

    def _index_catalog_fields(self) -> None:
        """Index catalog fields by name and drop fields excluded by policy."""

        self.catalog_fields = list(getattr(self.catalog, "fields", ()) or ())
        self.field_meta_by_name: dict[str, Any] = {}
        for item in self.catalog_fields:
            name = (
                item.get("name") or item.get("field_name") or ""
                if isinstance(item, dict)
                else getattr(item, "name", None) or getattr(item, "field_name", "")
            )
            if name:
                self.field_meta_by_name[str(name).lower()] = item
        if not self.available_catalog_fields:
            self.available_catalog_fields = {
                str(name)
                for name in (
                    item.get("name") or item.get("field_name") or ""
                    if isinstance(item, dict)
                    else getattr(item, "name", None) or getattr(item, "field_name", "")
                    for item in self.catalog_fields
                )
                if name
            }

    def _prepare_vector_search(self) -> None:
        """Prepare horizon context and the vector store client."""
        from brain_research.adapters.vector_store import (
            get_embedding_model,
            get_vector_store_client,
        )

        self.short_horizon = is_short_horizon_context(
            topic=self.topic, packet=self.packet
        )

        self.selected: list[str] = []
        self.seen: set[str] = set()
        self.dataset_field_counts: dict[str, int] = {}
        self.max_fields_per_dataset = 4

        self.pure_liquidity = bool(
            any(
                term in str(self.topic or "").upper()
                for term in ("VOLUME_LIQUIDITY", "INTRADAY")
            )
            or any(
                term in str(getattr(self.packet, "topic", "") or "").upper()
                for term in ("VOLUME_LIQUIDITY", "INTRADAY")
            )
        )

        # ADR-170: Stratified Multi-Intent VFR Allocation
        # Rather than flattening all candidate fields into a single list and truncating,
        # perform dedicated vector search per targeted description to guarantee representation
        # across each distinct economic pillar of the hypothesis (e.g. Analyst + Option).
        self.vs_client = None
        self.vs_model = None
        try:
            self.vs_client = get_vector_store_client()
            self.vs_model = get_embedding_model()
        except Exception:
            logger.debug(
                "Suppressed exception in retrieve_fields_by_vector_descriptions()",
                exc_info=True,
            )
            pass

    def _search_per_description(self) -> None:
        """Run one vector search per target description."""
        from brain_research.adapters.vector_store import (
            batch_search_field_descriptions,
            search_vector_datafields,
        )

        for self.desc in self.descriptions:
            self.picked_for_desc = 0
            # A. Try client-based search_vector_datafields if available
            if self.vs_client is not None and self.vs_model is not None:
                try:
                    self.results = search_vector_datafields(
                        query=self.desc,
                        top_k=8,
                        filter_regular=self.regular_inputs_only,
                        client=self.vs_client,
                        model=self.vs_model,
                    )
                    for item in self.results:
                        self.fname = (
                            item.get("name")
                            if isinstance(item, dict)
                            else getattr(item, "name", None)
                        )
                        if self.fname and self.try_add(self.fname):
                            self.picked_for_desc += 1
                            if self.picked_for_desc >= 2:
                                break
                except Exception:
                    logger.debug(
                        "Suppressed exception in retrieve_fields_by_vector_descriptions()",
                        exc_info=True,
                    )
                    pass

            # B. If this description still has 0 fields, query batch_search_field_descriptions
            if self.picked_for_desc == 0:
                try:
                    self.batch_fields = batch_search_field_descriptions(
                        descriptions=[self.desc],
                        top_k=5,
                        filter_regular=self.regular_inputs_only,
                    )
                    for f in self.batch_fields:
                        if self.try_add(f):
                            self.picked_for_desc += 1
                            if self.picked_for_desc >= 2:
                                break
                except Exception:
                    logger.debug(
                        "Suppressed exception in retrieve_fields_by_vector_descriptions()",
                        exc_info=True,
                    )
                    pass

    def _search_combined_fallback(self) -> None:
        """Fallback search over the combined descriptions."""
        from brain_research.adapters.vector_store import (
            batch_search_field_descriptions,
        )

        if len(self.selected) < 3:
            try:
                self.raw_vector_fields = batch_search_field_descriptions(
                    descriptions=self.descriptions,
                    top_k=5,
                    filter_regular=self.regular_inputs_only,
                )
                for f in self.raw_vector_fields:
                    self.try_add(f)
            except Exception:
                logger.debug(
                    "Suppressed exception in retrieve_fields_by_vector_descriptions()",
                    exc_info=True,
                )
                pass

    def _ensure_group_and_frequency_mix(self) -> None:
        """Ensure a group field and a frequency-balanced selection."""
        self.group_names = {"subindustry", "industry", "sector", "country", "exchange"}
        for item in self.catalog_fields:
            self.fname = self.field_value(item, "name") or self.field_value(
                item, "field_name", ""
            )
            self.fcat = str(self.field_value(item, "category", "") or "").upper()
            self.frole = str(self.field_value(item, "field_role", "") or "").upper()
            self.ftype = str(self.field_value(item, "data_type", "") or "").upper()
            if (
                self.fcat in {"CLASSIFICATION", "GROUP"}
                or self.frole in {"GROUP", "CLASSIFICATION"}
                or self.ftype == "GROUP"
            ):
                self.group_names.add(self.fname.lower())

        self.has_group = any(s.lower() in self.group_names for s in self.selected)
        if not self.has_group:
            for self.cand_grp in ("subindustry", "industry", "sector"):
                if self.try_add(self.cand_grp):
                    break

        # ADR-170: Dynamic Frequency Catalytic Pairing
        # When selected fields contain low-frequency fundamental/analyst metrics (quarterly/monthly/low),
        # ensure at least one daily catalytic market metric (returns, volume, vwap, adv20) is present
        # to provide timing catalysts and avoid tied-rank flatlines.
        from brain_research.domain.catalog_inference import infer_field_frequency

        self.has_low_freq = any(
            infer_field_frequency(s)
            in ("quarterly", "monthly", "low", "semi_annual", "annual")
            for s in self.selected
        )
        self.has_daily_catalyst = any(
            infer_field_frequency(s) in ("daily_market", "daily_matrix")
            or s.lower() in ("returns", "volume", "vwap", "open", "close", "adv20")
            for s in self.selected
        )
        if self.has_low_freq and not self.has_daily_catalyst:
            for self.catalyst_cand in ("returns", "volume", "adv20", "vwap", "close"):
                if self.try_add(self.catalyst_cand):
                    break

        # If still fewer than 4 fields, provide baseline liquid scale field
        if len(self.selected) < 4:
            for self.scale_cand in ("adv20", "volume", "close", "vwap", "cap"):
                if self.try_add(self.scale_cand):
                    if len(self.selected) >= 4:
                        break
