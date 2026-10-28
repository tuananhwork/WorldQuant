# Failure Patterns

Each pattern: symptom → command that confirms it → what to check next. Commands assume the repo root. `R` = run id or prefix, `L` = run log, `C` = candidate id, `H` = hypothesis id.

## Contents
1. Simulation slot contention
2. LLM gateway disconnects
3. Platform simulation errors and timeouts
4. Everything fails the same checks
5. Refinement does not improve (winner's curse)
6. Hypothesis pivots too early or too late
7. Lone IS pass
8. Generation produces nothing usable
9. Run looks alive but is not

## 1. Simulation slot contention
- **Symptom:** `slot_limit` or `rate_limited_429` counts climbing in `observe_run.py log L`; simulations stall for minutes.
- **Confirm:** compare the count over time; a simulation that exhausts `slot attempt 6/6` is followed by 429 backoff.
- **Next:** `WQB_PLATFORM_CONCURRENT_SIMULATIONS` must not exceed what the account sustains (2 is proven; 3 exhausted the retries with two lanes). Check for another process or session using the same account.

## 2. LLM gateway disconnects
- **Symptom:** `llm_disconnect` / `llm_retry` counts; long gaps (`+300s` or more) before `DECISION_MADE` or `CANDIDATES_GENERATED`.
- **Confirm:** `grep -n "RemoteProtocolError" L | tail` for the task names (`AlphaRefinementResponse`, ...).
- **Next:** the client retries with backoff and fails closed after the last retry; repeated failures on one task point to its token budget or timeout (`default_max_tokens` / `default_timeout_seconds` on the task).

## 3. Platform simulation errors and timeouts
- **Symptom:** `summary R` shows simulation status `FAILED` / `UNKNOWN_EXTERNAL_RESULT`; candidate error codes `SIMULATION_ERROR: ...`, `SIMULATION_RESERVATION_REQUIRES_RECONCILIATION`, `BROWSER_TIMEOUT`, `SIMULATION_TIMEOUT`.
- **Confirm:** `observe_run.py candidate C` lists each simulation with its `error_code`.
- **Next:** `SIMULATION_ERROR` is returned by the platform (retry once later or simplify); `REQUIRES_RECONCILIATION` means an operation key was reserved without a confirmed result, so check the platform before re-simulating. Validate heavy expressions with `uv run python scripts/validate_expression.py "<expr>"`.

## 4. Everything fails the same checks
- **Symptom:** in `summary R`, one or two reasons cover nearly every evaluation (e.g. `WQ_CHECK_FAILED:LOW_SUB_UNIVERSE_SHARPE`, `CONCENTRATED_WEIGHT`).
- **Confirm:** the `rejection reasons` line and the `sharpe distribution` (a median near 0 means the signal itself is weak, not just one check).
- **Next:** report the distribution; check whether the hypotheses share one data family (`hypothesis H` titles) or one universe (`candidate C` settings).

## 5. Refinement does not improve (winner's curse)
- **Symptom:** many `MUTATE_CANDIDATE:LLM_REFINED_CORE_EXPRESSION` decisions while best Sharpe stays flat.
- **Confirm:** `observe_run.py hypothesis H`: a negative `median_consecutive_delta` and a best Sharpe set by an early experiment.
- **Next:** this is selection noise being chased; the hypothesis budget (`RESEARCH_HYPOTHESIS_MAX_EXPERIMENTS`) should end such chains.

## 6. Hypothesis pivots too early or too late
- **Symptom:** `NEW_HYPOTHESIS:HYPOTHESIS_EXPERIMENT_BUDGET_EXHAUSTED` after few unique candidates, or chains far longer than the budget.
- **Confirm:** `hypothesis H` → `experiments` (unique) and `duplicate_ledger_rows`. Duplicates in the ledger may mean state experiments are duplicated too, which spends the budget early.
- **Next:** compare the unique count with the configured budget before changing it.

## 7. Lone IS pass
- **Symptom:** `passed=True` in the log or an IS pass in `summary R`.
- **Confirm:** `candidate C` for the full metrics and self-correlation; the log line's `sibling_support` (0 = no sibling near the threshold).
- **Next:** self-correlation `UNAVAILABLE` is not a pass; refresh it with `uv run python main.py harvested --refresh-self-correlation`. Treat `sibling_support=0` as likely noise until confirmed.

## 8. Generation produces nothing usable
- **Symptom:** `SEMANTIC_VALIDATION_FAILED`, `CANDIDATE_DUPLICATE`, `GENERATION_BLOCKED*`, `NEW_HYPOTHESIS:REFINEMENT_PRODUCED_NO_CANDIDATES`.
- **Confirm:** `grep -n "SEMANTIC_VALIDATION_FAILED\|GENERATION_BLOCKED" L | tail`; with Langfuse, `observe_trace.py <TRACE_ID> --llm --filter-name AlphaGeneration` and `<OBS_ID> --prompt` for the exact prompt.
- **Next:** check the reprompt diagnostics (`ExpressionStabilizer.validate_and_diagnose`) and field grounding before blaming the model.

## 9. Run looks alive but is not
- **Symptom:** `runs` shows `RUNNING` but the log's `last_event` is old.
- **Confirm:** `ps -p <PID> -o etime=` and `observe_run.py log L` (`last_event`); `uptime -p` (a recycled container kills background loops).
- **Next:** `runs.status` is not updated when the process dies; restart the loop and say it was restarted.
