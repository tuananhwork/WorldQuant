# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Repository status

- **Python & Packaging**: Python 3.14 project managed with `uv` (`pyproject.toml` and `.python-version`).
- **Core Application**: Autonomous alpha research platform under `src/brain_research/` orchestrated via LangGraph, FastAPI control plane, and dual SQLite/PostgreSQL persistence.
- **Frontend Dashboard**: Web UI built with Vite, React, TypeScript, and Tailwind CSS under `ui/`, served production-ready from `src/brain_research/ui_dist/`.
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
# Run system preflight diagnostics
uv run python main.py doctor

# Run single or loop research execution
uv run python main.py run --loop --max-iterations 10

# Run continuous background autonomous worker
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

# Maintenance: prune old SQLite checkpoints and vacuum
uv run python main.py prune-checkpoints --older-than-days 7

# Maintenance: purge orphaned experiment records from DB
uv run python main.py prune-orphaned-experiments --dry-run
uv run python main.py prune-orphaned-experiments --confirm
```

### Web Dashboard & API
```bash
# Start FastAPI backend & dashboard UI
uv run uvicorn brain_research.api:app --reload

# Build UI assets (Vite/React/Tailwind) into src/brain_research/ui_dist
cd ui && npm install && npm run build && cd ..
```

### Docker, PostgreSQL & Langfuse Observability
```bash
# Launch PostgreSQL and FastAPI API
docker compose up --build -d
docker compose ps

# Health & readiness checks
curl -fsS http://127.0.0.1:8000/healthz
curl -fsS http://127.0.0.1:8000/readyz

# Run Alembic database migrations
uv run alembic upgrade head

# Run autonomous worker container profile
RESEARCH_LOOP_ENABLED=true docker compose --profile worker up --build -d worker

# Optional: Launch Langfuse observability stack (ClickHouse, MinIO, Redis, Postgres, Langfuse UI)
docker compose -f docker-compose.langfuse.yml up -d
```

## ECC and TDD rules

### Everything Claude Code (ECC) guidelines

- **Tooling boundary**: `.claude/` contains the vendored ECC plugin/skills/agents ecosystem (`v2.2.0`). Treat it as external repository tooling. Never edit files in `.claude/` merely to satisfy linters.
- **Targeted validation**: Application checks must strictly target `src`, `tests`, and `main.py` (e.g. `uv run ruff check src tests main.py`).
- **Agent orchestration**: Apply specialized agent mindsets proactively:
  - Complex feature planning or refactoring: plan phases and risks before execution.
  - **Docs-first for non-trivial work**: before implementing a feature, cross-module change, contract/data change, refactor, security/safety change, or architectural/operational decision, create or update the appropriate Vietnamese document under `docs/` with scope, assumptions, dependencies, acceptance criteria, risks, and rollback/stop conditions.
  - **Delegate after documentation**: once the document exists, create one or more focused subagents according to feature size; give each an explicit non-overlapping scope, contract, tests, and handoff evidence.
  - **Audit before conclusion**: independently audit the implementation against the document, diff, acceptance criteria, tests, and security boundaries; resolve or report every finding.
  - **Evidence-based conclusion**: conclusions must cite exact paths/lines or diff summaries, commands, exit codes, and concrete test/lint/type-check results; do not make unsupported qualitative claims.
  - Architectural decisions: adhere to contracts and bounded vertical slices.
  - Quality and security checks: review diffs for vulnerabilities, boundary validation, and leaked secrets before committing.
  - For trivial changes, planning/delegation may be skipped, but a concrete verification check and evidence are still required.
  - See `docs/dev_rules/CLAUDE.md`, section 5, for the mandatory workflow and handoff record.
  - **Reusable scripts**: when writing reusable CLI utilities/scripts intended for repeated use, place them in `scripts/` and register them with a short description in `scripts/index.md`.
  - **Ad-hoc scripts**: save temporary/ad-hoc single-use scripts in `.local/`; clean them up immediately after the interaction round once no longer needed.
- **Core design principles**:
  - *Immutability*: Always create and return new objects or state structures; never mutate in-place parameters or shared state.
  - *Security-first*: Validate all inputs at domain boundaries, enforce rate limits/auth boundaries, and never hardcode secrets.
  - *Surgical execution*: Touch only what is strictly required to satisfy the goal; avoid speculative abstractions.
- **Workflow surface**: `skills/` is the canonical workflow surface; `commands/` is retained only for legacy compatibility.
- **LLM prompt architecture & de-biasing**: Adhere strictly to `docs/dev_rules/LLM_PROMPT_RULES.md`:
  - *100% Pure Standard English*: All prompts, feedback, cues, and directives must be in standard technical English (Vietnamese is strictly for human documentation, UI, and CLI logs).
  - *Zero Sample Alpha Hardcoding*: Never hardcode sample alpha formulas, formula examples, or prescriptive formula recipes in prompts.
  - *Generic & Creative Exploration*: Keep prompts generic, supplying grammar, operators, dynamically retrieved fields, and economic intuition without steering toward fixed archetypes.
  - *Dynamic Policy & Catalog*: Dynamically inject policy thresholds and catalog metadata; never hardcode magic numbers or static field lists.
  - *Objective Diagnostic Feedback*: Report quantitative observed vs threshold metrics and trade-offs without dictating specific formula fixes.

### Test-Driven Development (TDD) rules

- **Mandatory Red-Green-Refactor cycle**:
  1. **Red**: Write the test first before writing any implementation code. Run the test and verify it fails with the expected failure (`uv run pytest tests/path/to/test.py -q`).
  2. **Green**: Write the minimal application code in `src/` necessary to make the test pass.
  3. **Refactor**: Clean up and simplify the implementation, maintain immutability and readability, and verify all tests continue to pass.
- **Coverage standard**: Maintain >= 80% test coverage on application code (`uv run pytest --cov=src --cov-report=term-missing`).
- **Test layers and integrity**:
  - Separate unit tests (`tests/unit/`, marked for fast execution via `-m "not slow"`) from end-to-end/acceptance tests.
  - Never weaken, disable, or mock away failing assertions to force tests to pass; fix the underlying implementation unless the specification/contract has explicitly changed.
  - Explicitly verify external interaction boundaries: distinguish `SIMULATED`, `REAL`, and `UNKNOWN_EXTERNAL_RESULT`.

### Definition of Successful Submitted Alpha (Live WQ Brain Standard)

When the user requests to successfully create/submit an alpha ("tạo thành công submitted alpha", "nộp alpha thành công"):
- **Real Platform Submission & API Confirmation Required**: A local mock, unit test simulation, or fixture test pass is NEVER considered a completed submission. The alpha MUST be submitted successfully through the WorldQuant Brain Direct API / platform.
- **Authoritative Status on WQ Brain**: Success is ONLY established after confirming that the alpha has been received by WorldQuant Brain and is officially listed in the Out-of-Sample (OS) tracking state on `https://platform.worldquantbrain.com/alphas/submitted` (or verified via live API probe with a valid external WorldQuant alpha ID).
- **Strict Distinction between Simulation vs Real Submission**: Explicitly distinguish between local unit/integration simulation (`SIMULATED`) and live production submission (`REAL`). Never state or imply that an alpha has been submitted to WorldQuant unless real platform API evidence exists.

