"""Pure-LLM autonomous quantitative research synthesis and semantic deduplication engine."""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any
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
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.memory_semantic import compute_dense_embedding
from brain_research.domain.models_core import StrictModel
from brain_research.domain.models_research import (
    EvidenceQuality,
    ExpectedDirection,
    FalsificationCriterion,
    Horizon,
    HorizonUnit,
    ResearchClaim,
    ResearchPacket,
)
from brain_research.llm_contracts.synthesis import (
    LLMResearchIdea as LLMResearchIdea,
)

logger = logging.getLogger(__name__)


class OrthogonalFeedbackPayload(StrictModel):
    """Diagnostic feedback instructing LLM to pivot to structurally orthogonal research mechanisms."""

    attempt: int
    max_retries: int
    max_similarity: float
    matched_anomaly_name: str
    matched_economic_rationale: str
    rejected_mechanisms: list[str] = Field(default_factory=list)
    suggested_alternative_topics: list[str] = Field(default_factory=list)


class DeduplicationResult(StrictModel):
    """Outcome of semantic cosine similarity and collision verification."""

    is_unique: bool
    max_similarity: float
    matched_item_id: str | None = None
    matched_title: str | None = None
    matched_mechanism: str | None = None
    feedback_payload: OrthogonalFeedbackPayload | None = None


def _safe_get_list(obj: Any, key: str) -> list[Any]:
    """Extract a list from a dict or domain object safely."""
    if obj is None:
        return []
    if isinstance(obj, dict):
        val = obj.get(key)
    else:
        val = getattr(obj, key, None)
    return list(val) if isinstance(val, (list, tuple)) else []


def _hypothesis_identity(h: Any) -> tuple[str, str]:
    """Hypothesis id and statement from a dict or object."""
    if isinstance(h, dict):
        return (
            str(h.get("hypothesis_id", "")).strip(),
            str(h.get("statement", "")).strip(),
        )
    return (
        str(getattr(h, "hypothesis_id", "")).strip(),
        str(getattr(h, "statement", "")).strip(),
    )


def _recent_hypothesis_statements(
    hypotheses: list[Any], max_hypotheses: int
) -> list[dict[str, Any]]:
    """Newest meaningful hypotheses, oldest first; boilerplate lineage ones only as fallback."""
    valid_hyps: list[dict[str, Any]] = []
    # Traverse hypotheses from newest to oldest to pick the most recent meaningful ones
    for h in reversed(hypotheses):
        hid, stmt = _hypothesis_identity(h)
        if not stmt:
            continue
        # Filter out boilerplate lineage hypotheses
        if stmt.lower().startswith("historical experiment hypothesis lineage"):
            continue
        valid_hyps.append({"hypothesis_id": hid, "statement": stmt})
        if len(valid_hyps) >= max_hypotheses:
            break

    # If all hypotheses were boilerplate, fall back to raw recent hypotheses so we don't return empty
    if not valid_hyps and hypotheses:
        for h in reversed(hypotheses):
            hid, stmt = _hypothesis_identity(h)
            if stmt:
                valid_hyps.append({"hypothesis_id": hid, "statement": stmt})
                if len(valid_hyps) >= max_hypotheses:
                    break
    return list(reversed(valid_hyps))


def compact_research_memory_summary(
    memory: Any | None,
    *,
    max_hypotheses: int = 5,
    max_findings: int = 5,
) -> dict[str, Any]:
    """Extract a concise executive summary from ResearchMemory or dict to avoid dumping raw JSON."""
    if memory is None:
        return {}

    hypotheses = _safe_get_list(memory, "hypotheses")
    findings = _safe_get_list(memory, "findings")
    submitted = _safe_get_list(memory, "submitted_alpha_exprs")
    promising = _safe_get_list(memory, "promising_alphas")

    recent_hyps = _recent_hypothesis_statements(hypotheses, max_hypotheses)

    raw_findings: list[str] = []
    falsified_mechanisms: list[str] = []

    for f in findings:
        if isinstance(f, str):
            text = f.strip()
            failures: list[Any] = []
        elif isinstance(f, dict):
            text = str(
                f.get("conclusion")
                or f.get("summary")
                or f.get("evidence_summary")
                or f.get("text")
                or ""
            ).strip()
            failures = f.get("failure_patterns") or f.get("rejection_reasons") or []
        else:
            text = str(
                getattr(f, "conclusion", None)
                or getattr(f, "summary", None)
                or getattr(f, "evidence_summary", None)
                or getattr(f, "text", "")
                or ""
            ).strip()
            failures = (
                getattr(f, "failure_patterns", None)
                or getattr(f, "rejection_reasons", None)
                or []
            )

        if not text:
            continue

        is_falsified = bool(failures) or any(
            w in text.lower() for w in ("falsified", "fails", "failed", "rejected")
        )

        if is_falsified:
            falsified_mechanisms.append(text)
        else:
            raw_findings.append(text)

    # Exclusive partitioning and deduplication without mid-string truncation
    unique_findings = list(dict.fromkeys(raw_findings))
    unique_falsified = list(dict.fromkeys(falsified_mechanisms))

    return {
        "hypotheses_count": len(hypotheses),
        "recent_hypotheses": recent_hyps,
        "key_findings": unique_findings[-max_findings:],
        "falsified_mechanisms": unique_falsified[-max_findings:],
        "submitted_alphas_count": len(submitted),
        "promising_alphas_count": len(promising),
    }


