"""Research dedup: OrthogonalFeedbackPayload, DeduplicationResult, _safe_get_list, _SimilarityCheck and related definitions."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

import numpy as np
from pydantic import Field

from brain_research.domain.memory import ResearchMemory
from brain_research.domain.memory_semantic import compute_dense_embedding
from brain_research.domain.models_core import StrictModel
from brain_research.llm_contracts.synthesis import (
    LLMResearchIdea as LLMResearchIdea,
)

if TYPE_CHECKING:
    from brain_research.application.research_synthesis import PureLLMResearchGenerator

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
