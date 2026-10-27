from __future__ import annotations

import math
import random
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from brain_research.domain.correlation_proxy import LocalCorrelationProxy
from brain_research.persistence.models import Base, KnownOsDailyPnlRecord
from brain_research.persistence.os_pnl import load_os_daily_pnl_from_db


def test_date_aligned_pearson_correlation_identical() -> None:
    proxy = LocalCorrelationProxy()
    pnl_a = {"2020-01-02": 100.0, "2020-01-03": 200.0, "2020-01-04": 300.0}
    pnl_b = {"2020-01-02": 100.0, "2020-01-03": 200.0, "2020-01-04": 300.0}

    corr = proxy._date_aligned_pearson(pnl_a, pnl_b)
    assert pytest.approx(corr, abs=1e-5) == 1.0


def test_date_aligned_pearson_correlation_offset_dates() -> None:
    proxy = LocalCorrelationProxy()
    pnl_a = {
        "2020-01-01": 50.0,
        "2020-01-02": 100.0,
        "2020-01-03": 200.0,
        "2020-01-04": 300.0,
    }
    pnl_b = {
        "2020-01-02": 10.0,
        "2020-01-03": 20.0,
        "2020-01-04": 30.0,
        "2020-01-05": 40.0,
    }

    corr = proxy._date_aligned_pearson(pnl_a, pnl_b)
    assert pytest.approx(corr, abs=1e-5) == 1.0


def test_date_aligned_pearson_insufficient_overlap() -> None:
    proxy = LocalCorrelationProxy()
    pnl_a = {"2020-01-01": 100.0}
    pnl_b = {"2020-01-01": 100.0}

    corr = proxy._date_aligned_pearson(pnl_a, pnl_b)
    assert corr == 0.0


def test_date_aligned_pearson_zero_variance() -> None:
    proxy = LocalCorrelationProxy()
    pnl_a = {"2020-01-01": 100.0, "2020-01-02": 100.0, "2020-01-03": 100.0}
    pnl_b = {"2020-01-01": 10.0, "2020-01-02": 20.0, "2020-01-03": 30.0}

    corr = proxy._date_aligned_pearson(pnl_a, pnl_b)
    assert corr == 0.0


def test_proxy_load_and_check_candidate_correlation_dict() -> None:
    proxy = LocalCorrelationProxy()
    proxy.register_os_daily_pnl(
        "OS_ALPHA_1",
        {
            "2020-01-02": 10.0,
            "2020-01-03": 20.0,
            "2020-01-04": 30.0,
            "2020-01-05": 40.0,
        },
    )
    proxy.register_os_daily_pnl(
        "OS_ALPHA_2",
        {
            "2020-01-02": 40.0,
            "2020-01-03": 30.0,
            "2020-01-04": 20.0,
            "2020-01-05": 10.0,
        },
    )

    cand_pnl = {
        "2020-01-02": 100.0,
        "2020-01-03": 200.0,
        "2020-01-04": 300.0,
        "2020-01-05": 400.0,
    }

    is_passed, max_corr, corr_id = proxy.check_candidate_correlation(
        cand_pnl, threshold=0.70
    )
    assert is_passed is False
    assert pytest.approx(max_corr, abs=1e-5) == 1.0
    assert corr_id == "OS_ALPHA_1"


def test_proxy_load_from_database() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        rec = KnownOsDailyPnlRecord(
            alpha_id="ALPHA_DB_1",
            name="Test DB Alpha",
            expression="rank(close)",
            date_submitted=datetime.now(timezone.utc),
            sharpe=1.5,
            fitness=1.2,
            daily_pnl_json={
                "2020-01-02": 10.0,
                "2020-01-03": 20.0,
                "2020-01-04": 30.0,
            },
            trading_days_count=3,
            updated_at=datetime.now(timezone.utc),
        )
        session.add(rec)
        session.commit()

    proxy = LocalCorrelationProxy()
    loaded_count = load_os_daily_pnl_from_db(proxy, engine)
    assert loaded_count == 1
    assert "ALPHA_DB_1" in proxy.os_daily_pnl

    cand_pnl = {"2020-01-02": 100.0, "2020-01-03": 200.0, "2020-01-04": 300.0}
    is_passed, max_corr, corr_id = proxy.check_candidate_correlation(
        cand_pnl, threshold=0.70
    )
    assert is_passed is False
    assert corr_id == "ALPHA_DB_1"