class _ResearchPromptBuild:
    """Method-object form of `PureLLMResearchGenerator.build_research_prompt`: locals become attributes, phases become methods."""

    def __init__(self, owner: "PureLLMResearchGenerator") -> None:
        self.owner = owner

    def run(
        self,
        topic: str | None = None,
        goal: Any | None = None,
        feedback: OrthogonalFeedbackPayload | None = None,
        *,
        memory: Any | None = None,
        experiments: Sequence[Any] | None = None,
    ) -> tuple[str, str]:
        self.topic = topic
        self.goal = goal
        self.feedback = feedback
        self.memory = memory
        self.experiments = experiments
        self._build_system_prompt()

        self._build_feedback_section()

        self._build_memory_section()

        self._build_experiments_section()

        self.user_prompt = (
            f"Formulate a novel quantitative alpha research thesis.\n"
            f"{self.topic_context}"
            f"{self.universe_context}"
            "Requirements:\n"
            "1. Scope: Focus strictly on cross-sectional single-stock equity anomalies verifiable using corporate disclosures, analyst consensus, price/volume dynamics, and equity option volatility.\n"
            "2. Anomaly Name: Concise academic terminology for the market anomaly.\n"
            "3. Economic Rationale: Sound intuition explaining why rational arbitrage is constrained and return predictability persists.\n"
            "4. Market Mechanism: Specific friction (e.g. institutional underreaction, liquidity supply imbalance, short-sale constraint, earnings revision drift, options hedging asymmetry).\n"
            "5. Target Categories & Field Descriptors: 2 to 4 target catalog categories and natural language descriptions of underlying accounting or market measures.\n"
            "6. Holding Horizon: Expected holding horizon in trading days (e.g. 10 to 60 days).\n"
            f"{self.memory_section}"
            f"{self.experiments_section}"
            f"{self.feedback_section}"
        )

        return self.system_prompt, self.user_prompt

    def _build_system_prompt(self) -> None:
        """Build the catalog, topic and universe context and the system prompt."""
        self.cat_field_categories = sorted(
            {
                f.category.upper()
                for f in self.owner.catalog.fields
                if f.category
                and str(f.category).lower() not in ("unknown", "other", "")
            }
        )
        self.catalog_section = (
            f"Available Catalog Categories: {', '.join(self.cat_field_categories)}"
            if self.cat_field_categories
            else "Available Catalog Categories: FUNDAMENTAL, ANALYST, PRICE, VOLUME, VOLATILITY, OPTIONS, MODEL"
        )

        self.effective_topic = self.topic
        self.clean_topic = (
            str(self.effective_topic).strip() if self.effective_topic else ""
        )
        if self.clean_topic.upper() in (
            "AUTONOMOUS-DATA-DRIVEN-EXPLORATION",
            "GENERAL QUANTITATIVE FACTOR",
            "NONE",
            "",
        ):
            self.clean_topic = ""

        self.topic_context = (
            f"Optional Topic / Domain: {self.clean_topic}\n" if self.clean_topic else ""
        )
        self.universe_context = (
            f"Target Universe: {getattr(self.goal, 'target_universe', 'TOP3000')}\n"
            f"Target Region: {getattr(self.goal, 'target_region', 'USA')}\n"
        )

        self.system_prompt = (
            "You are a WorldQuant BRAIN Lead Quantitative Researcher formulating novel, "
            "falsifiable mathematical investment hypotheses for cross-sectional equity alpha models.\n"
            "Return only the requested JSON schema matching LLMResearchIdea.\n"
            "Formulate genuine economic, behavioral, structural, or market-microstructure mechanisms.\n"
            "Do not prescribe static formulas or sample alphas. Rely on econometric principles, "
            "capital market frictions, informed institutional flow, and corporate disclosure dynamics.\n\n"
            f"{self.catalog_section}"
        )

    def _build_feedback_section(self) -> None:
        """Add the orthogonal-direction feedback from rejected research attempts."""
        self.feedback_section = ""
        if self.feedback is not None:
            self.rejected_str = (
                ", ".join(f"'{m}'" for m in self.feedback.rejected_mechanisms)
                if self.feedback.rejected_mechanisms
                else "'Similar factor mechanisms'"
            )
            self.alt_str = (
                ", ".join(self.feedback.suggested_alternative_topics)
                if self.feedback.suggested_alternative_topics
                else "Alternative market anomalies"
            )
            self.feedback_section = (
                f"\n\nORTHOGONAL QUANTITATIVE RESEARCH DIRECTIVE (Attempt {self.feedback.attempt}/{self.feedback.max_retries}):\n"
                f"The previously proposed thesis collided semantically (cosine similarity: {self.feedback.max_similarity:.2f} > threshold) "
                f"with existing database research:\n"
                f"- Colliding Prior Thesis: '{self.feedback.matched_anomaly_name}'\n"
                f"- Prior Rationale: '{self.feedback.matched_economic_rationale[:300]}'\n\n"
                f"MANDATORY REQUIREMENT: Formulate a distinct, structurally orthogonal research hypothesis.\n"
                f"- Negative Constraints: Do NOT reuse mechanisms based on [{self.rejected_str}].\n"
                f"- Suggested Alternative Domains: [{self.alt_str}].\n"
            )

    def _build_memory_section(self) -> None:
        """Summarize prior research memory for the prompt."""
        self.memory_section = ""
        if self.memory is not None:
            self.mem_summary = compact_research_memory_summary(
                self.memory, max_hypotheses=3, max_findings=3
            )
            self.harvested_count = self.mem_summary.get(
                "submitted_alphas_count", 0
            ) or self.mem_summary.get("promising_alphas_count", 0)
            if (
                self.mem_summary.get("recent_hypotheses")
                or self.mem_summary.get("key_findings")
                or self.mem_summary.get("falsified_mechanisms")
                or self.harvested_count > 0
            ):
                self.mem_lines = ["\nPRIOR RESEARCH EXECUTIVE SUMMARY:"]
                if self.mem_summary.get("recent_hypotheses"):
                    self.mem_lines.append(
                        f"- Prior Hypotheses Count: {self.mem_summary.get('hypotheses_count', 0)}"
                    )
                    for self.rh in self.mem_summary.get("recent_hypotheses", []):
                        self.mem_lines.append(
                            f"  * [{self.rh.get('hypothesis_id')}]: {self.rh.get('statement')}"
                        )
                if self.mem_summary.get("key_findings"):
                    for self.kf in self.mem_summary.get("key_findings", []):
                        self.mem_lines.append(f"  * Finding: {self.kf}")
                if self.mem_summary.get("falsified_mechanisms"):
                    self.mem_lines.append(
                        "\nFALSIFIED PRIOR MECHANISMS (Negative Falsifications to Strictly Avoid):"
                    )
                    for self.fm in self.mem_summary.get("falsified_mechanisms", []):
                        self.mem_lines.append(f"  * [FALSIFIED]: {self.fm}")
                    self.mem_lines.append(
                        "- ANTI-REPETITION MANDATE: Do NOT formulate hypotheses relying on or coupling with any mechanism listed under FALSIFIED PRIOR MECHANISMS."
                    )
                if self.harvested_count > 0:
                    self.mem_lines.append(
                        f"\nHARVESTED ALPHAS NOTICE: {self.harvested_count} alpha(s) have been successfully qualified/harvested in prior research. "
                        "Do NOT duplicate or formulate incremental variations of existing factor families. Formulate hypotheses exploring strictly orthogonal, unexploited economic anomalies."
                    )
                self.memory_section = "\n".join(self.mem_lines)

    def _build_experiments_section(self) -> None:
        """Summarize prior performance signals from historical experiments."""
        self.experiments_section = ""
        if self.experiments:
            self.compacted_exps = compact_historical_experiments(
                self.experiments,
                top_k_sharpe=3,
                top_k_failures=2,
                category=self.clean_topic
                if self.clean_topic and "AUTONOMOUS" not in self.clean_topic.upper()
                else None,
                enforce_factor_diversity=True,
            )
            if self.compacted_exps:
                self.exp_lines = [
                    "\nPRIOR PERFORMANCE SIGNALS (TOP PERFORMERS & FAILURES):"
                ]
                for self.ce in self.compacted_exps:
                    self.sh = self.ce.get("metrics", {}).get("sharpe", 0.0)
                    self.fit = self.ce.get("metrics", {}).get("fitness", 0.0)
                    self.reasons = self.ce.get("rejection_reasons", [])
                    self.status = (
                        "PASSED"
                        if self.ce.get("passed")
                        else (
                            "FAILED: "
                            + (self.reasons[0] if self.reasons else "Suboptimal")
                        )
                    )
                    self.fields = self.ce.get("fields")
                    if self.fields is None and "expression" in self.ce:
                        self.tokens = re.findall(
                            r"[a-zA-Z_][a-zA-Z0-9_]*",
                            str(self.ce.get("expression", "")),
                        )
                        self.fields = sorted(
                            {
                                t.lower()
                                for t in self.tokens
                                if t.lower()
                                not in {
                                    "group_neutralize",
                                    "ts_decay_linear",
                                    "signed_power",
                                    "group_rank",
                                    "rank",
                                    "zscore",
                                    "ts_zscore",
                                    "ts_delta",
                                    "ts_mean",
                                    "ts_backfill",
                                    "multiply",
                                    "divide",
                                    "subtract",
                                    "add",
                                    "max",
                                    "min",
                                    "abs",
                                    "subindustry",
                                    "industry",
                                    "sector",
                                    "market",
                                }
                            }
                        )
                    self.fields_str = (
                        f", Fields=[{', '.join(self.fields)}]" if self.fields else ""
                    )
                    self.exp_lines.append(
                        f"- Experiment {self.ce.get('experiment_id')}: Sharpe={self.sh:.2f}, Fitness={self.fit:.2f}, Status={self.status}{self.fields_str}"
                    )
                self.exp_lines.append(
                    "- ANTI-ANCHORING DIRECTIVE: Do NOT replicate the datafields or mechanisms of prior experiments. "
                    "Formulate structurally orthogonal hypotheses exploring unexhausted catalog categories."
                )
                self.experiments_section = "\n".join(self.exp_lines)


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
        topic: str | None = None,
        goal: Any | None = None,
        feedback: OrthogonalFeedbackPayload | None = None,
        *,
        memory: Any | None = None,
        experiments: Sequence[Any] | None = None,
    ) -> tuple[str, str]:
        """Construct pure English research generation prompt conforming strictly to LLM_PROMPT_RULES."""
        return _ResearchPromptBuild(self).run(
            topic=topic,
            goal=goal,
            feedback=feedback,
            memory=memory,
            experiments=experiments,
        )

    def generate_idea(
        self,
        topic: str | None = None,
        goal: Any | None = None,
        feedback: OrthogonalFeedbackPayload | None = None,
        temperature: float = 0.7,
        *,
        memory: Any | None = None,
        experiments: Sequence[Any] | None = None,
    ) -> LLMResearchIdea:
        """Call LLM client to synthesize a structured quantitative research thesis."""
        effective_topic = topic
        clean_topic = str(effective_topic).strip() if effective_topic else ""
        if clean_topic.upper() in (
            "AUTONOMOUS-DATA-DRIVEN-EXPLORATION",
            "GENERAL QUANTITATIVE FACTOR",
            "NONE",
            "",
        ):
            clean_topic = ""

        system_prompt, user_prompt = self.build_research_prompt(
            topic=clean_topic or None,
            goal=goal,
            feedback=feedback,
            memory=memory,
            experiments=experiments,
        )

        metadata: dict[str, Any] = {
            "topic": clean_topic or "autonomous_research",
            "attempt": feedback.attempt if feedback else 1,
        }
        if clean_topic:
            metadata["category"] = clean_topic

        idea = self.client.complete_json(
            system=system_prompt,
            user=user_prompt,
            response_model=LLMResearchIdea,
            temperature=temperature,
            metadata=metadata,
        )
        return idea


