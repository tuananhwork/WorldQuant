"""Contract-first guards for the v2 alpha research pipeline.

The existing graph has a deliberately broad compatibility surface.  This
module adds the stricter contracts as pure, deterministic functions so they
can run in shadow mode, be tested without a browser/LLM, and become the sole
admission decision in enforced mode.
"""

from __future__ import annotations

import logging
from typing import Any, Literal

from pydantic import Field

from brain_research.application.pipeline_cards import (
    CardParityResult,
    validate_card_parity,
)
from brain_research.application.pipeline_feasibility import ExpressionFeasibilityGate
from brain_research.application.pipeline_feasibility_check import (
    ExpressionGateResult,
    semantic_signature,
)
from brain_research.application.pipeline_intent_mapper import FieldIntentMapper
from brain_research.application.pipeline_intent_phases import _norm, _tokens
from brain_research.domain.models_core import StrictModel
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    FieldIntentMap,
    IntentMapStatus,
    ResearchHypothesis,
    ResearchPacket,
    TransferabilityStatus,
)
from brain_research.domain.pipeline_mode import normalize_pipeline_mode

logger = logging.getLogger(__name__)


class ClaimResolutionResult(StrictModel):
    """Resolution and transferability result for research claims."""

    status: TransferabilityStatus
    resolved_claim_ids: list[str] = Field(default_factory=list)
    unresolved_claim_ids: list[str] = Field(default_factory=list)
    relevant_claim_ids: list[str] = Field(default_factory=list)
    regime_context_claim_ids: list[str] = Field(default_factory=list)
    reason: str = ""


def card_from_inputs(
    hypothesis: ResearchHypothesis | dict[str, Any],
    *,
    packet: ResearchPacket | None = None,
    goal: Any | None = None,
    **kwargs: Any,
) -> CanonicalHypothesisCard:
    """Small public adapter used by nodes and callers migrating from legacy state."""

    return CanonicalHypothesisCard.from_hypothesis(
        hypothesis,
        packet=packet,
        goal=goal,
        **kwargs,
    )


class ResearchSourceGate:
    """Resolve claims and classify source transferability before planning."""

    _macro_tiers = {"official-macro", "macro", "fred", "worldbank", "oecd"}

    def _classify_claims(
        self,
        resolved: list[str],
        claims: dict[str, Any],
        mechanism_terms: set[str],
    ) -> tuple[list[str], list[str], list[str]]:
        """Split resolved claims into mechanism-relevant and macro-regime context ids."""
        relevant: list[str] = []
        regime: list[str] = []
        source_tiers: list[str] = []
        for claim_id in resolved:
            claim = claims[claim_id]
            tier = str(claim.source_tier).lower()
            source_tiers.append(tier)
            claim_terms = _tokens(claim.text)
            if (
                tier in self._macro_tiers
                or "fred" in " ".join(claim.source_ids).lower()
            ):
                regime.append(claim_id)
            elif not mechanism_terms or mechanism_terms & claim_terms:
                relevant.append(claim_id)
        return relevant, regime, source_tiers

    def evaluate(
        self,
        card: CanonicalHypothesisCard,
        packet: ResearchPacket | None,
        *,
        target_asset_class: str = "equity",
        target_universe: str | None = None,
        field_intent_map: FieldIntentMap | None = None,
    ) -> ClaimResolutionResult:
        if packet is None:
            return ClaimResolutionResult(
                status=TransferabilityStatus.UNVERIFIED,
                reason="research packet is absent",
            )
        claims = {claim.claim_id: claim for claim in packet.claims}
        requested = list(card.supporting_claim_ids)
        resolved = [claim_id for claim_id in requested if claim_id in claims]
        unresolved = [claim_id for claim_id in requested if claim_id not in claims]
        if not requested:
            unresolved = ["<missing-supporting-claim-id>"]
        mechanism_terms = _tokens(card.economic_mechanism) | _tokens(
            card.required_intents
        )
        relevant, regime, source_tiers = self._classify_claims(
            resolved, claims, mechanism_terms
        )
        if unresolved:
            return ClaimResolutionResult(
                status=TransferabilityStatus.BLOCKED,
                resolved_claim_ids=resolved,
                unresolved_claim_ids=unresolved,
                relevant_claim_ids=relevant,
                regime_context_claim_ids=regime,
                reason="one or more supporting claim IDs do not resolve in the research packet",
            )
        if not relevant:
            if (
                field_intent_map is not None
                and field_intent_map.status is IntentMapStatus.SUPPORTED
            ):
                return ClaimResolutionResult(
                    status=TransferabilityStatus.TRANSFERABLE_WITH_JUSTIFICATION,
                    resolved_claim_ids=resolved,
                    unresolved_claim_ids=[],
                    relevant_claim_ids=[],
                    regime_context_claim_ids=regime,
                    reason=(
                        "Transferred with Catalog-Grounded Justification: "
                        "academic claims degraded but Brain catalog authoritatively supports required intents."
                    ),
                )
            status = (
                TransferabilityStatus.NOT_TRANSFERABLE
                if regime
                else TransferabilityStatus.UNVERIFIED
            )
            return ClaimResolutionResult(
                status=status,
                resolved_claim_ids=resolved,
                unresolved_claim_ids=[],
                relevant_claim_ids=[],
                regime_context_claim_ids=regime,
                reason=(
                    "macro evidence is regime context only and cannot be sole stock-level evidence"
                    if regime
                    else "resolved claims do not establish the card's economic mechanism"
                ),
            )
        source_universe = _norm(card.source_universe)
        target = _norm(target_universe or card.target_universe)
        same_universe = (
            not source_universe
            or source_universe == target
            or target in source_universe
        )
        if same_universe and not regime:
            status = TransferabilityStatus.DIRECT
            reason = (
                "resolved relevant evidence targets the active asset class/universe"
            )
        else:
            status = TransferabilityStatus.TRANSFERABLE_WITH_JUSTIFICATION
            reason = (
                "relevant mechanism is transferred across source scope with explicit justification; "
                "exploration only"
            )
        return ClaimResolutionResult(
            status=status,
            resolved_claim_ids=resolved,
            unresolved_claim_ids=[],
            relevant_claim_ids=relevant,
            regime_context_claim_ids=regime,
            reason=reason,
        )

    check = evaluate


