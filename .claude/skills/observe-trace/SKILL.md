---
name: observe-trace
description: Inspects and debugs autonomous alpha research runs with bounded, deterministic CLI views instead of raw JSON or log scrolling. Reads the local research database and progress logs (scripts/observe_run.py, always available) and Langfuse traces (scripts/observe_trace.py, when Langfuse is configured). Use whenever the user gives a run id, candidate id, hypothesis id, run log, Langfuse Trace ID (32 hex chars) or Observation ID (16 hex chars), or asks how a research run is going, why a candidate failed, whether any alpha passed IS, or what a node, simulation, decision or optimizer step did.
allowed-tools: Bash(uv run python scripts/observe_run.py:*), Bash(uv run python scripts/observe_trace.py:*), Read, Grep
---

# Observe Trace

Answer questions about research runs with the two inspection tools below. Their output is bounded, so the context never fills with megabytes of trace JSON or log lines.

## Pick the source

| You have | Use | Works offline |
| :--- | :--- | :--- |
| run id / base id / prefix, candidate id, hypothesis id, run log | `scripts/observe_run.py` (DB + log) | yes |
| Langfuse Trace ID (32 hex) or Observation ID (16 hex) | `scripts/observe_trace.py` (Langfuse API) | no |
| run id, to list its Langfuse cycle traces | `scripts/observe_trace.py <run_id> --session` | no |

Default to `observe_run.py`. Use `observe_trace.py` only for a trace or observation ID, or for LLM prompt/completion text (which only Langfuse stores). If `observe_trace.py` reports missing credentials or a network error, Langfuse is unavailable: switch to `observe_run.py` and say so.

## Workflow

1. **Health of a live run** — `uv run python scripts/observe_run.py log .local/runNN.log` gives signal counts (IS passes, slot limit, 429, LLM disconnects, hypothesis budget, tracebacks, `database is locked`), the refinement funnel (proposed / accepted / repaired / invalid / duplicate / off-lineage, with the most common first invalid error), optimizer step totals (proposed / gate-rejected / simulated) and the last progress lines. Find the running log with `ls -t .local/run*.log | head -1`.
2. **Run overview** — `observe_run.py runs` lists recent runs, with parallel lanes (`-laneN`) grouped under their base id. Then `observe_run.py summary <run>` shows counts, Sharpe distribution, rejection reasons, decision reasons, experiments per hypothesis, IS passes and top candidates. A base id or unique prefix covers every lane.
3. **Isolate** — `observe_run.py candidate <candidate_id>` shows the expression, each simulation (settings, metrics, alpha id, error code), the verdict and any submissions. `observe_run.py hypothesis <hypothesis_id>` shows the chain of unique experiments with best Sharpe and the median Sharpe change between consecutive experiments.
4. **Prompts and causality (Langfuse only)** — a run is one Langfuse *session*: each harvest cycle is its own `worldquant.iteration` trace and the run ends with a `worldquant.run_summary` trace (ADR-222). `observe_trace.py <run_id> --session` lists them (lane run ids resolve to the base run) with each cycle's outcome line; pick a trace, then run `observe_trace.py <TRACE_ID> --summary`, `--errors` (WARNING/ERROR observations only), `--tree --depth 2`, `--candidate <id>`, `--llm [--filter-name X]`. Use `<OBS_ID> --prompt` / `--output-only` for the exact LLM exchange, and `--ancestors` / `--children` for causality.
   - Observation names are fixed (`wq.simulate`, `eval.candidate`, `optimizer.step`, `optimizer.variant`, `robustness.test`, `cycle-N`, `cartographer.tool.<tool>`, `llm:<Task>`); the candidate id is in metadata and in the `statusMessage` the tree prints. Rejections are `WARNING`, failed simulations `ERROR`, cache hits `DEBUG`. Optimizer scores carry the `optimizer.` prefix; main evaluation scores are bare (`sharpe_ratio`, `evaluation_verdict`, ...). Traces before ADR-222 use id-carrying names (`simulate_alpha:<id>`); the tool reads both.

Add `--json` to any `observe_run.py` command for structured output with the same bounds. Never use `observe_trace.py --json`: it dumps the raw trace, so redirect it to a file under `.local/` if you need it.

## Reporting rules

- Report the full metric set from the tool output (Sharpe, Fitness, Turnover, Returns, Drawdown, Margin) and every rejection reason, not just the best row. Give distributions for populations.
- Thresholds come from the active `EvaluationPolicy` (shown in rejection reasons such as `THRESHOLD_FAILED:sharpe`); do not quote remembered numbers as the policy.
- An alpha counts as submitted only with an external alpha ID that is listed in OS. Never call an IS pass "submitted" or "ready".
- A pass with no self-correlation is `UNAVAILABLE`, not clean. `self_correlation_source=LOCAL` is the local estimate (daily-PnL correlation with stored OS alphas over the trailing 4 years; matched `/check` within 0.0011 on three alphas); `PLATFORM` is the platform verdict. `sibling_support=0` on a pass means no sibling experiment backs it; flag it as likely selection noise.
- Quote the command you ran when you cite a number.
- During a running cycle the DB lags the log (results are persisted at cycle end): take live IS passes from `observe_run.py log`, not from `summary`.
- For an IS pass, read the platform checks with `uv run python main.py check-submit <alpha_id>` (calls `/check`, never submits) to get `SELF_CORRELATION` and `UNITS` before reporting it.

## References

- [references/data_model.md](references/data_model.md) — tables, IDs, event and reason codes, and known data quirks (read before writing ad-hoc SQL).
- [references/trace_patterns.md](references/trace_patterns.md) — recurring failure patterns: symptom, tool command to confirm it, and what to check next.

## Maintaining the tools

The tools are project scripts. Change them like code: add or adjust a view in `scripts/observe_run.py` or `scripts/observe_trace.py`, cover it in `tests/unit/test_observe_run_script.py` / `tests/unit/test_observe_trace_script.py`, update the command list here and in `scripts/index.md`. Keep every view bounded: clip strings, cap lists, and never print cookies or raw platform payloads.
