"""Catalog field resolution, arity signature rendering, and prompt field/operator formatting."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Sequence

from brain_research.application.context_compiler import retrieve_semantic_fields
from brain_research.application.context_compiler_support import (
    check_options_coverage_sparsity,
)
from brain_research.application.generation.models import (
    CatalogContextUnsupportedError,
    CompatibleFieldList,
)
from brain_research.application.pipeline_intent_mapper import FieldIntentMapper
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.models_research import ResearchPacket

logger = logging.getLogger(__name__)


def _get_dynamic_prompt_fields() -> tuple[str, ...]:
    try:
        from brain_research.domain.alpha import default_catalog

        fields = tuple(f.name for f in default_catalog().fields)
        if fields:
            return fields
    except Exception:
        logger.debug(
            "Suppressed exception in _get_dynamic_prompt_fields()", exc_info=True
        )
        pass
    try:
        from brain_research.domain.catalog_field_table import BRAIN_FIELDS_CATALOG

        return tuple(f["name"] for f in BRAIN_FIELDS_CATALOG if "name" in f)
    except Exception:
        return ()


CORE_PROMPT_FIELDS: tuple[str, ...] = _get_dynamic_prompt_fields()


class _CatalogFieldResolution:
    """Method-object form of `_resolve_catalog_fields`: locals become attributes, phases become methods."""

    def __init__(self, catalog: BrainCatalog | Any, field_names: Any) -> None:
        self.catalog = catalog
        self.field_names = field_names

    def run(self) -> tuple[list[str], list[str]]:
        if isinstance(self.field_names, str):
            self.field_names = [self.field_names]
        self.raw_available: Any = getattr(self.catalog, "field_names", set())
        if callable(self.raw_available):
            self.raw_available = self.raw_available()
        try:
            self.available = {str(name) for name in (self.raw_available or [])}
        except TypeError:
            self.available = set()

        self.lower_map = {name.lower(): name for name in self.available}
        self.resolved: list[str] = []
        self.unresolved: list[str] = []
        self.raw_names = (
            [self.field_names]
            if isinstance(self.field_names, str)
            else (self.field_names or [])
        )

        self.proxy_map = FieldIntentMapper._approved_proxy_names

        self.catalog_fields = getattr(self.catalog, "fields", [])

        for self.raw_name in self.raw_names:
            if self._resolve_name():
                break

        return self.resolved, self.unresolved

    def _match_catalog_field(self) -> bool:
        """Run one loop iteration; True stops the loop (former ``break``)."""
        self.fname = str(getattr(self.f, "name", "") or "")
        self.fname_low = self.fname.lower()
        self.fdesc = str(getattr(self.f, "description", "") or "")
        self.fdesc_low = self.fdesc.lower()
        self.fcat = str(getattr(self.f, "category", "") or "").upper()
        self.clean_fname = re.sub(r"[^a-z0-9]", "", self.fname_low)

        if (
            self.fname_low.endswith(
                (
                    "_flag",
                    "_ft",
                    "_currency",
                    "_code",
                    "_person",
                    "_bk",
                    "_company_count",
                )
            )
            or self.fname_low.startswith(
                ("fn_", "fnd2_", "fnd6_new", "fnd6_cptnew", "pv13_")
            )
            or "forecast type" in self.fdesc_low
        ):
            return False

        # Guard against accounting sales matching trading turnover
        if self.name_lower == "turnover" and (
            "sale" in self.fname_low or self.fcat == "FUNDAMENTAL"
        ):
            return False
        # Guard against debt basis spread matching bid-ask spread
        if self.name_lower == "spread" and (
            "debt" in self.fname_low or self.fcat == "FUNDAMENTAL"
        ):
            return False

        if self.fname in self.available and self.clean_name:
            if (
                self.clean_name == self.clean_fname
                or self.name_lower in self.fname_low.split("_")
            ):
                self.matched_field_names.insert(0, self.fname)
            elif (
                self.word_boundary_pattern.search(self.fdesc)
                and len(self.matched_field_names) < 2
            ):
                self.matched_field_names.append(self.fname)
        return False

    def _resolve_name(self) -> bool:
        """Run one loop iteration; True stops the loop (former ``break``)."""
        name = str(self.raw_name).strip()
        if not name:
            return False
        # 1. Exact match
        if name in self.available:
            if name not in self.resolved:
                self.resolved.append(name)
            return False
        # 2. Case-insensitive and snake_case exact match
        self.name_lower = name.lower()
        self.snake_name = re.sub(r"[^a-z0-9]+", "_", self.name_lower).strip("_")
        if self.name_lower in self.lower_map:
            self.canon = self.lower_map[self.name_lower]
            if self.canon not in self.resolved:
                self.resolved.append(self.canon)
            return False
        if self.snake_name and self.snake_name in self.lower_map:
            self.canon = self.lower_map[self.snake_name]
            if self.canon not in self.resolved:
                self.resolved.append(self.canon)
            return False
        # 3. Mapped intent or proxy pool match
        self.mapped_proxies = self.proxy_map.get(self.name_lower) or (
            self.proxy_map.get(self.snake_name) if self.snake_name else None
        )
        if self.mapped_proxies:
            self.matched_any = False
            for self.p in sorted(self.mapped_proxies):
                if self.p in self.available and self.p not in self.resolved:
                    self.resolved.append(self.p)
                    self.matched_any = True
                elif (
                    self.p.lower() in self.lower_map
                    and self.lower_map[self.p.lower()] not in self.resolved
                ):
                    self.resolved.append(self.lower_map[self.p.lower()])
                    self.matched_any = True
            if self.matched_any:
                return False

        # 4. Partial concept / description / role match against catalog fields
        # Require word boundary matching on field name or description.
        # Skip cross-category false positives (e.g. trading volume 'turnover' matching accounting 'Sales/Turnover')
        # and exclude metadata flags (*_flag, *_ft) and obscure vendor fields (fnd6_new*, pv13_*).
        self.matched_field_names: list[str] = []
        self.clean_name = re.sub(r"[^a-z0-9]", "", self.name_lower)
        self.word_boundary_pattern = re.compile(
            rf"\b{re.escape(self.name_lower)}\b", re.IGNORECASE
        )
        for self.f in self.catalog_fields:
            if self._match_catalog_field():
                break

        if self.matched_field_names:
            for self.fn in self.matched_field_names[:2]:
                if self.fn not in self.resolved:
                    self.resolved.append(self.fn)
            return False

        if name not in self.unresolved:
            self.unresolved.append(name)
        return False


def _resolve_catalog_fields(
    catalog: BrainCatalog | Any,
    field_names: Any,
) -> tuple[list[str], list[str]]:
    """Resolve field hints and intent keywords to exact active-catalog names using case-folding, proxy mapping, and catalog matching."""
    return _CatalogFieldResolution(catalog=catalog, field_names=field_names).run()


def _drop_quarantined(
    fields: list[Any], quarantined_fields: list[str] | set[str] | None
) -> list[Any]:
    """Remove quarantined fields (case-insensitive) from a retrieved field list."""
    if not quarantined_fields:
        return fields
    quarantine_lower = {str(q).strip().lower() for q in quarantined_fields}
    return [
        f for f in fields if getattr(f, "name", str(f)).lower() not in quarantine_lower
    ]


def _select_by_vector_descriptions(
    catalog: BrainCatalog | Any,
    packet: ResearchPacket,
    *,
    topic: str | None,
    region: str | None,
    delay: int | None,
    universe: str | None,
    min_coverage: float | None,
    excluded_field_names: list[str],
    quarantined_fields: list[str] | set[str] | None,
    expected_lineage_id: str | None,
    expected_context_snapshot_hash: str | None,
    regular_inputs_only: bool,
) -> "CompatibleFieldList":
    """Retrieve fields from the packet's target descriptions; fail closed below four."""
    from brain_research.application.context_compiler import (
        retrieve_fields_by_vector_descriptions,
    )

    vfr_fields = retrieve_fields_by_vector_descriptions(
        catalog=catalog,
        packet=packet,
        topic=topic,
        region=region,
        delay=delay,
        universe=universe,
        min_coverage=min_coverage,
        excluded_field_names=excluded_field_names,
        expected_lineage_id=expected_lineage_id,
        expected_context_snapshot_hash=expected_context_snapshot_hash,
        regular_inputs_only=regular_inputs_only,
    )
    vfr_fields = _drop_quarantined(vfr_fields, quarantined_fields)
    if len(vfr_fields) < 4:
        raise CatalogContextUnsupportedError(
            "Vector retrieval returned fewer than four fields satisfying the catalog gates"
        )
    has_opt_risk, opt_risk_fields = check_options_coverage_sparsity(vfr_fields, catalog)
    compatibility = {
        "compatibility_score": 1.0,
        "is_supported": True,
        "catalog_supported": True,
        "matched_proxies": list(vfr_fields),
        "unmatched_proxies": [],
        "has_options_sparsity_risk": has_opt_risk,
        "sparse_options_fields": opt_risk_fields,
        "options_sparsity_safeguard_required": has_opt_risk,
    }
    return CompatibleFieldList(vfr_fields, compatibility=compatibility)


