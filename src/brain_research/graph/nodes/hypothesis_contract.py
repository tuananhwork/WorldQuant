"""Hypothesis contract alignment and normalization helpers."""

from __future__ import annotations

import hashlib
import re
from typing import Any

from brain_research.application.hypothesis_planning import (
    sanitize_english_context,
)
from brain_research.application.theme_diversification import (
    ThemeBanditEngine,
)
from brain_research.domain.alpha import BrainCatalog
from brain_research.domain.catalog_data import (
    normalize_category_alias,
    normalize_category_list,
)
from brain_research.domain.models import (
    InvestmentThemeEnum,
    PipelineV2Mode,
    ResearchHypothesis,
)
from brain_research.graph.state import (
    GraphStateModel,
    pipeline_mode_for_run,
)


def _strip_backtest_numeric_anchors(text: str) -> str:
    """Remove paper performance metrics while preserving economic mechanism text."""
    if not text:
        return ""
    return re.sub(
        r"(?i)(?:sharpe|information ratio|fitness|turnover|return)[^.!?\n]{0,100}?(?:[-+]?\d+(?:\.\d+)?(?:%|\s*bps)?)[^.!?\n]*[.!?]?",
        "",
        text,
    )


def _hypothesis_statement_consistent(
    packet_statement: str, generated_statement: str
) -> bool:
    """Require meaningful lexical overlap when refining an existing detailed packet hypothesis."""
    if not packet_statement or not generated_statement:
        return True
    packet_lower = packet_statement.strip().lower()
    source_shaped_markers = (
        "we study",
        "this paper",
        "we evaluate",
        "in this paper",
        "the paper",
    )
    if len(packet_lower) >= 320 and any(
        marker in packet_lower for marker in source_shaped_markers
    ):
        # Research providers may place a full abstract in ``hypothesis``. It
        # is evidence to be distilled, not a user-authored statement that the
        # LLM must repeat verbatim; citation and contract gates still apply.
        return True
    if any(
        packet_lower.startswith(m)
        for m in ("seed", "initial seed", "explore", "testing", "test")
    ):
        return True
    packet_terms = set(re.findall(r"[a-z]{4,}", packet_lower))
    if len(packet_terms) < 4:
        return True
    generated_terms = set(re.findall(r"[a-z]{4,}", generated_statement.lower()))
    return bool(
        packet_terms
        and generated_terms
        and len(packet_terms & generated_terms) / len(packet_terms) >= 0.15
    )


def _clean_boundary_truncate(
    text: str, max_chars: int, fallback_min_chars: int = 40
) -> str:
    """Truncate text at clean sentence or word boundary without breaking words mid-character."""
    clean_text = sanitize_english_context(text)
    if not clean_text or len(clean_text) <= max_chars:
        return clean_text
    sliced = clean_text[:max_chars]
    sentence_delims = [". ", ".\n", "! ", "? ", "\n"]
    best_idx = -1
    for delim in sentence_delims:
        idx = sliced.rfind(delim)
        if idx > best_idx and idx >= fallback_min_chars:
            best_idx = idx + 1
    if best_idx > 0:
        return sliced[:best_idx].strip()

    idx = sliced.rfind(" ")
    if idx >= fallback_min_chars:
        return sliced[:idx].rstrip(",;:-") + "..."
    return sliced.rstrip(",;:-") + "..."


def _supply_reflection_next_actions(
    actions: list[str] | None,
    rejection_reasons: list[str] | None = None,
) -> list[str]:
    """Ensure reflection next_actions is non-empty with quantitative, actionable next steps."""
    clean = [str(a).strip() for a in (actions or []) if str(a).strip()]
    if clean:
        return clean
    reasons = [str(r).upper() for r in (rejection_reasons or [])]
    fallback: list[str] = []
    if any("TURNOVER" in r for r in reasons):
        fallback.append(
            "Adjust lookback window duration and explore cross-sectional group ranking to stabilize trading cadence."
        )
    if any("SHARPE" in r or "FITNESS" in r for r in reasons):
        fallback.append(
            "Re-evaluate factor interaction scaling and test orthogonal fundamental proxies."
        )
    if any("CORRELATION" in r for r in reasons):
        fallback.append(
            "Diversify mathematical transforms across orthogonal dataset domains to reduce portfolio correlation."
        )
    if not fallback:
        fallback = [
            "Vary signal lookback horizons and normalize cross-sectional variance.",
            "Test orthogonal data fields aligned with the economic hypothesis.",
        ]
    return fallback