### Objective, Full-Spectrum Metrics Reporting (Anti-Hyperbole & No Cherry-Picking Standard)

When discussing, reporting, or auditing research runs, iterations, and simulated alpha candidates:
- **Full Spectrum Metrics Required**: The agent MUST report the complete, unvarnished quantitative truth across ALL relevant metrics and checks (`Sharpe`, `Fitness`, `Turnover`, `Returns`, `Drawdown`, `Margin`, `CONCENTRATED_WEIGHT`, `LOW_SUB_UNIVERSE_SHARPE`, `UNITS`, `SELF_CORRELATION`). Never cherry-pick 1 or 2 high numbers (e.g. citing only a high Sharpe) while glossing over failing checks.
- **Anti-Hyperbole & Strict Honesty**: Never praise or describe an alpha as "successful", "ready", "elite", or "top-tier" if it fails any platform checks (such as `CONCENTRATED_WEIGHT`, `LOW_FITNESS`, or `HIGH_TURNOVER`). Clearly label candidates that fail checks as non-submittable / needing remediation.
- **Population-Level Failure Transparency**: Explicitly report aggregate failure distributions across the simulation population (e.g., % of simulations failing `LOW_FITNESS`, % failing `CONCENTRATED_WEIGHT`, % with `UNITS` warnings) to give an accurate diagnosis of pipeline health.

### Standard for Trace & Observation Audit (Langfuse REST API First)

When auditing, debugging, or observing execution given a **Trace ID** or **Observation ID**:
- **Mandatory Langfuse REST API Over Raw Logs**: Never scan local text logs or terminal stdout to locate trace/observation details (logs lack trace indexing and are unpersisted by default). Query the Langfuse REST API directly using credentials and host loaded securely from `.env`:
  - Trace endpoint: `GET {LANGFUSE_HOST}/api/public/traces/{trace_id}`
  - Observation endpoint: `GET {LANGFUSE_HOST}/api/public/observations/{observation_id}`
  - Auth: HTTP Basic Auth with `base64("{LANGFUSE_PUBLIC_KEY}:{LANGFUSE_SECRET_KEY}")`. Never print, log, or leak secret keys to stdout.
- **Selective Observation Filtering (Prevent Context Overflow)**: Traces routinely produce 100+ observations and megabytes of JSON. Never dump raw trace payloads into agent context. Filter programmatically using Python:
  - `GENERATION`: Extract LLM prompts, completions, token usage, latency, and costs for target nodes (`llm:AlphaRefinementResponse`, `llm:GeneratedAlphaBatch`, `llm:ResearchHypothesisBatch`).
  - `SPAN` / `AGENT`: Filter by span name prefix:
    - `simulate_alpha:*`: Extract `input.expression`, `output.status`, `output.alpha_id`, and `output.metrics` (`sharpe`, `fitness`, `turnover`, `returns`, `drawdown`).
    - `evaluate_alpha:*`: Extract `output.passed` and `output.rejection_reasons`.
    - `optimizer:*`: Extract `optimizer:step:*` and `optimizer:variant:*` to inspect optimization mutations, variant evaluations, and score progressions.
