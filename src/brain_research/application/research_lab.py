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

import hashlib
import json
import re
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse
from uuid import uuid4

from pydantic import ConfigDict, Field, field_validator, model_validator

from brain_research.application.artifacts import FileArtifactStore
from brain_research.application.generation import AlphaGenerator
from brain_research.application.hypothesis_planning import (
    EvidenceDossier,
    EvidenceDossierClaim,
    _safe_evidence_text,
    build_evidence_dossier,
)
from brain_research.application.pipeline_contracts import (
    FieldIntentMapper,
    ResearchSourceGate,
    semantic_signature,
    set_card_transferability,
)
from brain_research.application.research import ResearchPacketBuilder, SourceCollector
from brain_research.config import Settings
from brain_research.domain.alpha import BrainCatalog, default_catalog
from brain_research.domain.models import (
    AlphaCandidate,
    CanonicalHypothesisCard,
    ExpectedDirection,
    ExpressionCoverage,
    Horizon,
    HorizonUnit,
    ResearchGoal,
    ResearchHypothesis,
    StrictModel,
    utc_now,
)
from brain_research.domain.research import SourceArtifact, SourceSpec


class ResearchLane(StrEnum):
    """Orthogonal starting points for opportunity discovery."""

    LITERATURE_MECHANISM = "literature_mechanism"
    PORTFOLIO_GAP = "portfolio_gap"
    CATALOG_GAP = "catalog_gap"
    FAILURE_REVERSAL = "failure_reversal"
    REGIME_CONDITIONED = "regime_conditioned"


_LANES: tuple[ResearchLane, ...] = tuple(ResearchLane)
_LANE_QUERIES: dict[ResearchLane, str] = {
    ResearchLane.LITERATURE_MECHANISM: "cat:q-fin.PM AND (anomaly OR mispricing)",
    ResearchLane.PORTFOLIO_GAP: "cat:q-fin.PM AND (cross-sectional OR factor)",
    ResearchLane.CATALOG_GAP: "cat:q-fin.TR AND (microstructure OR liquidity)",
    ResearchLane.FAILURE_REVERSAL: "cat:q-fin.RM AND (reversal OR tail risk)",
    ResearchLane.REGIME_CONDITIONED: "cat:q-fin.PM AND (regime OR conditional)",
}

_STOPWORDS = frozenset(
    {
        "about",
        "alpha",
        "based",
        "cross",
        "equity",
        "future",
        "market",
        "mechanism",
        "research",
        "return",
        "returns",
        "sectional",
        "signal",
        "stock",
        "stocks",
        "theory",
        "using",
    }
)


class ThesisProposal(StrictModel):
    """LLM contract for one economic thesis, without formula or field names."""

    title: str = Field(min_length=3, max_length=256)
    statement: str = Field(min_length=20, max_length=2_048)
    mechanism: str = Field(min_length=20, max_length=4_096)
    expected_direction: str = Field(default="positive", max_length=32)
    holding_horizon_days: int = Field(default=20, ge=1, le=10_000)
    required_intents: list[str] = Field(min_length=1, max_length=8)
    target_categories: list[str] = Field(default_factory=list, max_length=8)
    # Provider output may omit this list; ``ResearchLab`` binds the sole
    # per-turn dossier claim and then enforces non-empty canonical evidence.
    supporting_claim_ids: list[str] = Field(default_factory=list, max_length=8)
    testable_predictions: list[str] = Field(min_length=1, max_length=5)
    falsifiers: list[str] = Field(min_length=1, max_length=5)
    novelty_axis: str = Field(min_length=3, max_length=256)
    assumptions: list[str] = Field(default_factory=list, max_length=8)

    @model_validator(mode="before")
    @classmethod
    def normalize_provider_aliases(cls, value: object) -> object:
        if not isinstance(value, dict):
            return value
        data = dict(value)
        aliases = {
            "hypothesis": "statement",
            "economic_mechanism": "mechanism",
            "rationale": "mechanism",
            "direction": "expected_direction",
            "required_data_intents": "required_intents",
            "conceptual_intents": "required_intents",
            "claim_ids": "supporting_claim_ids",
            "predictions": "testable_predictions",
            "falsification_conditions": "falsifiers",
            "novelty": "novelty_axis",
        }
        for source, target in aliases.items():
            if target not in data and source in data:
                data[target] = data[source]
            data.pop(source, None)
        if "holding_horizon_days" not in data and "holding_horizon" in data:
            raw_horizon = str(data["holding_horizon"] or "")
            numbers = re.findall(r"\d+", raw_horizon)
            if numbers:
                value_days = int(numbers[0])
                lowered = raw_horizon.lower()
                if "month" in lowered:
                    value_days *= 20
                elif "week" in lowered:
                    value_days *= 5
                data["holding_horizon_days"] = max(1, value_days)
            else:
                data["holding_horizon_days"] = 20
        data.pop("holding_horizon", None)
        return data

    @field_validator("expected_direction", mode="before")
    @classmethod
    def normalize_direction(cls, value: object) -> str:
        normalized = " ".join(str(value or "positive").strip().lower().split())
        if "negative" in normalized and "positive" not in normalized:
            return "negative"
        if "null" in normalized or "neutral" in normalized:
            return "null"
        if "positive" in normalized:
            return "positive"
        if normalized.startswith("go long") or (
            "long" in normalized and "short" in normalized
        ):
            return "positive"
        if normalized.startswith("go short"):
            return "negative"
        if normalized.startswith("long"):
            return "positive"
        if normalized.startswith("short"):
            return "negative"
        if "long" in normalized and "short" not in normalized:
            return "positive"
        if "short" in normalized and "long" not in normalized:
            return "negative"
        raise ValueError("expected_direction must describe positive, negative, or null")