def _extract_available_catalog_categories(
    catalog: Any, packet_categories: list[str] | None = None
) -> list[str]:
    """Extract valid unique data categories from state catalog."""
    cats: set[str] = set()
    if isinstance(catalog, dict):
        if "categories" in catalog and isinstance(catalog["categories"], list):
            cats.update(
                str(c)
                for c in catalog["categories"]
                if c and str(c).lower() != "unknown"
            )
        for f in catalog.get("fields", []):
            if isinstance(f, dict) and f.get("category"):
                cat_val = str(f["category"])
                if cat_val.lower() != "unknown":
                    cats.add(cat_val)
    elif hasattr(catalog, "fields"):
        for f in getattr(catalog, "fields", []):
            cat = getattr(f, "category", None)
            if cat:
                cat_val = cat.value if hasattr(cat, "value") else str(cat)
                if str(cat_val).lower() != "unknown":
                    cats.add(str(cat_val))
    if not cats:
        from brain_research.domain.catalog_data import DatasetCategory

        cats = {c.value for c in DatasetCategory if c.value != "MACRO_MARKET"}

    if packet_categories:
        from brain_research.domain.catalog_data import DatasetCategory

        valid_enum_cats = {
            c.value.upper() for c in DatasetCategory if c.value != "MACRO_MARKET"
        }
        for pc in packet_categories:
            if str(pc).upper() in valid_enum_cats:
                cats.add(str(pc))

    return sorted(cats)


def _retain_supported_target_categories(
    requested: list[str],
    valid_categories: list[str],
) -> list[str]:
    """Keep physical catalog categories and known abstract themes as routing intents."""

    def normalize(value: object) -> str:
        return re.sub(r"[^a-z0-9]+", "_", str(value or "").lower()).strip("_")

    valid_by_key = {
        normalize(category): category
        for category in valid_categories
        if str(category).strip()
    }
    retained: list[str] = []
    for category in requested:
        raw = str(category).strip()
        key = normalize(raw)
        if not key:
            continue
        norm_alias = normalize_category_alias(raw, valid_categories)
        norm_alias_key = normalize(norm_alias)
        if norm_alias_key in valid_by_key or bool(norm_alias):
            if norm_alias not in retained:
                retained.append(norm_alias)
    return retained or list(valid_categories[:2])


