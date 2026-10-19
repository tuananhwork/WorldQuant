"""Catalog operator enrichment, field specifications, and metadata normalization."""

from __future__ import annotations

import logging
import re
from typing import Any

from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator
from brain_research.domain.catalog_data import (
    BRAIN_FIELDS_CATALOG,
    BRAIN_OPERATORS_CATALOG,
)

logger = logging.getLogger(__name__)

_BASELINE_FIELDS = {f["name"]: f for f in BRAIN_FIELDS_CATALOG if "name" in f}

def _optional_text(value: object) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _names(value: object) -> list[str]:
    names: list[str] = []
    if isinstance(value, str) and value.strip():
        names.append(value.strip())
    elif isinstance(value, list):
        for item in value:
            names.extend(_names(item))
    elif isinstance(value, dict):
        for key in ("name", "id", "field_name", "field"):
            val = value.get(key)
            if isinstance(val, str) and val.strip():
                names.append(val.strip())
                break
        else:
            for child in value.values():
                names.extend(_names(child))
    return sorted(set(names))


def _metadata_text(value: object) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        for key in ("name", "id"):
            nested = value.get(key)
            if isinstance(nested, str) and nested.strip():
                return nested.strip()
    return ""


def _is_event_like_metadata(
    data_type: str,
    *,
    category: str = "",
    dataset: str = "",
) -> bool:
    """Classify event-like fields from authoritative BRAIN metadata."""
    normalized_type = data_type.strip().lower().replace(" ", "_")
    if normalized_type in {"event", "event_type", "event-type"}:
        return True

    category_text = category.strip().lower()
    dataset_text = dataset.strip().lower()
    is_news_metadata = (
        "news" in category_text or "news" in dataset_text or "ravenpack" in dataset_text
    )
    return is_news_metadata and normalized_type in {"vector", "matrix"}




def _field_specs(value: object) -> list[CatalogField]:
    """Extract only safe scalar/list field metadata; discard nested payloads."""
    records: list[dict[str, Any]] = []

    def visit(item: object) -> None:
        if isinstance(item, list):
            for child in item:
                visit(child)
        elif isinstance(item, dict):
            if any(
                isinstance(item.get(k), str) and item[k].strip()
                for k in ("name", "field_name", "field", "id")
            ):
                records.append(item)
            else:
                for child in item.values():
                    visit(child)

    visit(value)
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        records = [{"name": item} for item in value]
    fields: dict[str, CatalogField] = {}
    for item in records:
        name = next(
            item[k].strip()
            for k in ("name", "field_name", "field", "id")
            if isinstance(item.get(k), str) and item[k].strip()
        )

        def text(*keys: str) -> str:
            return next(
                (
                    value[:256]
                    for key in keys
                    if (value := _metadata_text(item.get(key)))
                ),
                "",
            )

        raw_ops = item.get(
            "recommended_operators",
            item.get("recommendedOperators", item.get("operators", [])),
        )
        ops = (
            sorted(
                {
                    op.strip()[:64]
                    for op in raw_ops
                    if isinstance(op, str) and op.strip()
                }
            )
            if isinstance(raw_ops, list)
            else []
        )
        cat = text("category") or "unknown"
        desc = text("description")
        dtype = text("data_type", "dataType", "type") or "unknown"

        is_bare_name = set(item.keys()) <= {"name", "field_name", "field", "id"}
        if is_bare_name and name in _BASELINE_FIELDS:
            base = _BASELINE_FIELDS[name]
            cat = str(base.get("category", cat))
            desc = str(base.get("description", desc))
            dtype = str(base.get("data_type", dtype))
            if not ops and base.get("recommended_operators"):
                ops = sorted(
                    {
                        op.strip()[:64]
                        for op in base["recommended_operators"]
                        if op.strip()
                    }
                )
        elif (
            is_bare_name
            or cat.lower() in ("unknown", "")
            or dtype.lower() in ("unknown", "")
            or not desc
        ):
            from brain_research.domain.catalog_data import infer_field_metadata

            inf_cat, inf_dtype, inf_desc = infer_field_metadata(name)
            if cat.lower() in ("unknown", ""):
                cat = inf_cat
            if dtype.lower() in ("unknown", ""):
                dtype = inf_dtype
            if not desc:
                desc = inf_desc

        # Extract hierarchical scope (Decision 36)
        raw_ds = item.get("dataset")
        dataset_name = _metadata_text(raw_ds) or _metadata_text(
            item.get("dataset_name")
        )
        ds_id = raw_ds.get("id") if isinstance(raw_ds, dict) else item.get("dataset_id")
        raw_sub = item.get("subcategory")
        sub_id = (
            (raw_sub.get("name") or raw_sub.get("id"))
            if isinstance(raw_sub, dict)
            else item.get("subcategory")
        )
        region_val = item.get("region")
        univ_val = item.get("universe")
        delay_val = None
        if item.get("delay") is not None:
            try:
                delay_val = int(item["delay"])
            except ValueError, TypeError:
                delay_val = None
        cov_val = None
        if item.get("coverage") is not None:
            try:
                cov_val = float(item["coverage"])
            except ValueError, TypeError:
                cov_val = None
        dcov_val = None
        raw_dcov = item.get("dateCoverage") or item.get("date_coverage")
        if raw_dcov is not None:
            try:
                dcov_val = float(raw_dcov)
            except ValueError, TypeError:
                dcov_val = None

        fields[name] = CatalogField(
            name=name,
            field_name=name,
            category=cat,
            description=desc,
            data_type=dtype,
            recommended_operators=ops,
            dataset_id=str(ds_id) if ds_id else None,
            subcategory=str(sub_id) if sub_id else None,
            region=str(region_val) if region_val else None,
            universe=str(univ_val) if univ_val else None,
            delay=delay_val,
            coverage=cov_val,
            date_coverage=dcov_val,
            is_event=(
                _is_event_like_metadata(dtype, category=cat, dataset=dataset_name)
                if not is_bare_name
                else None
            ),
            metadata_status="authoritative" if not is_bare_name else "unknown",
        )
    return [fields[name] for name in sorted(fields)]