- **Observation ID to Trace Traversal**: When given an isolated `Observation ID`, fetch `/api/public/observations/{obs_id}` first, inspect its payload, and extract `traceId` to expand the full execution context if needed.
- **Cross-Reference with Application Database (`data/brain-research.db`)**:
  - The Langfuse trace root metadata carries `run_id`. Use this `run_id` to query relational SQLite tables (`candidates`, `simulations`, `evaluations`, `audit_events`, `runs`) for cross-verification.
  - If given only a `run_id`, locate the associated `trace_id` inside `runs.state_json` -> `trace_context.trace_id`.

## Architecture & Codebase Map

The system is organized into modular vertical components under `src/brain_research/`:

- **Supervisor / LangGraph (`src/brain_research/graph/`)**: Orchestrates typed state through policy loading, catalog loading, research, expression generation, AST validation, deduplication, browser simulation, evaluation, preflight, submission, reconciliation, self-improving memory updates, and persistence.
- **Research Agent (`src/brain_research/agents/research_agent.py`)**: Ingests allowlisted external sources (arXiv, SEC, NBER, OECD, etc.), computes content hashes, validates look-ahead/leakage metadata, and produces cited research packets.
- **Alpha Agent (`src/brain_research/agents/alpha_agent.py`)**: Formulates investment hypotheses, maps field/operator catalogs, compiles AST FASTEXPR expressions, generates fingerprint hashes, and removes semantic duplicates.
- **Brain Browser Agent (`src/brain_research/agents/brain_browser_agent.py`)**: Manages headless Chrome/CDP adapters, handles simulation execution and polling, extracts simulation results, and performs gated submission with post-action state verification (distinguishes `SIMULATED`, `REAL`, and `UNKNOWN_EXTERNAL_RESULT`).
- **Evaluation Agent (`src/brain_research/agents/evaluation_agent.py`)**: Evaluates simulation metrics against versioned policy (Sharpe, fitness, turnover, portfolio correlation, train/test Sharpe gap) and logs audit rejection reasons.
- **Memory & Portfolio Management (`src/brain_research/benchmark/`, `src/brain_research/domain/`)**: Tracks long-term findings across research loops, monitors multi-alpha correlation, and updates adaptive prompt guidance.
- **Control Plane & Web UI (`src/brain_research/api.py`, `ui/`)**: FastAPI app delivering REST APIs, Server-Sent Events (SSE) live updates, DAG workflow visualization, candidate lineage tracing, telemetry, and manual override controls.
- **Persistence Layer (`src/brain_research/persistence/`)**: SQLAlchemy 2.0 models and migrations (`migrations/`), durable checkpointing with SQLite (`.local/checkpoints.sqlite`) or PostgreSQL, and append-only audit trail.
- **Observability (`src/brain_research/application/tracing.py`)**: Native Langfuse trace logging for all LLM calls, agent decisions, and tool executions.

## Safety & Operational Boundaries

- **Opt-in Autonomous Submission**: Autonomous submission is disabled by default (`WQB_AUTONOMOUS_SUBMIT_ENABLED=false`). It requires valid simulation evidence, evaluation approval, clear emergency stop, positive submission quota, and confirmed submission contract.
- **Anti-Bot & Auth Safeguards**: Never attempt to bypass CAPTCHA, MFA, user consent, rate limits, or anti-bot protections. If external state is ambiguous or authentication is required, halt execution and flag for human review.
- **Dual Circuit Breakers**:
  - `emergency-stop`: Immediate hard shutdown across all background and scheduled jobs.
  - `pause`: Soft pause preventing initiation of new external actions while allowing in-flight tasks to reconcile gracefully.

## Documentation conventions

`docs/dev_rules/AI_DOCUMENT_RULES.md` is authoritative for AI-generated project documents:

- Write PRDs, plans, specifications, research reports, decisions, runbooks, and reports in Vietnamese.
- Put each document directly under the matching type directory (`docs/prds/`, `plans/`, `specs/`, `research/`, `decisions/`, `runbooks/`, `reports/`, or `dev_rules/`); do not create project- or agent-named document folders.
- New documents require status, update date, objective, references, assumptions, open questions, author/agent, and a short change log. Technical documents should also state scope and contracts or acceptance criteria when applicable.
- Every major architecture or operating decision must be recorded in a new file under `docs/decisions/<id>-<kebab-case-slug>.md` (where `<id>` is a sequential integer, e.g. `62-...`), and its timeline row must be added into the table in `docs/decisions/README.md`.
- Separate verified facts, assumptions, proposals, decisions, and open questions. Keep source URI, publication/retrieval/as-of dates, and snapshot hashes for research claims used in alpha generation.
- Do not place credentials, cookies, tokens, passwords, or unredacted personal data in code, logs, prompts, screenshots, artifacts, or documentation.

For branching, commit format, and synchronization commands, follow `docs/dev_rules/GIT.md`. Keep changes focused and update the PRD before changing the plan when product scope changes.
