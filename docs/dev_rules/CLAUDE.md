# CLAUDE.md — Agent Behavior Guidelines

Behavioral guidelines to reduce common LLM coding mistakes. Topic rules live in the dedicated files indexed in §6; this file does not restate them, so the two can never drift apart.

**Tradeoff:** These guidelines bias toward caution over speed. For trivial tasks, use judgment.

## 1. Think Before Coding

**Don't assume. Don't hide confusion. Surface tradeoffs.**

Before implementing:
- State your assumptions explicitly.
- If multiple interpretations exist, present them - don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- The project owner has delegated technical and architectural decisions to the agent: decide those yourself and report the choice. Ask only about scope, priorities, or anything that touches real money/quota/submission (live WQ Submit stays an owner decision).

## 2. Simplicity First

**Minimum code that solves the problem. Nothing speculative.**

- No features beyond what was asked.
- No abstractions for single-use code.
- No "flexibility" or "configurability" that wasn't requested.
- No error handling for impossible scenarios.
- If you write 200 lines and it could be 50, rewrite it.

Ask yourself: "Would a senior engineer say this is overcomplicated?" If yes, simplify.

## 3. Surgical Changes

**Touch only what you must. Clean up only your own mess.**

When editing existing code:
- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- If you notice unrelated dead code, mention it - don't delete it (unless the task is a dead-code purge, see `CODEBASE_DESIGN_RULES.md` C5).

When your changes create orphans:
- Remove imports/variables/functions that YOUR changes made unused.

The test: Every changed line should trace directly to the user's request.

## 4. Goal-Driven Execution

**Define success criteria. Loop until verified.**

Transform tasks into verifiable goals:
- "Add validation" → "Write tests for invalid inputs, then make them pass"
- "Fix the bug" → "Write a test that reproduces it, then make it pass"
- "Refactor X" → "Ensure tests pass before and after"

For multi-step tasks, state a brief plan:
```
1. [Step] → verify: [check]
2. [Step] → verify: [check]
```

## 5. Evidence, Docs & Scripts

- **Evidence-based reporting:** report the real command, exit code and output (`pytest`, `mypy`, `ruff`, live run logs). A failing or skipped check is reported as such.
- **Selective documentation:** new PRD/plan/ADR only for major features or architecture changes (`AI_DOCUMENT_RULES.md`). Bug fixes and local refactors are documented by the commit and its tests.
- **Scripts:** reusable CLIs in `scripts/` (registered in `scripts/index.md`); ad-hoc probes in `.local/`, deleted when the round ends.
- **Live submission standard:** only an alpha submitted on WorldQuant Brain with an external alpha ID and visible in OS tracking counts as submitted. Simulation passes, mocks and unit tests never do. Keep `SIMULATED`, `REAL` and `UNKNOWN_EXTERNAL_RESULT` distinct.
- **Full-spectrum metrics:** report Sharpe, Fitness, Turnover, Returns, Drawdown, Margin and every failing check (including `SELF_CORRELATION`, `CONCENTRATED_WEIGHT`, `LOW_SUB_UNIVERSE_SHARPE`). Never call a candidate that fails platform checks "successful" or "ready"; report failure distributions across batches, not only the best row.
- **Run and trace audit:** use the `observe-trace` skill: `uv run python scripts/observe_run.py runs|summary|candidate|hypothesis|log` (local DB and logs, always available) and `scripts/observe_trace.py <ID>` for Langfuse traces when Langfuse is configured. Never dump raw trace JSON or scan whole logs into context.

## 6. Topic Rule Index

| Topic | Canonical file |
| :--- | :--- |
| Architecture, layering, thin nodes, purge mandate, concurrency | `docs/dev_rules/CODEBASE_DESIGN_RULES.md` |
| Comments and forensic tags | `docs/dev_rules/CODE_COMMENT_AND_GRAPH_RULES.md` |
| Prompts (pure English, no sample alphas, dynamic policy/catalog) | `docs/dev_rules/LLM_PROMPT_RULES.md` |
| LLM contracts, tools, agentic tasks | `docs/dev_rules/LLM_SCHEMA_RULES.md` |
| Tests, ADR reconciliation, segfault-safe checkpoints | `docs/dev_rules/TESTING_RULES.md` |
| Documents, ADRs and their index | `docs/dev_rules/AI_DOCUMENT_RULES.md` |
| Git and branches | `docs/dev_rules/GIT.md` |

---

**These guidelines are working if:** fewer unnecessary changes in diffs, fewer rewrites due to overcomplication, and decisions are explained before implementation rather than after mistakes.
