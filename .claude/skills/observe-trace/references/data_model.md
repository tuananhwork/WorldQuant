# Research Data Model (local inspection)

Source: `data/brain-research.db` (SQLite, read-only for inspection) and `data/checkpoints.sqlite` (LangGraph checkpoints; do not query). Prefer `scripts/observe_run.py`; use this page when a question needs ad-hoc SQL.

## Contents
- IDs and how they link
- Tables
- Codes you will see
- Known quirks

## IDs and how they link

| ID | Shape | Where |
| :--- | :--- | :--- |
| run id | `run-<uuid>`; with parallel lanes `run-<uuid>-lane<N>` | `runs.run_id`, `candidates.run_id`, `audit_events.run_id` |
| candidate id | `candidate-pkt-<packet>-<n>-<hash>`; refinements `candidatepk-refine-<hash>`; optimizer variants `<parent>-opt-...` | `candidates`, `simulations`, `evaluations` |
| hypothesis id | `hyp-<hex>` | `candidates.lineage[1]`, `experiment_ledger.hypothesis_id`, `research_hypotheses` |
| alpha id | 8-char platform id (e.g. `rKRv9Ym8`) | `simulations.result_json.alpha_id`, `submission_operations.alpha_id` |

The progress log prints `run_id[:12]`, so both lanes of one run show the same prefix; use the DB to tell lanes apart.

## Tables

| Table | Use for |
| :--- | :--- |
| `runs` | run status, created/updated time (`state_json` is large: never select it) |
| `candidates` | expression, lineage `[packet, hypothesis, generator, opportunity, allocation, parent?, origin?]` |
| `simulations` | `status`, `settings` (universe/decay/neutralization), `metrics` (sharpe, fitness, turnover, returns, drawdown, margin), `result_json` (alpha_id, error_code, checks) |
| `evaluations` | `passed`, `rejection_reasons`, `scorecard` (incl. `self_correlation` when read) |
| `experiment_ledger` | per-hypothesis chronology (`SIMULATION_COMPLETED`, `CANDIDATE_REJECTED_BEFORE_SIMULATION`) |
| `audit_events` | node events; `DECISION_MADE` payload has `decision` + `reason` |
| `research_hypotheses` | title, statement, status |
| `submission_operations` | harvested/submitted alphas with checks and self-correlation |
| `known_os_daily_pnl` | submitted (OS) alphas and their daily PnL |

## Codes you will see

- **Rejection reasons**: `THRESHOLD_FAILED:<metric>` (policy threshold), `WQ_CHECK_FAILED:<CHECK>` (platform check, e.g. `LOW_SHARPE`, `LOW_FITNESS`, `LOW_SUB_UNIVERSE_SHARPE`, `CONCENTRATED_WEIGHT`, `SELF_CORRELATION`), bare `LOW_SUB_UNIVERSE_SHARPE` / `CONCENTRATED_WEIGHT` (risk summary), `MISSING_METRIC:<metric>`, `SIMULATION_ERROR`, `BROWSER_TIMEOUT`.
- **Simulation status**: `SUCCEEDED`, `FAILED`, `PENDING`, `UNKNOWN_EXTERNAL_RESULT`. Error codes: `SIMULATION_ERROR: ...` (platform-side), `SIMULATION_RESERVATION_REQUIRES_RECONCILIATION`, `BROWSER_TIMEOUT`, `SIMULATION_TIMEOUT`.
- **Decisions** (`decision:reason`): `MUTATE_CANDIDATE:LLM_REFINED_CORE_EXPRESSION`, `MUTATE_CANDIDATE:NEAR_PASS_CANDIDATE_ROUTE_TO_OPTIMIZER`, `NEAR_PASS_OPTIMIZE:NEAR_PASS_ROUTE_TO_OPTIMIZER`, `NEW_HYPOTHESIS:STRATEGIST_CHOSE_NEW_HYPOTHESIS`, `NEW_HYPOTHESIS:REFINEMENT_PRODUCED_NO_CANDIDATES`, `NEW_HYPOTHESIS:HYPOTHESIS_EXPERIMENT_BUDGET_EXHAUSTED`, `NEW_HYPOTHESIS:MOTIF_STAGNATION_CIRCUIT_BREAKER_TRIGGERED`, `ORTHOGONAL_PIVOT:STRATEGIST_CHOSE_ORTHOGONAL_PIVOT`, `PROMOTE:*`.
- **Node events** (progress log and `audit_events.event_type`): `HYPOTHESIS_ACCEPTED`, `DATA_CARTOGRAPHY_COMPLETED`, `CANDIDATES_GENERATED`, `STATIC_VALIDATION_PASSED`, `SEMANTIC_VALIDATION_FAILED`, `CANDIDATE_UNIQUE` / `CANDIDATE_DUPLICATE`, `EXTERNAL_RESULT_RECONCILED`, `EVALUATION_COMPLETED`, `DECISION_MADE`, `ALPHA_OPTIMIZED` / `OPTIMIZATION_SKIPPED`, `GENERATION_BLOCKED[_HYPOTHESIS_POPPED_NEXT]`, `SUBMISSION_BLOCKED`.

## Known quirks

- **Only the best batch member is evaluated.** Batch siblings (often `candidatepk-refine-*`) have a simulation but no `evaluations` row; `observe_run.py summary` shows them as `[----]`. Their metrics are real; their pass/fail verdict is simply not recorded.
- **Duplicate ledger rows.** `experiment_ledger` can record the same candidate more than once for a hypothesis; `observe_run.py hypothesis` counts each candidate once and reports `duplicate_ledger_rows`.
- **`experiments.decision` is a Python repr string, not JSON.** Read decisions from `audit_events` (`DECISION_MADE`) instead.
- **The DB lags the log during a cycle.** Evaluations, ledger rows and audit events are written when a graph cycle ends (up to `RESEARCH_CYCLE_MAX_EXPERIMENTS` experiments), while the progress log is real-time. An IS pass can show `passed=True` in the log while `summary` still reports `passed=0` and the candidate has no evaluation row. For live state, trust `observe_run.py log`; for history, the DB.
- **`runs.status` stays `RUNNING`** for a loop that was killed; check the process and the log's last event time before calling a run active.
- **Optimizer variants** may have simulations without a `candidates` row; join on `simulations.candidate_id LIKE '<parent>%'`.