_KNOWN_OPERATORS_MAP: dict[str, dict[str, Any]] = {
    str(op["name"]).strip().lower(): op
    for op in BRAIN_OPERATORS_CATALOG
    if isinstance(op, dict) and "name" in op
}


def enrich_catalog_operator(op: CatalogOperator) -> CatalogOperator:
    """Enrich CatalogOperator with canonical BRAIN_OPERATORS_CATALOG metadata if incomplete."""
    known = _KNOWN_OPERATORS_MAP.get(op.name.lower())
    if not known:
        if op.name.lower() in ("winsorize", "scale"):
            op_lower = op.name.lower()
            return op.model_copy(
                update={
                    "min_args": 1,
                    "max_args": 1,
                    "signature": f"{op_lower}(x)",
                    "definition": f"{op_lower}(x)",
                }
            )
        return op
    is_default_arity = op.min_args == 0 and op.max_args == 16
    min_args = (
        known["min_args"] if is_default_arity and "min_args" in known else op.min_args
    )
    max_args = (
        known.get("max_args", min_args)
        if is_default_arity and "max_args" in known
        else op.max_args
    )
    if op.name.lower() in ("winsorize", "scale"):
        min_args = 1
        max_args = 1
    category = (
        op.category
        if (op.category and op.category.strip() and op.category != "unknown")
        else known.get("category", op.category)
    )
    description = (
        op.description
        if (op.description and op.description.strip())
        else known.get("description", op.description)
    )
    signature = (
        op.signature
        if (op.signature and op.signature.strip())
        else known.get("signature", op.signature)
    )
    definition = (
        op.definition
        if (op.definition and op.definition.strip())
        else (known.get("definition") or known.get("signature") or op.definition)
    )
    if op.name.lower() in ("winsorize", "scale"):
        op_lower = op.name.lower()
        signature = f"{op_lower}(x)"
        definition = f"{op_lower}(x)"
    example = (
        op.example
        if (op.example and op.example.strip())
        else known.get("example", op.example)
    )
    output_unit = op.output_unit
    if not output_unit:
        output_unit = known.get("output_unit")
        if not output_unit:
            op_lower = op.name.lower()
            if op_lower in {
                "bucket",
                "densify",
            }:
                output_unit = "Group"
            elif op_lower in {
                "rank",
                "group_rank",
                "group_zscore",
                "group_scale",
                "ts_rank",
                "ts_zscore",
                "ts_skewness",
                "ts_kurtosis",
                "ts_corr",
                "quantile",
                "ts_quantile",
                "scale",
                "normalize",
                "winsorize",
                "and",
                "or",
                "not",
                "equal",
                "not_equal",
                "greater",
                "greater_equal",
                "less",
                "less_equal",
                "is_nan",
            }:
                output_unit = "dimensionless"
            elif op_lower in {
                "group_neutralize",
                "group_backfill",
                "group_mean",
                "ts_mean",
                "ts_std_dev",
                "ts_delta",
                "ts_delay",
                "ts_decay_linear",
                "ts_decay_exp_window",
                "ts_min",
                "ts_max",
                "ts_backfill",
                "ts_av_diff",
                "ts_sum",
                "ts_product",
                "abs",
                "sign",
                "max",
                "min",
            }:
                output_unit = "propagate"
    return op.model_copy(
        update={
            "min_args": min_args,
            "max_args": max_args,
            "category": category,
            "description": description,
            "signature": signature,
            "definition": definition,
            "example": example,
            "output_unit": output_unit,
        }
    )


