"""Deterministic fallback candidate generation and diversity selection algorithms."""

from __future__ import annotations

import hashlib
import json
import random
import re
from typing import Any

from brain_research.application.ast_validator import StrictAstPreflightValidator
from brain_research.domain.alpha import BrainCatalog, ExpressionCompiler
from brain_research.domain.transformations import _is_already_stabilized_denom


def _select_diverse_expressions(expressions: list[str], limit: int) -> list[str]:
    """Select valid expressions using quality-neutral novelty rather than keyword bias."""
    if limit <= 0:
        return []
    remaining = list(dict.fromkeys(expressions))
    selected: list[str] = []
    token_sets = {
        expr: set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", expr.lower()))
        for expr in remaining
    }
    while remaining and len(selected) < limit:
        if not selected:
            chosen = remaining[0]
        else:
            chosen = max(
                remaining,
                key=lambda expr: min(
                    1.0
                    - (
                        len(token_sets[expr] & token_sets[other])
                        / max(1, len(token_sets[expr] | token_sets[other]))
                    )
                    for other in selected
                ),
            )
        selected.append(chosen)
        remaining.remove(chosen)
    return selected


def _catalog_fallback_expressions(
    catalog: BrainCatalog,
    limit: int,
    *,
    required_fields: list[str] | None = None,
    excluded_expressions: list[str] | None = None,
    allowed_field_scope: set[str] | list[str] | tuple[str, ...] | None = None,
    selection_seed: str | None = None,
    telemetry: dict[str, Any] | None = None,
) -> list[str]:
    """Build conservative fallbacks from the active catalog, never a fixed alpha list."""
    compiler = ExpressionCompiler(catalog)
    catalog_fields = {field.name: field for field in catalog.fields}
    required_field_names = {
        str(name) for name in (required_fields or []) if str(name) in catalog_fields
    }
    scope_is_active = allowed_field_scope is not None
    scope_names = {str(name) for name in (allowed_field_scope or [])}
    if scope_is_active:
        permitted_names = scope_names | required_field_names
        fields = sorted(name for name in catalog.field_names if name in permitted_names)
    else:
        fields = sorted(catalog.field_names)
    operators = catalog.operator_map
    excluded_normalized: set[str] = set()
    for excluded in excluded_expressions or []:
        validation = compiler.validate(str(excluded))
        excluded_normalized.add(
            validation.normalized_expression
            if validation.valid
            else re.sub(r"\s+", "", str(excluded).lower())
        )
    candidates: list[str] = []
    field_types = {
        name: catalog_fields[name].data_type.strip().lower()
        for name in fields
        if name in catalog_fields
    }
    matrix_fields = [
        name for name in fields if field_types.get(name, "unknown") == "matrix"
    ]
    # Prefer semantically safe smoothed candidates, while keeping the helper
    # usable with small/custom catalogs that expose only scalar fields.
    required_matrix_fields = list(
        dict.fromkeys(
            name
            for name in (required_fields or [])
            if name in field_types and field_types[name] == "matrix"
        )
    )
    # A small public ``limit`` must not cap the search space before historical
    # exclusions are applied. Keep the expansion finite while allowing the
    # required-field topologies below to reach a novel candidate. Seeded
    # autonomous selection gets a larger bounded pool; callers without a seed
    # retain the historical capacity and ordering contract.
    if selection_seed is not None:
        candidate_capacity = min(256, max(limit * 8, 128))
    else:
        candidate_capacity = (
            max(limit, 128) if len(required_matrix_fields) > 1 else limit
        )
    preferred_fields = list(
        dict.fromkeys(required_matrix_fields + (matrix_fields or fields))
    )
    fundamental_markers = (
        "pb",
        "pe",
        "roic",
        "roe",
        "ebitda",
        "eps",
        "sales",
        "assets",
    )
    preferred_fields = sorted(
        preferred_fields,
        key=lambda name: (
            not any(marker in name.lower() for marker in fundamental_markers),
            name,
        ),
    )
    # Keep the deterministic fallback batch economically diverse rather than
    # consuming the limit with only valuation fields.
    diversity_markers = ("adv", "volume", "returns", "volatility", "vwap", "std")
    preferred_fields = sorted(
        preferred_fields,
        key=lambda name: (
            not any(marker in name.lower() for marker in diversity_markers),
            name,
        ),
    )
    generation_capacity = candidate_capacity if selection_seed is not None else limit
    # Round-robin category hints ensures small fallback batches still cover
    # fundamental, earnings, market-dynamics, microstructure, and horizon dimensions.
    all_candidates_pool = list(
        dict.fromkeys(preferred_fields + fields + sorted(catalog.field_names))
    )
    g0 = list(
        dict.fromkeys(
            [
                n
                for n in all_candidates_pool
                if any(m in n.lower() for m in ("pb", "pe", "roic", "fnd_pb", "fnd_pe"))
            ]
        )
    )
    g0.sort(
        key=lambda x: (0 if any(k in x.lower() for k in ("pb", "pe", "roic")) else 1, x)
    )

    g1 = list(
        dict.fromkeys(
            [
                n
                for n in all_candidates_pool
                if any(m in n.lower() for m in ("roe", "ebitda", "eps", "est_"))
            ]
        )
    )

    g2 = list(
        dict.fromkeys(
            [
                n
                for n in all_candidates_pool
                if any(m in n.lower() for m in ("adv20", "volume", "returns"))
            ]
        )
    )

    g3 = list(
        dict.fromkeys(
            [
                n
                for n in all_candidates_pool
                if any(m in n.lower() for m in ("vwap", "turnover"))
            ]
        )
    )

    g4 = list(
        dict.fromkeys(
            [
                n
                for n in all_candidates_pool
                if any(m in n.lower() for m in ("close", "open", "high", "low"))
            ]
        )
    )

    groups = [g0, g1, g2, g3, g4]
    max_group_len = max((len(g) for g in groups), default=0)
    interleaved: list[str] = []
    for i in range(max_group_len):
        for g in groups:
            if i < len(g) and g[i] not in interleaved:
                interleaved.append(g[i])
    for f in preferred_fields:
        if f not in interleaved:
            interleaved.append(f)
    preferred_fields = interleaved

    preflight_validator = StrictAstPreflightValidator(catalog)

    def add(expression: str) -> None:
        if len(candidates) >= candidate_capacity or expression in candidates:
            return
        validation = compiler.validate(expression)
        if (
            validation.valid
            and validation.normalized_expression not in excluded_normalized
        ):
            is_valid, _ = preflight_validator.validate_expression(
                validation.normalized_expression
            )
            if is_valid:
                candidates.append(validation.normalized_expression)

    seed_fingerprint: str | None = None
    if selection_seed is not None:
        seed_payload = json.dumps(
            {
                "seed": str(selection_seed),
                "catalog_version": str(getattr(catalog, "catalog_version", "")),
                "scope": sorted(scope_names) if scope_is_active else None,
                "required_fields": sorted(required_field_names),
                "excluded_expressions": sorted(excluded_normalized),
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        seed_digest = hashlib.sha256(seed_payload.encode("utf-8")).hexdigest()
        seed_fingerprint = hashlib.sha256(
            str(selection_seed).encode("utf-8")
        ).hexdigest()[:16]
        selection_rng = random.Random(int(seed_digest, 16))
    else:
        selection_rng = None

    def finalize_candidates() -> list[str]:
        required_lower = {name.lower() for name in required_field_names}
        if selection_seed is None:
            if required_lower:
                complete = [
                    expression
                    for expression in candidates
                    if required_lower
                    <= {
                        str(field).lower()
                        for field in compiler.validate(expression).referenced_fields
                    }
                ]
                selected = (complete + [c for c in candidates if c not in complete])[
                    :limit
                ]
            else:
                selected = candidates[:limit]
            required_preserved = not required_lower or all(
                required_lower
                <= {
                    str(field).lower()
                    for field in compiler.validate(expression).referenced_fields
                }
                for expression in selected
            )
        else:
            shuffled = list(candidates)
            assert selection_rng is not None
            selection_rng.shuffle(shuffled)
            required_lower = {name.lower() for name in required_field_names}
            if required_lower:
                complete = [
                    expression
                    for expression in shuffled
                    if required_lower
                    <= {
                        str(field).lower()
                        for field in compiler.validate(expression).referenced_fields
                    }
                ]
                selected = complete[:limit]
            else:
                selected = shuffled[:limit]
            required_preserved = (
                not required_lower
                or bool(selected)
                and all(
                    required_lower
                    <= {
                        str(field).lower()
                        for field in compiler.validate(expression).referenced_fields
                    }
                    for expression in selected
                )
            )
        if telemetry is not None:
            telemetry.update(
                {
                    "pool_size": len(candidates),
                    "pool_capacity": candidate_capacity,
                    "selected_count": len(selected),
                    "seed_fingerprint": seed_fingerprint,
                    "required_field_preservation": required_preserved,
                }
            )
        return selected

    group_candidates = [
        field.name
        for field in catalog.fields
        if field.name in fields
        and (
            str(getattr(field, "data_type", "")).strip().lower()
            in {"group", "classification"}
            or str(getattr(field, "field_role", "")).strip().lower()
            in {"group", "classification"}
            or str(getattr(field, "category", "")).strip().lower()
            in {"group", "classification"}
        )
    ]
    group_field = group_candidates[0] if group_candidates else None

    # If the LLM response is unusable, preserve the card's semantic contract
    # in every deterministic fallback. A generic catalog-valid field would
    # otherwise make the candidate look executable while dropping required
    # economic drivers. Build several catalog-derived topologies so that a
    # failed first simulation can advance to a genuinely new formulation.
    if required_matrix_fields and len(required_matrix_fields) > 1:

        def _fold(operator_name: str, terms: list[str]) -> str | None:
            operator = operators.get(operator_name)
            if operator is None or not (operator.min_args <= 2 <= operator.max_args):
                return None
            if not terms:
                return None
            if any("reverse(" in t for t in terms) and len(terms) > 2:
                terms = terms[:2]
            elif operator_name in ("add", "subtract") and len(terms) > 3:
                terms = terms[:3]
            result = terms[0]
            for term in terms[1:]:
                if operator_name == "divide":
                    denom_str = term.strip()
                    if not _is_already_stabilized_denom(denom_str):
                        denom_str = f"add(abs({denom_str}), 0.001)"
                    result = f"divide({result},{denom_str})"
                else:
                    result = f"{operator_name}({result},{term})"
            return result

        ranked = (
            [f"rank({name})" for name in required_matrix_fields]
            if "rank" in operators
            else []
        )
        zscored = (
            [f"zscore({name})" for name in required_matrix_fields]
            if "zscore" in operators
            else []
        )
        if "reverse" in operators and len(required_matrix_fields) >= 2:
            # The intent mapper orders these fields by the card contract. The
            # second mapped driver is inverted only as a bounded diversity
            # variant; the semantic gate still requires all mapped fields.
            if ranked:
                ranked[1] = f"reverse({ranked[1]})"
            if zscored:
                zscored[1] = f"reverse({zscored[1]})"

        if ranked and "add" in operators:
            add(_fold("add", ranked) or "")
            if group_field and "group_neutralize" in operators:
                core = _fold("add", ranked)
                if core:
                    add(f"group_neutralize({core},{group_field})")
        if zscored and "add" in operators:
            add(_fold("add", zscored) or "")
        if ranked and "multiply" in operators:
            add(_fold("multiply", ranked) or "")

        raw_fields = _fold("multiply", required_matrix_fields)
        if raw_fields:
            add(raw_fields)
        raw_sum = _fold("add", required_matrix_fields)
        if raw_sum:
            add(raw_sum)
            if group_field and "group_neutralize" in operators:
                add(f"group_neutralize({raw_sum},{group_field})")
            if group_field and "group_zscore" in operators:
                add(f"group_zscore({raw_sum},{group_field})")

        for operator_name in ("ts_zscore", "ts_rank"):
            operator = operators.get(operator_name)
            if operator is None or not (operator.min_args <= 2 <= operator.max_args):
                continue
            windowed = [f"{operator_name}({name},5)" for name in required_matrix_fields]
            if "add" in operators:
                add(_fold("add", windowed) or "")

        # Continue with a bounded catalog-derived topology pool before the
        # single-field generators below. Historical exclusions can contain
        # every early formula from one family, so vary the approved operator,
        # group, and lookback dimensions while preserving every required field.
        multifield_combiners = [
            name
            for name in ("add", "multiply", "subtract")
            if name in operators
            and operators[name].min_args <= 2 <= operators[name].max_args
        ]
        multifield_unaries = [
            name
            for name in ("rank", "zscore", "reverse")
            if name in operators
            and operators[name].min_args <= 1 <= operators[name].max_args
        ]
        multifield_timeseries = [
            name
            for name in ("ts_mean", "ts_rank", "ts_zscore", "ts_decay_linear")
            if name in operators
            and operators[name].min_args <= 2 <= operators[name].max_args
        ]
        multifield_group_fields = list(
            dict.fromkeys(
                field.name
                for field in catalog.fields
                if field.name in fields
                if (
                    str(field.data_type).strip().lower() in {"group", "classification"}
                    or str(field.category).strip().upper()
                    in {"GROUP", "CLASSIFICATION"}
                )
            )
        )[:4]
        multifield_group_operators = [
            name
            for name in (
                "group_neutralize",
                "group_zscore",
                "group_rank",
                "group_scale",
            )
            if name in operators
            and operators[name].min_args <= 2 <= operators[name].max_args
        ]

        def _terms(operator_name: str, window: int | None = None) -> list[str] | None:
            operator = operators.get(operator_name)
            if operator is None:
                return None
            if window is None:
                if not (operator.min_args <= 1 <= operator.max_args):
                    return None
                return [f"{operator_name}({field})" for field in required_matrix_fields]
            if not (operator.min_args <= 2 <= operator.max_args):
                return None
            return [
                f"{operator_name}({field},{window})" for field in required_matrix_fields
            ]

        def _add_multifield_family(terms: list[str]) -> None:
            for combiner in multifield_combiners:
                combined = _fold(combiner, terms)
                if combined:
                    add(combined)
                    for group_field_name in multifield_group_fields:
                        for group_operator in multifield_group_operators:
                            add(f"{group_operator}({combined},{group_field_name})")

        for unary in multifield_unaries:
            unary_terms = _terms(unary)
            if unary_terms:
                _add_multifield_family(unary_terms)

        # Pair the two principal cross-sectional transforms in both orders;
        # this adds directional variants without enumerating arbitrary field
        # combinations.
        if "rank" in multifield_unaries and "zscore" in multifield_unaries:
            rank_terms = _terms("rank")
            zscore_terms = _terms("zscore")
            if rank_terms and zscore_terms:
                _add_multifield_family(
                    [
                        rank_terms[index] if index % 2 == 0 else zscore_terms[index]
                        for index in range(len(required_matrix_fields))
                    ]
                )
                _add_multifield_family(
                    [
                        zscore_terms[index] if index % 2 == 0 else rank_terms[index]
                        for index in range(len(required_matrix_fields))
                    ]
                )

        # Lookback windows are intentionally a small fixed policy surface;
        # all operators and fields in the resulting expressions still come
        # from the active catalog and are compiler-validated by ``add``.
        for window in (3, 5, 10, 20, 60):
            for timeseries in multifield_timeseries:
                timeseries_terms = _terms(timeseries, window)
                if timeseries_terms:
                    _add_multifield_family(timeseries_terms)

    windows = (5, 20, 60)
    generators = []
    # Interleave generator families to guarantee broad category coverage in small fallback batches:
    # 1. Primary smoothing
    if "ts_decay_linear" in operators:
        generators.append(
            lambda f, idx: f"ts_decay_linear({f}, {windows[idx % len(windows)]})"
        )
    # 2. Primary time series
    if "ts_zscore" in operators:
        generators.append(
            lambda f, idx: f"ts_zscore({f}, {windows[(idx + 2) % len(windows)]})"
        )
    # 3. Primary group
    if group_field and "group_zscore" in operators:
        generators.append(lambda f, idx: f"group_zscore({f}, {group_field})")
    # 4. Primary cross-sectional
    if "rank" in operators:
        generators.append(lambda f, idx: f"rank({f})")
    # 5. Primary robust bounding
    if "winsorize" in operators:
        generators.append(lambda f, idx: f"winsorize({f}, 3)")
    # 6. Secondary smoothing
    if "ts_mean" in operators:
        generators.append(
            lambda f, idx: f"ts_mean({f}, {windows[(idx + 1) % len(windows)]})"
        )
    # Extended smoothing
    if "ts_decay_exp_window" in operators:
        generators.append(
            lambda f, idx: (
                f"ts_decay_exp_window({f}, {windows[(idx + 2) % len(windows)]}, 0.5)"
            )
        )
    # Extended time-series
    if "ts_rank" in operators:
        generators.append(lambda f, idx: f"ts_rank({f}, {windows[idx % len(windows)]})")
    if "ts_std_dev" in operators:
        generators.append(
            lambda f, idx: f"ts_std_dev({f}, {windows[(idx + 1) % len(windows)]})"
        )
    # Extended group
    if group_field:
        if "group_rank" in operators:
            generators.append(lambda f, idx: f"group_rank({f}, {group_field})")
        if "group_scale" in operators:
            generators.append(lambda f, idx: f"group_scale({f}, {group_field})")
        if "group_neutralize" in operators:
            generators.append(lambda f, idx: f"group_neutralize({f}, {group_field})")
    # Extended cross-sectional
    if "zscore" in operators:
        generators.append(lambda f, idx: f"zscore({f})")
    if "scale" in operators:
        generators.append(lambda f, idx: f"scale({f})")
    # Extended robust bounding
    if "clip" in operators:
        generators.append(lambda f, idx: f"clip({f}, -2.5, 2.5)")
    # Extended statistical moments & dynamic changes
    if "ts_delta" in operators:
        generators.append(
            lambda f, idx: f"ts_delta({f}, {windows[idx % len(windows)]})"
        )
    if "ts_skewness" in operators:
        generators.append(
            lambda f, idx: f"ts_skewness({f}, {windows[(idx + 1) % len(windows)]})"
        )
    # Extended non-linear transforms
    if "signed_power" in operators:
        generators.append(lambda f, idx: f"signed_power({f}, 2)")
    # Extended group statistics
    if group_field and "group_mean" in operators:
        generators.append(lambda f, idx: f"group_mean({f}, 1, {group_field})")

    if generators:
        for round_idx in range(len(generators)):
            for idx, field_name in enumerate(preferred_fields):
                gen_idx = (idx + round_idx) % len(generators)
                expr = generators[gen_idx](field_name, idx + round_idx)
                add(expr)
                if len(candidates) >= generation_capacity:
                    break
            if len(candidates) >= generation_capacity:
                break

    if not candidates:
        # Catalog metadata is the only source for fallback operators; do not
        # substitute a named legacy operator when a custom catalog is active.
        for operator_name, operator in sorted(operators.items()):
            if operator.min_args <= 1 <= operator.max_args:
                for field_name in preferred_fields:
                    add(f"{operator_name}({field_name})")
                    if len(candidates) >= candidate_capacity:
                        return finalize_candidates()
    if not candidates:
        for field_name in fields:
            add(field_name)
            if len(candidates) >= candidate_capacity:
                break
    return finalize_candidates()


