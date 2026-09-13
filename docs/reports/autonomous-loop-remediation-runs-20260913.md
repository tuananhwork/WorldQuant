# Autonomous Alpha Loop — Remediation Run Evidence (2026-09-13)

Status: **PARTIAL — flow repairs verified, alpha quality/submission gate not yet passed**

This report records the SQLite evidence collected after the remediation patches. It is intentionally based on `.local/brain-research.db` and CLI runs; no browser inspection was used.

## Scope and commits

The live runs covered the two trace families requested in the audit and the repaired end-to-end path:

- `8bfe290` — honor supported field-intent proxy mappings.
- `fd65135` — forward rejection feedback and use evaluation policy thresholds.
- `4d69bf8` — block partial semantic coverage before live simulation.
- `29a6717` — seed the initial hypothesis from the selected research opportunity.
- `07c6386` — preserve an allocated opportunity thesis when provider claims do not carry opportunity IDs.
- `afad632` — keep hypothesis intent scope tied to the opportunity instead of adding every catalog fallback intent.
- `7431fe5` — add intent-aware bounded quality topology guidance.
- `d1399f5` — expose submitted-alpha topology as non-copying references.
- `acf18ad` / `ade0ae9` — add and correct the bounded motif fallback.
- `4d71154` — forward explicit CLI theme into research allocation.

The final two research-flow fixes were verified by the focused research suite: **24 passed**; `ruff` also passed for the changed module.

## Observed runs

### `run-f6f39789-8ed5-4cd2-a114-722a6cd65ffe`

This run started after the opportunity-seeding work but before the final intent-scope fix. It completed the research, generation, REAL simulation, evaluation, analysis, and decision path before being stopped during a later loop.

- Research allocation and hypothesis were still mismatched: the allocation selected `DuPont Margin Decomposition & Operating Efficiency Vector`, while the accepted hypothesis was an unrelated LLM-driven small-cap/news abstract.
- REAL simulations: 3 reconciled, 1 unknown external result.
- Evaluations: 3, passes: 0.
- Best observed Sharpe: `0.21`; best Fitness: `0.05`.
- `EVALUATION_COMPLETED.reflection_feedback` was non-null and carried threshold/WQ failure codes.
- Submission operations: `0`.

This run is evidence for the `07c6386` fix, not a quality baseline for the final scope.

### `run-965964cf-2b4c-4c1f-b7a4-b23d57fa6d6e`

This run used `07c6386` and verified opportunity materialization and feedback-driven pivoting.

- `RESEARCH_ALLOCATED`: `Cash Flow Earnings Quality & Accrual Persistence Arbitrage`.
- `HYPOTHESIS_ACCEPTED`: same cash-flow/accrual mechanism; `evidence_eligible=true`.
- Initial duplicate batch was routed through the duplicate circuit breaker; a unique candidate was subsequently selected and simulated.
- The failed evaluation forwarded actionable feedback, then the loop emitted `MUTATION_EMPTY`, `NEW_HYPOTHESIS`, and a second hypothesis aligned to cash-flow/accrual plus analyst downgrades.
- REAL simulations: 6 reconciled, 1 pending when the process was stopped.
- Evaluations: 6, passes: 0.
- Best observed Sharpe: `0.57`; best Fitness: `0.18`.
- Submission operations: `0`.

The end-to-end control flow was working, but the broad intent set still caused expressions to combine unrelated sentiment/volume/liquidity fields.

### `run-8c3ff37d-5a6d-4f81-a58e-965869f93e28`

This run used `afad632` and is the first live evidence for the narrowed intent scope.

- `RESEARCH_ALLOCATED`: `DuPont Margin Decomposition & Operating Efficiency Vector`.
- `HYPOTHESIS_ACCEPTED`: DuPont margin/operating-efficiency mechanism; `evidence_eligible=true`.
- Canonical required intents: `turnover`, `earnings`, `profitability`.
- Field-intent map: `SUPPORTED`, with all three required intents covered and no missing intents.
- Example generated expression used the scoped fields `cashflow_efficiency_rank_derivative`, `actual_eps_value_quarterly`, and `fnd6_cptmfmq_saleq`, with group neutralization; it did not include the unrelated sentiment/volume/liquidity bundle.
- REAL simulations: 3 reconciled, 1 pending when the process was stopped.
- Evaluations: 3, passes: 0.
- Best observed Sharpe: `0.42`; best Fitness: `0.16`; best turnover: `0.044`.
- Submission operations: `0`.

### `run-c857f371-e7fe-46d1-b185-969f709a48da`

This run verified preferred-theme forwarding after `4d71154`.

- Requested theme: `volume_liquidity`; allocation theme: `VOLUME_LIQUIDITY`.
- Opportunity: `Microstructure Friction & Illiquidity Premium Spread`.
- Accepted hypothesis matched the microstructure/liquidity mechanism and was evidence eligible.
- Best observed Sharpe: `0.40`; best Fitness: `0.25`; no candidate passed.
- At least 2 REAL simulations reconciled; one candidate was pending when the process was stopped.
- Submission operations: `0`.

This rules out the earlier theme-forwarding failure; it does not yet solve signal quality.

## End-to-end conclusion

The repaired data-forwarding path now preserves the selected opportunity into hypothesis formation, field-intent mapping, experiment planning, expression generation, evaluation feedback, analysis, and research decision. The semantic gate also prevents `PARTIAL` expressions from entering live simulation.

The implementation is **not yet at the final acceptance gate**: no post-remediation run has produced a candidate meeting the current evaluation thresholds (`Sharpe >= 1.25`, `Fitness >= 1.00`), and therefore no real alpha has been submitted. The remaining problem is signal quality/topology, not a missing forward-data edge in the audited nodes.

## Next implementation target

Use the non-null evaluation feedback to constrain the next expression mutation with explicit operator-family changes (smoothing, rank/neutralization, and lower-noise field combinations), and record mutation provenance (`base fingerprint`, `feedback hash`, `AST diff`, and rejection reason) so a `MUTATION_EMPTY` event cannot silently consume an experiment budget.
