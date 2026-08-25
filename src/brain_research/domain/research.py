"""Research/source artifact schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import Field

from brain_research.domain.models import (
    ResearchClaim,
    ResearchPacket,
    StrictModel,
)


class SourceSpec(StrictModel):
    source_id: str = Field(min_length=1, max_length=128)
    uri: str = Field(min_length=1, max_length=2_048)
    tier: str = Field(min_length=1, max_length=32)
    allowlisted: bool = False
    publication_date: datetime | None = None


class SourceArtifact(StrictModel):
    source_id: str
    uri: str
    tier: str = Field(default="unknown", min_length=1, max_length=32)
    retrieved_at: datetime
    content_type: str
    sha256: str = Field(min_length=64, max_length=64)
    byte_size: int = Field(ge=0)
    publication_date: datetime | None = None
    snapshot_ref: str | None = None
    text: str = ""


__all__ = ["ResearchClaim", "ResearchPacket", "SourceArtifact", "SourceSpec"]