def _allocation_contract_targets(
    theme: InvestmentThemeEnum,
    catalog: BrainCatalog | dict[str, Any] | None,
    allocation: Any | None = None,
) -> tuple[list[str], list[str], list[str]]:
    """Resolve exact opportunity targets, falling back to theme guidance."""

    guidance = ThemeBanditEngine().get_theme_guidance(theme)
    valid_categories = _extract_available_catalog_categories(catalog)
    metadata = (
        allocation.get("metadata", {})
        if isinstance(allocation, dict)
        else getattr(allocation, "metadata", {})
    )
    metadata = metadata if isinstance(metadata, dict) else {}
    if isinstance(allocation, dict) and not any(
        metadata.get(key)
        for key in ("target_categories", "target_keywords", "candidate_fields")
    ):
        metadata = allocation
    opportunity_categories = [
        str(value).strip()
        for value in (metadata.get("target_categories", []) or [])
        if str(value).strip()
    ]
    opportunity_keywords = [
        str(value).strip()
        for value in (
            metadata.get("target_keywords", [])
            or metadata.get("candidate_fields", [])
            or []
        )
        if str(value).strip()
    ]
    requested_categories = opportunity_categories or list(
        guidance.get("target_categories", []) or []
    )

    def normalize_category(value: object) -> str:
        return re.sub(r"[^a-z0-9]+", "_", str(value or "").lower()).strip("_")

    valid_by_key = {
        normalize_category(category): category for category in valid_categories
    }
    categories = [
        valid_by_key[normalize_category(category)]
        for category in requested_categories
        if normalize_category(category) in valid_by_key
    ]
    if theme is InvestmentThemeEnum.ANALYST_CONSENSUS:
        # Analyst Consensus is an AND contract over two abstract concepts.
        # Catalogs use several physical category labels for those concepts;
        # normalize the aliases for routing, while retaining the requested
        # category when its physical representation is not present so the
        # downstream field gate can report PARTIAL/UNSUPPORTED.
        category_aliases = {
            "analyst": "analyst",
            "analyst_estimates": "analyst",
            "analyst_consensus": "analyst",
            "news": "news",
            "news_sentiment": "news",
            "sentiment": "news",
            "social_media": "news",
        }
        categories = []
        for requested_category in requested_categories:
            raw_category = str(requested_category).strip()
            category_key = normalize_category(raw_category)
            abstract_category = category_aliases.get(category_key)
            if abstract_category is None:
                if (
                    category_key in valid_by_key
                    and valid_by_key[category_key] not in categories
                ):
                    categories.append(valid_by_key[category_key])
                continue
            matching_category = next(
                (
                    valid_category
                    for valid_category in valid_categories
                    if category_aliases.get(normalize_category(valid_category))
                    == abstract_category
                ),
                raw_category,
            )
            if matching_category not in categories:
                categories.append(matching_category)
    if not categories:
        # Preserve the allocation intent when the live catalog cannot resolve
        # its abstract category. The active field gate must then fail closed;
        # never substitute unrelated categories from catalog ordering.
        categories = requested_categories
    keywords = (
        opportunity_keywords or list(guidance.get("target_keywords", []) or [])
    )[:32]
    intent_seeds = {
        InvestmentThemeEnum.ANALYST_CONSENSUS: ["analyst_estimates"],
        InvestmentThemeEnum.SHORT_INTEREST: ["liquidity"],
        InvestmentThemeEnum.INSTITUTIONAL_FLOW: ["earnings"],
        InvestmentThemeEnum.FOOTNOTES_CONSERVATISM: ["earnings", "profitability"],
        InvestmentThemeEnum.MARKET_MICROSTRUCTURE: ["liquidity", "volatility"],
        InvestmentThemeEnum.ESG_ALTERNATIVE: ["sentiment_score"],
        InvestmentThemeEnum.FUNDAMENTAL_QUALITY: ["earnings", "profitability"],
        InvestmentThemeEnum.PRICE_VOLUME_REVERSION: ["volume", "returns"],
    }
    # Target keywords describe the opportunity search vocabulary; they are not
    # automatically economic intents.  Resolving every keyword through the
    # catalog lets a broad word such as ``momentum`` select an unrelated Model
    # field (for example an analyst-revision proxy) even when the allocation
    # contract is explicitly Price Volume / Technical.  Keep the required
    # intent set anchored to the theme's explicit seeds and preserve keywords
    # separately for retrieval and prompt alignment.
    requested_intents = list(intent_seeds.get(theme, []))
    if theme is InvestmentThemeEnum.ANALYST_CONSENSUS:
        # Allocation categories are routing evidence, not field names.  Add
        # only the abstract intent associated with a requested category; the
        # active catalog resolver below decides whether a regular authoritative
        # representation actually exists.
        category_intent_seeds = {
            "analyst": ("analyst_estimates",),
            "news": ("sentiment_score",),
        }
        for category in requested_categories:
            category_key = normalize_category(category)
            abstract_category = category_aliases.get(category_key)
            if abstract_category == "analyst":
                requested_intents.extend(category_intent_seeds["analyst"])
            elif abstract_category == "news":
                requested_intents.extend(category_intent_seeds["news"])
        # Keep the abstract AND contract intact. FieldIntentMapper is the
        # authoritative gate for missing/unsupported representations; calling
        # _catalog_backed_intents here would silently drop News or inject the
        # unrelated global fallback set.
        intents = list(dict.fromkeys(requested_intents))[:8]
    else:
        from brain_research.graph.nodes.hypothesis_formulation import (
            _catalog_backed_intents,
        )

        intents = _catalog_backed_intents(catalog, requested_intents)[:8]
    return categories, keywords, intents


