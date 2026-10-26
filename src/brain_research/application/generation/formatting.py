"""Catalog field resolution, arity signature rendering, and prompt field/operator formatting."""

from __future__ import annotations

import hashlib
import logging
import random
import re
from dataclasses import dataclass, field
from typing import Any, Sequence

from brain_research.application.context_compiler import (
    check_options_coverage_sparsity,
    is_field_incompatible_with_short_horizon,
    is_short_horizon_context,
    retrieve_semantic_fields,
)
from brain_research.application.generation.models import (
    CatalogContextUnsupportedError,
    CompatibleFieldList,
)
from brain_research.application.generation.taxonomy import FIELD_MAPPINGS
from brain_research.application.pipeline_contracts import FieldIntentMapper
from brain_research.domain.alpha import BrainCatalog
from brain_research.domain.models import ResearchPacket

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
        from brain_research.domain.catalog_data import BRAIN_FIELDS_CATALOG

        return tuple(f["name"] for f in BRAIN_FIELDS_CATALOG if "name" in f)
    except Exception:
        return ()


CORE_PROMPT_FIELDS: tuple[str, ...] = _get_dynamic_prompt_fields()


def _legacy_select_prompt_fields(
    catalog: BrainCatalog | Any,
    packet: ResearchPacket,
    topic: str | None = None,
) -> list[str]:
    """Select a rich, diverse subset of catalog fields combining multi-category sampling
    (analyst estimates, fundamental statements/ratios, short interest, news/ESG, price/volume)
    with topic clustering and packet-specific signals.
    """
    raw_field_names: Any = getattr(catalog, "field_names", set())
    if callable(raw_field_names):
        available = set(raw_field_names())
    elif isinstance(raw_field_names, (set, list, tuple, frozenset)):
        available = set(raw_field_names)
    else:
        available = set()

    if not available:
        return []

    # Map catalog fields by category if catalog.fields is populated
    catalog_fields = getattr(catalog, "fields", [])
    fields_by_category: dict[str, list[str]] = {}
    if catalog_fields:
        for field in catalog_fields:
            fname = getattr(field, "name", str(field))
            raw_cat = str(getattr(field, "category", "unknown")).upper().strip()
            # Normalize category string: replace spaces/dashes with underscores
            norm_cat = re.sub(r"[^A-Z0-9]+", "_", raw_cat).strip("_")
            if fname in available:
                fields_by_category.setdefault(norm_cat, []).append(fname)
                # Map to standard synonyms for uniform retrieval
                if "FUNDAMENTAL" in norm_cat:
                    fields_by_category.setdefault("FUNDAMENTAL", []).append(fname)
                if "ANALYST" in norm_cat:
                    fields_by_category.setdefault("ANALYST", []).append(fname)
                if "NEWS" in norm_cat or "SENTIMENT" in norm_cat:
                    fields_by_category.setdefault("NEWS", []).append(fname)
                if "PRICE" in norm_cat or "VOLUME" in norm_cat:
                    fields_by_category.setdefault("PRICE_VOLUME", []).append(fname)
                if "OPTION" in norm_cat:
                    fields_by_category.setdefault("OPTION", []).append(fname)
                if "SOCIAL" in norm_cat:
                    fields_by_category.setdefault("SOCIAL_MEDIA", []).append(fname)
                if "MODEL" in norm_cat:
                    fields_by_category.setdefault("MODEL", []).append(fname)

    candidate_topic = topic or getattr(packet, "topic", None)
    if not candidate_topic:
        text = f"{packet.hypothesis} {' '.join(c.text for c in packet.claims)}".lower()
        if any(k in text for k in ["price", "volume", "vwap", "returns"]):
            candidate_topic = "price_volume"
        elif any(
            k in text
            for k in [
                "fundamental",
                "ratio",
                "asset",
                "liability",
                "equity",
                "cash",
                "ebitda",
                "sales",
                "capex",
                "earning",
                "profit",
                "balance",
            ]
        ):
            candidate_topic = "fundamental_ratios"
        elif any(
            k in text
            for k in [
                "sentiment",
                "analyst",
                "target",
                "estimate",
                "recommendation",
                "revision",
                "consensus",
                "surprise",
            ]
        ):
            candidate_topic = "analyst_estimates"
        elif any(
            k in text
            for k in ["esg", "sustainability", "governance", "social", "environmental"]
        ):
            candidate_topic = "esg_sustainability"
        elif any(
            k in text for k in ["short", "borrow", "turnover", "illiquidity", "flow"]
        ):
            candidate_topic = "microstructure_short"
        elif any(k in text for k in ["news", "buzz"]):
            candidate_topic = "news_sentiment"
        elif any(k in text for k in ["macro", "market", "sector", "industry", "beta"]):
            candidate_topic = "macro_market"

    from brain_research.domain.catalog_data import get_catalog_subset

    selected_set: set[str] = set()

    short_horizon = is_short_horizon_context(topic=candidate_topic, packet=packet)
    catalog_meta_dict = {
        getattr(f, "name", str(f)): f for f in getattr(catalog, "fields", []) or []
    }

    def add_catalog_field(field_name: str) -> None:
        if short_horizon and is_field_incompatible_with_short_horizon(
            field_name, catalog_meta_dict.get(field_name)
        ):
            return
        mapped = FIELD_MAPPINGS.get(field_name)
        if mapped is not None and mapped in available:
            if not (
                short_horizon
                and is_field_incompatible_with_short_horizon(
                    mapped, catalog_meta_dict.get(mapped)
                )
            ):
                selected_set.add(mapped)
                return
        if field_name in available:
            selected_set.add(field_name)

    # 1. Packet claims/hypothesis tokens (explicitly requested/hypothesized)
    claims_text = " ".join(c.text for c in packet.claims)
    packet_text = f"{packet.hypothesis} {claims_text}"
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", packet_text)
    for token in tokens:
        token_lower = token.lower()
        mapped = FIELD_MAPPINGS.get(token_lower)
        if mapped is not None and mapped in available:
            selected_set.add(mapped)
        elif token_lower in available:
            selected_set.add(token_lower)
        elif token in available:
            selected_set.add(token)

    # 2. Group / Classification fields (essential for group neutralization and ranking)
    for grp in ("subindustry", "sector", "industry"):
        add_catalog_field(grp)

    # 3. Topic-specific cluster fields
    for field_name in get_catalog_subset(topic=candidate_topic, limit=20):
        if len(selected_set) >= 60:
            break
        add_catalog_field(field_name)

    # 4. Stratified category sampling from active catalog (guarantees diverse representation)
    if fields_by_category:
        category_sample_order = [
            "PRICE_VOLUME",
            "ANALYST",
            "FUNDAMENTAL",
            "NEWS",
            "OPTION",
            "SOCIAL_MEDIA",
            "MODEL",
        ]
        # Seed pseudo-random sampling with packet identifier for deterministic yet broad space exploration
        seed_str = f"{getattr(packet, 'packet_id', '')}:{packet.hypothesis}"
        rng = random.Random(int(hashlib.md5(seed_str.encode()).hexdigest(), 16))

        # First pass: Sample 6 distinct fields per category
        for cat in category_sample_order:
            c_list = list(dict.fromkeys(fields_by_category.get(cat, [])))
            if c_list:
                sampled = (
                    rng.sample(c_list, min(6, len(c_list)))
                    if len(c_list) > 6
                    else c_list
                )
                for fname in sampled:
                    if len(selected_set) >= 60:
                        break
                    add_catalog_field(fname)

        # Second pass: Fill remaining capacity up to 64
        for cat in category_sample_order:
            c_list = list(dict.fromkeys(fields_by_category.get(cat, [])))
            if c_list:
                for fname in rng.sample(c_list, min(10, len(c_list))):
                    if len(selected_set) >= 64:
                        break
                    add_catalog_field(fname)

    # 5. Dynamic multi-category sampling from catalog fields directly
    for cat_f in getattr(catalog, "fields", []) or []:
        if len(selected_set) >= 64:
            break
        c_name = getattr(cat_f, "name", str(cat_f))
        add_catalog_field(c_name)

    # 6. Dynamic catalog fallback (no dependence on static field lists)
    if len(selected_set) < 64:
        for f in sorted(available):
            if len(selected_set) >= 64:
                break
            add_catalog_field(f)

    if not selected_set:
        return sorted(available)[:64]

    return sorted(selected_set)[:64]


