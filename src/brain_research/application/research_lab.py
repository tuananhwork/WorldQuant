"""Opportunity-led research lab for independent alpha research turns.

The legacy autonomous graph is optimized for operating one active hypothesis
through a long repair loop.  This module provides the complementary discovery
mode: each turn starts from a different research lane, produces a thesis card,
maps its economic intents to the live catalog, and optionally generates a
small expression probe.  A novelty index rejects semantic repeats before a
turn is admitted to the run report.

The module deliberately keeps formulas out of the research prompt.  Research
defines the economic mechanism and the experiment; the catalog-bound alpha
generator is the only component that may produce FASTEXPR.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from brain_research.application.artifacts import FileArtifactStore
from brain_research.application.generation import AlphaGenerator
from brain_research.application.hypothesis_planning import (
    EvidenceDossier,
    EvidenceDossierClaim,
    _safe_evidence_text,
    build_evidence_dossier,
)
from brain_research.application.pipeline_contracts import (
    ResearchSourceGate,
    set_card_transferability,
)
from brain_research.application.pipeline_feasibility_check import semantic_signature
from brain_research.application.pipeline_intent_mapper import FieldIntentMapper
from brain_research.application.research import ResearchPacketBuilder, SourceCollector
from brain_research.application.research_lab_models import (
    ResearchTurn,
    ThesisProposal,
)
from brain_research.application.research_lab_run import (
    ResearchLabRun,
    _LabRun,
    _normalize_direction,
    _proposal_conflicts,
    build_lab_source_uris,
)
from brain_research.application.research_lab_types import NoveltyConflict, ResearchLane
from brain_research.config import Settings
from brain_research.domain.alpha import default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    ExpressionCoverage,
    Horizon,
    HorizonUnit,
    ResearchGoal,
    ResearchHypothesis,
)
from brain_research.domain.research import SourceArtifact, SourceSpec

logger = logging.getLogger(__name__)


MAX_INTENT_GUIDE_ENTRIES = 160


def _sample_intent_descriptions(fields: Sequence[Any], limit: int) -> list[str]:
    """Deduplicated field descriptions, round-robin across categories so the prompt stays bounded."""
    by_category: dict[str, list[str]] = {}
    seen: set[str] = set()
    for field in fields:
        description = (field.description or "").strip()
        if not description or field.category in {"unknown", "account", ""}:
            continue
        if description.lower() in seen:
            continue
        seen.add(description.lower())
        by_category.setdefault(str(field.category), []).append(description)
    ordered: list[str] = []
    queues = [by_category[key] for key in sorted(by_category)]
    while queues and len(ordered) < limit:
        for queue in list(queues):
            ordered.append(queue.pop(0))
            if len(ordered) >= limit:
                break
            if not queue:
                queues.remove(queue)
    return ordered


def _clean_intents(values: Iterable[object]) -> list[str]:
    result: list[str] = []
    for value in values:
        intent = " ".join(str(value or "").strip().split())
        if not intent or "(" in intent or ")" in intent:
            continue
        if intent.lower() not in {item.lower() for item in result}:
            result.append(intent[:256])
    return result[:8]


def _source_tier(uri: str) -> str:
    host = (urlparse(uri).hostname or "").lower().rstrip(".")
    if host in {"arxiv.org", "export.arxiv.org"}:
        return "academic-paper"
    if host in {"fred.stlouisfed.org", "api.stlouisfed.org"}:
        return "official-macro"
    if host in {"sec.gov", "www.sec.gov", "data.sec.gov"}:
        return "official-filing"
    return "public-allowlisted"


class ResearchLab:
    """Run opportunity-led research turns with hard novelty admission."""

    def __init__(
        self,
        settings: Settings,
        *,
        catalog: BrainCatalog | None = None,
        client: Any | None = None,
        collector: SourceCollector | None = None,
        packet_builder: ResearchPacketBuilder | None = None,
        artifact_store: FileArtifactStore | None = None,
        source_fetcher: Callable[[SourceSpec], SourceArtifact] | None = None,
        generate_expressions: bool = True,
        max_proposal_attempts: int = 4,
        target_region: str = "USA",
        target_universe: str = "TOP3000",
    ) -> None:
        self.settings = settings
        self.catalog = catalog or _load_catalog(settings)
        self.client = client
        self.artifact_store = artifact_store or FileArtifactStore(
            settings.artifact_root
        )
        self.collector = collector or SourceCollector(
            settings,
            set(settings.research_allowed_hosts),
            artifact_store=self.artifact_store,
            enable_cache=False,
        )
        self.packet_builder = packet_builder or ResearchPacketBuilder()
        self.source_fetcher = source_fetcher
        self.generate_expressions = generate_expressions
        self.max_proposal_attempts = max(1, min(max_proposal_attempts, 8))
        self.target_region = target_region
        self.target_universe = target_universe
        self._alpha_generator: AlphaGenerator | None = None

    def _get_client(self) -> Any:
        if self.client is None:
            from brain_research.application.llm import OpenAICompatibleClient

            self.client = OpenAICompatibleClient(self.settings)
        return self.client

    @property
    def model_name(self) -> str:
        client = self._get_client()
        return str(
            getattr(
                client, "current_model_name", getattr(client, "model_name", "unknown")
            )
        )

    def close(self) -> None:
        if self.client is not None and hasattr(self.client, "close"):
            self.client.close()

    def _fetch_packet(
        self,
        *,
        run_id: str,
        turn_index: int,
        topic: str,
        uri: str,
    ) -> tuple[SourceArtifact, Any]:
        source = SourceSpec(
            source_id=f"{run_id}-source-{turn_index}",
            uri=uri,
            tier=_source_tier(uri),
            allowlisted=True,
        )
        artifact = (
            self.source_fetcher(source)
            if self.source_fetcher
            else self.collector.fetch(source)
        )
        packet = self.packet_builder.build(
            [artifact],
            hypothesis=f"Discovery evidence for {topic}",
            auto_contract=False,
            requested_sources_count=1,
            has_academic_source=artifact.tier == "academic-paper",
            academic_success=artifact.tier == "academic-paper",
            packet_id=f"{run_id}-packet-{turn_index}",
            hypothesis_id=f"{run_id}-turn-{turn_index}",
            lineage_id=f"{run_id}-turn-{turn_index}",
            call_id=f"{run_id}:turn-{turn_index}",
            iteration_id=f"turn-{turn_index}",
        )
        return artifact, packet

    def _prompt(
        self,
        *,
        topic: str,
        lane: ResearchLane,
        dossier: Any,
        admitted: Sequence[ResearchTurn],
        retry_feedback: str = "",
    ) -> tuple[str, str]:
        prior = (
            "\n".join(
                f"- {turn.title}; mechanism={turn.mechanism[:500]}; intents={', '.join(turn.required_intents)}"
                for turn in admitted[-8:]
            )
            or "- none"
        )
        available_claim_ids = (
            ", ".join(claim.claim_id for claim in dossier.claims) or "none"
        )
        catalog_intent_guide = "\n".join(
            f"- {description}"
            for description in _sample_intent_descriptions(
                self.catalog.fields, MAX_INTENT_GUIDE_ENTRIES
            )
        )
        if not catalog_intent_guide:
            catalog_intent_guide = "- Use a concise measurable equity data concept."
        system = (
            "You are an independent quantitative research discovery analyst. "
            "Create one economic thesis card from the supplied evidence. "
            "Do not output FASTEXPR, operator names, literal catalog field names, "
            "or formula patterns. Use conceptual data intents only. "
            "The thesis must explain a distinct mispricing mechanism and a test "
            "that could disconfirm it. Return JSON only matching ThesisProposal."
        )
        user = (
            f"Research objective: {topic}\n"
            f"Discovery lane: {lane.value}\n"
            "Lane purpose: use this lane as a different starting point, not as a reason to reuse a prior factor.\n"
            "Evidence dossier (claim IDs must be cited):\n"
            f"{dossier.render()}\n\n"
            f"Permitted supporting_claim_ids for this turn: [{available_claim_ids}]. "
            "Use only these exact IDs; do not invent or renumber claim IDs.\n\n"
            "Previously admitted thesis cards. Do not paraphrase their mechanism; choose a different economic cause "
            "and, where possible, at least one different data intent:\n"
            f"{prior}\n\n"
            "Implementability constraint: required_intents must be concise measurable concepts (2-6 words), "
            "not explanatory sentences. Match one or more of these live catalog descriptions where economically "
            "appropriate; do not copy literal field identifiers:\n"
            f"{catalog_intent_guide}\n\n"
            f"{retry_feedback}"
            "Required output semantics: title, one-sentence statement, mechanism, expected direction, holding horizon, "
            "1-6 conceptual required intents, supporting claim IDs, 1-3 testable predictions, 1-3 falsifiers, "
            "a short novelty axis, and assumptions."
        )
        return system, user

    def _generate_proposal(
        self,
        *,
        topic: str,
        lane: ResearchLane,
        dossier: Any,
        admitted: Sequence[ResearchTurn],
    ) -> tuple[ThesisProposal, int, bool]:
        client = self._get_client()
        feedback = ""
        last_error = ""
        for attempt in range(1, self.max_proposal_attempts + 1):
            system, user = self._prompt(
                topic=topic,
                lane=lane,
                dossier=dossier,
                admitted=admitted,
                retry_feedback=feedback,
            )
            try:
                raw_proposal = client.complete_json(
                    system=system,
                    user=user,
                    response_model=ThesisProposal,
                    temperature=min(1.0, 0.65 + (attempt - 1) * 0.08),
                    max_tokens=1_600,
                    metadata={
                        "research_engine": "opportunity-led-lab-v1",
                        "research_lane": lane.value,
                        "attempt": attempt,
                    },
                    strict_schema=True,
                )
                citation_repaired = False
                proposal = (
                    raw_proposal
                    if isinstance(raw_proposal, ThesisProposal)
                    else ThesisProposal.model_validate(raw_proposal)
                )
                direction = _normalize_direction(proposal.expected_direction)
                intents = _clean_intents(proposal.required_intents)
                if len(intents) < 1:
                    raise ValueError("proposal has no usable conceptual intents")
                claim_ids = set(proposal.supporting_claim_ids)
                dossier_claim_ids = {claim.claim_id for claim in dossier.claims}
                if not claim_ids or not claim_ids.issubset(dossier_claim_ids):
                    raise ValueError(
                        "proposal cites claim IDs outside the evidence dossier"
                    )
                if direction.value != proposal.expected_direction:
                    proposal = proposal.model_copy(
                        update={"expected_direction": direction.value}
                    )
                proposal = proposal.model_copy(update={"required_intents": intents})
                conflicts = _proposal_conflicts(proposal, admitted)
                if conflicts:
                    last_error = "; ".join(conflict.reason for conflict in conflicts)
                    feedback = (
                        "REJECTED FOR NOVELTY. The previous proposal overlapped an admitted mechanism. "
                        "Change the economic cause, not only the wording or horizon. "
                        f"Conflict details: {last_error}\n"
                    )
                    continue
                return proposal, attempt, citation_repaired
            except Exception as exc:
                cause = getattr(exc, "__cause__", None)
                last_error = str(cause or exc)
                feedback = (
                    "REJECTED CONTRACT. Return all required fields, cite only dossier claim IDs, "
                    f"and fix this issue: {last_error}\n"
                )
        raise RuntimeError(
            f"could not admit an independent thesis after {self.max_proposal_attempts} attempts: {last_error}"
        )

    def _build_dossier(self, packet: Any) -> EvidenceDossier:
        """Build a prompt-safe dossier, retaining cited ASCII projections when needed."""

        dossier = build_evidence_dossier(packet)
        if dossier.claims:
            return dossier
        fallback_claims: list[EvidenceDossierClaim] = []
        for claim in packet.claims:
            ascii_text = (
                unicodedata.normalize("NFKD", claim.text)
                .encode("ascii", "ignore")
                .decode()
            )
            evidence = _safe_evidence_text(ascii_text, packet.formula_patterns)
            if not evidence:
                continue
            fallback_claims.append(
                EvidenceDossierClaim(
                    claim_id=f"claim-{len(fallback_claims) + 1}",
                    source_id=claim.source_ids[0],
                    source_tier=claim.source_tier,
                    as_of=claim.as_of,
                    content_hash=claim.content_hash,
                    evidence=evidence,
                )
            )
        if not fallback_claims:
            raise RuntimeError("source artifact produced no prompt-safe evidence claim")
        return dossier.model_copy(update={"claims": fallback_claims})

    def _build_card(
        self,
        *,
        run_id: str,
        turn_index: int,
        topic: str,
        proposal: ThesisProposal,
        packet: Any,
    ) -> tuple[ResearchHypothesis, CanonicalHypothesisCard, Any, Any]:
        direction = _normalize_direction(proposal.expected_direction)
        turn_id = f"{run_id}-turn-{turn_index}"
        packet_claim_ids = [claim.claim_id for claim in packet.claims]
        resolved_claim_ids: list[str] = []
        for dossier_claim_id in proposal.supporting_claim_ids:
            if dossier_claim_id in packet_claim_ids:
                resolved_claim_ids.append(dossier_claim_id)
                continue
            match = re.fullmatch(r"claim-(\d+)", dossier_claim_id)
            if match is None:
                raise ValueError(
                    f"unsupported dossier claim reference: {dossier_claim_id}"
                )
            claim_index = int(match.group(1)) - 1
            if claim_index < 0 or claim_index >= len(packet_claim_ids):
                raise ValueError(
                    f"dossier claim reference is outside packet: {dossier_claim_id}"
                )
            resolved_claim_ids.append(packet_claim_ids[claim_index])
        goal = ResearchGoal(
            goal_id=f"{run_id}-goal",
            description=topic,
            target_region=self.target_region,
            target_universe=self.target_universe,
        )
        hypothesis = ResearchHypothesis(
            hypothesis_id=turn_id,
            goal_id=goal.goal_id,
            lineage_id=turn_id,
            title=proposal.title,
            statement=proposal.statement,
            rationale=proposal.mechanism,
            mechanism=proposal.mechanism,
            expected_direction=direction,
            horizon=Horizon(value=proposal.holding_horizon_days, unit=HorizonUnit.DAYS),
            conditioning=list(proposal.required_intents),
            provenance_refs=list(packet.source_manifest),
            target_categories=list(proposal.target_categories),
            target_intents=list(proposal.required_intents),
            supporting_claim_ids=resolved_claim_ids,
            assumptions=list(proposal.assumptions),
            tags=["research_lab", "thesis_card", "discovery"],
        )
        card = CanonicalHypothesisCard.from_hypothesis(
            hypothesis,
            packet=packet,
            goal=goal,
            target_region=self.target_region,
            target_universe=self.target_universe,
            target_delay="1",
        )
        source_result = ResearchSourceGate().evaluate(
            card,
            packet,
            target_universe=self.target_universe,
        )
        card = set_card_transferability(card, source_result)
        intent_map = FieldIntentMapper(self.catalog, mode="shadow").map(card)
        return hypothesis, card, source_result, intent_map

    def _generate_expression_probes(
        self,
        *,
        packet: Any,
        hypothesis: ResearchHypothesis,
        card: CanonicalHypothesisCard,
        intent_map: Any,
        prior_expressions: Sequence[str],
    ) -> tuple[list[AlphaCandidate], list[ExpressionCoverage], str, dict[str, float]]:
        if not self.generate_expressions:
            return [], [], "NOT_REQUESTED", {}
        selected_fields = [
            field
            for binding in intent_map.bindings
            for field in binding.selected_fields
            if field
        ]
        if not selected_fields:
            return [], [], "FIELD_MAP_BLOCKED", {}
        if self._alpha_generator is None:
            self._alpha_generator = AlphaGenerator(
                client=self._get_client(),
                catalog=self.catalog,
                prompt_version="research-lab-expression-v1",
                max_candidates=2,
                temperature=0.7,
            )
        generation_packet = packet.model_copy(
            update={
                "hypothesis": hypothesis.statement,
                "mechanism": hypothesis.mechanism,
                "expected_direction": hypothesis.expected_direction,
                "horizon": hypothesis.horizon,
                "conditioning": list(hypothesis.conditioning),
                "target_intents": list(hypothesis.target_intents),
                "target_categories": list(hypothesis.target_categories),
                "target_field_keywords": selected_fields,
                "hypothesis_id": hypothesis.hypothesis_id,
                "lineage_id": hypothesis.lineage_id,
                "card_hash": card.card_hash,
            }
        )
        result = self._alpha_generator.generate(
            generation_packet,
            mode="exploration",
            topic=hypothesis.statement,
            target_keywords=selected_fields,
            target_categories=list(hypothesis.target_categories),
            region=self.target_region,
            universe=self.target_universe,
            delay=1,
            excluded_expressions=list(prior_expressions),
            canonical_hypothesis_card=card,
            field_intent_map=intent_map,
            pipeline_v2_mode="shadow",
        )
        candidates: list[AlphaCandidate] = []
        coverages: list[ExpressionCoverage] = []
        seen_signatures: set[str] = set()
        prior_signatures = {
            semantic_signature(expr, catalog=self.catalog) for expr in prior_expressions
        }
        for candidate in result.candidates:
            signature = semantic_signature(candidate.expression, catalog=self.catalog)
            if signature in prior_signatures or signature in seen_signatures:
                continue
            seen_signatures.add(signature)
            candidates.append(candidate)
            if result.expression_coverage is not None:
                coverages.append(result.expression_coverage)
        status = "GENERATED" if candidates else "NO_UNIQUE_CANDIDATE"
        return candidates, coverages, status, dict(result.usage)

    def run(
        self,
        *,
        topic: str,
        turns: int = 5,
        run_id: str | None = None,
        source_uris: Sequence[str] | None = None,
        start_index: int = 0,
        report_path: str | Path | None = None,
    ) -> ResearchLabRun:
        """Run independent research turns and persist a tamper-evident report."""
        return _LabRun(self).run(
            topic=topic,
            turns=turns,
            run_id=run_id,
            source_uris=source_uris,
            start_index=start_index,
            report_path=report_path,
        )


def _load_catalog(settings: Settings) -> BrainCatalog:
    snapshot = settings.artifact_root / "catalog_snapshot.json"
    if not snapshot.is_file():
        alt_snapshot = settings.artifact_root / "fields" / "catalog_snapshot.json"
        if alt_snapshot.is_file():
            snapshot = alt_snapshot
    if snapshot.is_file():
        try:
            return BrainCatalog.model_validate_json(
                snapshot.read_text(encoding="utf-8")
            )
        except Exception:
            logger.warning(
                "Catalog snapshot %s is unreadable; using the default catalog",
                snapshot,
                exc_info=True,
            )
    return default_catalog()


__all__ = [
    "NoveltyConflict",
    "ResearchLab",
    "ResearchLabRun",
    "ResearchLane",
    "ResearchTurn",
    "ThesisProposal",
    "build_lab_source_uris",
]
