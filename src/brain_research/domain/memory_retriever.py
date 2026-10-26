"""Memory retriever helpers split from memory."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from brain_research.domain.memory_items import (
    RelevantMemoryItem,
    _relevant_memory_item,
)
from brain_research.domain.memory_semantic import (
    SemanticMemoryIndex,
)
from brain_research.domain.models import Experiment
from brain_research.domain.models_research import ResearchFinding

if TYPE_CHECKING:
    from brain_research.domain.memory import ResearchMemory

logger = logging.getLogger(__name__)


class MemoryRetriever:
    """Semantic context retrieval engine for alpha research knowledge and feedback."""

    def __init__(
        self,
        memory: ResearchMemory | None = None,
        *,
        experiments: list[Experiment] | None = None,
        findings: list[ResearchFinding] | None = None,
    ) -> None:
        self.memory = memory
        self.index = SemanticMemoryIndex()
        if memory is not None:
            self._hydrate_from_memory(memory)
        if experiments:
            for exp in experiments:
                self.index.add_experiment(exp)
        if findings:
            for f in findings:
                self.index.add_finding(f)

    def _hydrate_from_memory(self, memory: ResearchMemory) -> None:
        hyp_map = {h.hypothesis_id: h.statement for h in memory.hypotheses}
        for exp in memory.experiments:
            stmt = hyp_map.get(exp.hypothesis_id, exp.analysis or "")
            self.index.add_experiment(exp, statement=stmt)
        for f in memory.findings:
            self.index.add_finding(f)

    def query_relevant_feedback(
        self,
        current_hypothesis: str,
        target_fields: list[str],
        category: str,
        top_k: int = 5,
        catalog_version: str | None = None,
        settings: dict[str, str] | None = None,
        regime: str | None = None,
    ) -> list[RelevantMemoryItem]:
        """Query top-k relevant experiments balanced across positive few-shots and negative constraints."""
        scored = self.index.search(
            current_hypothesis=current_hypothesis,
            target_fields=target_fields,
            category=category,
            top_k=max(top_k * 3, 20),
            filter_type="experiment",
            catalog_version=catalog_version,
            settings=settings,
            regime=regime,
        )
        if not scored:
            return []

        pos_items: list[tuple[float, RelevantMemoryItem]] = []
        neg_items: list[tuple[float, RelevantMemoryItem]] = []

        for score, idx_item in scored:
            rel_item = _relevant_memory_item(score, idx_item)
            if idx_item.is_positive:
                pos_items.append((score, rel_item))
            else:
                neg_items.append((score, rel_item))

        if not pos_items:
            return [item for _, item in neg_items[:top_k]]
        if not neg_items:
            return [item for _, item in pos_items[:top_k]]

        target_pos = min(len(pos_items), max(1, top_k // 2))
        target_neg = min(len(neg_items), top_k - target_pos)
        if target_neg < (top_k - target_pos) and len(pos_items) > target_pos:
            target_pos = min(len(pos_items), top_k - target_neg)

        selected = [item for _, item in pos_items[:target_pos]] + [
            item for _, item in neg_items[:target_neg]
        ]
        selected.sort(key=lambda x: x.similarity_score, reverse=True)
        return selected

    def retrieve_relevant_experiments(
        self,
        current_hypothesis: str = "",
        target_fields: list[str] | None = None,
        category: str | None = None,
        top_k: int = 5,
        positive_only: bool | None = None,
    ) -> list[RelevantMemoryItem]:
        """Retrieve top-k contextually relevant experiments."""
        scored = self.index.search(
            current_hypothesis=current_hypothesis,
            target_fields=target_fields,
            category=category,
            top_k=max(top_k * 2, 10),
            filter_type="experiment",
        )
        results: list[RelevantMemoryItem] = []
        for score, idx_item in scored:
            if positive_only is True and not idx_item.is_positive:
                continue
            if positive_only is False and idx_item.is_positive:
                continue
            exp = idx_item.raw_object
            summary_str = (
                f"[PASSED - Sharpe {idx_item.sharpe:.2f}]: '{idx_item.expression}'"
                if idx_item.is_positive
                else f"[FAILED]: '{idx_item.expression}'"
            )
            raw_passed = (
                idx_item.raw_object.passed
                if getattr(idx_item.raw_object, "passed", None) is not None
                else idx_item.is_positive
            )
            results.append(
                RelevantMemoryItem(
                    item_id=f"mem-rel-{getattr(exp, 'experiment_id', idx_item.item_id)}",
                    item_type="experiment",
                    category=idx_item.category,
                    fields=idx_item.fields,
                    expression=idx_item.expression,
                    hypothesis=idx_item.hypothesis,
                    passed=raw_passed,
                    is_positive=idx_item.is_positive,
                    sharpe=idx_item.sharpe,
                    turnover=idx_item.turnover,
                    fitness=idx_item.fitness,
                    rejection_reasons=idx_item.rejection_reasons,
                    similarity_score=round(score, 4),
                    summary=summary_str,
                    lesson=idx_item.lesson,
                    sim_status=idx_item.sim_status,
                    error_code=idx_item.error_code,
                    content=exp.model_dump(mode="json")
                    if hasattr(exp, "model_dump")
                    else {},
                )
            )
            if len(results) >= top_k:
                break
        return results

    def retrieve_relevant_findings(
        self,
        current_hypothesis: str = "",
        target_fields: list[str] | None = None,
        category: str | None = None,
        top_k: int = 5,
    ) -> list[ResearchFinding]:
        """Retrieve top-k contextually relevant research findings."""
        scored = self.index.search(
            current_hypothesis=current_hypothesis,
            target_fields=target_fields,
            category=category,
            top_k=top_k,
            filter_type="finding",
        )
        return [
            idx_item.raw_object
            for _, idx_item in scored
            if isinstance(idx_item.raw_object, ResearchFinding)
        ]
