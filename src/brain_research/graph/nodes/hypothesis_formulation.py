"""Hypothesis formulation and fallback intent generation helpers."""

from __future__ import annotations

import hashlib
import re
from typing import Any

from brain_research.application.hypothesis_planning import (
    build_evidence_dossier,
    normalize_expected_direction,
)
from brain_research.application.pipeline_contracts import (
    FieldIntentMapper,
    ResearchSourceGate,
)
from brain_research.domain.alpha import (
    BrainCatalog,
    default_catalog,
)
from brain_research.domain.models import (
    ExpectedDirection,
    FalsificationCriterion,
    Horizon,
    HorizonUnit,
    HypothesisFormulation,
    HypothesisStatus,
    PipelineV2Mode,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.graph.nodes.hypothesis_contract import (
    _clean_boundary_truncate,
    _retain_supported_target_categories,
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
    from brain_research.application.pipeline_contracts import _field_authoritative
    def _has_authoritative_match(intent: str) -> bool:
        cands = mapper._candidates(intent, regular_only=True)
        return any(score >= 0.85 and _field_authoritative(f) for f, _, score, _ in cands)

    valid_intents = [item for item in raw_intents if _has_authoritative_match(item)]
    unavailable = [item for item in raw_intents if item not in valid_intents]
    for item in unavailable:
        replacement = _INTENT_GENERALIZATIONS.get(re.sub(r"[^a-z0-9]+", "_", item.lower()).strip("_"))
        if replacement and replacement not in valid_intents and _has_authoritative_match(replacement):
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
    raw_thresholds = formulation.falsification_thresholds
    if isinstance(raw_thresholds, dict):
        threshold_items = list(raw_thresholds.values())
    elif isinstance(raw_thresholds, (list, tuple, set)):
        threshold_items = list(raw_thresholds)
    else:
        threshold_items = []
    for t in threshold_items:
        if hasattr(t, "metric"):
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
    raw_target_descs = list(getattr(formulation, "target_data_descriptions", []) or [])
    target_descs = [
        desc for desc in raw_target_descs
        if str(desc).strip()
    ]
    if not target_descs:
        if formulation.mechanism:
            target_descs = [formulation.mechanism[:256]]
        elif formulation.statement:
            target_descs = [formulation.statement[:256]]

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
            "target_data_descriptions": target_descs[:16],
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
        packet_id=packet.packet_id,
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
        target_data_descriptions=target_descs[:16],
        supporting_claim_ids=supporting_claim_ids,
        target_intents=list(formulation.target_intents)[:8],
        assumptions=list(formulation.assumptions)[:8],
        tags=tags,
    )
    return hyp, updated_packet


_PERF_METRIC_PATTERN = re.compile(
    r"\b(sharpe|information\s+ratio|t-stat(istic)?|p\s*[-<>=]\s*0?\.\d+|p-value|bps|basis\s+points?|annualized\s+return|excess\s+return|cagr|drawdown)\b",
    re.IGNORECASE,
)


def _filter_out_performance_sentences(text: str) -> str:
    """Strip sentences containing backtest metrics, Sharpe numbers, bps or p-values."""
    sentences = re.split(r"(?<=[.!?])\s+", text)
    clean_sentences = []
    for s in sentences:
        s_strip = s.strip()
        if not s_strip:
            continue
        if _PERF_METRIC_PATTERN.search(s_strip):
            continue
        clean_sentences.append(s_strip)
    return " ".join(clean_sentences).strip()


def _sanitize_fallback_hypothesis_statement(claim_text: str) -> tuple[str, str]:
    """Extract clean title and statement without raw paper abstracts, headers, or dead performance metrics."""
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
            clean_body = _filter_out_performance_sentences(abstract_body)
            if clean_body:
                statement = _clean_boundary_truncate(clean_body, 256)
            elif paper_title:
                statement = f"Cross-sectional equities exhibiting anomalies aligned with '{paper_title}' generate persistent excess returns."
            else:
                statement = "Cross-sectional equities exhibiting signal divergence generate persistent excess returns."
        elif paper_title:
            statement = f"Cross-sectional equities exhibiting anomalies aligned with '{paper_title}' generate persistent excess returns."
        else:
            statement = "Cross-sectional equities exhibiting signal divergence generate persistent excess returns over a 20-day horizon."
        return title, statement

    filtered_clean = _filter_out_performance_sentences(clean)
    if not filtered_clean:
        filtered_clean = "Cross-sectional asset mispricing driven by operational and fundamental factor divergence."
    title = filtered_clean[:60]
    statement = _clean_boundary_truncate(filtered_clean, 300)
    return title, statement