def _select_prompt_fields(
    catalog: BrainCatalog | Any,
    packet: ResearchPacket,
    topic: str | None = None,
    *,
    memory: Any | None = None,
    max_fields: int = 25,
    region: str | None = None,
    delay: int | None = None,
    universe: str | None = None,
    min_coverage: float | None = None,
    target_keywords: list[str] | None = None,
    target_categories: list[str] | None = None,
    excluded_field_names: list[str] | set[str] | None = None,
    quarantined_fields: list[str] | set[str] | None = None,
    expected_lineage_id: str | None = None,
    expected_context_snapshot_hash: str | None = None,
    regular_inputs_only: bool = True,
) -> list[str]:
    """Select relevant, diverse fields using hierarchical filtering, stratified quotas, and stem deduplication."""
    if max_fields <= 0:
        return CompatibleFieldList([])
    target_k = min(max_fields, 25) if max_fields <= 25 else min(max_fields, 64)
    min_k = min(10, target_k)
    effective_kws = target_keywords or getattr(packet, "target_field_keywords", None)
    effective_cats = target_categories or getattr(packet, "target_categories", None)
    effective_excluded = list(
        set(
            (list(excluded_field_names) if excluded_field_names is not None else [])
            + (list(quarantined_fields) if quarantined_fields is not None else [])
        )
    )
    if getattr(packet, "target_field_descriptions", None) or getattr(
        packet, "target_data_descriptions", None
    ):
        return _select_by_vector_descriptions(
            catalog,
            packet,
            topic=topic,
            region=region,
            delay=delay,
            universe=universe,
            min_coverage=min_coverage,
            excluded_field_names=effective_excluded,
            quarantined_fields=quarantined_fields,
            expected_lineage_id=expected_lineage_id,
            expected_context_snapshot_hash=expected_context_snapshot_hash,
            regular_inputs_only=regular_inputs_only,
        )

    fields = retrieve_semantic_fields(
        catalog=catalog,
        packet=packet,
        topic=topic,
        min_fields=min_k,
        max_fields=target_k,
        region=region,
        delay=delay,
        universe=universe,
        min_coverage=min_coverage,
        target_keywords=effective_kws,
        target_categories=effective_cats,
        excluded_field_names=effective_excluded,
        expected_lineage_id=expected_lineage_id,
        expected_context_snapshot_hash=expected_context_snapshot_hash,
        regular_inputs_only=regular_inputs_only,
    )
    fields = _drop_quarantined(fields, quarantined_fields)
    # retrieve_semantic_fields is the single source of truth for compatibility
    # and telemetry; do not recompute it here (which can erase mandatory gates).
    telemetry = dict(getattr(fields, "telemetry", {}) or {})
    compatibility = telemetry or {
        "compatibility_score": getattr(fields, "compatibility_score", 0.0),
        "is_supported": getattr(fields, "is_supported", False),
        "catalog_supported": getattr(
            fields, "catalog_supported", getattr(fields, "is_supported", False)
        ),
        "matched_proxies": getattr(fields, "matched_proxies", []),
        "unmatched_proxies": getattr(fields, "unmatched_proxies", []),
    }
    return CompatibleFieldList(fields, compatibility=compatibility)


