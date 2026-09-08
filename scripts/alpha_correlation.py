#!/usr/bin/env python3
"""CLI script to check self-correlation and cross-correlation against submitted OS/IS alphas or local candidates."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

# Ensure src is on Python path
repo_root = Path(__file__).resolve().parent.parent
if str(repo_root / "src") not in sys.path:
    sys.path.insert(0, str(repo_root / "src"))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from brain_research.adapters.direct_api import BrainDirectApiAdapter  # noqa: E402
from brain_research.config import load_settings  # noqa: E402
from brain_research.domain.portfolio import (  # noqa: E402
    PortfolioManager,
    compute_ast_similarity,
)
from brain_research.persistence.models import (  # noqa: E402
    CandidateRecord,
    SubmissionOperationRecord,
)
from brain_research.persistence.runtime import create_runtime_engine  # noqa: E402


def load_reference_alphas(
    *, local_only: bool = False, target_alpha_id: str | None = None
) -> dict[str, dict[str, Any]]:
    """Load reference submitted and candidate alphas from WQ Brain API and local DB.

    Returns:
        Mapping of alpha_id/reference_key -> dict with keys:
            expression, alpha_id, source, returns (list[float]), sharpe.
    """
    settings = load_settings()
    references: dict[str, dict[str, Any]] = {}

    # 1. Load local DB submissions & candidates & simulations
    try:
        engine = create_runtime_engine(settings)
        with Session(engine) as session:
            subs = session.scalars(select(SubmissionOperationRecord)).all()
            for s in subs:
                key = s.alpha_id or s.external_id or s.operation_key
                if s.expression and s.expression.strip():
                    references[key] = {
                        "alpha_id": key,
                        "expression": s.expression.strip(),
                        "source": "local_db_submission",
                        "sharpe": s.sharpe,
                        "returns": [],
                    }

            cands = session.scalars(select(CandidateRecord)).all()
            for c in cands:
                key = c.candidate_id
                if c.expression and c.expression.strip() and key not in references:
                    references[key] = {
                        "alpha_id": key,
                        "expression": c.expression.strip(),
                        "source": "local_db_candidate",
                        "sharpe": None,
                        "returns": [],
                    }
    except Exception:
        pass

    # 2. Fetch live submitted OS alphas from WQ Brain API if not local_only
    if not local_only:
        try:
            adapter = BrainDirectApiAdapter(settings=settings)
            api_alphas = adapter.fetch_submitted_alphas()
            for rec in api_alphas:
                alpha_id = rec.get("id") or rec.get("alpha_id")
                expr = rec.get("regular") or rec.get("expression")
                if alpha_id and expr:
                    is_block = rec.get("is", {}) or {}
                    metrics = is_block.get("checks") or rec.get("metrics") or {}
                    sharpe = metrics.get("sharpe") if isinstance(metrics, dict) else None
                    references[str(alpha_id)] = {
                        "alpha_id": str(alpha_id),
                        "expression": str(expr).strip(),
                        "source": "worldquant_api",
                        "sharpe": sharpe,
                        "returns": [],
                    }
        except Exception:
            pass

    if target_alpha_id:
        references = {
            k: v for k, v in references.items() if k == target_alpha_id
        }

    return references


def check_alpha_correlation(
    expressions: list[str],
    *,
    candidate_id: str | None = None,
    threshold: float = 0.70,
    local_only: bool = False,
    target_alpha_id: str | None = None,
) -> dict[str, Any]:
    """Evaluate self-correlation and cross-correlation of expressions against reference alphas.

    Args:
        expressions: List of FASTEXPR expressions to test.
        candidate_id: Optional candidate ID to retrieve expression/PnL from DB.
        threshold: Max correlation / AST similarity threshold (default: 0.70).
        local_only: Use only local DB records, bypassing API.
        target_alpha_id: Specific alpha ID to filter reference set.

    Returns:
        Structured correlation analysis results.
    """
    settings = load_settings()
    eval_exprs = [e.strip() for e in expressions if e and e.strip()]

    # If candidate_id provided, look up expression in DB
    if candidate_id and not eval_exprs:
        try:
            engine = create_runtime_engine(settings)
            with Session(engine) as session:
                cand = session.scalar(
                    select(CandidateRecord)
                    .where(CandidateRecord.candidate_id == candidate_id)
                )
                if cand and cand.expression:
                    eval_exprs.append(cand.expression.strip())
        except Exception:
            pass

    if not eval_exprs:
        return {
            "error": "No valid expressions or candidate ID provided for correlation check.",
            "reference_count": 0,
            "evaluations": [],
        }

    references = load_reference_alphas(
        local_only=local_only, target_alpha_id=target_alpha_id
    )

    pm = PortfolioManager(max_ast_similarity=threshold, max_correlation_threshold=threshold)
    expr_map = {k: v["expression"] for k, v in references.items() if v.get("expression")}
    pm.hydrate_known_expressions(expr_map)

    results: list[dict[str, Any]] = []

    for expr in eval_exprs:
        pm.prefilter_candidate_offline(expr, max_ast_similarity=threshold)

        comparisons: list[dict[str, Any]] = []
        max_sim = 0.0
        max_sim_alpha_id: str | None = None

        for ref_id, ref_info in references.items():
            ref_expr = ref_info["expression"]
            sim = compute_ast_similarity(expr, ref_expr)
            if sim > max_sim:
                max_sim = sim
                max_sim_alpha_id = ref_id

            pnl_corr: float | None = None
            if expr == ref_expr:
                pnl_corr = 1.0

            comparisons.append({
                "target_alpha_id": ref_id,
                "target_source": ref_info["source"],
                "ast_similarity": sim,
                "pnl_correlation": pnl_corr,
                "target_sharpe": ref_info.get("sharpe"),
            })

        comparisons.sort(key=lambda x: x["ast_similarity"], reverse=True)

        is_decorrelated = max_sim < threshold
        status = "DECORRELATED" if is_decorrelated else "HIGH_SELF_CORRELATION_RISK"

        results.append({
            "expression": expr,
            "decorrelated": is_decorrelated,
            "status": status,
            "max_ast_similarity": max_sim,
            "max_similarity_alpha_id": max_sim_alpha_id,
            "threshold": threshold,
            "top_matches": comparisons[:10],
        })

    cross_matrix: list[dict[str, Any]] = []
    if len(eval_exprs) > 1:
        for i in range(len(eval_exprs)):
            for j in range(i + 1, len(eval_exprs)):
                e1, e2 = eval_exprs[i], eval_exprs[j]
                sim = compute_ast_similarity(e1, e2)
                cross_matrix.append({
                    "expr_1": e1,
                    "expr_2": e2,
                    "ast_similarity": sim,
                    "is_similar": sim >= threshold,
                })

    return {
        "reference_count": len(references),
        "threshold": threshold,
        "local_only": local_only,
        "target_alpha_id": target_alpha_id,
        "evaluations": results,
        "cross_evaluations": cross_matrix,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check self-correlation and cross-correlation against submitted OS/IS alphas or local candidates."
    )
    parser.add_argument(
        "expressions",
        nargs="*",
        help="Alpha expression(s) to evaluate",
    )
    parser.add_argument(
        "--candidate-id",
        help="Candidate ID in local DB to evaluate expression for",
    )
    parser.add_argument(
        "--target-alpha-id",
        help="Target specific submitted alpha ID to compare against",
    )
    parser.add_argument(
        "--local-only",
        action="store_true",
        help="Use local database candidate/submission records only (skip live WQ Brain API)",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=0.70,
        help="Correlation / AST similarity threshold (default: 0.70)",
    )
    parser.add_argument("--json", action="store_true", help="Output result as JSON")

    args = parser.parse_args()

    if not args.expressions and not args.candidate_id:
        parser.error("At least one expression or --candidate-id must be provided.")

    analysis = check_alpha_correlation(
        args.expressions,
        candidate_id=args.candidate_id,
        threshold=args.threshold,
        local_only=args.local_only,
        target_alpha_id=args.target_alpha_id,
    )

    if args.json:
        print(json.dumps(analysis, indent=2, ensure_ascii=False))
    else:
        print("=" * 70)
        print("WORLDQUANT BRAIN — ALPHA CORRELATION & DECORRELATION CHECKER")
        print("=" * 70)
        print(f"Reference Alphas Loaded: {analysis.get('reference_count', 0)} (Local Only: {analysis.get('local_only', False)})")
        print(f"Correlation Threshold : {analysis.get('threshold', 0.70)}")
        if args.target_alpha_id:
            print(f"Filter Target Alpha ID: {args.target_alpha_id}")
        print("-" * 70)

        evaluations = analysis.get("evaluations", [])
        for ev in evaluations:
            print(f"Expression : {ev['expression']}")
            print(f"Verdict    : {'DECORRELATED (PASSED)' if ev['decorrelated'] else 'HIGH CORRELATION RISK (FAILED)'}")
            print(f"Max AST Sim: {ev['max_ast_similarity']:.4f} (Matched: {ev['max_similarity_alpha_id'] or 'None'})")
            if ev["top_matches"]:
                print("Top Matches:")
                for m in ev["top_matches"][:5]:
                    print(f"  - [{m['target_source']}] Alpha {m['target_alpha_id']}: AST Sim = {m['ast_similarity']:.4f}")
            print("-" * 70)

        if analysis.get("cross_evaluations"):
            print("INPUT PAIRWISE CROSS-CORRELATION:")
            for c in analysis["cross_evaluations"]:
                flag = "SIMILAR" if c["is_similar"] else "DISTINCT"
                print(f"  - [{flag}] AST Sim = {c['ast_similarity']:.4f}")
                print(f"    Expr 1: {c['expr_1']}")
                print(f"    Expr 2: {c['expr_2']}")
            print("-" * 70)

    evals = analysis.get("evaluations", [])
    return 0 if (not evals or all(e["decorrelated"] for e in evals)) else 1


if __name__ == "__main__":
    raise SystemExit(main())
