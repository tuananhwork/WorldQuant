"""Correlation feedback parser and local correlation proxy module."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from brain_research.application.analysis import detect_sub_universe_risk
from brain_research.config import Settings
from brain_research.domain.alpha import BrainCatalog, default_catalog
from brain_research.domain.evaluation import EvaluationPolicy, evaluate_simulation
from brain_research.domain.models import (
    CandidateStatus,
    CorrelationFeedback,
    CorrelationRecord,
    EvaluationDecision,
)
from brain_research.domain.transformations import SubUniverseStabilizer

logger = logging.getLogger(__name__)


class CorrelationFeedbackParser:
    @staticmethod
    def parse_submit_response(
        alpha_id: str,
        status_code: int,
        response_json: dict[str, Any],
        expression: str = "",
        candidate_id: str | None = None,
    ) -> CorrelationFeedback | None:
        """Parse JSON response from API /alphas/{id}/submit when encountering HTTP 403 Forbidden
        or SELF_CORRELATION check failures. Extract selfCorrelated.records and analyze
        expression syntax to detect toxic denominators (e.g., 'cap') and operators (e.g., 'multiply').
        Supports dict records as well as array-of-arrays response formats:
        e.g., [["P07K2WdL", null, "EQUITY", "USA", "TOP3000", 0.743, 1.92, ...]]
        """
        has_self_corr_failure = False
        is_checks = response_json.get("is", {}).get("checks", [])
        if not isinstance(is_checks, list):
            is_checks = []
        checks = response_json.get("checks", [])
        if not isinstance(checks, list):
            checks = []
        all_checks = is_checks + checks
        for c in all_checks:
            if isinstance(c, dict):
                c_name = c.get("name") or c.get("check")
                c_res = c.get("result") or c.get("status")
                if c_name == "SELF_CORRELATION" and c_res in ("FAIL", "FAILED"):
                    has_self_corr_failure = True
                    break

        if (
            status_code != 403
            and not has_self_corr_failure
            and "selfCorrelated" not in response_json
        ):
            return None

        correlated_records: list[CorrelationRecord] = []
        self_corr_data = (
            response_json.get("selfCorrelated")
            or response_json.get("self_correlated")
            or (response_json.get("is", {}) or {}).get("selfCorrelated")
            or (response_json.get("is", {}) or {}).get("self_correlated")
            or {}
        )

        def _parse_record(rec: Any) -> CorrelationRecord | None:
            if isinstance(rec, dict):
                target_id = (
                    rec.get("id")
                    or rec.get("target_alpha_id")
                    or rec.get("alpha_id")
                    or rec.get("alphaId")
                    or "UNKNOWN"
                )
                c_val = (
                    rec.get("correlation")
                    if "correlation" in rec
                    else rec.get("value", 0.0)
                )
                corr_val = float(c_val) if c_val is not None else 0.0
                sharpe = (
                    float(rec["sharpe"])
                    if "sharpe" in rec and rec["sharpe"] is not None
                    else None
                )
                fitness = (
                    float(rec["fitness"])
                    if "fitness" in rec and rec["fitness"] is not None
                    else None
                )
                return CorrelationRecord(
                    target_alpha_id=str(target_id),
                    correlation=corr_val,
                    sharpe=sharpe,
                    fitness=fitness,
                    candidate_id=candidate_id,
                )
            elif isinstance(rec, (list, tuple)) and len(rec) >= 6:
                target_id = str(rec[0])
                c_val = rec[5]
                corr_val = float(c_val) if c_val is not None else 0.0
                sharpe = float(rec[6]) if len(rec) > 6 and rec[6] is not None else None
                fitness = float(rec[7]) if len(rec) > 7 and rec[7] is not None else None
                return CorrelationRecord(
                    target_alpha_id=target_id,
                    correlation=corr_val,
                    sharpe=sharpe,
                    fitness=fitness,
                    candidate_id=candidate_id,
                )
            return None

        if isinstance(self_corr_data, dict):
            records = self_corr_data.get("records") or self_corr_data.get("record_list")
            if isinstance(records, list):
                for rec in records:
                    parsed = _parse_record(rec)
                    if parsed is not None:
                        correlated_records.append(parsed)
            elif isinstance(records, dict):
                for target_id, c_val in records.items():
                    correlated_records.append(
                        CorrelationRecord(
                            target_alpha_id=str(target_id),
                            correlation=float(c_val) if c_val is not None else 0.0,
                        )
                    )
            else:
                for target_id, c_val in self_corr_data.items():
                    if target_id not in ("records", "record_list") and isinstance(
                        c_val, (int, float)
                    ):
                        correlated_records.append(
                            CorrelationRecord(
                                target_alpha_id=str(target_id),
                                correlation=float(c_val),
                            )
                        )
        elif isinstance(self_corr_data, list):
            for rec in self_corr_data:
                parsed = _parse_record(rec)
                if parsed is not None:
                    correlated_records.append(parsed)

        if (
            not correlated_records
            and "records" in response_json
            and isinstance(response_json["records"], list)
        ):
            for rec in response_json["records"]:
                parsed = _parse_record(rec)
                if parsed is not None:
                    correlated_records.append(parsed)

        max_corr = max((rec.correlation for rec in correlated_records), default=0.0)
        if "max_correlation" in response_json and isinstance(
            response_json["max_correlation"], (int, float)
        ):
            max_corr = max(max_corr, float(response_json["max_correlation"]))

        toxic_denominators: list[str] = []
        toxic_operators: list[str] = []

        if expression:
            expr_lower = expression.lower()
            # Match the standalone field token only; capex and working_capital are distinct fields.
            if re.search(r"(?:/|divide\s*\()[^\n]*\bcap\b", expr_lower) and (
                re.search(r"/\s*cap\b", expr_lower)
                or re.search(r"divide\s*\([^,]+,\s*cap\s*\)", expr_lower)
            ):
                toxic_denominators.append("cap")

            if "divide(" in expr_lower:
                for marker in re.finditer(r"\bdivide\s*\(", expr_lower):
                    depth = 1
                    comma = None
                    i = marker.end()
                    while i < len(expr_lower) and depth:
                        if expr_lower[i] == "(":
                            depth += 1
                        elif expr_lower[i] == ")":
                            depth -= 1
                        elif expr_lower[i] == "," and depth == 1 and comma is None:
                            comma = i
                        i += 1
                    if comma is not None:
                        denominator = expr_lower[comma + 1 : i - 1].strip()
                        if re.search(r"\bcap\b", denominator):
                            toxic_denominators.append("cap")
                            break
                if not toxic_denominators and re.search(r"/\s*cap\b", expr_lower):
                    toxic_denominators.append("cap")

            # Multiplication is not intrinsically toxic; retain it as evidence only when
            # the server supplied a correlation failure, without labelling the operator toxic.
            if "multiply(" in expr_lower or "*" in expr_lower:
                toxic_operators.append("multiply")

        corr_ids = [r.target_alpha_id for r in correlated_records if r.target_alpha_id]
        return CorrelationFeedback(
            alpha_id=alpha_id,
            failed_check="SELF_CORRELATION",
            max_correlation=max_corr,
            correlated_records=correlated_records,
            detected_toxic_denominators=toxic_denominators,
            detected_toxic_operators=toxic_operators,
            correlated_alpha_ids=corr_ids,
            raw_json=response_json,
        )

    @staticmethod
    def suggest_adaptive_sweeps(
        settings: dict[str, Any] | None = None,
        sharpe: float | None = None,
        fitness: float | None = None,
    ) -> list[dict[str, Any]]:
        """Suggest adaptive sweeping configurations (decay: 5 -> 15 -> 35, neutralization toggles)
        when a candidate fails SELF_CORRELATION but passes IS standards (Sharpe >= 1.25, Fitness >= 1.0).
        """
        if sharpe is not None and sharpe < 1.25:
            return []
        if fitness is not None and fitness < 1.0:
            return []

        curr_decay = int((settings or {}).get("decay", 5))
        curr_neut = str((settings or {}).get("neutralization", "SUBINDUSTRY")).upper()

        next_decays = (
            [15, 35]
            if curr_decay <= 5
            else ([35] if curr_decay <= 15 else [curr_decay + 10])
        )
        next_neuts = (
            ["INDUSTRY", "MARKET"] if curr_neut == "SUBINDUSTRY" else ["SUBINDUSTRY"]
        )

        configs: list[dict[str, Any]] = []
        for decay in next_decays:
            configs.append({"decay": decay, "neutralization": curr_neut})
        for neut in next_neuts:
            configs.append({"decay": curr_decay, "neutralization": neut})
        return configs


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
        """Calculate Pearson correlation on intersecting trading dates."""
        common_dates = sorted(set(dict_a.keys()) & set(dict_b.keys()))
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

    def load_os_pnl_from_direct_api(self, direct_api_adapter: Any) -> None:
        """Load OS Alpha PnL series from direct API reconciliation data / submitted alphas."""
        if hasattr(direct_api_adapter, "get_known_submitted_alphas"):
            recs = direct_api_adapter.get_known_submitted_alphas()
            self.load_os_pnl_from_records(recs)
        elif hasattr(direct_api_adapter, "fetch_submitted_alphas"):
            recs = direct_api_adapter.fetch_submitted_alphas()
            self.load_os_pnl_from_records(recs)

    def load_os_daily_pnl_from_db(self, engine_or_session: Any) -> int:
        """Load all OS daily PnL series from known_os_daily_pnl table."""
        loaded_count = 0
        try:
            from sqlalchemy import select, text
            from sqlalchemy.orm import Session

            from brain_research.persistence.models import KnownOsDailyPnlRecord

            if isinstance(engine_or_session, Session):
                records = engine_or_session.scalars(select(KnownOsDailyPnlRecord)).all()
                for rec in records:
                    if rec.alpha_id and rec.daily_pnl_json:
                        self.register_os_daily_pnl(rec.alpha_id, rec.daily_pnl_json)
                        loaded_count += 1
            elif hasattr(engine_or_session, "connect"):
                with engine_or_session.connect() as conn:
                    result = conn.execute(
                        text("SELECT alpha_id, daily_pnl_json FROM known_os_daily_pnl")
                    )
                    for row in result:
                        aid, pnl_raw = row[0], row[1]
                        pnl_map = (
                            json.loads(pnl_raw) if isinstance(pnl_raw, str) else pnl_raw
                        )
                        if aid and isinstance(pnl_map, dict):
                            self.register_os_daily_pnl(aid, pnl_map)
                            loaded_count += 1
        except Exception as exc:
            logger.debug("load_os_daily_pnl_from_db skipped or failed: %s", exc)
        return loaded_count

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

    def verify_pnl_correlation(
        self,
        candidate_pnl: dict[str, float] | list[float],
        os_pnl_matrix: dict[str, list[float]]
        | dict[str, dict[str, float]]
        | None = None,
        max_correlation_threshold: float = 0.68,
    ) -> tuple[bool, float, str | None]:
        """Return (passed, max correlation, matching OS alpha id)."""
        if os_pnl_matrix is None:
            proxy = self
        elif all(isinstance(v, dict) for v in os_pnl_matrix.values()):
            proxy = LocalCorrelationProxy(os_alpha_daily_pnl_history=os_pnl_matrix)  # type: ignore[arg-type]
        else:
            proxy = LocalCorrelationProxy(os_alpha_pnl_history=os_pnl_matrix)  # type: ignore[arg-type]
        return proxy.check_candidate_correlation(
            candidate_pnl, threshold=max_correlation_threshold
        )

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
    ) -> tuple[bool, float, str | None]:
        """Flag any candidate with correlation > threshold against submitted alphas.
        Supports official WorldQuant BRAIN upgrade exception: If correlation >= threshold,
        allow submission if candidate_sharpe >= 1.10 * correlated_alpha_sharpe (+10% upgrade).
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