def _format_arity_signature(name: str, arity: int) -> str:
    if arity == 0:
        return name + "()"
    placeholders = (
        ["x"]
        if arity == 1
        else (["x", "y"] if arity == 2 else ["arg1", "arg2", "arg3", "arg4"])
    )
    args = ", ".join(
        placeholders[i] if i < len(placeholders) else "arg" + str(i + 1)
        for i in range(arity)
    )
    return name + "(" + args + ")"


def _format_arity_range(name: str, min_args: int | None, max_args: int | None) -> str:
    if min_args is not None and max_args is not None and max_args <= 4:
        placeholders = ["arg1", "arg2", "arg3", "arg4"]
        return name + "(" + ", ".join(placeholders[:max_args]) + ")"
    return f"{name}: arity {min_args or 0}-{max_args if max_args is not None else 'unbounded'}"


def _format_prompt_operators(
    catalog: BrainCatalog | Any, operator_names: list[str]
) -> str:
    """Format catalog operators grouped by category with compact signatures."""
    if not operator_names:
        return "Allowed operators by Category:\n- None: none"

    op_map: dict[str, Any] = {}
    if hasattr(catalog, "operator_map"):
        try:
            op_map = catalog.operator_map
        except Exception:
            op_map = {}
    if not op_map and hasattr(catalog, "operators"):
        raw_ops = getattr(catalog, "operators", [])
        if isinstance(raw_ops, list):
            op_map = {getattr(op, "name", str(op)): op for op in raw_ops}

    category_groups: dict[str, list[str]] = {}
    for name in sorted(set(operator_names)):
        op = op_map.get(name)
        raw_cat = getattr(op, "category", None) if op is not None else None
        if isinstance(op, dict):
            raw_cat = op.get("category")
        category = str(raw_cat).strip() if raw_cat else "Other"

        definition = (
            getattr(op, "signature", None) or getattr(op, "definition", None)
            if op is not None
            else None
        )
        if isinstance(op, dict):
            definition = op.get("signature") or op.get("definition")

        if name in ("winsorize", "scale"):
            rendered = f"{name}(x)"
        elif definition and str(definition).strip():
            rendered = str(definition).strip()
        else:
            min_args = (
                getattr(op, "min_args", None)
                if not isinstance(op, dict)
                else op.get("min_args")
            )
            max_args = (
                getattr(op, "max_args", None)
                if not isinstance(op, dict)
                else op.get("max_args")
            )
            if min_args is not None and max_args is not None and min_args == max_args:
                rendered = _format_arity_signature(name, min_args)
            elif min_args is not None or max_args is not None:
                rendered = _format_arity_range(name, min_args, max_args)
            else:
                rendered = f"{name}: catalog-defined arity"

        category_groups.setdefault(category, []).append(rendered)

    _category_priority = {
        "Time Series": 1,
        "Cross Sectional": 2,
        "Group": 3,
        "Arithmetic": 4,
        "Math": 4,
        "Transformational": 5,
        "Logical": 6,
        "Vector": 7,
    }

    sorted_categories = sorted(
        category_groups.keys(),
        key=lambda c: (_category_priority.get(c, 50), c),
    )

    lines = [f"- {cat}: {', '.join(category_groups[cat])}" for cat in sorted_categories]
    return "Allowed operators by Category:\n" + "\n".join(lines)


