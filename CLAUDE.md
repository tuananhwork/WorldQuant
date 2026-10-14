# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Repository status

- **Python & Packaging**: Python 3.14 project managed with `uv` (`pyproject.toml` and `.python-version`).
- **Core Application**: Autonomous alpha research platform under `src/brain_research/` orchestrated via LangGraph DAG (22 nodes), FastAPI control plane, and dual SQLite/PostgreSQL persistence.
- **Frontend Dashboard**: [DEPRECATED] Web UI under `ui/` is deprecated. Development is 100% focused on the core alpha research platform under `src/brain_research/`.
- **Command-Line Interface**: `main.py` provides complete local management (`doctor`, `run`, `worker`, `emergency-stop`, `clear-emergency-stop`, `pause`, `resume`, `report`, `export-report`, `status`, `queue`, `approve-policy`, `approve-submit`, `check-submit`, `probe`, `catalog`, `prune-checkpoints`, `prune-orphaned-experiments`).
- **Safety Gates**: Real WorldQuant Submit is strictly policy-gated (`WQB_AUTONOMOUS_SUBMIT_ENABLED=false` by default, requiring explicit verification and quota).
- **ECC Tooling**: `.claude/` contains the vendored Everything Claude Code (ECC) agent/skill/plugin surface (`v2.2.0`). It is excluded from linting in `pyproject.toml` (`extend-exclude = [".claude"]`). Do not modify vendored ECC files.

## Development commands

Run commands from the repository root using the project-managed interpreter through `uv run`.

### Core application & checks
```bash
# Install and synchronize dependencies
uv sync --frozen --extra dev

# Run fast unit tests (excluding slow tests)
uv run pytest tests/unit -m "not slow" -q

# Run the complete test suite
uv run pytest -q

# Test with coverage (minimum 80% threshold target)
uv run pytest --cov=src --cov-report=term-missing

# Linting (repository-wide, .claude is automatically excluded)
uv run ruff check .
# Or target application files explicitly
uv run ruff check src tests main.py

# Strict type checking
uv run mypy src/brain_research main.py

# Syntax check
uv run python -m compileall -q src tests main.py
```

### CLI operations
```bash
# System diagnostics and research runs
uv run python main.py doctor
uv run python main.py run --loop --max-iterations 10
RESEARCH_LOOP_ENABLED=true uv run python main.py worker

# Circuit breaker & pause controls
uv run python main.py emergency-stop
uv run python main.py clear-emergency-stop
uv run python main.py pause
uv run python main.py resume

# Reports, queue & status
uv run python main.py status
uv run python main.py queue --run-id <run-id>
uv run python main.py report --run-id <run-id>
uv run python main.py export-report --run-id <run-id> --output <path>

# Policy and submission approvals (safety gates)
uv run python main.py approve-policy --confirm
uv run python main.py approve-submit <alpha-id>
uv run python main.py check-submit <alpha-id>

# Contract probes & catalog synchronization
uv run python main.py probe --live
uv run python main.py catalog check --check-operators
uv run python main.py catalog sync --delay 2.1
uv run python main.py catalog sync --operators-only
uv run python main.py catalog sync --force-operators

# Maintenance
uv run python main.py prune-checkpoints --older-than-days 7
uv run python main.py prune-orphaned-experiments --dry-run
uv run python main.py prune-orphaned-experiments --confirm
```

### Web Dashboard & Docker
```bash
# FastAPI backend & UI
uv run uvicorn brain_research.api:app --reload
cd ui && npm install && npm run build && cd ..

# Docker PostgreSQL + API
docker compose up --build -d
docker compose ps
curl -fsS http://127.0.0.1:8000/healthz
curl -fsS http://127.0.0.1:8000/readyz
uv run alembic upgrade head
```

## Core Engineering Rules & Pointers

All engineering activities must adhere strictly to canonical standards under `docs/dev_rules/`:

