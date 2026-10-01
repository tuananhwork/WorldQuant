"""Alpha generation capability boundary."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Literal, Protocol, Sequence

import httpx

from brain_research.application.ast_validator import StrictAstPreflightValidator
from brain_research.application.context_compiler import (
    extract_signal_structural_fingerprint,
)
from brain_research.application.generation import (
    CrossDatasetPairingEngine,
    GenerationResult,
    MCTSMutationEngine,
    run_multi_generation_evolution_cycle,
    synthesize_remediation_directives,
)
from brain_research.application.hypothesis_planning import (
    compact_historical_experiments,
)
from brain_research.application.pipeline_contracts import (
    CanonicalHypothesisCard,
    ExpressionFeasibilityGate,
    FieldIntentMapper,
)
from brain_research.domain.alpha import (
    BrainCatalog,
    ExpressionCompiler,
    _extract_failed_checks_and_cues,
    default_catalog,
)
from brain_research.domain.memory import AlphaPopulation
from brain_research.domain.models import (
    AlphaCandidate,
    AlphaRefinementResponse,
    CandidateEvaluation,
    CandidateExperiment,
    CandidateSimulation,
    ExperimentPlan,
    ResearchHypothesis,
    ResearchPacket,
    StrategicDecisionType,
    StrategicDirective,
    SyntaxRepairResponse,
    SynthesisReflectionDecision,
)
from brain_research.domain.transformations import (
    ASTGeneticEngine,
    contains_operator_family,
    get_ast_depth,
    has_unconstrained_divide,
    sanitize_ast_root_wrappers,
)
from brain_research.domain.transformations import (
    apply_metric_remediation as apply_metric_remediation,
)


def _is_timeout_error(exc: BaseException) -> bool:
    """Check if exception represents a network, socket, or provider timeout."""
    if isinstance(exc, (TimeoutError, httpx.TimeoutException)):
        return True
    cause = getattr(exc, "__cause__", None)
    if cause and isinstance(cause, (TimeoutError, httpx.TimeoutException)):
        return True
    exc_type = type(exc).__name__.lower()
    cause_type = type(cause).__name__.lower() if cause else ""
    if "timeout" in exc_type or "timeout" in cause_type:
        return True
    msg = str(exc).lower()
    cause_msg = str(cause).lower() if cause else ""
    return (
        "readtimeout" in msg
        or "readtimeout" in cause_msg
        or "timed out" in msg
        or "timed out" in cause_msg
        or "timeout" in msg
        or "timeout" in cause_msg
    )


def _safe_candidate_id(
    base_id: str | None = None,
    action: str = "cand",
    extra: str = "",
    max_len: int = 48,
) -> str:
    """Generate a safe bounded candidate ID."""
    clean_root = "cand"
    if base_id:
        clean_root = re.split(
            r"-(?:jump|plan|opt|rob|cross|cr\d+|refine|smut|inv|mut)", base_id
        )[0][:12]
        clean_root = re.sub(r"[^a-zA-Z0-9_]", "", clean_root) or "cand"
    seed_str = f"{base_id}_{action}_{extra}"
    entropy_hash = hashlib.sha256(seed_str.encode("utf-8")).hexdigest()[:8]
    action_tag = action[:6]
    candidate_id = f"{clean_root}-{action_tag}-{entropy_hash}"
    if len(candidate_id) > max_len:
        candidate_id = candidate_id[:max_len]
    return candidate_id


def _get_dynamic_dataset_fields() -> frozenset[str]:
    try:
        from brain_research.domain.alpha import default_catalog

        return frozenset(f.name for f in default_catalog().fields)
    except Exception:
        return frozenset()


EXTENDED_DATASET_FIELDS: frozenset[str] = _get_dynamic_dataset_fields()

_MUTATION_FEEDBACK_MAX_CHARS = 2048
_MUTATION_FEEDBACK_MAX_ITEMS = 8
_MUTATION_FEEDBACK_ITEM_MAX_CHARS = 256


def _bound_feedback_items(values: list[str] | None) -> list[str]:
    """Normalize analysis feedback before it reaches mutation heuristics."""

    if not values:
        return []
    bounded: list[str] = []
    for value in values:
        item = str(value).strip()[:_MUTATION_FEEDBACK_ITEM_MAX_CHARS]
        if item and item not in bounded:
            bounded.append(item)
        if len(bounded) >= _MUTATION_FEEDBACK_MAX_ITEMS:
            break
    return bounded


def sanitize_lineage(lineage: Any) -> list[str]:
    """Ensure candidate.lineage array only contains candidate IDs and brief action codes <= 128 chars.
    Strips raw diagnostic feedback text (ANALYZE_FEEDBACK, reflection_feedback, long prose)
    to prevent context rot.
    """
    clean: list[str] = []
    if not lineage:
        return clean
    for item in lineage:
        if not item or not isinstance(item, str):
            continue
        s = item.strip()
        if not s:
            continue
        if (
            "ANALYZE_FEEDBACK:" in s
            or "reflection_feedback:" in s
            or "REFLECTION_DIRECTIVE:" in s
            or len(s) > 128
        ):
            prefix = s.split(":")[0] if ":" in s else "remediation"
            if len(prefix) <= 64 and prefix not in clean:
                clean.append(prefix)
            continue
        if s not in clean:
            clean.append(s)
    return clean


def _bound_mutation_feedback(
    reflection_feedback: str | None,
    diagnostic_culprits: list[str] | None,
    reflection_directives: list[str] | None,
) -> tuple[str | None, list[str], list[str]]:
    """Build a small, deterministic context for existing mutation logic."""

    feedback = (
        str(reflection_feedback).strip()[:_MUTATION_FEEDBACK_MAX_CHARS]
        if reflection_feedback
        else ""
    )
    culprits = _bound_feedback_items(diagnostic_culprits)
    directives = _bound_feedback_items(reflection_directives)
    sections = []
    if feedback:
        sections.append(f"reflection_feedback: {feedback}")
    if culprits:
        sections.append(f"diagnostic_culprits: {', '.join(culprits)}")
    if directives:
        sections.append(f"reflection_directives: {', '.join(directives)}")
    context = "\n".join(sections)[:_MUTATION_FEEDBACK_MAX_CHARS]
    return (context or None), culprits, directives


def _replace_expression_fields(
    expression: str,
    replacements: dict[str, str] | None,
) -> str:
    """Apply bounded token-safe field proxy replacements to an expression."""

    replaced = expression
    for source, target in sorted(
        (replacements or {}).items(), key=lambda item: -len(item[0])
    )[:8]:
        source_name = str(source).strip()
        target_name = str(target).strip()
        if not source_name or not target_name or source_name == target_name:
            continue
        replaced = re.sub(
            rf"(?<![A-Za-z0-9_]){re.escape(source_name)}(?![A-Za-z0-9_])",
            target_name,
            replaced,
        )
    return replaced


def has_inner_subtree_mutation(original_expr: str, mutated_expr: str) -> bool:
    """Return True if mutated_expr modifies core operators, AST structure, or fields,
    and not merely changing lookback windows (e.g. 5 -> 20 -> 15) or scalar numbers.
    """
    if not original_expr or not mutated_expr or original_expr == mutated_expr:
        return False

    skeleton_orig = re.sub(r"\b\d+(\.\d+)?\b", "#", original_expr.replace(" ", ""))
    skeleton_mut = re.sub(r"\b\d+(\.\d+)?\b", "#", mutated_expr.replace(" ", ""))

    return skeleton_orig != skeleton_mut


def _generate_inner_subtree_and_window_mutations(
    expression: str,
    forbid_trivial_window_only: bool = False,
) -> list[str]:
    """Deprecated rule-based mutation helper; returns empty list in 100% Pure LLM mode."""
    return []


def assess_expression_diversity(
    expressions: list[str], catalog: BrainCatalog | None = None
) -> dict[str, Any]:
    """Return informational field and structural diversity metrics, not a gate."""
    if not expressions:
        return {
            "total": 0,
            "unique": 0,
            "unique_ratio": 0.0,
            "field_coverage_ratio": 0.0,
            "coverage_ratio": 0.0,
            "covered_count": 0,
            "used_fields": [],
            "categories": {},
            "category_count": 0,
            "non_price_field_ratio": 0.0,
            "structural_diversity": 0.0,
        }
    available = catalog.field_names if catalog is not None else EXTENDED_DATASET_FIELDS
    category_map = (
        {field.name: field.category for field in catalog.fields}
        if catalog is not None
        else {}
    )
    operator_names = set(catalog.operator_map.keys()) if catalog is not None else set()
    normalized_available = {field.lower() for field in available}
    covered_count = 0
    used_fields: set[str] = set()
    signatures: set[tuple[str, ...]] = set()
    for expr in expressions:
        tokens = set(re.findall(r"[a-z_][a-z0-9_]*", expr.lower()))
        matching = tokens.intersection(normalized_available)
        if matching:
            covered_count += 1
            used_fields.update(matching)
        if operator_names:
            op_tokens = sorted(token for token in tokens if token in operator_names)
        else:
            op_tokens = sorted(
                token
                for token in tokens
                if token.startswith(
                    (
                        "ts_",
                        "group_",
                        "rank",
                        "add",
                        "subtract",
                        "multiply",
                        "divide",
                        "trade_when",
                        "bucket",
                        "signed_power",
                        "clip",
                        "winsorize",
                        "if_else",
                        "greater",
                        "less",
                        "scale",
                    )
                )
            )
        signatures.add(tuple(op_tokens))
    categories: dict[str, int] = {}
    price_volume_fields = {
        "close",
        "open",
        "high",
        "low",
        "volume",
        "vwap",
        "returns",
        "adv20",
        "adv60",
        "turnover",
        "sharesout",
        "market_cap",
    }
    for field in used_fields:
        category = category_map.get(field, "extended")
        categories[category] = categories.get(category, 0) + 1
    unique = len(set(expressions))
    ratio = covered_count / len(expressions)
    non_price_count = sum(
        1 for field in used_fields if field not in price_volume_fields
    )
    non_price_ratio = non_price_count / len(used_fields) if used_fields else 0.0
    return {
        "total": len(expressions),
        "unique": unique,
        "unique_ratio": unique / len(expressions),
        "field_coverage_ratio": ratio,
        "coverage_ratio": ratio,
        "covered_count": covered_count,
        "used_fields": sorted(used_fields),
        "categories": categories,
        "category_count": len(categories),
        "non_price_field_ratio": non_price_ratio,
        "structural_diversity": len(signatures) / len(expressions),
    }


def check_extended_field_coverage(
    expressions: list[str], catalog: BrainCatalog | None = None
) -> dict[str, Any]:
    """Deprecated diagnostic alias; this function no longer enforces a pass/fail gate."""
    import warnings

    warnings.warn(
        "check_extended_field_coverage is deprecated; use assess_expression_diversity",
        DeprecationWarning,
        stacklevel=2,
    )
    return assess_expression_diversity(expressions, catalog=catalog)


# Preserved for backward/import compatibility only as legacy data
FUNDAMENTAL_TAXONOMY: dict[str, list[str]] = {
    "leverage_assets": [
        "divide(liability_field, asset_field)",
        "divide(working_capital_field, asset_field)",
        "divide(retained_earnings_field, asset_field)",
    ],
    "cashflow_profit": [
        "divide(capex_field, equity_field)",
        "divide(cashflow_op_field, asset_field)",
        "divide(ebitda_field, asset_field)",
        "divide(gross_profit_field, asset_field)",
    ],
    "efficiency_turnover": [
        "divide(inventory_field, equity_field)",
        "divide(sales_field, asset_field)",
        "divide(sales_field, liability_field)",
    ],
}


def generate_technical_drivers(
    n: int | list[str] = 10,
    signals: list[str] | None = None,
    catalog: BrainCatalog | None = None,
) -> list[str]:
    """Return explicit technical drivers (no fixed formulas), returning [] by default.

    Validates signals against the catalog when provided.
    """
    if isinstance(n, (list, tuple, set)):
        if catalog is None and isinstance(signals, BrainCatalog):
            catalog = signals
        signals = list(n)
        n = 10
    del n
    if not signals:
        return []
    candidates = list(dict.fromkeys(signals))
    if catalog is None:
        return candidates
    compiler = ExpressionCompiler(catalog)
    return [s for s in candidates if compiler.validate(s).valid]


def generate_taxonomy_expressions(
    catalog: BrainCatalog | None = None,
    expressions: list[str] | None = None,
    paired_expressions: list[str] | None = None,
    *,
    paired: list[str] | None = None,
    call_pairing_engine: bool = False,
    include_paired: bool = False,
) -> list[str]:
    """Return explicit taxonomy candidates; fail closed by default.

    Does not call CrossDatasetPairingEngine by default.
    Applies explicit catalog validation when a catalog is provided.
    """
    if isinstance(catalog, (list, tuple, set)):
        if expressions is None:
            expressions = list(catalog)
        catalog = None

    effective_paired = paired_expressions or paired or []
    candidates = list(dict.fromkeys((expressions or []) + effective_paired))

    if (call_pairing_engine or include_paired) and catalog is not None:
        engine_paired = CrossDatasetPairingEngine.generate_paired_expressions(
            catalog=catalog
        )
        for p in engine_paired:
            if p not in candidates:
                candidates.append(p)

    if not candidates:
        return []
    if catalog is None:
        return candidates
    compiler = ExpressionCompiler(catalog)
    return [expr for expr in candidates if compiler.validate(expr).valid]


class ASTDecorrelator:
    @staticmethod
    def _find_call_args(
        expr: str, func_name: str
    ) -> list[tuple[int, int, str, list[str]]]:
        """Find function calls like `func_name(...)` handling balanced parentheses.
        Returns list of (start_idx, end_idx, full_matched_substring, [arg_strings]).
        """
        results: list[tuple[int, int, str, list[str]]] = []
        pattern = re.compile(rf"\b{re.escape(func_name)}\s*\(", re.IGNORECASE)
        for match in pattern.finditer(expr):
            start_idx = match.start()
            open_paren_idx = match.end() - 1

            depth = 0
            current_arg: list[str] = []
            args: list[str] = []
            i = open_paren_idx
            while i < len(expr):
                ch = expr[i]
                if ch == "(":
                    if depth > 0:
                        current_arg.append(ch)
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        args.append("".join(current_arg).strip())
                        end_idx = i + 1
                        full_match = expr[start_idx:end_idx]
                        results.append((start_idx, end_idx, full_match, args))
                        break
                    else:
                        current_arg.append(ch)
                elif ch == "," and depth == 1:
                    args.append("".join(current_arg).strip())
                    current_arg = []
                else:
                    if depth > 0:
                        current_arg.append(ch)
                i += 1
        return results

    @staticmethod
    def decorrelate_expression(
        expression: str,
        toxic_denominators: list[str] | None = None,
        target_denominators: list[str] | None = None,
    ) -> list[str]:
        """Generate a list of decorrelated candidate expressions with balanced parentheses parsing:
        1. Replace divide(X, cap) -> divide(X, equity), divide(X, assets), divide(X, liabilities)
        2. Replace multiply(rank(A), rank(B)) -> add(group_rank(A, industry), group_rank(B, industry))
        3. Shift time window parameters (ts_std_dev 20 -> 15/25, ts_decay_linear 5 -> 7/8, ts_rank 5 -> 20/30)
        """
        if not expression:
            return []

        tox_denoms = toxic_denominators if toxic_denominators is not None else []
        tgt_denoms = target_denominators if target_denominators is not None else []

        results: list[str] = []

        def _add(expr: str) -> None:
            if expr and expr != expression and expr not in results:
                results.append(expr)

        # 1. Denominator Swapping using balanced paren parser
        div_calls = ASTDecorrelator._find_call_args(expression, "divide")
        for start_i, end_i, _full_match, args in div_calls:
            if len(args) == 2 and args[1].strip() in tox_denoms:
                num = args[0]
                for target in tgt_denoms:
                    replaced = f"divide({num}, {target})"
                    new_expr = expression[:start_i] + replaced + expression[end_i:]
                    _add(new_expr)

        # Fallback slash division: X / cap
        for td in tox_denoms:
            slash_pattern = re.compile(rf"/\s*{re.escape(td)}\b", re.IGNORECASE)
            if slash_pattern.search(expression):
                for target in tgt_denoms:
                    new_expr = slash_pattern.sub(f"/ {target}", expression)
                    _add(new_expr)

        # 2. Operator Swapping: multiply -> add with balanced parens
        mult_calls = ASTDecorrelator._find_call_args(expression, "multiply")
        for start_i, end_i, _full_match, args in mult_calls:
            if len(args) == 2:
                arg0, arg1 = args[0], args[1]

                rank0_calls = ASTDecorrelator._find_call_args(arg0, "rank")
                rank1_calls = ASTDecorrelator._find_call_args(arg1, "rank")

                if (
                    len(rank0_calls) == 1
                    and rank0_calls[0][0] == 0
                    and rank0_calls[0][1] == len(arg0)
                    and len(rank1_calls) == 1
                    and rank1_calls[0][0] == 0
                    and rank1_calls[0][1] == len(arg1)
                ):
                    inner0 = rank0_calls[0][3][0]
                    inner1 = rank1_calls[0][3][0]

                    rank_variant = f"add(rank({inner0}), rank({inner1}))"
                    _add(expression[:start_i] + rank_variant + expression[end_i:])

                gen_variant = f"add({arg0}, {arg1})"
                _add(expression[:start_i] + gen_variant + expression[end_i:])

        if "*" in expression and "/*" not in expression:
            parts = expression.split("*")
            if len(parts) == 2:
                _add(f"{parts[0].strip()} + {parts[1].strip()}")

        # 3. Window Rescaling with balanced parens
        window_configs: list[tuple[str, str, list[str]]] = []
        for func_name, target_win, rescaled_wins in window_configs:
            fn_calls = ASTDecorrelator._find_call_args(expression, func_name)
            for start_i, end_i, _full_match, args in fn_calls:
                if len(args) == 2 and args[1].strip() == target_win:
                    inner_var = args[0]
                    for rw in rescaled_wins:
                        replaced = f"{func_name}({inner_var}, {rw})"
                        new_expr = expression[:start_i] + replaced + expression[end_i:]
                        _add(new_expr)

        return results


class AlphaGenerationPort(Protocol):
    """Minimal typed port exposed to the Alpha Agent."""

    def generate(
        self,
        packet: ResearchPacket,
        *,
        mode: Literal["exploration", "exploitation"] | str = "exploration",
        parent_candidate: Any | None = None,
        prior_experiments: list[CandidateExperiment] | None = None,
        cartography: Any | None = None,
        known_correlations: list[dict[str, Any]] | list[Any] | Any | None = None,
        memory: Any | None = None,
        topic: str | None = None,
        regime: str | None = None,
        policy: Any | None = None,
        excluded_expressions: list[str] | None = None,
        temperature: float | None = None,
        reflection_directives: list[str] | None = None,
        diagnostic_culprits: list[str] | None = None,
        negative_constraints: str | list[str] | None = None,
        excluded_field_names: list[str] | set[str] | None = None,
        **kwargs: Any,
    ) -> GenerationResult:
        """Generate typed candidate output from a research packet."""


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


class AlphaAgent:
    """Generate and locally validate candidates; it has no browser permissions."""

    def __init__(
        self,
        generator: AlphaGenerationPort | None = None,
        *,
        catalog: BrainCatalog | None = None,
        client: Any | None = None,
    ) -> None:
        self.generator = generator
        self.compiler = ExpressionCompiler(catalog) if catalog is not None else None
        self.client = client or (
            getattr(generator, "client", None) if generator is not None else None
        )

    def assess_expression_diversity(self, expressions: list[str]) -> dict[str, Any]:
        """Return informational diversity diagnostics without rejecting a batch."""
        return assess_expression_diversity(
            expressions, catalog=self.compiler.catalog if self.compiler else None
        )

    def check_extended_field_coverage(self, expressions: list[str]) -> dict[str, Any]:
        """Deprecated compatibility alias for :meth:`assess_expression_diversity`."""
        return self.assess_expression_diversity(expressions)

    def generate(
        self,
        packet: ResearchPacket,
        *,
        mode: Literal["exploration", "exploitation"] | str = "exploration",
        parent_candidate: Any | None = None,
        prior_experiments: list[CandidateExperiment] | None = None,
        cartography: Any | None = None,
        known_correlations: list[dict[str, Any]] | list[Any] | Any | None = None,
        memory: Any | None = None,
        excluded_expressions: list[str] | None = None,
        temperature: float | None = None,
        force_subspace: bool = False,
        reflection_directives: list[str] | None = None,
        diagnostic_culprits: list[str] | None = None,
        **kwargs: Any,
    ) -> GenerationResult:
        if temperature is not None and hasattr(self.generator, "temperature"):
            try:
                self.generator.temperature = max(0.0, min(float(temperature), 2.0))
            except Exception:
                pass

        negative_constraints: list[str] = []
        if excluded_expressions:
            negative_constraints.append(
                "CREATIVE FACTOR SYNTHESIS GUIDANCE:\n"
                "Focus on novel orthogonal factor synthesis and clear economic causation derived directly from the provided hypothesis and catalog metadata. "
                "Combine required economic intents across mapped fields dynamically."
            )
        if force_subspace:
            negative_constraints.append(
                "DIVERSITY EXPLORATION GUIDANCE:\n"
                "Prior results indicate that additional structural diversity is warranted. "
                "Explore the catalog freely and select structures based on the economic mechanism, "
                "observed diagnostics, and valid field/operator contracts; do not assume a preferred domain or operator family."
            )

        # Exclude expressions by AST/fingerprint in dedupe/generator, do not ban all constitutive fields universally.
        # Field exclusion should only apply to explicit diagnostic culprits or noisy fields.
        excluded_field_names: set[str] = set()
        catalog = self.compiler.catalog if self.compiler is not None else None
        known_field_names = (
            {f.name.lower() for f in catalog.fields} if catalog is not None else set()
        )

        if diagnostic_culprits:
            for culprit in diagnostic_culprits:
                tokens = re.findall(r"[a-zA-Z_][a-zA-Z0-9_]*", culprit)
                for t in tokens:
                    if known_field_names and t.lower() in known_field_names:
                        excluded_field_names.add(t)

        existing_excluded_fields = kwargs.get("excluded_field_names")
        if existing_excluded_fields:
            if isinstance(existing_excluded_fields, (list, tuple, set, frozenset)):
                excluded_field_names.update(existing_excluded_fields)
            elif isinstance(existing_excluded_fields, str):
                excluded_field_names.add(existing_excluded_fields)

        gen_kwargs = dict(kwargs)
        if negative_constraints:
            existing_neg = gen_kwargs.get("negative_constraints")
            if existing_neg:
                combined_neg = (
                    list(existing_neg)
                    if isinstance(existing_neg, list)
                    else [str(existing_neg)]
                )
                combined_neg.extend(negative_constraints)
                gen_kwargs["negative_constraints"] = combined_neg
            else:
                gen_kwargs["negative_constraints"] = "\n\n".join(negative_constraints)
        gen_kwargs["excluded_field_names"] = sorted(excluded_field_names)

        if reflection_directives:
            reflection_directives = synthesize_remediation_directives(
                reflection_directives
            )

        try:
            return self.generator.generate(
                packet,
                mode=mode,
                parent_candidate=parent_candidate,
                prior_experiments=prior_experiments,
                cartography=cartography,
                known_correlations=known_correlations,
                memory=memory,
                excluded_expressions=excluded_expressions,
                temperature=temperature,
                reflection_directives=reflection_directives,
                diagnostic_culprits=diagnostic_culprits,
                **gen_kwargs,
            )
        except TypeError:
            try:
                return self.generator.generate(
                    packet,
                    prior_experiments=prior_experiments,
                    cartography=cartography,
                    known_correlations=known_correlations,
                    memory=memory,
                    excluded_expressions=excluded_expressions,
                    temperature=temperature,
                    **gen_kwargs,
                )
            except TypeError:
                try:
                    return self.generator.generate(
                        packet,
                        prior_experiments=prior_experiments,
                        cartography=cartography,
                        known_correlations=known_correlations,
                        memory=memory,
                        excluded_expressions=excluded_expressions,
                        temperature=temperature,
                    )
                except TypeError:
                    return self.generator.generate(
                        packet,
                        prior_experiments=prior_experiments,
                        cartography=cartography,
                        known_correlations=known_correlations,
                        memory=memory,
                    )

    def _build_refinement_prompt(
        self,
        candidate: AlphaCandidate | dict[str, Any],
        *,
        simulation: CandidateSimulation | dict[str, Any] | None = None,
        evaluation: CandidateEvaluation | dict[str, Any] | None = None,
        failed_checks: Sequence[dict[str, Any]] | None = None,
        rejection_reasons: Sequence[str] | None = None,
        negative_memory_prior_variants: Sequence[str | dict[str, Any]] | None = None,
        hypothesis: ResearchHypothesis | dict[str, Any] | None = None,
        packet: ResearchPacket | dict[str, Any] | None = None,
        policy: Any | None = None,
        mode: str = "refine",
        generation_depth: int = 1,
        max_depth: int = 10,
        prior_generation_batch_outcomes: Sequence[dict[str, Any]] | None = None,
        excluded_field_names: Sequence[str] | set[str] | None = None,
        reflection_directives: Sequence[str] | None = None,
        diagnostic_culprits: Sequence[str] | None = None,
        quarantined_fields: Sequence[str] | None = None,
    ) -> tuple[str, str]:
        """Build structured system and user prompts strictly in 100% English and zero hardcoded formula templates."""
        from brain_research.config import load_settings

        settings = getattr(self, "settings", None) or load_settings()

        cand_id = (
            candidate.candidate_id
            if isinstance(candidate, AlphaCandidate)
            else str(candidate.get("candidate_id", "cand-unknown"))
        )
        cand_expr = (
            candidate.expression
            if isinstance(candidate, AlphaCandidate)
            else str(candidate.get("expression", ""))
        )
        target_min_fit = float(getattr(policy, "min_fitness", None) or getattr(settings, "evaluation_min_fitness", 1.0))
        target_min_sh = float(getattr(policy, "min_sharpe", None) or getattr(settings, "evaluation_min_sharpe", 1.25))
        cand_hyp_id = (
            candidate.hypothesis_id
            if isinstance(candidate, AlphaCandidate)
            else candidate.get("hypothesis_id")
        )
        hyp_statement = (
            getattr(hypothesis, "statement", None)
            if hypothesis
            else (hypothesis.get("statement") if isinstance(hypothesis, dict) else None)
        )
        hyp_theme = None
        if hypothesis:
            if isinstance(hypothesis, dict):
                hyp_theme = (
                    hypothesis.get("theme")
                    or hypothesis.get("anomaly_name")
                    or (
                        hypothesis.get("target_categories", [None])[0]
                        if hypothesis.get("target_categories")
                        else None
                    )
                )
            else:
                hyp_theme = (
                    getattr(hypothesis, "anomaly_name", None)
                    or (
                        getattr(hypothesis, "target_categories", [None])[0]
                        if getattr(hypothesis, "target_categories", None)
                        else None
                    )
                    or getattr(hypothesis, "theme", None)
                )

        sim_metrics = (
            (
                simulation.metrics
                if isinstance(simulation, CandidateSimulation)
                else (simulation.get("metrics") if isinstance(simulation, dict) else {})
            )
            if simulation
            else {}
        ) or {}
        is_sharpe = float(sim_metrics.get("sharpe", 0.0) or 0.0)
        is_fitness = float(sim_metrics.get("fitness", 0.0) or 0.0)
        is_turnover = float(sim_metrics.get("turnover", 0.0) or 0.0)
        is_pnl = float(sim_metrics.get("pnl", 0.0) or 0.0)
        is_returns = float(sim_metrics.get("returns", 0.0) or 0.0)
        is_drawdown = float(sim_metrics.get("drawdown", 0.0) or 0.0)
        is_margin = float(sim_metrics.get("margin", 0.0) or 0.0)
        long_count = int(
            sim_metrics.get("longCount", sim_metrics.get("long_count", 0)) or 0
        )
        short_count = int(
            sim_metrics.get("shortCount", sim_metrics.get("short_count", 0)) or 0
        )

        checks_raw: list[dict[str, Any]] = (
            (
                simulation.checks
                if isinstance(simulation, CandidateSimulation)
                else (simulation.get("checks") if isinstance(simulation, dict) else [])
            )
            if simulation
            else []
        ) or []
        failed_checks_raw = [
            chk
            for chk in checks_raw
            if isinstance(chk, dict)
            and (
                str(chk.get("result", "")).upper() in ("FAIL", "FAILED", "ERROR")
                or chk.get("passed") is False
            )
        ]
        if failed_checks:
            for fc in failed_checks:
                if (
                    isinstance(fc, dict)
                    and (
                        str(fc.get("result", "")).upper() in ("FAIL", "FAILED", "ERROR")
                        or fc.get("passed") is False
                    )
                    and fc not in failed_checks_raw
                ):
                    failed_checks_raw.append(fc)

        eval_reasons = (
            (
                evaluation.rejection_reasons
                if isinstance(evaluation, CandidateEvaluation)
                else (
                    evaluation.get("rejection_reasons")
                    if isinstance(evaluation, dict)
                    else []
                )
            )
            if evaluation
            else []
        ) or []
        if rejection_reasons:
            for rr in rejection_reasons:
                if rr not in eval_reasons:
                    eval_reasons.append(rr)

        scorecard_lookup = {
            "is_sharpe": is_sharpe,
            "is_fitness": is_fitness,
            "is_turnover": is_turnover,
            "is_pnl": is_pnl,
            "is_returns": is_returns,
            "is_drawdown": is_drawdown,
            "is_margin": is_margin,
            "long_count": long_count,
            "short_count": short_count,
        }
        formatted_failed_checks = _extract_failed_checks_and_cues(
            scorecard=scorecard_lookup,
            rejection_reasons=eval_reasons,
            failed_checks_raw=failed_checks_raw,
        )

        formatted_prior_variants: list[dict[str, Any]] = []
        if negative_memory_prior_variants:
            for pv in negative_memory_prior_variants:
                if isinstance(pv, dict):
                    formatted_prior_variants.append(
                        {
                            "expression": str(pv.get("expression", "")),
                            "outcome": str(
                                pv.get("outcome", pv.get("status", "REJECTED"))
                            ),
                        }
                    )
                elif isinstance(pv, str) and pv.strip():
                    formatted_prior_variants.append(
                        {
                            "expression": pv.strip(),
                            "outcome": "REJECTED_PRIOR_VARIANT",
                        }
                    )

        catalog = self.compiler.catalog if self.compiler else default_catalog()
        allowed_operators = sorted(catalog.operator_map.keys())

        all_excluded_fields = set(str(f).lower() for f in (excluded_field_names or []))
        if quarantined_fields:
            all_excluded_fields.update(str(f).lower() for f in quarantined_fields)
        if diagnostic_culprits:
            for c in diagnostic_culprits:
                if c and c.isidentifier():
                    all_excluded_fields.add(c.lower())

        thematic_fields = _resolve_thematic_fields(
            catalog,
            hypothesis=hypothesis,
            packet=packet,
            max_fields=50,
            excluded_field_names=all_excluded_fields,
            reflection_directives=reflection_directives,
            candidate_expression=cand_expr,
        )
        grouping_fields = _curate_grouping_fields(catalog, max_fields=8)

        from brain_research.config import load_settings

        settings = load_settings()

        min_sh_thresh = float(
            getattr(policy, "min_sharpe", settings.evaluation_min_sharpe) or 1.25
        )
        min_fit_thresh = float(
            getattr(policy, "min_fitness", settings.evaluation_min_fitness) or 0.70
        )

        is_elite_alpha = (
            (
                is_pnl >= settings.elite_alpha_pnl_threshold
                and is_sharpe >= min_sh_thresh
            )
            or (is_sharpe >= min_sh_thresh and is_fitness >= min_fit_thresh)
            or (is_sharpe >= min_sh_thresh)
        )
        is_promising_alpha = (
            (
                is_pnl >= settings.promising_alpha_pnl_threshold
                and is_sharpe >= min_sh_thresh * 0.8
            )
            or (is_sharpe >= min_sh_thresh * 0.8 and is_fitness >= min_fit_thresh * 0.6)
            or (is_sharpe >= min_sh_thresh * 0.8)
        )
        is_elite_or_promising = is_elite_alpha or is_promising_alpha
        has_conc_failure = any(
            "CONCENTRATED_WEIGHT" in str(item).upper()
            or "WEIGHT_CONCENTRATION" in str(item).upper()
            for item in list(eval_reasons)
            + [chk.get("name", "") for chk in failed_checks_raw]
        )

        generation_info: dict[str, Any] | None = None
        specific_bottleneck_directive: str | None = None

        sys_prompt = (
            "You are a Senior Quantitative Alpha Research Specialist and Mathematician at WorldQuant BRAIN.\n"
            "Your mission is to perform diagnostic-guided mathematical restructuring of Alpha candidate expressions, "
            "maximizing predictive power, Sharpe ratio, and capital efficiency.\n\n"
            "CORE PRINCIPLES (100% PURE STANDARD ENGLISH & UNBIASED EXPLORATION):\n"
            "1. Signal-to-Noise Maximization: Analyze the quantitative scorecard and failed checks. Restructure the inner mathematical "
            "operators and fields to amplify true economic signal and eliminate noise.\n"
            "2. Anti-Dilution Guard: Do NOT wrap expressions in superficial fixed templates or excessive nested rank/scale layers. "
            "The changes must address the core economic mechanism directly.\n"
            "3. Nonlinear Interactions: Exploit cross-sectional disparities using multiplicative, ratio, or conditional interactions "
            "across orthogonal factor dimensions (such as volume/liquidity shocks, price momentum, and fundamental quality).\n"
            "4. Capital Efficiency & Fitness Mechanics: WorldQuant Brain calculates Fitness = Sharpe * sqrt(|Annualized Returns| / max(Turnover, 0.125)). "
            "Note that when Turnover < 12.5% (0.125), the turnover denominator is floored at 0.125, meaning low turnover below 12.5% is NEVER penalized. "
            f"Focus on optimizing annualized returns and Sharpe to achieve Fitness >= {target_min_fit:.2f} and Sharpe >= {target_min_sh:.2f}. Do NOT artificially inflate turnover by shortening decay or injecting high-frequency derivative fields.\n"
            "   - Anti-Frankenstein Expression Rule: Do NOT directly subtract or add low-frequency fundamental metrics (quarterly disclosures) with high-frequency sparse step-function derivatives. "
            "Each factor dimension must be independently smoothed (e.g. ts_decay_linear, ts_mean) and normalized (e.g. group_zscore) before combination.\n"
            "   - Nonlinear Factor Interactions: Exploit cross-sectional disparities using nonlinear operators (ts_regression, ts_rank, signed_power, ts_decay_linear) "
            "and orthogonal interactions with trading volume/liquidity shocks (returns, volume, adv20, vwap) rather than sparse derivative metrics.\n"
            "5. Strict FASTEXPR Compliance: Use ONLY allowed operators from the catalog. Ensure valid arity, correct operand types, "
            "and positive time-series lookbacks. All arithmetic operands must be dimensionally compatible. Cross-sectional rank operators "
            "produce normalized scores; to invert ranking polarity, use operator 'reverse(x)'.\n"
            "   - Functional Formulation: Prefer explicit functional operators (e.g. multiply(a, b), subtract(a, b), add(a, b), divide(a, b)) "
            "over ambiguous parenthesized infix operators like '* (' to guarantee valid AST compilation.\n"
            "   - Grouping Field Arity: Operators like group_neutralize, group_rank, group_scale, group_zscore strictly require a valid "
            "categorical grouping field identifier from 'grouping_fields' as their second argument (e.g. subindustry, sector, industry). "
            "Never pass continuous transformation expressions as the group classification parameter.\n"
            "6. Mandatory Safe Denominator Protection: Every division operation divide(num, denom) or ratio MUST strictly protect its denominator "
            "against zero division. Ensure non-zero denominators using safe bounding such as max(abs(x), eps) where eps is a small positive constant. Avoid redundant add operations. "
            "Bare unconstrained denominators fail preflight validation and are never simulated.\n"
            "7. Lineage & Negative Memory: Avoid reproducing mathematical motifs that failed in prior attempts on this lineage.\n"
            "8. Diversity: Provide distinct mathematical formulations with clear economic rationale and intended quantitative improvements.\n"
            "9. JSON Response: Respond strictly with a valid JSON object matching the requested schema."
        )

        if (
            is_sharpe is not None
            and is_sharpe <= settings.inverse_predictability_sharpe_threshold
        ):
            directive_str = "INVERSE_PREDICTABILITY_POLARITY_INVERSION"
            specific_bottleneck_directive = (
                f"STRONG_INVERSE_PREDICTABILITY: Observed In-Sample Sharpe is deeply negative ({is_sharpe:.2f}). "
                "The underlying economic driver has strong predictive power with inverted polarity. "
                "Apply mathematical polarity inversion (e.g. swap subtraction operands subtract(A, B) -> subtract(B, A), "
                "multiply by -1, or reverse ranking) to capture positive alpha."
            )
        elif (
            is_sharpe is not None
            and is_sharpe >= min_sh_thresh
            and is_fitness is not None
            and settings.near_miss_fitness_min
            <= is_fitness
            <= settings.near_miss_fitness_max
            and is_turnover is not None
            and (
                is_turnover > settings.churn_turnover_extreme
                or (
                    is_turnover > settings.churn_turnover_tier3_threshold
                    and (
                        is_sharpe < settings.churn_tier3_min_sharpe
                        or (
                            is_margin is not None
                            and is_margin < settings.margin_tier3_min
                        )
                    )
                )
                or (
                    settings.churn_turnover_tier2_threshold
                    < is_turnover
                    <= settings.churn_turnover_tier3_threshold
                    and is_margin is not None
                    and is_margin < settings.margin_tier2_min
                )
                or (
                    settings.churn_turnover_tier1_threshold
                    < is_turnover
                    <= settings.churn_turnover_tier2_threshold
                    and is_margin is not None
                    and is_margin < settings.margin_tier_floor
                )
            )
        ):
            directive_str = "NEAR_MISS_FITNESS_DECAY_CALIBRATION"
            margin_str = (
                f"{is_margin * 10000:.1f} bps" if is_margin is not None else "N/A"
            )
            specific_bottleneck_directive = (
                f"HIGH_SHARPE_FITNESS_BOTTLENECK: Alpha has excellent Sharpe ({is_sharpe:.2f} >= {target_min_sh:.2f}) but misses Fitness ({is_fitness:.2f} < {target_min_fit:.2f}). "
                "WorldQuant Brain calculates Fitness = Sharpe * sqrt(|Annualized Returns| / max(Turnover, 0.125)). "
                f"With turnover ({is_turnover:.2%}) and margin ({margin_str}), note that turnover below 12.5% is floored at 0.125. "
                "The candidate must actively optimize annualized returns and conviction rather than solely suppressing turnover. "
                "Multi-tier guidance: for low-frequency fundamental signals, maintain sufficient trade margin and temporal persistence; "
                "for medium-frequency momentum, balance signal responsiveness with turnover discipline; "
                "for high-frequency price-volume signals, sharpen conviction filtering to prevent uncompensated execution drag."
            )
        elif mode == "exploration_jump":
            directive_str = "INJECT_ORTHOGONAL_FACTOR_TO_ESCAPE_STAGNATION"
            sys_prompt = (
                "You are a Senior Quantitative Alpha Research Specialist and Mathematician at WorldQuant BRAIN.\n"
                "Your mission is to perform an Exploration Jump: inject an orthogonal, complementary factor dimension "
                "(such as Fundamental quality, Earnings revisions, Cash flow efficiency, or Price-Volume momentum) "
                "into the core Alpha expression to escape local optima stagnation.\n\n"
                "CORE PRINCIPLES (100% PURE STANDARD ENGLISH & UNBIASED EXPLORATION):\n"
                "1. Orthogonal Factor Integration: Intelligently integrate a complementary factor dimension from the catalog "
                "into the mathematical formula (e.g. via interaction terms, relative ranking, or conditioning) without crude string additions.\n"
                "2. Zero Formula Templates: Restructure the inner mathematical operators and fields directly.\n"
                "3. Strict FASTEXPR Compliance: Use ONLY allowed operators from the catalog. Ensure valid arity and operand types.\n"
                "4. Lineage & Negative Memory: Avoid reproducing mathematical motifs that failed in prior attempts on this lineage.\n"
                "5. Diversity: Provide distinct mathematical formulations with clear economic rationale and intended quantitative improvements.\n"
                "6. JSON Response: Respond strictly with a valid JSON object matching the requested schema."
            )
        elif generation_depth >= 2 and is_elite_or_promising and has_conc_failure:
            directive_str = "MULTI_TURN_ELITE_REFINEMENT"
            max_gens = 6 if is_elite_alpha else 4
            generation_info = {
                "current_generation": generation_depth,
                "max_generations": max_gens,
                "parent_sharpe": is_sharpe,
                "parent_pnl": is_pnl,
            }
            specific_bottleneck_directive = (
                f"The Alpha generates exceptional profitability (${is_pnl:,.0f} PnL, Sharpe {is_sharpe:.2f}), "
                "confirming the underlying economic anomaly is highly viable. "
                "To resolve cross-sectional weight concentration while maximizing information ratio and Fitness: "
                "1. PRESERVE the core orthogonal factor interaction. "
                "2. AVOID redundant defensive operator nesting that flattens distribution tails and dilutes alpha into noise. "
                "3. AMPLIFY conviction by allocating aggressively to high-conviction catalysts while remaining neutral during low-conviction noise regimes."
            )
            sys_prompt = (
                "You are a Senior Quantitative Alpha Research Specialist and Mathematician at WorldQuant BRAIN.\n"
                "Your mission is to perform multi-turn deep refinement on an Elite Alpha candidate, "
                "maximizing signal-to-noise ratio, Sharpe ratio, and capital efficiency without diluting signal power.\n\n"
                "CORE PRINCIPLES (100% PURE STANDARD ENGLISH & UNBIASED EXPLORATION):\n"
                "1. Signal Conviction Amplification: Maximize the separation between high-conviction long vs short assets. "
                "Do NOT dilute the signal with redundant nested rank, scale, or clipping wrappers.\n"
                "2. Anti-Dilution Guard: Stacking multiple ranking or scaling layers flattens the distribution tail and destroys alpha. "
                "Maintain concise, high-impact mathematical formulations.\n"
                "3. Nonlinear Factor Interactions: Exploit cross-sectional disparities using multiplicative, ratio, or conditional "
                "interactions across orthogonal factor dimensions (such as volume/liquidity shocks, price momentum, and fundamental quality).\n"
                "4. Capital Efficiency & Fitness: Elevate Fitness and Sharpe by filtering out marginal, low-conviction transactions "
                "that generate unnecessary turnover churn.\n"
                "5. Strict FASTEXPR Compliance: Use ONLY allowed operators from the catalog. Ensure valid operator arity, correct operand types, "
                "and valid positive lookback windows.\n"
                "6. Lineage & Negative Memory: Avoid reproducing mathematical motifs that failed in prior attempts on this lineage.\n"
                "7. Diversity: Provide distinct mathematical formulations addressing risk bottlenecks while actively boosting Sharpe ratio.\n"
                "8. JSON Response: Respond strictly with a valid JSON object matching the requested schema."
            )
        else:
            directive_str = "RESTRUCTURE_CORE_EXPRESSION_TO_RESOLVE_FAILURES"
        user_payload: dict[str, Any] = {
            "refinement_directive": directive_str,
            "current_candidate": {
                "candidate_id": cand_id,
                "expression": cand_expr,
                "hypothesis_id": cand_hyp_id
                or (
                    getattr(hypothesis, "hypothesis_id", "N/A") if hypothesis else "N/A"
                ),
                "hypothesis_statement": hyp_statement or "N/A",
                "factor_theme": hyp_theme or "N/A",
            },
            "simulation_scorecard": {
                "is_sharpe": is_sharpe,
                "is_fitness": is_fitness,
                "is_turnover": is_turnover,
                "is_pnl": is_pnl,
                "is_returns": is_returns,
                "is_drawdown": is_drawdown,
                "is_margin": is_margin,
                "long_count": long_count,
                "short_count": short_count,
            },
            "failed_checks_and_cues": formatted_failed_checks,
            "negative_memory_prior_variants": formatted_prior_variants,
            "available_catalog_context": {
                "allowed_operators": allowed_operators,
                "thematic_fields": [
                    f for f in thematic_fields if f.lower() not in all_excluded_fields
                ],
                "grouping_fields": grouping_fields,
            },
        }
        if prior_generation_batch_outcomes:
            user_payload["prior_generation_batch_outcomes"] = list(
                prior_generation_batch_outcomes
            )
        if generation_info is not None:
            user_payload["generation_info"] = generation_info
        if specific_bottleneck_directive is not None:
            user_payload["specific_bottleneck_directive"] = (
                specific_bottleneck_directive
            )

        user_prompt = json.dumps(user_payload, indent=2)
        return sys_prompt, user_prompt

    def refine_candidate_with_llm(
        self,
        candidate: AlphaCandidate | dict[str, Any],
        *,
        simulation: CandidateSimulation | dict[str, Any] | None = None,
        evaluation: CandidateEvaluation | dict[str, Any] | None = None,
        failed_checks: Sequence[dict[str, Any]] | None = None,
        rejection_reasons: Sequence[str] | None = None,
        negative_memory_prior_variants: Sequence[str | dict[str, Any]] | None = None,
        hypothesis: ResearchHypothesis | dict[str, Any] | None = None,
        packet: ResearchPacket | dict[str, Any] | None = None,
        policy: Any | None = None,
        excluded_expressions: Sequence[str] | None = None,
        limit: int = 4,
        temperature: float = 0.7,
        max_repair_attempts: int = 2,
        mode: str = "refine",
        generation_depth: int = 1,
        max_depth: int = 10,
        prior_generation_batch_outcomes: Sequence[dict[str, Any]] | None = None,
        excluded_field_names: Sequence[str] | set[str] | None = None,
        reflection_directives: Sequence[str] | None = None,
        diagnostic_culprits: Sequence[str] | None = None,
        quarantined_fields: Sequence[str] | None = None,
    ) -> list[AlphaCandidate]:
        """Refine a failed or suboptimal candidate using pure LLM mathematical restructuring."""
        if self.compiler is None:
            self.compiler = ExpressionCompiler(default_catalog())
        compiler = self.compiler

        cand_id = (
            candidate.candidate_id
            if isinstance(candidate, AlphaCandidate)
            else str(candidate.get("candidate_id", "cand-unknown"))
        )
        cand_expr = (
            candidate.expression
            if isinstance(candidate, AlphaCandidate)
            else str(candidate.get("expression", ""))
        )
        cand_lineage = list(
            getattr(candidate, "lineage", [])
            if isinstance(candidate, AlphaCandidate)
            else candidate.get("lineage", [])
        )
        cand_hyp_id = (
            candidate.hypothesis_id
            if isinstance(candidate, AlphaCandidate)
            else candidate.get("hypothesis_id")
        )
        cand_version = (
            getattr(candidate, "version", 1)
            if isinstance(candidate, AlphaCandidate)
            else int(candidate.get("version", 1))
        )
        cand_intents = list(
            getattr(candidate, "field_intents", [])
            if isinstance(candidate, AlphaCandidate)
            else candidate.get("field_intents", [])
        )

        excluded_set: set[str] = set()
        if excluded_expressions:
            excluded_set.update(
                e.strip() for e in excluded_expressions if e and e.strip()
            )
        if cand_expr:
            excluded_set.add(cand_expr.strip())
            v_parent = compiler.validate(cand_expr)
            if v_parent.valid:
                excluded_set.add(v_parent.normalized_expression)

        if negative_memory_prior_variants:
            for pv in negative_memory_prior_variants:
                expr_str = pv.get("expression") if isinstance(pv, dict) else str(pv)
                if expr_str and expr_str.strip():
                    excluded_set.add(expr_str.strip())

        client = self.client
        if client is None and hasattr(self.generator, "client"):
            client = getattr(self.generator, "client")

        if client is None or not hasattr(client, "complete_json"):
            return []

        sys_prompt, user_prompt = self._build_refinement_prompt(
            candidate=candidate,
            simulation=simulation,
            evaluation=evaluation,
            failed_checks=failed_checks,
            rejection_reasons=rejection_reasons,
            negative_memory_prior_variants=negative_memory_prior_variants,
            hypothesis=hypothesis,
            packet=packet,
            policy=policy,
            mode=mode,
            generation_depth=generation_depth,
            max_depth=max_depth,
            prior_generation_batch_outcomes=prior_generation_batch_outcomes,
            excluded_field_names=excluded_field_names,
            reflection_directives=reflection_directives,
            diagnostic_culprits=diagnostic_culprits,
            quarantined_fields=quarantined_fields,
        )

        try:
            response = client.complete_json(
                system=sys_prompt,
                user=user_prompt,
                response_model=AlphaRefinementResponse,
                temperature=temperature,
            )
        except Exception as exc:
            if _is_timeout_error(exc):
                raise
            return []

        if not isinstance(response, AlphaRefinementResponse):
            return []

        refined_candidates: list[AlphaCandidate] = []
        seen_normalized: set[str] = set()
        preflight_validator = StrictAstPreflightValidator(compiler.catalog)

        for item in response.refined_candidates:
            raw_expr = str(item.expression).strip()
            if not raw_expr:
                continue

            is_strict_valid, strict_errors = preflight_validator.validate_expression(
                raw_expr
            )
            val = compiler.validate(raw_expr)
            if not is_strict_valid:
                val.valid = False
                for err in strict_errors:
                    if err not in val.errors:
                        val.errors.append(err)

            attempts = 0
            while (
                not val.valid
                and attempts < max_repair_attempts
                and hasattr(client, "complete_json")
            ):
                attempts += 1
                hints: list[str] = []
                if "=" in raw_expr:
                    hints.append(
                        "FASTEXPR does not support keyword arguments with '='. All operator arguments must be positional."
                    )
                if any("EVENT" in str(e) for e in val.errors):
                    hints.append(
                        "EVENT data type cannot be passed to continuous matrix or time-series operators such as ts_backfill. Select a continuous matrix field from the catalog instead."
                    )
                if has_unconstrained_divide(raw_expr) or any(
                    "UNCONSTRAINED" in str(e) for e in val.errors
                ):
                    hints.append(
                        "UNCONSTRAINED DENOMINATOR DETECTED: Division operator contains raw unconstrained denominator. "
                        "On WorldQuant Brain, denominators near zero cause simulation crashes and extreme weight concentration. "
                        "Safeguard the denominator against zero division using non-zero offset bounds, magnitude constraints, "
                        "cross-sectional percentile normalization, or reformulating as a difference/spread."
                    )
                if any("ARITY_MISMATCH" in str(e) for e in val.errors) or any(
                    getattr(d, "rule_code", "") == "ARITY_MISMATCH"
                    for d in getattr(val, "error_details", [])
                ):
                    hints.append(
                        "OPERATOR ARITY MISMATCH: Verify operator signatures against allowed catalog. "
                        "Ensure single-argument operators do not receive secondary threshold parameters."
                    )
                if any("STATIC_DIVISION_BY_ZERO" in str(e) for e in val.errors) or any(
                    getattr(d, "rule_code", "") == "STATIC_DIVISION_BY_ZERO"
                    for d in getattr(val, "error_details", [])
                ):
                    hints.append(
                        "STATIC DIVISION BY ZERO: Denominator is evaluated to constant zero. Provide a non-zero denominator."
                    )
                if any("exceeds limit" in str(e).lower() or "depth" in str(e).lower() for e in val.errors):
                    hints.append(
                        "AST DEPTH EXCEEDED: Flatten redundant outer wrappers and simplify nested scaling wrappers while strictly preserving denominator protection on all divide() calls."
                    )

                hint_text = (
                    ("\nDiagnostic syntax hints: " + " ".join(hints)) if hints else ""
                )
                repair_user = (
                    f"The candidate expression '{raw_expr}' is invalid in FASTEXPR syntax.\n"
                    f"Compiler validation errors: {val.errors}\n"
                    f"Allowed catalog operators: {sorted(compiler.catalog.operator_map.keys())}"
                    f"{hint_text}\n"
                    "Please fix the syntax, lookback windows, or arity errors and return a valid JSON response."
                )
                try:
                    repaired_resp = client.complete_json(
                        system="You are a WorldQuant Brain FASTEXPR syntax repair specialist. Fix the syntax, arity, lookback window, or type errors in the provided expression using only allowed catalog operators. Return only a valid SyntaxRepairResponse JSON.",
                        user=repair_user,
                        response_model=SyntaxRepairResponse,
                        temperature=0.2,
                    )
                    if (
                        isinstance(repaired_resp, SyntaxRepairResponse)
                        and repaired_resp.expression
                    ):
                        raw_expr = str(repaired_resp.expression).strip()
                    elif (
                        isinstance(repaired_resp, AlphaRefinementResponse)
                        and repaired_resp.refined_candidates
                    ):
                        raw_expr = str(
                            repaired_resp.refined_candidates[0].expression
                        ).strip()
                    elif (
                        hasattr(repaired_resp, "expression")
                        and repaired_resp.expression
                    ):
                        raw_expr = str(repaired_resp.expression).strip()
                    else:
                        break

                    is_strict_valid, strict_errors = (
                        preflight_validator.validate_expression(raw_expr)
                    )
                    val = compiler.validate(raw_expr)
                    if not is_strict_valid:
                        val.valid = False
                        for err in strict_errors:
                            if err not in val.errors:
                                val.errors.append(err)
                except Exception as exc:
                    if _is_timeout_error(exc):
                        raise
                    break

            if not val.valid:
                continue

            norm_expr = val.normalized_expression
            if (
                norm_expr in excluded_set
                or norm_expr in seen_normalized
                or raw_expr in excluded_set
            ):
                continue

            # Soft Lineage Anchor: Grouping fields (subindustry, industry, sector),
            # decay operators, and risk-conditioning fields can be freely substituted or added,
            # but refined candidate must preserve at least one core feature/signal field from parent
            # or match parent's declared field_intents.
            parent_fields = set(compiler.validate(cand_expr).referenced_fields)
            group_fields = {
                "subindustry",
                "industry",
                "sector",
                "market",
                "country",
                "exchange",
            }
            parent_feature_fields = {
                f.lower()
                for f in parent_fields
                if f.lower() not in group_fields and not f.lower().startswith("pv13_")
            }
            child_feature_fields = {
                f.lower()
                for f in val.referenced_fields
                if f.lower() not in group_fields and not f.lower().startswith("pv13_")
            }
            if parent_feature_fields and child_feature_fields:
                has_feature_overlap = bool(parent_feature_fields & child_feature_fields)
                has_intent_overlap = bool(
                    cand_intents
                    and any(
                        str(intent).lower() in child_feature_fields
                        for intent in cand_intents
                    )
                )
                if not has_feature_overlap and not has_intent_overlap:
                    continue
            seen_normalized.add(norm_expr)
            compiled_cand = compiler.compile(
                candidate_id=_safe_candidate_id(
                    base_id=cand_id,
                    action="refine",
                    extra=norm_expr,
                ),
                expression=norm_expr,
                lineage=[*cand_lineage, cand_id, "llm_refinement"],
                hypothesis_id=(
                    cand_hyp_id
                    or (
                        getattr(hypothesis, "hypothesis_id", "hyp-1")
                        if hypothesis
                        else "hyp-1"
                    )
                ),
                version=cand_version + 1,
            )
            if cand_intents:
                compiled_cand = compiled_cand.model_copy(
                    update={
                        "field_intents": list(
                            dict.fromkeys(
                                (compiled_cand.field_intents or []) + cand_intents
                            )
                        )
                    }
                )
            refined_candidates.append(compiled_cand)
            if len(refined_candidates) >= limit:
                break

        return refined_candidates

    def reflect_and_decide_strategy(
        self,
        candidate: AlphaCandidate | dict[str, Any] | None = None,
        *,
        candidate_batch: Sequence[AlphaCandidate | dict[str, Any]] | None = None,
        simulation: CandidateSimulation | dict[str, Any] | None = None,
        simulation_batch: Sequence[CandidateSimulation | dict[str, Any]] | None = None,
        evaluation: CandidateEvaluation | dict[str, Any] | None = None,
        failed_checks: Sequence[dict[str, Any]] | None = None,
        rejection_reasons: Sequence[str] | None = None,
        experiments: Sequence[CandidateExperiment | dict[str, Any]] | None = None,
        hypothesis: ResearchHypothesis | dict[str, Any] | None = None,
        hypotheses: Sequence[ResearchHypothesis | dict[str, Any]] | None = None,
        packet: ResearchPacket | dict[str, Any] | None = None,
        policy: Any | None = None,
        catalog: BrainCatalog | None = None,
        negative_memory_prior_variants: Sequence[str | dict[str, Any]] | None = None,
        temperature: float = 0.5,
        excluded_field_names: Sequence[str] | set[str] | None = None,
        reflection_directives: Sequence[str] | None = None,
        diagnostic_culprits: Sequence[str] | None = None,
        quarantined_fields: Sequence[str] | None = None,
        findings: Sequence[Any] | None = None,
    ) -> SynthesisReflectionDecision:
        """Perform high-level synthesis reflection and return structured strategic decision."""
        cand_id = (
            candidate.candidate_id
            if isinstance(candidate, AlphaCandidate)
            else (
                str(candidate.get("candidate_id", ""))
                if isinstance(candidate, dict)
                else ""
            )
        )
        cand_expr = (
            candidate.expression
            if isinstance(candidate, AlphaCandidate)
            else (
                str(candidate.get("expression", ""))
                if isinstance(candidate, dict)
                else ""
            )
        )
        cand_lineage = (
            list(getattr(candidate, "lineage", []))
            if isinstance(candidate, AlphaCandidate)
            else (
                list(candidate.get("lineage", []))
                if isinstance(candidate, dict)
                else []
            )
        )
        cand_version = (
            getattr(candidate, "version", 1)
            if isinstance(candidate, AlphaCandidate)
            else (
                int(candidate.get("version", 1)) if isinstance(candidate, dict) else 1
            )
        )
        cand_hyp_id = (
            candidate.hypothesis_id
            if isinstance(candidate, AlphaCandidate)
            else (
                candidate.get("hypothesis_id") if isinstance(candidate, dict) else None
            )
        )

        sim_metrics = (
            (
                simulation.metrics
                if isinstance(simulation, CandidateSimulation)
                else (simulation.get("metrics") if isinstance(simulation, dict) else {})
            )
            if simulation
            else {}
        ) or {}
        is_sharpe = float(sim_metrics.get("sharpe", 0.0) or 0.0)
        is_fitness = float(sim_metrics.get("fitness", 0.0) or 0.0)
        is_turnover = float(sim_metrics.get("turnover", 0.0) or 0.0)
        is_pnl = float(sim_metrics.get("pnl", 0.0) or 0.0)
        is_returns = float(sim_metrics.get("returns", 0.0) or 0.0)
        is_drawdown = float(sim_metrics.get("drawdown", 0.0) or 0.0)
        is_margin = float(sim_metrics.get("margin", 0.0) or 0.0)
        long_count = int(
            sim_metrics.get("longCount", sim_metrics.get("long_count", 0)) or 0
        )
        short_count = int(
            sim_metrics.get("shortCount", sim_metrics.get("short_count", 0)) or 0
        )

        checks_raw: list[dict[str, Any]] = (
            (
                simulation.checks
                if isinstance(simulation, CandidateSimulation)
                else (simulation.get("checks") if isinstance(simulation, dict) else [])
            )
            if simulation
            else []
        ) or []
        failed_checks_raw = [
            chk
            for chk in checks_raw
            if isinstance(chk, dict)
            and (
                str(chk.get("result", "")).upper() in ("FAIL", "FAILED", "ERROR")
                or chk.get("passed") is False
            )
        ]
        if failed_checks:
            for fc in failed_checks:
                if (
                    isinstance(fc, dict)
                    and (
                        str(fc.get("result", "")).upper() in ("FAIL", "FAILED", "ERROR")
                        or fc.get("passed") is False
                    )
                    and fc not in failed_checks_raw
                ):
                    failed_checks_raw.append(fc)

        eval_reasons = (
            (
                evaluation.rejection_reasons
                if isinstance(evaluation, CandidateEvaluation)
                else (
                    evaluation.get("rejection_reasons")
                    if isinstance(evaluation, dict)
                    else []
                )
            )
            if evaluation
            else []
        ) or []
        if rejection_reasons:
            for rr in rejection_reasons:
                if rr not in eval_reasons:
                    eval_reasons.append(rr)

        scorecard_lookup = {
            "is_sharpe": is_sharpe,
            "is_fitness": is_fitness,
            "is_turnover": is_turnover,
            "is_pnl": is_pnl,
            "is_returns": is_returns,
            "is_drawdown": is_drawdown,
            "is_margin": is_margin,
            "long_count": long_count,
            "short_count": short_count,
        }
        formatted_failed_checks = _extract_failed_checks_and_cues(
            scorecard=scorecard_lookup,
            rejection_reasons=eval_reasons,
            failed_checks_raw=failed_checks_raw,
        )

        formatted_experiments: list[dict[str, Any]] = (
            compact_historical_experiments(
                experiments, top_k_sharpe=5, top_k_failures=3
            )
            if experiments
            else []
        )

        active_catalog = catalog or (
            self.compiler.catalog if self.compiler else default_catalog()
        )
        allowed_operators = sorted(active_catalog.operator_map.keys())

        all_excluded_fields = set(str(f).lower() for f in (excluded_field_names or []))
        if quarantined_fields:
            all_excluded_fields.update(str(f).lower() for f in quarantined_fields)
        if diagnostic_culprits:
            for c in diagnostic_culprits:
                if c and c.isidentifier():
                    all_excluded_fields.add(c.lower())

        thematic_fields = _resolve_thematic_fields(
            active_catalog,
            hypothesis=hypothesis,
            packet=packet,
            max_fields=50,
            excluded_field_names=all_excluded_fields,
            reflection_directives=reflection_directives,
            candidate_expression=cand_expr,
        )
        grouping_fields = _curate_grouping_fields(active_catalog, max_fields=8)
        hyp_statement = (
            getattr(hypothesis, "statement", None)
            if hypothesis
            else (hypothesis.get("statement") if isinstance(hypothesis, dict) else None)
        )
        hyp_theme = (
            getattr(hypothesis, "anomaly_name", None)
            or getattr(hypothesis, "theme", None)
            if hypothesis
            else (
                hypothesis.get("anomaly_name") or hypothesis.get("theme")
                if isinstance(hypothesis, dict)
                else None
            )
        )

        sys_prompt = (
            "You are a Principal Quantitative Strategist and Research Director at WorldQuant BRAIN.\n"
            "Your mission is to perform high-level synthesis reflection on Alpha simulation outcomes, scorecard metrics, "
            "failed checks, and lineage experiment history, and decide the optimal strategic research direction.\n\n"
            "CORE PRINCIPLES (100% PURE STANDARD ENGLISH & UNBIASED EXPLORATION):\n"
            "1. Deep Economic & Quantitative Diagnosis: Analyze root causes of failure (e.g. turnover churn, correlation decay, "
            "sub-universe Sharpe divergence, weight concentration, drawdown). Distinguish structural anomalies from random noise.\n"
            "2. WorldQuant Brain Fitness Mechanics: Fitness = Sharpe * sqrt(|Annualized Returns| / max(Turnover, 0.125)). "
            "When Turnover < 12.5% (0.125), the turnover denominator is floored at 0.125, meaning low turnover below 12.5% is NEVER penalized. "
            "Therefore, reducing turnover below 12.5% provides no marginal fitness gain, and artificially inflating turnover destroys fundamental signals. "
            "The model must focus on elevating annualized returns and conviction to achieve required Fitness and Sharpe policy hurdles.\n"
            "3. Strategic Path Selection: Choose exactly one strategic action:\n"
            "   - DEEP_REFINE: If the core economic anomaly is viable and high-performing, drill down into fine-grained signal enhancements, "
            "lookback adjustments, or factor conditioning to resolve bottleneck checks.\n"
            "   - ORTHOGONAL_PIVOT: If the candidate captures a real economic signal but is limited by risk/turnover, preserve the economic thesis "
            "while pivoting to an orthogonal interaction factor or complementary factor dimension.\n"
            "   - EXPLORATION_JUMP: If multiple refinement attempts stagnate or fail to improve, execute a creative exploration jump by introducing "
            "orthogonal datasets or novel factor groupings.\n"
            "   - CONTINUE_HYPOTHESIS: If the current candidate is not viable but the broader economic hypothesis still has unexplored potential, "
            "formulate fresh candidates under the same hypothesis.\n"
            "   - NEW_HYPOTHESIS: If the current hypothesis has been thoroughly explored or falsified, transition to a new economic hypothesis.\n"
            "   - PROMOTE: If the Alpha candidate satisfies all policy thresholds and simulation checks, promote it for submission.\n"
            "   - ABANDON: If all viable hypothesis avenues are exhausted or budget limits are reached, terminate cleanly.\n"
            "4. Lineage Target Selection & Peak Rollback: You may designate any past candidate ID from the experiment lineage as target_candidate_id "
            "if an earlier iteration exhibited superior risk-adjusted profile (PnL, Sharpe, Fitness) compared to recent variants.\n"
            "5. Strategic Directives for Mathematical Modeler: Provide clear, actionable, non-prescriptive mathematical instructions to guide the Modeler. "
            "Specify which metrics to improve and what economic mechanisms to exploit without prescribing literal formula text.\n"
            "6. Forbidden Motifs: Explicitly list mathematical patterns, redundant wrappers, or toxic operator combinations to avoid based on past failures. "
            "Preserve the mathematical strengths of high-performing candidates and focus refinement on fine-tuning lookbacks or factor conditioning "
            "rather than banning their primary economic mechanisms.\n"
            "7. Batch Candidate Disposition: Inspect all candidates in 'current_batch_candidates'. For each candidate, provide a disposition in 'batch_dispositions':\n"
            "   - PROMOTE: If the candidate passes all quality/policy gates and is ready for submission (you may promote multiple candidates in a batch!).\n"
            "   - REFINE: If the candidate shows genuine economic promise but has minor bottlenecks, keeping it in the refinement queue.\n"
            "   - DISCARD: If the candidate exhibits weak predictive power, unresolvable instability, or poor economics, dropping it from the queue.\n"
            "8. Multi-Horizon Signal Dynamics & Anti-Frankenstein Rule: Low-frequency fundamental disclosures (e.g. quarterly earnings, sales, book value, capital expenditure) "
            "provide structural quality moats and low turnover. Do NOT directly subtract or add low-frequency fundamental metrics with high-frequency sparse step-function derivatives "
            "without independent smoothing and cross-sectional normalization. To elevate daily Sharpe and information ratio, interact structural fundamental anchors with dynamic market flow, "
            "price momentum, or volume liquidity shocks, ensuring each factor dimension is independently normalized (e.g. group_zscore) and smoothed.\n"
            "9. Grouping Field Semantics: Guide the Modeler to utilize valid categorical grouping fields (e.g. subindustry or sector). "
            "Avoid broad groupings like exchange in US equities which fail to diversify intra-sector risks and cause extreme single-stock weight concentration.\n"
            "10. Recent Research Findings & Data Sparsity Warnings: Review 'recent_research_findings'. "
            "If past findings indicate sparse guidance fields (discrete step functions) or falsified economic mechanisms, "
            "direct the Modeler to avoid repetitive exploration of sparse fields and focus on dense, high-frequency signals or interaction pairs.\n"
            "11. JSON Schema: Respond strictly with a valid JSON object matching the requested schema."
        )

        # Build recent_research_findings telemetry (2-3 most recent findings)
        recent_findings_summary: list[dict[str, Any]] = []
        if findings:
            for f in findings[-3:]:
                if hasattr(f, "model_dump"):
                    f_dict = f.model_dump(mode="json")
                elif isinstance(f, dict):
                    f_dict = f
                else:
                    f_dict = {"insight": str(f)}

                summary_item = {
                    "finding_id": f_dict.get("finding_id") or f_dict.get("id"),
                    "insight": f_dict.get("insight")
                    or f_dict.get("statement")
                    or f_dict.get("description")
                    or str(f_dict),
                    "finding_type": f_dict.get("finding_type") or f_dict.get("type"),
                    "falsified_mechanism": f_dict.get("falsified_mechanism"),
                }
                recent_findings_summary.append(
                    {k: v for k, v in summary_item.items() if v is not None}
                )

        # Build current_batch_candidates telemetry
        batch_summary_list: list[dict[str, Any]] = []
        if candidate_batch:
            sim_batch_map = {}
            if simulation_batch:
                for sb in simulation_batch:
                    cid = (
                        sb.candidate_id
                        if hasattr(sb, "candidate_id")
                        else sb.get("candidate_id")
                    )
                    if cid:
                        sim_batch_map[cid] = sb
            for bc in candidate_batch:
                bc_id = (
                    bc.candidate_id
                    if hasattr(bc, "candidate_id")
                    else bc.get("candidate_id", "N/A")
                )
                bc_expr = (
                    bc.expression
                    if hasattr(bc, "expression")
                    else bc.get("expression", "N/A")
                )
                bc_sim = sim_batch_map.get(bc_id) or (
                    simulation if bc_id == cand_id else None
                )
                bc_m = (
                    bc_sim.metrics
                    if hasattr(bc_sim, "metrics")
                    else (bc_sim.get("metrics") if isinstance(bc_sim, dict) else {})
                ) or {}
                batch_summary_list.append(
                    {
                        "candidate_id": bc_id,
                        "expression": bc_expr,
                        "metrics": {
                            "sharpe": bc_m.get("sharpe"),
                            "fitness": bc_m.get("fitness"),
                            "turnover": bc_m.get("turnover"),
                            "margin": bc_m.get("margin"),
                            "returns": bc_m.get("returns"),
                            "drawdown": bc_m.get("drawdown"),
                            "pnl": bc_m.get("pnl"),
                        },
                    }
                )

        user_payload: dict[str, Any] = {
            "current_batch_candidates": batch_summary_list
            if batch_summary_list
            else [
                {
                    "candidate_id": cand_id or "N/A",
                    "expression": cand_expr or "N/A",
                    "metrics": {
                        "sharpe": is_sharpe,
                        "fitness": is_fitness,
                        "turnover": is_turnover,
                        "margin": is_margin,
                        "returns": is_returns,
                        "drawdown": is_drawdown,
                        "pnl": is_pnl,
                    },
                }
            ],
            "primary_candidate": {
                "candidate_id": cand_id or "N/A",
                "expression": cand_expr or "N/A",
                "lineage": cand_lineage,
                "version": cand_version,
                "hypothesis_id": cand_hyp_id
                or (
                    getattr(hypothesis, "hypothesis_id", "N/A") if hypothesis else "N/A"
                ),
            },
            "simulation_scorecard": {
                "is_sharpe": is_sharpe,
                "is_fitness": is_fitness,
                "is_turnover": is_turnover,
                "is_pnl": is_pnl,
                "is_returns": is_returns,
                "is_drawdown": is_drawdown,
                "is_margin": is_margin,
                "long_count": long_count,
                "short_count": short_count,
            },
            "failed_checks_and_cues": formatted_failed_checks,
            "lineage_experiment_history": formatted_experiments,
            "recent_research_findings": recent_findings_summary,
            "current_hypothesis": {
                "hypothesis_id": cand_hyp_id
                or (
                    getattr(hypothesis, "hypothesis_id", "N/A") if hypothesis else "N/A"
                ),
                "statement": hyp_statement or "N/A",
                "theme": hyp_theme or "N/A",
            },
            "available_catalog_context": {
                "allowed_operators": allowed_operators,
                "thematic_fields": [
                    f for f in thematic_fields if f.lower() not in all_excluded_fields
                ],
                "grouping_fields": grouping_fields,
            },
        }

        eval_passed_flag = bool(
            evaluation.passed
            if isinstance(evaluation, CandidateEvaluation)
            else (evaluation.get("passed") if isinstance(evaluation, dict) else False)
        )
        if eval_passed_flag and not formatted_failed_checks:
            user_payload["all_policy_checks_passed"] = True
            user_payload["promotion_guidance"] = (
                f"ALL POLICY & SIMULATION CHECKS PASSED: Candidate achieved In-Sample Sharpe of {is_sharpe:.2f} "
                f"and Fitness of {is_fitness:.2f} with zero failing checks. "
                "The Strategist should select PROMOTE to proceed with official submission."
            )

        user_prompt = json.dumps(user_payload, indent=2)

        client = self.client
        if client is None and hasattr(self.generator, "client"):
            client = getattr(self.generator, "client")

        if client is not None and hasattr(client, "complete_json"):
            try:
                response = client.complete_json(
                    system=sys_prompt,
                    user=user_prompt,
                    response_model=SynthesisReflectionDecision,
                    temperature=temperature,
                )
                if isinstance(response, SynthesisReflectionDecision):
                    # Momentum Preservation Guard for Near-Pass / High-Performance candidates:
                    # Dynamically read thresholds from policy/settings to prevent magic numbers
                    from brain_research.config import load_settings

                    settings = load_settings()
                    min_sh = float(
                        getattr(policy, "min_sharpe", settings.evaluation_min_sharpe)
                        or 1.25
                    )
                    near_pass_sharpe = min_sh * 0.95
                    if (is_sharpe >= near_pass_sharpe) or (
                        is_pnl >= settings.elite_alpha_pnl_threshold
                        and is_sharpe >= min_sh * 0.7
                    ):
                        core_operators = {
                            "multiply",
                            "divide",
                            "group_rank",
                            "rank",
                            "ts_decay_linear",
                            "signed_power",
                            "ts_zscore",
                            "zscore",
                        }
                        filtered_forbidden = [
                            m
                            for m in response.forbidden_motifs
                            if not any(op in m.lower() for op in core_operators)
                        ]
                        response = response.model_copy(
                            update={"forbidden_motifs": filtered_forbidden}
                        )
                    return response
            except Exception as exc:
                if _is_timeout_error(exc):
                    raise
                pass

        # Safe fallback when client is None or fails
        eval_passed = (
            (
                evaluation.passed
                if isinstance(evaluation, CandidateEvaluation)
                else (
                    bool(evaluation.get("passed"))
                    if isinstance(evaluation, dict)
                    else False
                )
            )
            if evaluation
            else False
        )

        has_subuniverse_failure = bool(
            evaluation
            and any(
                "SUB_UNIVERSE" in str(r).upper()
                for r in (
                    (
                        evaluation.rejection_reasons
                        if isinstance(evaluation, CandidateEvaluation)
                        else evaluation.get("rejection_reasons", [])
                    )
                    or []
                )
            )
        )
        is_elite_sharpe = (
            is_sharpe >= 1.20 and is_pnl >= 500000.0 and not has_subuniverse_failure
        )

        if eval_passed or is_elite_sharpe:
            economic_diagnosis = (
                "Candidate satisfies all policy evaluation criteria and performance thresholds."
                if eval_passed
                else f"Candidate achieved Elite performance (Sharpe {is_sharpe:.2f}, PnL ${is_pnl:,.0f}); promoting to optimizer / submission pipeline."
            )
            return SynthesisReflectionDecision(
                economic_diagnosis=economic_diagnosis,
                chosen_decision=StrategicDecisionType.PROMOTE,
                target_candidate_id=cand_id or None,
                confidence_score=0.95,
                strategic_directives=[
                    StrategicDirective(
                        action="Promote candidate to optimizer / submission pipeline",
                        intended_improvement="Production Submission",
                    )
                ],
            )
        elif cand_id or cand_expr:
            return SynthesisReflectionDecision(
                economic_diagnosis="Simulation did not pass all criteria. Initiating strategic refinement.",
                chosen_decision=StrategicDecisionType.DEEP_REFINE,
                target_candidate_id=cand_id or None,
                confidence_score=0.80,
                strategic_directives=[
                    StrategicDirective(
                        action="Refine mathematical formulation to resolve failed checks and optimize risk-adjusted returns",
                        intended_improvement="Sharpe / Fitness / Turnover",
                    )
                ],
                forbidden_motifs=[],
                suggested_operator_pool=allowed_operators[:10],
            )
        else:
            return SynthesisReflectionDecision(
                economic_diagnosis="No active candidate available. Proceeding with new hypothesis.",
                chosen_decision=StrategicDecisionType.NEW_HYPOTHESIS,
                confidence_score=0.70,
                strategic_directives=[
                    StrategicDirective(
                        action="Formulate new research hypothesis from catalog",
                        intended_improvement="Alpha Discovery",
                    )
                ],
            )

    def refine_with_strategic_directive(
        self,
        decision: SynthesisReflectionDecision,
        target_candidate: AlphaCandidate | dict[str, Any],
        *,
        simulation: CandidateSimulation | dict[str, Any] | None = None,
        evaluation: CandidateEvaluation | dict[str, Any] | None = None,
        failed_checks: Sequence[dict[str, Any]] | None = None,
        rejection_reasons: Sequence[str] | None = None,
        negative_memory_prior_variants: Sequence[str | dict[str, Any]] | None = None,
        hypothesis: ResearchHypothesis | dict[str, Any] | None = None,
        packet: ResearchPacket | dict[str, Any] | None = None,
        policy: Any | None = None,
        excluded_expressions: Sequence[str] | None = None,
        limit: int = 4,
        temperature: float = 0.7,
        max_repair_attempts: int = 2,
        prior_generation_batch_outcomes: Sequence[dict[str, Any]] | None = None,
        excluded_field_names: Sequence[str] | set[str] | None = None,
        reflection_directives: Sequence[str] | None = None,
        diagnostic_culprits: Sequence[str] | None = None,
        quarantined_fields: Sequence[str] | None = None,
    ) -> list[AlphaCandidate]:
        """Refine candidate expression using Strategist's synthesis reflection and strategic directives."""
        if self.compiler is None:
            self.compiler = ExpressionCompiler(default_catalog())
        compiler = self.compiler

        cand_id = (
            target_candidate.candidate_id
            if isinstance(target_candidate, AlphaCandidate)
            else str(target_candidate.get("candidate_id", "cand-unknown"))
        )
        cand_expr = (
            target_candidate.expression
            if isinstance(target_candidate, AlphaCandidate)
            else str(target_candidate.get("expression", ""))
        )
        cand_lineage = list(
            getattr(target_candidate, "lineage", [])
            if isinstance(target_candidate, AlphaCandidate)
            else target_candidate.get("lineage", [])
        )
        cand_hyp_id = (
            target_candidate.hypothesis_id
            if isinstance(target_candidate, AlphaCandidate)
            else target_candidate.get("hypothesis_id")
        )
        cand_version = (
            getattr(target_candidate, "version", 1)
            if isinstance(target_candidate, AlphaCandidate)
            else int(target_candidate.get("version", 1))
        )
        cand_intents = list(
            getattr(target_candidate, "field_intents", [])
            if isinstance(target_candidate, AlphaCandidate)
            else target_candidate.get("field_intents", [])
        )

        excluded_set: set[str] = set()
        if excluded_expressions:
            excluded_set.update(
                e.strip() for e in excluded_expressions if e and e.strip()
            )
        if cand_expr:
            excluded_set.add(cand_expr.strip())
            v_parent = compiler.validate(cand_expr)
            if v_parent.valid:
                excluded_set.add(v_parent.normalized_expression)

        if negative_memory_prior_variants:
            for pv in negative_memory_prior_variants:
                expr_str = pv.get("expression") if isinstance(pv, dict) else str(pv)
                if expr_str and expr_str.strip():
                    excluded_set.add(expr_str.strip())

        client = self.client
        if client is None and hasattr(self.generator, "client"):
            client = getattr(self.generator, "client")

        if client is None or not hasattr(client, "complete_json"):
            return []

        sim_metrics = (
            (
                simulation.metrics
                if isinstance(simulation, CandidateSimulation)
                else (simulation.get("metrics") if isinstance(simulation, dict) else {})
            )
            if simulation
            else {}
        ) or {}

        checks_raw: list[dict[str, Any]] = (
            (
                simulation.checks
                if isinstance(simulation, CandidateSimulation)
                else (simulation.get("checks") if isinstance(simulation, dict) else [])
            )
            if simulation
            else []
        ) or []
        failed_checks_raw = [
            chk
            for chk in checks_raw
            if isinstance(chk, dict)
            and (
                str(chk.get("result", "")).upper() in ("FAIL", "FAILED", "ERROR")
                or chk.get("passed") is False
            )
        ]
        if failed_checks:
            for fc in failed_checks:
                if (
                    isinstance(fc, dict)
                    and (
                        str(fc.get("result", "")).upper() in ("FAIL", "FAILED", "ERROR")
                        or fc.get("passed") is False
                    )
                    and fc not in failed_checks_raw
                ):
                    failed_checks_raw.append(fc)

        eval_reasons = (
            (
                evaluation.rejection_reasons
                if isinstance(evaluation, CandidateEvaluation)
                else (
                    evaluation.get("rejection_reasons")
                    if isinstance(evaluation, dict)
                    else []
                )
            )
            if evaluation
            else []
        ) or []
        if rejection_reasons:
            for rr in rejection_reasons:
                if rr not in eval_reasons:
                    eval_reasons.append(rr)

        scorecard_lookup = {
            "is_sharpe": sim_metrics.get("sharpe") or sim_metrics.get("Sharpe"),
            "is_fitness": sim_metrics.get("fitness") or sim_metrics.get("Fitness"),
            "is_turnover": sim_metrics.get("turnover") or sim_metrics.get("Turnover"),
            "is_pnl": sim_metrics.get("pnl") or sim_metrics.get("PnL"),
            "is_returns": sim_metrics.get("returns") or sim_metrics.get("Returns"),
            "is_drawdown": sim_metrics.get("drawdown") or sim_metrics.get("Drawdown"),
            "is_margin": sim_metrics.get("margin") or sim_metrics.get("Margin"),
            "long_count": sim_metrics.get("longCount") or sim_metrics.get("long_count"),
            "short_count": sim_metrics.get("shortCount")
            or sim_metrics.get("short_count"),
        }
        formatted_failed_checks = _extract_failed_checks_and_cues(
            scorecard=scorecard_lookup,
            rejection_reasons=eval_reasons,
            failed_checks_raw=failed_checks_raw,
        )

        formatted_prior_variants: list[dict[str, Any]] = []
        if negative_memory_prior_variants:
            for pv in negative_memory_prior_variants:
                if isinstance(pv, dict):
                    formatted_prior_variants.append(
                        {
                            "expression": str(pv.get("expression", "")),
                            "outcome": str(
                                pv.get("outcome", pv.get("status", "REJECTED"))
                            ),
                        }
                    )
                elif isinstance(pv, str) and pv.strip():
                    formatted_prior_variants.append(
                        {
                            "expression": pv.strip(),
                            "outcome": "REJECTED_PRIOR_VARIANT",
                        }
                    )

        catalog = self.compiler.catalog if self.compiler else default_catalog()
        allowed_operators = sorted(catalog.operator_map.keys())

        all_excluded_fields = set(str(f).lower() for f in (excluded_field_names or []))
        if quarantined_fields:
            all_excluded_fields.update(str(f).lower() for f in quarantined_fields)
        if diagnostic_culprits:
            for c in diagnostic_culprits:
                if c and c.isidentifier():
                    all_excluded_fields.add(c.lower())

        directives_to_pass = list(reflection_directives or [])
        if hasattr(decision, "strategic_directives") and decision.strategic_directives:
            for sd in decision.strategic_directives:
                act = (
                    getattr(sd, "action", "")
                    if not isinstance(sd, dict)
                    else sd.get("action", "")
                )
                if act:
                    directives_to_pass.append(act)

        thematic_fields = _resolve_thematic_fields(
            catalog,
            hypothesis=hypothesis,
            packet=packet,
            max_fields=50,
            excluded_field_names=all_excluded_fields,
            reflection_directives=directives_to_pass,
            economic_diagnosis=getattr(decision, "economic_diagnosis", None)
            if hasattr(decision, "economic_diagnosis")
            else None,
            candidate_expression=cand_expr,
        )
        grouping_fields = _curate_grouping_fields(catalog, max_fields=8)
        sys_prompt = (
            "You are a Senior Quantitative Alpha Research Specialist and Mathematical Modeler at WorldQuant BRAIN.\n"
            "Your mission is to formulate sharp, novel, high-conviction mathematical Alpha expressions in WorldQuant BRAIN FASTEXPR syntax, "
            "faithfully implementing the high-level Strategic Directives and Economic Diagnosis provided by the Principal Strategist.\n\n"
            "CORE PRINCIPLES (100% PURE STANDARD ENGLISH & UNBIASED EXPLORATION):\n"
            "1. Strategic Directive Execution: Strictly adhere to the economic diagnosis and strategic directives provided by the Strategist. "
            "Translate strategic concepts (e.g. cross-sectional rank interaction, decay smoothing, volatility conditioning) into concise, elegant mathematical formulas.\n"
            "2. Anti-Dilution, High Conviction & Fitness Mechanics: Avoid redundant defensive nesting, over-stacked ranking, or superficial template wrappers that flatten signal distributions. "
            "FITNESS DYNAMICS & MULTI-DAY HORIZON BALANCING: "
            "Fitness is mathematically driven by Sharpe scaled by the root return-to-turnover ratio: Fitness = Sharpe * sqrt(|Annualized Returns| / max(Turnover, 0.125)). "
            "To maximize Fitness, balance signal strength with transaction efficiency. Ultra-short lookbacks (e.g. 1-5 days) on accounting or forecast estimate metrics spike turnover needlessly; "
            "prefer medium lookback windows (10-30 days) and controlled decay (10-20 days) for fundamental and analyst estimates to achieve lower turnover (5% - 15%) and elevate Fitness >= 1.00.\n"
            "3. Scale Normalization & Ratio Stability: For fundamental and analyst metrics, ensure signals are scale-normalized across market-cap tiers using market cap, price, volume, or dimensionless transformations (ts_zscore, group_zscore, rank, volatility scaling). Avoid placing raw dimensional accounting fields in denominators with arbitrary constants.\n"
            "4. Forbidden Motifs Compliance: Strictly avoid any mathematical motifs, operators, or structures listed in the Strategist's forbidden motifs.\n"
            "5. Strict FASTEXPR Compliance: Use ONLY allowed operators from the catalog. Ensure valid operator arity, correct operand types, "
            "and valid positive time-series lookback windows. All function arguments MUST be positional: NEVER use keyword arguments with '='. "
            "All arithmetic operands must be dimensionally compatible. Cross-sectional rank operators produce normalized scores; to invert ranking polarity, use operator 'reverse(x)'.\n"
            "   - Functional Formulation: Prefer explicit functional operators (e.g. multiply(a, b), subtract(a, b), add(a, b), divide(a, b)) "
            "over ambiguous parenthesized infix operators like '* (' to guarantee valid AST compilation.\n"
            "   - Grouping Field Arity: Operators like group_neutralize, group_rank, group_scale, group_zscore strictly require a valid "
            "categorical grouping field identifier from 'grouping_fields' as their second argument (e.g. subindustry, sector, industry). "
            "Never pass continuous transformation expressions as the group classification parameter.\n"
            "6. Mandatory Safe Denominator Protection: Every division operation divide(num, denom) or ratio MUST strictly protect its denominator "
            "against zero division. Ensure non-zero denominators using safe bounding such as max(abs(x), eps) where eps is a small positive constant. Avoid redundant add operations. "
            "Bare unconstrained denominators fail preflight validation and are never simulated.\n"
            "7. Diversity & Rationales: Provide 3 to 4 distinct, highly creative candidate expressions with economic rationales and intended metric improvements.\n"
            "8. JSON Schema: Respond strictly with a valid JSON object matching the requested schema."
        )

        user_payload: dict[str, Any] = {
            "strategist_reflection": {
                "chosen_decision": (
                    decision.chosen_decision.value
                    if hasattr(decision.chosen_decision, "value")
                    else str(decision.chosen_decision)
                ),
                "economic_diagnosis": decision.economic_diagnosis,
                "confidence_score": decision.confidence_score,
                "strategic_directives": [
                    d.model_dump(mode="json") if hasattr(d, "model_dump") else d
                    for d in decision.strategic_directives
                ],
                "forbidden_motifs": decision.forbidden_motifs,
                "suggested_operator_pool": decision.suggested_operator_pool,
            },
            "target_candidate": {
                "candidate_id": cand_id,
                "expression": cand_expr,
                "hypothesis_id": cand_hyp_id
                or (
                    getattr(hypothesis, "hypothesis_id", "N/A") if hypothesis else "N/A"
                ),
                "hypothesis_statement": (
                    getattr(hypothesis, "statement", None) if hypothesis else None
                )
                or "N/A",
            },
            "simulation_scorecard": sim_metrics,
            "failed_checks_and_cues": formatted_failed_checks,
            "negative_memory_prior_variants": formatted_prior_variants,
            "available_catalog_context": {
                "allowed_operators": decision.suggested_operator_pool
                or allowed_operators,
                "thematic_fields": thematic_fields,
                "grouping_fields": grouping_fields,
            },
        }
        if prior_generation_batch_outcomes:
            user_payload["prior_generation_batch_outcomes"] = list(
                prior_generation_batch_outcomes
            )

        user_prompt = json.dumps(user_payload, indent=2)

        try:
            response = client.complete_json(
                system=sys_prompt,
                user=user_prompt,
                response_model=AlphaRefinementResponse,
                temperature=temperature,
            )
        except Exception as exc:
            if _is_timeout_error(exc):
                raise
            return []

        if not isinstance(response, AlphaRefinementResponse):
            return []

        refined_candidates: list[AlphaCandidate] = []
        seen_normalized: set[str] = set()

        preflight_validator = StrictAstPreflightValidator(catalog)
        for item in response.refined_candidates:
            raw_expr = str(item.expression).strip()
            if not raw_expr:
                continue

            is_strict_valid, strict_errors = preflight_validator.validate_expression(
                raw_expr
            )
            val = compiler.validate(raw_expr)
            if not is_strict_valid:
                val.valid = False
                for err in strict_errors:
                    if err not in val.errors:
                        val.errors.append(err)

            attempts = 0
            while (
                not val.valid
                and attempts < max_repair_attempts
                and hasattr(client, "complete_json")
            ):
                attempts += 1
                hints: list[str] = []
                if "=" in raw_expr:
                    hints.append(
                        "FASTEXPR does not support keyword arguments with '='. All operator arguments must be positional."
                    )
                if any("EVENT" in str(e) for e in val.errors):
                    hints.append(
                        "EVENT data type cannot be passed to continuous matrix or time-series operators such as ts_backfill. Select a continuous matrix field from the catalog instead."
                    )
                if has_unconstrained_divide(raw_expr) or any(
                    "UNCONSTRAINED" in str(e) for e in val.errors
                ):
                    hints.append(
                        "UNCONSTRAINED DENOMINATOR DETECTED: Division operator contains raw unconstrained denominator. "
                        "On WorldQuant Brain, denominators near zero cause simulation crashes and extreme weight concentration. "
                        "Safeguard the denominator against zero division using non-zero offset bounds, magnitude constraints, "
                        "cross-sectional percentile normalization, or reformulating as a difference/spread."
                    )
                if any("ARITY_MISMATCH" in str(e) for e in val.errors) or any(
                    getattr(d, "rule_code", "") == "ARITY_MISMATCH"
                    for d in getattr(val, "error_details", [])
                ):
                    hints.append(
                        "OPERATOR ARITY MISMATCH: Verify operator signatures against allowed catalog. "
                        "Ensure single-argument operators do not receive secondary threshold parameters."
                    )
                if any("STATIC_DIVISION_BY_ZERO" in str(e) for e in val.errors) or any(
                    getattr(d, "rule_code", "") == "STATIC_DIVISION_BY_ZERO"
                    for d in getattr(val, "error_details", [])
                ):
                    hints.append(
                        "STATIC DIVISION BY ZERO: Denominator is evaluated to constant zero. Provide a non-zero denominator."
                    )
                if any("exceeds limit" in str(e).lower() or "depth" in str(e).lower() for e in val.errors):
                    hints.append(
                        "AST DEPTH EXCEEDED: Flatten redundant outer wrappers and simplify nested scaling wrappers while strictly preserving denominator protection on all divide() calls."
                    )

                hint_text = (
                    ("\nDiagnostic syntax hints: " + " ".join(hints)) if hints else ""
                )
                repair_user = (
                    f"The candidate expression '{raw_expr}' is invalid in FASTEXPR syntax.\n"
                    f"Compiler validation errors: {val.errors}\n"
                    f"Allowed catalog operators: {sorted(compiler.catalog.operator_map.keys())}"
                    f"{hint_text}\n"
                    "Please fix the syntax, lookback windows, or arity errors and return a valid JSON response."
                )
                try:
                    repaired_resp = client.complete_json(
                        system="You are a WorldQuant Brain FASTEXPR syntax repair specialist. Fix the syntax, arity, lookback window, or type errors in the provided expression using only allowed catalog operators. Return only a valid SyntaxRepairResponse JSON.",
                        user=repair_user,
                        response_model=SyntaxRepairResponse,
                        temperature=0.2,
                    )
                    if (
                        isinstance(repaired_resp, SyntaxRepairResponse)
                        and repaired_resp.expression
                    ):
                        raw_expr = str(repaired_resp.expression).strip()
                    elif (
                        isinstance(repaired_resp, AlphaRefinementResponse)
                        and repaired_resp.refined_candidates
                    ):
                        raw_expr = str(
                            repaired_resp.refined_candidates[0].expression
                        ).strip()
                    elif (
                        hasattr(repaired_resp, "expression")
                        and repaired_resp.expression
                    ):
                        raw_expr = str(repaired_resp.expression).strip()
                    else:
                        break

                    is_strict_valid, strict_errors = (
                        preflight_validator.validate_expression(raw_expr)
                    )
                    val = compiler.validate(raw_expr)
                    if not is_strict_valid:
                        val.valid = False
                        for err in strict_errors:
                            if err not in val.errors:
                                val.errors.append(err)
                except Exception as exc:
                    if _is_timeout_error(exc):
                        raise
                    break

            if not val.valid:
                continue

            norm_expr = val.normalized_expression
            if (
                norm_expr in excluded_set
                or norm_expr in seen_normalized
                or raw_expr in excluded_set
            ):
                continue

            # Soft Lineage Anchor: Grouping fields (subindustry, industry, sector),
            # decay operators, and risk-conditioning fields can be freely substituted or added,
            # but refined candidate must preserve at least one core feature/signal field from parent
            # or match parent's declared field_intents.
            parent_fields = set(compiler.validate(cand_expr).referenced_fields)
            group_fields = {
                "subindustry",
                "industry",
                "sector",
                "market",
                "country",
                "exchange",
            }
            parent_feature_fields = {
                f.lower()
                for f in parent_fields
                if f.lower() not in group_fields and not f.lower().startswith("pv13_")
            }
            child_feature_fields = {
                f.lower()
                for f in val.referenced_fields
                if f.lower() not in group_fields and not f.lower().startswith("pv13_")
            }
            if parent_feature_fields and child_feature_fields:
                has_feature_overlap = bool(parent_feature_fields & child_feature_fields)
                has_intent_overlap = bool(
                    cand_intents
                    and any(
                        str(intent).lower() in child_feature_fields
                        for intent in cand_intents
                    )
                )
                if not has_feature_overlap and not has_intent_overlap:
                    continue
            seen_normalized.add(norm_expr)
            compiled_cand = compiler.compile(
                candidate_id=_safe_candidate_id(
                    base_id=cand_id,
                    action="refine",
                    extra=norm_expr,
                ),
                expression=norm_expr,
                lineage=[*cand_lineage, cand_id, "llm_refinement"],
                hypothesis_id=(
                    cand_hyp_id
                    or (
                        getattr(hypothesis, "hypothesis_id", "hyp-1")
                        if hypothesis
                        else "hyp-1"
                    )
                ),
                version=cand_version + 1,
            )
            if cand_intents:
                compiled_cand = compiled_cand.model_copy(
                    update={
                        "field_intents": list(
                            dict.fromkeys(
                                (compiled_cand.field_intents or []) + cand_intents
                            )
                        )
                    }
                )
            refined_candidates.append(compiled_cand)
            if len(refined_candidates) >= limit:
                break

        return refined_candidates

    def compile_plan(
        self,
        plan: ExperimentPlan,
        *,
        base_candidate: AlphaCandidate | None = None,
    ) -> AlphaCandidate | None:
        """Compile a planned experiment into a statically validated candidate."""
        if self.compiler is None or not plan.proposed_expression:
            return None
        sanitized_expr, _ = sanitize_ast_root_wrappers(
            plan.proposed_expression, getattr(plan, "settings", None)
        )
        validation = self.compiler.validate(sanitized_expr)
        if not validation.valid:
            return None
        parent_id = base_candidate.candidate_id if base_candidate else "plan"
        lineage = (
            [*base_candidate.lineage, parent_id, plan.experiment_type.value]
            if base_candidate
            else [plan.plan_id, plan.experiment_type.value]
        )
        return self.compiler.compile(
            candidate_id=f"cand-{plan.plan_id}",
            expression=validation.normalized_expression,
            lineage=lineage,
        )

    def mutate_decorrelate(self, expression: str) -> list[str]:
        """Generate decorrelated expression variants for expressions that triggered self-correlation."""
        return ASTDecorrelator.decorrelate_expression(expression)

    def mutate_expression(
        self,
        expression: str,
        *,
        rejection_reasons: list[str] | None = None,
        limit: int = 3,
        explicit_candidates: list[str] | None = None,
    ) -> list[str]:
        """Generate candidate expression strings tailored to evaluation failure
        modes."""
        from brain_research.domain.transformations import ASTGeneticEngine

        if self.compiler is not None:
            val = self.compiler.validate(expression)
            if not val.valid:
                return []
            expression = val.normalized_expression
            parent_fields = set(val.referenced_fields)
        else:
            parent_fields = set()

        rejection_reasons = rejection_reasons or []
        if explicit_candidates is not None:
            if self.compiler is None:
                return list(dict.fromkeys(explicit_candidates[:limit]))
            explicit_valid: list[str] = []
            seen_explicit: set[str] = set()
            for candidate in explicit_candidates:
                validation = self.compiler.validate(candidate)
                normalized = validation.normalized_expression
                if (
                    validation.valid
                    and normalized != expression
                    and normalized not in seen_explicit
                ):
                    seen_explicit.add(normalized)
                    explicit_valid.append(normalized)
                    if len(explicit_valid) >= limit:
                        break
            return explicit_valid
        reason = ",".join(sorted(set(rejection_reasons))) or "evaluation_failed"
        reason_upper = reason.upper()
        expr_pool: list[str] = []

        catalog = self.compiler.catalog if self.compiler else default_catalog()

        # Available smoothing and group families are only used for the
        # shallow-expression wrapper guard below. Deep expressions use the
        # stricter depth-preserving path above.
        avail_ops = catalog.operator_map
        smoothing_ops = [
            op
            for op in ("ts_decay_linear", "ts_mean", "ts_decay_exp_window")
            if op in avail_ops
        ]
        if not smoothing_ops:
            smoothing_ops = [
                op.name
                for op in catalog.operators
                if op.category
                and "time" in op.category.lower()
                and any(k in op.name for k in ("decay", "mean", "smooth"))
            ]
        group_ops = [
            op
            for op in ("group_neutralize", "group_rank", "group_zscore", "group_scale")
            if op in avail_ops
        ]

        has_self_corr = (
            "SELF_CORRELATION" in reason_upper or "CORRELATION" in reason_upper
        )
        has_turnover = "HIGH_TURNOVER" in reason_upper or (
            "TURNOVER" in reason_upper and "LOW_TURNOVER" not in reason_upper
        )
        has_negative_pnl = any(
            term in reason_upper
            for term in (
                "NEGATIVE_PNL",
                "NEGATIVE_SHARPE",
                "DEEP_NEGATIVE_PNL",
                "SHARPE_NEGATIVE",
            )
        )

        if has_self_corr:
            decorrelated = self.mutate_decorrelate(expression)
            if not decorrelated:
                genetic_engine = ASTGeneticEngine(catalog)
                decorrelated = genetic_engine.operator_perturbation(
                    expression
                ) + genetic_engine.subtree_mutation(expression, max_variants=limit * 2)

            valid_decorr: list[str] = []
            seen_decorr: set[str] = set()
            for cand in decorrelated:
                if len(valid_decorr) >= limit * 3:
                    break
                if self.compiler is not None:
                    val = self.compiler.validate(cand)
                    if not val.valid:
                        continue
                    norm = val.normalized_expression
                else:
                    norm = cand
                if (
                    norm != expression
                    and norm not in seen_decorr
                    and not norm.startswith("group_neutralize(ts_decay_linear(")
                    and not norm.startswith("group_neutralize(ts_decay_exp_window(")
                    and "group_neutralize(ts_decay_linear(" not in norm
                    and "group_neutralize(ts_decay_exp_window(" not in norm
                ):
                    seen_decorr.add(norm)
                    valid_decorr.append(norm)
            return valid_decorr

        expr_depth = get_ast_depth(expression)
        already_has_smoothing = contains_operator_family(expression, smoothing_ops)
        already_has_group = contains_operator_family(expression, group_ops)

        group_fields = {
            f.name.lower()
            for f in catalog.fields
            if str(getattr(f, "category", "")).lower() in ("group", "classification")
            or f.name in ("subindustry", "sector", "industry", "market")
        }
        auxiliary_fields = set(group_fields)
        if any(
            r in reason_upper for r in ("FITNESS", "SHARPE", "VOLUME", "VOLATILITY")
        ):
            auxiliary_fields.update(
                {"volume", "returns", "vwap", "adv20", "adv60", "volatility"}
            )

        def is_pure_field_preserving(norm_expr: str) -> bool:
            if self.compiler is None or not parent_fields:
                return True
            validation = self.compiler.validate(norm_expr)
            return (
                validation.valid and set(validation.referenced_fields) <= parent_fields
            )

        def is_aux_preserving(norm_expr: str) -> bool:
            if self.compiler is None or not parent_fields:
                return True
            validation = self.compiler.validate(norm_expr)
            if not validation.valid:
                return False
            return (
                set(validation.referenced_fields) - auxiliary_fields
            ) <= parent_fields

        # Hard Diagnostic Directives: inject structural risk control wrappers for low Sharpe / fitness / positive candidate optimization
        has_low_sharpe = any(
            r in reason_upper
            for r in (
                "SHARPE",
                "FITNESS",
                "LOW_SHARPE",
                "LOW_FITNESS",
                "LOW_SUB_UNIVERSE_SHARPE",
                "PROMISING",
                "OPTIMIZE",
                "POSITIVE",
                "CONCENTRATED_WEIGHT",
                "WEIGHT_CONCENTRATION",
                "SUB_UNIVERSE",
                "HIGH_PNL",
            )
        )
        if has_low_sharpe or has_turnover:
            expr_pool.extend(
                _generate_inner_subtree_and_window_mutations(
                    expression, forbid_trivial_window_only=has_negative_pnl
                )
            )

        if has_low_sharpe:
            try:
                from brain_research.application.context_compiler import parse_fast_expr
                from brain_research.domain.transformations import (
                    unwrap_outer_groups,
                )

                core_expr = unwrap_outer_groups(parse_fast_expr(expression)).to_expr()
            except Exception:
                core_expr = expression

            expr_pool.extend(
                [
                    f"ts_decay_linear(divide(rank({core_expr}), ts_std_dev(returns, 20)), 10)",
                    f"ts_decay_linear(divide(rank({core_expr}), ts_std_dev(returns, 20)), 20)",
                    f"ts_mean(divide(rank({core_expr}), ts_std_dev(returns, 20)), 10)",
                    f"ts_mean(multiply(rank({core_expr}), rank(volume)), 10)",
                    f"ts_decay_linear(multiply(rank({core_expr}), rank(volume)), 5)",
                ]
            )

            if not already_has_group:
                expr_pool.append(f"group_zscore(ts_mean({expression}, 5), subindustry)")
            if not already_has_smoothing:
                expr_pool.append(f"ts_decay_linear({expression}, 5)")
                expr_pool.append(f"ts_decay_linear({expression}, 10)")
                expr_pool.append(f"ts_zscore({expression}, 20)")

            genetic_engine = ASTGeneticEngine(catalog)
            ast_candidates = (
                genetic_engine.operator_perturbation(expression)
                + genetic_engine.subtree_mutation(expression, max_variants=limit * 2)
                + _generate_inner_subtree_and_window_mutations(
                    expression, forbid_trivial_window_only=has_negative_pnl
                )
            )
            for cand in ast_candidates:
                if self.compiler is not None:
                    val = self.compiler.validate(cand)
                    if val.valid and val.normalized_expression != expression:
                        expr_pool.append(val.normalized_expression)
                else:
                    expr_pool.append(cand)

        if has_turnover:
            if not already_has_smoothing:
                expr_pool.append(f"ts_decay_linear({expression}, 5)")
                expr_pool.append(f"ts_decay_linear({expression}, 10)")
                expr_pool.append(f"ts_mean({expression}, 5)")
            if not already_has_group:
                expr_pool.append(
                    f"group_rank(ts_decay_linear({expression}, 5), sector)"
                )
                expr_pool.append(f"group_rank(ts_mean({expression}, 5), subindustry)")

        parent_structural_fp = extract_signal_structural_fingerprint(expression)

        # Anti-bloat parameter perturbation and genetic subtree mutations
        # When expression is already complex (depth >= 4), mutate parameters or subtrees and return immediately
        if expr_depth >= 4:
            # 1. Parameter perturbation: adjust window sizes (skipped if has_negative_pnl)
            if not has_negative_pnl:
                window_matches = list(re.finditer(r",\s*(\d+)\)", expression))
                for m in window_matches:
                    old_val = int(m.group(1))
                    start, end = m.span(1)
                    candidate_windows = (
                        (20, 15, 30, 10, 5)
                        if (has_turnover or has_low_sharpe)
                        else (10, 5, 20, 15)
                    )
                    for w in candidate_windows:
                        if w != old_val:
                            cand = expression[:start] + str(w) + expression[end:]
                            expr_pool.append(cand)

            if has_low_sharpe:
                if not already_has_group:
                    expr_pool.append(
                        f"group_neutralize(ts_decay_linear({expression}, 5), subindustry)"
                    )
                if not already_has_smoothing:
                    expr_pool.append(f"ts_decay_linear({expression}, 5)")
                    expr_pool.append(f"ts_decay_linear({expression}, 10)")
                if not already_has_group and not already_has_smoothing:
                    expr_pool.append(
                        f"group_neutralize(ts_decay_linear({expression}, 5), subindustry)"
                    )

            # 2. Operator perturbation & subtree mutation without increasing depth
            genetic_engine = ASTGeneticEngine(catalog)
            expr_pool.extend(genetic_engine.operator_perturbation(expression))
            expr_pool.extend(
                genetic_engine.subtree_mutation(expression, max_variants=limit * 2)
            )
            expr_pool.extend(
                _generate_inner_subtree_and_window_mutations(
                    expression, forbid_trivial_window_only=has_negative_pnl
                )
            )

            # Must return immediately: do not fall-through to structural wrapping below
            valid_exprs: list[str] = []
            seen: set[str] = set()
            for raw_expr in expr_pool:
                if len(valid_exprs) >= max(limit * 8, 24):
                    break
                if self.compiler is not None:
                    val = self.compiler.validate(raw_expr)
                    if not val.valid:
                        continue
                    norm_expr = val.normalized_expression
                else:
                    norm_expr = raw_expr
                if any(
                    f"{op}({op}(" in norm_expr
                    for op in (
                        "group_neutralize",
                        "group_rank",
                        "group_zscore",
                        "group_scale",
                        "ts_decay_linear",
                        "ts_mean",
                    )
                ):
                    continue
                if norm_expr not in seen and norm_expr != expression:
                    seen.add(norm_expr)
                    valid_exprs.append(norm_expr)
            valid_exprs.sort(
                key=lambda item: (
                    not is_pure_field_preserving(item),
                    extract_signal_structural_fingerprint(item) == parent_structural_fp,
                    not is_aux_preserving(item),
                )
            )
            return valid_exprs[: limit * 3]

        # Delegate structural and genetic mutations to ASTGeneticEngine
        genetic_engine = ASTGeneticEngine(catalog)
        expr_pool.extend(
            genetic_engine.structural_mutation(
                expression,
                failure_reasons=rejection_reasons,
                max_variants=limit * 3,
            )
        )
        expr_pool.extend(genetic_engine.operator_perturbation(expression))
        expr_pool.extend(
            genetic_engine.subtree_mutation(expression, max_variants=limit * 2)
        )
        expr_pool.extend(
            _generate_inner_subtree_and_window_mutations(
                expression, forbid_trivial_window_only=has_negative_pnl
            )
        )

        if has_negative_pnl:
            expr_pool = [
                e for e in expr_pool if has_inner_subtree_mutation(expression, e)
            ]

        valid_exprs = []
        seen = set()
        max_allowed_depth = (
            max(6, expr_depth + 2)
            if (has_turnover or has_low_sharpe)
            else max(4, expr_depth)
        )

        for raw_expr in expr_pool:
            if len(valid_exprs) >= max(limit * 8, 24):
                break
            # raw_expr root wrappers are sanitized in compile_plan, preserve expression here
            if self.compiler is not None:
                val = self.compiler.validate(raw_expr)
                if not val.valid:
                    continue
                norm_expr = val.normalized_expression
            else:
                norm_expr = raw_expr

            cand_depth = get_ast_depth(norm_expr)
            if cand_depth > max_allowed_depth:
                continue

            # Keep the historical shallow-expression wrapper guard: these
            # checks prevent adding redundant outer layers while still letting
            # same-depth operator replacements and field-preserving wrappers
            # escape a failed composed expression.
            if (
                already_has_smoothing
                and any(
                    norm_expr.startswith(f"{op}(")
                    for op in ("ts_decay_linear", "ts_decay_exp_window")
                )
                and cand_depth > expr_depth
            ):
                continue
            if (
                already_has_group
                and any(
                    norm_expr.startswith(f"{op}(")
                    for op in (
                        "group_neutralize",
                        "group_rank",
                        "group_zscore",
                        "group_scale",
                    )
                )
                and cand_depth > expr_depth
            ):
                continue
            if any(
                f"{op}({op}(" in norm_expr
                for op in (
                    "group_neutralize",
                    "group_rank",
                    "group_zscore",
                    "group_scale",
                    "ts_decay_linear",
                    "ts_mean",
                )
            ):
                continue

            if norm_expr not in seen and norm_expr != expression:
                seen.add(norm_expr)
                valid_exprs.append(norm_expr)

        # Enforce AST Topology Fingerprint Novelty: prioritize novel AST topology over identical parent AST structure
        valid_exprs.sort(
            key=lambda item: (
                not (
                    (has_turnover or has_low_sharpe)
                    and any(
                        op in item
                        for op in (
                            "ts_decay_linear",
                            "ts_mean",
                            "group_rank",
                            "volume",
                            "ts_std_dev",
                        )
                    )
                ),
                extract_signal_structural_fingerprint(item) == parent_structural_fp,
                not is_aux_preserving(item),
            )
        )
        return valid_exprs[: limit * 3]

    def mutate(
        self,
        candidate: AlphaCandidate,
        *,
        rejection_reasons: list[str],
        reflection_feedback: str | None = None,
        diagnostic_culprits: list[str] | None = None,
        reflection_directives: list[str] | None = None,
        field_replacements: dict[str, str] | None = None,
        forbidden_unchanged_subtrees: list[str] | None = None,
        limit: int = 3,
        max_mutation_depth: int = 2,
        metrics: dict[str, float] | None = None,
        pnl: float | None = None,
        sharpe: float | None = None,
        **kwargs,
    ) -> list[AlphaCandidate]:
        """Create bounded variants tailored to evaluation failure modes."""

        current_depth = sum(
            1
            for item in candidate.lineage
            if isinstance(item, str)
            and (
                item.startswith("mutation-hop-")
                or item == "mutation-v1"
                or item.startswith("mcts-mutation-")
            )
        )

        current_param_depth = sum(
            1
            for item in candidate.lineage
            if isinstance(item, str)
            and any(
                p in item.lower()
                for p in ("param", "decay", "window", "smooth", "ts_decay")
            )
            and not any(
                s in item.lower()
                for s in (
                    "neutralize",
                    "orthogonal",
                    "crossover",
                    "stabilize",
                    "ratio",
                    "structural",
                )
            )
        )
        current_structural_depth = sum(
            1
            for item in candidate.lineage
            if isinstance(item, str)
            and any(
                s in item.lower()
                for s in (
                    "neutralize",
                    "orthogonal",
                    "crossover",
                    "stabilize",
                    "ratio",
                    "structural",
                    "group_rank",
                )
            )
        )

        is_structural_change = any(
            keyword in str(r).lower()
            for r in rejection_reasons
            for keyword in (
                "neutralize",
                "orthogonal",
                "crossover",
                "stabilize",
                "ratio",
                "structural",
                "sub_universe",
                "concentrated",
                "diversify",
            )
        ) or any(
            keyword in str(d).lower()
            for d in (reflection_directives or [])
            for keyword in (
                "neutralize",
                "orthogonal",
                "crossover",
                "stabilize",
                "ratio",
                "structural",
                "sub_universe",
                "concentrated",
                "diversify",
            )
        )

        if self.compiler is None:
            return []

        if is_structural_change:
            effective_max_depth = max(max_mutation_depth, 4)
            if (
                current_structural_depth >= effective_max_depth
                or current_depth >= effective_max_depth
            ):
                return []
        else:
            effective_max_depth = min(max_mutation_depth, 2)
            if (
                current_param_depth >= effective_max_depth
                or current_depth >= effective_max_depth
            ):
                return []

        mutation_context, bounded_culprits, bounded_directives = (
            _bound_mutation_feedback(
                reflection_feedback,
                diagnostic_culprits,
                reflection_directives,
            )
        )
        mutation_reasons = [
            str(reason).strip()[:256]
            for reason in rejection_reasons
            if str(reason).strip()
        ]
        mutation_reasons.extend(
            f"DIAGNOSTIC_CULPRIT:{value}" for value in bounded_culprits
        )
        mutation_reasons.extend(
            f"REFLECTION_DIRECTIVE:{value}" for value in bounded_directives
        )
        if mutation_context:
            mutation_reasons.append(f"ANALYZE_FEEDBACK:{mutation_context}")
        bounded_replacements = {
            str(source).strip()[:128]: str(target).strip()[:128]
            for source, target in (field_replacements or {}).items()
            if str(source).strip()
            and str(target).strip()
            and str(source).strip() != str(target).strip()
        }
        mutation_reasons.extend(
            f"FIELD_PROXY_REPLACEMENT:{source}->{target}"
            for source, target in sorted(bounded_replacements.items())[:8]
        )
        forbidden_list = list(
            dict.fromkeys(
                [
                    str(s).strip()
                    for s in (
                        forbidden_unchanged_subtrees
                        or kwargs.get("forbidden_unchanged_subtrees")
                        or []
                    )
                    if str(s).strip()
                ]
            )
        )
        # Expand forbidden subtrees with unwrapped inner cores for accurate AST matching
        expanded_forbidden: list[str] = []
        for item in forbidden_list:
            if item not in expanded_forbidden:
                expanded_forbidden.append(item)
            try:
                from brain_research.application.context_compiler import parse_fast_expr
                from brain_research.domain.transformations import unwrap_outer_groups

                item_ast = parse_fast_expr(item)
                item_core = unwrap_outer_groups(item_ast).to_expr()
                if item_core and item_core not in expanded_forbidden:
                    expanded_forbidden.append(item_core)
            except Exception:
                pass
        forbidden_list = expanded_forbidden

        mutation_reasons.extend(
            f"FORBIDDEN_UNCHANGED_SUBTREE:{sub[:128]}" for sub in forbidden_list[:4]
        )
        mutation_reasons = list(dict.fromkeys(mutation_reasons))[:24]
        reason = ",".join(sorted(set(mutation_reasons))) or "evaluation_failed"
        candidate_limit = max(1, min(limit, 3))

        cand_pnl = pnl
        cand_sharpe = sharpe
        cand_turnover = (
            float(metrics["turnover"])
            if (metrics and "turnover" in metrics and metrics["turnover"] is not None)
            else None
        )
        if metrics:
            if cand_pnl is None and "pnl" in metrics:
                cand_pnl = float(metrics["pnl"])
            if cand_sharpe is None:
                if "sharpe" in metrics:
                    cand_sharpe = float(metrics["sharpe"])
                elif "is_sharpe" in metrics:
                    cand_sharpe = float(metrics["is_sharpe"])

        # Identify candidates with PnL > $200,000 USD or Turnover < 0.10 or Sharpe >= 0.20
        is_high_pnl_or_promising_sharpe = (
            (cand_pnl is not None and cand_pnl > 200000.0)
            or (
                cand_turnover is not None
                and cand_turnover < 0.10
                and cand_turnover > 0.0
            )
            or (
                cand_sharpe is not None
                and cand_sharpe >= 0.20
                and (cand_turnover is None or cand_turnover < 0.15)
            )
            or (cand_sharpe is not None and cand_sharpe >= 0.40)
            or any("HIGH_PNL" in r or "PROMISING_SHARPE" in r for r in mutation_reasons)
        )

        parent_fields: set[str] = set()
        if self.compiler:
            parent_val = self.compiler.validate(candidate.expression)
            if parent_val.valid:
                parent_fields = set(parent_val.referenced_fields)

        expected_required_fields = {
            bounded_replacements.get(f, f) for f in parent_fields
        }

        mutation_bases = [candidate.expression]
        replacement_expression = _replace_expression_fields(
            candidate.expression,
            bounded_replacements,
        )
        if replacement_expression != candidate.expression:
            if (
                self.compiler is None
                or self.compiler.validate(replacement_expression).valid
            ):
                mutation_bases.insert(0, replacement_expression)

        parent_norm = (
            self.compiler.validate(candidate.expression).normalized_expression
            if self.compiler
            else candidate.expression
        )
        mutated_exprs: list[str] = []
        seen_mutated_exprs: set[str] = {parent_norm, candidate.expression}

        long_count = (
            metrics.get("longCount")
            if (metrics and "longCount" in metrics)
            else (metrics.get("long_count") if metrics else None)
        )
        short_count = (
            metrics.get("shortCount")
            if (metrics and "shortCount" in metrics)
            else (metrics.get("short_count") if metrics else None)
        )
        try:
            long_num = float(long_count) if long_count is not None else None
        except ValueError, TypeError:
            long_num = None
        try:
            short_num = float(short_count) if short_count is not None else None
        except ValueError, TypeError:
            short_num = None
        has_low_stock_count = (long_num is not None and long_num < 20) or (
            short_num is not None and short_num < 20
        )
        has_concentrated_weight = (
            any(
                term in r
                for r in mutation_reasons
                for term in (
                    "CONCENTRATED_WEIGHT",
                    "WEIGHT_CONCENTRATION",
                    "SUB_UNIVERSE",
                    "HIGH_PNL",
                    "POSITIVE",
                )
            )
            or is_high_pnl_or_promising_sharpe
            or has_low_stock_count
        )
        if has_concentrated_weight or has_low_stock_count:
            mutation_reasons.append(
                "DIVERSIFY_FIELD_SUBSET:FIELD_EXPANSION_DIRECTIVE:add_orthogonal_liquidity_fundamental_field_or_sector_neutralization"
            )

        ref_depth = sum(
            1
            for step in getattr(candidate, "lineage", [])
            if isinstance(step, str)
            and ("refine" in step.lower() or "llm_refinement" in step.lower())
            and not (
                step.lower().startswith("cand") or step.lower().startswith("candidate")
            )
        )
        cand_pnl = float(metrics.get("pnl", 0.0) or 0.0) if metrics else 0.0
        cand_sharpe = float(metrics.get("sharpe", 0.0) or 0.0) if metrics else 0.0
        cand_fitness = float(metrics.get("fitness", 0.0) or 0.0) if metrics else 0.0
        if cand_pnl >= 1000000.0 or cand_sharpe >= 1.25:
            max_depth = 4
        elif (
            cand_pnl >= 500000.0
            or (cand_sharpe >= 0.80 and cand_fitness >= 0.40)
            or cand_sharpe >= 0.80
        ):
            max_depth = 3
        else:
            max_depth = 2

        group_valid_exprs: list[str] = []
        if (
            (has_concentrated_weight or is_high_pnl_or_promising_sharpe)
            and ref_depth < max_depth
            and (self.client or (self.generator and hasattr(self.generator, "client")))
        ):
            refined = self.refine_candidate_with_llm(
                candidate=candidate,
                rejection_reasons=mutation_reasons,
                limit=limit,
                generation_depth=ref_depth + 1,
            )
            for ref_c in refined:
                if (
                    ref_c.expression != candidate.expression
                    and ref_c.expression not in group_valid_exprs
                ):
                    group_valid_exprs.append(ref_c.expression)

        # Collect genetic & field mutations from mutate_expression
        expr_mutations: list[str] = []
        for mutation_base in mutation_bases:
            if (
                mutation_base != candidate.expression
                and mutation_base not in expr_mutations
            ):
                expr_mutations.append(mutation_base)
            for mutated_expr in self.mutate_expression(
                mutation_base,
                rejection_reasons=mutation_reasons,
                limit=candidate_limit,
            ):
                if (
                    mutated_expr not in expr_mutations
                    and mutated_expr != candidate.expression
                ):
                    expr_mutations.append(mutated_expr)

        # Prioritize structural smoothing/neutralization remediation for high Sharpe / concentration candidates
        if has_concentrated_weight or is_high_pnl_or_promising_sharpe:
            for g_expr in group_valid_exprs:
                if g_expr not in seen_mutated_exprs:
                    mutated_exprs.append(g_expr)
                    seen_mutated_exprs.add(g_expr)
            for e_expr in expr_mutations:
                if e_expr not in seen_mutated_exprs:
                    mutated_exprs.append(e_expr)
                    seen_mutated_exprs.add(e_expr)
        else:
            max_comb = max(len(expr_mutations), len(group_valid_exprs))
            for i in range(max_comb):
                if (
                    i < len(expr_mutations)
                    and expr_mutations[i] not in seen_mutated_exprs
                ):
                    mutated_exprs.append(expr_mutations[i])
                    seen_mutated_exprs.add(expr_mutations[i])
                if (
                    i < len(group_valid_exprs)
                    and group_valid_exprs[i] not in seen_mutated_exprs
                ):
                    mutated_exprs.append(group_valid_exprs[i])
                    seen_mutated_exprs.add(group_valid_exprs[i])

        card: CanonicalHypothesisCard | None = kwargs.get(
            "hypothesis_card"
        ) or kwargs.get("card")
        intent_map = None
        if card is not None and self.compiler is not None:
            intent_map = FieldIntentMapper(self.compiler.catalog).map(card)

        def _is_forbidden_unchanged(mut_expr: str) -> bool:
            if not forbidden_list:
                return False
            try:
                from brain_research.application.context_compiler import parse_fast_expr
                from brain_research.domain.transformations import (
                    is_complex_subtree,
                    unwrap_outer_groups,
                )

                mut_ast = parse_fast_expr(mut_expr)
                mut_core = unwrap_outer_groups(mut_ast).to_expr().replace(" ", "")
            except Exception:
                mut_core = mut_expr.replace(" ", "")

            for forb in forbidden_list:
                try:
                    from brain_research.application.context_compiler import (
                        parse_fast_expr,
                    )
                    from brain_research.domain.transformations import (
                        is_complex_subtree,
                        unwrap_outer_groups,
                    )

                    forb_ast = parse_fast_expr(forb)
                    if is_complex_subtree(forb_ast):
                        forb_core = (
                            unwrap_outer_groups(forb_ast).to_expr().replace(" ", "")
                        )
                        if mut_core == forb_core:
                            return True
                    elif mut_expr.replace(" ", "") == forb.replace(" ", ""):
                        return True
                except Exception:
                    if mut_expr.replace(" ", "") == forb.replace(" ", ""):
                        return True
            return False

        if self.compiler is not None:
            parent_fields = set(
                self.compiler.validate(candidate.expression).referenced_fields
            )
            group_fields = {"subindustry", "sector", "industry", "market", "exchange"}

            def _is_extra_fields(e: str) -> bool:
                v = self.compiler.validate(e)
                if not v.valid:
                    return True
                return bool((set(v.referenced_fields) - group_fields) - parent_fields)

            mutated_exprs.sort(key=_is_extra_fields)

        mutations: list[AlphaCandidate] = []
        seen: set[str] = set()
        for expr in mutated_exprs:
            if len(mutations) >= candidate_limit:
                break
            clean_expr = expr
            val = self.compiler.validate(clean_expr)
            if not val.valid:
                continue

            if _is_forbidden_unchanged(val.normalized_expression):
                continue

            # Ensure mutated candidate preserves required fields/intents from parent or card
            gate_check = None
            if card is not None and intent_map is not None:
                gate_check = ExpressionFeasibilityGate(self.compiler.catalog).check(
                    card,
                    val.normalized_expression,
                    field_intent_map=intent_map,
                )
                gate_admitted = gate_check.passed or (
                    gate_check.coverage and gate_check.coverage.covered_intents
                )
                if not gate_admitted:
                    continue
            elif (
                expected_required_fields
                and "divide(" not in val.normalized_expression
                and not expected_required_fields.issubset(set(val.referenced_fields))
            ):
                continue

            mutated = self.compiler.compile(
                candidate_id=f"{candidate.candidate_id}-mut-{current_depth + 1}-{len(mutations) + 1}",
                expression=val.normalized_expression,
                lineage=sanitize_lineage(
                    [
                        *candidate.lineage,
                        candidate.candidate_id,
                        f"mutation-hop-{current_depth + 1}",
                        reason,
                    ]
                ),
            )
            field_intents_to_set = list(candidate.field_intents)
            if card and getattr(card, "required_intents", None):
                field_intents_to_set.extend(card.required_intents)
            if intent_map and getattr(intent_map, "required_intents", None):
                field_intents_to_set.extend(intent_map.required_intents)
            if (
                gate_check
                and gate_check.coverage
                and gate_check.coverage.covered_intents
            ):
                field_intents_to_set.extend(gate_check.coverage.covered_intents)
            field_intents_to_set = list(dict.fromkeys(field_intents_to_set))

            mutated = mutated.model_copy(
                update={
                    "hypothesis_id": candidate.hypothesis_id
                    or (card.hypothesis_id if card else None),
                    "card_hash": candidate.card_hash
                    or (card.card_hash if card else None),
                    "field_intents": field_intents_to_set,
                }
            )

            if (
                mutated.fingerprint in seen
                or mutated.fingerprint == candidate.fingerprint
            ):
                continue
            seen.add(mutated.fingerprint)
            mutations.append(mutated)

        return mutations

    def crossover(
        self,
        parent1: AlphaCandidate,
        parent2: AlphaCandidate,
        max_offspring: int = 4,
    ) -> list[AlphaCandidate]:
        """Perform AST Crossover between two parent candidates to produce F1 offspring."""
        if self.compiler is None:
            return []
        genetic_engine = ASTGeneticEngine(self.compiler.catalog)
        offspring_exprs = genetic_engine.crossover(
            parent1.expression, parent2.expression, max_offspring=max_offspring
        )

        offspring_candidates: list[AlphaCandidate] = []
        seen: set[str] = {parent1.fingerprint, parent2.fingerprint}

        for idx, expr in enumerate(offspring_exprs):
            val = self.compiler.validate(expr)
            if not val.valid:
                continue
            cand = self.compiler.compile(
                candidate_id=f"f1-{parent1.candidate_id}-{parent2.candidate_id}-{idx + 1}",
                expression=val.normalized_expression,
                lineage=[
                    *parent1.lineage,
                    *parent2.lineage,
                    "ast-crossover-f1",
                ],
            )
            cand = cand.model_copy(
                update={
                    "hypothesis_id": parent1.hypothesis_id or parent2.hypothesis_id,
                    "card_hash": parent1.card_hash or parent2.card_hash,
                    "field_intents": list(
                        dict.fromkeys(
                            (parent1.field_intents or [])
                            + (parent2.field_intents or [])
                        )
                    ),
                }
            )
            if cand.fingerprint not in seen:
                seen.add(cand.fingerprint)
                offspring_candidates.append(cand)

        return offspring_candidates

    def mutate_mcts(
        self,
        candidate: AlphaCandidate,
        depth: int = 3,
        iterations: int = 25,
    ) -> AlphaCandidate | None:
        """Perform 3-5 step deep sequential MCTS mutation on a candidate."""
        if self.compiler is None:
            return None
        mcts_engine = MCTSMutationEngine(self.compiler.catalog)
        best_expr = mcts_engine.mutate(
            candidate.expression, depth=depth, iterations=iterations
        )
        val = self.compiler.validate(best_expr)
        if not val.valid:
            return None

        cand_id = f"{candidate.candidate_id}-mcts-mut"
        if len(cand_id) > 128:
            cand_id = cand_id[:128]
        compiled = self.compiler.compile(
            candidate_id=cand_id,
            expression=val.normalized_expression,
            lineage=[
                *candidate.lineage,
                candidate.candidate_id,
                f"mcts-mutation-{depth}step",
            ],
        )
        return compiled.model_copy(
            update={
                "hypothesis_id": candidate.hypothesis_id,
                "card_hash": candidate.card_hash,
                "field_intents": list(candidate.field_intents),
            }
        )

    def run_evolution(
        self,
        candidate: AlphaCandidate,
        population: AlphaPopulation | None = None,
        max_generations: int = 3,
        target_sharpe: float = 1.80,
    ) -> tuple[AlphaPopulation, AlphaCandidate]:
        """Run multi-generation evolution combining AST Crossover and MCTS Mutation."""
        pop, best_expr = run_multi_generation_evolution_cycle(
            candidate,
            population=population,
            max_generations=max_generations,
            target_sharpe=target_sharpe,
            catalog=self.compiler.catalog if self.compiler else None,
        )
        compiled_best = (
            self.compiler.compile(
                candidate_id=f"evolved-{candidate.candidate_id}",
                expression=best_expr,
                lineage=[*candidate.lineage, "multi-gen-evolution"],
            )
            if self.compiler
            else candidate
        )
        return pop, compiled_best