def _is_rich_catalog(catalog: BrainCatalog) -> bool:
    """Check if catalog snapshot contains rich semantic metadata for both fields and operators."""
    if not catalog.fields or not catalog.operators:
        return False
    has_rich_fields = all(
        f.metadata_status.strip().lower() == "authoritative"
        and f.category not in {"unknown", "account", ""}
        and bool(f.description.strip())
        and f.data_type.strip().lower() not in {"", "unknown"}
        for f in catalog.fields
    )
    if not has_rich_fields:
        return False

    rich_operators_count = sum(
        1
        for op in catalog.operators
        if (bool((op.category or "").strip()) or bool((op.description or "").strip()))
        and not (op.min_args == 0 and op.max_args == 16)
    )
    return (rich_operators_count / len(catalog.operators)) >= 0.8


def _normalize_catalog_snapshot_payload(payload: Any) -> Any:
    """Upgrade legacy rich snapshots that predate ``metadata_status``.

    Rich snapshots created before the authoritative-metadata marker was added
    contain the same semantic field payload but omit the marker entirely.  A
    missing marker is safe to upgrade only for snapshots explicitly produced
    by the rich synchronizer and whose fields already satisfy the other rich
    metadata requirements.  Explicitly unknown markers are left untouched so
    weak or ambiguous catalogs still fail closed.
    """
    if not isinstance(payload, dict):
        return payload
    version = str(payload.get("catalog_version", "")).strip().lower()
    fields = payload.get("fields")
    if (
        not version.startswith("live-rich-")
        or not isinstance(fields, list)
        or not fields
    ):
        return payload
    if any(not isinstance(field, dict) for field in fields):
        return payload
    if any("metadata_status" in field for field in fields):
        return payload

    def is_rich_field(field: dict[str, Any]) -> bool:
        category = str(field.get("category", "")).strip().lower()
        description = str(field.get("description", "")).strip()
        data_type = str(field.get("data_type", "")).strip().lower()
        return (
            category not in {"", "unknown", "account"}
            and bool(description)
            and data_type not in {"", "unknown"}
        )

    if not all(is_rich_field(field) for field in fields):
        return payload

    normalized = dict(payload)
    normalized["fields"] = [
        {**field, "metadata_status": "authoritative"} for field in fields
    ]
    return normalized


