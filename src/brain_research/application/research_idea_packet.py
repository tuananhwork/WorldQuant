"""Research idea packet helpers split from research_synthesis."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from uuid import uuid4

from brain_research.adapters.vector_store import search_vector_datafields
from brain_research.domain.alpha import default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.models_research import (
    EvidenceQuality,
    ExpectedDirection,
    FalsificationCriterion,
    Horizon,
    HorizonUnit,
    ResearchClaim,
    ResearchPacket,
)
from brain_research.llm_contracts.synthesis import (
    LLMResearchIdea as LLMResearchIdea,
)

logger = logging.getLogger(__name__)


class _LlmIdeaPacketAssembly:
    """Method-object form of `assemble_research_packet_from_llm_idea`: locals become attributes, phases become methods."""

    def __init__(
        self,
        idea: LLMResearchIdea,
        catalog: BrainCatalog | None,
        lineage_id: str | None,
        call_id: str | None,
        iteration_id: str | None,
        category: str | None,
        topic: str | None,
        min_sharpe: float,
    ) -> None:
        self.idea = idea
        self.catalog = catalog
        self.lineage_id = lineage_id
        self.call_id = call_id
        self.iteration_id = iteration_id
        self.category = category
        self.topic = topic
        self.min_sharpe = min_sharpe

    def run(self) -> ResearchPacket:
        self.cat = self.catalog or default_catalog()
        self.packet_id = f"pkt-{uuid4().hex[:12]}"
        self.now = datetime.now(timezone.utc)

        # 1. Search WorldQuant Catalog Datafields using vector semantics
        import re

        self.cat_field_map = {
            getattr(f, "name", ""): f for f in (getattr(self.cat, "fields", []) or [])
        }
        self.allowed_cat_keys = {
            re.sub(r"[^a-z0-9]+", "_", str(c).lower()).strip("_")
            for c in (self.idea.target_categories or [])
            if str(c).strip()
        }

        self._match_catalog_fields()

        # Preserve LLM research keywords while incorporating vector-matched catalog fields
        self._build_claims()

        # 3. Horizon & Direction
        self._resolve_direction_and_falsifications()

        self.packet = ResearchPacket(
            packet_id=self.packet_id,
            source_manifest=[f"synthetic://llm-research/{self.packet_id}"],
            claims=self.claims,
            hypothesis=f"{self.idea.anomaly_name}: {self.idea.economic_rationale}",
            title=self.idea.anomaly_name,
            abstract=self.idea.economic_rationale,
            mechanism=self.idea.market_mechanism,
            expected_direction=self.exp_dir,
            horizon=Horizon(value=self.horizon_days, unit=HorizonUnit.DAYS),
            falsification_criteria=self.falsifications,
            target_categories=self.idea.target_categories[:16],
            target_field_keywords=(
                self.target_kws[:16]
                if self.target_kws
                else (
                    self.matched_fields[:16]
                    if self.matched_fields
                    else self.idea.target_field_keywords[:16]
                )
            ),
            target_data_descriptions=self.idea.target_data_descriptions[:16],
            evidence_quality=EvidenceQuality.SYNTHETIC_LLM_DEDUPLICATED,
            supporting_claim_ids=[c.claim_id for c in self.claims],
            created_at=self.now,
            lineage_id=self.lineage_id or f"lineage-{self.packet_id}",
            call_id=self.call_id or f"research-{self.packet_id}",
            iteration_id=self.iteration_id,
            category=self.category or self.idea.factor_category,
            topic=self.topic,
        )

        return self.packet

    def _match_catalog_fields(self) -> None:
        """Match catalog fields from vector search and the target categories."""
        from brain_research.application.context_compiler_support import _metric_stem

        self.matched_fields: list[str] = []
        self.seen_matched_stems: set[str] = set()
        self.queries = [
            *self.idea.target_data_descriptions,
            *self.idea.target_field_keywords,
            self.idea.anomaly_name,
        ]
        for self.q in self.queries[:4]:
            try:
                self.hits = search_vector_datafields(self.q, top_k=5)
                for self.hit in self.hits:
                    fname = self.hit.get("name") or self.hit.get("id")
                    hit_cat = str(self.hit.get("category", "") or "")
                    if (
                        fname
                        and fname not in self.matched_fields
                        and self._is_valid_synthesis_field(str(fname), hit_cat)
                    ):
                        self.f_stem = _metric_stem(str(fname))
                        if self.f_stem not in self.seen_matched_stems:
                            self.matched_fields.append(str(fname))
                            self.seen_matched_stems.add(self.f_stem)
            except Exception:
                logger.debug(
                    "Suppressed exception in assemble_research_packet_from_llm_idea()",
                    exc_info=True,
                )
                pass

        # Fallback to catalog category fields ONLY if both vector search AND idea keywords are sparse/empty
        if len(self.matched_fields) < 3 and not self.idea.target_field_keywords:
            for self.cat_name in self.idea.target_categories:
                self.matching_cat_fields = [
                    f.name
                    for f in self.cat.fields
                    if f.category and f.category.lower() == self.cat_name.lower()
                ]
                for self.f_name in self.matching_cat_fields[:6]:
                    if self.f_name not in self.matched_fields:
                        self.matched_fields.append(self.f_name)

    def _build_claims(self) -> None:
        """Build target keywords and the idea's research claims."""
        self.target_kws: list[str] = []
        for self.kw in self.idea.target_field_keywords:
            if self.kw and self.kw not in self.target_kws:
                self.target_kws.append(self.kw)
        for self.mf in self.matched_fields:
            if self.mf and self.mf not in self.target_kws:
                self.target_kws.append(self.mf)

        # 2. Construct ResearchClaim objects
        self.claims: list[ResearchClaim] = [
            ResearchClaim(
                claim_id=f"clm-{uuid4().hex[:8]}",
                text=f"Economic Rationale: {self.idea.economic_rationale}",
                source_ids=[f"synthetic://llm-research/{self.packet_id}"],
                as_of=self.now,
                leakage_checked=True,
            ),
            ResearchClaim(
                claim_id=f"clm-{uuid4().hex[:8]}",
                text=f"Market Mechanism: {self.idea.market_mechanism}",
                source_ids=[f"synthetic://llm-research/{self.packet_id}"],
                as_of=self.now,
                leakage_checked=True,
            ),
        ]

    def _resolve_direction_and_falsifications(self) -> None:
        """Resolve the horizon, expected direction and falsification criteria."""
        self.horizon_days = max(1, min(252, self.idea.holding_horizon_days))
        self.exp_dir = (
            ExpectedDirection.POSITIVE
            if self.idea.expected_direction == "POSITIVE"
            else ExpectedDirection.NEGATIVE
        )

        self.falsifications = [
            FalsificationCriterion(
                metric="sharpe",
                operator="<",
                threshold=self.min_sharpe,
                window=f"{self.horizon_days}d",
            )
        ]

    def _is_valid_synthesis_field(self, fname: str, hit_cat: str = "") -> bool:
        from brain_research.domain.catalog_data import is_valid_alpha_matrix_field

        f_low = fname.lower()
        if (
            f_low.startswith(("fn_", "fnd2_", "fnd6_new", "fnd6_cptnew", "pv13_"))
            or f_low.endswith(
                (
                    "_flag",
                    "_ft",
                    "_currency",
                    "_code",
                    "_person",
                    "_bk",
                    "_company_count",
                )
            )
            or "deferred_tax" in f_low
        ):
            return False
        f_obj = self.cat_field_map.get(fname)
        if f_obj is not None:
            if not is_valid_alpha_matrix_field(f_obj, min_coverage=0.65):
                return False
            ds_id = str(getattr(f_obj, "dataset_id", "") or "").lower()
            subcat = str(getattr(f_obj, "subcategory", "") or "").lower()
            desc_low = str(getattr(f_obj, "description", "") or "").lower()
            if (
                ds_id == "fundamental2"
                or "footnote" in subcat
                or "forecast type" in desc_low
            ):
                return False
            f_cat = str(getattr(f_obj, "category", "") or hit_cat or "").strip()
            if self.allowed_cat_keys and f_cat:
                f_cat_key = re.sub(r"[^a-z0-9]+", "_", f_cat.lower()).strip("_")
                if (
                    f_cat_key
                    and f_cat_key not in ("unknown", "other")
                    and not any(
                        ac in f_cat_key or f_cat_key in ac
                        for ac in self.allowed_cat_keys
                    )
                ):
                    return False
        elif self.allowed_cat_keys and hit_cat:
            h_cat_key = re.sub(r"[^a-z0-9]+", "_", hit_cat.lower()).strip("_")
            if (
                h_cat_key
                and h_cat_key not in ("unknown", "other")
                and not any(
                    ac in h_cat_key or h_cat_key in ac for ac in self.allowed_cat_keys
                )
            ):
                return False
        return True
