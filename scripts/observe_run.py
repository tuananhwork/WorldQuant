#!/usr/bin/env python3
"""Inspect autonomous research runs from the local database and progress log.

Works without Langfuse: every view reads ``data/brain-research.db`` read-only (or a
progress log written by ``main.py run --loop``) and prints bounded, human-readable
output. Use ``--json`` for structured output with the same bounds.

Subcommands:
  runs                       recent runs, parallel lanes grouped under their base run
  summary <run>              KPIs, rejection distribution, top candidates, IS passes
  candidate <candidate_id>   lifecycle of one candidate (expression, sims, verdict)
  hypothesis <hypothesis_id> experiment chain of one hypothesis with Sharpe trajectory
  log <path>                 operational signal counts and the last progress lines
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Any

DEFAULT_DB = Path("data/brain-research.db")
_LANE_SUFFIX = re.compile(r"-lane\d+$")
_METRIC_KEYS = ("sharpe", "fitness", "turnover", "returns", "drawdown", "margin")
# Operational signals worth counting in a progress log; label -> regex.
LOG_SIGNALS: dict[str, str] = {
    "is_pass": r"EVALUATION_COMPLETED .*passed=True",
    "slot_limit": r"CONCURRENT_SIMULATION_LIMIT_EXCEEDED",
    "rate_limited_429": r"Rate limited \(429\)",
    "llm_disconnect": r"RemoteProtocolError",
    "llm_retry": r"LLM request for \w+ failed",
    "hypothesis_budget": r"HYPOTHESIS_EXPERIMENT_BUDGET_EXHAUSTED",
    "motif_breaker": r"MOTIF_STAGNATION_CIRCUIT_BREAKER_TRIGGERED",
    "simulation_succeeded": r"browser_simulate \S+ .*status=SUCCEEDED",
    "traceback": r"Traceback \(most recent call last\)",
    "db_locked": r"database is locked",
}
_PROGRESS_LINE = re.compile(r"^\d{2}:\d{2}:\d{2} \[")
_LLM_DONE = re.compile(r"LLM request for (\w+) completed in (\d+)s")
_LLM_FAILED = re.compile(r"LLM request for (\w+) failed \((\w+)")
_FUNNEL = re.compile(
    r"Refinement funnel: (\d+) proposed, (\d+) accepted, (\d+) repaired, (\d+) invalid, "
    r"(\d+) duplicate, (\d+) off-lineage(?:; first invalid: (.*?))?"
    r"(?:; first off-lineage: (.*))?$"
)
_FUNNEL_KEYS = (
    "proposed",
    "accepted",
    "repaired",
    "invalid",
    "duplicate",
    "off_lineage",
)
_OPT_STEP = re.compile(
    r"Optimizer step \d+/\d+: (\d+) variants proposed, (\d+) rejected by the contract gate, "
    r"(\d+) simulated"
)
_OPT_KEYS = ("proposed", "gate_rejected", "simulated")


def connect(db_path: Path) -> sqlite3.Connection:
    """Open the research database read-only."""
    if not db_path.is_file():
        raise FileNotFoundError(f"database not found: {db_path}")
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _json(raw: Any) -> Any:
    if raw is None or isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(raw)
    except TypeError, ValueError:
        return None


def _metrics(raw: Any) -> dict[str, float]:
    data = _json(raw)
    if not isinstance(data, dict):
        return {}
    return {
        k: float(data[k]) for k in _METRIC_KEYS if isinstance(data.get(k), (int, float))
    }


def base_run_id(run_id: str) -> str:
    """Strip the parallel-lane suffix so lanes group under their base run."""
    return _LANE_SUFFIX.sub("", run_id)


def resolve_run_ids(conn: sqlite3.Connection, run_ref: str) -> list[str]:
    """Run ids matching a full id, a base id (all lanes) or a unique prefix."""
    rows = conn.execute(
        "SELECT run_id FROM runs WHERE run_id = ? OR run_id LIKE ? ORDER BY run_id",
        (run_ref, f"{run_ref}%"),
    ).fetchall()
    ids = [str(r["run_id"]) for r in rows]
    if run_ref in ids:
        lanes = [i for i in ids if base_run_id(i) == run_ref]
        return lanes or [run_ref]
    bases = {base_run_id(i) for i in ids}
    if len(bases) > 1:
        raise ValueError(f"run reference '{run_ref}' is ambiguous: {sorted(bases)[:5]}")
    return ids


def list_runs(conn: sqlite3.Connection, limit: int = 10) -> list[dict[str, Any]]:
    """Recent runs grouped by base run id, newest activity first."""
    groups: dict[str, dict[str, Any]] = {}
    for row in conn.execute("SELECT run_id, status, created_at, updated_at FROM runs"):
        base = base_run_id(str(row["run_id"]))
        group = groups.setdefault(
            base,
            {
                "run_id": base,
                "lanes": [],
                "statuses": [],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            },
        )
        group["lanes"].append(str(row["run_id"]))
        group["statuses"].append(str(row["status"]))
        group["created_at"] = min(str(group["created_at"]), str(row["created_at"]))
        group["updated_at"] = max(str(group["updated_at"]), str(row["updated_at"]))
    ordered = sorted(groups.values(), key=lambda g: str(g["updated_at"]), reverse=True)[
        :limit
    ]
    for group in ordered:
        group.update(_run_counts(conn, group["lanes"]))
        group["lane_count"] = (
            len(group["lanes"])
            if any(_LANE_SUFFIX.search(i) for i in group["lanes"])
            else 0
        )
        group["status"] = ",".join(sorted(set(group.pop("statuses"))))
    return ordered


def _run_counts(conn: sqlite3.Connection, run_ids: list[str]) -> dict[str, int]:
    marks = ",".join("?" for _ in run_ids)
    cand = conn.execute(
        f"SELECT COUNT(*) FROM candidates WHERE run_id IN ({marks})", run_ids
    ).fetchone()[0]
    sims = conn.execute(
        f"SELECT COUNT(*) FROM simulations s JOIN candidates c ON c.candidate_id = s.candidate_id "
        f"WHERE c.run_id IN ({marks}) AND s.status = 'SUCCEEDED'",
        run_ids,
    ).fetchone()[0]
    evals = conn.execute(
        f"SELECT COUNT(*), COALESCE(SUM(e.passed), 0) FROM evaluations e JOIN candidates c "
        f"ON c.candidate_id = e.candidate_id WHERE c.run_id IN ({marks})",
        run_ids,
    ).fetchone()
    return {
        "candidates": int(cand),
        "simulations_succeeded": int(sims),
        "evaluations": int(evals[0]),
        "passed": int(evals[1]),
    }


def _candidate_rows(
    conn: sqlite3.Connection, run_ids: list[str]
) -> list[dict[str, Any]]:
    marks = ",".join("?" for _ in run_ids)
    rows: list[dict[str, Any]] = []
    for c in conn.execute(
        f"SELECT candidate_id, run_id, expression, lineage, created_at FROM candidates "
        f"WHERE run_id IN ({marks}) ORDER BY created_at",
        run_ids,
    ):
        lineage = _json(c["lineage"]) or []
        sim = conn.execute(
            "SELECT status, metrics, result_json, settings FROM simulations WHERE candidate_id = ? "
            "ORDER BY observed_at DESC LIMIT 1",
            (c["candidate_id"],),
        ).fetchone()
        ev = conn.execute(
            "SELECT passed, scorecard, rejection_reasons FROM evaluations WHERE candidate_id = ? "
            "ORDER BY created_at DESC LIMIT 1",
            (c["candidate_id"],),
        ).fetchone()
        result = _json(sim["result_json"]) if sim is not None else None
        scorecard = _json(ev["scorecard"]) if ev is not None else None
        rows.append(
            {
                "candidate_id": c["candidate_id"],
                "run_id": c["run_id"],
                "hypothesis_id": lineage[1]
                if isinstance(lineage, list) and len(lineage) > 1
                else None,
                "expression": c["expression"],
                "created_at": c["created_at"],
                "simulation_status": sim["status"] if sim is not None else None,
                "alpha_id": result.get("alpha_id")
                if isinstance(result, dict)
                else None,
                "settings": _json(sim["settings"]) if sim is not None else None,
                "metrics": _metrics(sim["metrics"]) if sim is not None else {},
                "passed": bool(ev["passed"]) if ev is not None else None,
                "rejection_reasons": (_json(ev["rejection_reasons"]) or [])
                if ev is not None
                else [],
                "self_correlation": scorecard.get("self_correlation")
                if isinstance(scorecard, dict)
                else None,
            }
        )
    return rows


def run_summary(conn: sqlite3.Connection, run_ref: str, top: int = 8) -> dict[str, Any]:
    """KPIs, failure distribution, top candidates and hypothesis depth for one run."""
    run_ids = resolve_run_ids(conn, run_ref)
    if not run_ids:
        raise LookupError(f"no run matches '{run_ref}'")
    rows = _candidate_rows(conn, run_ids)
    simulated = [r for r in rows if r["metrics"]]
    reasons = Counter(reason for r in rows for reason in r["rejection_reasons"])
    by_hypothesis: dict[str, int] = Counter(
        r["hypothesis_id"] for r in simulated if r["hypothesis_id"]
    )
    marks = ",".join("?" for _ in run_ids)
    decisions: Counter[str] = Counter()
    for ev in conn.execute(
        f"SELECT payload FROM audit_events WHERE run_id IN ({marks}) AND event_type = 'DECISION_MADE'",
        run_ids,
    ):
        payload = _json(ev["payload"]) or {}
        decisions[f"{payload.get('decision')}:{payload.get('reason')}"] += 1
    sharpes = [r["metrics"]["sharpe"] for r in simulated if "sharpe" in r["metrics"]]
    ranked = sorted(
        simulated, key=lambda r: r["metrics"].get("sharpe", float("-inf")), reverse=True
    )
    depth = list(by_hypothesis.values())
    return {
        "run_ids": run_ids,
        "candidates": len(rows),
        "simulated": len(simulated),
        "simulation_status": dict(
            Counter(r["simulation_status"] for r in rows if r["simulation_status"])
        ),
        "evaluated": sum(1 for r in rows if r["passed"] is not None),
        "passed": [_brief(r) for r in rows if r["passed"]],
        "sharpe_distribution": _distribution(sharpes),
        "rejection_reasons": dict(reasons.most_common(10)),
        "decisions": dict(decisions.most_common(10)),
        "hypotheses": {
            "count": len(by_hypothesis),
            "experiments_median": statistics.median(depth) if depth else None,
            "experiments_max": max(depth) if depth else None,
        },
        "top_candidates": [_brief(r) for r in ranked[:top]],
    }


def _distribution(values: list[float]) -> dict[str, float] | None:
    if not values:
        return None
    ordered = sorted(values)
    return {
        "min": round(ordered[0], 3),
        "median": round(statistics.median(ordered), 3),
        "max": round(ordered[-1], 3),
        "share_positive": round(sum(1 for v in ordered if v > 0) / len(ordered), 3),
    }


def _brief(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "candidate_id": row["candidate_id"],
        "hypothesis_id": row["hypothesis_id"],
        "alpha_id": row["alpha_id"],
        "metrics": row["metrics"],
        "passed": row["passed"],
        "self_correlation": row["self_correlation"],
        "rejection_reasons": row["rejection_reasons"][:4],
        "expression": _clip(row["expression"], 160),
    }


def _clip(text: Any, limit: int) -> str | None:
    if text is None:
        return None
    value = str(text)
    return value if len(value) <= limit else value[:limit] + "..."


def candidate_detail(conn: sqlite3.Connection, candidate_id: str) -> dict[str, Any]:
    """Expression, lineage, every simulation, evaluation verdict and submissions of a candidate."""
    cand = conn.execute(
        "SELECT candidate_id, run_id, iteration_id, expression, status, lineage, created_at "
        "FROM candidates WHERE candidate_id = ?",
        (candidate_id,),
    ).fetchone()
    sims = conn.execute(
        "SELECT status, execution_mode, settings, metrics, result_json, observed_at FROM simulations "
        "WHERE candidate_id = ? ORDER BY observed_at",
        (candidate_id,),
    ).fetchall()
    if cand is None and not sims:
        raise LookupError(f"candidate '{candidate_id}' not found")
    ev = conn.execute(
        "SELECT passed, scorecard, rejection_reasons, policy_version FROM evaluations "
        "WHERE candidate_id = ? ORDER BY created_at DESC LIMIT 1",
        (candidate_id,),
    ).fetchone()
    subs = conn.execute(
        "SELECT alpha_id, stage, status, self_correlation, sharpe, fitness FROM submission_operations "
        "WHERE candidate_id = ?",
        (candidate_id,),
    ).fetchall()
    first_result = _json(sims[0]["result_json"]) if sims else None
    scorecard = _json(ev["scorecard"]) if ev is not None else None
    lineage = _json(cand["lineage"]) if cand is not None else []
    return {
        "candidate_id": candidate_id,
        "run_id": cand["run_id"] if cand is not None else None,
        "iteration_id": cand["iteration_id"] if cand is not None else None,
        "status": cand["status"] if cand is not None else None,
        "created_at": cand["created_at"] if cand is not None else None,
        "hypothesis_id": lineage[1]
        if isinstance(lineage, list) and len(lineage) > 1
        else None,
        "lineage": lineage,
        "expression": cand["expression"]
        if cand is not None
        else (
            first_result.get("expression") if isinstance(first_result, dict) else None
        ),
        "simulations": [
            {
                "status": s["status"],
                "mode": s["execution_mode"],
                "observed_at": s["observed_at"],
                "settings": _json(s["settings"]),
                "metrics": _metrics(s["metrics"]),
                "alpha_id": (_json(s["result_json"]) or {}).get("alpha_id"),
                "error_code": (_json(s["result_json"]) or {}).get("error_code"),
            }
            for s in sims
        ],
        "evaluation": None
        if ev is None
        else {
            "passed": bool(ev["passed"]),
            "policy_version": ev["policy_version"],
            "rejection_reasons": _json(ev["rejection_reasons"]) or [],
            "self_correlation": scorecard.get("self_correlation")
            if isinstance(scorecard, dict)
            else None,
        },
        "submissions": [dict(s) for s in subs],
    }


def hypothesis_chain(conn: sqlite3.Connection, hypothesis_id: str) -> dict[str, Any]:
    """Chronological unique experiments of one hypothesis and its Sharpe changes.

    The ledger can record a candidate more than once; repeats are counted, not listed.
    """
    hyp = conn.execute(
        "SELECT hypothesis_id, run_id, title, statement, status FROM research_hypotheses WHERE hypothesis_id = ?",
        (hypothesis_id,),
    ).fetchone()
    steps: list[dict[str, Any]] = []
    seen: set[str] = set()
    duplicates = 0
    for row in conn.execute(
        "SELECT candidate_id, timestamp, status, metrics, rejection_reasons, expression FROM experiment_ledger "
        "WHERE hypothesis_id = ? AND event_type = 'SIMULATION_COMPLETED' ORDER BY timestamp",
        (hypothesis_id,),
    ):
        if row["candidate_id"] in seen:
            duplicates += 1
            continue
        seen.add(row["candidate_id"])
        steps.append(
            {
                "candidate_id": row["candidate_id"],
                "timestamp": row["timestamp"],
                "metrics": _metrics(row["metrics"]),
                "rejection_reasons": (_json(row["rejection_reasons"]) or [])[:4],
                "expression": _clip(row["expression"], 120),
            }
        )
    if hyp is None and not steps:
        raise LookupError(f"hypothesis '{hypothesis_id}' not found")
    sharpes = [s["metrics"]["sharpe"] for s in steps if "sharpe" in s["metrics"]]
    deltas = [b - a for a, b in zip(sharpes, sharpes[1:])]
    return {
        "hypothesis_id": hypothesis_id,
        "run_id": hyp["run_id"] if hyp is not None else None,
        "title": hyp["title"] if hyp is not None else None,
        "statement": _clip(hyp["statement"], 300) if hyp is not None else None,
        "status": hyp["status"] if hyp is not None else None,
        "experiments": steps,
        "best_sharpe": max(sharpes) if sharpes else None,
        "median_consecutive_delta": round(statistics.median(deltas), 3)
        if deltas
        else None,
        "duplicate_ledger_rows": duplicates,
    }


def scan_log(path: Path, tail: int = 15) -> dict[str, Any]:
    """Count operational signals and return the last progress lines of a run log."""
    counts: Counter[str] = Counter()
    patterns = {label: re.compile(rx) for label, rx in LOG_SIGNALS.items()}
    last: list[str] = []
    first_ts: str | None = None
    last_ts: str | None = None
    durations: dict[str, list[int]] = {}
    failures: Counter[str] = Counter()
    funnel: Counter[str] = Counter({k: 0 for k in ("refinements", *_FUNNEL_KEYS)})
    invalid_errors: Counter[str] = Counter()
    parent_excluded: Counter[str] = Counter({"yes": 0, "no": 0})
    opt_steps: Counter[str] = Counter({k: 0 for k in ("steps", *_OPT_KEYS)})
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            refined = _FUNNEL.search(line)
            if refined:
                funnel["refinements"] += 1
                for key, value in zip(_FUNNEL_KEYS, refined.groups()[:6]):
                    funnel[key] += int(value)
                if refined.group(7):
                    invalid_errors[_clip(refined.group(7).strip(), 120) or ""] += 1
                if refined.group(8):
                    parent_excluded[
                        "yes" if refined.group(8).rstrip().endswith("yes") else "no"
                    ] += 1
            step = _OPT_STEP.search(line)
            if step:
                opt_steps["steps"] += 1
                for key, value in zip(_OPT_KEYS, step.groups()):
                    opt_steps[key] += int(value)
            for label, rx in patterns.items():
                if rx.search(line):
                    counts[label] += 1
            done = _LLM_DONE.search(line)
            if done:
                durations.setdefault(done.group(1), []).append(int(done.group(2)))
            failed = _LLM_FAILED.search(line)
            if failed:
                failures[f"{failed.group(1)}:{failed.group(2)}"] += 1
            if _PROGRESS_LINE.match(line):
                first_ts = first_ts or line[:8]
                last_ts = line[:8]
                last.append(_clip(line.rstrip(), 220) or "")
                if len(last) > tail:
                    last.pop(0)
    return {
        "path": str(path),
        "first_event": first_ts,
        "last_event": last_ts,
        "signals": {label: counts.get(label, 0) for label in LOG_SIGNALS},
        "llm_latency": {
            task: _latency(values) for task, values in sorted(durations.items())
        },
        "llm_failures": dict(failures.most_common()),
        "refinement_funnel": dict(funnel),
        "first_invalid_errors": dict(invalid_errors.most_common(5)),
        "off_lineage_parent_excluded": dict(parent_excluded),
        "optimizer_steps": dict(opt_steps),
        "last_lines": last,
    }


def _latency(values: list[int]) -> dict[str, float]:
    ordered = sorted(values)
    p90 = ordered[min(len(ordered) - 1, int(round(0.9 * (len(ordered) - 1))))]
    return {
        "count": len(ordered),
        "median": statistics.median(ordered),
        "p90": p90,
        "max": ordered[-1],
    }


def _fmt_metrics(metrics: dict[str, float]) -> str:
    parts = []
    for key in _METRIC_KEYS:
        if key in metrics:
            value = metrics[key]
            parts.append(
                f"{key[:3]}={value:.4f}"
                if key == "margin"
                else f"{key[:3]}={value:.2f}"
            )
    return " ".join(parts) or "no metrics"


def _print_runs(runs: list[dict[str, Any]]) -> None:
    print(
        f"{'run':<44} {'lanes':>5} {'cand':>5} {'sims':>5} {'eval':>5} {'pass':>5}  updated              status"
    )
    for r in runs:
        print(
            f"{r['run_id']:<44} {r['lane_count']:>5} {r['candidates']:>5} {r['simulations_succeeded']:>5} "
            f"{r['evaluations']:>5} {r['passed']:>5}  {str(r['updated_at'])[:19]}  {r['status']}"
        )


def _print_summary(s: dict[str, Any]) -> None:
    print(f"RUN {', '.join(s['run_ids'])}")
    print(
        f"candidates={s['candidates']} simulated={s['simulated']} evaluated={s['evaluated']} passed={len(s['passed'])}"
    )
    print(f"simulation status: {s['simulation_status']}")
    print(f"sharpe distribution: {s['sharpe_distribution']}")
    h = s["hypotheses"]
    print(
        f"hypotheses={h['count']} experiments/hypothesis median={h['experiments_median']} max={h['experiments_max']}"
    )
    print(
        "rejection reasons:",
        ", ".join(f"{k}={v}" for k, v in s["rejection_reasons"].items()) or "none",
    )
    print(
        "decisions:", ", ".join(f"{k}={v}" for k, v in s["decisions"].items()) or "none"
    )
    if s["passed"]:
        print("IS PASSES:")
        for p in s["passed"]:
            print(
                f"  {p['candidate_id']} alpha={p['alpha_id']} {_fmt_metrics(p['metrics'])} self_corr={p['self_correlation']}"
            )
    print("TOP CANDIDATES:")
    for t in s["top_candidates"]:
        verdict = "PASS" if t["passed"] else "FAIL" if t["passed"] is False else "----"
        print(
            f"  [{verdict}] {t['candidate_id']} alpha={t['alpha_id']} {_fmt_metrics(t['metrics'])}"
        )
        print(f"         reasons={t['rejection_reasons']} expr={t['expression']}")


def _print_candidate(d: dict[str, Any]) -> None:
    print(
        f"CANDIDATE {d['candidate_id']} run={d['run_id']} hypothesis={d['hypothesis_id']} status={d['status']}"
    )
    print(f"expression: {d['expression']}")
    for s in d["simulations"]:
        settings = s["settings"] or {}
        print(
            f"  sim {s['status']} {s['mode']} {str(s['observed_at'])[:19]} alpha={s['alpha_id']} "
            f"{settings.get('universe')}/d{settings.get('decay')}/{settings.get('neutralization')} {_fmt_metrics(s['metrics'])}"
            + (f" error={s['error_code']}" if s["error_code"] else "")
        )
    ev = d["evaluation"]
    if ev is not None:
        print(
            f"  evaluation passed={ev['passed']} self_corr={ev['self_correlation']} reasons={ev['rejection_reasons']}"
        )
    for sub in d["submissions"]:
        print(f"  submission {sub}")


def _print_hypothesis(h: dict[str, Any]) -> None:
    print(f"HYPOTHESIS {h['hypothesis_id']} run={h['run_id']} status={h['status']}")
    print(f"title: {h['title']}")
    print(
        f"best_sharpe={h['best_sharpe']} median_consecutive_delta={h['median_consecutive_delta']} "
        f"experiments={len(h['experiments'])} duplicate_ledger_rows={h['duplicate_ledger_rows']}"
    )
    for e in h["experiments"]:
        print(
            f"  {str(e['timestamp'])[:19]} {e['candidate_id']} {_fmt_metrics(e['metrics'])} {e['rejection_reasons'][:2]}"
        )


def _print_log(scan: dict[str, Any]) -> None:
    print(f"LOG {scan['path']} events {scan['first_event']} -> {scan['last_event']}")
    print("signals:", ", ".join(f"{k}={v}" for k, v in scan["signals"].items()))
    for task, lat in scan["llm_latency"].items():
        print(
            f"  llm {task}: n={lat['count']} median={lat['median']}s p90={lat['p90']}s max={lat['max']}s"
        )
    if scan["llm_failures"]:
        print(
            "  llm failures:",
            ", ".join(f"{k}={v}" for k, v in scan["llm_failures"].items()),
        )
    funnel = scan["refinement_funnel"]
    if funnel["refinements"]:
        print(
            "  refinement funnel:",
            ", ".join(f"{k}={v}" for k, v in funnel.items()),
        )
        for error, count in scan["first_invalid_errors"].items():
            print(f"    first invalid x{count}: {error}")
        excluded = scan["off_lineage_parent_excluded"]
        if excluded["yes"] or excluded["no"]:
            print(
                f"    off-lineage with parent fields excluded from the prompt: "
                f"{excluded['yes']} yes / {excluded['no']} no"
            )
    steps = scan["optimizer_steps"]
    if steps["steps"]:
        print("  optimizer steps:", ", ".join(f"{k}={v}" for k, v in steps.items()))
    for line in scan["last_lines"]:
        print(f"  {line}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_DB,
        help=f"SQLite research database (default {DEFAULT_DB})",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="structured JSON output (same bounds as text)",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    runs = sub.add_parser("runs", help="recent runs with lanes grouped")
    runs.add_argument("--limit", type=int, default=10)
    summary = sub.add_parser(
        "summary", help="KPIs and top candidates of a run (full id, base id or prefix)"
    )
    summary.add_argument("run")
    summary.add_argument("--top", type=int, default=8)
    candidate = sub.add_parser("candidate", help="lifecycle of one candidate")
    candidate.add_argument("candidate_id")
    hypothesis = sub.add_parser("hypothesis", help="experiment chain of one hypothesis")
    hypothesis.add_argument("hypothesis_id")
    log = sub.add_parser(
        "log", help="signal counts and last progress lines of a run log"
    )
    log.add_argument("path", type=Path)
    log.add_argument("--tail", type=int, default=15)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "log":
            result: Any = scan_log(args.path, tail=args.tail)
            printer: Any = _print_log
        else:
            conn = connect(args.db)
            if args.command == "runs":
                result, printer = list_runs(conn, limit=args.limit), _print_runs
            elif args.command == "summary":
                result, printer = (
                    run_summary(conn, args.run, top=args.top),
                    _print_summary,
                )
            elif args.command == "candidate":
                result, printer = (
                    candidate_detail(conn, args.candidate_id),
                    _print_candidate,
                )
            else:
                result, printer = (
                    hypothesis_chain(conn, args.hypothesis_id),
                    _print_hypothesis,
                )
    except (LookupError, ValueError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, indent=2, default=str))
    else:
        printer(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
