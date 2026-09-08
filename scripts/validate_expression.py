#!/usr/bin/env python3
# ruff: noqa: E402
"""CLI script to validate Alpha expression AST, catalog operators/fields, fingerprint, and DB duplicates."""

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

from brain_research.application.ast_validator import (
    validate_ast_expression,  # noqa: E402
)
from brain_research.config import load_settings  # noqa: E402
from brain_research.domain.alpha import default_catalog  # noqa: E402
from brain_research.domain.transformations import get_ast_depth  # noqa: E402
from brain_research.persistence.models import (  # noqa: E402
    CandidateRecord,
    SimulationRecord,
    SubmissionOperationRecord,
)
from brain_research.persistence.runtime import create_runtime_engine  # noqa: E402
from brain_research.persistence.simulation_cache import (
    compute_ast_fingerprint,  # noqa: E402
)


def validate_alpha_expression(
    expression: str, *, check_db: bool = True
) -> dict[str, Any]:
    """Validate alpha expression syntax, catalog fields/operators, AST limits, and DB duplicates.

    Args:
        expression: Expression string to validate.
        check_db: Whether to check database for existing fingerprint match.

    Returns:
        Structured validation results dict.
    """
    settings = load_settings()
    catalog = default_catalog()
    fingerprint = compute_ast_fingerprint(expression)
    expr_clean = expression.strip()

    # 1. AST Validation via ExpressionCompiler / validate_ast_expression
    ast_val = validate_ast_expression(expr_clean, catalog=catalog)

    # 2. Compute AST depth
    ast_depth = 0
    try:
        ast_depth = get_ast_depth(expr_clean)
    except Exception:
        ast_depth = ast_val.operator_depth

    depth_exceeded = ast_depth > settings.wqb_max_expression_depth
    rank_count = expr_clean.lower().count("rank(")
    rank_exceeded = rank_count > settings.wqb_max_rank_nesting

    # 3. Database duplicate check across CandidateRecord, SimulationRecord, SubmissionOperationRecord
    db_duplicate = False
    matching_records: dict[str, list[str]] = {
        "candidate_ids": [],
        "simulation_ids": [],
        "submission_ids": [],
    }

    if check_db and fingerprint:
        try:
            engine = create_runtime_engine(settings)
            with Session(engine) as session:
                cand_rows = session.scalars(
                    select(CandidateRecord.candidate_id).where(
                        CandidateRecord.fingerprint == fingerprint
                    )
                ).all()
                if cand_rows:
                    db_duplicate = True
                    matching_records["candidate_ids"] = list(cand_rows)

                sim_rows = session.scalars(
                    select(SimulationRecord.simulation_id).where(
                        SimulationRecord.ast_fingerprint == fingerprint
                    )
                ).all()
                if sim_rows:
                    db_duplicate = True
                    matching_records["simulation_ids"] = list(sim_rows)

                sub_rows = session.scalars(
                    select(SubmissionOperationRecord.operation_key).where(
                        SubmissionOperationRecord.candidate_fingerprint == fingerprint
                    )
                ).all()
                if sub_rows:
                    db_duplicate = True
                    matching_records["submission_ids"] = list(sub_rows)
        except Exception as exc:
            matching_records["db_error"] = [str(exc)]

    is_valid = ast_val.valid and not depth_exceeded and not rank_exceeded

    return {
        "expression": expr_clean,
        "valid": is_valid,
        "fingerprint": fingerprint,
        "referenced_fields": ast_val.referenced_fields,
        "referenced_operators": ast_val.referenced_operators,
        "errors": ast_val.errors,
        "error_details": [
            {
                "rule_code": err.rule_code,
                "message": err.message,
                "remediation": err.remediation,
                "field": err.field,
                "operator": err.operator,
            }
            for err in ast_val.error_details
        ],
        "syntax": {
            "valid_syntax": ast_val.valid,
            "ast_depth": ast_depth,
            "ast_depth_limit": settings.wqb_max_expression_depth,
            "ast_depth_ok": not depth_exceeded,
            "rank_nesting_count": rank_count,
            "rank_nesting_limit": settings.wqb_max_rank_nesting,
            "rank_nesting_ok": not rank_exceeded,
        },
        "database": {
            "checked": check_db,
            "is_duplicate": db_duplicate,
            "matching_records": matching_records,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Validate Alpha expression AST, catalog, and DB duplicate status."
    )
    parser.add_argument("expression", help="Alpha expression string to validate")
    parser.add_argument(
        "--no-db-check",
        action="store_true",
        help="Skip database duplicate fingerprint lookup",
    )
    parser.add_argument("--json", action="store_true", help="Output result as JSON")

    args = parser.parse_args()

    result = validate_alpha_expression(
        args.expression,
        check_db=not args.no_db_check,
    )

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print("=" * 60)
        print("WORLDQUANT BRAIN — ALPHA EXPRESSION VALIDATION")
        print("=" * 60)
        print(f"Expression : {result['expression']}")
        print(f"Fingerprint: {result['fingerprint']}")
        print(f"Valid      : {'PASSED' if result['valid'] else 'FAILED'}")
        print(f"Fields     : {', '.join(result['referenced_fields']) or 'None'}")
        print(f"Operators  : {', '.join(result['referenced_operators']) or 'None'}")
        print("-" * 60)
        print("SYNTAX & AST RULES:")
        print(
            f"  AST Depth : {result['syntax']['ast_depth']} (Limit: {result['syntax']['ast_depth_limit']}) -> {'OK' if result['syntax']['ast_depth_ok'] else 'EXCEEDED'}"
        )
        print(
            f"  Rank Count: {result['syntax']['rank_nesting_count']} (Limit: {result['syntax']['rank_nesting_limit']}) -> {'OK' if result['syntax']['rank_nesting_ok'] else 'EXCEEDED'}"
        )
        if result["errors"]:
            print("-" * 60)
            print("ERRORS:")
            for err in result["errors"]:
                print(f"  - {err}")
        print("-" * 60)
        print("DATABASE DUPLICATE CHECK:")
        print(
            f"  Duplicate Status: {'DUPLICATE DETECTED' if result['database']['is_duplicate'] else 'UNIQUE (NO MATCHES)'}"
        )
        if result["database"]["is_duplicate"]:
            recs = result["database"]["matching_records"]
            if recs.get("candidate_ids"):
                print(f"  - Candidate IDs  : {recs['candidate_ids']}")
            if recs.get("simulation_ids"):
                print(f"  - Simulation IDs : {recs['simulation_ids']}")
            if recs.get("submission_ids"):
                print(f"  - Submission IDs : {recs['submission_ids']}")

    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
