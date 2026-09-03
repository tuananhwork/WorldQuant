# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Repository status

- This is a Python 3.14 project managed with `uv` (`pyproject.toml` and `.python-version`).
- The implementation contains the contract-first autonomous vertical slice under `src/brain_research/` and acceptance/unit tests under `tests/`.
- `main.py` is the active local CLI (`doctor`, `run`, pause/resume, reports and controls). Live WorldQuant Submit remains gated because the write contract is still unverified.
- `.claude/` contains the vendored ECC agent/skill/plugin surface. It is repository tooling, not application code; broad commands such as `ruff check .` currently inspect it too.

## Development commands

Run commands from the repository root. Use the project-managed interpreter through `uv run` rather than relying on a system Python.

```bash
# Install/synchronize dependencies after changing pyproject.toml
uv sync --frozen --extra dev

# Check the selected interpreter and run the current entry point
uv run python --version
uv run python main.py

# Run fast unit tests (excluding slow)
uv run pytest tests/unit -m "not slow" -q

# Run the full test suite in parallel
uv run pytest -n auto -q

# Run the full test suite sequentially
uv run pytest -q

# Run one test file, one class, or one test function
uv run pytest tests/path/to/test_file.py -q
uv run pytest tests/path/to/test_file.py::TestClass::test_name -q
uv run pytest tests/path/to/test_file.py::test_name -q

# Coverage
uv run pytest --cov=src --cov-report=term-missing

# Type checking
uv run mypy src/brain_research

# Lint
uv run ruff check .
# Application-only linting while .claude/ tooling remains in the tree
uv run ruff check src tests main.py

# Syntax check
uv run python -m compileall -q src tests main.py
```

Current baseline observations:

- `uv run pytest -q` runs the local contract/acceptance suite; the current
  development extra declares pytest, Ruff and mypy in `pyproject.toml`.
- `uv run ruff check .` reports existing violations in `.claude/skills/continuous-learning-v2/scripts/`; do not modify vendored ECC files merely to make the repository-wide check green.
- Application checks should target `src`, `tests` and the active root `main.py` CLI.

The project rules also describe these checks for the planned application and container runtime; use them only after the corresponding files/services exist:

```bash
docker compose config --quiet
docker compose up --build -d
docker compose exec -T api uv run alembic current
docker compose exec -T api uv run python -m compileall -q src
curl -fsS http://127.0.0.1:8000/healthz
curl -fsS http://127.0.0.1:8000/readyz
```

The production image intentionally omits development tools; run pytest, Ruff
and mypy from the host environment after `uv sync --frozen --extra dev`.

## Intended architecture

The repository is planned as a local, Docker-first WorldQuant BRAIN autonomous alpha research system. The target architecture is specified in:

- `docs/prds/worldquant-brain-alpha.md` — product scope, safety boundaries, state flow, and runtime contracts.
- `docs/plans/worldquant-brain-alpha.md` — implementation phases, target tree, gates, acceptance criteria, and verification commands.
- `docs/worldquant_api/worldquant-brain-ui-api.md` — read-only UI/network observations; this is not a public or stable write-API contract.

The planned application layout is `src/brain_research/` with these boundaries:

The current implementation includes source collection with an allowlist and
snapshot artifacts, structured LLM generation, catalog-bound expression
validation, evaluation policy, browser-use simulation/reconciliation, durable
projection/checkpointing, API/CLI controls and submission preflight. Real
WorldQuant Submit is still policy-gated because its account/UI write contract
has not been verified.

- **Supervisor / LangGraph** orchestrates typed state through policy loading, catalog loading, research, expression generation, static validation, deduplication, browser simulation, evaluation, preflight, submission, reconciliation, and persistence.
- **Research Agent** collects allowlisted sources and emits cited, timestamped research packets with leakage/look-ahead metadata. It must not submit or call browser write tools.
- **Alpha Agent** turns research packets into hypotheses and expressions, resolves account field/operator catalogs, performs AST/static validation, and fingerprints candidates for deduplication.
- **Brain Browser Agent** owns the Chrome/CDP adapter, catalog reading, simulation, result extraction, and (only after gates) submission. Browser actions require state verification and reconciliation rather than blind retries.
- **Evaluation Agent** scores simulation evidence against versioned policy and records rejection or review reasons. Static validity is not performance evidence.
- **Persistence / evidence** uses PostgreSQL for durable checkpoints, leases, experiment history, idempotency records, and append-only audit events; artifacts retain source, prompt/model, expression, settings, result, and policy hashes.

The graph must distinguish `SIMULATED`, `REAL`, and `UNKNOWN_EXTERNAL_RESULT`, and must stop or require review for blocked/auth-required/rate-limited/ambiguous states. Autonomous submission is opt-in (`AUTONOMOUS_SUBMIT_ENABLED=true`) and remains disabled until the documented gates pass. Do not bypass CAPTCHA, MFA, consent, rate limits, or anti-bot controls.

External integration assumptions are intentionally provisional: the local
OpenAI-compatible `cli-proxy-api` is wired through `.env` and verified by a
structured smoke call, while the WorldQuant Submit route remains an
unverified write contract. Validate permissions, quotas and schemas before
enabling browser automation or external writes.

## Documentation conventions

`docs/dev_rules/AI_DOCUMENT_RULES.md` is authoritative for AI-generated project documents:

- Write PRDs, plans, specifications, research reports, decisions, runbooks, and reports in Vietnamese.
- Put each document directly under the matching type directory (`docs/prds/`, `plans/`, `specs/`, `research/`, `decisions/`, `runbooks/`, `reports/`, or `dev_rules/`); do not create project- or agent-named document folders.
- New documents require status, update date, objective, references, assumptions, open questions, author/agent, and a short change log. Technical documents should also state scope and contracts or acceptance criteria when applicable.
- Every major architecture or operating decision must be recorded in a new file under `docs/decisions/<slug>.md`, and its timeline entry must be updated in the index file `docs/decisions/README.md`.
- Separate verified facts, assumptions, proposals, decisions, and open questions. Keep source URI, publication/retrieval/as-of dates, and snapshot hashes for research claims used in alpha generation.
- Do not place credentials, cookies, tokens, passwords, or unredacted personal data in code, logs, prompts, screenshots, artifacts, or documentation.

For branching, commit format, and synchronization commands, follow `docs/dev_rules/GIT.md`. Keep changes focused and update the PRD before changing the plan when product scope changes.
