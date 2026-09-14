# Live report: field-proxy mutation forwarding

- **Run:** `run-analyst-sentiment-field-proxy-mutation-validation-live`
- **Mode:** `direct_api`, `validation_only=true`
- **Evidence source:** SQLite `.local/brain-research.db`
- **Captured:** 2026-09-14
- **Result:** `BLOCKED` at `expression_agent`; terminal reason `BUDGET_EXCEEDED`

## Runtime result

The run executed 20 real simulations and all 20 returned `SUCCEEDED`. The
evaluation layer persisted 20 authoritative holdout-derived results, but none
passed the unchanged evaluation policy. The best observed candidate reached
Sharpe `1.10`, Fitness `0.52`, and turnover `0.03`; submission was not
attempted (`0` submission operations for this run).

The terminal summary was persisted with:

```text
terminal_gate=expression_agent
terminal_reason=BUDGET_EXCEEDED
history_count=20
decision=NEW_HYPOTHESIS
simulation_status=SUCCEEDED
evaluation_status=FAILED
metrics_completeness=AUTHORITATIVE_HOLDOUT_DERIVED
submission_status=NOT_SUBMITTED
```

## Forwarding evidence

Eight `MUTATE_CANDIDATE` decisions persisted a bounded
`field_replacements` map. Each recorded `generated_mutation_count=3` and
`rejected_mutation_count=0`. Examples include:

```text
anl4_fs_detail_estimates_basic_af_v4_nd_eps_number -> ..._eps_low
anl4_fs_detail_estimates_basic_af_v4_nd_eps_low    -> ..._eps_mean
anl4_fs_detail_estimates_basic_af_v4_nd_sales_high -> ..._sales_number
anl4_fs_detail_estimates_advanced_af_nd_ptp_low    -> ..._ebit_mean
```

Those replacement candidates were not merely logged: they reached external
simulation and evaluation. This closes the prior contract-binding failure in
which analyze excluded the parent field, the field mapper selected a valid
proxy, but mutation continued using the excluded field.

## Remaining blocker

The best candidate was a genuine near-pass on Sharpe/turnover but failed
Fitness. The graph's promising-candidate route accepts Sharpe `>=0.35` with
turnover `<=0.70`, while `TransformationLibrary.suggest_transformations`
only enters its Fitness-deficit branch at Sharpe `>=1.25` (or an explicit
`LOW_FITNESS` reason). The persisted rejection reasons used threshold/WQ
labels, so no local optimizer transformation was produced for the 1.10/0.52
candidate. The loop then fell back to field mutation; its next candidate
scored Sharpe `0.63`, and the run exhausted its budget without a pass.

This is a quality/exploitation issue, not evidence that the field-proxy
forwarding fix failed. The next remediation should align the near-pass
routing and transformation policy, while keeping evaluation and WQ submission
gates unchanged.

## Acceptance status

- Field-proxy feedback forwarded: **PASS**
- Mutation produced contract-valid candidates: **PASS**
- Simulation/evaluation executed on repaired lineage: **PASS**
- Evaluation pass: **FAIL**
- Submission verified: **NOT ATTEMPTED**
- Overall autonomous alpha objective: **INCOMPLETE**