def _materialize_allocation_contract(
    allocation: Any, catalog: Any = None
) -> dict[str, Any]:
    """Freeze the selected opportunity contract for the lifetime of a run.

    Phase 4 Enhancement: Preserves dataset-derived metadata fields:
    - target_datasets: list of dataset IDs allocated by DatasetReservoirSampler
    - dataset_capabilities_brief: human-readable summary of dataset capabilities

    These replace the former static template keywords as the primary allocation
    routing tokens. target_keywords is preserved for backward compat with
    VFR query routing but should now contain dataset IDs, not template words.
    """
    raw = (
        allocation.model_dump(mode="json")
        if hasattr(allocation, "model_dump")
        else dict(allocation or {})
    )
    metadata = raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {}
    raw_fields = list(metadata.get("candidate_fields", []) or [])
    if catalog and hasattr(catalog, "field_names"):
        cat_fields_set = set(catalog.field_names)
        allocation_fields = [f for f in raw_fields if f in cat_fields_set]
        if not allocation_fields and raw_fields:
            allocation_fields = raw_fields
    else:
        allocation_fields = raw_fields
    raw_categories = list(metadata.get("target_categories", []) or [])
    valid_cats = _extract_available_catalog_categories(catalog) if catalog else None
    normalized_cats = normalize_category_list(raw_categories, valid_cats)

    # Phase 4: Preserve dataset-derived allocation tokens
    target_datasets = list(metadata.get("target_datasets", []) or [])
    dataset_capabilities_brief = str(metadata.get("dataset_capabilities_brief", "") or "")

    contract: dict[str, Any] = {
        "allocation_id": raw.get("allocation_id"),
        "opportunity_id": raw.get("selected_opportunity_id")
        or metadata.get("opportunity_id"),
        "selected_theme": raw.get("selected_theme") or metadata.get("theme"),
        "objective": raw.get("objective", ""),
        "target_categories": normalized_cats or raw_categories,
        "target_keywords": list(
            metadata.get("target_keywords", [])
            or metadata.get("candidate_fields", [])
            or []
        ),
        "candidate_fields": allocation_fields,
        "allocation_candidate_fields": allocation_fields,
        "target_horizon_days": metadata.get("target_horizon_days") or raw.get("target_horizon_days"),
    }
    # Only include dataset-specific fields when provided (avoid polluting legacy contracts)
    if target_datasets:
        contract["target_datasets"] = target_datasets
    if dataset_capabilities_brief:
        contract["dataset_capabilities_brief"] = dataset_capabilities_brief
    return contract


