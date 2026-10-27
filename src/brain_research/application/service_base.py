"""AutonomousRunService phase methods: base."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from brain_research.agents.research_agent import ResearchAgent
from brain_research.application.artifacts import FileArtifactStore
from brain_research.application.notifications import LocalNotificationSink
from brain_research.application.research import ResearchPacketBuilder
from brain_research.config import Settings
from brain_research.domain.models_execution import SimulationResult
from brain_research.persistence.runtime import (
    DomainStateRepository,
    EmergencyStop,
    PolicyApproval,
)
from brain_research.persistence.runtime_support import (
    create_runtime_engine,
    initialize_database,
)
from brain_research.persistence.submissions import SqlAlchemySubmissionStore

if TYPE_CHECKING:
    from brain_research.domain.models_execution import (
        SimulationResult,
    )

logger = logging.getLogger(__name__)


class _AutonomousRunServiceBase:
    HISTORICAL_EXCLUDED_EXPRESSIONS_LIMIT = 256

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.engine = create_runtime_engine(settings)
        initialize_database(self.engine)
        self.repository = DomainStateRepository(self.engine)
        self.submission_store = SqlAlchemySubmissionStore(self.engine)
        self.reconcile_stale_simulations()
        self.stop = EmergencyStop(settings.emergency_stop_path)
        self.policy_approval = PolicyApproval(settings.policy_approval_path)
        self.artifacts = FileArtifactStore(settings.artifact_root)
        self.notifications = LocalNotificationSink(settings.notification_path)
        self.research_agent = ResearchAgent(
            settings,
            set(settings.research_allowed_hosts),
            artifact_store=self.artifacts,
            packet_builder=ResearchPacketBuilder(),
        )

    def reconcile_stale_simulations(
        self, stale_threshold_seconds: float | None = None
    ) -> list[SimulationResult]:
        """Reconcile stale simulation reservations that were not completed."""
        threshold = (
            stale_threshold_seconds
            if stale_threshold_seconds is not None
            else self.settings.wqb_simulation_poll_timeout_seconds
        )
        return self.repository.reconcile_stale_simulations(
            stale_threshold_seconds=threshold
        )
