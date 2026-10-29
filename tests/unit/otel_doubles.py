"""Test helper: an active (non-recording) OpenTelemetry span context."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from opentelemetry import trace as otel_trace
from opentelemetry.trace import NonRecordingSpan, SpanContext, TraceFlags


@contextmanager
def active_otel_span() -> Iterator[None]:
    """Make the current OTel context carry a valid span, as inside an SDK observation."""
    context = SpanContext(
        trace_id=0x1234567890ABCDEF1234567890ABCDEF,
        span_id=0x1234567890ABCDEF,
        is_remote=False,
        trace_flags=TraceFlags(TraceFlags.SAMPLED),
    )
    with otel_trace.use_span(NonRecordingSpan(context)):
        yield