def _resolve_catalog_fields(
    catalog: BrainCatalog | Any,
    field_names: Any,
) -> tuple[list[str], list[str]]:
    """Resolve field hints and intent keywords to exact active-catalog names using case-folding, proxy mapping, and catalog matching."""

    if isinstance(field_names, str):
        field_names = [field_names]
    raw_available: Any = getattr(catalog, "field_names", set())
    if callable(raw_available):
        raw_available = raw_available()
    try:
        available = {str(name) for name in (raw_available or [])}
    except TypeError:
        available = set()

    lower_map = {name.lower(): name for name in available}
    resolved: list[str] = []
    unresolved: list[str] = []
    raw_names = [field_names] if isinstance(field_names, str) else (field_names or [])

    proxy_map = FieldIntentMapper._approved_proxy_names

    catalog_fields = getattr(catalog, "fields", [])

    for raw_name in raw_names:
        name = str(raw_name).strip()
        if not name:
            continue
        # 1. Exact match
        if name in available:
            if name not in resolved:
                resolved.append(name)
            continue
        # 2. Case-insensitive and snake_case exact match
        name_lower = name.lower()
        snake_name = re.sub(r"[^a-z0-9]+", "_", name_lower).strip("_")
        if name_lower in lower_map:
            canon = lower_map[name_lower]
            if canon not in resolved:
                resolved.append(canon)
            continue
        if snake_name and snake_name in lower_map:
            canon = lower_map[snake_name]
            if canon not in resolved:
                resolved.append(canon)
            continue
        # 3. Mapped intent or proxy pool match
        mapped_proxies = proxy_map.get(name_lower) or (
            proxy_map.get(snake_name) if snake_name else None
        )
        if mapped_proxies:
            matched_any = False
            for p in sorted(mapped_proxies):
                if p in available and p not in resolved:
                    resolved.append(p)
                    matched_any = True
                elif p.lower() in lower_map and lower_map[p.lower()] not in resolved:
                    resolved.append(lower_map[p.lower()])
                    matched_any = True
            if matched_any:
                continue

        # 4. Partial concept / description / role match against catalog fields
        # Require word boundary matching on field name or description.
        # Skip cross-category false positives (e.g. trading volume 'turnover' matching accounting 'Sales/Turnover')
        # and exclude metadata flags (*_flag, *_ft) and obscure vendor fields (fnd6_new*, pv13_*).
        matched_field_names: list[str] = []
        clean_name = re.sub(r"[^a-z0-9]", "", name_lower)
        word_boundary_pattern = re.compile(
            rf"\b{re.escape(name_lower)}\b", re.IGNORECASE
        )
        for f in catalog_fields:
            fname = str(getattr(f, "name", "") or "")
            fname_low = fname.lower()
            fdesc = str(getattr(f, "description", "") or "")
            fdesc_low = fdesc.lower()
            fcat = str(getattr(f, "category", "") or "").upper()
            clean_fname = re.sub(r"[^a-z0-9]", "", fname_low)

            if (
                fname_low.endswith(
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
                or fname_low.startswith(
                    ("fn_", "fnd2_", "fnd6_new", "fnd6_cptnew", "pv13_")
                )
                or "forecast type" in fdesc_low
            ):
                continue

            # Guard against accounting sales matching trading turnover
            if name_lower == "turnover" and (
                "sale" in fname_low or fcat == "FUNDAMENTAL"
            ):
                continue
            # Guard against debt basis spread matching bid-ask spread
            if name_lower == "spread" and (
                "debt" in fname_low or fcat == "FUNDAMENTAL"
            ):
                continue

            if fname in available and clean_name:
                if clean_name == clean_fname or name_lower in fname_low.split("_"):
                    matched_field_names.insert(0, fname)
                elif (
                    word_boundary_pattern.search(fdesc) and len(matched_field_names) < 2
                ):
                    matched_field_names.append(fname)

        if matched_field_names:
            for fn in matched_field_names[:2]:
                if fn not in resolved:
                    resolved.append(fn)
            continue

        if name not in unresolved:
            unresolved.append(name)

    return resolved, unresolved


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
            excluded_field_names=effective_excluded,
            expected_lineage_id=expected_lineage_id,
            expected_context_snapshot_hash=expected_context_snapshot_hash,
            regular_inputs_only=regular_inputs_only,
        )
        if quarantined_fields:
            quarantine_lower = {str(q).strip().lower() for q in quarantined_fields}
            vfr_fields = [
                f
                for f in vfr_fields
                if getattr(f, "name", str(f)).lower() not in quarantine_lower
            ]
        if len(vfr_fields) < 4:
            raise CatalogContextUnsupportedError(
                "Vector retrieval returned fewer than four fields satisfying the catalog gates"
            )
        has_opt_risk, opt_risk_fields = check_options_coverage_sparsity(
            vfr_fields, catalog
        )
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
    if quarantined_fields:
        quarantine_lower = {str(q).strip().lower() for q in quarantined_fields}
        fields = [
            f
            for f in fields
            if getattr(f, "name", str(f)).lower() not in quarantine_lower
        ]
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


