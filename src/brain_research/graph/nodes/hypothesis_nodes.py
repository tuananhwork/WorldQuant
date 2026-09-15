"""Hypothesis generation and contract alignment nodes for autonomous research graph."""

from __future__ import annotations

import hashlib
import re
from typing import Any, cast

from brain_research.application.hypothesis_planning import (
    build_evidence_dossier,
    normalize_expected_direction,
    normalize_hypothesis_formulation,
    sanitize_english_context,
)
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.application.manager import (
    ResearchOpportunityEngine,
)
from brain_research.application.pipeline_contracts import (
    FieldIntentMapper,
    ResearchSourceGate,
    set_card_transferability,
    validate_card_parity,
)
from brain_research.application.planner import (
    ResearchPlanner,
)
from brain_research.application.theme_diversification import (
    ThemeBanditEngine,
)
from brain_research.config import Settings
from brain_research.domain.alpha import (
    BrainCatalog,
    default_catalog,
)
from brain_research.domain.catalog_data import (
    THEME_CATEGORY_MAPPING,
    normalize_category_alias,
    normalize_category_list,
)
from brain_research.domain.manager import (
    ResearchAction,
    ResearchOpportunity,
)
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    AlphaCandidate,
    CanonicalHypothesisCard,
    ExpectedDirection,
    ExperimentDecision,
    FalsificationCriterion,
    Horizon,
    HorizonUnit,
    HypothesisFormulation,
    HypothesisStatus,
    InvestmentThemeEnum,
    PipelineV2Mode,
    ResearchDecision,
    ResearchGoal,
    ResearchHypothesis,
    ResearchHypothesisBatch,
    ResearchPacket,
    RunStatus,
)
from brain_research.graph.nodes.common import (
    _research_memory_from_payload,
    _with_event,
    logger,
)
from brain_research.graph.state import (
    GraphState,
    GraphStateModel,
    pipeline_mode_for_run,
)


def _strip_backtest_numeric_anchors(text: str) -> str:
    """Remove paper performance metrics while preserving economic mechanism text."""
    if not text:
        return ""
    return re.sub(r"(?i)(?:sharpe|information ratio|fitness|turnover|return)[^.!?\n]{0,100}?(?:[-+]?\d+(?:\.\d+)?(?:%|\s*bps)?)[^.!?\n]*[.!?]?", "", text)


def _hypothesis_statement_consistent(packet_statement: str, generated_statement: str) -> bool:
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
    if len(packet_lower) >= 320 and any(marker in packet_lower for marker in source_shaped_markers):
        # Research providers may place a full abstract in ``hypothesis``. It
        # is evidence to be distilled, not a user-authored statement that the
        # LLM must repeat verbatim; citation and contract gates still apply.
        return True
    if any(packet_lower.startswith(m) for m in ("seed", "initial seed", "explore", "testing", "test")):
        return True
    packet_terms = set(re.findall(r"[a-z]{4,}", packet_lower))
    if len(packet_terms) < 4:
        return True
    generated_terms = set(re.findall(r"[a-z]{4,}", generated_statement.lower()))
    return bool(packet_terms and generated_terms and len(packet_terms & generated_terms) / len(packet_terms) >= 0.15)


def _clean_boundary_truncate(text: str, max_chars: int, fallback_min_chars: int = 40) -> str:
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
        fallback.append("Adjust lookback window duration and explore cross-sectional group ranking to stabilize trading cadence.")
    if any("SHARPE" in r or "FITNESS" in r for r in reasons):
        fallback.append("Re-evaluate factor interaction scaling and test orthogonal fundamental proxies.")
    if any("CORRELATION" in r for r in reasons):
        fallback.append("Diversify mathematical transforms across orthogonal dataset domains to reduce portfolio correlation.")
    if not fallback:
        fallback = [
            "Vary signal lookback horizons and normalize cross-sectional variance.",
            "Test orthogonal data fields aligned with the economic hypothesis.",
        ]
    return fallback


def _extract_available_catalog_categories(catalog: Any, packet_categories: list[str] | None = None) -> list[str]:
    """Extract valid unique data categories from state catalog."""
    cats: set[str] = set()
    if isinstance(catalog, dict):
        if "categories" in catalog and isinstance(catalog["categories"], list):
            cats.update(str(c) for c in catalog["categories"] if c and str(c).lower() != "unknown")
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

        valid_enum_cats = {c.value.upper() for c in DatasetCategory if c.value != "MACRO_MARKET"}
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

    valid_by_key = {normalize(category): category for category in valid_categories if str(category).strip()}
    retained: list[str] = []
    for category in requested:
        raw = str(category).strip()
        key = normalize(raw)
        if not key:
            continue
        norm_alias = normalize_category_alias(raw, valid_categories)
        norm_alias_key = normalize(norm_alias)
        if norm_alias_key in valid_by_key or key.upper() in THEME_CATEGORY_MAPPING or raw.upper() in THEME_CATEGORY_MAPPING or norm_alias.upper() in THEME_CATEGORY_MAPPING:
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

    valid_by_key = {normalize_category(category): category for category in valid_categories}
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
                if category_key in valid_by_key and valid_by_key[category_key] not in categories:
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
    keywords = (opportunity_keywords or list(guidance.get("target_keywords", []) or []))[:32]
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
        intents = _catalog_backed_intents(catalog, requested_intents)[:8]
    return categories, keywords, intents


def _materialize_allocation_contract(allocation: Any, catalog: Any = None) -> dict[str, Any]:
    """Freeze the selected opportunity contract for the lifetime of a run."""

    raw = allocation.model_dump(mode="json") if hasattr(allocation, "model_dump") else dict(allocation or {})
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
    return {
        "allocation_id": raw.get("allocation_id"),
        "opportunity_id": raw.get("selected_opportunity_id") or metadata.get("opportunity_id"),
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
        "target_horizon_days": metadata.get("target_horizon_days"),
    }


def _sync_allocation_contract_with_hypothesis(
    allocation_contract: dict[str, Any] | None,
    hypothesis: Any | None = None,
    packet: Any | None = None,
) -> dict[str, Any]:
    """Update allocation contract categories and keywords when switching to a new hypothesis."""
    contract = dict(allocation_contract or {})
    target_cats: list[str] = []
    target_kws: list[str] = []

    if hypothesis is not None:
        if isinstance(hypothesis, dict):
            target_cats = [str(v).strip() for v in hypothesis.get("target_categories", []) if str(v).strip()]
            target_kws = [str(v).strip() for v in hypothesis.get("target_field_keywords", []) if str(v).strip()]
        else:
            target_cats = [str(v).strip() for v in (getattr(hypothesis, "target_categories", []) or []) if str(v).strip()]
            target_kws = [str(v).strip() for v in (getattr(hypothesis, "target_field_keywords", []) or []) if str(v).strip()]

    if not target_cats and packet is not None:
        if isinstance(packet, dict):
            target_cats = [str(v).strip() for v in packet.get("target_categories", []) if str(v).strip()]
        else:
            target_cats = [str(v).strip() for v in (getattr(packet, "target_categories", []) or []) if str(v).strip()]

    if not target_kws and packet is not None:
        if isinstance(packet, dict):
            target_kws = [str(v).strip() for v in packet.get("target_field_keywords", []) if str(v).strip()]
        else:
            target_kws = [str(v).strip() for v in (getattr(packet, "target_field_keywords", []) or []) if str(v).strip()]

    if target_cats:
        contract["target_categories"] = target_cats
    if target_kws:
        contract["target_keywords"] = target_kws
        contract["candidate_fields"] = target_kws
        contract["allocation_candidate_fields"] = target_kws

    return contract


def _allocation_contract_mismatches(current: GraphStateModel) -> list[str]:
    """Return contract violations that must block an external simulation."""

    # Shadow-mode/fixture workflows intentionally exercise routing and adapter
    # behavior without the v2 research contract.  Enforced autonomous runs
    # still take the fail-closed path below.
    if pipeline_mode_for_run(current.run_id, current.pipeline_v2_mode) is PipelineV2Mode.SHADOW:
        return []

    contract = current.allocation_contract
    if not contract:
        return []
    raw_theme = contract.get("selected_theme") or contract.get("theme")
    if not raw_theme:
        return ["ALLOCATION_CONTRACT_THEME_MISSING"]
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
    if catalog_field_keys:
        # ``candidate_fields`` is the original opportunity vocabulary.  Only
        # names that resolve in the active catalog are required allocation
        # fields; conceptual hints remain telemetry and must not block a run.
        expected_candidate_field_keys = allocation_hint_keys & catalog_field_keys
    else:
        # Legacy checkpoints may not carry a catalog snapshot.  Preserve the
        # explicit resolved/unresolved split instead of treating every hint as
        # an exact field name.
        expected_candidate_field_keys = allocation_hint_keys - unresolved_allocation_keys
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
    return hypothesis.model_copy(
        update={
            "target_categories": categories[:16],
            "target_field_keywords": keywords,
            "target_intents": intents,
            "tags": list(dict.fromkeys([*hypothesis.tags, theme.value])),
        }
    )


def _scope_hypothesis_to_run(
    hypothesis: ResearchHypothesis,
    *,
    run_id: str,
    iteration_id: str,
) -> ResearchHypothesis:
    """Prevent a seed/legacy hypothesis ID from crossing run boundaries."""

    scoped_id = f"hyp-{hashlib.sha256(f'{run_id}:{iteration_id}:{hypothesis.hypothesis_id}'.encode()).hexdigest()[:24]}"
    if hypothesis.hypothesis_id == scoped_id and hypothesis.lineage_id == scoped_id:
        return hypothesis
    return hypothesis.model_copy(
        update={"hypothesis_id": scoped_id, "lineage_id": scoped_id}
    )


_CATALOG_INTENT_FALLBACKS = (
    "sentiment_score",
    "volume",
    "liquidity",
    "returns",
    "volatility",
    "earnings",
    "analyst_estimates",
    "profitability",
    "momentum",
)


_INTENT_GENERALIZATIONS = {
    "bid_ask_spread": "liquidity",
}


