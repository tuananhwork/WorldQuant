#!/usr/bin/env python3
"""CLI script to analyze evaluation failure modes, rejection reasons, and metric statistics."""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

# Ensure src is on Python path
repo_root = Path(__file__).resolve().parent.parent
if str(repo_root / "src") not in sys.path:
    sys.path.insert(0, str(repo_root / "src"))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from brain_research.config import load_settings  # noqa: E402
from brain_research.persistence.models import (  # noqa: E402
    CandidateRecord,
    EvaluationRecord,
    SimulationRecord,
)
from brain_research.persistence.runtime import create_runtime_engine  # noqa: E402


def calculate_metric_stats(values: list[float]) -> dict[str, Any]:
    """Calculate summary statistics (count, mean, std, min, max, median) for a list of floats."""
    if not values:
        return {
            "count": 0,
            "mean": None,
            "std": None,
            "min": None,
            "max": None,
            "median": None,
        }

    n = len(values)
    mean_val = sum(values) / n
    sorted_vals = sorted(values)
    min_val = sorted_vals[0]
    max_val = sorted_vals[-1]

    if n % 2 == 1:
        median_val = sorted_vals[n // 2]
    else:
        median_val = (sorted_vals[n // 2 - 1] + sorted_vals[n // 2]) / 2.0

    if n > 1:
        variance = sum((x - mean_val) ** 2 for x in values) / (n - 1)
        std_val = math.sqrt(variance)
    else:
        std_val = 0.0

    return {
        "count": n,
        "mean": round(mean_val, 4),
        "std": round(std_val, 4),
        "min": round(min_val, 4),
        "max": round(max_val, 4),
        "median": round(median_val, 4),
    }


def analyze_alpha_diagnostics(
    *,
    run_id: str | None = None,
    recent_days: float | None = None,
    top_reasons_count: int = 10,
) -> dict[str, Any]:
    """Analyze evaluation failure modes and quantitative metric statistics across DB records.

    Args:
        run_id: Optional research run ID filter.
        recent_days: Optional window in days from now.
        top_reasons_count: Number of top rejection reasons to summarize.

    Returns:
        Structured diagnostic dictionary.
    """
    settings = load_settings()
    engine = create_runtime_engine(settings)

    with Session(engine) as session:
        stmt = select(EvaluationRecord, CandidateRecord, SimulationRecord).join(
            CandidateRecord,
            EvaluationRecord.candidate_id == CandidateRecord.candidate_id,
        ).outerjoin(
            SimulationRecord,
            CandidateRecord.candidate_id == SimulationRecord.candidate_id,
        )

        if run_id:
            stmt = stmt.where(CandidateRecord.run_id == run_id.strip())

        if recent_days is not None and recent_days > 0:
            cutoff = datetime.now(timezone.utc) - timedelta(days=recent_days)
            stmt = stmt.where(EvaluationRecord.created_at >= cutoff)

        stmt = stmt.order_by(EvaluationRecord.created_at.desc())

        rows = session.execute(stmt).all()

        total_evaluations = len(rows)
        passed_count = 0
        rejected_count = 0
        rejection_counter: Counter[str] = Counter()

        metrics_collector: dict[str, list[float]] = {
            "sharpe": [],
            "fitness": [],
            "turnover": [],
            "returns": [],
            "drawdown": [],
            "margin": [],
        }

        for ev, cand, sim in rows:
            if ev.passed:
                passed_count += 1
            else:
                rejected_count += 1

            for reason in ev.rejection_reasons or []:
                rejection_counter[reason] += 1

            # Extract metrics from evaluation scorecard or simulation metrics
            scorecard = ev.scorecard or {}
            sim_metrics = sim.metrics if sim else {}

            for m_key in metrics_collector.keys():
                val = scorecard.get(m_key)
                if val is None and sim_metrics:
                    val = sim_metrics.get(m_key)

                if isinstance(val, (int, float)) and not math.isnan(val):
                    metrics_collector[m_key].append(float(val))

        pass_rate = round((passed_count / total_evaluations * 100.0), 2) if total_evaluations > 0 else 0.0

        top_reasons: list[dict[str, Any]] = []
        for reason, count in rejection_counter.most_common(top_reasons_count):
            pct = round((count / rejected_count * 100.0), 2) if rejected_count > 0 else 0.0
            top_reasons.append({
                "reason": reason,
                "count": count,
                "percentage": pct,
            })

        metric_stats: dict[str, Any] = {
            m_key: calculate_metric_stats(vals)
            for m_key, vals in metrics_collector.items()
        }

        return {
            "filter": {
                "run_id": run_id,
                "recent_days": recent_days,
            },
            "summary": {
                "total_evaluations": total_evaluations,
                "passed_count": passed_count,
                "rejected_count": rejected_count,
                "pass_rate_pct": pass_rate,
            },
            "top_rejection_reasons": top_reasons,
            "metric_stats": metric_stats,
        }


def print_alpha_diagnostics(data: dict[str, Any]) -> None:
    """Print human-readable diagnostic analysis."""
    summary = data.get("summary", {})
    filt = data.get("filter", {})
    top_reasons = data.get("top_rejection_reasons", [])
    metric_stats = data.get("metric_stats", {})

    print("=" * 80)
    print("ALPHA EVALUATION DIAGNOSTICS & METRIC STATS ANALYZER")
    if filt.get("run_id"):
        print(f"Filter Run ID:   {filt['run_id']}")
    if filt.get("recent_days"):
        print(f"Time Window:     Last {filt['recent_days']} days")
    print("=" * 80)

    total = summary.get("total_evaluations", 0)
    passed = summary.get("passed_count", 0)
    rejected = summary.get("rejected_count", 0)
    pass_rate = summary.get("pass_rate_pct", 0.0)

    print(f"Total Evaluated: {total} | Passed: {passed} | Rejected: {rejected} | Pass Rate: {pass_rate}%")
    print("-" * 80)

    print("TOP REJECTION REASONS & FAILURE MODES:")
    if not top_reasons:
        print("  No rejection reasons recorded.")
    else:
        for i, item in enumerate(top_reasons, 1):
            print(f"  {i:2d}. [{item['count']:3d} x | {item['percentage']:5.1f}%] {item['reason']}")
    print("-" * 80)

    print("QUANTITATIVE METRIC DISTRIBUTION STATS:")
    header = f"  {'Metric':<10} | {'Count':<6} | {'Mean':<8} | {'Std':<8} | {'Min':<8} | {'Median':<8} | {'Max':<8}"
    print(header)
    print("  " + "-" * (len(header) - 2))

    for m_key in ["sharpe", "fitness", "turnover", "returns", "drawdown", "margin"]:
        st = metric_stats.get(m_key, {})
        cnt = st.get("count", 0)
        if cnt == 0:
            print(f"  {m_key:<10} | {0:<6} | {'N/A':<8} | {'N/A':<8} | {'N/A':<8} | {'N/A':<8} | {'N/A':<8}")
        else:
            mean_s = f"{st['mean']:.4f}"
            std_s = f"{st['std']:.4f}"
            min_s = f"{st['min']:.4f}"
            med_s = f"{st['median']:.4f}"
            max_s = f"{st['max']:.4f}"
            print(f"  {m_key:<10} | {cnt:<6} | {mean_s:<8} | {std_s:<8} | {min_s:<8} | {med_s:<8} | {max_s:<8}")

    print("=" * 80)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Analyze evaluation failure modes, top rejection reasons, and metric statistics."
    )
    parser.add_argument(
        "--run-id",
        type=str,
        default=None,
        help="Filter diagnostic analysis to a single research run ID.",
    )
    parser.add_argument(
        "--recent-days",
        type=float,
        default=None,
        help="Filter evaluations created within the last N days.",
    )
    parser.add_argument(
        "--top-reasons",
        type=int,
        default=10,
        help="Number of top rejection reasons to display (default: 10).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output raw JSON dict instead of human-readable text.",
    )

    args = parser.parse_args()

    if args.top_reasons <= 0:
        print(f"Error: top-reasons must be positive, got {args.top_reasons}", file=sys.stderr)
        return 1

    try:
        data = analyze_alpha_diagnostics(
            run_id=args.run_id,
            recent_days=args.recent_days,
            top_reasons_count=args.top_reasons,
        )
    except Exception as exc:
        print(f"Error analyzing alpha diagnostics: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(data, indent=2, default=str))
    else:
        print_alpha_diagnostics(data)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
