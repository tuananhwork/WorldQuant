# Plan: forward analyze feedback into candidate mutation

- **Status:** PROPOSED
- **Date:** 2026-09-14
- **Scope:** `analyze → research_decision → AlphaAgent.mutate`
- **Evidence:** SQLite run
  `run-analyst-sentiment-provider-topology-rotation-validation-live`
- **Goal:** Preserve the structured diagnostic culprit and reflection directives
  produced by `analyze` when the decision node asks for a candidate mutation.

## Finding

The live trace records actionable `EXPERIMENT_ANALYZED` output, including a
fault culprit and prescription such as sector neutralization or a longer
lookback. The same trace then records `MUTATION_EMPTY` and pivots to
`NEW_HYPOTHESIS`. In `src/brain_research/graph/autonomous.py`, `_analyze`
updates `reflection_directives` and `diagnostic_culprits`, but
`_research_decision` invokes `mutation_agent.mutate` with only evaluation
`rejection_reasons`. The analysis feedback is therefore not part of the
mutation input contract.

## Contract after implementation

1. `_research_decision` passes bounded `reflection_feedback`,
   `diagnostic_culprits`, and `reflection_directives` to `AlphaAgent.mutate`.
2. `AlphaAgent.mutate` incorporates those values into its existing mutation
   context while preserving compiler validation, semantic rebinding, duplicate
   checks, and evaluation gates.
3. Existing callers that provide only `rejection_reasons` retain behavior.
4. Audit output proves which analysis feedback reached mutation; no raw prompt
   or unbounded state is added.
5. If no valid mutation remains, `MUTATION_EMPTY` stays fail-closed and the
   decision node may pivot; the fix must not force a weak candidate into
   simulation.

## Acceptance

- A graph test asserts analysis fields are passed to the mutation port.
- An agent test asserts the mutation context reaches the existing AST/catalog
  mutation path and remains bounded.
- Focused tests, Ruff, compileall, and diff-check pass.
- A subsequent direct-API run is inspected in SQLite for mutation lineage and
  feedback telemetry; no quality pass is inferred from mutation count alone.

## Non-goals

- No evaluation threshold changes, submit-policy changes, adapter changes, DB
  schema changes, formula prescription, or automatic submission.