def _sync_allocation_contract_with_hypothesis(
    allocation_contract: dict[str, Any] | None,
    hypothesis: Any | None = None,
    packet: Any | None = None,
) -> dict[str, Any]:
    """Update allocation contract categories and keywords when switching to a new hypothesis."""
    contract = dict(allocation_contract or {})
    target_cats: list[str] = []
    target_kws: list[str] = []
    target_descs: list[str] = []

    if hypothesis is not None:
        if isinstance(hypothesis, dict):
            target_cats = [
                str(v).strip()
                for v in hypothesis.get("target_categories", [])
                if str(v).strip()
            ]
            target_kws = [
                str(v).strip()
                for v in hypothesis.get("target_field_keywords", [])
                if str(v).strip()
            ]
            target_descs = [
                str(v).strip()
                for v in hypothesis.get("target_data_descriptions", [])
                if str(v).strip()
            ]
        else:
            target_cats = [
                str(v).strip()
                for v in (getattr(hypothesis, "target_categories", []) or [])
                if str(v).strip()
            ]
            target_kws = [
                str(v).strip()
                for v in (getattr(hypothesis, "target_field_keywords", []) or [])
                if str(v).strip()
            ]
            target_descs = [
                str(v).strip()
                for v in (getattr(hypothesis, "target_data_descriptions", []) or [])
                if str(v).strip()
            ]

    if not target_cats and packet is not None:
        if isinstance(packet, dict):
            target_cats = [
                str(v).strip()
                for v in packet.get("target_categories", [])
                if str(v).strip()
            ]
        else:
            target_cats = [
                str(v).strip()
                for v in (getattr(packet, "target_categories", []) or [])
                if str(v).strip()
            ]

    if not target_kws and packet is not None:
        if isinstance(packet, dict):
            target_kws = [
                str(v).strip()
                for v in packet.get("target_field_keywords", [])
                if str(v).strip()
            ]
        else:
            target_kws = [
                str(v).strip()
                for v in (getattr(packet, "target_field_keywords", []) or [])
                if str(v).strip()
            ]

    if not target_descs and packet is not None:
        if isinstance(packet, dict):
            target_descs = [
                str(v).strip()
                for v in packet.get("target_data_descriptions", [])
                if str(v).strip()
            ]
        else:
            target_descs = [
                str(v).strip()
                for v in (getattr(packet, "target_data_descriptions", []) or [])
                if str(v).strip()
            ]

    if target_cats:
        contract["target_categories"] = target_cats
    if target_kws:
        contract["target_keywords"] = target_kws
        contract["candidate_fields"] = target_kws
        contract["allocation_candidate_fields"] = target_kws
    if target_descs:
        contract["target_data_descriptions"] = target_descs

    horizon_days = None
    if hypothesis is not None:
        horizon_days = (
            hypothesis.get("holding_horizon_days")
            if isinstance(hypothesis, dict)
            else getattr(hypothesis, "holding_horizon_days", None)
        )
    if horizon_days is None and packet is not None:
        if isinstance(packet, dict):
            horizon_days = packet.get("holding_horizon_days") or (
                packet.get("horizon", {}).get("value")
                if isinstance(packet.get("horizon"), dict)
                else None
            )
        else:
            h = getattr(packet, "horizon", None)
            horizon_days = (
                getattr(h, "value", None)
                if h
                else getattr(packet, "holding_horizon_days", None)
            )
    if horizon_days is not None:
        contract["target_horizon_days"] = int(horizon_days)

    return contract