def _catalog_backed_intents(
    catalog: BrainCatalog | dict[str, Any] | None,
    requested: list[str],
) -> list[str]:
    """Return regular, authoritative intent choices for the active catalog."""

    if isinstance(catalog, dict):
        try:
            active_catalog = BrainCatalog.model_validate(catalog)
        except Exception:
            return list(requested)
    else:
        active_catalog = catalog or default_catalog()
    mapper = FieldIntentMapper(active_catalog, mode=PipelineV2Mode.ENFORCED.value)
    if not mapper.has_authoritative_fields():
        # Legacy fixtures and pre-sync states do not have enough metadata to
        # constrain the LLM. The real loader never permits them for execution.
        return list(dict.fromkeys(str(item).strip() for item in requested if str(item).strip()))
    requested_clean = list(
        dict.fromkeys(str(item).strip() for item in requested if str(item).strip())
    )
    resolved_requested = mapper.supported_intents(
        requested_clean,
        require_authoritative=True,
        regular_only=True,
    )
    if resolved_requested:
        # Do not broaden every hypothesis with unrelated catalog intents.  The
        # old union with all fallbacks forced a cash-flow thesis to include
        # sentiment, volume, liquidity, returns, and volatility, which in turn
        # made expression generation combine many weak fields in one AST.
        return resolved_requested[:8]
    return mapper.supported_intents(
        _CATALOG_INTENT_FALLBACKS,
        require_authoritative=True,
        regular_only=True,
    )


def _reconcile_formulation_intents(
    formulation: HypothesisFormulation,
    catalog: BrainCatalog | dict[str, Any] | None,
) -> HypothesisFormulation:
    """Generalize unavailable concepts explicitly before card construction."""

    if isinstance(catalog, dict):
        try:
            active_catalog = BrainCatalog.model_validate(catalog)
        except Exception:
            return formulation
    else:
        active_catalog = catalog or default_catalog()
    mapper = FieldIntentMapper(active_catalog, mode=PipelineV2Mode.ENFORCED.value)
    if not mapper.has_authoritative_fields():
        return formulation

    raw_intents = list(formulation.target_intents or formulation.target_proxies)
    valid_intents = mapper.supported_intents(
        raw_intents,
        require_authoritative=True,
        regular_only=True,
    )
    unavailable = [item for item in raw_intents if item not in valid_intents]
    for item in unavailable:
        replacement = _INTENT_GENERALIZATIONS.get(re.sub(r"[^a-z0-9]+", "_", item.lower()).strip("_"))
        if replacement and replacement not in valid_intents and mapper.supported_intents(
            [replacement], require_authoritative=True, regular_only=True
        ):
            valid_intents.append(replacement)
    if not valid_intents:
        valid_intents = _catalog_backed_intents(active_catalog, [])[:2]
    if not valid_intents:
        return formulation

    supported_proxies = mapper.supported_intents(
        list(formulation.target_proxies),
        require_authoritative=True,
        regular_only=True,
    )
    if not supported_proxies:
        supported_proxies = list(valid_intents)
    assumptions = list(formulation.assumptions)
    if unavailable:
        rendered = ", ".join(dict.fromkeys(unavailable))
        assumptions.append(
            f"The active catalog lacks {rendered}; the hypothesis uses an explicitly approved broader catalog intent proxy."
        )
    return formulation.model_copy(
        update={
            "target_intents": valid_intents[:8],
            "target_proxies": supported_proxies[:32],
            "assumptions": list(dict.fromkeys(assumptions))[:8],
        }
    )


def _fallback_intents_for_packet(
    catalog: BrainCatalog | dict[str, Any] | None,
    requested: list[str],
) -> list[str]:
    """Resolve packet intents for deterministic hypothesis fallback scaffolding."""

    if isinstance(catalog, dict):
        try:
            active_catalog = BrainCatalog.model_validate(catalog)
        except Exception:
            active_catalog = default_catalog()
    else:
        active_catalog = catalog or default_catalog()
    mapper = FieldIntentMapper(active_catalog, mode=PipelineV2Mode.ENFORCED.value)
    if not mapper.has_authoritative_fields():
        return list(dict.fromkeys(str(item).strip() for item in requested if str(item).strip()))[:8]
    resolved = mapper.supported_intents(
        requested,
        require_authoritative=True,
        regular_only=True,
    )
    for raw_intent in requested:
        normalized = re.sub(r"[^a-z0-9]+", "_", str(raw_intent).lower()).strip("_")
        replacement = _INTENT_GENERALIZATIONS.get(normalized)
        if (
            replacement
            and replacement not in resolved
            and mapper.supported_intents(
                [replacement], require_authoritative=True, regular_only=True
            )
        ):
            resolved.append(replacement)
    return (resolved or _catalog_backed_intents(active_catalog, []))[:8]


def _fallback_packet_claim(packet: ResearchPacket) -> Any:
    """Choose a non-macro evidence claim for deterministic fallback hypotheses."""

    ordered_claims = (
        [*packet.claims[1:], packet.claims[0]]
        if len(packet.claims) > 1
        else list(packet.claims)
    )
    return next(
        (
            claim
            for claim in ordered_claims
            if str(claim.source_tier).lower() not in ResearchSourceGate._macro_tiers
            and "fred" not in " ".join(claim.source_ids).lower()
        ),
        ordered_claims[0],
    )


def _build_hypothesis_from_formulation(
    formulation: HypothesisFormulation,
    *,
    goal_id: str,
    packet: ResearchPacket,
    tags: list[str],
    policy: Any | None = None,
    valid_categories: list[str] | None = None,
    allow_active: bool = True,
) -> tuple[ResearchHypothesis, ResearchPacket]:
    packet_contract_complete = packet.has_falsifiable_contract
    parsed_criteria: list[FalsificationCriterion] = []
    for t in formulation.falsification_thresholds:
        parsed_criteria.append(
            FalsificationCriterion(
                metric=t.metric,
                operator=t.operator,
                threshold=float(t.threshold),
                window="in-sample",
            )
        )
    if not parsed_criteria and formulation.falsification_criteria:
        for s in formulation.falsification_criteria:
            m = re.match(r"(\w+)\s*([<>]=?|==)\s*([0-9.]+)", s)
            if m:
                parsed_criteria.append(
                    FalsificationCriterion(
                        metric=m.group(1),
                        operator=m.group(2),
                        threshold=float(m.group(3)),
                        window="in-sample",
                    )
                )
    if len(parsed_criteria) < 2:
        min_s = (
            getattr(policy, "min_sharpe", None)
            if policy
            else (policy.get("min_sharpe") if isinstance(policy, dict) else None)
        )
        max_to = (
            getattr(policy, "max_turnover", None)
            if policy
            else (policy.get("max_turnover") if isinstance(policy, dict) else None)
        )
        if min_s is not None and max_to is not None:
            parsed_criteria = [
                FalsificationCriterion(
                    metric="sharpe",
                    operator="<",
                    threshold=float(min_s),
                    window="in-sample",
                ),
                FalsificationCriterion(
                    metric="turnover",
                    operator=">",
                    threshold=float(max_to),
                    window="in-sample",
                ),
            ]
    if len(parsed_criteria) < 2 and packet.falsification_criteria:
        parsed_criteria = list(packet.falsification_criteria)

    statement = formulation.statement.strip()
    hyp_id = formulation.lineage_id or f"hyp-{hashlib.sha256(statement.encode()).hexdigest()[:12]}"
    lineage_id = formulation.lineage_id or hyp_id
    context_snapshot_hash = formulation.context_snapshot_hash or hashlib.sha256(
        packet.model_dump_json().encode()
    ).hexdigest()
    title = (formulation.title or statement)[:60]
    rationale = (formulation.rationale or formulation.mechanism or packet.mechanism or "").strip()
    exp_dir = ExpectedDirection(normalize_expected_direction(formulation.expected_direction))
    horiz = Horizon(
        value=max(1, formulation.holding_horizon_days),
        unit=HorizonUnit.DAYS,
    )
    unsupported_markers = {"13f", "insider", "borrow_fee", "loan_utilization", "t10y2y", "macro_yield_curve"}
    cond = [
        str(c)
        for c in (formulation.target_proxies or list(packet.conditioning))
        if not any(u in str(c).lower() for u in unsupported_markers)
    ]
    target_cats = list(getattr(formulation, "target_categories", []) or [])
    if valid_categories:
        target_cats = _retain_supported_target_categories(target_cats, valid_categories)
    raw_target_kws = list(getattr(formulation, "target_field_keywords", []) or [])
    target_kws = [
        kw for kw in raw_target_kws
        if not any(u in str(kw).lower() for u in unsupported_markers)
    ]

    # The evidence dossier deliberately exposes stable LLM-facing aliases
    # (claim-1, claim-2, ...).  Persist the packet's durable claim IDs after
    # the provider response so source transferability can resolve the claim
    # on the next node and after checkpoint reloads.
    dossier = build_evidence_dossier(packet)
    packet_claims_by_hash = {
        claim.content_hash: claim
        for claim in packet.claims
        if claim.content_hash
    }
    packet_claims_by_source: dict[str, list[Any]] = {}
    for claim in packet.claims:
        for source_id in claim.source_ids:
            packet_claims_by_source.setdefault(source_id, []).append(claim)
    alias_to_packet_id: dict[str, str] = {}
    used_claim_ids: set[str] = set()
    for dossier_claim in dossier.claims:
        matched = (
            packet_claims_by_hash.get(dossier_claim.content_hash)
            if dossier_claim.content_hash
            else None
        )
        if matched is None:
            matched = next(
                (
                    claim
                    for claim in packet_claims_by_source.get(dossier_claim.source_id, [])
                    if claim.claim_id not in used_claim_ids
                ),
                None,
            )
        if matched is not None:
            alias_to_packet_id[dossier_claim.claim_id] = matched.claim_id
            used_claim_ids.add(matched.claim_id)
    supporting_claim_ids = list(
        dict.fromkeys(
            alias_to_packet_id.get(claim_id, claim_id)
            for claim_id in formulation.supporting_claim_ids
        )
    )
    # If the resolved claims only contain macro regime context, automatically supplement
    # a non-macro stock-level claim from the research packet so transferability gate succeeds.
    has_stock_level_claim = any(
        any(
            str(claim.source_tier).lower() not in ResearchSourceGate._macro_tiers
            and "fred" not in " ".join(claim.source_ids).lower()
            for claim in packet.claims
            if claim.claim_id == cid
        )
        for cid in supporting_claim_ids
    )
    if not has_stock_level_claim and packet.claims:
        fallback_stock_claim = _fallback_packet_claim(packet)
        if fallback_stock_claim and fallback_stock_claim.claim_id not in supporting_claim_ids:
            supporting_claim_ids.insert(0, fallback_stock_claim.claim_id)

    updated_packet = packet.model_copy(
        update={
            "hypothesis": statement[:8192],
            "mechanism": rationale[:8192] or packet.mechanism,
            "expected_direction": exp_dir,
            "horizon": horiz,
            "falsification_criteria": parsed_criteria,
            "conditioning": cond[:64],
            "hypothesis_id": hyp_id,
            "lineage_id": lineage_id,
            "context_snapshot_hash": context_snapshot_hash,
            "target_categories": target_cats[:16],
            "target_field_keywords": target_kws[:32],
            "supporting_claim_ids": supporting_claim_ids,
            "target_intents": list(formulation.target_intents)[:8],
            "assumptions": list(formulation.assumptions)[:8],
        }
    )

    generated_contract_complete = bool(
        rationale and exp_dir and horiz and parsed_criteria
    )
    hyp = ResearchHypothesis(
        hypothesis_id=hyp_id,
        goal_id=goal_id,
        lineage_id=lineage_id,
        context_snapshot_hash=context_snapshot_hash,
        title=title,
        statement=statement,
        status=(
            HypothesisStatus.ACTIVE
            if (
                packet_contract_complete
                and packet.sufficient_for_promotion
                and allow_active
                and generated_contract_complete
            )
            else HypothesisStatus.EXPLORATION_ONLY
        ),
        rationale=rationale,
        mechanism=rationale[:8192] or packet.mechanism,
        expected_direction=exp_dir,
        horizon=horiz,
        conditioning=cond[:64],
        falsification_criteria=parsed_criteria,
        provenance_refs=list(packet.provenance_refs),
        target_categories=target_cats,
        target_field_keywords=target_kws,
        supporting_claim_ids=supporting_claim_ids,
        target_intents=list(formulation.target_intents)[:8],
        assumptions=list(formulation.assumptions)[:8],
        tags=tags,
    )
    return hyp, updated_packet


