# Plan: forward analyze feedback into candidate mutation

- **Status:** IN_PROGRESS
- **Date:** 2026-09-14
- **Scope:** `analyze → research_decision → AlphaAgent.mutate`
- **Evidence:** SQLite runs
  `run-analyst-sentiment-provider-topology-rotation-validation-live` and
  `run-analyst-sentiment-analyze-feedback-forwarding-validation-live`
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

The forwarding fix is now live-verified: the second run persisted
`mutation_feedback` with the analyzer's bounded culprits and directives in
three `MUTATION_EMPTY` events. That exposed the next blocker. The runtime
catalog produced valid AST variants, but `AlphaAgent.mutate_expression`
discarded every variant for already-deep expressions because its anti-bloat
filter rejects any candidate whose root is already a group or smoothing
operator. The result is feedback present in the trace but no mutation lineage
to simulate.

After the depth-preserving fix, the live run reached the mutation call but
still recorded four `MUTATION_EMPTY` events. Local replay shows the remaining
failure mode: bounded mutation output is filled first by denominator variants
that introduce `returns`, while the active semantic contract can reject those
variants before the field-preserving smoothing variants are considered. The
mutation port therefore needs bounded field-preserving prioritization, not a
relaxed contract gate.

The next live trace isolated the contract-side cause: `analyze` adds failed
candidate fields to `excluded_field_names`, and the active `FieldIntentMap`
rotates `analyst_estimates` to a different authoritative proxy. Mutation was
still built from the old field, so `_bind_candidate_to_current_contract`
correctly rejected every same-field variant. The missing forwarding edge is
therefore the bounded old-field → current-proxy replacement map.

The field-proxy fix is now live-verified in
`run-analyst-sentiment-field-proxy-mutation-validation-live`: eight mutation
decisions persisted `field_replacements`, each generated three candidates and
rejected zero at the semantic-contract boundary. The replacements reached
simulation and evaluation, so the previous analyze → mutation field-binding
disconnect is closed.

The remaining quality blocker is separate from forwarding. A candidate with
Sharpe 1.10, Fitness 0.52 and turnover 0.03 was rejected only for the metric
policy gates, but the local-refinement branch produced no transformation: the
transformation library requires Sharpe >= 1.25 for its Fitness-deficit path,
while the graph routing threshold already treats Sharpe >= 0.35 with low
turnover as promising. The decision therefore fell back to field mutation and
the next candidate dropped to Sharpe 0.63. This leaves a near-pass exploitation
gap: the graph recognizes a promising candidate, but the optimizer does not
offer a valid catalog-backed variant for the observed 1.10/0.52 profile.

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
6. Deep expressions must retain catalog-valid, depth-preserving
   AST/operator/parameter variants that do not add a redundant outer wrapper;
   the implementation must not admit an invalid or exact-duplicate candidate.
7. Mutation ordering must prefer variants whose referenced fields are a subset
   of the parent's fields before bounded cross-field variants, so contract
   binding gets a viable candidate without weakening semantic gates.
8. When analyze excludes a field and the active intent map supplies another
   authoritative field for the same intent, mutation must receive that
   deterministic replacement map. The replacement must remain compiler-valid,
   preserve the active card/intent contract, and be rejected if no supported
   proxy exists.
9. A promising candidate that fails only metric thresholds must have at least
   one bounded, catalog-validated local-refinement attempt before unrelated
   field exploration. The routing threshold and transformation-library gate
   must not disagree in a way that silently skips near-pass exploitation.

## Acceptance

- A graph test asserts analysis fields are passed to the mutation port.
- An agent test asserts the mutation context reaches the existing AST/catalog
  mutation path and remains bounded.
- Focused tests, Ruff, compileall, and diff-check pass.
- A subsequent direct-API run is inspected in SQLite for mutation lineage and
  feedback telemetry; no quality pass is inferred from mutation count alone.
- The live run must distinguish “feedback forwarded” from “mutation produced”;
  a non-empty feedback payload alone is not an acceptance signal.
- The field-proxy live run must show `generated_mutation_count > 0` and
  `rejected_mutation_count == 0` for the repaired contract edge; quality
  acceptance remains a separate evaluation/submission gate.

## Non-goals

- No evaluation threshold changes, submit-policy changes, adapter changes, DB
  schema changes, formula prescription, or automatic submission.
