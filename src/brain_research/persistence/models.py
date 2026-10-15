"""SQLAlchemy data model for run state, evidence, and idempotency.

The tables are intentionally append/audit oriented.  The LangGraph checkpointer
owns checkpoint blobs; these tables hold domain state and external-operation
identity needed for recovery and reconciliation.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import JSON


class Base(DeclarativeBase):
    """Base metadata for migrations and local tests."""


class RunRecord(Base):
    __tablename__ = "runs"

    run_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    status: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    policy_version: Mapped[str] = mapped_column(String(128), nullable=False)
    state_json: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class IterationRecord(Base):
    __tablename__ = "iterations"

    iteration_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.run_id"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    state_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ResearchPacketRecord(Base):
    __tablename__ = "research_packets"

    packet_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.run_id"), nullable=False, index=True
    )
    source_manifest: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    packet_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    packet_hash: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CandidateRecord(Base):
    __tablename__ = "candidates"

    candidate_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.run_id"), nullable=False, index=True
    )
    iteration_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    expression: Mapped[str] = mapped_column(Text, nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    lineage: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    __table_args__ = (
        UniqueConstraint("run_id", "fingerprint", name="uq_candidate_run_fingerprint"),
    )


class SimulationRecord(Base):
    __tablename__ = "simulations"

    simulation_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    candidate_id: Mapped[str] = mapped_column(
        ForeignKey("candidates.candidate_id"), nullable=False, index=True
    )
    operation_key: Mapped[str] = mapped_column(String(256), nullable=False, unique=True)
    execution_mode: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    settings: Mapped[dict[str, str]] = mapped_column(JSON, nullable=False)
    metrics: Mapped[dict[str, float]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    evidence_refs: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    result_json: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    ast_fingerprint: Mapped[str | None] = mapped_column(
        String(128), nullable=True, index=True
    )
    settings_hash: Mapped[str | None] = mapped_column(
        String(128), nullable=True, index=True
    )


class EvaluationRecord(Base):
    __tablename__ = "evaluations"

    evaluation_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    candidate_id: Mapped[str] = mapped_column(
        ForeignKey("candidates.candidate_id"), nullable=False, index=True
    )
    policy_version: Mapped[str] = mapped_column(String(128), nullable=False)
    passed: Mapped[bool] = mapped_column(nullable=False)
    scorecard: Mapped[dict[str, float]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    rejection_reasons: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class SubmissionOperationRecord(Base):
    __tablename__ = "submission_operations"

    operation_key: Mapped[str] = mapped_column(String(256), primary_key=True)
    candidate_id: Mapped[str | None] = mapped_column(
        ForeignKey("candidates.candidate_id"), nullable=True, index=True
    )
    candidate_fingerprint: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    external_id: Mapped[str | None] = mapped_column(String(256))
    evidence_refs: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    alpha_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    stage: Mapped[str | None] = mapped_column(String(32), nullable=True)
    date_submitted: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    sharpe: Mapped[float | None] = mapped_column(nullable=True)
    fitness: Mapped[float | None] = mapped_column(nullable=True)
    turnover: Mapped[float | None] = mapped_column(nullable=True)
    returns: Mapped[float | None] = mapped_column(nullable=True)
    expression: Mapped[str | None] = mapped_column(Text, nullable=True)
    checks_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    self_correlation: Mapped[float | None] = mapped_column(nullable=True)
    settings_json: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    raw_payload: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    pnl_series: Mapped[list[float]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class AuditEventRecord(Base):
    __tablename__ = "audit_events"

    event_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.run_id"), nullable=False, index=True
    )
    node: Mapped[str] = mapped_column(String(128), nullable=False)
    event_type: Mapped[str] = mapped_column(String(128), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )


class QuotaCounterRecord(Base):
    """Atomic per-day quota counter shared by worker processes."""

    __tablename__ = "quota_counters"

    counter_key: Mapped[str] = mapped_column(String(128), primary_key=True)
    quota_day: Mapped[str] = mapped_column(String(10), primary_key=True)
    used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class RunLeaseRecord(Base):
    """Short-lived lease preventing concurrent graph workers for one run."""

    __tablename__ = "run_leases"

    run_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )


class ResearchHypothesisRecord(Base):
    __tablename__ = "research_hypotheses"

    hypothesis_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.run_id"), nullable=False, index=True
    )
    packet_id: Mapped[str | None] = mapped_column(
        ForeignKey("research_packets.packet_id"), nullable=True, index=True
    )
    goal_id: Mapped[str | None] = mapped_column(String(128))
    title: Mapped[str] = mapped_column(String(256), default="")
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    rationale: Mapped[str] = mapped_column(Text, default="")
    tags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class ResearchFindingRecord(Base):
    __tablename__ = "research_findings"

    finding_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.run_id"), nullable=False, index=True
    )
    hypothesis_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    conclusion: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float] = mapped_column(nullable=False, default=0.5)
    evidence_summary: Mapped[str] = mapped_column(Text, default="")
    finding_json: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    category: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    failure_mode: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    target_fields: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )


class ExperimentRecord(Base):
    __tablename__ = "experiments"

    experiment_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.run_id"), nullable=False, index=True
    )
    hypothesis_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    candidate_id: Mapped[str] = mapped_column(
        ForeignKey("candidates.candidate_id"), nullable=False, index=True
    )
    parent_experiment_id: Mapped[str | None] = mapped_column(String(128))
    experiment_type: Mapped[str] = mapped_column(String(64), nullable=False)
    decision: Mapped[str | None] = mapped_column(String(64))
    metrics: Mapped[dict[str, float]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    rejection_reasons: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list
    )
    analysis: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class LedgerRecord(Base):
    __tablename__ = "experiment_ledger"

    entry_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    hypothesis_id: Mapped[str | None] = mapped_column(String(128), index=True)
    parent_hypothesis_id: Mapped[str | None] = mapped_column(String(128))
    candidate_id: Mapped[str | None] = mapped_column(String(128), index=True)
    parent_candidate_id: Mapped[str | None] = mapped_column(String(128))
    expression: Mapped[str | None] = mapped_column(Text)
    fingerprint: Mapped[str | None] = mapped_column(String(128), index=True)
    factor_family: Mapped[str | None] = mapped_column(String(64), index=True)
    universe: Mapped[str] = mapped_column(String(32), default="TOP3000")
    region: Mapped[str] = mapped_column(String(32), default="USA")
    delay: Mapped[str] = mapped_column(String(8), default="1")
    status: Mapped[str] = mapped_column(String(64), default="RECORDED")
    parameters: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    metrics: Mapped[dict[str, float]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    rejection_reasons: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list
    )
    lineage: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )

    __table_args__ = (
        Index("idx_ledger_run_event", "run_id", "event_type"),
        Index("idx_ledger_cand_event", "candidate_id", "event_type"),
    )


class KnownCorrelationRecord(Base):
    __tablename__ = "known_correlations"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    alpha_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    expression: Mapped[str] = mapped_column(Text, nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    correlated_alpha_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    max_correlation: Mapped[float] = mapped_column(Float, nullable=False, index=True)
    toxic_denominators: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list
    )
    toxic_operators: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class ResearchMemorySnapshotRecord(Base):
    __tablename__ = "research_memory_snapshots"

    snapshot_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.run_id"), nullable=False, index=True
    )
    cartography_json: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    patterns_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )


class KnownOsDailyPnlRecord(Base):
    __tablename__ = "known_os_daily_pnl"

    alpha_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    expression: Mapped[str | None] = mapped_column(Text, nullable=True)
    date_submitted: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    region: Mapped[str] = mapped_column(String(32), default="USA", index=True)
    universe: Mapped[str] = mapped_column(String(32), default="TOP3000", index=True)
    sharpe: Mapped[float | None] = mapped_column(Float, nullable=True)
    fitness: Mapped[float | None] = mapped_column(Float, nullable=True)
    turnover: Mapped[float | None] = mapped_column(Float, nullable=True)
    returns: Mapped[float | None] = mapped_column(Float, nullable=True)
    self_correlation: Mapped[float | None] = mapped_column(Float, nullable=True)
    daily_pnl_json: Mapped[dict[str, float]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    trading_days_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
