"""Context compiler category quotas: _SemanticFieldRetrievalCategoryQuotas."""

from __future__ import annotations

import logging
import re

from brain_research.application.context_compiler_base import _SemanticFieldRetrievalBase
from brain_research.application.context_compiler_support import (
    _field_matches_concept,
    _metric_stem,
)
from brain_research.domain.fundamental_fields import CANONICAL_FUNDAMENTAL_FIELDS
from brain_research.domain.transformations import (
    parse_fast_expr as parse_fast_expr,
)

logger = logging.getLogger(__name__)


class _SemanticFieldRetrievalCategoryQuotas(_SemanticFieldRetrievalBase):
    def is_group(self, name: str) -> bool:
        self.meta = self.metadata.get(name)
        if not self.meta:
            return name.lower() in {
                "subindustry",
                "industry",
                "sector",
                "country",
                "exchange",
            }
        self.cat = str(getattr(self.meta, "category", "") or "").upper()
        self.field_type = str(getattr(self.meta, "data_type", "") or "").upper()
        self.role = str(getattr(self.meta, "field_role", "") or "").upper()
        return (
            bool(getattr(self.meta, "self.is_group", False))
            or self.cat in {"CLASSIFICATION", "GROUP"}
            or self.field_type == "GROUP"
            or self.role in {"GROUP", "CLASSIFICATION"}
            or name.lower()
            in {"subindustry", "industry", "sector", "country", "exchange"}
        )

    def is_price(self, name: str) -> bool:
        if self.is_group(name):
            return False
        self.name_low = name.lower()
        # Explicit non-price vendor prefixes and analyst/fundamental metric stems
        if self.name_low.startswith(
            ("anl4_", "anl_", "fn_", "fnd_", "nws_", "snt_", "opt_", "esg_")
        ):
            return False
        if any(
            bad in self.name_low
            for bad in [
                "target_price",
                "estimate",
                "guidance",
                "ebitda",
                "assets",
                "equity",
                "debt",
                "cashflow",
                "income",
                "sales",
                "eps",
            ]
        ):
            return False
        self.meta = self.metadata.get(name)
        self.cat = (
            str(getattr(self.meta, "category", "") or "").upper() if self.meta else ""
        )
        if self.cat and not (
            self.cat in {"PRICE_VOLUME", "PV"}
            or any(k in self.cat for k in ["PRICE", "VOLUME"])
        ):
            return False

        # Core Price/Volume canonical fields
        self.core_pv = {
            "close",
            "open",
            "high",
            "low",
            "volume",
            "returns",
            "return",
            "vwap",
            "adv20",
            "adv60",
            "turnover",
            "cap",
            "sharesout",
            "split",
            "dividend",
            "price",
        }
        if self.name_low in self.core_pv:
            return True

        self.toks = set(re.findall(r"[a-z0-9]+", self.name_low))
        # Exclude accounting return ratios (e.g. return_assets, return_equity, return_capital)
        if "return" in self.toks or "returns" in self.toks:
            if self.toks & {
                "assets",
                "equity",
                "capital",
                "invested",
                "roe",
                "roa",
                "roic",
            }:
                return False
        # Exclude analyst / forecast high-low metrics
        if self.toks & {"high", "low"} and self.toks & {
            "mean",
            "median",
            "std",
            "estimate",
            "analyst",
            "forecast",
            "consensus",
        }:
            return False

        return bool(
            self.toks
            & {
                "close",
                "open",
                "high",
                "low",
                "returns",
                "return",
                "vwap",
                "price",
                "volume",
                "adv20",
                "adv60",
                "turnover",
            }
        )

    def is_price_volume(self, name: str) -> bool:
        if self.is_group(name):
            return False
        self.name_low = name.lower()
        if self.name_low.startswith(
            ("anl4_", "anl_", "fn_", "fnd_", "nws_", "snt_", "opt_", "esg_")
        ):
            return False
        if any(
            bad in self.name_low
            for bad in [
                "target_price",
                "estimate",
                "guidance",
                "ebitda",
                "assets",
                "equity",
                "debt",
                "cashflow",
                "income",
                "sales",
                "eps",
            ]
        ):
            return False
        self.meta = self.metadata.get(name)
        self.cat = (
            str(getattr(self.meta, "category", "") or "").upper() if self.meta else ""
        )
        if self.cat and not (
            self.cat in {"PRICE_VOLUME", "PV"}
            or any(k in self.cat for k in ["PRICE", "VOLUME"])
        ):
            return False
        return (
            self.cat in {"PRICE_VOLUME", "PV"}
            or any(k in self.cat for k in ["PRICE", "VOLUME"])
            or self.is_price(name)
            or self.name_low
            in {
                "volume",
                "adv20",
                "adv60",
                "turnover",
                "sharesout",
                "split",
                "dividend",
            }
            or any(k in self.name_low for k in ["volume", "adv", "turnover"])
        )

    def is_fundamental(self, name: str) -> bool:
        if self.is_group(name) or self.is_price_volume(name):
            return False
        self.meta = self.metadata.get(name)
        self.cat = (
            str(getattr(self.meta, "category", "") or "").upper() if self.meta else ""
        )
        self.name_low = name.lower()
        self.fund_keywords = {
            "pe",
            "pb",
            "ps",
            "ev_ebitda",
            "book_value",
            "bookvalue",
            "roe",
            "roic",
            "roa",
            "gross_margin",
            "net_margin",
            "operating_margin",
            "sales",
            "net_income",
            "ebitda",
            "ebit",
            "assets",
            "liabilities",
            "equity",
            "fcf",
            "free_cash_flow",
            "debt",
            "debt_equity",
            "current_ratio",
            "cashflow_op",
            "working_capital",
            "capex",
            "inventory",
            "retained_earnings",
            "gross_profit",
            "operating_income",
            "cash",
            "fnd_pe",
            "fnd_pb",
            "fnd_roe",
            "fnd_roa",
            "fnd_debt_to_equity",
            "fnd_current_ratio",
        }
        return (
            any(
                k in self.cat
                for k in [
                    "FUNDAMENTAL",
                    "RATIO",
                    "FINANCIAL",
                    "BALANCE",
                    "INCOME",
                    "CASHFLOW",
                ]
            )
            or self.name_low in self.fund_keywords
            or self.name_low.startswith(("fnd_", "fn_", "fund_"))
            or any(
                k in self.name_low
                for k in ["earnings", "margin", "profit", "cashflow", "debt_to_equity"]
            )
        )

    def is_target_category(self, name: str) -> bool:
        if not self.effective_categories:
            return False
        self.meta = self.metadata.get(name)
        self.cat = (
            str(getattr(self.meta, "category", "") or "").upper() if self.meta else ""
        )
        self.cat_key = re.sub(r"[^a-z0-9]+", "_", self.cat.lower()).strip("_")
        return self.cat_key in self.effective_categories or any(
            ec in self.cat_key or self.cat_key in ec for ec in self.effective_categories
        )

    def is_target_alt(self, name: str) -> bool:
        if (
            self.is_group(name)
            or self.is_price_volume(name)
            or self.is_fundamental(name)
        ):
            return False
        self.meta = self.metadata.get(name)
        self.cat = (
            str(getattr(self.meta, "category", "") or "").upper() if self.meta else ""
        )
        self.cat_key = re.sub(r"[^a-z0-9]+", "_", self.cat.lower()).strip("_")
        self.alt_cats = {
            c
            for c in self.effective_categories
            if not any(
                k in c
                for k in [
                    "price",
                    "volume",
                    "pv",
                    "fundamental",
                    "ratio",
                    "valuation",
                    "group",
                    "classification",
                ]
            )
        }
        if self.cat_key in self.alt_cats or any(
            ac in self.cat_key or self.cat_key in ac for ac in self.alt_cats
        ):
            return True
        if self.effective_keywords:
            self.desc = (
                str(getattr(self.meta, "description", "") or "").lower()
                if self.meta
                else ""
            )
            if any(
                _field_matches_concept(name, self.desc, self.cat, keyword)
                for keyword in self.effective_keywords
                if keyword
            ):
                return True
        return False

    def _simple_stem(self, f: str) -> str:
        s = f.lower()
        for p in ["fnd_", "fn_", "anl_", "nws_", "pv_", "opt_", "snt_", "ts_"]:
            if s.startswith(p):
                s = s[len(p) :]
        return s.split("_")[0]

    def try_add(self, f: str) -> bool:
        if f in self.selected:
            return False
        if f.lower() in self.excluded_set:
            return False
        # ADR-131 / ADR-132: Hard Low-Coverage Filter (< 0.65) with Canonical Fundamental6 Calibration and Footnote Exclusion
        self.meta_f = self.metadata.get(f)
        self.f_low_try = f.lower()
        if self.meta_f is not None:
            self.f_ds_try = str(getattr(self.meta_f, "dataset_id", "") or "").lower()
            self.f_sub_try = str(getattr(self.meta_f, "subcategory", "") or "").lower()
            if (
                self.f_ds_try == "fundamental2"
                or "footnote" in self.f_sub_try
                or self.f_low_try.startswith("fn_")
                or "deferred_tax" in self.f_low_try
            ) and self.f_low_try not in self.req_intent_set:
                return False
        self.cov_f = getattr(self.meta_f, "coverage", None) if self.meta_f else None
        if (
            self.cov_f is not None
            and self.f_low_try in CANONICAL_FUNDAMENTAL_FIELDS
            and float(self.cov_f) >= 0.50
        ):
            self.cov_f = 0.90
        if (
            self.cov_f is not None
            and float(self.cov_f) < 0.65
            and self.f_low_try not in self.req_intent_set
        ):
            return False
        self.s_stem = self._simple_stem(f)
        if self.simple_stem_counts.get(self.s_stem, 0) >= 3:
            return False
        self.stem = _metric_stem(f)
        self.is_f_canonical = f.lower() in CANONICAL_FUNDAMENTAL_FIELDS
        if self.stem in self.seen_stems:
            # If incoming field is canonical and the existing field occupying this stem is non-canonical, swap it in!
            if self.is_f_canonical:
                self.prev_field = self.stem_to_field.get(self.stem)
                if (
                    self.prev_field
                    and self.prev_field.lower() not in CANONICAL_FUNDAMENTAL_FIELDS
                ):
                    self.idx = self.selected.index(self.prev_field)
                    self.selected[self.idx] = f
                    self.stem_to_field[self.stem] = f
                    return True
            return False
        self.selected.append(f)
        self.seen_stems.add(self.stem)
        self.stem_to_field[self.stem] = f
        self.simple_stem_counts[self.s_stem] = (
            self.simple_stem_counts.get(self.s_stem, 0) + 1
        )
        return True

    def _apply_category_quotas(self) -> None:
        """Fill the selection under the category-specific quotas."""
        if self.is_alt_category:
            # Alternative / Short Interest / Sentiment / Analyst (no Fundamental specified):
            # Target Alternative >= 50%, Price/Volume >= 20%, Group >= 15% (capped at 2), Fundamental Anchor >= 15% (min 2)
            self._quota_alternative_data()

        elif self.is_pure_pv:
            # Purely Price/Volume (Remediation 3):
            # Price/Volume >= 60%, Group >= 20% (capped at 2), Fundamental Anchor >= 15% (min 2), Alternative/Other <= 15%
            self._quota_pure_price_volume()

        elif self.has_explicit_fundamental:
            # Fundamental dominated or explicitly Fundamental:
            # Fundamental ~40%, Target ~25%, Price/Volume ~20%, Group ~15% (capped at 2)
            self._quota_explicit_fundamental()

        else:
            # Dynamic Multi-Category Quotas when target_categories is not specified:
            # Allocate quota across available catalog categories (Analyst, News, Options, Model, etc.)
            # so that non-price/non-basic fields get ample representation (at least 50% alternative fields).
            self._quota_mixed_default()

    def _quota_alternative_data(self) -> None:
        """Quota fill for alternative-data requests."""
        self.q_target_alt = max(1, round(0.50 * self.target_count))
        self.q_pv = max(1, round(0.20 * self.target_count))
        self.q_group = min(2, max(1, round(0.15 * self.target_count)))
        self.q_fund = max(2, round(0.15 * self.target_count))

        # 3a. Target Alternative Quota (>=50%)
        for f in self.all_target_alt_fields:
            if (
                sum(1 for s in self.selected if self.is_target_alt(s))
                >= self.q_target_alt
                or len(self.selected) >= self.target_count
            ):
                break
            self.try_add(f)

        # 3b. Price/Volume Quota (>=20%)
        for f in self.all_pv_fields:
            if (
                sum(1 for s in self.selected if self.is_price_volume(s)) >= self.q_pv
                or len(self.selected) >= self.target_count
            ):
                break
            self.try_add(f)

        # 3c. Group Quota (>=15%, capped at 2)
        for f in self.all_group_fields:
            if (
                sum(1 for s in self.selected if self.is_group(s)) >= self.q_group
                or len(self.selected) >= self.target_count
            ):
                break
            self.try_add(f)

        # 3d. Fundamental Anchor Quota (>=15%, min 2 slots for canonical fundamental fields)
        self.canonical_fund_fields = [
            f for f in self.all_fund_fields if f.lower() in CANONICAL_FUNDAMENTAL_FIELDS
        ]
        for f in self.canonical_fund_fields:
            if (
                sum(1 for s in self.selected if self.is_fundamental(s)) >= self.q_fund
                or len(self.selected) >= self.target_count
            ):
                break
            self.try_add(f)

    def _quota_pure_price_volume(self) -> None:
        """Quota fill for pure price-volume requests."""
        self.q_pv = max(1, round(0.60 * self.target_count))
        self.q_group = min(2, max(1, round(0.20 * self.target_count)))
        self.q_fund = max(2, round(0.15 * self.target_count))
        self.q_alt = max(0, round(0.10 * self.target_count))

        # 3a. Price/Volume Quota (>=60%)
        for f in self.all_pv_fields:
            if (
                sum(1 for s in self.selected if self.is_price_volume(s)) >= self.q_pv
                or len(self.selected) >= self.target_count
            ):
                break
            self.try_add(f)

        # 3b. Group Quota (>=20%, capped at 2)
        for f in self.all_group_fields:
            if (
                sum(1 for s in self.selected if self.is_group(s)) >= self.q_group
                or len(self.selected) >= self.target_count
            ):
                break
            self.try_add(f)

        # 3c. Fundamental Anchor Quota (>=15%, min 2 slots for canonical fundamental fields)
        self.canonical_fund_fields = [
            f for f in self.all_fund_fields if f.lower() in CANONICAL_FUNDAMENTAL_FIELDS
        ]
        for f in self.canonical_fund_fields:
            if (
                sum(1 for s in self.selected if self.is_fundamental(s)) >= self.q_fund
                or len(self.selected) >= self.target_count
            ):
                break
            self.try_add(f)

        # 3d. Alternative / Other Quota
        for f in self.valid_candidates:
            if (
                not self.is_price_volume(f)
                and not self.is_group(f)
                and not self.is_fundamental(f)
            ):
                if (
                    sum(
                        1
                        for s in self.selected
                        if not self.is_price_volume(s) and not self.is_group(s)
                    )
                    >= self.q_alt
                    or len(self.selected) >= self.target_count
                ):
                    break
                self.try_add(f)

    def _quota_explicit_fundamental(self) -> None:
        """Quota fill for requests with explicit fundamental targets."""
        self.q_fund = max(1, round(0.40 * self.target_count))
        self.q_target = max(1, round(0.25 * self.target_count))
        self.q_pv = max(1, round(0.20 * self.target_count))
        self.q_group = min(2, max(1, round(0.15 * self.target_count)))

        # 3a. Target Category Quota (~25%)
        for f in self.all_target_fields:
            if (
                sum(1 for s in self.selected if self.is_target_category(s))
                >= self.q_target
                or len(self.selected) >= self.target_count
            ):
                break
            self.try_add(f)

        # 3b. Fundamental Control Quota (~40%)
        for f in self.all_fund_fields:
            if (
                sum(1 for s in self.selected if self.is_fundamental(s)) >= self.q_fund
                or len(self.selected) >= self.target_count
            ):
                break
            self.try_add(f)

        # 3c. Price/Volume Quota (~20%)
        for f in self.all_pv_fields:
            if (
                sum(1 for s in self.selected if self.is_price_volume(s)) >= self.q_pv
                or len(self.selected) >= self.target_count
            ):
                break
            self.try_add(f)

        # 3d. Group Quota (~15%, capped at 2)
        for f in self.all_group_fields:
            if (
                sum(1 for s in self.selected if self.is_group(s)) >= self.q_group
                or len(self.selected) >= self.target_count
            ):
                break
            self.try_add(f)

    def _quota_mixed_default(self) -> None:
        """Quota fill for mixed requests with alternative categories."""
        self.min_alt_target = max(1, round(0.50 * self.target_count))
        self.max_pv_target = max(1, round(0.20 * self.target_count))
        self.max_fund_target = max(1, round(0.25 * self.target_count))

        # 3a. Alternative Field Quota (>=50%): Analyst, News, Option, ESG, Microstructure, Model, Social Media, Macro
        self.alt_fields_by_cat: dict[str, list[str]] = {}
        for f in self.valid_candidates:
            if not self.is_price_volume(f) and not self.is_group(f):
                self.meta = self.metadata.get(f)
                self.cat_name = str(getattr(self.meta, "category", "") or "").upper()
                self.c_key = re.sub(r"[^A-Z0-9]+", "_", self.cat_name).strip("_")
                self.is_basic_fund = f.lower() in {
                    "sales",
                    "equity",
                    "assets",
                    "liabilities",
                    "capex",
                    "inventory",
                    "cashflow_op",
                    "net_income",
                    "ebitda",
                    "pe",
                    "pb",
                    "ps",
                    "roe",
                    "roa",
                } or self.c_key in {"FUNDAMENTAL_BASIC"}
                if not self.is_basic_fund:
                    self.alt_fields_by_cat.setdefault(
                        self.c_key or "ALTERNATIVE", []
                    ).append(f)

        # Round-robin add alternative candidates across distinct alternative categories
        if self.alt_fields_by_cat:
            self.cat_keys = sorted(self.alt_fields_by_cat.keys())
            self.max_rounds = max(
                len(flist) for flist in self.alt_fields_by_cat.values()
            )
            self.alt_added = 0
            for self.round_idx in range(self.max_rounds):
                for self.ck in self.cat_keys:
                    flist = self.alt_fields_by_cat[self.ck]
                    if self.round_idx < len(flist):
                        if self.try_add(flist[self.round_idx]):
                            self.alt_added += 1
                        if (
                            self.alt_added >= self.min_alt_target
                            or len(self.selected) >= self.target_count
                        ):
                            break
                if (
                    self.alt_added >= self.min_alt_target
                    or len(self.selected) >= self.target_count
                ):
                    break

        # 3b. Fundamental Control Quota (up to ~25%)
        for f in self.all_fund_fields:
            if (
                sum(1 for s in self.selected if self.is_fundamental(s))
                >= self.max_fund_target
                or len(self.selected) >= self.target_count
            ):
                break
            self.try_add(f)

        # 3c. Price/Volume Quota (up to ~20%)
        for f in self.all_pv_fields:
            if (
                sum(1 for s in self.selected if self.is_price_volume(s))
                >= self.max_pv_target
                or len(self.selected) >= self.target_count
            ):
                break
            self.try_add(f)
