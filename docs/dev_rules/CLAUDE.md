# CLAUDE.md

Behavioral guidelines to reduce common LLM coding mistakes. Merge with project-specific instructions as needed.

**Tradeoff:** These guidelines bias toward caution over speed. For trivial tasks, use judgment.

## 1. Think Before Coding

**Don't assume. Don't hide confusion. Surface tradeoffs.**

Before implementing:
- State your assumptions explicitly. If uncertain, ask.
- If multiple interpretations exist, present them - don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop. Name what's confusing. Ask.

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
- If you notice unrelated dead code, mention it - don't delete it.

When your changes create orphans:
- Remove imports/variables/functions that YOUR changes made unused.
- Don't remove pre-existing dead code unless asked.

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
3. [Step] → verify: [check]
```

Strong success criteria let you loop independently. Weak criteria ("make it work") require constant clarification.

## 5. Docs-First, Delegated Implementation, and Evidence

For any change that is not a trivial single-file change with no contract, architectural, security, or operational impact:

1. **Write the document first.** Create or update the appropriate Vietnamese document under `docs/` before changing implementation code (`docs/plans/`, `docs/specs/`, `docs/prds/`, or `docs/decisions/<id>-<kebab-case-slug>.md`). Document MUST state scope, assumptions, dependencies, acceptance criteria, risks, and rollback/stop conditions. Satisfy `docs/dev_rules/AI_DOCUMENT_RULES.md`.
2. **Delegate implementation.** Create one or more focused subagents with explicit non-overlapping scope, contract, files, tests, and handoff evidence.
3. **Audit before concluding.** Run an independent audit against document, diff, tests, security boundaries, and acceptance criteria.
4. **Conclude with concrete evidence.** Cite observable evidence: exact file paths/lines, commands run, exit codes, test counts/results, lint/type-check outputs. No unsupported qualitative claims.

### Scripts Management
- **Reusable CLI scripts**: Place inside `scripts/` and register in `scripts/index.md`.
- **Ad-hoc / temporary scripts**: Place inside `.local/` and clean up immediately after the round.

### Required handoff record
Every non-trivial completion must report: document path, subagent scopes/results, audit disposition, and concrete command/output evidence bundle.

## 6. LLM Prompt Architecture (Pure English & Zero Bias)

Adhere strictly to `docs/dev_rules/LLM_PROMPT_RULES.md`:
- **100% Pure Standard English**: All system/user prompts, diagnostic cues, and reflection directives must be technical English only (Vietnamese is strictly for `docs/`, UI, CLI logs).
- **Zero Sample Alpha Bias**: Never hardcode formula examples, templates, or paper formula patterns.
- **Generic Creative Exploration**: Supply grammar, operators, retrieved fields, and economic intuition without dictating archetypes.
- **Dynamic Policy & Catalog**: Never hardcode magic numbers; dynamically inject policy thresholds and catalog metadata.

## 7. LLM Schema Architecture (Typed Contracts & Domain Isolation)

Adhere strictly to `docs/dev_rules/LLM_SCHEMA_RULES.md`:
- **Dual Typed Contracts**: Every LLM task must define `InputT` and `OutputT` inheriting `StrictContractModel`. No raw `dict[str, Any]`.
- **Domain Isolation**: `domain/models.py` contains core domain entities only. All LLM DTOs and prompt tasks live under `src/brain_research/llm_contracts/<task>/`.
- **Pydantic-Driven Tools**: Define tools via `BaseTool[ArgsT, ReturnT]` with automatic argument validation. Never write raw JSON Schema dictionaries.
- **Agentic ReAct & LLM Tasks (Fail-Closed)**: Encapsulate tool loops in `BaseAgenticTask` with `max_turns`; enforce strict fail-closed termination after retry/reprompt exhaustion (no rule-based formula or template fallback).
- **Client Protocol**: Standardize on `LLMClientProtocol`. Prohibit `is_mock_obj` test inspection hacks in production code.

## 8. Definition of Successful Submitted Alpha (Live WQ Brain Standard)

- **Real Platform Submission & API Confirmation Required**: Local mock, simulation, or unit test pass is NEVER considered a completed submission. The alpha MUST be submitted via WorldQuant Brain Direct API / platform and listed in OS tracking state (`https://platform.worldquantbrain.com/alphas/submitted`).
- **Strict Distinction**: Explicitly distinguish `SIMULATED`, `REAL`, and `UNKNOWN_EXTERNAL_RESULT`.

## 9. Objective, Full-Spectrum Metrics Reporting

- **Full Spectrum Required**: Report complete unvarnished metrics across ALL checks (`Sharpe`, `Fitness`, `Turnover`, `Returns`, `Drawdown`, `Margin`, `CONCENTRATED_WEIGHT`, `LOW_SUB_UNIVERSE_SHARPE`, `UNITS`, `SELF_CORRELATION`). Never cherry-pick.
- **Anti-Hyperbole**: Never describe a candidate failing platform checks as "successful" or "ready".
- **Population Transparency**: Report aggregate failure distributions across simulation batches.