def _index_fields_by_name(catalog: BrainCatalog | Any) -> dict[str, Any]:
    """Map field name to catalog field for object- or dict-shaped catalogs."""
    fields_list = getattr(catalog, "fields", [])
    by_name: dict[str, Any] = {}
    for field_item in fields_list or []:
        if isinstance(field_item, dict):
            field_name = field_item.get("name") or field_item.get("field_name")
        else:
            field_name = getattr(field_item, "name", None) or getattr(
                field_item, "field_name", None
            )
        if field_name:
            by_name[str(field_name)] = field_item

    return by_name


def _field_value(field: Any, key: str, default: Any = None) -> Any:
    if isinstance(field, dict):
        return field.get(key, default)
    return getattr(field, key, default)


def _format_field_entry(name: str, field: Any) -> str:
    from brain_research.domain.catalog_inference import (
        infer_field_characteristics,
        infer_field_frequency,
        infer_field_metadata,
        infer_field_nature,
    )

    if field is None:
        inf_cat, inf_dtype, inf_desc = infer_field_metadata(name)
        freq = infer_field_frequency(name)
        nature = infer_field_nature(name, inf_cat, inf_dtype)
        characteristics = infer_field_characteristics(name, inf_cat, nature)
        return (
            f"{name} [category={inf_cat}, type={inf_dtype}, nature={nature}, "
            f"update_frequency={freq}, characteristics={characteristics}, description={inf_desc}]"
        )
    raw_category = _field_value(field, "category", "")
    category = (
        str(getattr(raw_category, "value", raw_category) or "").strip() or "unknown"
    )
    raw_type = _field_value(field, "data_type", "")
    data_type = str(getattr(raw_type, "value", raw_type) or "").strip() or "unknown"

    if category in ("UNKNOWN", "") or data_type.lower() in ("unknown", ""):
        inf_cat, inf_dtype, inf_desc = infer_field_metadata(name)
        if category in ("UNKNOWN", ""):
            category = inf_cat
        if data_type.lower() in ("unknown", ""):
            data_type = inf_dtype

    parts = [f"category={category}", f"type={data_type}"]

    raw_nature = _field_value(field, "nature")
    nature = (
        str(raw_nature).strip()
        if raw_nature
        else infer_field_nature(name, category, data_type)
    )
    if nature:
        parts.append(f"nature={nature}")

    raw_freq = _field_value(field, "update_frequency")
    if raw_freq:
        parts.append(f"update_frequency={raw_freq}")
    else:
        freq = infer_field_frequency(name)
        if freq:
            parts.append(f"update_frequency={freq}")

    parts.append(
        f"characteristics={infer_field_characteristics(name, category, nature)}"
    )

    metadata_fields = (
        ("unit", "unit"),
        ("dataset_id", "dataset"),
        ("subcategory", "subcategory"),
        ("region", "region"),
        ("delay", "delay"),
        ("universe", "universe"),
        ("coverage", "coverage"),
        ("date_coverage", "date_coverage"),
        ("is_event", "event"),
        ("field_role", "role"),
    )
    for key, label in metadata_fields:
        value = _field_value(field, key)
        if value is not None and value != "":
            parts.append(f"{label}={value}")
    operators = _field_value(field, "recommended_operators", []) or []
    if operators:
        parts.append("operators=" + "|".join(str(op) for op in operators if str(op)))
    raw_desc = _field_value(field, "description", "")
    description = str(raw_desc).strip()[:256] if raw_desc else "unknown"
    if description == "unknown":
        _, _, inf_desc = infer_field_metadata(name)
        description = inf_desc
    parts.append(f"description={description}")
    return f"{name} [{', '.join(parts)}]"


