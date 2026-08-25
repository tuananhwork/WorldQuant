# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Repository status

- This is a Python 3.14 project managed with `uv` (`pyproject.toml` and `.python-version`).
- The implementation is currently a scaffold: `main.py` is empty, there is no `src/` package, and no `tests/` directory yet.
- `README.md` is currently empty. Treat the documents under `docs/` as the current product and operating specification, not as evidence that the planned runtime has already been implemented.
- `.claude/` contains the vendored ECC agent/skill/plugin surface. It is repository tooling, not application code; broad commands such as `ruff check .` currently inspect it too.

## Development commands

Run commands from the repository root. Use the project-managed interpreter through `uv run` rather than relying on a system Python.

```bash
# Install/synchronize dependencies after changing pyproject.toml
uv sync

# Check the selected interpreter and run the current entry point
uv run python --version
uv run python main.py

# Run the full test suite
uv run pytest -q

# Run one test file, one class, or one test function
uv run pytest tests/path/to/test_file.py -q
uv run pytest tests/path/to/test_file.py::TestClass::test_name -q
uv run pytest tests/path/to/test_file.py::test_name -q

# Coverage (once the src/ package and tests exist)
uv run pytest --cov=src --cov-report=term-missing

# Lint
uv run ruff check .
# Application-only linting while .claude/ tooling remains in the tree
uv run ruff check main.py

# Syntax check for the current scaffold
uv run python -m compileall -q main.py
# Once src/ exists:
uv run python -m compileall -q src
```

Current baseline observations:

- `uv run pytest -q` exits with code 5 because no tests are present.
- `uv run ruff check .` reports existing violations in `.claude/skills/continuous-learning-v2/scripts/`; do not modify vendored ECC files merely to make the repository-wide check green.
- `uv run python -m compileall -q main.py` succeeds.

The project rules also describe these checks for the planned application and container runtime; use them only after the corresponding files/services exist:

```bash
docker compose config --quiet
docker compose run --rm api alembic upgrade head
docker compose run --rm api pytest -q
docker compose run --rm api ruff check .
docker compose run --rm api python -m compileall -q src
```

Formatting, typing, and security review conventions are documented in the project-local ECC Python rules and `/python-review`; no formatter, type-checker, or test dependency is declared in the current `pyproject.toml`, so verify tool availability before treating those checks as configured CI.

## Intended architecture

The repository is planned as a local, Docker-first WorldQuant BRAIN autonomous alpha research system. The target architecture is specified in:

- `docs/prds/worldquant-brain-alpha.md` — product scope, safety boundaries, state flow, and runtime contracts.
- `docs/plans/worldquant-brain-alpha.md` — implementation phases, target tree, gates, acceptance criteria, and verification commands.
- `docs/worldquant_api/worldquant-brain-ui-api.md` — read-only UI/network observations; this is not a public or stable write-API contract.

The planned application layout is `src/brain_research/` with these boundaries:

- **Supervisor / LangGraph** orchestrates typed state through policy loading, catalog loading, research, expression generation, static validation, deduplication, browser simulation, evaluation, preflight, submission, reconciliation, and persistence.
- **Research Agent** collects allowlisted sources and emits cited, timestamped research packets with leakage/look-ahead metadata. It must not submit or call browser write tools.
- **Alpha Agent** turns research packets into hypotheses and expressions, resolves account field/operator catalogs, performs AST/static validation, and fingerprints candidates for deduplication.
- **Brain Browser Agent** owns the Chrome/CDP adapter, catalog reading, simulation, result extraction, and (only after gates) submission. Browser actions require state verification and reconciliation rather than blind retries.
- **Evaluation Agent** scores simulation evidence against versioned policy and records rejection or review reasons. Static validity is not performance evidence.
- **Persistence / evidence** uses PostgreSQL for durable checkpoints, leases, experiment history, idempotency records, and append-only audit events; artifacts retain source, prompt/model, expression, settings, result, and policy hashes.

The graph must distinguish `SIMULATED`, `REAL`, and `UNKNOWN_EXTERNAL_RESULT`, and must stop or require review for blocked/auth-required/rate-limited/ambiguous states. Autonomous submission is opt-in (`AUTONOMOUS_SUBMIT_ENABLED=true`) and remains disabled until the documented gates pass. Do not bypass CAPTCHA, MFA, consent, rate limits, or anti-bot controls.

External integration assumptions are intentionally provisional: the PRD names an OpenAI-compatible local `cli-proxy-api` endpoint and a user-authorized Chrome/CDP profile, while the observed WorldQuant routes are read-only discovery data. Validate contracts, permissions, quotas, and schemas before implementing adapters.

## Documentation conventions

`docs/dev_rules/AI_DOCUMENT_RULES.md` is authoritative for AI-generated project documents:

- Write PRDs, plans, specifications, research reports, decisions, runbooks, and reports in Vietnamese.
- Put each document directly under the matching type directory (`docs/prds/`, `plans/`, `specs/`, `research/`, `decisions/`, `runbooks/`, `reports/`, or `dev_rules/`); do not create project- or agent-named document folders.
- New documents require status, update date, objective, references, assumptions, open questions, author/agent, and a short change log. Technical documents should also state scope and contracts or acceptance criteria when applicable.
- Separate verified facts, assumptions, proposals, decisions, and open questions. Keep source URI, publication/retrieval/as-of dates, and snapshot hashes for research claims used in alpha generation.
- Do not place credentials, cookies, tokens, passwords, or unredacted personal data in code, logs, prompts, screenshots, artifacts, or documentation.

For branching, commit format, and synchronization commands, follow `docs/dev_rules/GIT.md`. Keep changes focused and update the PRD before changing the plan when product scope changes.
