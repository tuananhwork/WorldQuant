# Remediation evidence for trace 12f700 findings

Source: user-directed remediation of audit findings F1–F8 from `docs/reports/audit-trace-12f700a070d6034fff0dbbdc61b00528.md`.

## Implemented guarantees

| Finding | Guarantee | Public behavior regression | RED Checkpoint | GREEN Checkpoint |
| --- | --- | --- | --- | --- |
| F1 | Cartography mapping cannot omit requested atomic concept measurements | `test_cartography_measurement_completeness.py` | `239da1a` | `7eac876` |
| F2 | Refinement blocks cross-hypothesis target mismatch and preserves target-bound scorecard on rollback | `test_strategic_target_scope.py` | `c6de0c8`, `0cb47fe` | `9a3641f`, `08003df` |
| F3 | Evaluation reflection feedback does not label sub-universe Sharpe failure as weight concentration | `test_research_evidence_integrity.py` | `2d54ca0` | `0ef74c6` |
| F4 | Finding reflection requires passing evaluation for qualification; unverified causal claims and mismatched population counts rejected from memory | `test_research_evidence_integrity.py` | `2d54ca0`, `da7b3f1` | `0ef74c6`, `5f5f62c` |
| F5 | Strategic decision preserves model's ORTHOGONAL_PIVOT directive without heuristic promotion relabeling | `test_strategic_target_scope.py` | `c6de0c8` | `9a3641f` |
| F6 | Syntax repair cannot alter financial data dependencies, swap operators, invert operands, or alter numeric parameters/weights | `test_syntax_repair_semantic_boundary.py` | `2c2bf4e`, `858cf23` | `6e01614`, `83b80f5`, `5f5f62c` |
| F8 | Packet horizon preserved in evidence dossier when hypothesis payload is absent; horizon change cannot inherit stale falsification window | `test_research_evidence_integrity.py` | `2d54ca0`, `6079d58` | `0ef74c6`, `a6a8e55` |

All test files are organized and named by reusable behavior/contract, with no trace IDs or run IDs in test code, docstrings, or fixture names.

## Verification results

- Full unit suite: **1,975 passed, 16 deselected, 11 warnings** in 240.79s (`uv run pytest tests/unit -m "not slow" -q`).
- Focused remediation suite: **50 passed** across the new and updated behavior test files (`uv run pytest tests/unit/test_research_evidence_integrity.py tests/unit/test_strategic_target_scope.py tests/unit/test_cartography_measurement_completeness.py tests/unit/test_syntax_repair_semantic_boundary.py tests/unit/test_semantic_provenance_and_ast_guardrails.py tests/unit/test_generation.py tests/unit/test_hypothesis_planning.py -q`).
- Static linting: `uv run ruff check src tests main.py` passed with 0 errors.
- Type checking: `uv run mypy src/brain_research main.py` passed with 0 issues across all 159 source files.

## Preserved boundaries and remaining limitations

1. **ADR-153 alignment:** Unsupported catalog intents continue to follow ADR-153 catalog-relaxation rules for expression feasibility when supported intents are covered; core concept omission is stopped earlier at cartography contract validation (`MISSING_ATOMIC_MEASUREMENTS`).
2. **Formula sovereignty:** Syntax repair strictly rejects economic redesign (field substitutions, operator swaps, operand inversions, numeric weight modifications); syntax repairs are restricted to AST grammar, missing group arguments, invalid arity trimming, and denominator protection.
3. **Rollback context:** Refinement prevents target/hypothesis context mixing by requiring matching hypothesis contracts and binding simulation/evaluation scorecard metrics directly to the target candidate rather than the latest state.
4. **Historical evidence:** Historical traces, prior run databases, and committed evidence documents were not modified or backfilled. No new live research or external platform simulation was executed.