_CATEGORY_PRIORITY = {
    "FUNDAMENTAL_BASIC": 1,
    "PRICE_VOLUME": 2,
    "OPTIONS": 3,
    "ANALYST_ESTIMATES": 4,
    "FINANCIAL_RATIOS": 5,
    "NEWS_SENTIMENT": 6,
    "MICROSTRUCTURE_SHORT": 7,
    "ESG_SUSTAINABILITY": 8,
    "MACRO_MARKET": 9,
    "OTHER": 90,
    "CLASSIFICATION": 99,
}


def _prompt_category(name: str, field: Any) -> str:
    """Category header for a field, inferring it from the name when unknown."""
    from brain_research.domain.catalog_inference import infer_field_metadata

    if field is None:
        inf_cat, _, _ = infer_field_metadata(name)
        return inf_cat if inf_cat else "OTHER"
    raw_cat = _field_value(field, "category")
    cat_str = str(getattr(raw_cat, "value", raw_cat) or "").strip()
    category = cat_str.upper() if cat_str else "OTHER"
    if category in ("GROUP", "CLASSIFICATIONS"):
        return "CLASSIFICATION"
    if category == "UNKNOWN":
        inf_cat, _, _ = infer_field_metadata(name)
        return inf_cat
    return category


def _format_prompt_fields(catalog: BrainCatalog | Any, field_names: list[str]) -> str:
    """Format selected catalog fields grouped by category header."""
    if not field_names:
        return "Allowed fields by Category:\n- None: none"

    by_name = _index_fields_by_name(catalog)

    category_groups: dict[str, list[str]] = {}
    for name in sorted(set(field_names)):
        field = by_name.get(name)
        category_groups.setdefault(_prompt_category(name, field), []).append(
            _format_field_entry(name, field)
        )

    sorted_categories = sorted(
        category_groups.keys(),
        key=lambda c: (_CATEGORY_PRIORITY.get(c, 50), c),
    )

    lines = [f"- {cat}: {', '.join(category_groups[cat])}" for cat in sorted_categories]

    slots = organize_structural_field_slots(field_names, catalog)
    slots_header = format_structural_slots_for_prompt(slots)

    return (
        "Allowed fields by Category:\n"
        + "\n".join(lines)
        + "\n\n"
        + slots_header
        + "\n"
    )


