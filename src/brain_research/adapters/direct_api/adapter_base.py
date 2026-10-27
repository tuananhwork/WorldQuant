"""BrainDirectApiAdapter phase methods: base."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import httpx

from brain_research.adapters.auth import BrainAuthSession
from brain_research.adapters.direct_api.client import (
    ApiRatePacer,
)
from brain_research.application.artifacts import FileArtifactStore
from brain_research.application.contracts import (
    BrowserAdapter,
    LeaseRenewer,
    SimulationStore,
    SubmissionStore,
)
from brain_research.config import Settings
from brain_research.persistence.runtime import (
    EmergencyStop,
    PauseControl,
    QuotaGuard,
)
from brain_research.persistence.simulation_cache import (
    SimulationCache,
)

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)


class _BrainDirectApiAdapterBase(BrowserAdapter):
    def __init__(
        self,
        settings: Settings,
        *,
        artifact_store: FileArtifactStore | None = None,
        quota_guard: QuotaGuard | None = None,
        simulation_store: SimulationStore | None = None,
        submission_store: SubmissionStore | None = None,
        emergency_stop: EmergencyStop | None = None,
        pause_control: PauseControl | None = None,
        auth_session: BrainAuthSession | None = None,
        http_client: httpx.Client | None = None,
        lease_renewer: LeaseRenewer | None = None,
        submit_delay_seconds: float | None = None,
        simulation_cache: SimulationCache | None = None,
        research_memory: Any | None = None,
    ) -> None:
        self.settings = settings
        self.artifact_store = artifact_store
        self.quota_guard = quota_guard
        self.simulation_store = simulation_store
        self.submission_store = submission_store
        self.emergency_stop = emergency_stop or EmergencyStop(
            settings.emergency_stop_path
        )
        self.pause_control = pause_control or PauseControl(settings.pause_path)
        self.auth_session = auth_session or BrainAuthSession(settings)
        self._http_client = http_client
        self.lease_renewer = lease_renewer
        self.research_memory = research_memory
        self.last_correlation_feedback: Any | None = None
        self.submit_delay_seconds = (
            submit_delay_seconds
            if submit_delay_seconds is not None
            else settings.wqb_submit_delay_seconds
        )
        self.catalog_cache_path = settings.artifact_root / "catalog_snapshot.json"
        self.simulation_cache = simulation_cache or SimulationCache(
            engine=getattr(simulation_store, "engine", None)
        )
        self._rate_pacer = ApiRatePacer(
            min_interval=getattr(settings, "wqb_api_min_request_interval_seconds", 0.4),
            hourly_limit=getattr(settings, "wqb_api_hourly_rate_limit", 1800),
        )
