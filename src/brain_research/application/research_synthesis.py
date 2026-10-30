"""Pure-LLM autonomous quantitative research synthesis and semantic deduplication engine."""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from typing import Any

from brain_research.application.hypothesis_planning import (
    compact_historical_experiments,
)
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.application.research_dedup import (
    OrthogonalFeedbackPayload,
    _safe_get_list,
)
from brain_research.application.research_idea_packet import (
    _LlmIdeaPacketAssembly,
)
from brain_research.config import Settings
from brain_research.domain.alpha import default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.models_research import (
    ResearchPacket,
)
from brain_research.llm_contracts.synthesis import (
    LLMResearchIdea as LLMResearchIdea,
)

logger = logging.getLogger(__name__)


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
            f"Available Catalog Categories: {self._category_exploration()}\n"
            "(counts are catalog fields / fields already explored in prior research; "
            "prefer a little-explored category whenever its data can carry the "
            "economic mechanism)"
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

    def _category_exploration(self) -> str:
        """``CATEGORY (catalog fields / explored fields)`` for every catalog category.

        The research LLM saw category names only and kept to four of seven categories
        across 400 hypotheses (News, with 996 fields, never); counts make coverage visible.
        """
        cartography = (
            self.memory.get("cartography")
            if isinstance(self.memory, dict)
            else getattr(self.memory, "cartography", None)
        )
        tokens = (
            cartography.get("explored_field_tokens")
            if isinstance(cartography, dict)
            else getattr(cartography, "explored_field_tokens", None)
        )
        explored = {str(t).lower() for t in (tokens or [])}
        sizes: dict[str, int] = {}
        used: dict[str, int] = {}
        for f in self.owner.catalog.fields:
            cat = str(f.category or "").upper()
            if cat not in self.cat_field_categories:
                continue
            sizes[cat] = sizes.get(cat, 0) + 1
            used[cat] = used.get(cat, 0) + (f.name.lower() in explored)
        return ", ".join(
            f"{cat} ({sizes[cat]} / {used[cat]})" for cat in self.cat_field_categories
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