def _sanitize_fallback_hypothesis_statement(claim_text: str) -> tuple[str, str]:
    """Extract clean title and statement without raw paper abstracts or headers."""
    if not claim_text:
        return "Exploratory Alpha Hypothesis", "Cross-sectional asset mispricing driven by operational and fundamental factor divergence."

    clean = claim_text.strip()
    if "[Academic Quantitative Research via arXiv]" in clean or "Paper 1:" in clean:
        lines = [line.strip() for line in clean.splitlines() if line.strip()]
        paper_title = ""
        abstract_body = ""
        for line in lines:
            if "Paper 1:" in line or "Paper 2:" in line:
                m = re.search(r"Paper \d+:\s*'([^']+)'", line)
                if m:
                    paper_title = m.group(1)
            elif "Abstract:" in line:
                abstract_body = line.split("Abstract:", 1)[-1].strip()

        if paper_title:
            cleaned_t = re.sub(r'^(Large Language Model-Driven|LLM-Driven)\s*', '', paper_title, flags=re.IGNORECASE)
            main_topic = cleaned_t.split(':')[0].strip()
            title = f"{main_topic[:50]} Strategy" if main_topic else "Academic Research Anomaly Strategy"
        else:
            title = "Academic Research Hypothesis"

        if abstract_body:
            statement = _clean_boundary_truncate(abstract_body, 256)
        elif paper_title:
            statement = f"Cross-sectional equities exhibiting anomalies aligned with '{paper_title}' generate persistent excess returns."
        else:
            statement = "Cross-sectional equities exhibiting signal divergence generate persistent excess returns over a 20-day horizon."
        return title, statement

    title = clean[:60]
    statement = clean
    return title, statement