class _RawThesisProposal(StrictModel):
    """Provider envelope; canonical validation happens in ``ThesisProposal``."""

    model_config = ConfigDict(extra="allow")


class NoveltyConflict(StrictModel):
    """Explain why a proposal is too close to an admitted thesis."""

    prior_turn_id: str
    prior_title: str
    concept_overlap: float = Field(ge=0.0, le=1.0)
    intent_overlap: float = Field(ge=0.0, le=1.0)
    reason: str


class ResearchTurn(StrictModel):
    """One admitted discovery turn and its downstream feasibility evidence."""

    run_id: str
    turn_id: str
    turn_index: int = Field(ge=1)
    lane: ResearchLane
    topic: str
    packet_id: str
    source_id: str
    source_uri: str
    source_sha256: str = Field(min_length=64, max_length=64)
    source_tier: str
    source_retrieved_at: datetime
    claim_ids: list[str] = Field(min_length=1, max_length=8)
    title: str
    statement: str
    mechanism: str
    expected_direction: ExpectedDirection
    holding_horizon_days: int = Field(ge=1, le=10_000)
    required_intents: list[str] = Field(min_length=1, max_length=8)
    target_categories: list[str] = Field(default_factory=list, max_length=8)
    target_intents: list[str] = Field(default_factory=list, max_length=8)
    testable_predictions: list[str] = Field(min_length=1, max_length=5)
    falsifiers: list[str] = Field(min_length=1, max_length=5)
    novelty_axis: str
    assumptions: list[str] = Field(default_factory=list, max_length=8)
    mechanism_signature: str = Field(min_length=64, max_length=64)
    intent_signature: str = Field(min_length=64, max_length=64)
    independence_score: float = Field(ge=0.0, le=1.0)
    independent_of_prior: bool
    novelty_conflicts: list[NoveltyConflict] = Field(default_factory=list, max_length=8)
    card_hash: str
    transferability_status: str
    transferability_reason: str
    field_map_status: str
    selected_fields: list[str] = Field(default_factory=list, max_length=32)
    field_map: dict[str, Any] = Field(default_factory=dict)
    expressions: list[str] = Field(default_factory=list, max_length=8)
    expression_signatures: list[str] = Field(default_factory=list, max_length=8)
    expression_coverage: list[ExpressionCoverage] = Field(
        default_factory=list, max_length=8
    )
    expression_status: str = "NOT_REQUESTED"
    generation_usage: dict[str, float] = Field(default_factory=dict)
    citation_repaired: bool = False
    llm_model: str
    proposal_attempts: int = Field(ge=1)
    created_at: datetime = Field(default_factory=utc_now)


class ResearchLabRun(StrictModel):
    """Serializable evidence report for a multi-turn discovery run."""

    run_id: str
    topic: str
    target_region: str
    target_universe: str
    requested_turns: int = Field(ge=1, le=20)
    started_at: datetime
    completed_at: datetime
    turns: list[ResearchTurn] = Field(min_length=1, max_length=20)
    independent: bool
    duplicate_pairs: list[NoveltyConflict] = Field(default_factory=list)
    unique_source_count: int = Field(ge=0)
    unique_mechanism_count: int = Field(ge=0)
    unique_expression_count: int = Field(ge=0)
    source_fetch_count: int = Field(ge=0)
    llm_model: str
    llm_usage: dict[str, float] = Field(default_factory=dict)
    catalog_version: str
    report_path: str | None = None
    artifact_ref: str | None = None