1. **Agent Behavior & Protocol (`docs/dev_rules/CLAUDE.md`)**:
   - *Think before coding*: Explicit assumptions, surgical changes, no speculative abstractions.
   - *Docs-first mandatory gate*: For any non-trivial change, write Vietnamese doc under `docs/` first (`docs/plans/`, `docs/specs/`, `docs/prds/`, or decision record).
   - *Subagent delegation & independent audit*: Delegate with isolated scopes; conduct independent audit before declaring completion.
   - *Evidence-based conclusion*: Report concrete paths/lines, commands, exit codes, and test outputs.
   - *Scripts*: Reusable in `scripts/` (index in `scripts/index.md`); ad-hoc in `.local/` (clean up immediately).

2. **Test-Driven Development (TDD)**:
   - Mandatory Red-Green-Refactor cycle. Minimum 80% test coverage target.
   - Never weaken assertions to force tests to pass; fix underlying implementation.

3. **Live Submission Standard & Metrics Reporting**:
   - *Real WQ Brain submission only*: Local mock/simulation pass is NEVER a completed submission. Success requires external alpha ID and OS listing on platform.
   - *Full-spectrum metrics*: Report Sharpe, Fitness, Turnover, Margin, Drawdown, Returns, and failing checks objectively. Anti-hyperbole standard.

4. **Observability & Trace Auditing**:
   - Langfuse REST API first: Always query `GET /api/public/traces/{id}` or `observations/{id}` using `.env` credentials. Never dump raw megabyte logs.

5. **LLM Prompt Architecture (`docs/dev_rules/LLM_PROMPT_RULES.md`)**:
   - 100% Pure Standard English across all prompts, feedback, and cues.
   - Zero sample alpha hardcoding and zero prompt priming.
   - Generic creative exploration; dynamic policy thresholds and catalog metadata injection.

6. **LLM Schema Architecture (`docs/dev_rules/LLM_SCHEMA_RULES.md`)**:
   - Dual typed contracts: Every task defines `InputT` and `OutputT` inheriting `StrictContractModel`.
   - Domain isolation: Keep `domain/models.py` clean; place LLM tasks in `src/brain_research/llm_contracts/`.
   - Pydantic-driven tools: Define tools via `BaseTool` with typed argument validation. No raw JSON schema dicts.
   - Standard client protocol: Eliminate `is_mock_obj` introspection hacks in production code.

7. **Documentation Conventions & Decision Records (`docs/dev_rules/AI_DOCUMENT_RULES.md`)**:
   - PRDs, plans, specs, reports, decisions written in Vietnamese under matching `docs/` directory.
   - Every architectural or operating decision must be recorded as `docs/decisions/<id>-<kebab-case-slug>.md` where `<id> = max(existing) + 1`, and indexed in `docs/decisions/README.md`.

8. **Codebase Design & Architectural Constraints (`docs/dev_rules/CODEBASE_DESIGN_RULES.md`)**:
   - *Deep Modules over Shallow Modules*: Small, typed interfaces hiding large implementations. High leverage for callers, strict locality for maintainers.
   - *No Parameter Sprawl*: Methods with > 3 parameters must be packaged into an immutable `StrictContractModel` DTO (e.g. `GenerationRequest`, `RefinementInput`).
   - *The Deletion Test*: Domain application services (`application/decision_service.py`, `application/generation/`, `domain/ast/`) must operate 100% independently of LangGraph.
   - *Thin Graph Nodes*: Every node in `graph/nodes/` must be <= 100 lines, wrapped with `@typed_node`. No raw business logic or PnL heuristics inside node functions.
   - *Pure LLM Sovereignty & Fail-Closed (ADR-212)*: Never mutate LLM-generated ASTs with rule-based Python (`auto_patch_*`, `auto_prune_*`) or fallback to template expressions (`_catalog_fallback_expressions`) when LLM fails after retries. Validate statically via `ExpressionStabilizer.validate_and_diagnose()` (max group depth <= 2, safe denominators, AST depth <= 8) and feed diagnostics into `execute_with_reprompt`.
   - *The Two-Adapter Rule*: Never introduce an abstraction seam unless at least 2 concrete adapters satisfy it.
   - *The Zero-Residue Purge Mandate*: When an ADR orders deprecation or purging, delete at the root. Prohibit compatibility shims, legacy test stubs, ghost parameters, or silent defensive fallbacks. Enforce zero-hit grep audit on `src/`.

