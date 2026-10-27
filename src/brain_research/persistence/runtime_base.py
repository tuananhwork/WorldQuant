"""DomainStateRepository phase methods: base."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from sqlalchemy import (
    Engine,
)

from brain_research.config import Settings
from brain_research.persistence.runtime_support import (
    create_runtime_engine,
    initialize_database,
)

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)


class _DomainStateRepositoryBase:
    MAX_HISTORICAL_CANDIDATE_EXPRESSION_LIMIT = 512

    def __init__(self, engine: Engine | str) -> None:
        if isinstance(engine, str):
            self.engine = create_runtime_engine(Settings(database_url=engine))
            initialize_database(self.engine)
        else:
            self.engine = engine