def _allocation_contract_mismatches(current: GraphStateModel) -> list[str]:
    """Return contract violations that must block an external simulation."""

    # Shadow-mode/fixture workflows intentionally exercise routing and adapter
    # behavior without the v2 research contract.  Enforced autonomous runs
    # still take the fail-closed path below.
    if (
        pipeline_mode_for_run(current.run_id, current.pipeline_v2_mode)
        is PipelineV2Mode.SHADOW
    ):
        return []

    contract = current.allocation_contract
    if not contract:
        return []
    raw_theme = contract.get("selected_theme") or contract.get("theme")
    if not raw_theme:
        # ADR-200 / ADR-201 / ADR-204: Under pure dataset-driven exploration, selected_theme is intentionally None.
        is_dataset_driven = (
            bool(contract.get("target_datasets"))
            or bool(contract.get("dataset_capabilities_brief"))
            or current.workflow_mode == "autonomous"
            or getattr(current, "research_topic", "") == "autonomous-data-driven-exploration"
            or bool(contract.get("allocation_id"))
        )
        if not is_dataset_driven:
            return ["ALLOCATION_CONTRACT_THEME_MISSING"]
        theme = None
        expected_categories = list(contract.get("target_categories", []) or [])
        expected_keywords = list(contract.get("target_keywords", []) or [])
    else:
        try:
            theme = ThemeBanditEngine().normalize_theme(raw_theme)
        except ValueError:
            return ["ALLOCATION_CONTRACT_THEME_INVALID"]
        expected_categories, expected_keywords, _ = _allocation_contract_targets(
            theme,
            current.catalog,
            contract,
        )

    def normalized(values: Any) -> set[str]:
        return {
            re.sub(r"[^a-z0-9]+", "_", str(value).lower()).strip("_")
            for value in (values or [])
            if str(value).strip()
        }

    expected_category_keys = normalized(expected_categories)
    expected_keyword_keys = normalized(expected_keywords)
    allocation_hint_keys = normalized(contract.get("candidate_fields", []))
    unresolved_allocation_keys = normalized(
        contract.get("unresolved_allocation_fields", [])
    )
    catalog_field_names = getattr(current.catalog, "field_names", set())
    if callable(catalog_field_names):
        catalog_field_names = catalog_field_names()
    catalog_field_keys = normalized(catalog_field_names)
    catalog_fields_list = getattr(current.catalog, "fields", None)
    if callable(catalog_fields_list):
        catalog_fields_list = catalog_fields_list()
    event_field_keys: set[str] = set()
    if catalog_fields_list:
        for f_obj in catalog_fields_list:
            f_name = getattr(f_obj, "name", None) or (
                f_obj.get("name") if isinstance(f_obj, dict) else None
            )
            is_ev = (
                getattr(f_obj, "is_event", False)
                if not isinstance(f_obj, dict)
                else f_obj.get("is_event", False)
            )
            if f_name and is_ev is True:
                event_field_keys.update(normalized([f_name]))
    if catalog_field_keys:
        # ``candidate_fields`` is the original opportunity vocabulary.  Only
        # names that resolve in the active catalog are required allocation
        # fields; conceptual hints and excluded event fields must not block a run.
        expected_candidate_field_keys = (
            (allocation_hint_keys & catalog_field_keys)
            - unresolved_allocation_keys
            - event_field_keys
        )
    else:
        # Legacy checkpoints may not carry a catalog snapshot.  Preserve the
        # explicit resolved/unresolved split instead of treating every hint as
        # an exact field name.
        expected_candidate_field_keys = (
            allocation_hint_keys - unresolved_allocation_keys - event_field_keys
        )
    mismatches: list[str] = []
    hypothesis = current.current_hypothesis
    packet = current.research_packet
    card = current.hypothesis_card
    if hypothesis is None or card is None:
        mismatches.append("ALLOCATION_CONTRACT_HYPOTHESIS_CARD_MISSING")
    else:
        missing_categories = expected_category_keys - normalized(card.target_categories)
        missing_hypothesis_keywords = expected_keyword_keys - normalized(
            hypothesis.target_field_keywords
        )
        if missing_categories:
            mismatches.append(
                "ALLOCATION_CONTRACT_CARD_CATEGORIES_MISSING:"
                + ",".join(sorted(missing_categories))
            )
        if missing_hypothesis_keywords:
            mismatches.append(
                "ALLOCATION_CONTRACT_HYPOTHESIS_KEYWORDS_MISSING:"
                + ",".join(sorted(missing_hypothesis_keywords))
            )
    if packet is None:
        mismatches.append("ALLOCATION_CONTRACT_PACKET_MISSING")
    else:
        missing_packet_keywords = expected_keyword_keys - normalized(
            packet.target_field_keywords
        )
        if missing_packet_keywords:
            mismatches.append(
                "ALLOCATION_CONTRACT_PACKET_KEYWORDS_MISSING:"
                + ",".join(sorted(missing_packet_keywords))
            )
    plan = current.experiment_plan
    plan_contract = (
        plan.parameters.get("allocation_contract", {})
        if plan is not None and isinstance(plan.parameters, dict)
        else {}
    )
    if expected_candidate_field_keys:
        plan_fields = normalized(plan_contract.get("candidate_fields", []))
        if not plan_fields:
            mismatches.append("ALLOCATION_CONTRACT_PLAN_FIELDS_MISSING")
        else:
            missing_plan_fields = expected_candidate_field_keys - plan_fields
            if missing_plan_fields:
                mismatches.append(
                    "ALLOCATION_CONTRACT_PLAN_FIELDS_INCOMPLETE:"
                    + ",".join(sorted(missing_plan_fields))
                )
        allocation_field_values = contract.get("allocation_candidate_fields")
        if allocation_field_values is None:
            allocation_field_values = contract.get("candidate_fields", [])
        allocation_fields = normalized(allocation_field_values)
        missing_allocation_fields = expected_candidate_field_keys - allocation_fields
        if missing_allocation_fields:
            mismatches.append(
                "ALLOCATION_CONTRACT_ALLOCATION_FIELDS_MISSING:"
                + ",".join(sorted(missing_allocation_fields))
            )
    if plan is None or not plan_contract:
        mismatches.append("ALLOCATION_CONTRACT_PLAN_MISSING")
    else:
        missing_plan_categories = expected_category_keys - normalized(
            plan_contract.get("target_categories", [])
        )
        missing_plan_keywords = expected_keyword_keys - normalized(
            plan_contract.get("target_keywords", [])
        )
        if missing_plan_categories:
            mismatches.append(
                "ALLOCATION_CONTRACT_PLAN_CATEGORIES_MISSING:"
                + ",".join(sorted(missing_plan_categories))
            )
        if missing_plan_keywords:
            mismatches.append(
                "ALLOCATION_CONTRACT_PLAN_KEYWORDS_MISSING:"
                + ",".join(sorted(missing_plan_keywords))
            )
    return mismatches


