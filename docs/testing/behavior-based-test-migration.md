# Behavior-based test organization

The testing rule in `.claude/AGENTS.md` requires reusable behavior/contract names and deterministic synthetic scenarios. Incident IDs belong in investigation reports, not test files, names, comments, or fixture identities. Tracing functionality tests may use synthetic trace IDs.

## Migration index

Historical reports and commands retain their original paths as execution evidence. For current test execution, use these replacements:

| Historical file in `tests/unit/` | Current file in `tests/unit/` |
| --- | --- |
| `test_trace_ce0b_semantic_integrity.py` | `test_research_semantic_integrity.py` |
| `test_trace_ff9b_followup.py` | `test_research_evidence_and_attempt_boundaries.py` |
| `test_trace_ff9b_outcome_scope.py` | `test_terminal_outcome_scope.py` |
| `test_trace_f1df1c5_remediation.py` | `test_research_allocation_and_evaluation_contracts.py` |
| `test_audit_trace_07343be0_contract_rebinding_and_schema_remediation.py` | `test_contract_rebinding_and_schema_compatibility.py` |
| `test_audit_trace_a16da40b_logic_fracture_remediation.py` | `test_research_context_and_catalog_boundaries.py` |
| `test_trace_c3ead_remediation.py` | `test_research_routing_and_state_consistency.py` |
| `test_audit_remediation_trace_f1402f52.py` | `test_field_quarantine_and_expression_safety.py` |
| `test_remediation_trace_0d16259d.py` | `test_research_queue_and_iteration_continuity.py` |
| `test_trace_3dbe8036_remediation.py` | `test_cartography_and_expression_feasibility.py` |

## Content changes

- Replaced trace-oriented module descriptions, comments and fixture identifiers with behavior descriptions and synthetic identities.
- Retained existing assertions and expression edge cases: an incident may motivate a regression, but is not its specification.
- Converted the four-expression unit-compatibility batch into four named parameterized cases. It still uses the existing catalog snapshot prerequisite; this migration does not claim to remove that dependency.
- Correlation scenario now uses synthetic alpha identities and a local seeded random generator, preserving numerical behavior without modifying global random state.
- Legitimate observability tests and their synthetic trace IDs remain unchanged.

No production behavior changes. Historical TDD RED/GREEN evidence remains unchanged; this is test organization/fixture refactoring, not a new bug fix.

## Verification

Full offline unit suite: **1,956 passed, 16 deselected, 11 warnings** in 259.05s (`uv run pytest tests/unit -m "not slow and not live" -q`), logged in `/tmp/opencode/behavior-based-tests-unit.log`. The increase of three collected cases comes from parameterizing the four-expression test, not new production behavior. Ruff and mypy (159 source files) pass. A case-insensitive search of `tests/` for trace-linked hexadecimal IDs and known incident labels returns no matches; all 10 incident-named modules have been removed in favor of the paths above.