def _tokens(*values: object) -> set[str]:
    tokens: set[str] = set()
    for value in values:
        for token in re.findall(r"[a-z][a-z0-9_]{3,}", str(value or "").lower()):
            if token not in _STOPWORDS:
                tokens.add(token)
    return tokens


def _jaccard(left: set[str], right: set[str]) -> float:
    if not left and not right:
        return 1.0
    return len(left & right) / max(1, len(left | right))


def _hash_payload(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _normalize_direction(value: object) -> ExpectedDirection:
    normalized = str(value or "positive").strip().lower()
    if normalized.startswith("negative"):
        return ExpectedDirection.NEGATIVE
    if normalized.startswith("null"):
        return ExpectedDirection.NULL
    if normalized.startswith("positive"):
        return ExpectedDirection.POSITIVE
    raise ValueError(f"unsupported expected direction: {value}")


def _clean_intents(values: Iterable[object]) -> list[str]:
    result: list[str] = []
    for value in values:
        intent = " ".join(str(value or "").strip().split())
        if not intent or "(" in intent or ")" in intent:
            continue
        if intent.lower() not in {item.lower() for item in result}:
            result.append(intent[:256])
    return result[:8]


def build_lab_source_uris(turns: int, *, start_index: int = 0) -> list[str]:
    """Create non-overlapping arXiv API pages for the discovery lanes."""

    if turns < 1:
        raise ValueError("turns must be positive")
    sources: list[str] = []
    for index in range(turns):
        lane = _LANES[(start_index + index) % len(_LANES)]
        params = urlencode(
            {
                "search_query": _LANE_QUERIES[lane],
                "start": index * 5,
                "max_results": 5,
                "sortBy": "submittedDate",
                "sortOrder": "descending",
            }
        )
        sources.append(f"https://export.arxiv.org/api/query?{params}")
    return sources


def _source_tier(uri: str) -> str:
    host = (urlparse(uri).hostname or "").lower().rstrip(".")
    if host in {"arxiv.org", "export.arxiv.org"}:
        return "academic-paper"
    if host in {"fred.stlouisfed.org", "api.stlouisfed.org"}:
        return "official-macro"
    if host in {"sec.gov", "www.sec.gov", "data.sec.gov"}:
        return "official-filing"
    return "public-allowlisted"


def _proposal_concepts(proposal: ThesisProposal) -> set[str]:
    return _tokens(
        proposal.title, proposal.statement, proposal.mechanism, proposal.novelty_axis
    )


def _proposal_signature(proposal: ThesisProposal) -> str:
    return _hash_payload(
        {
            "concepts": sorted(_proposal_concepts(proposal)),
            "intents": sorted(_tokens(*proposal.required_intents)),
            "direction": _normalize_direction(proposal.expected_direction).value,
        }
    )


def _proposal_conflicts(
    proposal: ThesisProposal,
    admitted: Sequence[ResearchTurn],
) -> list[NoveltyConflict]:
    proposal_concepts = _proposal_concepts(proposal)
    proposal_intents = _tokens(*proposal.required_intents)
    conflicts: list[NoveltyConflict] = []
    for prior in admitted:
        prior_concepts = _tokens(
            prior.title, prior.statement, prior.mechanism, prior.novelty_axis
        )
        prior_intents = _tokens(*prior.required_intents)
        concept_overlap = _jaccard(proposal_concepts, prior_concepts)
        intent_overlap = _jaccard(proposal_intents, prior_intents)
        if (
            concept_overlap >= 0.72
            or (concept_overlap >= 0.52 and intent_overlap >= 0.60)
            or (intent_overlap >= 0.85 and concept_overlap >= 0.42)
        ):
            conflicts.append(
                NoveltyConflict(
                    prior_turn_id=prior.turn_id,
                    prior_title=prior.title,
                    concept_overlap=round(concept_overlap, 3),
                    intent_overlap=round(intent_overlap, 3),
                    reason="economic mechanism or required intent basin overlaps an admitted turn",
                )
            )
    return conflicts


def _independence_score(
    proposal: ThesisProposal,
    admitted: Sequence[ResearchTurn],
) -> float:
    if not admitted:
        return 1.0
    concepts = _proposal_concepts(proposal)
    intents = _tokens(*proposal.required_intents)
    distances: list[float] = []
    for prior in admitted:
        prior_concepts = _tokens(
            prior.title, prior.statement, prior.mechanism, prior.novelty_axis
        )
        prior_intents = _tokens(*prior.required_intents)
        distances.append(
            0.6 * (1.0 - _jaccard(concepts, prior_concepts))
            + 0.4 * (1.0 - _jaccard(intents, prior_intents))
        )
    return round(min(distances), 3)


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
            f"- {field.description.strip()}"
            for field in self.catalog.fields
            if field.description and field.category not in {"unknown", "account", ""}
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
                    response_model=_RawThesisProposal,
                    temperature=min(1.0, 0.65 + (attempt - 1) * 0.08),
                    max_tokens=1_600,
                    metadata={
                        "research_engine": "opportunity-led-lab-v1",
                        "research_lane": lane.value,
                        "attempt": attempt,
                    },
                    strict_schema=False,
                )
                raw_data = (
                    raw_proposal.model_dump(mode="python")
                    if hasattr(raw_proposal, "model_dump")
                    else raw_proposal
                )
                citation_repaired = False
                provider_claim_ids = raw_data.get(
                    "supporting_claim_ids", raw_data.get("claim_ids")
                )
                if len(dossier.claims) == 1 and provider_claim_ids != [
                    dossier.claims[0].claim_id
                ]:
                    # The lab fetches exactly one artifact per turn.  Bind the
                    # provider's prose to that sole dossier claim deterministically;
                    # the source gate still checks whether the claim supports the card.
                    raw_data["supporting_claim_ids"] = [dossier.claims[0].claim_id]
                    citation_repaired = True
                proposal = ThesisProposal.model_validate(raw_data)
                if len(dossier.claims) == 1:
                    sole_claim_id = dossier.claims[0].claim_id
                    if proposal.supporting_claim_ids != [sole_claim_id]:
                        proposal = proposal.model_copy(
                            update={"supporting_claim_ids": [sole_claim_id]}
                        )
                        citation_repaired = True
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

        if turns < 1 or turns > 20:
            raise ValueError("turns must be between 1 and 20")
        run_identifier = run_id or f"lab-{uuid4().hex[:12]}"
        uris = list(
            source_uris or build_lab_source_uris(turns, start_index=start_index)
        )
        if len(uris) < turns:
            raise ValueError(f"at least {turns} source URIs are required")
        canonical_uris = [
            f"{urlparse(uri).scheme.lower()}://{(urlparse(uri).hostname or '').lower()}{urlparse(uri).path}?{urlparse(uri).query}"
            for uri in uris[:turns]
        ]
        if len(set(canonical_uris)) != turns:
            raise ValueError("source URIs must be unique per research turn")

        started_at = datetime.now(timezone.utc)
        admitted: list[ResearchTurn] = []
        prior_expressions: list[str] = []
        source_hashes: set[str] = set()
        expression_signatures: set[str] = set()
        source_fetch_count = 0

        for turn_index in range(1, turns + 1):
            lane = _LANES[(start_index + turn_index - 1) % len(_LANES)]
            artifact, packet = self._fetch_packet(
                run_id=run_identifier,
                turn_index=turn_index,
                topic=topic,
                uri=uris[turn_index - 1],
            )
            source_fetch_count += 1
            if artifact.sha256 in source_hashes:
                raise RuntimeError(f"source artifact repeated at turn {turn_index}")
            source_hashes.add(artifact.sha256)
            dossier = self._build_dossier(packet)
            proposal, attempts, citation_repaired = self._generate_proposal(
                topic=topic,
                lane=lane,
                dossier=dossier,
                admitted=admitted,
            )
            conflicts = _proposal_conflicts(proposal, admitted)
            if conflicts:
                raise RuntimeError(
                    "novelty admission race: proposal conflicts after generation"
                )
            hypothesis, card, source_result, intent_map = self._build_card(
                run_id=run_identifier,
                turn_index=turn_index,
                topic=topic,
                proposal=proposal,
                packet=packet,
            )
            candidates, coverages, expression_status, generation_usage = (
                self._generate_expression_probes(
                    packet=packet,
                    hypothesis=hypothesis,
                    card=card,
                    intent_map=intent_map,
                    prior_expressions=prior_expressions,
                )
            )
            current_exprs: list[str] = []
            current_expr_sigs: list[str] = []
            for candidate in candidates:
                signature = semantic_signature(
                    candidate.expression, catalog=self.catalog
                )
                if signature not in expression_signatures:
                    expression_signatures.add(signature)
                    current_exprs.append(candidate.expression)
                    current_expr_sigs.append(signature)
            prior_expressions.extend(current_exprs)
            independence_score = _independence_score(proposal, admitted)
            mechanism_signature = _proposal_signature(proposal)
            intent_signature = _hash_payload(
                sorted(_tokens(*proposal.required_intents))
            )
            selected_fields = [
                field
                for binding in intent_map.bindings
                for field in binding.selected_fields
                if field
            ]
            turn = ResearchTurn(
                run_id=run_identifier,
                turn_id=f"{run_identifier}-turn-{turn_index}",
                turn_index=turn_index,
                lane=lane,
                topic=topic,
                packet_id=packet.packet_id,
                source_id=artifact.source_id,
                source_uri=artifact.uri,
                source_sha256=artifact.sha256,
                source_tier=artifact.tier,
                source_retrieved_at=artifact.retrieved_at,
                claim_ids=list(card.supporting_claim_ids),
                title=proposal.title,
                statement=proposal.statement,
                mechanism=proposal.mechanism,
                expected_direction=_normalize_direction(proposal.expected_direction),
                holding_horizon_days=proposal.holding_horizon_days,
                required_intents=list(proposal.required_intents),
                target_categories=list(proposal.target_categories),
                target_intents=list(proposal.required_intents),
                testable_predictions=list(proposal.testable_predictions),
                falsifiers=list(proposal.falsifiers),
                novelty_axis=proposal.novelty_axis,
                assumptions=list(proposal.assumptions),
                mechanism_signature=mechanism_signature,
                intent_signature=intent_signature,
                independence_score=independence_score,
                independent_of_prior=not conflicts and independence_score >= 0.28,
                novelty_conflicts=conflicts,
                card_hash=card.card_hash,
                transferability_status=source_result.status.value,
                transferability_reason=source_result.reason,
                field_map_status=intent_map.status.value,
                selected_fields=selected_fields,
                field_map=intent_map.model_dump(mode="json"),
                expressions=current_exprs,
                expression_signatures=current_expr_sigs,
                expression_coverage=coverages,
                expression_status=expression_status,
                generation_usage=generation_usage,
                citation_repaired=citation_repaired,
                llm_model=self.model_name,
                proposal_attempts=attempts,
            )
            admitted.append(turn)

        duplicate_pairs: list[NoveltyConflict] = []
        for index, turn in enumerate(admitted):
            for prior in admitted[:index]:
                if turn.mechanism_signature == prior.mechanism_signature:
                    duplicate_pairs.append(
                        NoveltyConflict(
                            prior_turn_id=prior.turn_id,
                            prior_title=prior.title,
                            concept_overlap=1.0,
                            intent_overlap=_jaccard(
                                _tokens(*turn.required_intents),
                                _tokens(*prior.required_intents),
                            ),
                            reason="identical admitted mechanism signature",
                        )
                    )
        report = ResearchLabRun(
            run_id=run_identifier,
            topic=topic,
            target_region=self.target_region,
            target_universe=self.target_universe,
            requested_turns=turns,
            started_at=started_at,
            completed_at=datetime.now(timezone.utc),
            turns=admitted,
            independent=(
                len(admitted) == turns
                and not duplicate_pairs
                and all(turn.independent_of_prior for turn in admitted)
            ),
            duplicate_pairs=duplicate_pairs,
            unique_source_count=len(source_hashes),
            unique_mechanism_count=len({turn.mechanism_signature for turn in admitted}),
            unique_expression_count=len(expression_signatures),
            source_fetch_count=source_fetch_count,
            llm_model=self.model_name,
            llm_usage=dict(getattr(self.client, "total_usage", {}) or {}),
            catalog_version=self.catalog.catalog_version,
        )
        payload = report.model_dump(mode="json")
        if report_path is None:
            report_path = Path("data") / "research_lab_runs" / f"{run_identifier}.json"
        destination = Path(report_path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8"
        )
        artifact_ref = self.artifact_store.put_json(payload)
        report = report.model_copy(
            update={"report_path": str(destination), "artifact_ref": artifact_ref}
        )
        destination.write_text(
            json.dumps(report.model_dump(mode="json"), indent=2, sort_keys=True),
            encoding="utf-8",
        )
        return report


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
            pass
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
