"""Context compiler scoring: _SemanticFieldRetrievalScoring."""

from __future__ import annotations

import logging
import math
import re
from typing import Any

from brain_research.application.context_compiler_category_quotas import (
    _SemanticFieldRetrievalCategoryQuotas,
)
from brain_research.application.context_compiler_support import (
    COMMON_STOPWORDS,
    DOMAIN_SCAFFOLDING_STOPWORDS,
    SemanticFieldSelection,
    _expand_concept_tokens,
    _field_matches_concept,
    _universe_covers,
    check_options_coverage_sparsity,
    compute_semantic_compatibility,
    is_field_incompatible_with_short_horizon,
)
from brain_research.domain.fundamental_fields import CANONICAL_FUNDAMENTAL_FIELDS
from brain_research.domain.transformations import (
    parse_fast_expr as parse_fast_expr,
)

logger = logging.getLogger(__name__)


class _SemanticFieldRetrievalScoring(_SemanticFieldRetrievalCategoryQuotas):
    def tokens(self, value: object) -> set[str]:
        return _expand_concept_tokens(value)

    def lexical_score_field(self, name: str) -> float:
        self.meta = self.metadata[name]
        self.has_meta = self.meta is not None
        self.cat = str(getattr(self.meta, "category", "") or "").upper()
        self.desc = str(getattr(self.meta, "description", "") or "").strip()

        self._score_relevance(name)

        # Coverage bonus (favour high universe coverage; ADR-132 calibrates canonical fundamental6 0.50 placeholder to 0.90)
        self._score_field_quality(name)

        # Metadata quality weighting:
        # Heavily penalize unknown fields with no description or unknown category
        if not self.has_meta or self.cat in {"UNKNOWN", ""}:
            if self.score == 0.0:
                # No relevance at all -> exclude
                return -100.0
            self.score -= 5.0
        else:
            # Reward well-specified metadata
            if self.desc and self.desc.lower() != "unknown":
                self.score += 1.5
            if self.cat not in {"UNKNOWN", "OTHER"}:
                self.score += 1.0

        # ADR-130: Horizon & Update Frequency Alignment
        self._score_horizon_and_coverage(name)

        return self.score

    def score_field(self, name: str) -> float:
        self.v_r = self.vector_ranks.get(name, 999)
        self.rrf = (
            (1.0 / (60 + self.lexical_ranks[name]))
            + (1.0 / (60 + self.semantic_ranks[name]))
            + (1.0 / (60 + self.v_r))
        )
        self.vector_bonus = (
            10.0 if name in self.vector_ranks and self.vector_ranks[name] <= 20 else 0.0
        )
        return (
            self.lexical_score_field(name)
            + 8.0 * self.semantic_scores[name]
            + self.vector_bonus
            + 20.0 * self.rrf
        )

    def _check_lineage_and_names(self) -> list[str] | None:
        """Reject stale lineage/snapshot requests and empty catalogs."""
        self.lineage_id = getattr(self.packet, "lineage_id", None)
        self.snapshot_hash = getattr(self.packet, "context_snapshot_hash", None)
        if (
            self.expected_lineage_id is not None
            and self.lineage_id != self.expected_lineage_id
        ):
            raise ValueError("stale hypothesis lineage context")
        if (
            self.expected_context_snapshot_hash is not None
            and self.snapshot_hash != self.expected_context_snapshot_hash
        ):
            raise ValueError("stale hypothesis context snapshot")
        self.raw_names = getattr(self.catalog, "field_names", ())
        self.names_value = (
            self.raw_names() if callable(self.raw_names) else self.raw_names
        )
        if not isinstance(self.names_value, (set, list, tuple, frozenset)):
            return []
        self.all_names = {str(name) for name in self.names_value if str(name)}
        if not self.all_names:
            return []

        return None

    def _collect_available_fields(self) -> None:
        """Filter catalog fields by coverage, delay, universe and exclusions."""
        for name in self.all_names:
            if name.lower() in self.excluded_set:
                continue
            self.item = self.metadata.get(name)
            if self.item is not None:
                if (
                    self.regular_inputs_only
                    and getattr(self.item, "is_event", False) is True
                ):
                    self.event_fields_excluded.append(name)
                    continue
                # Check license
                if getattr(self.item, "is_licensed", True) is False:
                    continue
                # Check region if specified on field
                self.f_region = getattr(self.item, "region", None)
                if self.region and self.f_region:
                    if str(self.f_region).upper() not in {
                        str(self.region).upper(),
                        "GLO",
                        "GLOBAL",
                    }:
                        continue
                # Check delay if specified on field
                self.f_delay = getattr(self.item, "delay", None)
                if self.delay is not None and self.f_delay is not None:
                    if int(self.f_delay) != int(self.delay):
                        continue
                # Check universe if specified on field
                self.f_universe = getattr(self.item, "universe", None)
                if self.universe and self.f_universe:
                    if not _universe_covers(self.f_universe, self.universe):
                        continue
                # ADR-132 / ADR-137: Block noisy/sparse Footnote disclosures, metadata flags, and vendor bloat
                self.f_ds = str(getattr(self.item, "dataset_id", "") or "").lower()
                self.f_subcat = str(getattr(self.item, "subcategory", "") or "").lower()
                self.f_desc_low = str(
                    getattr(self.item, "description", "") or ""
                ).lower()
                self.name_low_s1 = name.lower()
                if (
                    self.f_ds == "fundamental2"
                    or "footnote" in self.f_subcat
                    or self.name_low_s1.startswith(
                        ("fn_", "fnd6_new", "fnd6_cptnew", "pv13_")
                    )
                    or self.name_low_s1.endswith(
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
                    or "deferred_tax" in self.name_low_s1
                    or "forecast type" in self.f_desc_low
                ) and self.name_low_s1 not in self.req_intent_set:
                    continue

                # ADR-160: Enforce strict frequency and universe coverage tiering for short horizons
                self.is_pure_liq_stage1 = bool(
                    (
                        self.topic
                        and any(
                            t in str(self.topic).upper()
                            for t in ("VOLUME_LIQUIDITY", "INTRADAY")
                        )
                    )
                    or (
                        hasattr(self.packet, "topic")
                        and any(
                            t in str(self.packet.topic or "").upper()
                            for t in ("VOLUME_LIQUIDITY", "INTRADAY")
                        )
                    )
                )
                if self.short_horizon and is_field_incompatible_with_short_horizon(
                    name, self.item, is_pure_liquidity_topic=self.is_pure_liq_stage1
                ):
                    continue
                # Check coverage threshold with ADR-132 canonical fundamental6 calibration
                self.f_cov = getattr(self.item, "coverage", None)
                if self.min_coverage is not None and self.f_cov is not None:
                    self.eff_cov = (
                        0.90
                        if self.name_low_s1 in CANONICAL_FUNDAMENTAL_FIELDS
                        and float(self.f_cov) >= 0.50
                        else float(self.f_cov)
                    )
                    if self.eff_cov < float(self.min_coverage):
                        continue
            self.available.add(name)

    def _build_query_tokens(self) -> None:
        """Build the intent/query token set from the packet."""
        self.effective_keywords: list[str] = list(self.target_keywords or [])
        if (
            hasattr(self.packet, "target_field_keywords")
            and self.packet.target_field_keywords
        ):
            self.effective_keywords.extend(self.packet.target_field_keywords)
        # SA2 may provide structured proxy concepts before the ResearchPacket schema grows.
        for self.attr in (
            "target_proxies",
            "proxy_concepts",
            "required_field_concepts",
        ):
            self.values = getattr(self.packet, self.attr, None)
            if self.values:
                self.effective_keywords.extend(
                    str(value) for value in self.values if value
                )

        self.effective_categories: set[str] = set()
        self.mapped_target_categories: set[str] = set()

        for self.raw_cat in self.raw_requested_categories:
            self.norm_cat = re.sub(r"[^a-z0-9]+", "_", self.raw_cat.lower()).strip("_")
            if self.norm_cat:
                self.effective_categories.add(self.norm_cat)
                self.mapped_target_categories.add(self.norm_cat)

        # Extract target data descriptions if present
        self.target_data_descs: list[str] = []
        if (
            hasattr(self.packet, "target_data_descriptions")
            and self.packet.target_data_descriptions
        ):
            self.target_data_descs.extend(
                str(d) for d in self.packet.target_data_descriptions if d
            )

        # Query self.tokens from hypothesis, mechanism, topic, conditioning, keywords, and data descriptions.
        self.conditioning_list = list(getattr(self.packet, "conditioning", ()) or [])
        self.query_parts = [
            str(getattr(self.packet, "hypothesis", "") or ""),
            str(getattr(self.packet, "mechanism", "") or ""),
            self.topic or "",
            # Raw paper formula patterns are intentionally excluded from retrieval context.
            " ".join(self.conditioning_list),
            " ".join(self.effective_keywords),
            " ".join(self.target_data_descs),
        ]
        self.query = (
            self.tokens(" ".join(self.query_parts))
            - COMMON_STOPWORDS
            - DOMAIN_SCAFFOLDING_STOPWORDS
        )

    def _build_document_index(self) -> None:
        """Index field documents and document frequencies."""
        self.documents: dict[str, set[str]] = {}
        for name, self.meta in self.metadata.items():
            self.doc_str = name
            if self.meta:
                self.desc = str(getattr(self.meta, "description", "") or "")
                self.cat = str(getattr(self.meta, "category", "") or "")
                self.data_type = str(getattr(self.meta, "data_type", "") or "")
                self.doc_str += f" {self.desc} {self.cat} {self.data_type}"
            self.documents[name] = self.tokens(self.doc_str)

        self.df: dict[str, int] = {}
        for self.doc_tokens in self.documents.values():
            for t in self.doc_tokens:
                self.df[t] = self.df.get(t, 0) + 1

    def _apply_explicit_keywords(self) -> None:
        """Select fields matching explicit target keywords first."""
        self.explicit_target_keywords = list(self.target_keywords or [])
        if (
            hasattr(self.packet, "target_field_keywords")
            and self.packet.target_field_keywords
        ):
            for kw in self.packet.target_field_keywords:
                if kw not in self.explicit_target_keywords:
                    self.explicit_target_keywords.append(kw)

        if self.explicit_target_keywords:
            for kw in self.explicit_target_keywords:
                if len(self.selected) >= self.target_count:
                    break
                self.kw_clean = str(kw).strip().lower()
                if not self.kw_clean or len(self.kw_clean) < 2:
                    continue
                self.kw_snake = re.sub(r"[^a-z0-9]+", "_", self.kw_clean).strip("_")
                self.best_kw_match: tuple[float, str] | None = None
                for f in self.available:
                    if f in self.selected or f.lower() in self.excluded_set:
                        continue
                    self.f_low = f.lower()
                    self.meta = self.metadata.get(f)
                    self.f_desc = (
                        str(getattr(self.meta, "description", "") or "").lower()
                        if self.meta
                        else ""
                    )
                    if (
                        self.kw_clean in self.f_low
                        or (self.kw_snake and self.kw_snake in self.f_low)
                        or self.kw_clean in self.f_desc
                    ):
                        self.cov = (
                            float(getattr(self.meta, "coverage", 0.0) or 0.0)
                            if self.meta
                            else 0.0
                        )
                        if (
                            self.f_low in CANONICAL_FUNDAMENTAL_FIELDS
                            and self.cov >= 0.50
                        ):
                            self.cov = max(self.cov, 0.90)
                        self.kw_score = self.cov
                        if self.f_low == self.kw_clean or (
                            self.kw_snake and self.f_low == self.kw_snake
                        ):
                            self.kw_score += 10.0
                        elif (
                            self.f_low.startswith(self.kw_clean + "_")
                            or self.f_low.endswith("_" + self.kw_clean)
                            or (
                                self.kw_snake
                                and (
                                    self.f_low.startswith(self.kw_snake + "_")
                                    or self.f_low.endswith("_" + self.kw_snake)
                                )
                            )
                        ):
                            self.kw_score += 5.0
                        elif self.kw_clean in self.f_low or (
                            self.kw_snake and self.kw_snake in self.f_low
                        ):
                            self.kw_score += 3.0
                        else:
                            self.kw_score += 1.0
                        if "guidance" in self.f_low and "guidance" not in self.kw_clean:
                            self.kw_score -= 10.0
                        if (
                            self.f_low.endswith(("_flag", "_ft"))
                            or "forecast type" in self.f_desc
                        ):
                            self.kw_score -= 20.0
                        if (
                            self.best_kw_match is None
                            or self.kw_score > self.best_kw_match[0]
                        ):
                            self.best_kw_match = (self.kw_score, f)
                if self.best_kw_match and self.best_kw_match[0] > 0.0:
                    self.try_add(self.best_kw_match[1])

    def _classify_category_mode(self) -> None:
        """Classify the request as alternative, pure price-volume or mixed."""
        self.has_explicit_fundamental = any(
            any(
                k in c.upper()
                for k in ["FUNDAMENTAL", "VALUATION", "RATIO", "QUALITY", "FINANCIAL"]
            )
            for c in self.raw_requested_categories
        )

        self.alt_keywords = [
            "NEWS",
            "SENTIMENT",
            "SOCIAL_MEDIA",
            "SHORT_INTEREST",
            "MICROSTRUCTURE",
            "ANALYST",
            "OPTION",
            "ESG",
            "MODEL",
        ]
        self.has_alternative = any(
            any(k in c.upper() for k in self.alt_keywords)
            for c in self.raw_requested_categories
        ) or any(
            any(k in c.upper() for k in self.alt_keywords)
            for c in self.mapped_target_categories
        )

        self.pv_keywords = [
            "PRICE",
            "VOLUME",
            "PV",
            "MOMENTUM",
            "REVERSAL",
            "LIQUIDITY",
            "VOLATILITY",
        ]
        self.is_pure_pv = (
            bool(self.raw_requested_categories)
            and not self.has_explicit_fundamental
            and not self.has_alternative
            and all(
                any(k in c.upper() for k in self.pv_keywords)
                for c in self.raw_requested_categories
            )
        )

        self.is_alt_category = (
            self.has_alternative
            or (bool(self.raw_requested_categories) and not self.is_pure_pv)
        ) and not self.has_explicit_fundamental

    def _apply_short_horizon_filter(self) -> None:
        """Drop fields incompatible with a short horizon."""
        self.result = [f for f in self.selected if f.lower() not in self.excluded_set]
        if self.short_horizon:
            self.is_pure_liq_final = bool(
                (
                    self.topic
                    and any(
                        t in str(self.topic).upper()
                        for t in ("VOLUME_LIQUIDITY", "INTRADAY")
                    )
                )
                or (
                    hasattr(self.packet, "topic")
                    and any(
                        t in str(self.packet.topic or "").upper()
                        for t in ("VOLUME_LIQUIDITY", "INTRADAY")
                    )
                )
            )
            self.result = [
                f
                for f in self.result
                if not is_field_incompatible_with_short_horizon(
                    f,
                    self.metadata.get(f),
                    is_pure_liquidity_topic=self.is_pure_liq_final,
                )
            ]

    def _build_selection_result(self) -> list[str]:
        """Attach compatibility telemetry and per-field scores to the result."""
        self.telemetry = compute_semantic_compatibility(
            target_keywords=list(dict.fromkeys(self.effective_keywords)),
            target_categories=list(dict.fromkeys(self.raw_requested_categories)),
            selected_field_names=self.result,
            catalog=self.catalog,
        )
        self.has_opt_risk, self.opt_risk_fields = check_options_coverage_sparsity(
            self.result, self.catalog
        )
        self.telemetry["has_options_sparsity_risk"] = self.has_opt_risk
        self.telemetry["sparse_options_fields"] = self.opt_risk_fields
        self.telemetry["options_sparsity_safeguard_required"] = self.has_opt_risk
        self.telemetry["fallback_path"] = self.fallback_path
        self.telemetry["regular_inputs_only"] = self.regular_inputs_only
        self.telemetry["event_fields_excluded"] = sorted(self.event_fields_excluded)
        self.telemetry["event_fields_excluded_count"] = len(self.event_fields_excluded)
        self.telemetry["target_count"] = self.target_count
        self.telemetry["selected_count"] = len(self.result)
        self.category_counts: dict[str, int] = {}
        for self.field in self.result:
            self.meta = self.metadata.get(self.field)
            category = str(getattr(self.meta, "category", "UNKNOWN") or "UNKNOWN")
            self.category_counts[category] = self.category_counts.get(category, 0) + 1
        self.telemetry["category_counts"] = self.category_counts

        # Emit field-level semantic evidence and conditional mandatory-driver status.
        self.selected_meta = {name: self.metadata.get(name) for name in self.result}
        self.field_scores: dict[str, dict[str, Any]] = {}
        for name in self.result:
            self.meta = self.selected_meta[name]
            self.desc = (
                str(getattr(self.meta, "description", "") or "")
                if self.meta is not None
                else ""
            )
            self.cat = (
                str(getattr(self.meta, "category", "") or "")
                if self.meta is not None
                else ""
            )
            self.matches = [
                kw
                for kw in self.effective_keywords
                if _field_matches_concept(name, self.desc, self.cat, kw)
            ]
            self.field_scores[name] = {
                "score": round(self.score_field(name), 4),
                "matched_proxy": self.matches[0] if self.matches else None,
                "reason": "proxy_match"
                if self.matches
                else (
                    "category_support"
                    if self.is_target_category(name)
                    else "ranked_catalog_candidate"
                ),
                "mandatory": bool(self.matches),
            }
        self.telemetry["field_scores"] = self.field_scores
        self.telemetry["quota_counters"] = {
            "selected": len(self.result),
            "target": self.target_count,
            "groups": sum(self.is_group(name) for name in self.result),
            "price_volume": sum(self.is_price_volume(name) for name in self.result),
            "target_category": sum(
                self.is_target_category(name) for name in self.result
            ),
        }
        self.telemetry["mandatory_status"] = {}
        self.telemetry["rejected_alternatives"] = []
        self.telemetry["catalog_supported"] = bool(
            self.telemetry.get("is_supported", False)
        )
        return SemanticFieldSelection(self.result, telemetry=self.telemetry)

    def _score_relevance(self, name: str) -> None:
        """Query overlap, name, category and keyword relevance (accumulates in ``self.score``)."""
        self.score = 0.0
        self.doc = self.documents[name]
        self.overlap = self.query & self.doc
        for t in self.overlap:
            self.idf = 1.0 + math.log(
                (len(self.documents) + 1.0) / (self.df.get(t, 0) + 1.0)
            )
            self.score += self.idf

        # Direct name token match bonus
        self.score += 3.0 * len(self.query & self.tokens(name))

        # Target categories bonus (Decision 36 Stage 2 Thematic Routing)
        self.cat_key = re.sub(r"[^a-z0-9]+", "_", self.cat.lower()).strip("_")
        if self.effective_categories:
            if self.cat_key in self.effective_categories or any(
                ec in self.cat_key for ec in self.effective_categories
            ):
                self.score += 5.0

            # Target keywords bonus with controlled concept/synonym expansion.
        if self.effective_keywords:
            self.kw_tokens: set[str] = set()
            for keyword in self.effective_keywords:
                self.kw_tokens.update(self.tokens(keyword))
            self.score += 4.0 * len(self.kw_tokens & self.tokens(name))

    def _score_field_quality(self, name: str) -> None:
        """Coverage, vendor-noise penalty and canonical-matrix bonus."""
        self.cov_val = getattr(self.meta, "coverage", None) if self.has_meta else None
        if (
            self.cov_val is not None
            and name.lower() in CANONICAL_FUNDAMENTAL_FIELDS
            and float(self.cov_val) >= 0.50
        ):
            self.cov_val = 0.90
        if self.cov_val is not None:
            self.score += 2.0 * float(self.cov_val)

        self.name_lower = name.lower()
        # Penalty (-3.0) for overly long vendor prefix, noisy footnote, or guidance fields
        self.is_footnote_or_guidance = any(
            term in self.name_lower
            for term in (
                "footnote",
                "guidance",
                "restatement",
                "preliminary",
                "unreconciled",
                "dbplan",
            )
        ) or any(
            term in self.desc.lower()
            for term in ("footnote", "guidance", "restatement", "preliminary")
        )
        self.is_long_vendor = (
            bool(
                re.search(
                    r"^(?:(?:anl|fn|nws|pv|opt|fnd|est|sent|mkt|mdl)[0-9]*_)+",
                    self.name_lower,
                )
            )
            and self.name_lower not in CANONICAL_FUNDAMENTAL_FIELDS
            and len(self.name_lower) > 20
        ) or (
            "_detail_estimates_" in self.name_lower or "_fs_detail_" in self.name_lower
        )
        if self.is_footnote_or_guidance or self.is_long_vendor:
            self.score -= 3.0

        # Matrix standard bonus (+3.0) for canonical fundamental fields and clean high-coverage matrix fields
        self.is_canonical = self.name_lower in CANONICAL_FUNDAMENTAL_FIELDS
        self.is_high_coverage_matrix = (
            self.cov_val is not None
            and float(self.cov_val) >= 0.85
            and not self.is_long_vendor
            and not self.is_footnote_or_guidance
        )
        if self.is_canonical or self.is_high_coverage_matrix:
            self.score += 3.0

    def _score_horizon_and_coverage(self, name: str) -> None:
        """Horizon/frequency alignment and the hard low-coverage exclusion."""
        if self.target_horizon_days is not None and self.has_meta:
            self.freq = str(getattr(self.meta, "update_frequency", "") or "").lower()
            self.nature = str(getattr(self.meta, "nature", "") or "").lower()
            self.is_daily = (
                "daily" in self.freq
                or "market_daily" in self.nature
                or self.cat in {"PRICE VOLUME", "MODEL"}
            )
            self.is_quarterly = (
                "quarterly" in self.freq
                or "flow_quarterly" in self.nature
                or "fundamental" in self.cat.lower()
            )

            if self.target_horizon_days <= 10:
                # Short horizon: boost daily market/model signals, penalize static quarterly fields
                if self.is_daily:
                    self.score += 3.5
                elif self.is_quarterly and not any(
                    term in self.name_lower
                    for term in ("revision", "surprise", "velocity", "drift")
                ):
                    self.score -= 2.5
            elif self.target_horizon_days >= 30:
                # Long horizon: boost structural fundamental quality anchors
                if self.is_quarterly:
                    self.score += 3.0

        # ADR-131: Hard Low-Coverage Health Exclusion
        # In WorldQuant Brain cross-sectional alphas, fields with coverage < 0.65 cause fatal NaN dropouts.
        # Penalize with -100.0 so that keyword matching cannot overcome low coverage, unless explicitly required.
        if (
            self.cov_val is not None
            and float(self.cov_val) < 0.65
            and self.name_lower not in self.req_intent_set
        ):
            self.score -= 100.0