## 10. Standard for Trace & Observation Audit (Langfuse REST API First)

When auditing with **Trace ID** or **Observation ID**:
- **Langfuse REST API Over Raw Logs**: Query `GET {LANGFUSE_HOST}/api/public/traces/{trace_id}` and `observations/{observation_id}` with Basic Auth.
- **Selective Filtering**: Filter `GENERATION` (prompts, tokens, costs) and `SPAN` / `AGENT` prefixes (`simulate_alpha:*`, `evaluate_alpha:*`, `optimizer:*`).
- **Database Cross-Reference**: Correlate `run_id` and `trace_id` with relational tables in `data/brain-research.db`.

## 11. Codebase Design & Architectural Constraints (Deep Modules & Seams)

Adhere strictly to `docs/dev_rules/CODEBASE_DESIGN_RULES.md`:
- **Deep Modules**: High leverage for callers, strict locality for maintainers. Never expose internal helpers when a single cohesive facade can protect invariants.
- **No Parameter Sprawl**: Any service method receiving > 3 parameters must accept a single immutable `StrictContractModel` DTO (e.g., `GenerationRequest`, `RefinementInput`).
- **The Deletion Test**: Domain application services (`StrategicDecisionService`, `AlphaGenerator`, `ExpressionStabilizer`) must remain 100% executable and testable independently of LangGraph.
- **Thin Graph Nodes**: Keep graph nodes under 100 lines, wrapped with `@typed_node`. Prohibit business logic, AST mutations, or PnL heuristics inside node functions.
- **Pure LLM Sovereignty & Expression Diagnostics (ADR-212)**: Prohibit rule-based AST mutation on LLM formulas. Enforce mathematical invariants (`max group depth <= 2`, safe denominators, `AST depth <= 8`, field allowlist) via non-mutating `ExpressionStabilizer.validate_and_diagnose()` paired with `execute_with_reprompt`.
- **The Two-Adapter Rule**: Do not create speculative abstractions without at least two real adapters.
- **The Zero-Residue Purge Mandate**: When deprecating or purging an architectural concept (e.g. FactorTheme, mechanical optimizer), delete at the root. Prohibit compatibility shims, stubs for legacy tests, ghost parameters, or silent defensive fallbacks. Grep audit on `src/` must return 0 hits before completion.

## 12. Code Comment & Graph Code Rules (Agent-Navigable Codebase)

Adhere strictly to `docs/dev_rules/CODE_COMMENT_AND_GRAPH_RULES.md`:
- **Mandatory for any code touch**: Every implementation, bug fix, or refactoring touching `src/brain_research/` MUST apply these rules.
- **Module-Level Flow Map**: Every node and application service file must begin with an ASCII flow map docstring.
- **5-Field Node Contract**: Every node function must have a docstring declaring `[ROLE]`, `[INPUTS]`, `[DEEP DELEGATE]`, `[INVARIANTS]`, and `[EVENTS]`.
- **Forensic Tagging**: All inline comments for conditionals or boundaries must use standardized searchable tags (`[GUARD:...]`, `[POLICY:...]`, `[FALLBACK:...]`, `[INVARIANT:...]`, `[CIRCUIT_BREAKER]`). Prohibit dead code comments or vague notes.

## 13. Testing Architecture & ADR Reconciliation Protocol (`docs/dev_rules/TESTING_RULES.md`)

Adhere strictly to `docs/dev_rules/TESTING_RULES.md`:
- **Black-Box over White-Box**: Test via public interfaces and immutable DTOs (`GenerationRequest`, `RefinementInput`, `StrategicDecisionService`, `ExpressionStabilizer.validate_and_diagnose`). Never test or mock private `_*` internals.
- **Semantic Invariants over String Matching**: Test AST validity, JSON schemas, and mathematical bounds. Never assert on brittle prompt string lengths (`len < 10500`) or exact conversational wording.
- **Atomic ADR Delivery & Purge Mandate**: When an ADR supersedes or purges a module/concept, the author MUST permanently delete (`git rm`) all test files dedicated to that dead concept. Prohibit "tombstone tests" (`assert not hasattr`).
- **The Max-ADR Precedence Rule**: In test conflicts, $\max(\text{ADR ID})$ wins. Tests for older ADRs must yield to newer ADR decisions.
- **Zero-Segfault Checkpoint Mandate**: All LangGraph checkpoint tests MUST use `sqlite_saver` (with `PickleCheckpointSerializer`) or in-memory state. Never use raw `SqliteSaver` on Python 3.14.

---

**These guidelines are working if:** fewer unnecessary changes in diffs, fewer rewrites due to overcomplication, and clarifying questions come before implementation rather than after mistakes.
