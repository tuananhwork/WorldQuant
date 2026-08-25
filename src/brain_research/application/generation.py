"""Structured hypothesis and expression generation behind typed boundaries."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from pydantic import Field

from brain_research.application.llm import OpenAICompatibleClient
from brain_research.domain.alpha import BrainCatalog, ExpressionCompiler
from brain_research.domain.models import AlphaCandidate, ResearchPacket, StrictModel


class GeneratedAlphaBatch(StrictModel):
    """The only LLM shape accepted by the alpha generation node."""

    hypothesis: str = Field(min_length=1, max_length=8_192)
    expressions: list[str] = Field(min_length=1, max_length=32)
    rationale: list[str] = Field(default_factory=list, max_length=32)


class GenerationResult(StrictModel):
    """Compiled candidates plus model/prompt lineage."""

    prompt_version: str
    prompt_hash: str = Field(min_length=64, max_length=64)
    model_name: str
    generated_at: datetime
    candidates: list[AlphaCandidate] = Field(default_factory=list)
    rejected_expressions: list[str] = Field(default_factory=list)
    usage: dict[str, float] = Field(default_factory=dict)


class AlphaGenerator:
    """Ask the LLM for ideas, then make the local compiler the source of truth."""

    def __init__(
        self,
        *,
        client: OpenAICompatibleClient,
        catalog: BrainCatalog,
        prompt_version: str = "alpha-generation-v1",
        max_candidates: int = 8,
    ) -> None:
        self.client = client
        self.compiler = ExpressionCompiler(catalog)
        self.prompt_version = prompt_version
        self.max_candidates = max(1, min(max_candidates, 32))

    def generate(self, packet: ResearchPacket) -> GenerationResult:
        context = "\n".join(
            f"[{claim.claim_id}] {claim.text} (sources: {', '.join(claim.source_ids)})"
            for claim in packet.claims
        )
        system_prompt = (
            "You generate WorldQuant BRAIN FASTEXPR candidates. "
            "Return only the requested JSON schema. Use only catalog-resolved "
            "fields/operators supplied by the user. Never invent citations, "
            "future information, credentials, browser state, or submit actions."
        )
        user_prompt = (
            f"Prompt version: {self.prompt_version}\n"
            f"Research hypothesis: {packet.hypothesis}\n"
            "Allowed fields: "
            f"{', '.join(sorted(self.compiler.catalog.field_names))}\n"
            "Allowed operators: "
            f"{', '.join(sorted(self.compiler.catalog.operator_map))}\n"
            "Formula patterns extracted from cited sources: "
            f"{', '.join(packet.formula_patterns) or 'none'}\n"
            f"Cited claims:\n{context}\n"
            f"Produce a concise hypothesis and 1 to {self.max_candidates} distinct "
            "expressions. The expressions array must not be empty; use "
            "rank(close) if no other expression is justified."
        )
        prompt_hash = hashlib.sha256(
            json.dumps(
                {"system": system_prompt, "user": user_prompt},
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
        response = self.client.complete_json(
            system=system_prompt,
            user=user_prompt,
            response_model=GeneratedAlphaBatch,
            temperature=0.2,
        )
        candidates: list[AlphaCandidate] = []
        rejected: list[str] = []
        seen: set[str] = set()
        expressions = [
            *packet.formula_patterns,
            *response.expressions,
        ][: self.max_candidates]
        for index, expression in enumerate(expressions):
            validation = self.compiler.validate(expression)
            if not validation.valid:
                rejected.append(expression)
                continue
            candidate = self.compiler.compile(
                candidate_id=f"candidate-{packet.packet_id}-{index + 1}",
                expression=validation.normalized_expression,
                lineage=[packet.packet_id, self.prompt_version],
            )
            if candidate.fingerprint in seen:
                rejected.append(expression)
                continue
            seen.add(candidate.fingerprint)
            candidates.append(candidate)
        return GenerationResult(
            prompt_version=self.prompt_version,
            prompt_hash=prompt_hash,
            model_name=self.client.current_model_name,
            generated_at=datetime.now(timezone.utc),
            candidates=candidates,
            rejected_expressions=rejected,
            usage=self.client.last_usage,
        )
