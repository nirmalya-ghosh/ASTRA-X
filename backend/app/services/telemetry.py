"""Telemetry helpers: Prometheus metrics + optional OpenTelemetry spans."""

from __future__ import annotations

import logging
import os
from contextlib import nullcontext

from prometheus_client import Counter, Histogram

logger = logging.getLogger("astrax.telemetry")

DETECTION_RUNS = Counter(
    "astrax_detection_runs_total",
    "Total detection pipeline executions",
    ["status"],
)
DETECTION_DURATION_SECONDS = Histogram(
    "astrax_detection_duration_seconds",
    "Detection pipeline end-to-end execution duration in seconds",
    buckets=(0.1, 0.5, 1.0, 2.5, 5.0, 15.0, 30.0, 60.0),
)
CANDIDATES_DETECTED = Counter(
    "astrax_candidates_detected_total",
    "Total candidate detections persisted",
)

_TRACER = None


def init_tracer():
    global _TRACER
    if _TRACER is not None:
        return _TRACER
    try:
        from opentelemetry import trace

        _TRACER = trace.get_tracer("astrax.backend")
    except Exception:
        _TRACER = None
    return _TRACER


def trace_span(name: str, attributes: dict | None = None):
    tracer = init_tracer()
    if tracer is None:
        return nullcontext()
    try:
        return tracer.start_as_current_span(name, attributes=attributes or {})
    except Exception:
        return nullcontext()