def set_card_transferability(
    card: CanonicalHypothesisCard,
    result: ClaimResolutionResult,
) -> CanonicalHypothesisCard:
    """Return a new card with transferability status and a recomputed hash."""

    data = card.model_dump(mode="json", exclude={"card_hash"})
    data["transferability_status"] = result.status
    data["transferability_reason"] = result.reason
    return CanonicalHypothesisCard.model_validate(data)


class ResearchValidationResult(StrictModel):
    """Quality validation result for an incoming ResearchPacket."""

    status: Literal["PASS", "FAIL", "EXHAUSTED"]
    reason: str
    validated_claims_count: int = 0
    missing_requirements: list[str] = Field(default_factory=list)
    evidence_dossier: Any | None = None


class ResearchValidator:
    """Validate research packets for evidence quality, provenance, and data catalog feasibility before hypothesis planning."""

    _allowed_tiers = {
        "official-macro",
        "macro",
        "academic-arxiv",
        "academic",
        "sec-filing",
        "sec",
        "oecd",
        "fred",
        "worldbank",
        "quantpedia",
        "nber",
        "boe",
        "ecb",
        "fed",
    }

    def validate(
        self,
        packet: ResearchPacket | None,
        catalog: Any | None = None,
    ) -> ResearchValidationResult:
        if packet is None:
            return ResearchValidationResult(
                status="FAIL",
                reason="research packet is absent",
                missing_requirements=["research_packet"],
            )

        if not packet.claims:
            return ResearchValidationResult(
                status="FAIL",
                reason="research packet has no claims",
                missing_requirements=["claims"],
            )

        valid_claims = []
        for claim in packet.claims:
            tier = str(claim.source_tier).lower()
            text = (claim.text or "").strip()
            if tier and tier not in self._allowed_tiers and tier != "unknown":
                continue
            if not text or len(text) < 15:
                continue
            if not claim.source_ids:
                continue
            valid_claims.append(claim)

        if not valid_claims:
            return ResearchValidationResult(
                status="FAIL",
                reason="no claims meet minimum quality, provenance, or text length requirements",
                missing_requirements=["valid_claims"],
            )

        from brain_research.application.hypothesis_planning import (
            build_evidence_dossier,
        )

        dossier = build_evidence_dossier(packet)

        if not dossier.claims:
            return ResearchValidationResult(
                status="FAIL",
                reason="evidence dossier contains no addressable claims",
                missing_requirements=["dossier_claims"],
            )

        return ResearchValidationResult(
            status="PASS",
            reason="research packet passed quality validation",
            validated_claims_count=len(dossier.claims),
            evidence_dossier=dossier,
        )


__all__ = [
    "CardParityResult",
    "ClaimResolutionResult",
    "ExpressionFeasibilityGate",
    "ExpressionGateResult",
    "FieldIntentMapper",
    "ResearchSourceGate",
    "ResearchValidationResult",
    "ResearchValidator",
    "card_from_inputs",
    "normalize_pipeline_mode",
    "semantic_signature",
    "set_card_transferability",
    "validate_card_parity",
]
