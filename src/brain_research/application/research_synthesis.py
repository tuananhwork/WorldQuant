"""Pure-LLM autonomous quantitative research synthesis and semantic deduplication engine."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

import numpy as np
from pydantic import Field

from brain_research.adapters.vector_store import search_vector_datafields
from brain_research.application.hypothesis_planning import (
    compact_historical_experiments,
)
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.config import Settings
from brain_research.domain.alpha import BrainCatalog, default_catalog
from brain_research.domain.memory import (
    ResearchMemory,
    compute_dense_embedding,
)
from brain_research.domain.models import (
    EvidenceQuality,
    ExpectedDirection,
    FalsificationCriterion,
    Horizon,
    HorizonUnit,
    ResearchClaim,
    ResearchPacket,
    StrictModel,
)

logger = logging.getLogger(__name__)


class LLMResearchIdea(StrictModel):
    """Structured quantitative market anomaly thesis generated autonomously by LLM."""

    anomaly_name: str = Field(
        min_length=3,
        max_length=512,
        description="Concise academic title of the market anomaly or quantitative factor thesis",
    )
    factor_category: str = Field(
        default="GENERAL_EQUITY_FACTOR",
        max_length=256,
        description="Factor category (e.g. FUNDAMENTAL_EFFICIENCY, ANALYST_SENTIMENT, ORDER_FLOW, VOLATILITY_SKEW)",
    )
    economic_rationale: str = Field(
        min_length=10,
        max_length=4096,
        description="Economic intuition explaining why this mispricing or structural factor return persists",
    )
    market_mechanism: str = Field(
        min_length=5,
        max_length=1024,
        description="Specific behavioral, structural, friction, or institutional mechanism driving the signal",
    )
    expected_direction: Literal["POSITIVE", "NEGATIVE"] = Field(
        default="POSITIVE",
        description="Expected directional return relationship with the formulated signal",
    )
    target_categories: list[str] = Field(
        default_factory=list,
        description="Target WorldQuant catalog categories (e.g. ['FUNDAMENTAL', 'ANALYST'])",
    )
    target_field_keywords: list[str] = Field(
        default_factory=list,
        description="Keywords representing underlying financial measurements for catalog mapping",
    )
    target_data_descriptions: list[str] = Field(
        default_factory=list,
        description="Natural language descriptions of required data fields for vector catalog lookup",
    )
    holding_horizon_days: int = Field(
        default=20,
        ge=1,
        le=252,
        description="Expected holding horizon in trading days",
    )
    falsification_criteria: list[str] = Field(
        default_factory=list,
        description="Empirical conditions under which the economic hypothesis is rejected",
    )


class OrthogonalFeedbackPayload(StrictModel):
    """Diagnostic feedback instructing LLM to pivot to structurally orthogonal research mechanisms."""

    attempt: int
    max_retries: int
    max_similarity: float
    matched_anomaly_name: str
    matched_economic_rationale: str
    rejected_mechanisms: list[str] = Field(default_factory=list)
    suggested_alternative_themes: list[str] = Field(default_factory=list)


class DeduplicationResult(StrictModel):
    """Outcome of semantic cosine similarity and collision verification."""

    is_unique: bool
    max_similarity: float
    matched_item_id: str | None = None
    matched_title: str | None = None
    matched_mechanism: str | None = None
    feedback_payload: OrthogonalFeedbackPayload | None = None


def compact_research_memory_summary(
    memory: Any | None,
    *,
    max_hypotheses: int = 5,
    max_findings: int = 5,
) -> dict[str, Any]:
    """Extract a concise executive summary from ResearchMemory to avoid dumping raw JSON."""
    if memory is None:
        return {}

    hypotheses = getattr(memory, "hypotheses", []) or []
    findings = getattr(memory, "findings", []) or []
    submitted = getattr(memory, "submitted_alpha_exprs", []) or []
    promising = getattr(memory, "promising_alphas", []) or []

    recent_hyps: list[dict[str, Any]] = []
    for h in hypotheses[-max_hypotheses:]:
        if isinstance(h, dict):
            recent_hyps.append(
                {
                    "hypothesis_id": str(h.get("hypothesis_id", "")),
                    "statement": str(h.get("statement", ""))[:200],
                }
            )
        else:
            recent_hyps.append(
                {
                    "hypothesis_id": str(getattr(h, "hypothesis_id", "")),
                    "statement": str(getattr(h, "statement", ""))[:200],
                }
            )

    recent_findings: list[str] = []
    for f in findings[-max_findings:]:
        if isinstance(f, str):
            recent_findings.append(f[:200])
        elif isinstance(f, dict):
            summary_text = str(
                f.get("conclusion")
                or f.get("summary")
                or f.get("evidence_summary")
                or f.get("text")
                or ""
            )
            if summary_text:
                recent_findings.append(summary_text[:200])
        else:
            summary_text = str(
                getattr(f, "conclusion", None)
                or getattr(f, "summary", None)
                or getattr(f, "evidence_summary", None)
                or getattr(f, "text", "")
                or ""
            )
            if summary_text:
                recent_findings.append(summary_text[:200])

    return {
        "hypotheses_count": len(hypotheses),
        "recent_hypotheses": recent_hyps,
        "key_findings": recent_findings,
        "submitted_alphas_count": len(submitted),
        "promising_alphas_count": len(promising),
    }


class PureLLMResearchGenerator:
    """Zero-scraping autonomous quantitative research generator leveraging foundation LLMs."""

    def __init__(
        self,
        client: OpenAICompatibleClient | Any,
        settings: Settings,
        catalog: BrainCatalog | None = None,
    ) -> None:
        self.client = client
        self.settings = settings
        self.catalog = catalog or default_catalog()

    def build_research_prompt(
        self,
        theme: str | None = None,
        goal: Any | None = None,
        feedback: OrthogonalFeedbackPayload | None = None,
        *,
        memory: Any | None = None,
        experiments: Sequence[Any] | None = None,
    ) -> tuple[str, str]:
        """Construct pure English research generation prompt conforming strictly to LLM_PROMPT_RULES."""
        cat_field_categories = sorted(
            {
                f.category.upper()
                for f in self.catalog.fields
                if f.category
                and str(f.category).lower() not in ("unknown", "other", "")
            }
        )
        catalog_section = (
            f"Available Catalog Categories: {', '.join(cat_field_categories)}"
            if cat_field_categories
            else "Available Catalog Categories: FUNDAMENTAL, ANALYST, PRICE, VOLUME, VOLATILITY, OPTIONS, MODEL"
        )

        theme_context = f"Target Factor Theme: {theme}\n" if theme else ""
        universe_context = (
            f"Target Universe: {getattr(goal, 'target_universe', 'TOP3000')}\n"
            f"Target Region: {getattr(goal, 'target_region', 'USA')}\n"
        )

        system_prompt = (
            "You are a WorldQuant BRAIN Lead Quantitative Researcher formulating novel, "
            "falsifiable mathematical investment hypotheses for cross-sectional equity alpha models.\n"
            "Return only the requested JSON schema matching LLMResearchIdea.\n"
            "Formulate genuine economic, behavioral, structural, or market-microstructure mechanisms.\n"
            "Do not prescribe static formulas or sample alphas. Rely on econometric principles, "
            "capital market frictions, informed institutional flow, and corporate disclosure dynamics.\n\n"
            f"{catalog_section}"
        )

        feedback_section = ""
        if feedback is not None:
            rejected_str = (
                ", ".join(f"'{m}'" for m in feedback.rejected_mechanisms)
                if feedback.rejected_mechanisms
                else "'Similar factor mechanisms'"
            )
            alt_str = (
                ", ".join(feedback.suggested_alternative_themes)
                if feedback.suggested_alternative_themes
                else "Alternative market anomalies"
            )
            feedback_section = (
                f"\n\nORTHOGONAL QUANTITATIVE RESEARCH DIRECTIVE (Attempt {feedback.attempt}/{feedback.max_retries}):\n"
                f"The previously proposed thesis collided semantically (cosine similarity: {feedback.max_similarity:.2f} > threshold) "
                f"with existing database research:\n"
                f"- Colliding Prior Thesis: '{feedback.matched_anomaly_name}'\n"
                f"- Prior Rationale: '{feedback.matched_economic_rationale[:300]}'\n\n"
                f"MANDATORY REQUIREMENT: Formulate a distinct, structurally orthogonal research hypothesis.\n"
                f"- Negative Constraints: Do NOT reuse mechanisms based on [{rejected_str}].\n"
                f"- Suggested Alternative Domains: [{alt_str}].\n"
            )

        memory_section = ""
        if memory is not None:
            mem_summary = compact_research_memory_summary(
                memory, max_hypotheses=3, max_findings=3
            )
            if mem_summary.get("recent_hypotheses") or mem_summary.get("key_findings"):
                mem_lines = ["\nPRIOR RESEARCH EXECUTIVE SUMMARY:"]
                if mem_summary.get("recent_hypotheses"):
                    mem_lines.append(
                        f"- Prior Hypotheses Count: {mem_summary.get('hypotheses_count', 0)}"
                    )
                    for rh in mem_summary.get("recent_hypotheses", []):
                        mem_lines.append(
                            f"  * [{rh.get('hypothesis_id')}]: {rh.get('statement')}"
                        )
                if mem_summary.get("key_findings"):
                    for kf in mem_summary.get("key_findings", []):
                        mem_lines.append(f"  * Finding: {kf}")
                memory_section = "\n".join(mem_lines)

        experiments_section = ""
        if experiments:
            compacted_exps = compact_historical_experiments(
                experiments, top_k_sharpe=3, top_k_failures=2
            )
            if compacted_exps:
                exp_lines = ["\nPRIOR PERFORMANCE SIGNALS (TOP PERFORMERS & FAILURES):"]
                for ce in compacted_exps:
                    sh = ce.get("metrics", {}).get("sharpe", 0.0)
                    fit = ce.get("metrics", {}).get("fitness", 0.0)
                    reasons = ce.get("rejection_reasons", [])
                    status = (
                        "PASSED"
                        if ce.get("passed")
                        else ("FAILED: " + (reasons[0] if reasons else "Suboptimal"))
                    )
                    exp_lines.append(
                        f"- Experiment {ce.get('experiment_id')}: Sharpe={sh:.2f}, Fitness={fit:.2f}, Status={status}"
                    )
                experiments_section = "\n".join(exp_lines)

        user_prompt = (
            f"Formulate a novel quantitative alpha research thesis.\n"
            f"{theme_context}"
            f"{universe_context}"
            "Requirements:\n"
            "1. Scope: Focus strictly on cross-sectional single-stock equity anomalies verifiable using corporate disclosures, analyst consensus, price/volume dynamics, and equity option volatility.\n"
            "2. Anomaly Name: Concise academic terminology for the market anomaly.\n"
            "3. Economic Rationale: Sound intuition explaining why rational arbitrage is constrained and return predictability persists.\n"
            "4. Market Mechanism: Specific friction (e.g. institutional underreaction, liquidity supply imbalance, short-sale constraint, earnings revision drift, options hedging asymmetry).\n"
            "5. Target Categories & Field Descriptors: 2 to 4 target catalog categories and natural language descriptions of underlying accounting or market measures.\n"
            "6. Holding Horizon & Falsification Criteria: Testable conditions to refute the thesis."
            f"{memory_section}"
            f"{experiments_section}"
            f"{feedback_section}"
        )

        return system_prompt, user_prompt

    def generate_idea(
        self,
        theme: str | None = None,
        goal: Any | None = None,
        feedback: OrthogonalFeedbackPayload | None = None,
        temperature: float = 0.7,
        *,
        memory: Any | None = None,
        experiments: Sequence[Any] | None = None,
    ) -> LLMResearchIdea:
        """Call LLM client to synthesize a structured quantitative research thesis."""
        system_prompt, user_prompt = self.build_research_prompt(
            theme=theme,
            goal=goal,
            feedback=feedback,
            memory=memory,
            experiments=experiments,
        )

        idea = self.client.complete_json(
            system=system_prompt,
            user=user_prompt,
            response_model=LLMResearchIdea,
            temperature=temperature,
            metadata={
                "theme": theme,
                "attempt": feedback.attempt if feedback else 1,
            },
        )
        return idea


class SemanticResearchDeduplicator:
    """Evaluates semantic orthogonality of candidate research ideas against database research memory."""

    def __init__(
        self,
        memory: ResearchMemory | None = None,
        threshold: float = 0.78,
        max_retries: int = 4,
    ) -> None:
        self.memory = memory or ResearchMemory()
        self.threshold = threshold
        self.max_retries = max_retries

    def compute_idea_embedding(self, idea: LLMResearchIdea) -> np.ndarray:
        """Construct signature text and compute dense normalized embedding vector."""
        sig = (
            f"{idea.anomaly_name}: {idea.economic_rationale} | {idea.market_mechanism}"
        )
        return compute_dense_embedding(sig, dim=128)

    def check_similarity(
        self,
        idea: LLMResearchIdea,
        existing_items: Sequence[Any] | None = None,
    ) -> DeduplicationResult:
        """Compare candidate embedding against historical hypotheses and findings in memory using dual-band matching."""
        cand_vec = self.compute_idea_embedding(idea)
        if np.linalg.norm(cand_vec) < 1e-6:
            return DeduplicationResult(is_unique=True, max_similarity=0.0)

        cand_tokens = {
            t.lower()
            for t in idea.anomaly_name.split() + idea.economic_rationale.split()
            if len(t) > 2
        }

        items_to_check: list[tuple[str, str, str, str, np.ndarray, set[str]]] = []

        # 1. Hypotheses in Memory
        for h in getattr(self.memory, "hypotheses", []) or []:
            h_id = getattr(h, "hypothesis_id", "") or (
                h.get("hypothesis_id", "") if isinstance(h, dict) else ""
            )
            h_title = (
                getattr(h, "anomaly_name", None)
                or getattr(h, "title", None)
                or (h.get("anomaly_name") if isinstance(h, dict) else None)
                or (h.get("title") if isinstance(h, dict) else "")
                or ""
            )
            h_text = (
                getattr(h, "economic_rationale", None)
                or getattr(h, "rationale", None)
                or getattr(h, "statement", None)
                or (h.get("economic_rationale") if isinstance(h, dict) else None)
                or (h.get("rationale") if isinstance(h, dict) else None)
                or (h.get("statement") if isinstance(h, dict) else "")
                or ""
            )
            h_mech = getattr(h, "mechanism", "") or (
                h.get("mechanism", "") if isinstance(h, dict) else ""
            )
            sig = f"{h_title}: {h_text} | {h_mech}"
            vec = compute_dense_embedding(sig, dim=128)
            h_toks = {
                t.lower()
                for t in str(h_title).split() + str(h_text).split()
                if len(t) > 2
            }
            items_to_check.append(
                (str(h_id), str(h_title), str(h_text), str(h_mech), vec, h_toks)
            )

        # 2. Findings in Memory
        for f in getattr(self.memory, "findings", []) or []:
            f_id = getattr(f, "finding_id", "") or (
                f.get("finding_id", "") if isinstance(f, dict) else ""
            )
            f_title = getattr(f, "anomaly_name", "") or (
                f.get("anomaly_name", "") if isinstance(f, dict) else ""
            )
            f_text = getattr(f, "evidence_summary", "") or (
                f.get("evidence_summary", "") if isinstance(f, dict) else ""
            )
            f_mech = getattr(f, "mechanism", "") or (
                f.get("mechanism", "") if isinstance(f, dict) else ""
            )
            sig = f"{f_title}: {f_text} | {f_mech}"
            vec = compute_dense_embedding(sig, dim=128)
            f_toks = {
                t.lower()
                for t in str(f_title).split() + str(f_text).split()
                if len(t) > 2
            }
            items_to_check.append(
                (str(f_id), str(f_title), str(f_text), str(f_mech), vec, f_toks)
            )

        # 3. Explicit existing items
        if existing_items:
            for item in existing_items:
                i_title = str(
                    getattr(item, "anomaly_name", getattr(item, "title", str(item)))
                )
                i_text = str(
                    getattr(item, "economic_rationale", getattr(item, "statement", ""))
                )
                i_mech = str(
                    getattr(item, "mechanism", getattr(item, "market_mechanism", ""))
                )
                sig = f"{i_title}: {i_text} | {i_mech}"
                vec = compute_dense_embedding(sig, dim=128)
                i_toks = {
                    t.lower() for t in i_title.split() + i_text.split() if len(t) > 2
                }
                items_to_check.append(
                    ("ext-item", i_title, i_text, i_mech, vec, i_toks)
                )

        if not items_to_check:
            return DeduplicationResult(is_unique=True, max_similarity=0.0)

        max_sim = -1.0
        best_match_id: str | None = None
        best_match_title: str | None = None
        best_match_text: str | None = None

        for item_id, title, text, mech, vec, toks in items_to_check:
            norm_v = np.linalg.norm(vec)
            if norm_v < 1e-6:
                continue
            cos_sim = float(np.dot(cand_vec, vec) / (np.linalg.norm(cand_vec) * norm_v))

            # Dual-band sparse lexical overlap (Jaccard)
            intersection = len(cand_tokens & toks)
            union = len(cand_tokens | toks)
            jaccard = (intersection / union) if union > 0 else 0.0

            # Mechanism exact match bonus
            mech_match = bool(
                mech
                and idea.market_mechanism
                and mech.strip().lower() == idea.market_mechanism.strip().lower()
            )
            mech_bonus = 0.15 if mech_match else 0.0

            # Combined hybrid similarity score
            effective_sim = min(
                1.0, max(cos_sim, 0.5 * cos_sim + 0.5 * jaccard) + mech_bonus
            )

            if effective_sim > max_sim:
                max_sim = effective_sim
                best_match_id = item_id
                best_match_title = title
                best_match_text = text

        is_unique = max_sim <= self.threshold
        feedback: OrthogonalFeedbackPayload | None = None
        if not is_unique:
            feedback = OrthogonalFeedbackPayload(
                attempt=1,
                max_retries=self.max_retries,
                max_similarity=max_sim,
                matched_anomaly_name=best_match_title or "Prior Research Thesis",
                matched_economic_rationale=best_match_text or "",
                rejected_mechanisms=[idea.market_mechanism, idea.anomaly_name],
                suggested_alternative_themes=[
                    "Options Implied Volatility Smirk",
                    "Analyst Forecast Dispersion",
                    "Supply Chain Order Lag",
                    "Short Interest Crowding",
                    "Corporate Cash Reinvestment Friction",
                ],
            )

        return DeduplicationResult(
            is_unique=is_unique,
            max_similarity=max(0.0, max_sim),
            matched_item_id=best_match_id,
            matched_title=best_match_title,
            matched_mechanism=idea.market_mechanism,
            feedback_payload=feedback,
        )

    def generate_orthogonal_idea(
        self,
        generator: PureLLMResearchGenerator,
        theme: str | None = None,
        goal: Any | None = None,
        *,
        memory: Any | None = None,
        experiments: Sequence[Any] | None = None,
    ) -> tuple[LLMResearchIdea, DeduplicationResult]:
        """Execute the orthogonal research feedback loop until a unique research idea is achieved."""
        feedback: OrthogonalFeedbackPayload | None = None
        last_result: DeduplicationResult | None = None
        last_idea: LLMResearchIdea | None = None
        effective_mem = memory if memory is not None else self.memory

        for attempt in range(1, self.max_retries + 1):
            if feedback is not None:
                feedback = feedback.model_copy(update={"attempt": attempt})

            idea = generator.generate_idea(
                theme=theme,
                goal=goal,
                feedback=feedback,
                temperature=min(1.0, 0.7 + (attempt - 1) * 0.1),
                memory=effective_mem,
                experiments=experiments,
            )
            last_idea = idea
            dedup_res = self.check_similarity(idea)
            last_result = dedup_res

            if dedup_res.is_unique:
                logger.info(
                    "Synthesized unique orthogonal research thesis: '%s' (max_sim=%.3f <= %.2f)",
                    idea.anomaly_name,
                    dedup_res.max_similarity,
                    self.threshold,
                )
                return idea, dedup_res

            logger.info(
                "Semantic collision detected on attempt %d/%d (max_sim=%.3f > %.2f). Matched: '%s'. Retrying with orthogonal constraints.",
                attempt,
                self.max_retries,
                dedup_res.max_similarity,
                self.threshold,
                dedup_res.matched_title,
            )
            feedback = dedup_res.feedback_payload

        assert last_idea is not None
        assert last_result is not None
        return last_idea, last_result


def assemble_research_packet_from_llm_idea(
    idea: LLMResearchIdea,
    catalog: BrainCatalog | None = None,
    lineage_id: str | None = None,
    call_id: str | None = None,
    iteration_id: str | None = None,
    theme: str | None = None,
    min_sharpe: float = 1.25,
) -> ResearchPacket:
    """Transform structured LLM research idea into complete ResearchPacket artifact."""
    cat = catalog or default_catalog()
    packet_id = f"pkt-{uuid4().hex[:12]}"
    now = datetime.now(timezone.utc)

    # 1. Search WorldQuant Catalog Datafields using vector semantics
    import re

    from brain_research.application.context_compiler import (
        CANONICAL_FUNDAMENTAL_FIELDS,
        _metric_stem,
    )

    cat_field_map = {
        getattr(f, "name", ""): f for f in (getattr(cat, "fields", []) or [])
    }
    allowed_cat_keys = {
        re.sub(r"[^a-z0-9]+", "_", str(c).lower()).strip("_")
        for c in (idea.target_categories or [])
        if str(c).strip()
    }

    def _is_valid_synthesis_field(fname: str, hit_cat: str = "") -> bool:
        f_low = fname.lower()
        if (
            f_low.startswith(("fn_", "fnd2_", "fnd6_new", "fnd6_cptnew", "pv13_"))
            or f_low.endswith(("_flag", "_ft", "_currency", "_code", "_person", "_bk", "_company_count"))
            or "deferred_tax" in f_low
        ):
            return False
        f_obj = cat_field_map.get(fname)
        if f_obj is not None:
            if getattr(f_obj, "is_event", False) is True:
                return False
            ds_id = str(getattr(f_obj, "dataset_id", "") or "").lower()
            subcat = str(getattr(f_obj, "subcategory", "") or "").lower()
            desc_low = str(getattr(f_obj, "description", "") or "").lower()
            if ds_id == "fundamental2" or "footnote" in subcat or "forecast type" in desc_low:
                return False
            f_cat = str(getattr(f_obj, "category", "") or hit_cat or "").strip()
            if allowed_cat_keys and f_cat:
                f_cat_key = re.sub(r"[^a-z0-9]+", "_", f_cat.lower()).strip("_")
                if f_cat_key and f_cat_key not in ("unknown", "other") and not any(
                    ac in f_cat_key or f_cat_key in ac for ac in allowed_cat_keys
                ):
                    return False
            cov = getattr(f_obj, "coverage", None)
            if cov is not None:
                eff_cov = (
                    0.90
                    if f_low in CANONICAL_FUNDAMENTAL_FIELDS and float(cov) >= 0.50
                    else float(cov)
                )
                if eff_cov < 0.65:
                    return False
        elif allowed_cat_keys and hit_cat:
            h_cat_key = re.sub(r"[^a-z0-9]+", "_", hit_cat.lower()).strip("_")
            if h_cat_key and h_cat_key not in ("unknown", "other") and not any(
                ac in h_cat_key or h_cat_key in ac for ac in allowed_cat_keys
            ):
                return False
        return True

    matched_fields: list[str] = []
    seen_matched_stems: set[str] = set()
    queries = [
        *idea.target_data_descriptions,
        *idea.target_field_keywords,
        idea.anomaly_name,
    ]
    for q in queries[:4]:
        try:
            hits = search_vector_datafields(q, top_k=5)
            for hit in hits:
                fname = hit.get("name") or hit.get("id")
                hit_cat = str(hit.get("category", "") or "")
                if fname and fname not in matched_fields and _is_valid_synthesis_field(str(fname), hit_cat):
                    f_stem = _metric_stem(str(fname))
                    if f_stem not in seen_matched_stems:
                        matched_fields.append(str(fname))
                        seen_matched_stems.add(f_stem)
        except Exception:
            pass

    # Fallback to catalog category fields ONLY if both vector search AND idea keywords are sparse/empty
    if len(matched_fields) < 3 and not idea.target_field_keywords:
        for cat_name in idea.target_categories:
            matching_cat_fields = [
                f.name
                for f in cat.fields
                if f.category and f.category.lower() == cat_name.lower()
            ]
            for f_name in matching_cat_fields[:6]:
                if f_name not in matched_fields:
                    matched_fields.append(f_name)

    # Preserve LLM research keywords while incorporating vector-matched catalog fields
    target_kws: list[str] = []
    for kw in idea.target_field_keywords:
        if kw and kw not in target_kws:
            target_kws.append(kw)
    for mf in matched_fields:
        if mf and mf not in target_kws:
            target_kws.append(mf)

    # 2. Construct ResearchClaim objects
    claims: list[ResearchClaim] = [
        ResearchClaim(
            claim_id=f"clm-{uuid4().hex[:8]}",
            text=f"Economic Rationale: {idea.economic_rationale}",
            source_ids=[f"synthetic://llm-research/{packet_id}"],
            as_of=now,
            leakage_checked=True,
        ),
        ResearchClaim(
            claim_id=f"clm-{uuid4().hex[:8]}",
            text=f"Market Mechanism: {idea.market_mechanism}",
            source_ids=[f"synthetic://llm-research/{packet_id}"],
            as_of=now,
            leakage_checked=True,
        ),
    ]

    # 3. Horizon & Direction
    horizon_days = max(1, min(252, idea.holding_horizon_days))
    exp_dir = (
        ExpectedDirection.POSITIVE
        if idea.expected_direction == "POSITIVE"
        else ExpectedDirection.NEGATIVE
    )

    falsifications = [
        FalsificationCriterion(
            metric="sharpe",
            operator="<",
            threshold=min_sharpe,
            window=f"{horizon_days}d",
        )
    ]

    packet = ResearchPacket(
        packet_id=packet_id,
        source_manifest=[f"synthetic://llm-research/{packet_id}"],
        claims=claims,
        hypothesis=f"{idea.anomaly_name}: {idea.economic_rationale}",
        title=idea.anomaly_name,
        abstract=idea.economic_rationale,
        mechanism=idea.market_mechanism,
        expected_direction=exp_dir,
        horizon=Horizon(value=horizon_days, unit=HorizonUnit.DAYS),
        falsification_criteria=falsifications,
        target_categories=idea.target_categories[:16],
        target_field_keywords=(
            target_kws[:16]
            if target_kws
            else (
                matched_fields[:16]
                if matched_fields
                else idea.target_field_keywords[:16]
            )
        ),
        target_data_descriptions=idea.target_data_descriptions[:16],
        evidence_quality=EvidenceQuality.SYNTHETIC_LLM_DEDUPLICATED,
        supporting_claim_ids=[c.claim_id for c in claims],
        created_at=now,
        lineage_id=lineage_id or f"lineage-{packet_id}",
        call_id=call_id or f"research-{packet_id}",
        iteration_id=iteration_id,
        theme=theme or idea.factor_category,
    )

    return packet