9. **Code Comment & Graph Code Rules (`docs/dev_rules/CODE_COMMENT_AND_GRAPH_RULES.md`)**:
   - *Mandatory across all edits*: Any implementation, bug fix, or refactoring touching code (`src/brain_research/`) MUST adhere strictly to these rules.
   - *Module Flow Map*: Every node or application service file must begin with an ASCII flow map docstring.
   - *5-Field Node Contract*: Every graph node must declare `[ROLE]`, `[INPUTS]`, `[DEEP DELEGATE]`, `[INVARIANTS]`, and `[EVENTS]`.
   - *Forensic Tagging*: Replace vague inline comments with standardized searchable anchors (`[GUARD:...]`, `[POLICY:...]`, `[FALLBACK:...]`, `[INVARIANT:...]`, `[CIRCUIT_BREAKER]`). No dead code or vague commentary.

10. **Testing Architecture & ADR Reconciliation (`docs/dev_rules/TESTING_RULES.md`)**:
    - *Black-Box over White-Box*: Test through public interfaces and immutable DTOs (`GenerationRequest`, `StrategicDecisionService`, `ExpressionStabilizer.validate_and_diagnose`). Never test or mock internal private `_*` functions.
    - *Semantic Invariants*: Test AST structure, JSON schemas, and mathematical invariants. Prohibit brittle prompt string matching (`len < 10500`) or conversational assertions.
    - *Atomic ADR Purge*: When an ADR supersedes or purges a module/concept, permanently delete (`git rm`) all test files dedicated to that dead concept. Prohibit tombstone tests (`assert not hasattr`).
    - *The Max-ADR Precedence Rule*: In test conflicts, $\max(\text{ADR ID})$ wins.
    - *Zero-Segfault Mandate*: LangGraph checkpoint tests must use `sqlite_saver` (with `PickleCheckpointSerializer`) or in-memory state. Never instantiate raw `SqliteSaver` on Python 3.14.

## Architecture & Codebase Map

- **Supervisor & LangGraph DAG (`src/brain_research/graph/`)**: Autonomous 22-node pipeline (`autonomous.py`), workflow builder (`workflow.py`), state model (`state.py`), modular nodes under `graph/nodes/` (cartography, hypothesis, expression, decision, simulation, persistence).
- **Specialized Agents (`src/brain_research/agents/`)**:
  - `research_agent.py`: Pure LLM quantitative ideation producing structured market anomalies and research packets (fail-closed on LLM failure).
  - `data_cartographer/`: Explores and maps catalog datafields to hypothesis concepts via autonomous tools.
  - `alpha/`: Modeler (FASTEXPR compilation, AST repair, mutation) and Strategist (reflection and disposition decisions).
  - `browser_agent.py`: Simulation polling, gated submission, post-action state verification.
  - `evaluation_agent.py`: Multi-metric evaluation against versioned policy.
- **Application Services (`src/brain_research/application/`)**: LLM client (`llm.py`), generator (`generation/`), optimizer (`optimizer.py`), analysis (`analysis.py`), robustness suite (`robustness.py`), tracing (`tracing.py`).
- **Domain Models & FastExpr (`src/brain_research/domain/`)**: Catalog models (`catalog_data.py`), AST parser, stabilizers and transformations (`ast/`), evaluation policy and core entities (`models.py`).
- **Persistence & API (`src/brain_research/persistence/`, `api.py`)**: SQLite/PostgreSQL checkpointing, SQLAlchemy 2.0 models, FastAPI routes, SSE telemetry.
