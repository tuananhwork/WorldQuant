"""Correlation proxy: LocalCorrelationProxy."""

from __future__ import annotations

import json
import logging
from typing import Any

from brain_research.config import Settings

logger = logging.getLogger(__name__)

# The platform's SELF_CORRELATION covers the four years ending at the last shared trading day
# (matched /check to within 0.0011 on three live alphas).
SELF_CORRELATION_WINDOW_YEARS = 4


def _window_start(last_date: str, years: int) -> str:
    """ISO date ``years`` before ``last_date`` (Feb 29 maps to Feb 28)."""
    year, rest = last_date[:4], last_date[4:]
    if rest.startswith("-02-29"):
        rest = "-02-28" + rest[6:]
    return f"{int(year) - years}{rest}"


class LocalCorrelationProxy:
    def __init__(
        self,
        os_alpha_pnl_history: dict[str, list[float]] | None = None,
        os_alpha_daily_pnl_history: dict[str, dict[str, float]] | None = None,
        os_alpha_sharpes: dict[str, float] | None = None,
    ) -> None:
        self.os_pnl: dict[str, list[float]] = os_alpha_pnl_history or {}
        self.os_daily_pnl: dict[str, dict[str, float]] = (
            os_alpha_daily_pnl_history or {}
        )
        self.os_sharpes: dict[str, float] = os_alpha_sharpes or {}

    def register_os_sharpe(self, alpha_id: str, sharpe: float) -> None:
        """Register or update an OS Alpha's In-Sample/Out-of-Sample Sharpe ratio."""
        if alpha_id:
            try:
                self.os_sharpes[str(alpha_id)] = float(sharpe)
            except ValueError, TypeError:
                pass

    @staticmethod
    def _pearson_correlation(x: list[float], y: list[float]) -> float:
        n = min(len(x), len(y))
        if n < 2:
            return 0.0
        x_slice = [float(v) for v in x[:n]]
        y_slice = [float(v) for v in y[:n]]
        mean_x = sum(x_slice) / n
        mean_y = sum(y_slice) / n
        var_x = sum((val - mean_x) ** 2 for val in x_slice)
        var_y = sum((val - mean_y) ** 2 for val in y_slice)
        if var_x == 0.0 or var_y == 0.0:
            return 0.0
        cov = sum((x_slice[i] - mean_x) * (y_slice[i] - mean_y) for i in range(n))
        return float(cov / ((var_x * var_y) ** 0.5))

    @staticmethod
    def _date_aligned_pearson(
        dict_a: dict[str, float], dict_b: dict[str, float]
    ) -> float:
        """Pearson correlation on the shared trading dates of the trailing platform window."""
        common_dates = sorted(set(dict_a.keys()) & set(dict_b.keys()))
        if common_dates:
            start = _window_start(common_dates[-1], SELF_CORRELATION_WINDOW_YEARS)
            common_dates = [d for d in common_dates if d > start]
        n = len(common_dates)
        if n < 2:
            return 0.0
        x = [float(dict_a[d]) for d in common_dates]
        y = [float(dict_b[d]) for d in common_dates]
        mean_x = sum(x) / n
        mean_y = sum(y) / n
        var_x = sum((val - mean_x) ** 2 for val in x)
        var_y = sum((val - mean_y) ** 2 for val in y)
        if var_x == 0.0 or var_y == 0.0:
            return 0.0
        cov = sum((x[i] - mean_x) * (y[i] - mean_y) for i in range(n))
        return float(cov / ((var_x * var_y) ** 0.5))

    def register_os_pnl(self, alpha_id: str, pnl_series: list[float]) -> None:
        """Register or update an OS Alpha PnL series."""
        if alpha_id and pnl_series:
            self.os_pnl[alpha_id] = [float(v) for v in pnl_series]

    def register_os_daily_pnl(
        self, alpha_id: str, daily_pnl_map: dict[str, float]
    ) -> None:
        """Register or update an OS Alpha daily date-mapped PnL series."""
        if alpha_id and daily_pnl_map:
            self.os_daily_pnl[alpha_id] = {
                str(k): float(v) for k, v in daily_pnl_map.items() if v is not None
            }

    def load_os_pnl_from_records(
        self, records: list[dict[str, Any]] | list[Any] | Any
    ) -> None:
        """Automatically load OS Alpha PnL series from persistence records / DB state / SubmissionRecord objects."""
        if not records:
            return
        items = records if isinstance(records, list) else [records]
        for item in items:
            if isinstance(item, dict):
                alpha_id = (
                    item.get("alpha_id")
                    or item.get("id")
                    or item.get("external_id")
                    or item.get("candidate_id", "")
                )
                daily_pnl = item.get("daily_pnl_json") or item.get("daily_pnl")
                if isinstance(daily_pnl, str):
                    try:
                        daily_pnl = json.loads(daily_pnl)
                    except Exception:
                        daily_pnl = None
                if alpha_id and isinstance(daily_pnl, dict):
                    self.register_os_daily_pnl(str(alpha_id), daily_pnl)

                pnl = (
                    item.get("pnl")
                    or item.get("pnl_series")
                    or item.get("returns_series")
                    or (item.get("metrics", {}) or {}).get("pnl")
                    or (item.get("metrics", {}) or {}).get("returns_series")
                )
                if alpha_id and pnl and isinstance(pnl, list):
                    self.register_os_pnl(str(alpha_id), pnl)
                sharpe_val = (
                    item.get("sharpe")
                    or (item.get("metrics", {}) or {}).get("sharpe")
                    or item.get("is_sharpe")
                )
                if alpha_id and sharpe_val is not None:
                    self.register_os_sharpe(str(alpha_id), sharpe_val)
            else:
                alpha_id = (
                    getattr(item, "alpha_id", None)
                    or getattr(item, "external_id", None)
                    or getattr(item, "candidate_id", None)
                )
                daily_pnl = getattr(item, "daily_pnl_json", None) or getattr(
                    item, "daily_pnl", None
                )
                if isinstance(daily_pnl, str):
                    try:
                        daily_pnl = json.loads(daily_pnl)
                    except Exception:
                        daily_pnl = None
                if alpha_id and isinstance(daily_pnl, dict):
                    self.register_os_daily_pnl(str(alpha_id), daily_pnl)

                metrics = getattr(item, "metrics", None)
                pnl = (
                    getattr(item, "pnl", None)
                    or getattr(item, "pnl_series", None)
                    or (getattr(metrics, "pnl", None) if metrics else None)
                    or (getattr(metrics, "returns_series", None) if metrics else None)
                )
                if alpha_id and pnl and isinstance(pnl, list):
                    self.register_os_pnl(str(alpha_id), pnl)

    def load_os_pnl_from_submission_store(self, submission_store: Any) -> None:
        """Load OS Alpha PnL series from submission store records."""
        if hasattr(submission_store, "list_submitted"):
            recs = submission_store.list_submitted()
            self.load_os_pnl_from_records(recs)
        elif hasattr(submission_store, "get_submitted_alphas"):
            recs = submission_store.get_submitted_alphas()
            self.load_os_pnl_from_records(recs)

    @classmethod
    def from_persistence(
        cls, records: list[dict[str, Any]] | list[Any] | Any
    ) -> LocalCorrelationProxy:
        """Factory method to instantiate proxy pre-populated with OS PnL history."""
        proxy = cls()
        proxy.load_os_pnl_from_records(records)
        return proxy

    @classmethod
    def from_submission_store(cls, submission_store: Any) -> LocalCorrelationProxy:
        """Factory method to instantiate proxy pre-populated from submission store."""
        proxy = cls()
        proxy.load_os_pnl_from_submission_store(submission_store)
        return proxy

    def compute_max_correlation(
        self, candidate_pnl: dict[str, float] | list[float]
    ) -> float:
        """Calculate maximum Pearson correlation between candidate_pnl and all OS PnL series."""
        _, max_corr, _ = self.check_candidate_correlation(candidate_pnl, threshold=1.0)
        return max_corr

    def check_candidate_correlation(
        self,
        candidate_pnl: dict[str, float] | list[float],
        threshold: float | None = None,
        settings: Settings | None = None,
        candidate_sharpe: float | None = None,
        exclude_alpha_id: str | None = None,
    ) -> tuple[bool, float, str | None]:
        """Flag any candidate with correlation > threshold against submitted alphas.
        Supports official WorldQuant BRAIN upgrade exception: If correlation >= threshold,
        allow submission if candidate_sharpe >= 1.10 * correlated_alpha_sharpe (+10% upgrade).
        ``exclude_alpha_id`` skips the candidate's own entry when it is already submitted.
        Returns tuple of (is_pass, max_correlation, correlated_alpha_id).
        """
        eff_threshold = (
            threshold
            if threshold is not None
            else (settings.evaluation_max_correlation if settings is not None else 0.68)
        )
        if not candidate_pnl or (not self.os_pnl and not self.os_daily_pnl):
            return True, 0.0, None

        max_corr = 0.0
        correlated_id: str | None = None

        if isinstance(candidate_pnl, dict):
            for os_id, os_map in self.os_daily_pnl.items():
                if os_id == exclude_alpha_id:
                    continue
                corr = self._date_aligned_pearson(candidate_pnl, os_map)
                if corr > max_corr:
                    max_corr = corr
                    correlated_id = os_id

            if not self.os_daily_pnl and self.os_pnl:
                cand_list = [candidate_pnl[d] for d in sorted(candidate_pnl.keys())]
                for os_id, os_series in self.os_pnl.items():
                    corr = self._pearson_correlation(cand_list, os_series)
                    if corr > max_corr:
                        max_corr = corr
                        correlated_id = os_id
        else:
            for os_id, os_series in self.os_pnl.items():
                corr = self._pearson_correlation(candidate_pnl, os_series)
                if corr > max_corr:
                    max_corr = corr
                    correlated_id = os_id

            for os_id, os_map in self.os_daily_pnl.items():
                os_series = [os_map[d] for d in sorted(os_map.keys())]
                corr = self._pearson_correlation(candidate_pnl, os_series)
                if corr > max_corr:
                    max_corr = corr
                    correlated_id = os_id

        is_passed = max_corr <= eff_threshold
        if not is_passed and candidate_sharpe is not None and correlated_id:
            corr_sharpe = self.os_sharpes.get(str(correlated_id))
            if corr_sharpe is not None and corr_sharpe > 0:
                if candidate_sharpe >= 1.10 * corr_sharpe:
                    is_passed = True
        return is_passed, max_corr, correlated_id

    def is_decorrelated(
        self,
        candidate_pnl: dict[str, float] | list[float],
        threshold: float | None = None,
        settings: Settings | None = None,
    ) -> bool:
        eff_threshold = (
            threshold
            if threshold is not None
            else (settings.evaluation_max_correlation if settings is not None else 0.68)
        )
        return self.compute_max_correlation(candidate_pnl) <= eff_threshold