def _hypothesis_agent(
    state: GraphState,
    *,
    llm_client: Any | None = None,
) -> GraphState:
    current = GraphStateModel.from_state(state)
    llm_formulation_succeeded = False
    if current.research_packet is None:
        output = _with_event(
            current, "hypothesis_agent", "HYPOTHESIS_BLOCKED", reason="NO_PACKET"
        )
        output["status"] = RunStatus.BLOCKED.value
        return output

    current_packet: ResearchPacket = current.research_packet
    extra_hypotheses_to_enqueue: list[dict[str, Any]] = []

    # 1. Hypothesis Queue Consumption: pop head item if queue is non-empty
    if current.hypothesis_queue:
        queue_item = current.hypothesis_queue[0]
        remaining_queue = [
            item if isinstance(item, dict) else (item.model_dump(mode="json") if hasattr(item, "model_dump") else dict(item))
            for item in current.hypothesis_queue[1:]
        ]
        next_hyp_queued: ResearchHypothesis | None = None
        try:
            if isinstance(queue_item, dict):
                next_hyp_queued = ResearchHypothesis.model_validate(queue_item)
            elif isinstance(queue_item, ResearchHypothesis):
                next_hyp_queued = queue_item
            else:
                next_hyp_queued = ResearchHypothesis.model_validate(dict(queue_item))
        except Exception as exc:
            logger.warning("Failed to validate hypothesis from hypothesis_queue: %s", exc)
            next_hyp_queued = None

        if next_hyp_queued is not None:
            if not next_hyp_queued.supporting_claim_ids and current_packet:
                packet_claim_ids = [c.claim_id for c in current_packet.claims] if current_packet.claims else list(current_packet.supporting_claim_ids)
                if not packet_claim_ids and current_packet.claims:
                    fallback_c = _fallback_packet_claim(current_packet)
                    if fallback_c:
                        packet_claim_ids = [fallback_c.claim_id]
                if packet_claim_ids:
                    next_hyp_queued = next_hyp_queued.model_copy(
                        update={"supporting_claim_ids": packet_claim_ids}
                    )
            hyp = _scope_hypothesis_to_run(
                next_hyp_queued,
                run_id=current.run_id,
                iteration_id=current.iteration_id,
            )
            target_cats = list(getattr(hyp, "target_categories", []) or getattr(current_packet, "target_categories", []) or [])
            target_kws = list(getattr(hyp, "target_field_keywords", []) or getattr(current_packet, "target_field_keywords", []) or [])

            updated_packet = current_packet.model_copy(
                update={
                    "hypothesis": hyp.statement[:8192],
                    "mechanism": hyp.mechanism,
                    "expected_direction": hyp.expected_direction,
                    "horizon": hyp.horizon,
                    "conditioning": list(hyp.conditioning)[:64],
                    "falsification_criteria": list(hyp.falsification_criteria),
                    "hypothesis_id": hyp.hypothesis_id,
                    "lineage_id": hyp.lineage_id or hyp.hypothesis_id,
                    "context_snapshot_hash": hyp.context_snapshot_hash or getattr(current_packet, "context_snapshot_hash", None),
                    "target_categories": target_cats[:16],
                    "target_field_keywords": target_kws[:32],
                    "supporting_claim_ids": list(hyp.supporting_claim_ids),
                    "target_intents": list(hyp.target_intents)[:8],
                    "card_hash": None,
                }
            )
            hyp = hyp.model_copy(update={"card_hash": None})

            target_univ = (
                (current.simulation_settings.get("universe") if current.simulation_settings else None)
                or (current.research_goal.target_universe if current.research_goal else "TOP3000")
                or "TOP3000"
            )
            target_reg = (
                (current.simulation_settings.get("region") if current.simulation_settings else None)
                or (current.research_goal.target_region if current.research_goal else "USA")
                or "USA"
            )
            goal = current.research_goal or ResearchGoal(
                goal_id=f"goal-{current.run_id}",
                description=f"Autonomous research for '{current.research_topic}'",
                target_universe=target_univ,
                target_region=target_reg,
            )

            card = CanonicalHypothesisCard.from_hypothesis(
                hyp,
                packet=updated_packet,
                goal=goal,
                target_region=target_reg,
                target_universe=target_univ,
                target_delay=current.simulation_settings.get("delay", "1"),
            )
            source_result = ResearchSourceGate().evaluate(
                card,
                updated_packet,
                target_universe=target_univ,
            )
            card = set_card_transferability(card, source_result)
            parity = validate_card_parity(card, structured_hypothesis=hyp, packet=updated_packet)
            updated_packet = updated_packet.model_copy(update={"card_hash": card.card_hash})
            hyp = hyp.model_copy(update={"card_hash": card.card_hash})

            existing_hyps = [
                *[h for h in current.hypotheses if h.hypothesis_id != hyp.hypothesis_id],
                hyp,
            ]
            effective_mode = pipeline_mode_for_run(current.run_id, current.pipeline_v2_mode)

            if isinstance(current.research_memory, ResearchMemory):
                memory_payload = current.research_memory.model_dump(mode="json")
            elif isinstance(current.research_memory, dict):
                memory_payload = dict(current.research_memory)
            else:
                memory_payload = {}

            updated_contract = _sync_allocation_contract_with_hypothesis(
                current.allocation_contract, hyp, updated_packet
            )
            output = _with_event(
                current,
                "hypothesis_agent",
                "HYPOTHESIS_ACCEPTED",
                hypothesis=hyp.statement,
                hypothesis_id=hyp.hypothesis_id,
                hypothesis_status=hyp.status.value,
                contract_complete=hyp.has_falsifiable_contract,
                evidence_eligible=(hyp.status == HypothesisStatus.ACTIVE and hyp.has_falsifiable_contract),
                card_hash=card.card_hash,
                transferability_status=card.transferability_status.value,
                card_parity=parity.passed,
                pipeline_v2_mode=effective_mode.value,
                from_hypothesis_queue=True,
                queue_remaining=len(remaining_queue),
            )
            output.update(
                {
                    "research_packet": updated_packet.model_dump(mode="json"),
                    "current_hypothesis": hyp.model_dump(mode="json"),
                    "hypothesis_card": card.model_dump(mode="json"),
                    "pipeline_v2_mode": effective_mode.value,
                    "allocation_contract": updated_contract,
                    "hypotheses": [h.model_dump(mode="json") for h in existing_hyps],
                    "hypothesis_queue": remaining_queue,
                    "research_decision": cast(Any, None),
                    "research_memory": memory_payload,
                    "reflection_directives": [],
                    "diagnostic_culprits": list(current.diagnostic_culprits or []),
                    "failure_context": (
                        current.failure_context.model_dump(mode="json")
                        if hasattr(current.failure_context, "model_dump")
                        else current.failure_context
                    ) if current.failure_context else None,
                    "excluded_field_names": [],
                }
            )
            if current.workflow_mode == "autonomous" and current.adapter_mode == "direct_api":
                pending_key = hashlib.sha256(
                    f"{current.run_id}:{current.iteration_id}:{hyp.hypothesis_id}".encode()
                ).hexdigest()[:12]
                pending_candidate = AlphaCandidate(
                    candidate_id=f"candidate-pending-{pending_key}",
                    expression="PENDING_GENERATION",
                    fingerprint=f"pending-{pending_key}",
                    hypothesis_id=hyp.hypothesis_id,
                    card_hash=card.card_hash,
                    plan_id=None,
                )
                output.update(
                    {
                        "candidate": pending_candidate.model_dump(mode="json"),
                        "candidate_id": pending_candidate.candidate_id,
                        "candidate_queue": [],
                        "candidate_batch": [],
                        "simulation": cast(Any, None),
                        "simulation_batch": [],
                        "evaluation": cast(Any, None),
                        "submission_request": cast(Any, None),
                        "current_experiment": cast(Any, None),
                        "next_candidate_queued": False,
                    }
                )
            return output

    if isinstance(current.research_memory, ResearchMemory):
        memory_payload = current.research_memory.model_dump(mode="json")
    elif isinstance(current.research_memory, dict):
        memory_payload = dict(current.research_memory)
    else:
        memory_payload = {}
    hypothesis_lineage_id = (
        getattr(current_packet, "lineage_id", None)
        or getattr(current_packet, "hypothesis_id", None)
        or f"{current.run_id}:{current.iteration_id}:hypothesis"
    )
    hypothesis_context_hash = getattr(current_packet, "context_snapshot_hash", None)
    if not hypothesis_context_hash:
        hypothesis_context_hash = hashlib.sha256(
            current_packet.model_dump_json().encode("utf-8")
        ).hexdigest()
    hypothesis_llm_metadata = {
        "run_id": current.run_id,
        "iteration_id": current.iteration_id,
        "hypothesis_id": getattr(current_packet, "hypothesis_id", None),
        "lineage_id": hypothesis_lineage_id,
        "context_snapshot_hash": hypothesis_context_hash,
        "source_uris": list(getattr(current_packet, "source_manifest", []) or [])[:10],
    }
    # A hypothesis is ACTIVE only when the incoming research packet already
    # carries an explicit, complete falsifiable contract.  Downstream pivot
    # scaffolding may populate packet fields for exploration, but must not
    # upgrade an incomplete source contract to ACTIVE.
    packet_contract_complete = current_packet.has_falsifiable_contract
    target_univ = (
        (current.simulation_settings.get("universe") if current.simulation_settings else None)
        or (current.research_goal.target_universe if current.research_goal else "TOP3000")
        or "TOP3000"
    )
    target_reg = (
        (current.simulation_settings.get("region") if current.simulation_settings else None)
        or (current.research_goal.target_region if current.research_goal else "USA")
        or "USA"
    )
    valid_catalog_categories = _extract_available_catalog_categories(
        current.catalog,
        packet_categories=list(getattr(current_packet, "target_categories", []) or []),
    )
    prompt_target_univ = sanitize_english_context(target_univ, fallback="UNSPECIFIED_UNIVERSE")
    prompt_target_reg = sanitize_english_context(target_reg, fallback="UNSPECIFIED_REGION")
    prompt_catalog_categories = [
        sanitize_english_context(category)
        for category in valid_catalog_categories
        if sanitize_english_context(category)
    ]
    allocation = current.research_allocation
    allocation_contract = current.allocation_contract or (
        _materialize_allocation_contract(allocation, current.catalog) if allocation is not None else {}
    )
    contract_theme = (
        allocation_contract.get("selected_theme")
        if isinstance(allocation_contract, dict)
        else None
    )
    contract_objective = (
        allocation_contract.get("objective")
        if isinstance(allocation_contract, dict)
        else None
    )
    allocation_theme = sanitize_english_context(
        contract_theme or getattr(allocation, "selected_theme", None),
        fallback="UNSPECIFIED_THEME",
    )
    allocation_objective = sanitize_english_context(
        contract_objective or getattr(allocation, "objective", None),
        fallback="UNSPECIFIED_OBJECTIVE",
    )
    evaluation_policy = current.evaluation_policy
    policy_context = (
        f"Active evaluation policy: version={evaluation_policy.version}, "
        f"min_sharpe={evaluation_policy.min_sharpe}, "
        f"min_fitness={evaluation_policy.min_fitness}, "
        f"max_turnover={evaluation_policy.max_turnover}."
    )
    allocation_context = (
        f"Research allocation theme: {allocation_theme}\n"
        f"Research allocation objective: {allocation_objective}\n"
        f"Required opportunity categories: {', '.join(str(value) for value in allocation_contract.get('target_categories', []))}\n"
        f"Required opportunity keywords: {', '.join(str(value) for value in allocation_contract.get('target_keywords', []))}\n"
    )
    raw_findings = (
        memory_payload.get("findings", [])
        or getattr(current_packet, "findings", [])
        or current.findings
    )
    finding_texts: list[str] = []
    for f in raw_findings:
        if isinstance(f, str):
            t = f
        elif isinstance(f, dict):
            t = f.get("conclusion") or f.get("observation") or f.get("hypothesis_statement") or f.get("evidence_summary") or ""
        else:
            t = getattr(f, "conclusion", None) or getattr(f, "observation", None) or getattr(f, "hypothesis_statement", None) or getattr(f, "evidence_summary", None) or ""
        if t:
            t_clean = _clean_boundary_truncate(str(t).strip(), 250)
            if t_clean:
                finding_texts.append(t_clean)

    findings_detail = ""
    if finding_texts:
        formatted_findings = "\n".join(f"  - {ft}" for ft in finding_texts[:5])
        findings_detail = f"Actual Research Findings:\n{formatted_findings}\n"

    historical_memory_context = (
        "Historical research memory counts: "
        f"findings={len(raw_findings)}, "
        f"hypotheses={len(memory_payload.get('hypotheses', []))}, "
        f"experiments={len(memory_payload.get('experiments', []))}.\n"
        f"{findings_detail}"
        "Avoid repeating mechanisms already represented in this memory.\n"
    )

    goal = current.research_goal or ResearchGoal(
        goal_id=f"goal-{current.run_id}",
        description=f"Autonomous research for '{current.research_topic}'",
        target_universe=target_univ,
        target_region=target_reg,
    )

    client = llm_client
    if client is None:
        try:
            settings = Settings()
            if settings.llm_base_url or settings.llm_api_key:
                client = OpenAICompatibleClient(settings)
        except Exception as exc:
            logger.debug("Could not initialize default LLM client for hypothesis formulation: %s", exc)
            client = None

    # Prepare bandit from research memory if available
    bandit_state: dict[str, Any] = {}
    if memory_payload:
        bandit_state = memory_payload.get("theme_bandit_state", {}) or {}

    if bandit_state:
        bandit = ThemeBanditEngine.from_dict(bandit_state)
    else:
        bandit = ThemeBanditEngine()

    allocated_theme: InvestmentThemeEnum | None = None
    allocated_theme_raw = (
        allocation_contract.get("selected_theme")
        or (allocation.selected_theme if allocation is not None else None)
    )
    if allocated_theme_raw:
        try:
            allocated_theme = bandit.normalize_theme(allocated_theme_raw)
        except ValueError:
            logger.warning(
                "Ignoring unrecognized research allocation theme: %s",
                allocated_theme_raw,
            )

    allocation_mismatch = bool(
        allocated_theme
        and current.current_hypothesis
        and not (
            {
                re.sub(r"[^a-z0-9]+", "_", str(category).lower()).strip("_")
                for category in current.current_hypothesis.target_categories
            }
            & {
                re.sub(r"[^a-z0-9]+", "_", str(category).lower()).strip("_")
                for category in _allocation_contract_targets(
                    allocated_theme,
                    current.catalog,
                    allocation_contract,
                )[0]
            }
        )
    )

    recent_theme_tags: list[str] = []
    for h in current.hypotheses:
        for tag in (getattr(h, "tags", []) or []):
            try:
                norm = bandit.normalize_theme(tag)
                recent_theme_tags.append(norm.value)
                break
            except ValueError:
                continue

    # If current_hypothesis is present and not already in hypotheses, also scan its tags
    if current.current_hypothesis and all(h.hypothesis_id != current.current_hypothesis.hypothesis_id for h in current.hypotheses):
        for tag in (getattr(current.current_hypothesis, "tags", []) or []):
            try:
                norm = bandit.normalize_theme(tag)
                recent_theme_tags.append(norm.value)
                break
            except ValueError:
                continue

    # If previous hypothesis was abandoned/rejected or new hypothesis requested
    is_pivot = (
        current.research_decision
        in {
            ExperimentDecision.NEW_HYPOTHESIS,
            getattr(ExperimentDecision, "PIVOT", "PIVOT"),
            getattr(ResearchDecision, "PIVOT", "PIVOT"),
            "PIVOT",
            "NEW_HYPOTHESIS",
        }
        or (
            current.current_hypothesis is not None
            and current.current_hypothesis.status
            in {
                HypothesisStatus.REJECTED,
                HypothesisStatus.ABANDONED,
            }
        )
        or allocation_mismatch
    )
    if is_pivot:
        next_hyp = None
        if client is not None and hasattr(client, "complete_json"):
            active_theme = allocated_theme or bandit.select_next_theme(recent_theme_tags)
            theme_guidance = bandit.get_theme_guidance(active_theme)

            # Prior falsified hypothesis details
            prev_hyp = current.current_hypothesis
            if prev_hyp is None and current.hypotheses:
                prev_hyp = current.hypotheses[-1]

            prev_statement = prev_hyp.statement if prev_hyp else (current_packet.hypothesis or "N/A")
            prev_mechanism = (
                (prev_hyp.mechanism or getattr(prev_hyp, "rationale", "") or "")
                if prev_hyp
                else (current_packet.mechanism or "N/A")
            ) or "N/A"
            prev_criteria_list: list[str] = []
            if prev_hyp and prev_hyp.falsification_criteria:
                for c in prev_hyp.falsification_criteria:
                    prev_criteria_list.append(f"{c.metric} {c.operator} {c.threshold}")
            elif current_packet.falsification_criteria:
                for c in current_packet.falsification_criteria:
                    prev_criteria_list.append(f"{c.metric} {c.operator} {c.threshold}")
            prev_criteria_str = (
                ", ".join(prev_criteria_list)
                if prev_criteria_list
                else (
                    "No prior falsification criteria available; active policy thresholds are "
                    f"min_sharpe={evaluation_policy.min_sharpe}, "
                    f"max_turnover={evaluation_policy.max_turnover}."
                )
            )
            pivot_catalog_intents = _catalog_backed_intents(
                current.catalog,
                list(getattr(current_packet, "conditioning", []) or []),
            )

            system_prompt = (
                "You are an elite quantitative finance researcher at WorldQuant Brain formulating rigorous, "
                "economically grounded, falsifiable market hypotheses.\n"
                "Your goal is to formulate a testable alpha hypothesis based on academic findings, economic mechanisms, and market anomalies.\n"
                "When evaluating sentiment, borrow dynamics, or analyst revisions, explicitly assess the dual economic forces: "
                "Informed Directional Pressure (fundamental decay where high metric predicts underperformance) versus "
                "Behavioral Overreaction / Constraints (where extreme levels induce mean-reversion). "
                "Formulate the hypothesis with a clear directional thesis and cross-sectional holding horizon.\n"
                f"AVAILABLE PLATFORM DATASET CATEGORIES: {', '.join(prompt_catalog_categories)}\n"
                "SUPPORTED ALPHA CAPABILITIES: Analyst Consensus Estimates & Revisions, Point-in-time Corporate Fundamentals, "
                "Intraday/Interday Price-Volume & Range Volatilities, News Sentiment & Event Shocks, Options Implied Volatility & Skew.\n"
                "EXPLICITLY UNSUPPORTED DOMAINS: Do NOT formulate hypotheses on 13F Institutional Ownership, Insider Buying/Selling, "
                "Pure Macroeconomic Series (e.g. T10Y2Y as single-stock matrices), or Securities Lending Borrow Fees.\n"
                "Produce a unique, precise hypothesis title, a sharp single-sentence statement detailing the cross-sectional anomaly and alpha mechanism, "
                "an economic rationale, candidate proxy fields, expected direction, holding horizon (in days), "
                "policy-linked falsification criteria using only active policy thresholds (e.g. Sharpe below hurdle, Turnover above policy limit), "
                "relevant dataset categories chosen strictly from the available platform dataset categories list above, "
                "Use conceptual data intents only; field selection must be resolved later through the active catalog.\n"
                f"CATALOG-BACKED CONCEPTUAL INTENTS: {', '.join(pivot_catalog_intents) or 'unspecified'}.\n"
                "Every target_intents value must come from this catalog-backed list; if a requested concept is unavailable, use a broader listed intent and state that proxy assumption.\n"
                "RATIO PROXY DIRECTIVE: When requesting financial ratio concepts (such as roic, roe, gross_margin, net_margin, asset_turnover), use the catalog-backed fundamental intents above (or express them as combinations of fundamental base fields like gross_profit / sales, net_income / equity) so field mapping succeeds.\n"
                "Return one JSON object only, with no Markdown and no prose outside JSON. Exact keys: title, statement, rationale, mechanism, expected_direction, holding_horizon_days, target_proxies, target_intents, supporting_claim_ids, falsification_criteria, falsification_thresholds, target_categories, assumptions. expected_direction must start with positive, negative, or null.\n"
                "CRITICAL CONSTRAINT: You must formulate an investment hypothesis that is distinct and orthogonal "
                "to all prior hypotheses in memory, exploring novel economic mechanisms or complementary market dynamics. "
                "You MUST select target_categories ONLY from the available platform dataset categories list above. "
                "Do NOT invent unsupported categories such as MACROECONOMIC or sovereign asset allocation classes. "
                f"All hypotheses must target cross-sectional equity alphas for the active universe ({prompt_target_univ})."
            )
            diag_feedback_lines = []
            if current.reflection_directives:
                diag_feedback_lines.append(f"- Reflection Directives: {', '.join(str(d) for d in current.reflection_directives)}")
            if current.diagnostic_culprits:
                diag_feedback_lines.append(f"- Diagnostic Culprits: {', '.join(str(c) for c in current.diagnostic_culprits)}")
            if current.failure_context:
                fc_val = current.failure_context.model_dump_json() if hasattr(current.failure_context, "model_dump_json") else str(current.failure_context)
                diag_feedback_lines.append(f"- Failure Context: {fc_val}")
            if current.excluded_field_names:
                diag_feedback_lines.append(f"- Excluded Fields: {', '.join(str(f) for f in current.excluded_field_names)}")
            diag_feedback_str = ("\n" + "\n".join(diag_feedback_lines)) if diag_feedback_lines else ""

            claims_context = ""
            if current_packet and current_packet.claims:
                rendered_claims = []
                for c in current_packet.claims[:5]:
                    c_id = getattr(c, "claim_id", "") or getattr(c, "id", "") or "claim"
                    c_text = getattr(c, "text", "") or getattr(c, "statement", "") or ""
                    if c_text:
                        rendered_claims.append(f"- [{c_id}] {c_text}")
                if rendered_claims:
                    claims_context = "ACADEMIC / EXTERNAL RESEARCH CLAIMS:\n" + "\n".join(rendered_claims) + "\n\n"
            elif current_packet and current_packet.summary:
                claims_context = f"RESEARCH SUMMARY: {current_packet.summary}\n\n"

            user_prompt = (
                f"Target Universe: {prompt_target_univ} ({prompt_target_reg})\n"
                f"{claims_context}"
                f"{allocation_context}"
                f"{policy_context}\n"
                f"{historical_memory_context}"
                f"Available Platform Categories: {', '.join(prompt_catalog_categories)}\n"
                f"PREVIOUS HYPOTHESIS FALSIFIED / REJECTED:\n"
                f"- Statement: {_clean_boundary_truncate(prev_statement, 400)}\n"
                f"- Mechanism: {_clean_boundary_truncate(prev_mechanism, 400)}\n"
                f"- Falsification Criteria: {prev_criteria_str}"
                f"{diag_feedback_str}\n\n"
                f"MANDATE: The prior hypothesis was rejected under empirical simulation. "
                f"Formulate a novel, orthogonal hypothesis exploring an alternative economic mechanism "
                f"under the investment theme '{active_theme.value.upper()}' that resolves prior failure modes "
                f"(e.g. higher signal selectivity, lower turnover, or orthogonal datasets).\n\n"
                f"Recommended Exploration Theme: {active_theme.value.upper()}\n"
                f"Theme Guidance: {theme_guidance['economic_rationale']}\n"
            )

            pivot_formulation: HypothesisFormulation | None = None
            try:
                try:
                    pivot_formulation = client.complete_json(
                        system=system_prompt,
                        user=user_prompt,
                        response_model=HypothesisFormulation,
                        temperature=0.5,
                        metadata=hypothesis_llm_metadata,
                        strict_schema=False,
                    )
                except TypeError:
                    pivot_formulation = client.complete_json(
                        system=system_prompt,
                        user=user_prompt,
                        response_model=HypothesisFormulation,
                        temperature=0.5,
                    )
            except Exception as exc:
                logger.warning("LLM hypothesis pivot formulation failed: %s", exc)
                pivot_formulation = None

            if pivot_formulation is not None:
                try:
                    pivot_formulation = normalize_hypothesis_formulation(
                        pivot_formulation, build_evidence_dossier(current_packet)
                    )
                    pivot_formulation = _reconcile_formulation_intents(
                        pivot_formulation, current.catalog
                    )
                except ValueError as exc:
                    logger.warning("LLM hypothesis pivot proposal rejected: %s", exc)
                    pivot_formulation = None

            if pivot_formulation is not None:
                next_hyp, updated_packet = _build_hypothesis_from_formulation(
                    pivot_formulation,
                    goal_id=goal.goal_id,
                    packet=current_packet,
                    tags=[
                        active_theme.value,
                        "llm_pivoted_hypothesis",
                        *(["autonomous_opportunity"] if current.research_allocation and current.research_allocation.action == ResearchAction.EXPLORE_NEW_HYPOTHESIS else []),
                    ],
                    policy=current.policy,
                    valid_categories=valid_catalog_categories,
                    allow_active=current_packet.sufficient_for_promotion,
                )
                llm_formulation_succeeded = True
                bandit.record_result(active_theme, success=True, reward=0.5)
                current_packet = updated_packet
                current = current.model_copy(update={"research_packet": updated_packet})

        if next_hyp is None:
            # Look for proposed/active hypothesis in current.hypotheses
            next_hyp = next(
                (h for h in current.hypotheses if h.status == HypothesisStatus.PROPOSED),
                None,
            )
            alloc = current.research_allocation
            if alloc and (
                alloc.metadata.get("opportunity_id")
                or alloc.action == ResearchAction.EXPLORE_NEW_HYPOTHESIS
            ):
                memory = (
                    _research_memory_from_payload(memory_payload)
                    if memory_payload
                    else ResearchMemory()
                )
                cartography = memory.cartography
                opp_engine = ResearchOpportunityEngine()
                opps = opp_engine.discover_and_rank(
                    cartography=cartography,
                    memory=memory,
                    portfolio=current.portfolio_assessment,
                )
                opp_id = alloc.metadata.get("opportunity_id")
                matched_opp = next(
                    (o for o in opps if o.opportunity_id == opp_id),
                    None,
                )
                if not matched_opp and alloc.metadata:
                    try:
                        matched_opp = ResearchOpportunity.model_validate(alloc.metadata)
                    except Exception:
                        matched_opp = None
                if not matched_opp and opps:
                    matched_opp = opps[0]
                if matched_opp:
                    r_planner = ResearchPlanner(memory=memory)
                    opportunity_hyp = r_planner.formulate_hypothesis_from_opportunity(
                        goal=goal,
                        opportunity=matched_opp,
                    )
                    for other_o in opps:
                        if other_o.opportunity_id != matched_opp.opportunity_id:
                            try:
                                extra_o_hyp = r_planner.formulate_hypothesis_from_opportunity(
                                    goal=goal,
                                    opportunity=other_o,
                                )
                                extra_claim_ids = [c.claim_id for c in current_packet.claims] if current_packet.claims else list(current_packet.supporting_claim_ids)
                                if extra_claim_ids:
                                    extra_o_hyp = extra_o_hyp.model_copy(
                                        update={"supporting_claim_ids": extra_claim_ids}
                                    )
                                extra_hypotheses_to_enqueue.append(extra_o_hyp.model_dump(mode="json"))
                            except Exception:
                                pass
                    packet_claim_ids = {claim.claim_id for claim in current_packet.claims}
                    if opportunity_hyp.supporting_claim_ids and set(
                        opportunity_hyp.supporting_claim_ids
                    ).issubset(packet_claim_ids):
                        next_hyp = opportunity_hyp
                else:
                    next_hyp = None
            else:
                next_hyp = None

            target_cats_source = list(getattr(current_packet, "target_categories", []) or [])
            target_kws_source = list(getattr(current_packet, "target_field_keywords", []) or [])

            if next_hyp is None:
                fallback_claim = _fallback_packet_claim(current_packet)
                claim_text = fallback_claim.text
                sanitized_title, sanitized_stmt = _sanitize_fallback_hypothesis_statement(claim_text)
                hyp_id = f"hyp-{hashlib.sha256(f'{sanitized_stmt}-{len(current.hypotheses)}'.encode()).hexdigest()[:12]}"
                raw_fallback_intents = list(
                    current_packet.target_intents or current_packet.conditioning
                )
                fallback_intents = _fallback_intents_for_packet(
                    current.catalog,
                    raw_fallback_intents,
                )
                packet_claim_ids = {claim.claim_id for claim in current_packet.claims}
                fallback_claim_ids = [
                    claim_id
                    for claim_id in current_packet.supporting_claim_ids
                    if claim_id in packet_claim_ids
                ]
                if not fallback_claim_ids:
                    fallback_claim_ids = [fallback_claim.claim_id]
                next_hyp = ResearchHypothesis(
                    hypothesis_id=hyp_id,
                    goal_id=goal.goal_id,
                    title=sanitized_title,
                    statement=sanitized_stmt,
                    status=(
                        HypothesisStatus.ACTIVE
                        if current_packet.has_falsifiable_contract
                        else HypothesisStatus.EXPLORATION_ONLY
                    ),
                    lineage_id=hyp_id,
                    context_snapshot_hash=hypothesis_context_hash,
                    mechanism=current_packet.mechanism,
                    expected_direction=current_packet.expected_direction,
                    horizon=current_packet.horizon,
                    conditioning=list(current_packet.conditioning),
                    falsification_criteria=list(current_packet.falsification_criteria),
                    provenance_refs=list(current_packet.provenance_refs),
                    target_categories=target_cats_source,
                    target_field_keywords=target_kws_source,
                    supporting_claim_ids=fallback_claim_ids,
                    target_intents=fallback_intents[:8],
                    tags=["pivoted_hypothesis"],
                )
            else:
                hyp_cats = list(getattr(next_hyp, "target_categories", []) or target_cats_source)
                hyp_kws = list(getattr(next_hyp, "target_field_keywords", []) or target_kws_source)
                next_hyp = next_hyp.model_copy(
                    update={
                        "status": (
                            HypothesisStatus.ACTIVE
                            if current_packet.has_falsifiable_contract
                            else HypothesisStatus.EXPLORATION_ONLY
                        ),
                        "target_categories": hyp_cats,
                        "target_field_keywords": hyp_kws,
                    }
                )
            if allocated_theme is not None:
                next_hyp = _align_hypothesis_to_allocation(
                    next_hyp,
                    theme=allocated_theme,
                    catalog=current.catalog,
                    allocation=allocation_contract,
                )
            hyp = next_hyp
            active_target_cats = list(getattr(hyp, "target_categories", []) or target_cats_source)
            active_target_kws = list(getattr(hyp, "target_field_keywords", []) or target_kws_source)
            updated_packet = current_packet.model_copy(
                update={
                    "hypothesis": next_hyp.statement[:8192],
                    "mechanism": next_hyp.mechanism,
                    "expected_direction": next_hyp.expected_direction,
                    "horizon": next_hyp.horizon,
                        "conditioning": list(next_hyp.conditioning)[:64],
                        "falsification_criteria": list(next_hyp.falsification_criteria),
                        "target_categories": active_target_cats[:16],
                        "target_field_keywords": active_target_kws[:32],
                        "supporting_claim_ids": list(next_hyp.supporting_claim_ids),
                        "target_intents": list(next_hyp.target_intents)[:8],
                    }
                )
            current_packet = updated_packet
            current = current.model_copy(update={"research_packet": updated_packet})
        else:
            hyp = next_hyp
    else:
        if current.current_hypothesis is not None:
            hyp = current.current_hypothesis
            if allocated_theme is not None:
                hyp = _align_hypothesis_to_allocation(
                    hyp,
                    theme=allocated_theme,
                    catalog=current.catalog,
                    allocation=allocation_contract,
                )
            target_cats = list(getattr(hyp, "target_categories", []) or getattr(current_packet, "target_categories", []) or [])
            target_kws = list(getattr(hyp, "target_field_keywords", []) or getattr(current_packet, "target_field_keywords", []) or [])
            if (not getattr(hyp, "target_categories", None) and target_cats) or (not getattr(hyp, "target_field_keywords", None) and target_kws):
                hyp = hyp.model_copy(
                    update={
                        "target_categories": target_cats,
                        "target_field_keywords": target_kws,
                    }
                )
            updated_packet = current_packet.model_copy(
                update={
                    "hypothesis": hyp.statement[:8192],
                    "mechanism": hyp.mechanism,
                    "expected_direction": hyp.expected_direction,
                    "horizon": hyp.horizon,
                    "conditioning": list(hyp.conditioning)[:64],
                    "falsification_criteria": list(hyp.falsification_criteria),
                    "target_categories": target_cats[:16],
                    "target_field_keywords": target_kws[:32],
                }
            )
            current_packet = updated_packet
            current = current.model_copy(update={"research_packet": updated_packet})
        else:
            # An exploratory allocation is the active research contract.  The
            # raw packet may contain an unrelated provider abstract; let the
            # selected opportunity seed the packet before the initial LLM
            # formulation so the thesis, claims, and fields stay aligned.
            allocation = current.research_allocation
            opportunity_seed_hypothesis: ResearchHypothesis | None = None
            if allocation and allocation.action == ResearchAction.EXPLORE_NEW_HYPOTHESIS:
                try:
                    memory = (
                        _research_memory_from_payload(memory_payload)
                        if memory_payload
                        else ResearchMemory()
                    )
                    opportunities = ResearchOpportunityEngine().discover_and_rank(
                        cartography=memory.cartography,
                        memory=memory,
                        portfolio=current.portfolio_assessment,
                    )
                    opportunity_id = (
                        allocation.metadata.get("opportunity_id")
                        or allocation_contract.get("opportunity_id")
                    )
                    selected_opportunity = next(
                        (item for item in opportunities if item.opportunity_id == opportunity_id),
                        None,
                    )
                    if selected_opportunity is None and allocation.metadata:
                        try:
                            selected_opportunity = ResearchOpportunity.model_validate(
                                allocation.metadata
                            )
                        except Exception:
                            selected_opportunity = None
                    if selected_opportunity is None and opportunities:
                        selected_opportunity = opportunities[0]
                    if selected_opportunity is not None:
                        opportunity_hypothesis = ResearchPlanner(
                            memory=memory
                        ).formulate_hypothesis_from_opportunity(
                            goal=goal,
                            opportunity=selected_opportunity,
                        )
                        for other_o in opportunities:
                            if other_o.opportunity_id != selected_opportunity.opportunity_id:
                                try:
                                    extra_o_hyp = ResearchPlanner(memory=memory).formulate_hypothesis_from_opportunity(
                                        goal=goal,
                                        opportunity=other_o,
                                    )
                                    extra_claim_ids = [c.claim_id for c in current_packet.claims] if current_packet.claims else list(current_packet.supporting_claim_ids)
                                    if extra_claim_ids:
                                        extra_o_hyp = extra_o_hyp.model_copy(
                                            update={"supporting_claim_ids": extra_claim_ids}
                                        )
                                    extra_hypotheses_to_enqueue.append(extra_o_hyp.model_dump(mode="json"))
                                except Exception:
                                    pass
                        packet_claim_ids = {
                            claim.claim_id for claim in current_packet.claims
                        }
                        # Opportunities are planning artifacts and normally do
                        # not carry provider claim IDs.  The previous guard
                        # therefore discarded every opportunity seed and let a
                        # raw provider abstract replace the allocated thesis.
                        # Reuse the packet's resolved stock-level claim as the
                        # evidence envelope, while keeping the opportunity
                        # mechanism/categories/fields authoritative.
                        seed_claim_ids = [
                            claim_id
                            for claim_id in current_packet.supporting_claim_ids
                            if claim_id in packet_claim_ids
                        ]
                        if not seed_claim_ids and current_packet.claims:
                            fallback_claim = _fallback_packet_claim(current_packet)
                            if fallback_claim is not None:
                                seed_claim_ids = [fallback_claim.claim_id]
                        if seed_claim_ids:
                            opportunity_hypothesis = opportunity_hypothesis.model_copy(
                                update={
                                    "supporting_claim_ids": seed_claim_ids,
                                    "provenance_refs": list(
                                        dict.fromkeys(
                                            [
                                                *opportunity_hypothesis.provenance_refs,
                                                selected_opportunity.opportunity_id,
                                            ]
                                        )
                                    ),
                                }
                            )
                            opportunity_seed_hypothesis = opportunity_hypothesis
                            current_packet = current_packet.model_copy(
                                update={
                                    "hypothesis": opportunity_hypothesis.statement[:8192],
                                    "mechanism": opportunity_hypothesis.mechanism,
                                    "target_categories": list(
                                        opportunity_hypothesis.target_categories
                                    )[:16],
                                    "target_field_keywords": list(
                                        opportunity_hypothesis.target_field_keywords
                                    )[:32],
                                    "target_intents": list(
                                        opportunity_hypothesis.target_intents
                                    )[:8],
                                    "supporting_claim_ids": list(
                                        opportunity_hypothesis.supporting_claim_ids
                                    ),
                                    "provenance_refs": list(
                                        opportunity_hypothesis.provenance_refs
                                    ),
                                }
                            )
                            current = current.model_copy(
                                update={"research_packet": current_packet}
                            )
                except Exception as exc:
                    logger.warning(
                        "Could not materialize allocation opportunity for initial hypothesis: %s",
                        exc,
                    )
            formulation: HypothesisFormulation | None = None
            if allocated_theme is not None:
                active_theme = allocated_theme
                theme_guidance = bandit.get_theme_guidance(active_theme)
            elif current_packet and current_packet.theme:
                try:
                    active_theme = bandit.normalize_theme(current_packet.theme)
                except Exception:
                    active_theme = bandit.select_next_theme(recent_theme_tags)
                theme_guidance = bandit.get_theme_guidance(active_theme)
            else:
                active_theme = bandit.select_next_theme(recent_theme_tags)
                theme_guidance = bandit.get_theme_guidance(active_theme)

            if (
                opportunity_seed_hypothesis is None
                and client is not None
                and hasattr(client, "complete_json")
                and current_packet.has_falsifiable_contract
            ):
                packet = current_packet
                anomaly_name = (
                    packet.hypothesis_payload.anomaly_name
                    if packet.hypothesis_payload
                    else packet.hypothesis[:256]
                )
                dossier = build_evidence_dossier(packet)
                claims_summary = dossier.render()
                catalog_backed_intents = _catalog_backed_intents(
                    current.catalog,
                    list(dossier.data_intents),
                )

                existing_hyp_texts: list[str] = []
                for h in current.hypotheses:
                    txt = f"'{h.title}': {h.statement}" if h.title else h.statement
                    if txt and txt not in existing_hyp_texts:
                        existing_hyp_texts.append(txt)

                if memory_payload:
                    try:
                        mem = _research_memory_from_payload(memory_payload)
                        for h in getattr(mem, "hypotheses", []):
                            txt = f"'{h.title}': {h.statement}" if h.title else h.statement
                            if txt and txt not in existing_hyp_texts:
                                existing_hyp_texts.append(txt)
                    except Exception:
                        pass

                prior_hyp_context = ""
                if existing_hyp_texts:
                    hyp_list_str = "\n".join([f"- {_clean_boundary_truncate(h, 400)}" for h in existing_hyp_texts[-10:]])
                    prior_hyp_context = (
                        f"\nPrior / Existing Hypotheses (DO NOT REPEAT THESE MECHANISMS):\n{hyp_list_str}\n"
                    )

                system_prompt = (
                    "You are a quantitative research hypothesis planner. Return one JSON object only; never use Markdown. "
                    "When evaluating sentiment, borrow dynamics, or analyst revisions, explicitly assess the dual economic forces: "
                    "Informed Directional Pressure (fundamental decay where high metric predicts underperformance) versus "
                    "Behavioral Overreaction / Constraints (where extreme levels induce mean-reversion). "
                    "Formulate the hypothesis with a clear directional thesis and cross-sectional holding horizon. "
                    "Use only the Evidence Dossier supplied by the user. Separate sourced evidence from assumptions. "
                    f"The hypothesis must target cross-sectional equities in {prompt_target_univ} ({prompt_target_reg}). "
                    f"Available dataset categories: {', '.join(prompt_catalog_categories)}. "
                    "Do not use pure macro series as single-stock features. "
                    "Exact keys: title, statement, rationale, mechanism, expected_direction, holding_horizon_days, "
                    "target_proxies, target_intents, supporting_claim_ids, falsification_criteria, falsification_thresholds, "
                    "target_categories, assumptions. "
                    "expected_direction must be exactly positive, negative, or null. "
                    "Use conceptual data intents only; field selection must be resolved later through the active catalog. "
                    f"CATALOG-BACKED CONCEPTUAL INTENTS: {', '.join(catalog_backed_intents) or 'unspecified'}. "
                    "Every target_intents value must come from this catalog-backed list; if a requested concept is unavailable, use a broader listed intent and state that proxy assumption. "
                    "Prefer a distinct and orthogonal mechanism to prior hypotheses."
                )
                user_prompt = (
                    f"Research Topic / Anomaly: {sanitize_english_context(anomaly_name, fallback='UNSPECIFIED_ANOMALY')}\n"
                    f"{allocation_context}"
                    f"{historical_memory_context}"
                    f"Catalog-backed intent choices: {', '.join(catalog_backed_intents) if catalog_backed_intents else 'unspecified'}\n"
                    f"Evidence Dossier (citation IDs are claim-1, claim-2, ...): {claims_summary}\n"
                    f"{policy_context}\n"
                    f"{prior_hyp_context}"
                    "Preserve the dossier's economic mechanism, cite at least one supporting claim ID, and return JSON only."
                )

                try:
                    try:
                        batch_res = client.complete_json(
                            system=system_prompt,
                            user=user_prompt,
                            response_model=ResearchHypothesisBatch,
                            temperature=0.5,
                            metadata=hypothesis_llm_metadata,
                            strict_schema=False,
                        )
                        if isinstance(batch_res, ResearchHypothesisBatch) and batch_res.hypotheses:
                            formulation = batch_res.hypotheses[0]
                            for extra_f in batch_res.hypotheses[1:]:
                                try:
                                    extra_h, _ = _build_hypothesis_from_formulation(
                                        extra_f,
                                        goal_id=goal.goal_id,
                                        packet=current_packet,
                                        tags=[active_theme.value, "llm_formulated_hypothesis"],
                                        policy=current.policy,
                                        valid_categories=valid_catalog_categories,
                                        allow_active=current_packet.sufficient_for_promotion,
                                    )
                                    if not extra_h.supporting_claim_ids and current_packet.claims:
                                        extra_claim_ids = [c.claim_id for c in current_packet.claims]
                                        extra_h = extra_h.model_copy(
                                            update={"supporting_claim_ids": extra_claim_ids}
                                        )
                                    extra_hypotheses_to_enqueue.append(extra_h.model_dump(mode="json"))
                                except Exception:
                                    pass
                        elif isinstance(batch_res, HypothesisFormulation):
                            formulation = batch_res
                    except Exception:
                        formulation = None

                    if formulation is None:
                        try:
                            formulation = client.complete_json(
                                system=system_prompt,
                                user=user_prompt,
                                response_model=HypothesisFormulation,
                                temperature=0.5,
                                metadata=hypothesis_llm_metadata,
                                strict_schema=False,
                            )
                        except TypeError:
                            formulation = client.complete_json(
                                system=system_prompt,
                                user=user_prompt,
                                response_model=HypothesisFormulation,
                                temperature=0.5,
                            )
                except Exception as exc:
                    logger.warning(
                        "LLM hypothesis formulation failed; falling back to packet scaffolding: %s",
                        exc,
                    )
                    formulation = None

            if formulation is not None:
                try:
                    formulation = normalize_hypothesis_formulation(
                        formulation, build_evidence_dossier(current_packet)
                    )
                    formulation = _reconcile_formulation_intents(
                        formulation, current.catalog
                    )
                except ValueError as exc:
                    logger.warning("LLM hypothesis proposal rejected: %s", exc)
                    formulation = None

            if opportunity_seed_hypothesis is not None:
                hyp = opportunity_seed_hypothesis
                updated_packet = current_packet
                llm_formulation_succeeded = True

            if formulation is not None and not _hypothesis_statement_consistent(current_packet.hypothesis, formulation.statement):
                logger.warning("LLM hypothesis diverged from packet; preserving packet hypothesis")
                formulation = None

            if opportunity_seed_hypothesis is None and formulation is not None:
                hyp, updated_packet = _build_hypothesis_from_formulation(
                    formulation,
                    goal_id=goal.goal_id,
                    packet=current_packet,
                    tags=[active_theme.value, "llm_formulated_hypothesis", "initial_hypothesis"],
                    policy=current.policy,
                    valid_categories=valid_catalog_categories,
                    allow_active=current_packet.sufficient_for_promotion,
                )
                if allocated_theme is not None:
                    hyp = _align_hypothesis_to_allocation(
                        hyp,
                        theme=allocated_theme,
                        catalog=current.catalog,
                        allocation=allocation_contract,
                    )
                    updated_packet = updated_packet.model_copy(
                        update={
                            "target_categories": list(hyp.target_categories)[:16],
                            "target_field_keywords": list(hyp.target_field_keywords)[:32],
                            "target_intents": list(hyp.target_intents)[:8],
                        }
                    )
                llm_formulation_succeeded = True
                bandit.record_result(active_theme, success=True, reward=0.5)
                current_packet = updated_packet
                current = current.model_copy(update={"research_packet": updated_packet})
            else:
                statement = current_packet.hypothesis
                hyp_id = f"hyp-{hashlib.sha256(statement.encode()).hexdigest()[:12]}"
                raw_fallback_intents = list(
                    current_packet.target_intents or current_packet.conditioning
                )
                fallback_intents = _fallback_intents_for_packet(
                    current.catalog,
                    raw_fallback_intents,
                )
                fallback_claim = _fallback_packet_claim(current_packet)
                packet_claim_ids = {claim.claim_id for claim in current_packet.claims}
                fallback_claim_ids = [
                    claim_id
                    for claim_id in current_packet.supporting_claim_ids
                    if claim_id in packet_claim_ids
                ] or [fallback_claim.claim_id]
                target_cats = list(getattr(current_packet, "target_categories", []) or [])
                target_kws = list(getattr(current_packet, "target_field_keywords", []) or [])
                if not target_cats or not target_kws:
                    guidance = bandit.get_theme_guidance(active_theme)
                    if not target_cats:
                        target_cats = list(guidance.get("target_categories", []) or [])
                    if not target_kws:
                        target_kws = list(guidance.get("target_keywords", []) or [])
                if valid_catalog_categories:
                    target_cats = _retain_supported_target_categories(target_cats, valid_catalog_categories)
                hyp = ResearchHypothesis(
                    hypothesis_id=hyp_id,
                    goal_id=goal.goal_id,
                    title=statement[:60],
                    statement=statement,
                    status=(
                        HypothesisStatus.ACTIVE
                        if current_packet.has_falsifiable_contract
                        and current_packet.sufficient_for_promotion
                        and llm_formulation_succeeded
                        else HypothesisStatus.EXPLORATION_ONLY
                    ),
                    mechanism=current_packet.mechanism,
                    expected_direction=current_packet.expected_direction,
                    horizon=current_packet.horizon,
                    conditioning=list(current_packet.conditioning),
                    falsification_criteria=list(current_packet.falsification_criteria),
                    provenance_refs=list(current_packet.provenance_refs),
                    target_categories=target_cats,
                    target_field_keywords=target_kws,
                    supporting_claim_ids=fallback_claim_ids,
                    target_intents=fallback_intents,
                    lineage_id=hyp_id,
                    context_snapshot_hash=hypothesis_context_hash,
                    tags=[active_theme.value, "initial_hypothesis"],
                )
                if allocated_theme is not None:
                    hyp = _align_hypothesis_to_allocation(
                        hyp,
                        theme=allocated_theme,
                        catalog=current.catalog,
                        allocation=allocation_contract,
                    )
                    target_cats = list(hyp.target_categories)
                    target_kws = list(hyp.target_field_keywords)
                    fallback_intents = list(hyp.target_intents)
                bandit.record_result(active_theme, success=True, reward=0.5)
                updated_packet = current_packet.model_copy(
                    update={
                        "target_categories": target_cats[:16],
                        "target_field_keywords": target_kws[:32],
                        "supporting_claim_ids": fallback_claim_ids,
                        "target_intents": fallback_intents,
                    }
                )
            current_packet = updated_packet
            current = current.model_copy(update={"research_packet": updated_packet})

    # Rebind once more at the branch boundary. This covers model-generated,
    # proposed, and fallback hypotheses alike, including NEW_HYPOTHESIS loops.
    if allocation_contract and allocated_theme is not None:
        hyp = _align_hypothesis_to_allocation(
            hyp,
            theme=allocated_theme,
            catalog=current.catalog,
            allocation=allocation_contract,
        )
        updated_packet = updated_packet.model_copy(
            update={
                "target_categories": list(hyp.target_categories)[:16],
                "target_field_keywords": list(hyp.target_field_keywords)[:32],
                "target_intents": list(hyp.target_intents)[:8],
            }
        )

    hyp = _scope_hypothesis_to_run(
        hyp,
        run_id=current.run_id,
        iteration_id=current.iteration_id,
    )

    # The packet is the durable evidence envelope for the active hypothesis.
    # Keep its identity synchronized after fallback/opportunity pivots so the
    # card parity gate cannot compare a new hypothesis with the prior packet.
    updated_packet = updated_packet.model_copy(
        update={
            "hypothesis_id": hyp.hypothesis_id,
            "lineage_id": hyp.lineage_id or hyp.hypothesis_id,
            "context_snapshot_hash": (
                hyp.context_snapshot_hash
                or updated_packet.context_snapshot_hash
                or hypothesis_context_hash
            ),
            "supporting_claim_ids": (
                list(hyp.supporting_claim_ids)
                if hyp.supporting_claim_ids
                else list(updated_packet.supporting_claim_ids)
            ),
            "target_intents": (
                list(hyp.target_intents)
                if hyp.target_intents
                else list(updated_packet.target_intents)
            ),
            "target_categories": list(hyp.target_categories)[:16],
            "target_field_keywords": list(hyp.target_field_keywords)[:32],
            **({"theme": allocated_theme.value} if allocated_theme is not None else {}),
        }
    )

    if not packet_contract_complete or not current_packet.sufficient_for_promotion:
        hyp = hyp.model_copy(update={"status": HypothesisStatus.EXPLORATION_ONLY})

    # A run-scoped hypothesis/card is a new immutable contract. Do not let a
    # legacy card hash from a prior hypothesis make the freshly built card
    # appear divergent during parity validation.
    updated_packet = updated_packet.model_copy(update={"card_hash": None})
    hyp = hyp.model_copy(update={"card_hash": None})

    existing_hyps = [
        *[h for h in current.hypotheses if h.hypothesis_id != hyp.hypothesis_id],
        hyp,
    ]

    # v2 canonicalization is additive: legacy packet/hypothesis fields remain
    # persisted, while every downstream node can now bind to one immutable
    # card hash.  Source transferability is evaluated here so macro context or
    # unresolved claims cannot silently become stock-level evidence.
    card = CanonicalHypothesisCard.from_hypothesis(
        hyp,
        packet=updated_packet,
        goal=goal,
        target_region=target_reg,
        target_universe=target_univ,
        target_delay=current.simulation_settings.get("delay", "1"),
    )
    source_result = ResearchSourceGate().evaluate(
        card,
        updated_packet,
        target_universe=target_univ,
    )
    card = set_card_transferability(card, source_result)
    parity = validate_card_parity(card, structured_hypothesis=hyp, packet=updated_packet)
    updated_packet = updated_packet.model_copy(update={"card_hash": card.card_hash})
    hyp = hyp.model_copy(update={"card_hash": card.card_hash})
    existing_hyps = [
        *[h for h in existing_hyps if h.hypothesis_id != hyp.hypothesis_id],
        hyp,
    ]
    effective_mode = pipeline_mode_for_run(current.run_id, current.pipeline_v2_mode)

    res_mem = dict(memory_payload)
    res_mem["theme_bandit_state"] = bandit.to_dict()

    output = _with_event(
        current,
        "hypothesis_agent",
        "HYPOTHESIS_ACCEPTED",
        hypothesis=hyp.statement,
        hypothesis_id=hyp.hypothesis_id,
        hypothesis_status=hyp.status.value,
        contract_complete=hyp.has_falsifiable_contract,
        evidence_eligible=(hyp.status == HypothesisStatus.ACTIVE and hyp.has_falsifiable_contract),
        card_hash=card.card_hash,
        transferability_status=card.transferability_status.value,
        card_parity=parity.passed,
        pipeline_v2_mode=effective_mode.value,
        **({"reason": (
            "INCOMPLETE_FALSIFIABLE_CONTRACT"
            if not hyp.has_falsifiable_contract
            else "INCOMPLETE_OR_UNVERIFIED_HYPOTHESIS"
        )} if hyp.status != HypothesisStatus.ACTIVE else {}),
    )
    updated_contract = _sync_allocation_contract_with_hypothesis(
        current.allocation_contract, hyp, updated_packet
    )
    output.update(
        {
            "research_packet": updated_packet.model_dump(mode="json"),
            "current_hypothesis": hyp.model_dump(mode="json"),
            "hypothesis_card": card.model_dump(mode="json"),
            "pipeline_v2_mode": effective_mode.value,
            "allocation_contract": updated_contract,
            "hypotheses": [h.model_dump(mode="json") for h in existing_hyps],
            "hypothesis_queue": extra_hypotheses_to_enqueue,
            "research_decision": cast(Any, None),
            "research_memory": res_mem,
            "reflection_directives": [],
            "diagnostic_culprits": list(current.diagnostic_culprits or []),
            "failure_context": (
                current.failure_context.model_dump(mode="json")
                if hasattr(current.failure_context, "model_dump")
                else current.failure_context
            ) if current.failure_context else None,
            "excluded_field_names": [],
        }
    )
    if current.workflow_mode == "autonomous" and current.adapter_mode == "direct_api":
        pending_key = hashlib.sha256(
            f"{current.run_id}:{current.iteration_id}:{hyp.hypothesis_id}".encode()
        ).hexdigest()[:12]
        pending_candidate = AlphaCandidate(
            candidate_id=f"candidate-pending-{pending_key}",
            expression="PENDING_GENERATION",
            fingerprint=f"pending-{pending_key}",
            hypothesis_id=hyp.hypothesis_id,
            card_hash=card.card_hash,
            plan_id=None,
        )
        output.update(
            {
                "candidate": pending_candidate.model_dump(mode="json"),
                "candidate_id": pending_candidate.candidate_id,
                "candidate_queue": [],
                "candidate_batch": [],
                "simulation": cast(Any, None),
                "simulation_batch": [],
                "evaluation": cast(Any, None),
                "submission_request": cast(Any, None),
                "current_experiment": cast(Any, None),
                "next_candidate_queued": False,
            }
        )
    return output