class _SimilarityCheck:
    """Method-object form of `SemanticResearchDeduplicator.check_similarity`: locals become attributes, phases become methods."""

    def __init__(self, owner: "SemanticResearchDeduplicator") -> None:
        self.owner = owner

    def run(
        self,
        idea: LLMResearchIdea,
        existing_items: Sequence[Any] | None = None,
        *,
        memory: Any | None = None,
    ) -> DeduplicationResult:
        self.idea = idea
        self.existing_items = existing_items
        self.memory = memory
        self.cand_vec = self.owner.compute_idea_embedding(self.idea)
        if np.linalg.norm(self.cand_vec) < 1e-6:
            return DeduplicationResult(is_unique=True, max_similarity=0.0)

        self.cand_tokens = {
            t.lower()
            for t in self.idea.anomaly_name.split()
            + self.idea.economic_rationale.split()
            if len(t) > 2
        }

        self.items_to_check: list[tuple[str, str, str, str, np.ndarray, set[str]]] = []
        self.active_mem = self.memory if self.memory is not None else self.owner.memory

        # 1. Hypotheses in Memory
        self._collect_hypothesis_items()

        # 2. Findings in Memory
        self._collect_finding_items()

        # 3. Explicit or initialized existing items (ADR-215 long-horizon deduplication)
        self._collect_external_items()

        if not self.items_to_check:
            return DeduplicationResult(is_unique=True, max_similarity=0.0)

        self._find_closest_item()

        self.is_unique = self.max_sim <= self.owner.threshold
        self.feedback: OrthogonalFeedbackPayload | None = None
        if not self.is_unique:
            self.feedback = OrthogonalFeedbackPayload(
                attempt=1,
                max_retries=self.owner.max_retries,
                max_similarity=self.max_sim,
                matched_anomaly_name=self.best_match_title or "Prior Research Thesis",
                matched_economic_rationale=self.best_match_text or "",
                rejected_mechanisms=[
                    self.idea.market_mechanism,
                    self.idea.anomaly_name,
                ],
                suggested_alternative_topics=[
                    "Options Implied Volatility Smirk",
                    "Analyst Forecast Dispersion",
                    "Supply Chain Order Lag",
                    "Short Interest Crowding",
                    "Corporate Cash Reinvestment Friction",
                ],
            )

        return DeduplicationResult(
            is_unique=self.is_unique,
            max_similarity=max(0.0, self.max_sim),
            matched_item_id=self.best_match_id,
            matched_title=self.best_match_title,
            matched_mechanism=self.idea.market_mechanism,
            feedback_payload=self.feedback,
        )

    def _collect_hypothesis_items(self) -> None:
        """Embed the remembered hypotheses for comparison."""
        for self.h in _safe_get_list(self.active_mem, "hypotheses"):
            self.h_id = getattr(self.h, "hypothesis_id", "") or (
                self.h.get("hypothesis_id", "") if isinstance(self.h, dict) else ""
            )
            self.h_title = (
                getattr(self.h, "anomaly_name", None)
                or getattr(self.h, "title", None)
                or (self.h.get("anomaly_name") if isinstance(self.h, dict) else None)
                or (self.h.get("title") if isinstance(self.h, dict) else "")
                or ""
            )
            self.h_text = (
                getattr(self.h, "economic_rationale", None)
                or getattr(self.h, "rationale", None)
                or getattr(self.h, "statement", None)
                or (
                    self.h.get("economic_rationale")
                    if isinstance(self.h, dict)
                    else None
                )
                or (self.h.get("rationale") if isinstance(self.h, dict) else None)
                or (self.h.get("statement") if isinstance(self.h, dict) else "")
                or ""
            )
            self.h_mech = getattr(self.h, "mechanism", "") or (
                self.h.get("mechanism", "") if isinstance(self.h, dict) else ""
            )
            self.sig = f"{self.h_title}: {self.h_text} | {self.h_mech}"
            self.vec = compute_dense_embedding(self.sig, dim=128)
            self.h_toks = {
                t.lower()
                for t in str(self.h_title).split() + str(self.h_text).split()
                if len(t) > 2
            }
            self.items_to_check.append(
                (
                    str(self.h_id),
                    str(self.h_title),
                    str(self.h_text),
                    str(self.h_mech),
                    self.vec,
                    self.h_toks,
                )
            )

    def _collect_finding_items(self) -> None:
        """Embed the remembered findings for comparison."""
        for self.f in _safe_get_list(self.active_mem, "findings"):
            self.f_id = getattr(self.f, "finding_id", "") or (
                self.f.get("finding_id", "") if isinstance(self.f, dict) else ""
            )
            self.f_title = getattr(self.f, "anomaly_name", "") or (
                self.f.get("anomaly_name", "") if isinstance(self.f, dict) else ""
            )
            self.f_text = getattr(self.f, "evidence_summary", "") or (
                self.f.get("evidence_summary", "") if isinstance(self.f, dict) else ""
            )
            self.f_mech = getattr(self.f, "mechanism", "") or (
                self.f.get("mechanism", "") if isinstance(self.f, dict) else ""
            )
            self.sig = f"{self.f_title}: {self.f_text} | {self.f_mech}"
            self.vec = compute_dense_embedding(self.sig, dim=128)
            self.f_toks = {
                t.lower()
                for t in str(self.f_title).split() + str(self.f_text).split()
                if len(t) > 2
            }
            self.items_to_check.append(
                (
                    str(self.f_id),
                    str(self.f_title),
                    str(self.f_text),
                    str(self.f_mech),
                    self.vec,
                    self.f_toks,
                )
            )

    def _collect_external_items(self) -> None:
        """Embed externally supplied items for comparison."""
        self.check_items = (
            list(self.existing_items)
            if self.existing_items is not None
            else self.owner.existing_items
        )
        if self.check_items:
            for self.item in self.check_items:
                if isinstance(self.item, dict):
                    self.i_title = str(
                        self.item.get("anomaly_name") or self.item.get("title") or ""
                    )
                    self.i_text = str(
                        self.item.get("economic_rationale")
                        or self.item.get("statement")
                        or ""
                    )
                    self.i_mech = str(
                        self.item.get("mechanism")
                        or self.item.get("market_mechanism")
                        or ""
                    )
                else:
                    self.i_title = str(
                        getattr(
                            self.item,
                            "anomaly_name",
                            getattr(self.item, "title", str(self.item)),
                        )
                    )
                    self.i_text = str(
                        getattr(
                            self.item,
                            "economic_rationale",
                            getattr(self.item, "statement", ""),
                        )
                    )
                    self.i_mech = str(
                        getattr(
                            self.item,
                            "mechanism",
                            getattr(self.item, "market_mechanism", ""),
                        )
                    )
                self.sig = f"{self.i_title}: {self.i_text} | {self.i_mech}"
                self.vec = compute_dense_embedding(self.sig, dim=128)
                self.i_toks = {
                    t.lower()
                    for t in self.i_title.split() + self.i_text.split()
                    if len(t) > 2
                }
                self.items_to_check.append(
                    (
                        "ext-item",
                        self.i_title,
                        self.i_text,
                        self.i_mech,
                        self.vec,
                        self.i_toks,
                    )
                )

    def _find_closest_item(self) -> None:
        """Find the most similar remembered item by blended embedding/token similarity."""
        self.max_sim = -1.0
        self.best_match_id: str | None = None
        self.best_match_title: str | None = None
        self.best_match_text: str | None = None

        for (
            self.item_id,
            self.title,
            self.text,
            self.mech,
            self.vec,
            self.toks,
        ) in self.items_to_check:
            self.norm_v = np.linalg.norm(self.vec)
            if self.norm_v < 1e-6:
                continue
            self.cos_sim = float(
                np.dot(self.cand_vec, self.vec)
                / (np.linalg.norm(self.cand_vec) * self.norm_v)
            )

            # Dual-band sparse lexical overlap (Jaccard)
            self.intersection = len(self.cand_tokens & self.toks)
            self.union = len(self.cand_tokens | self.toks)
            self.jaccard = (self.intersection / self.union) if self.union > 0 else 0.0

            # Mechanism exact match bonus
            self.mech_match = bool(
                self.mech
                and self.idea.market_mechanism
                and self.mech.strip().lower()
                == self.idea.market_mechanism.strip().lower()
            )
            self.mech_bonus = 0.15 if self.mech_match else 0.0

            # Combined hybrid similarity score
            self.effective_sim = min(
                1.0,
                max(self.cos_sim, 0.5 * self.cos_sim + 0.5 * self.jaccard)
                + self.mech_bonus,
            )

            if self.effective_sim > self.max_sim:
                self.max_sim = self.effective_sim
                self.best_match_id = self.item_id
                self.best_match_title = self.title
                self.best_match_text = self.text


