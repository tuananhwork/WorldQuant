"""WorldQuant Brain Direct API submodules: client, catalog, simulation, and submission."""

from __future__ import annotations

from brain_research.adapters.auth import BrainAuthSession
from brain_research.adapters.direct_api.adapter import BrainDirectApiAdapter
from brain_research.adapters.direct_api.catalog import (
    _field_specs,
    _is_event_like_metadata,
    _is_rich_catalog,
    _metadata_text,
    _names,
    _normalize_catalog_snapshot_payload,
    _operator_specs,
    _optional_text,
    _parse_signature_arity,
)
from brain_research.adapters.direct_api.client import (
    ApiRatePacer,
    _PoolRateLimiter,
)
from brain_research.adapters.direct_api.simulation import (
    _finite_metrics,
    _metric_sets,
    _safe_checks,
)
from brain_research.domain.simulation_settings import (
    DEFAULT_WQB_SETTINGS,
    _normalize_settings,
)

__all__ = [
    "BrainDirectApiAdapter",
    "BrainAuthSession",
    "ApiRatePacer",
    "DEFAULT_WQB_SETTINGS",
    "_PoolRateLimiter",
    "_field_specs",
    "_finite_metrics",
    "_is_event_like_metadata",
    "_is_rich_catalog",
    "_metadata_text",
    "_metric_sets",
    "_names",
    "_normalize_catalog_snapshot_payload",
    "_normalize_settings",
    "_operator_specs",
    "_optional_text",
    "_parse_signature_arity",
    "_safe_checks",
]