def test_ten_controlled_correlation_cases_accuracy() -> None:
    """Verify accuracy across 10 benchmark correlation test cases with error < 1% (diff < 0.01)."""
    random.seed(42)
    base_dates = [f"2020-01-{i:02d}" for i in range(1, 31)]
    target_correlations = [
        0.95,
        0.88,
        0.82,
        0.76,
        0.70,
        0.65,
        0.50,
        0.30,
        0.10,
        -0.40,
    ]

    proxy = LocalCorrelationProxy()

    for idx, target_r in enumerate(target_correlations, 1):
        z1 = [random.gauss(0, 1) for _ in range(len(base_dates))]
        z2 = [random.gauss(0, 1) for _ in range(len(base_dates))]

        mz1 = sum(z1) / len(z1)
        mz2 = sum(z2) / len(z2)
        cov = sum((z1[i] - mz1) * (z2[i] - mz2) for i in range(len(z1)))
        var1 = sum((v - mz1) ** 2 for v in z1)
        z2_orth = [z2[i] - (cov / var1) * (z1[i] - mz1) for i in range(len(z1))]

        sd1 = math.sqrt(var1)
        sd2 = math.sqrt(sum((v - sum(z2_orth) / len(z2_orth)) ** 2 for v in z2_orth))
        u1 = [(v - mz1) / sd1 for v in z1]
        u2 = [(v - sum(z2_orth) / len(z2_orth)) / sd2 for v in z2_orth]

        y = [
            target_r * u1[i] + math.sqrt(max(0.0, 1.0 - target_r**2)) * u2[i]
            for i in range(len(u1))
        ]

        dict_a = {base_dates[i]: float(u1[i] * 1000.0) for i in range(len(base_dates))}
        dict_b = {base_dates[i]: float(y[i] * 500.0) for i in range(len(base_dates))}

        calculated_r = proxy._date_aligned_pearson(dict_a, dict_b)
        assert abs(calculated_r - target_r) < 0.01, (
            f"Case {idx}: calculated {calculated_r} vs target {target_r}"
        )


def test_candidate_correlated_with_existing_signals_is_rejected() -> None:
    """Reject a synthetic candidate sharing a signal with existing alpha series."""
    proxy = LocalCorrelationProxy()

    # Use a local generator so the fixture does not alter other tests' randomness.
    rng = random.Random(123)
    trading_dates = [f"2019-01-{i:02d}" for i in range(2, 25)]

    base_signal = [rng.gauss(100, 50) for _ in trading_dates]

    # OS 1: High correlation with base (> 0.85)
    proxy.register_os_daily_pnl(
        "alpha-high-correlation",
        {
            d: base_signal[i] * 0.9 + rng.gauss(5, 10)
            for i, d in enumerate(trading_dates)
        },
    )
    # OS 2: High correlation with base (> 0.80)
    proxy.register_os_daily_pnl(
        "alpha-second-high-correlation",
        {
            d: base_signal[i] * 0.82 + rng.gauss(8, 15)
            for i, d in enumerate(trading_dates)
        },
    )
    # OS 3: Moderate-high correlation with base (~ 0.75)
    proxy.register_os_daily_pnl(
        "alpha-moderate-correlation",
        {
            d: base_signal[i] * 0.75 + rng.gauss(10, 20)
            for i, d in enumerate(trading_dates)
        },
    )
    # OS 4: Low correlation (< 0.30)
    proxy.register_os_daily_pnl(
        "alpha-independent", {d: rng.gauss(50, 40) for d in trading_dates}
    )

    # Candidate identical to base signal
    candidate_pnl = {d: base_signal[i] for i, d in enumerate(trading_dates)}

    is_passed, max_corr, corr_id = proxy.check_candidate_correlation(
        candidate_pnl, threshold=0.70
    )

    # Must be rejected because max_corr > 0.70
    assert is_passed is False
    assert max_corr > 0.80
    assert corr_id in {"alpha-high-correlation", "alpha-second-high-correlation"}