class SemanticResearchDeduplicator:
    """Evaluates semantic orthogonality of candidate research ideas against database research memory."""

    def __init__(
        self,
        memory: ResearchMemory | None = None,
        threshold: float = 0.78,
        max_retries: int = 4,
        existing_items: Sequence[Any] | None = None,
    ) -> None:
        self.memory = memory or ResearchMemory()
        self.threshold = threshold
        self.max_retries = max_retries
        self.existing_items = list(existing_items or [])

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
        *,
        memory: Any | None = None,
    ) -> DeduplicationResult:
        """Compare candidate embedding against historical hypotheses and findings in memory using dual-band matching."""
        return _SimilarityCheck(self).run(
            idea=idea, existing_items=existing_items, memory=memory
        )

    def generate_orthogonal_idea(
        self,
        generator: PureLLMResearchGenerator,
        topic: str | None = None,
        goal: Any | None = None,
        *,
        memory: Any | None = None,
        experiments: Sequence[Any] | None = None,
    ) -> tuple[LLMResearchIdea, DeduplicationResult]:
        """Execute the orthogonal research feedback loop until a unique research idea is achieved."""
        effective_topic = topic
        clean_topic = str(effective_topic).strip() if effective_topic else ""
        if clean_topic.upper() in (
            "AUTONOMOUS-DATA-DRIVEN-EXPLORATION",
            "GENERAL QUANTITATIVE FACTOR",
            "NONE",
            "",
        ):
            clean_topic = ""

        feedback: OrthogonalFeedbackPayload | None = None
        last_result: DeduplicationResult | None = None
        last_idea: LLMResearchIdea | None = None
        effective_mem = memory if memory is not None else self.memory

        for attempt in range(1, self.max_retries + 1):
            if feedback is not None:
                feedback = feedback.model_copy(update={"attempt": attempt})

            idea = generator.generate_idea(
                topic=clean_topic or None,
                goal=goal,
                feedback=feedback,
                temperature=min(1.0, 0.7 + (attempt - 1) * 0.1),
                memory=effective_mem,
                experiments=experiments,
            )
            last_idea = idea
            dedup_res = self.check_similarity(idea, memory=effective_mem)
            last_result = dedup_res

            if dedup_res.is_unique:
                self.existing_items.append(idea)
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