def _parse_signature_arity(
    op_name: str, definition: str | None
) -> tuple[int, int] | None:
    """Conservatively parse positional argument bounds from a function signature in definition.

    Handles infix comparison operators, trailing text/expressions (e.g. ', x + y'),
    multi-line definitions, 'or' separated alternatives, and balanced parentheses.

    Returns (min_args, max_args) if definition cleanly matches op_name(args...),
    otherwise returns None (signaling unknown arity).
    """
    if not definition or not isinstance(definition, str):
        return None
    raw = definition.strip()

    # Handle logical comparison operators defined as infix expressions (e.g. 'input1 == input2')
    if op_name.lower() in {
        "equal",
        "not_equal",
        "greater",
        "greater_equal",
        "less",
        "less_equal",
    }:
        return (2, 2)
    if re.search(r"\binput1\s*(==|!=|<=|>=|<|>)\s*input2\b", raw):
        return (2, 2)

    # Find all occurrences of op_name(...) with balanced parentheses
    pattern = re.compile(rf"\b{re.escape(op_name)}\s*\(", re.IGNORECASE)
    matches = list(pattern.finditer(raw))
    if not matches:
        return None

    results: list[tuple[int, int]] = []
    for match in matches:
        start_idx = match.end()  # right after '('
        depth = 1
        in_quote = False
        quote_char: str | None = None
        end_idx: int | None = None
        i = start_idx
        while i < len(raw):
            c = raw[i]
            if in_quote:
                if (
                    c == quote_char
                    or (quote_char == "“" and c == "”")
                    or (quote_char == "‘" and c == "’")
                ):
                    in_quote = False
                    quote_char = None
            else:
                if c in ('"', "'", "“", "‘"):
                    in_quote = True
                    quote_char = c
                elif c in ("(", "[", "{"):
                    depth += 1
                elif c in (")", "]", "}"):
                    depth -= 1
                    if depth == 0:
                        end_idx = i
                        break
            i += 1

        if end_idx is None:
            continue

        args_str = raw[start_idx:end_idx].strip()
        if not args_str:
            results.append((0, 0))
            continue

        # Split commas while respecting quotes and nested brackets/parens
        parts: list[str] = []
        cur: list[str] = []
        depth = 0
        in_quote = False
        quote_char = None
        for char in args_str:
            if in_quote:
                cur.append(char)
                if (
                    char == quote_char
                    or (quote_char == "“" and char == "”")
                    or (quote_char == "‘" and char == "’")
                ):
                    in_quote = False
                    quote_char = None
            else:
                if char in ('"', "'", "“", "‘"):
                    in_quote = True
                    quote_char = char
                    cur.append(char)
                elif char in ("(", "[", "{"):
                    depth += 1
                    cur.append(char)
                elif char in (")", "]", "}"):
                    depth -= 1
                    cur.append(char)
                elif char == "," and depth == 0:
                    parts.append("".join(cur).strip())
                    cur = []
                else:
                    cur.append(char)
        if cur:
            parts.append("".join(cur).strip())
        parts = [p for p in parts if p]
        if not parts:
            results.append((0, 0))
            continue

        min_args = 0
        max_args = 0
        varargs = False

        for part in parts:
            clean_part = part.strip()
            if (
                "..." in clean_part
                or clean_part.startswith("*")
                or clean_part.endswith("..")
                or clean_part == ".."
            ):
                varargs = True
                # If part also contains a parameter before '..', e.g. 'y ..'
                sub = clean_part.rstrip(".").strip()
                if sub and sub not in {"*", "..."}:
                    if "=" in sub or (sub.startswith("[") and sub.endswith("]")):
                        max_args += 1
                    else:
                        min_args += 1
                        max_args += 1
                continue

            is_optional = ("=" in clean_part) or (
                clean_part.startswith("[") and clean_part.endswith("]")
            )
            if is_optional:
                max_args += 1
            else:
                min_args += 1
                max_args += 1

        if varargs:
            max_args = 16

        min_args = max(0, min(min_args, 16))
        max_args = max(min_args, min(max_args, 16))
        results.append((min_args, max_args))

    if not results:
        return None

    final_min = min(r[0] for r in results)
    final_max = max(r[1] for r in results)
    return (final_min, final_max)


