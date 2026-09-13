# Live report: provider-batch topology bias after seeded fallback remediation

- **Run:** `run-analyst-sentiment-fallback-diversity-validation-live`
- **Date:** 2026-09-14
- **Execution:** `WQB_ADAPTER_MODE=direct_api`, `validation_only=true`
- **Evidence source:** local SQLite `.local/brain-research.db` and CLI stdout
- **Submission:** not attempted; validation-only policy disabled autonomous submit
- **Status:** `COMPLETED_WITHOUT_SUBMISSION`

## Outcome

The run completed end-to-end through five REAL simulations, but no candidate
passed evaluation. The best observed result was Sharpe `0.69` and Fitness
`0.29`; both remained below the active evaluation policy. The run ended with
`decision=ABANDON`, `submission_status=NOT_SUBMITTED`, and zero submission
operations.

SQLite counts for this run:

| Evidence | Result |
|---|---:|
| simulations | 5 |
| REAL/SUCCEEDED simulations | 5 |
| audit events | 50 |
| submission operations | 0 |
| autonomous submit policy | disabled |

Observed simulation metrics:

| Candidate suffix | Sharpe | Fitness | Turnover |
|---|---:|---:|---:|
| `2dc151` | 0.49 | 0.16 | 0.0241 |
| `d5fc64` | 0.44 | 0.26 | 0.0123 |
| `024a8c` | 0.45 | 0.28 | 0.0118 |
| `637589` | 0.47 | 0.29 | 0.0115 |
| `2d70b4` | 0.69 | 0.26 | 0.0225 |

## Trace finding

All five `CANDIDATES_GENERATED` events had three or four provider expressions
rejected for semantic or syntax reasons, then retained one expression with the
same topology:

```text
group_neutralize(ts_decay_linear(group_rank(field, group), 5), group)
```

The candidate IDs were of the form `candidate-...-1-<entropy>`, not
`candidate-...-fb-...`. This proves the retained expressions came from the LLM
batch, not `_catalog_fallback_expressions`. Therefore
`fallback_telemetry={}` is expected and is not a graph serialization failure.

The prior seeded fallback change is covered by focused unit tests, but it does
not affect a batch where one LLM expression is semantically admitted. The next
remediation must compare admitted provider expressions with bounded historical
structural fingerprints and use the existing catalog-grounded seeded fallback
only when the admitted provider survivor is a repeated topology and a novel
valid fallback is available.

## Gate conclusion

- Research/generation: completed, but provider topology diversity is inadequate.
- Static validation: passed for each simulated candidate.
- Simulation: real external results succeeded.
- Evaluation: failed on Sharpe/Fitness and applicable WQ checks.
- Promotion/submission: correctly not reached.

This report does not claim alpha quality or submission success. It is the
baseline for the provider-batch structural-novelty remediation.