def _format_prompt_fields(catalog: BrainCatalog | Any, field_names: list[str]) -> str:
    """Format selected catalog fields grouped by category header."""
    if not field_names:
        return "Allowed fields by Category:\n- None: none"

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

    def field_value(field: Any, key: str, default: Any = None) -> Any:
        if isinstance(field, dict):
            return field.get(key, default)
        return getattr(field, key, default)

    def format_field(name: str, field: Any) -> str:
        from brain_research.domain.catalog_data import (
            infer_field_frequency,
            infer_field_handling_hint,
            infer_field_metadata,
            infer_field_nature,
        )

        if field is None:
            inf_cat, inf_dtype, inf_desc = infer_field_metadata(name)
            freq = infer_field_frequency(name)
            nature = infer_field_nature(name, inf_cat, inf_dtype)
            hint = infer_field_handling_hint(name, inf_cat, nature)
            return (
                f"{name} [category={inf_cat}, type={inf_dtype}, nature={nature}, "
                f"update_frequency={freq}, handling_hint={hint}, description={inf_desc}]"
            )
        raw_category = field_value(field, "category", "")
        category = (
            str(getattr(raw_category, "value", raw_category) or "").strip() or "unknown"
        )
        raw_type = field_value(field, "data_type", "")
        data_type = str(getattr(raw_type, "value", raw_type) or "").strip() or "unknown"

        if category in ("UNKNOWN", "") or data_type.lower() in ("unknown", ""):
            inf_cat, inf_dtype, inf_desc = infer_field_metadata(name)
            if category in ("UNKNOWN", ""):
                category = inf_cat
            if data_type.lower() in ("unknown", ""):
                data_type = inf_dtype

        parts = [f"category={category}", f"type={data_type}"]

        raw_nature = field_value(field, "nature")
        nature = (
            str(raw_nature).strip()
            if raw_nature
            else infer_field_nature(name, category, data_type)
        )
        if nature:
            parts.append(f"nature={nature}")

        raw_freq = field_value(field, "update_frequency")
        if raw_freq:
            parts.append(f"update_frequency={raw_freq}")
        else:
            freq = infer_field_frequency(name)
            if freq:
                parts.append(f"update_frequency={freq}")

        raw_hint = field_value(field, "handling_hint")
        handling_hint = (
            str(raw_hint).strip()
            if raw_hint
            else infer_field_handling_hint(name, category, nature)
        )
        if handling_hint:
            parts.append(f"handling_hint={handling_hint}")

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
            value = field_value(field, key)
            if value is not None and value != "":
                parts.append(f"{label}={value}")
        operators = field_value(field, "recommended_operators", []) or []
        if operators:
            parts.append(
                "operators=" + "|".join(str(op) for op in operators if str(op))
            )
        raw_desc = field_value(field, "description", "")
        description = str(raw_desc).strip()[:256] if raw_desc else "unknown"
        if description == "unknown":
            _, _, inf_desc = infer_field_metadata(name)
            description = inf_desc
        parts.append(f"description={description}")
        return f"{name} [{', '.join(parts)}]"

    # Support legacy flat format for isolated test catalogs
    if getattr(catalog, "catalog_version", "") == "test":

        def format_legacy_test_field(name: str, field: Any) -> str:
            if field is None:
                return f"{name} [category=unknown, type=unknown, description=unknown]"
            raw_category = field_value(field, "category", "")
            category = (
                str(getattr(raw_category, "value", raw_category) or "").strip()
                or "unknown"
            )
            raw_type = field_value(field, "data_type", "")
            data_type = (
                str(getattr(raw_type, "value", raw_type) or "").strip() or "unknown"
            )
            parts = [f"category={category}", f"type={data_type}"]
            operators = field_value(field, "recommended_operators", []) or []
            if operators:
                parts.append(
                    "operators=" + "|".join(str(op) for op in operators if str(op))
                )
            raw_desc = field_value(field, "description", "")
            description = str(raw_desc).strip()[:256] if raw_desc else "unknown"
            parts.append(f"description={description}")
            return f"{name} [{', '.join(parts)}]"

        formatted_flat: list[str] = []
        for name in sorted(set(field_names)):
            formatted_flat.append(format_legacy_test_field(name, by_name.get(name)))
        return "; ".join(formatted_flat)

    category_groups: dict[str, list[str]] = {}
    for name in sorted(set(field_names)):
        field = by_name.get(name)
        if field is not None:
            raw_cat = field_value(field, "category")
            cat_str = str(getattr(raw_cat, "value", raw_cat) or "").strip()
            category = cat_str.upper() if cat_str else "OTHER"
            if category in ("GROUP", "CLASSIFICATIONS"):
                category = "CLASSIFICATION"

            raw_desc = field_value(field, "description")
            description = str(raw_desc).strip()[:256] if raw_desc else ""
            raw_type = field_value(field, "data_type")
            data_type = str(raw_type).strip()[:128] if raw_type else ""

            # Eliminate UNKNOWN / [unknown] by heuristic fallback
            if (
                category in ("UNKNOWN", "")
                or data_type.lower() in ("unknown", "")
                or not description
            ):
                from brain_research.domain.catalog_data import infer_field_metadata

                inf_cat, inf_dtype, inf_desc = infer_field_metadata(name)
                if category in ("UNKNOWN", ""):
                    category = inf_cat
                if data_type.lower() in ("unknown", ""):
                    data_type = inf_dtype
                if not description:
                    description = inf_desc

            field_entry = format_field(name, field)
        else:
            from brain_research.domain.catalog_data import infer_field_metadata

            inf_cat, _, _ = infer_field_metadata(name)
            category = inf_cat if inf_cat else "OTHER"
            field_entry = format_field(name, None)

        category_groups.setdefault(category, []).append(field_entry)

    _field_priority = {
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

    sorted_categories = sorted(
        category_groups.keys(),
        key=lambda c: (_field_priority.get(c, 50), c),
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