def _operator_specs(value: object) -> list[CatalogOperator]:
    specs: list[CatalogOperator] = []
    if isinstance(value, list):
        for item in value:
            specs.extend(_operator_specs(item))
        return specs
    if not isinstance(value, dict):
        return specs
    name = (
        value.get("name")
        or value.get("operator")
        or value.get("symbol")
        or value.get("id")
    )
    if not isinstance(name, str) or not name.strip():
        return specs
    op_name = name.strip()

    # Rich metadata extraction
    cat_val = value.get("category")
    category = (
        str(cat_val).strip() if cat_val is not None and str(cat_val).strip() else None
    )

    scope_val = value.get("scope")
    if isinstance(scope_val, list):
        scope = [str(s).strip() for s in scope_val if str(s).strip()]
    elif isinstance(scope_val, str) and scope_val.strip():
        scope = [scope_val.strip()]
    else:
        scope = []

    def_val = value.get("definition")
    definition = (
        str(def_val).strip() if def_val is not None and str(def_val).strip() else None
    )

    desc_val = value.get("description")
    description = (
        str(desc_val).strip()
        if desc_val is not None and str(desc_val).strip()
        else None
    )

    doc_val = value.get("documentation")
    documentation = (
        str(doc_val).strip() if doc_val is not None and str(doc_val).strip() else None
    )

    level_val = value.get("level")
    level = (
        str(level_val).strip()
        if level_val is not None and str(level_val).strip()
        else None
    )

    sig_val = value.get("signature")
    signature = (
        str(sig_val).strip() if sig_val is not None and str(sig_val).strip() else None
    )

    ex_val = value.get("example")
    example = (
        str(ex_val).strip() if ex_val is not None and str(ex_val).strip() else None
    )

    # Determine positional arity bounds
    min_args: int | None = None
    max_args: int | None = None

    if isinstance(value.get("min_args"), int):
        min_args = max(0, min(int(value["min_args"]), 16))
    elif isinstance(value.get("minArgs"), int):
        min_args = max(0, min(int(value["minArgs"]), 16))

    if isinstance(value.get("max_args"), int):
        max_args = max(0, min(int(value["max_args"]), 16))
    elif isinstance(value.get("maxArgs"), int):
        max_args = max(0, min(int(value["maxArgs"]), 16))

    arity = value.get("arity") or value.get("argCount") or value.get("args")
    if min_args is None and isinstance(arity, int) and arity >= 0:
        min_args = max(0, min(arity, 16))
        max_args = min_args
    elif min_args is None and isinstance(arity, list) and arity:
        int_arities = [item for item in arity if isinstance(item, int) and item >= 0]
        if int_arities:
            min_args = max(0, min(min(int_arities), 16))
            max_args = max(0, min(max(int_arities), 16))

    # If arity not explicit, attempt conservative parsing from definition signature
    if min_args is None:
        parsed = _parse_signature_arity(op_name, definition or signature)
        if parsed is not None:
            min_args, max_args = parsed
        else:
            # Conservative fallback: unknown arity allows 0..16 to avoid rejecting valid calls
            min_args = 0
            max_args = 16

    if max_args is None:
        max_args = max(min_args, 16)

    # WQ Brain simulation engine strictly rejects secondary arguments on winsorize and scale
    if op_name.lower() in ("winsorize", "scale"):
        min_args = 1
        max_args = 1

    # Enrich from BRAIN_OPERATORS_CATALOG only if missing/default
    known = _KNOWN_OPERATORS_MAP.get(op_name.lower())
    if known:
        if (min_args == 0 and max_args == 16) and "min_args" in known:
            min_args = known["min_args"]
            max_args = known.get("max_args", min_args)
        if not category and known.get("category"):
            category = known["category"]
        if not description and known.get("description"):
            description = known["description"]
        if not signature and known.get("signature"):
            signature = known["signature"]
        if not definition:
            definition = known.get("definition") or known.get("signature")
        if not example and known.get("example"):
            example = known["example"]

    return [
        CatalogOperator(
            name=op_name,
            min_args=min_args,
            max_args=max_args,
            category=category,
            scope=scope,
            definition=definition,
            description=description,
            documentation=documentation,
            level=level,
            signature=signature,
            example=example,
        )
    ]