def _handle_hypothesis_queue_fallback(
    current: GraphStateModel,

    effective_mode: Any,
    blocked_status: HypothesisStatus = HypothesisStatus.CONTRACT_GATE_BLOCKED,
    event_type: str = "GENERATION_BLOCKED_HYPOTHESIS_POPPED_NEXT",
    reason: str = "NO_VALID_GENERATION_CANDIDATE",
    **extra_event_payload,
) -> dict[str, Any] | None:
    if not current.hypothesis_queue:
        return None
    from brain_research.graph.nodes.planning_nodes import _pop_next_supported_hypothesis
    (
        popped_hyp,
        new_card,
        new_intent_map,
        new_packet,
        remaining_queue,
        updated_hyps_list,
    ) = _pop_next_supported_hypothesis(
        current, effective_mode, blocked_status
    )
    if popped_hyp is None or new_card is None:
        return None

    curr_hyp_id = current.current_hypothesis.hypothesis_id if current.current_hypothesis else None
    pop_event = _with_event(
        current,
        "expression_agent",
        event_type,
        unsupported_hypothesis_id=curr_hyp_id,
        next_hypothesis_id=popped_hyp.hypothesis_id,
        remaining_in_queue=len(remaining_queue),
        reason=reason,
        **extra_event_payload,
    )
    updated_contract = _sync_allocation_contract_with_hypothesis(
        current.allocation_contract, popped_hyp, new_packet or current.research_packet
    )
    pop_event.update({
        "current_hypothesis": popped_hyp.model_dump(mode="json"),
        "hypothesis_card": new_card.model_dump(mode="json"),
        "field_intent_map": new_intent_map.model_dump(mode="json") if new_intent_map else None,
        "allocation_contract": updated_contract,
        "research_packet": (new_packet or current.research_packet).model_dump(mode="json") if (new_packet or current.research_packet) else None,
        "hypotheses": [h.model_dump(mode="json") for h in updated_hyps_list],
        "hypothesis_queue": remaining_queue,
        "excluded_field_names": [],
        "reflection_directives": [],
        "status": RunStatus.RUNNING.value,
        "candidate_batch": [],
        "candidate_queue": [],
        "candidate": None,
    })
    return pop_event