class _LlmIdeaPacketAssembly:
    """Method-object form of `assemble_research_packet_from_llm_idea`: locals become attributes, phases become methods."""

    def __init__(
        self,
        idea: LLMResearchIdea,
        catalog: BrainCatalog | None,
        lineage_id: str | None,
        call_id: str | None,
        iteration_id: str | None,
        category: str | None,
        topic: str | None,
        min_sharpe: float,
    ) -> None:
        self.idea = idea
        self.catalog = catalog
        self.lineage_id = lineage_id
        self.call_id = call_id
        self.iteration_id = iteration_id
        self.category = category
        self.topic = topic
        self.min_sharpe = min_sharpe

    def run(self) -> ResearchPacket:
        self.cat = self.catalog or default_catalog()
        self.packet_id = f"pkt-{uuid4().hex[:12]}"
        self.now = datetime.now(timezone.utc)

        # 1. Search WorldQuant Catalog Datafields using vector semantics
        import re

        self.cat_field_map = {
            getattr(f, "name", ""): f for f in (getattr(self.cat, "fields", []) or [])
        }
        self.allowed_cat_keys = {
            re.sub(r"[^a-z0-9]+", "_", str(c).lower()).strip("_")
            for c in (self.idea.target_categories or [])
            if str(c).strip()
        }

        self._match_catalog_fields()

        # Preserve LLM research keywords while incorporating vector-matched catalog fields
        self._build_claims()

        # 3. Horizon & Direction
        self._resolve_direction_and_falsifications()

        self.packet = ResearchPacket(
            packet_id=self.packet_id,
            source_manifest=[f"synthetic://llm-research/{self.packet_id}"],
            claims=self.claims,
            hypothesis=f"{self.idea.anomaly_name}: {self.idea.economic_rationale}",
            title=self.idea.anomaly_name,
            abstract=self.idea.economic_rationale,
            mechanism=self.idea.market_mechanism,
            expected_direction=self.exp_dir,
            horizon=Horizon(value=self.horizon_days, unit=HorizonUnit.DAYS),
            falsification_criteria=self.falsifications,
            target_categories=self.idea.target_categories[:16],
            target_field_keywords=(
                self.target_kws[:16]
                if self.target_kws
                else (
                    self.matched_fields[:16]
                    if self.matched_fields
                    else self.idea.target_field_keywords[:16]
                )
            ),
            target_data_descriptions=self.idea.target_data_descriptions[:16],
            evidence_quality=EvidenceQuality.SYNTHETIC_LLM_DEDUPLICATED,
            supporting_claim_ids=[c.claim_id for c in self.claims],
            created_at=self.now,
            lineage_id=self.lineage_id or f"lineage-{self.packet_id}",
            call_id=self.call_id or f"research-{self.packet_id}",
            iteration_id=self.iteration_id,
            category=self.category or self.idea.factor_category,
            topic=self.topic,
        )

        return self.packet

    def _match_catalog_fields(self) -> None:
        """Match catalog fields from vector search and the target categories."""
        from brain_research.application.context_compiler_support import _metric_stem

        self.matched_fields: list[str] = []
        self.seen_matched_stems: set[str] = set()
        self.queries = [
            *self.idea.target_data_descriptions,
            *self.idea.target_field_keywords,
            self.idea.anomaly_name,
        ]
        for self.q in self.queries[:4]:
            try:
                self.hits = search_vector_datafields(self.q, top_k=5)
                for self.hit in self.hits:
                    fname = self.hit.get("name") or self.hit.get("id")
                    hit_cat = str(self.hit.get("category", "") or "")
                    if (
                        fname
                        and fname not in self.matched_fields
                        and self._is_valid_synthesis_field(str(fname), hit_cat)
                    ):
                        self.f_stem = _metric_stem(str(fname))
                        if self.f_stem not in self.seen_matched_stems:
                            self.matched_fields.append(str(fname))
                            self.seen_matched_stems.add(self.f_stem)
            except Exception:
                logger.debug(
                    "Suppressed exception in assemble_research_packet_from_llm_idea()",
                    exc_info=True,
                )
                pass

        # Fallback to catalog category fields ONLY if both vector search AND idea keywords are sparse/empty
        if len(self.matched_fields) < 3 and not self.idea.target_field_keywords:
            for self.cat_name in self.idea.target_categories:
                self.matching_cat_fields = [
                    f.name
                    for f in self.cat.fields
                    if f.category and f.category.lower() == self.cat_name.lower()
                ]
                for self.f_name in self.matching_cat_fields[:6]:
                    if self.f_name not in self.matched_fields:
                        self.matched_fields.append(self.f_name)

    def _build_claims(self) -> None:
        """Build target keywords and the idea's research claims."""
        self.target_kws: list[str] = []
        for self.kw in self.idea.target_field_keywords:
            if self.kw and self.kw not in self.target_kws:
                self.target_kws.append(self.kw)
        for self.mf in self.matched_fields:
            if self.mf and self.mf not in self.target_kws:
                self.target_kws.append(self.mf)

        # 2. Construct ResearchClaim objects
        self.claims: list[ResearchClaim] = [
            ResearchClaim(
                claim_id=f"clm-{uuid4().hex[:8]}",
                text=f"Economic Rationale: {self.idea.economic_rationale}",
                source_ids=[f"synthetic://llm-research/{self.packet_id}"],
                as_of=self.now,
                leakage_checked=True,
            ),
            ResearchClaim(
                claim_id=f"clm-{uuid4().hex[:8]}",
                text=f"Market Mechanism: {self.idea.market_mechanism}",
                source_ids=[f"synthetic://llm-research/{self.packet_id}"],
                as_of=self.now,
                leakage_checked=True,
            ),
        ]

    def _resolve_direction_and_falsifications(self) -> None:
        """Resolve the horizon, expected direction and falsification criteria."""
        self.horizon_days = max(1, min(252, self.idea.holding_horizon_days))
        self.exp_dir = (
            ExpectedDirection.POSITIVE
            if self.idea.expected_direction == "POSITIVE"
            else ExpectedDirection.NEGATIVE
        )

        self.falsifications = [
            FalsificationCriterion(
                metric="sharpe",
                operator="<",
                threshold=self.min_sharpe,
                window=f"{self.horizon_days}d",
            )
        ]

    def _is_valid_synthesis_field(self, fname: str, hit_cat: str = "") -> bool:
        from brain_research.domain.catalog_data import is_valid_alpha_matrix_field

        f_low = fname.lower()
        if (
            f_low.startswith(("fn_", "fnd2_", "fnd6_new", "fnd6_cptnew", "pv13_"))
            or f_low.endswith(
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
            or "deferred_tax" in f_low
        ):
            return False
        f_obj = self.cat_field_map.get(fname)
        if f_obj is not None:
            if not is_valid_alpha_matrix_field(f_obj, min_coverage=0.65):
                return False
            ds_id = str(getattr(f_obj, "dataset_id", "") or "").lower()
            subcat = str(getattr(f_obj, "subcategory", "") or "").lower()
            desc_low = str(getattr(f_obj, "description", "") or "").lower()
            if (
                ds_id == "fundamental2"
                or "footnote" in subcat
                or "forecast type" in desc_low
            ):
                return False
            f_cat = str(getattr(f_obj, "category", "") or hit_cat or "").strip()
            if self.allowed_cat_keys and f_cat:
                f_cat_key = re.sub(r"[^a-z0-9]+", "_", f_cat.lower()).strip("_")
                if (
                    f_cat_key
                    and f_cat_key not in ("unknown", "other")
                    and not any(
                        ac in f_cat_key or f_cat_key in ac
                        for ac in self.allowed_cat_keys
                    )
                ):
                    return False
        elif self.allowed_cat_keys and hit_cat:
            h_cat_key = re.sub(r"[^a-z0-9]+", "_", hit_cat.lower()).strip("_")
            if (
                h_cat_key
                and h_cat_key not in ("unknown", "other")
                and not any(
                    ac in h_cat_key or h_cat_key in ac for ac in self.allowed_cat_keys
                )
            ):
                return False
        return True


def assemble_research_packet_from_llm_idea(
    idea: LLMResearchIdea,
    catalog: BrainCatalog | None = None,
    lineage_id: str | None = None,
    call_id: str | None = None,
    iteration_id: str | None = None,
    category: str | None = None,
    topic: str | None = None,
    min_sharpe: float = 1.25,
) -> ResearchPacket:
    """Transform structured LLM research idea into complete ResearchPacket artifact."""
    return _LlmIdeaPacketAssembly(
        idea=idea,
        catalog=catalog,
        lineage_id=lineage_id,
        call_id=call_id,
        iteration_id=iteration_id,
        category=category,
        topic=topic,
        min_sharpe=min_sharpe,
    ).run()