def evaluate_cross_correlation_guard(
    candidate_pnl: list[float],
    os_alpha_pnl_history: dict[str, list[float]] | list[Any] | Any = None,
    threshold: float | None = None,
    settings: Settings | None = None,
) -> tuple[bool, float, str | None]:
    """Helper / policy rule that flags any candidate with correlation > threshold against existing submitted alphas."""
    proxy = LocalCorrelationProxy()
    if isinstance(os_alpha_pnl_history, dict):
        proxy.os_pnl = os_alpha_pnl_history
    elif os_alpha_pnl_history is not None:
        proxy.load_os_pnl_from_records(os_alpha_pnl_history)

    return proxy.check_candidate_correlation(
        candidate_pnl, threshold=threshold, settings=settings
    )


class Evaluator:
    """Evaluator service for Alpha candidates, integrating Sub-Universe Stabilization Engine.

    Evaluates candidates against versioned evaluation policies. Automatically triggers
    NEEDS_STABILIZATION status and generates a Stabilization Remediation Plan when sub-universe
    Sharpe degradation (LOW_SUB_UNIVERSE_SHARPE < -0.40) or weight concentration (CONCENTRATED_WEIGHT)
    is detected.
    """

    def __init__(
        self,
        policy: EvaluationPolicy | None = None,
        catalog: BrainCatalog | None = None,
    ) -> None:
        self.policy = policy or EvaluationPolicy(
            version="default_v1", min_sharpe=1.25, min_fitness=1.0
        )
        self.catalog = catalog or default_catalog()
        self.stabilizer = SubUniverseStabilizer(catalog=self.catalog)

    def evaluate_alpha(
        self,
        sim_result: Any,
        expression: str = "",
        candidate_id: str = "candidate",
    ) -> EvaluationDecision:
        """Evaluate simulation result.

        When LOW_SUB_UNIVERSE_SHARPE or CONCENTRATED_WEIGHT risk is detected, assigns
        CandidateStatus.NEEDS_STABILIZATION and attaches stabilized remediation expression
        variants.
        """
        expr = expression
        if not expr:
            if isinstance(sim_result, dict):
                expr = sim_result.get("expression", "")
            else:
                expr = getattr(sim_result, "expression", "") or ""

        risk_summary = detect_sub_universe_risk(sim_result)

        if isinstance(sim_result, dict):
            metrics = sim_result.get("metrics", {}) or sim_result
            metric_sets = sim_result.get("metric_sets")
            metrics_source = sim_result.get("metrics_source")
            quality_grade = sim_result.get("quality_grade")
            checks = sim_result.get("checks", [])
            provenance = sim_result.get("provenance")
            fitness_mode = sim_result.get("fitness_mode")
            train_dataset_id = sim_result.get("train_dataset_id")
            test_dataset_id = sim_result.get("test_dataset_id")
            execution_mode = sim_result.get("execution_mode")
            holdout_is_derived = bool(sim_result.get("holdout_is_derived", False))
        else:
            metrics = getattr(sim_result, "metrics", {}) or {}
            metric_sets = getattr(sim_result, "metric_sets", None)
            metrics_source = getattr(sim_result, "metrics_source", None)
            quality_grade = getattr(sim_result, "quality_grade", None)
            checks = getattr(sim_result, "checks", []) or []
            provenance = getattr(sim_result, "provenance", None)
            fitness_mode = getattr(sim_result, "fitness_mode", None)
            train_dataset_id = getattr(sim_result, "train_dataset_id", None)
            test_dataset_id = getattr(sim_result, "test_dataset_id", None)
            execution_mode = getattr(sim_result, "execution_mode", None)
            holdout_is_derived = bool(getattr(sim_result, "holdout_is_derived", False))

        # Explicitly simulated fixtures may use the compatibility view for
        # exploration. Missing, unfamiliar, or external execution provenance
        # remains fail-closed and cannot reach an independent evidence gate.
        execution_mode_value = getattr(execution_mode, "value", execution_mode)
        if execution_mode_value == "SIMULATED":
            holdout_is_derived = False

        decision = evaluate_simulation(
            candidate_id=candidate_id,
            metrics=metrics,
            metric_sets=metric_sets,
            policy=self.policy,
            metrics_source=metrics_source,
            quality_grade=quality_grade,
            checks=checks,
            expression=expr,
            provenance=provenance,
            fitness_mode=fitness_mode,
            train_dataset_id=train_dataset_id,
            test_dataset_id=test_dataset_id,
            holdout_is_derived=holdout_is_derived,
        )

        if risk_summary.has_risk:
            new_reasons = list(decision.rejection_reasons)
            for r in risk_summary.risk_reasons:
                if r not in new_reasons:
                    new_reasons.append(r)

            stabilized_variants: list[str] = []
            if expr:
                stabilized_variants = self.stabilizer.generate_stabilized_variants(expr)

            combined_remediations = list(decision.remediation_variants)
            for var in stabilized_variants:
                if var not in combined_remediations:
                    combined_remediations.append(var)

            return EvaluationDecision(
                candidate_id=decision.candidate_id,
                policy_version=decision.policy_version,
                passed=False,
                status=CandidateStatus.NEEDS_STABILIZATION,
                scorecard=decision.scorecard,
                rejection_reasons=new_reasons,
                can_invert=decision.can_invert,
                inversion_hint=decision.inversion_hint,
                inverted_expression=decision.inverted_expression,
                inverted_scorecard=decision.inverted_scorecard,
                remediation_variants=combined_remediations,
                provenance=decision.provenance,
                fitness_mode=decision.fitness_mode,
                train_dataset_id=decision.train_dataset_id,
                test_dataset_id=decision.test_dataset_id,
                risk_summary=risk_summary,
            )

        return decision
