"""Research lab run: ResearchLabRun, _tokens, _jaccard, _hash_payload and related definitions."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlencode, urlparse
from uuid import uuid4

from pydantic import Field

from brain_research.application.pipeline_feasibility_check import semantic_signature
from brain_research.application.research_lab_models import (
    ResearchTurn,
    ThesisProposal,
)
from brain_research.application.research_lab_types import (
    NoveltyConflict,
    ResearchLane,
)
from brain_research.domain.models_core import StrictModel
from brain_research.domain.models_research import (
    ExpectedDirection,
)

if TYPE_CHECKING:
    from brain_research.application.research_lab import ResearchLab

logger = logging.getLogger(__name__)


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


class _LabRun:
    """Method-object form of `ResearchLab.run`: locals become attributes, phases become methods."""

    def __init__(self, owner: "ResearchLab") -> None:
        self.owner = owner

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
        self.topic = topic
        self.turns = turns
        self.run_id = run_id
        self.source_uris = source_uris
        self.start_index = start_index
        self.report_path = report_path
        self._validate_request()

        for self.turn_index in range(1, self.turns + 1):
            self._run_turn()

        self._find_duplicate_pairs()
        self._persist_report()
        return self.report

    def _validate_request(self) -> None:
        """Validate the turn count and require unique canonical source URIs."""
        if self.turns < 1 or self.turns > 20:
            raise ValueError("turns must be between 1 and 20")
        self.run_identifier = self.run_id or f"lab-{uuid4().hex[:12]}"
        self.uris = list(
            self.source_uris
            or build_lab_source_uris(self.turns, start_index=self.start_index)
        )
        if len(self.uris) < self.turns:
            raise ValueError(f"at least {self.turns} source URIs are required")
        self.canonical_uris = [
            f"{urlparse(uri).scheme.lower()}://{(urlparse(uri).hostname or '').lower()}{urlparse(uri).path}?{urlparse(uri).query}"
            for uri in self.uris[: self.turns]
        ]
        if len(set(self.canonical_uris)) != self.turns:
            raise ValueError("source URIs must be unique per research turn")

        self.started_at = datetime.now(timezone.utc)
        self.admitted: list[ResearchTurn] = []
        self.prior_expressions: list[str] = []
        self.source_hashes: set[str] = set()
        self.expression_signatures: set[str] = set()
        self.source_fetch_count = 0

    def _find_duplicate_pairs(self) -> None:
        """Find admitted turns that share a mechanism signature."""
        self.duplicate_pairs: list[NoveltyConflict] = []
        for self.index, turn in enumerate(self.admitted):
            for self.prior in self.admitted[: self.index]:
                if turn.mechanism_signature == self.prior.mechanism_signature:
                    self.duplicate_pairs.append(
                        NoveltyConflict(
                            prior_turn_id=self.prior.turn_id,
                            prior_title=self.prior.title,
                            concept_overlap=1.0,
                            intent_overlap=_jaccard(
                                _tokens(*turn.required_intents),
                                _tokens(*self.prior.required_intents),
                            ),
                            reason="identical admitted mechanism signature",
                        )
                    )

    def _persist_report(self) -> None:
        """Build the run report, persist it and attach its artifact reference."""
        self.report = ResearchLabRun(
            run_id=self.run_identifier,
            topic=self.topic,
            target_region=self.owner.target_region,
            target_universe=self.owner.target_universe,
            requested_turns=self.turns,
            started_at=self.started_at,
            completed_at=datetime.now(timezone.utc),
            turns=self.admitted,
            independent=(
                len(self.admitted) == self.turns
                and not self.duplicate_pairs
                and all(turn.independent_of_prior for turn in self.admitted)
            ),
            duplicate_pairs=self.duplicate_pairs,
            unique_source_count=len(self.source_hashes),
            unique_mechanism_count=len(
                {turn.mechanism_signature for turn in self.admitted}
            ),
            unique_expression_count=len(self.expression_signatures),
            source_fetch_count=self.source_fetch_count,
            llm_model=self.owner.model_name,
            llm_usage=dict(getattr(self.owner.client, "total_usage", {}) or {}),
            catalog_version=self.owner.catalog.catalog_version,
        )
        self.payload = self.report.model_dump(mode="json")
        if self.report_path is None:
            self.report_path = (
                Path("data") / "research_lab_runs" / f"{self.run_identifier}.json"
            )
        self.destination = Path(self.report_path)
        self.destination.parent.mkdir(parents=True, exist_ok=True)
        self.destination.write_text(
            json.dumps(self.payload, indent=2, sort_keys=True), encoding="utf-8"
        )
        self.artifact_ref = self.owner.artifact_store.put_json(self.payload)
        self.report = self.report.model_copy(
            update={
                "report_path": str(self.destination),
                "artifact_ref": self.artifact_ref,
            }
        )
        self.destination.write_text(
            json.dumps(self.report.model_dump(mode="json"), indent=2, sort_keys=True),
            encoding="utf-8",
        )

    def _fetch_and_propose(self) -> None:
        """Fetch the lane's source, then generate a non-conflicting proposal."""
        self.lane = _LANES[(self.start_index + self.turn_index - 1) % len(_LANES)]
        self.artifact, self.packet = self.owner._fetch_packet(
            run_id=self.run_identifier,
            turn_index=self.turn_index,
            topic=self.topic,
            uri=self.uris[self.turn_index - 1],
        )
        self.source_fetch_count += 1
        if self.artifact.sha256 in self.source_hashes:
            raise RuntimeError(f"source artifact repeated at turn {self.turn_index}")
        self.source_hashes.add(self.artifact.sha256)
        self.dossier = self.owner._build_dossier(self.packet)
        self.proposal, self.attempts, self.citation_repaired = (
            self.owner._generate_proposal(
                topic=self.topic,
                lane=self.lane,
                dossier=self.dossier,
                admitted=self.admitted,
            )
        )
        self.conflicts = _proposal_conflicts(self.proposal, self.admitted)
        if self.conflicts:
            raise RuntimeError(
                "novelty admission race: proposal conflicts after generation"
            )

    def _build_card_and_expressions(self) -> None:
        """Build the hypothesis card and generate expressions with their signatures."""
        self.hypothesis, self.card, self.source_result, self.intent_map = (
            self.owner._build_card(
                run_id=self.run_identifier,
                turn_index=self.turn_index,
                topic=self.topic,
                proposal=self.proposal,
                packet=self.packet,
            )
        )
        (
            self.candidates,
            self.coverages,
            self.expression_status,
            self.generation_usage,
        ) = self.owner._generate_expression_probes(
            packet=self.packet,
            hypothesis=self.hypothesis,
            card=self.card,
            intent_map=self.intent_map,
            prior_expressions=self.prior_expressions,
        )
        self.current_exprs: list[str] = []
        self.current_expr_sigs: list[str] = []
        for self.candidate in self.candidates:
            self.signature = semantic_signature(
                self.candidate.expression, catalog=self.owner.catalog
            )
            if self.signature not in self.expression_signatures:
                self.expression_signatures.add(self.signature)
                self.current_exprs.append(self.candidate.expression)
                self.current_expr_sigs.append(self.signature)
        self.prior_expressions.extend(self.current_exprs)
        self.independence_score = _independence_score(self.proposal, self.admitted)
        self.mechanism_signature = _proposal_signature(self.proposal)
        self.intent_signature = _hash_payload(
            sorted(_tokens(*self.proposal.required_intents))
        )
        self.selected_fields = [
            field
            for binding in self.intent_map.bindings
            for field in binding.selected_fields
            if field
        ]

    def _run_turn(self) -> None:
        """Run one independent research turn."""
        self._fetch_and_propose()
        self._build_card_and_expressions()
        turn = ResearchTurn(
            run_id=self.run_identifier,
            turn_id=f"{self.run_identifier}-turn-{self.turn_index}",
            turn_index=self.turn_index,
            lane=self.lane,
            topic=self.topic,
            packet_id=self.packet.packet_id,
            source_id=self.artifact.source_id,
            source_uri=self.artifact.uri,
            source_sha256=self.artifact.sha256,
            source_tier=self.artifact.tier,
            source_retrieved_at=self.artifact.retrieved_at,
            claim_ids=list(self.card.supporting_claim_ids),
            title=self.proposal.title,
            statement=self.proposal.statement,
            mechanism=self.proposal.mechanism,
            expected_direction=_normalize_direction(self.proposal.expected_direction),
            holding_horizon_days=self.proposal.holding_horizon_days,
            required_intents=list(self.proposal.required_intents),
            target_categories=list(self.proposal.target_categories),
            target_intents=list(self.proposal.required_intents),
            testable_predictions=list(self.proposal.testable_predictions),
            falsifiers=list(self.proposal.falsifiers),
            novelty_axis=self.proposal.novelty_axis,
            assumptions=list(self.proposal.assumptions),
            mechanism_signature=self.mechanism_signature,
            intent_signature=self.intent_signature,
            independence_score=self.independence_score,
            independent_of_prior=not self.conflicts and self.independence_score >= 0.28,
            novelty_conflicts=self.conflicts,
            card_hash=self.card.card_hash,
            transferability_status=self.source_result.status.value,
            transferability_reason=self.source_result.reason,
            field_map_status=self.intent_map.status.value,
            selected_fields=self.selected_fields,
            field_map=self.intent_map.model_dump(mode="json"),
            expressions=self.current_exprs,
            expression_signatures=self.current_expr_sigs,
            expression_coverage=self.coverages,
            expression_status=self.expression_status,
            generation_usage=self.generation_usage,
            citation_repaired=self.citation_repaired,
            llm_model=self.owner.model_name,
            proposal_attempts=self.attempts,
        )
        self.admitted.append(turn)