@dataclass
class StructuralFieldSlots:
    """Classifies candidate datafields into functional mathematical roles (ADR-165)."""

    signal_fields: list[str] = field(default_factory=list)
    scale_normalizers: list[str] = field(default_factory=list)
    interaction_fields: list[str] = field(default_factory=list)
    grouping_fields: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, list[str]]:
        return {
            "signal_fields": list(self.signal_fields),
            "scale_normalizers": list(self.scale_normalizers),
            "interaction_fields": list(self.interaction_fields),
            "grouping_fields": list(self.grouping_fields),
        }


def organize_structural_field_slots(
    field_names: Sequence[str | Any],
    catalog: BrainCatalog | Any = None,
) -> StructuralFieldSlots:
    """Organize selected fields into 4 structural functional slots (ADR-165).

    Prevents dimensional mismatches (e.g. dividing sales by adv20) and separates
    economic signals from scale normalizers, liquidity interactions, and group anchors.
    """
    scale_normalizer_terms = (
        "cap",
        "enterprise_value",
        "assets",
        "sales",
        "revenue",
        "equity",
        "debt",
        "invested_capital",
        "ebitda",
        "ebit",
    )
    interaction_terms = (
        "adv",
        "volume",
        "sharesout",
        "shares",
        "turnover",
        "returns",
        "vwap",
        "open",
        "close",
        "high",
        "low",
        "volatility",
        "risk",
        "beta",
        "corr",
        "skew",
        "kurtosis",
    )
    grouping_canonical = ["subindustry", "industry", "sector", "market"]

    slots = StructuralFieldSlots(grouping_fields=list(grouping_canonical))
    seen_in_slots: set[str] = set(g.lower() for g in grouping_canonical)

    def _matches_slot_term(name_str: str, term_str: str) -> bool:
        if name_str == term_str:
            return True
        tokens = set(name_str.split("_"))
        if term_str in tokens:
            return True
        if name_str.startswith(f"{term_str}_") or name_str.endswith(f"_{term_str}"):
            return True
        if term_str in ("adv", "shares", "cap") and (
            name_str.startswith(term_str) or name_str.endswith(term_str)
        ):
            return True
        return False

    def _matches_terms(name_str: str, terms: tuple[str, ...]) -> bool:
        return any(_matches_slot_term(name_str, t) for t in terms)

    for item in sorted(set(field_names)):
        name = getattr(item, "name", str(item)).strip()
        name_lower = name.lower()
        if not name:
            continue
        if name_lower in seen_in_slots:
            continue

        if name_lower in ("country", "exchange"):
            slots.grouping_fields.append(name)
            seen_in_slots.add(name_lower)
        elif set(name_lower.split("_")) & {
            "estimate",
            "stddev",
            "dispersion",
            "revision",
            "revisions",
        }:
            slots.signal_fields.append(name)
            seen_in_slots.add(name_lower)
        elif _matches_terms(name_lower, scale_normalizer_terms):
            slots.scale_normalizers.append(name)
            seen_in_slots.add(name_lower)
        elif _matches_terms(name_lower, interaction_terms):
            slots.interaction_fields.append(name)
            seen_in_slots.add(name_lower)
        else:
            slots.signal_fields.append(name)
            seen_in_slots.add(name_lower)

    return slots


def format_structural_slots_for_prompt(slots: StructuralFieldSlots) -> str:
    """Format structural functional slots into clear role-based expression guidance (ADR-165)."""
    parts = ["FUNCTIONAL STRUCTURAL SLOTS (Role-Based Expression Architecture):"]
    if slots.signal_fields:
        parts.append(f"- Primary Signal Metrics: {', '.join(slots.signal_fields)}")
    else:
        parts.append("- Primary Signal Metrics: returns")

    if slots.scale_normalizers:
        parts.append(
            f"- Scale Normalizers (USD Denominators): {', '.join(slots.scale_normalizers)}"
        )
    else:
        parts.append("- Scale Normalizers (USD Denominators): cap")

    if slots.interaction_fields:
        parts.append(
            f"- Liquidity & Interaction Metrics: {', '.join(slots.interaction_fields)}"
        )

    if slots.grouping_fields:
        parts.append(f"- Grouping Classification: {', '.join(slots.grouping_fields)}")

    return "\n".join(parts)
