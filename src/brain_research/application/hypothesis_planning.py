"""Evidence-first inputs and normalization for hypothesis formulation."""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime
from typing import Any

from brain_research.application.pipeline_contracts import (  # noqa: F401
    CardParityResult,
    ClaimResolutionResult,
    ResearchSourceGate,
    card_from_inputs,
    set_card_transferability,
    validate_card_parity,
)
from brain_research.domain.models import (
    EvidenceQuality,
    ExpectedDirection,
    HypothesisFormulation,
    ResearchPacket,
    StrictModel,
)

_FORMULA_CALL_START = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z_][A-Za-z0-9_]*\s*\(")
_FORMULA_LABEL = re.compile(r"\bformula\s+patterns?\s*:\s*.*", re.IGNORECASE)
_UNSUPPORTED_INTENT_MARKERS = (
    "13f",
    "insider",
    "borrow_fee",
    "loan_utilization",
    "t10y2y",
    "macro_yield_curve",
    "macro_regime",
    "short_interest",
)


def _redact_balanced_formula_calls(text: str) -> str:
    """Remove function-shaped formula snippets before crossing the LLM seam."""

    redacted = text
    while True:
        match = _FORMULA_CALL_START.search(redacted)
        if match is None:
            return redacted
        open_index = redacted.find("(", match.start(), match.end())
        depth = 0
        close_index: int | None = None
        for index in range(open_index, len(redacted)):
            char = redacted[index]
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0:
                    close_index = index
                    break
        if close_index is None:
            return redacted
        redacted = f"{redacted[:match.start()]}[formula omitted]{redacted[close_index + 1:]}"


def _english_context(text: object) -> str:
    """Return an ASCII technical-English context fragment or an empty value."""

    value = str(text or "").strip()
    if not value:
        return ""
    # Preserve a small punctuation set.  A mostly-English source may contain
    # a limited Latin diacritic (for example, ``Naïve``); normalize that
    # harmless spelling variation instead of discarding the whole evidence
    # claim.  Larger or non-Latin fragments still fail closed at this seam so
    # prompts remain technical English.
    punctuation_translations: dict[str, str | int | None] = {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2026": "...",
        "\u00a0": " ",
    }
    value = value.translate(str.maketrans(punctuation_translations))
    non_ascii = [char for char in value if ord(char) > 127]
    if len(non_ascii) > 2 or any(
        not unicodedata.name(char, "").startswith("LATIN") for char in non_ascii
    ):
        return ""
    return unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")


def sanitize_english_context(text: object, *, fallback: str = "") -> str:
    """Expose the fail-closed language boundary for prompt assembly."""

    return _english_context(text) or fallback


def _safe_evidence_text(text: str, formula_patterns: list[str]) -> str:
    """Keep prose evidence while excluding raw source formula material."""

    safe = _english_context(text)
    if not safe:
        return ""
    for pattern in sorted(formula_patterns, key=len, reverse=True):
        normalized_pattern = _english_context(pattern)
        if normalized_pattern:
            safe = safe.replace(normalized_pattern, "[formula omitted]")
    safe = _redact_balanced_formula_calls(safe)
    safe = _FORMULA_LABEL.sub("", safe)
    return " ".join(safe.split())


def _safe_intents(values: list[str]) -> list[str]:
    """Keep conceptual, equity-relevant intents in the LLM dossier."""

    result: list[str] = []
    for value in values:
        intent = _english_context(value)
        lowered = intent.lower()
        if not intent or any(marker in lowered for marker in _UNSUPPORTED_INTENT_MARKERS):
            continue
        if intent not in result:
            result.append(intent)
    return result[:32]


class EvidenceDossierClaim(StrictModel):
    """Compact, citation-addressable claim exposed to the hypothesis planner."""

    claim_id: str
    source_id: str
    source_tier: str
    as_of: datetime
    content_hash: str | None = None
    evidence: str


class EvidenceDossier(StrictModel):
    """Structured research evidence; raw source text stays outside the LLM seam."""

    dossier_id: str
    evidence_quality: EvidenceQuality
    source_manifest: list[str]
    claims: list[EvidenceDossierClaim]
    data_intents: list[str]

    def render(self, *, max_claim_chars: int = 1_400) -> str:
        """Render a bounded, deterministic payload for a hypothesis planner."""

        payload: dict[str, Any] = self.model_dump(mode="json")
        for claim in payload["claims"]:
            claim["evidence"] = str(claim["evidence"])[:max_claim_chars]
        return json.dumps(payload, ensure_ascii=True, sort_keys=True)


def build_evidence_dossier(packet: ResearchPacket) -> EvidenceDossier:
    """Project a packet into stable claim IDs without losing source hashes."""

    claims: list[EvidenceDossierClaim] = []
    for claim in packet.claims:
        evidence = _safe_evidence_text(claim.text, packet.formula_patterns)
        if evidence:
            claims.append(
                EvidenceDossierClaim(
                    claim_id=f"claim-{len(claims) + 1}",
                    source_id=claim.source_ids[0],
                    source_tier=claim.source_tier,
                    as_of=claim.as_of,
                    content_hash=claim.content_hash,
                    evidence=evidence,
                )
            )
    intents = list(packet.conditioning)
    if packet.hypothesis_payload:
        intents = list(packet.hypothesis_payload.target_proxies) or intents
    return EvidenceDossier(
        dossier_id=packet.packet_id,
        evidence_quality=packet.evidence_quality,
        source_manifest=list(packet.source_manifest),
        claims=claims,
        data_intents=_safe_intents(intents),
    )


def normalize_expected_direction(value: object) -> str:
    """Normalize provider prose to the domain's small directional vocabulary."""

    normalized = str(value or "").strip().lower()
    if normalized.startswith("negative") or normalized == ExpectedDirection.NEGATIVE.value:
        return ExpectedDirection.NEGATIVE.value
    if normalized.startswith("null") or normalized == ExpectedDirection.NULL.value:
        return ExpectedDirection.NULL.value
    if normalized.startswith("positive") or normalized == ExpectedDirection.POSITIVE.value:
        return ExpectedDirection.POSITIVE.value
    raise ValueError("hypothesis proposal has an unsupported expected direction")


def normalize_hypothesis_formulation(
    formulation: HypothesisFormulation,
    dossier: EvidenceDossier,
) -> HypothesisFormulation:
    """Normalize compatible provider prose and validate any returned citations."""

    dossier_claim_ids = [claim.claim_id for claim in dossier.claims]
    claim_id_set = set(dossier_claim_ids)
    if isinstance(formulation, dict):
        provided_ids = list(formulation.get("supporting_claim_ids") or [])
        assumptions = list(formulation.get("assumptions") or [])
    else:
        provided_ids = list(getattr(formulation, "supporting_claim_ids", []) or [])
        assumptions = list(getattr(formulation, "assumptions", []) or [])

    if not dossier_claim_ids:
        supporting_claim_ids = provided_ids[:8]
    elif not provided_ids:
        supporting_claim_ids = dossier_claim_ids[:1]
    else:
        valid_matches = [cid for cid in provided_ids if cid in claim_id_set]
        external_citations = [cid for cid in provided_ids if cid not in claim_id_set]

        if valid_matches:
            supporting_claim_ids = list(dict.fromkeys(valid_matches))[:8]
        else:
            supporting_claim_ids = dossier_claim_ids[:8]

        if external_citations:
            for citation in external_citations:
                if citation not in assumptions:
                    assumptions.append(citation)
            assumptions = list(dict.fromkeys(assumptions))[:8]

    if isinstance(formulation, dict):
        rationale = str(formulation.get("rationale") or formulation.get("mechanism") or "").strip()
        exp_dir = formulation.get("expected_direction")
        proxies = list(formulation.get("target_proxies") or formulation.get("target_intents") or [])
        if not rationale:
            raise ValueError("hypothesis proposal is missing an economic rationale")
        form_dict = dict(formulation)
        form_dict.update({
            "rationale": rationale,
            "expected_direction": normalize_expected_direction(exp_dir),
            "target_proxies": proxies[:32],
            "supporting_claim_ids": supporting_claim_ids,
            "assumptions": assumptions,
        })
        return HypothesisFormulation.model_validate(form_dict)

    rationale = formulation.rationale.strip() or (formulation.mechanism or "").strip()
    target_proxies = list(formulation.target_proxies or formulation.target_intents)
    if not rationale:
        raise ValueError("hypothesis proposal is missing an economic rationale")
    return formulation.model_copy(
        update={
            "rationale": rationale,
            "expected_direction": normalize_expected_direction(formulation.expected_direction),
            "target_proxies": target_proxies[:32],
            "supporting_claim_ids": supporting_claim_ids,
            "assumptions": assumptions,
        }
    )


# Public names kept close to the existing evidence/hypothesis seam for callers
# migrating from the legacy packet -> hypothesis flow.
build_canonical_hypothesis_card = card_from_inputs
