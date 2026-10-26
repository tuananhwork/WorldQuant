"""Request models for the control-plane API."""

from __future__ import annotations

from pydantic import BaseModel, Field


class RunStartRequest(BaseModel):
    """Bounded local run request; source URLs remain allowlist-checked in service."""

    run_id: str | None = Field(default=None, max_length=128)
    hypothesis: str | None = Field(default=None, max_length=2000)
    source_uris: list[str] = Field(default_factory=list, max_length=8)
    loop: bool = False
    max_iterations: int | None = Field(default=None, ge=1, le=10_000)


class PolicyApprovalRequest(BaseModel):
    """Require an explicit acknowledgement before enabling submit in service."""

    confirm: bool = False
