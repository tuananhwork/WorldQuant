"""Pipeline feasibility: ExpressionFeasibilityGate."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Sequence
from typing import Any

from brain_research.application.pipeline_feasibility_check import (
    ExpressionGateResult,
    _FeasibilityCheck,
)
from brain_research.application.pipeline_intent_phases import _norm, _tokens
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.models import CandidateExperiment
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    FieldIntentMap,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.pipeline_mode import normalize_pipeline_mode

logger = logging.getLogger(__name__)


_PRICE_VOLUME_INTENTS = frozenset(
    {
        "returns",
        "price",
        "price_volume",
        "volume",
        "liquidity",
        "volatility",
        "cross_sectional_factor",
        "momentum",
    }
)


# First group containing the intent decides which catalog categories align with it.
_INTENT_CATEGORY_GROUPS: tuple[tuple[frozenset[str], frozenset[str]], ...] = (
    (_PRICE_VOLUME_INTENTS, frozenset({"PRICE_VOLUME", "TECHNICAL", "MODEL"})),
    (
        frozenset(
            {
                "earnings",
                "analyst_estimates",
                "revision_velocity",
                "consensus_migration",
                "surprise",
                "disagreement",
                "dispersion",
                "upgrade",
            }
        ),
        frozenset(
            {"ANALYST", "ANALYST_ESTIMATES", "FUNDAMENTAL_BASIC", "FINANCIAL_RATIOS"}
        ),
    ),
    (
        frozenset(
            {
                "operating_profitability",
                "capital_efficiency",
                "cash_flow",
                "operating_cash_flow",
                "free_cash_flow",
                "roe",
                "roa",
                "roic",
                "gross_margin",
                "operating_margin",
                "net_margin",
                "asset_turnover",
            }
        ),
        frozenset(
            {
                "FUNDAMENTAL",
                "FUNDAMENTAL_BASIC",
                "FINANCIAL_RATIOS",
                "ANALYST",
                "ANALYST_ESTIMATES",
            }
        ),
    ),
    (
        frozenset({"sentiment", "sentiment_score", "social", "news"}),
        frozenset(
            {
                "SENTIMENT",
                "NEWS",
                "NEWS_SENTIMENT",
                "SOCIAL",
                "SOCIAL MEDIA",
                "SOCIAL_MEDIA",
            }
        ),
    ),
    (
        frozenset({"option", "options", "skew", "implied_volatility", "variance"}),
        frozenset({"OPTION", "OPTIONS", "VOLATILITY"}),
    ),
    (
        frozenset(
            {
                "debt_equity",
                "fnd_debt_to_equity",
                "leverage",
                "solvency",
                "debt",
                "interest",
            }
        ),
        frozenset({"FUNDAMENTAL", "FUNDAMENTAL_BASIC", "FINANCIAL_RATIOS"}),
    ),
    (
        frozenset({"turnover", "volume_liquidity", "adv"}),
        frozenset({"PRICE_VOLUME", "PRICE VOLUME", "LIQUIDITY"}),
    ),
)


def _category_key(category: str | None) -> str:
    """Canonical catalog-category key (case/space/hyphen insensitive)."""
    return re.sub(r"[\s-]+", "_", str(category or "").strip().upper())


class ExpressionFeasibilityGate:
    """Run the ordered card, intent, metadata, AST, and novelty gates."""

    def __init__(
        self, catalog: BrainCatalog | None = None, *, mode: str = "enforced"
    ) -> None:
        self.raw_mode = str(mode or "").strip().lower()
        self.catalog = catalog or default_catalog()
        self.mode = normalize_pipeline_mode(mode)
        self.compiler = ExpressionCompiler(self.catalog)

    def _is_field_matching_intent(self, field_name: str, intent: str) -> bool:
        """Dynamically determine if a catalog field aligns with the given economic intent."""
        intent_norm = _norm(intent)
        field_norm = _norm(field_name)
        if field_norm == intent_norm:
            return True
        f_obj = self.catalog.field_map.get(field_name)
        if not f_obj:
            return False

        intent_tokens = _tokens(intent)
        field_tokens = _tokens(
            " ".join(
                [
                    f_obj.name,
                    f_obj.field_name or "",
                    f_obj.field_role or "",
                    f_obj.description or "",
                    f_obj.category or "",
                ]
            )
        )
        if intent_tokens & field_tokens:
            return True

        category_key = _category_key(f_obj.category)
        for intents, categories in _INTENT_CATEGORY_GROUPS:
            if intent_norm in intents:
                return category_key in {_category_key(c) for c in categories}
        return False

    def check(
        self,
        card: CanonicalHypothesisCard,
        expression: str,
        *,
        field_intent_map: FieldIntentMap | None = None,
        structured_hypothesis: ResearchHypothesis | dict[str, Any] | None = None,
        packet: ResearchPacket | dict[str, Any] | None = None,
        prior_experiments: Sequence[CandidateExperiment | dict[str, Any]] | None = None,
        prior_fingerprints: Iterable[str] | None = None,
        settings: dict[str, Any] | None = None,
        external_simulation: bool = False,
    ) -> ExpressionGateResult:
        return _FeasibilityCheck(self).run(
            card=card,
            expression=expression,
            field_intent_map=field_intent_map,
            structured_hypothesis=structured_hypothesis,
            packet=packet,
            prior_experiments=prior_experiments,
            prior_fingerprints=prior_fingerprints,
            settings=settings,
            external_simulation=external_simulation,
        )

    evaluate = check
    validate = check