def _align_hypothesis_to_allocation(
    hypothesis: ResearchHypothesis,
    *,
    theme: InvestmentThemeEnum,
    catalog: BrainCatalog | dict[str, Any] | None,
    allocation: Any | None = None,
) -> ResearchHypothesis:
    """Make allocation-derived contract fields authoritative downstream."""

    categories, keywords, intents = _allocation_contract_targets(
        theme,
        catalog,
        allocation,
    )
    raw_llm_intents = list(getattr(hypothesis, "target_intents", []) or [])
    from brain_research.graph.nodes.hypothesis_formulation import (
        _catalog_backed_intents,
    )

    valid_llm_intents = (
        _catalog_backed_intents(catalog, raw_llm_intents) if raw_llm_intents else []
    )
    merged_intents = list(dict.fromkeys([*valid_llm_intents, *intents]))[:8]
    existing_cats = list(getattr(hypothesis, "target_categories", []) or [])
    existing_kws = list(getattr(hypothesis, "target_field_keywords", []) or [])
    existing_tags = list(getattr(hypothesis, "tags", []) or [])

    # Check if hypothesis has stale targets from a different theme or explicit contract metadata
    has_explicit_allocation_targets = (
        isinstance(allocation, dict)
        and bool(
            allocation.get("metadata", {}).get("target_categories")
            or allocation.get("metadata", {}).get("target_keywords")
        )
    )
    is_stale_theme_hypothesis = bool(
        existing_tags and not any(t == theme.value or theme.value in t for t in existing_tags)
    )

    if has_explicit_allocation_targets or is_stale_theme_hypothesis:
        final_categories = categories[:16]
        final_keywords = keywords
    else:
        # ADR-182: Preserve LLM hypothesis keywords and categories via union for fresh hypotheses
        final_categories = list(dict.fromkeys([*existing_cats, *categories]))[:16]
        final_keywords = list(dict.fromkeys([*existing_kws, *keywords]))[:32]

    return hypothesis.model_copy(
        update={
            "target_categories": final_categories or categories[:16],
            "target_field_keywords": final_keywords or keywords,
            "target_intents": merged_intents or intents,
            "tags": list(dict.fromkeys([*hypothesis.tags, theme.value])),
        }
    )


def _scope_hypothesis_to_run(
    hypothesis: ResearchHypothesis,
    *,
    run_id: str,
    iteration_id: str,
    packet_id: str | None = None,
) -> ResearchHypothesis:
    """Prevent a seed/legacy hypothesis ID from crossing run boundaries while retaining packet provenance."""

    scoped_id = f"hyp-{hashlib.sha256(f'{run_id}:{iteration_id}:{hypothesis.hypothesis_id}'.encode()).hexdigest()[:24]}"
    target_packet_id = hypothesis.packet_id or packet_id
    if (
        hypothesis.hypothesis_id == scoped_id
        and hypothesis.lineage_id == scoped_id
        and hypothesis.packet_id == target_packet_id
    ):
        return hypothesis
    update_dict: dict[str, Any] = {"hypothesis_id": scoped_id, "lineage_id": scoped_id}
    if target_packet_id is not None:
        update_dict["packet_id"] = target_packet_id
    return hypothesis.model_copy(update=update_dict)


_UNSUPPORTED_DOMAIN_KEYWORDS = (
    "sovereign",
    "currency regime",
    "fx volatility",
    "fx_volatility",
    "yield differential",
    "sovereign spread",
    "cds spread",
    "foreign exchange",
    "crypto",
)


def check_hypothesis_catalog_feasibility(
    hypothesis: Any,
    catalog: BrainCatalog | None = None,
) -> tuple[bool, str]:
    """Check if the hypothesis relies on unsupported domain fields (e.g. FX/Sovereign) missing in catalog."""
    if hypothesis is None:
        return True, ""

    statement = str(getattr(hypothesis, "statement", "") or "").lower()
    mechanism = str(
        getattr(hypothesis, "economic_mechanism", "")
        or getattr(hypothesis, "mechanism", "")
        or ""
    ).lower()
    req_intents = [
        str(i).lower() for i in (getattr(hypothesis, "required_intents", []) or [])
    ]

    text_to_check = f"{statement} {mechanism} {' '.join(req_intents)}"
    found_unsupported = [
        kw for kw in _UNSUPPORTED_DOMAIN_KEYWORDS if kw in text_to_check
    ]

    if found_unsupported:
        if catalog is not None and hasattr(catalog, "fields"):
            field_names = {f.name.lower() for f in catalog.fields}
            has_matching = any(
                any(kw in fn for fn in field_names) for kw in found_unsupported
            )
            if has_matching:
                return True, ""
        return (
            False,
            f"Catalog lacks domain fields for FX/Sovereign asset class (found unsupported concepts: {', '.join(found_unsupported)})",
        )

    return True, ""


def pivot_hypothesis_to_catalog_domain(
    hypothesis: Any,
    catalog: BrainCatalog | None = None,
) -> Any:
    """Pivot an infeasible FX/Sovereign hypothesis card to supported single-stock equity domain."""
    if hypothesis is None:
        return hypothesis

    feasible, _ = check_hypothesis_catalog_feasibility(hypothesis, catalog)
    if feasible:
        return hypothesis

    statement = str(getattr(hypothesis, "statement", "") or "")
    for kw in _UNSUPPORTED_DOMAIN_KEYWORDS:
        pattern = re.compile(re.escape(kw), re.IGNORECASE)
        statement = pattern.sub("equity cross-sectional market", statement)

    existing_req = list(
        getattr(hypothesis, "required_intents", [])
        or getattr(hypothesis, "target_intents", [])
        or []
    )
    if catalog is not None:
        from brain_research.graph.nodes.hypothesis_formulation import (
            _catalog_backed_intents,
        )

        valid_existing = _catalog_backed_intents(catalog, existing_req)
        pivoted_intents = (
            valid_existing[:4]
            if valid_existing
            else _catalog_backed_intents(catalog, ["returns", "volume"])[:2]
        )
    else:
        pivoted_intents = existing_req[:4] or ["returns", "volume"]

    if hasattr(hypothesis, "model_copy"):
        return hypothesis.model_copy(
            update={
                "statement": statement,
                "required_intents": pivoted_intents,
            }
        )
    elif isinstance(hypothesis, dict):
        hyp_copy = dict(hypothesis)
        hyp_copy["statement"] = statement
        hyp_copy["required_intents"] = pivoted_intents
        return hyp_copy
    return hypothesis
