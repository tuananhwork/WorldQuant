# Project Agent Instructions — WorldQuant Brain Alpha Factory

Guidelines for AI coding assistants working in this repository.

## Core Principles

1. **Python 3.14 & Strict Typing** — Use modern Python features, strict type annotations, Pydantic v2 schemas for external contracts, and TypedDict for LangGraph state.
2. **Test-Driven Development (TDD)** — Always verify changes with unit tests. Run `uv run pytest tests/unit -m "not slow" -q`.
3. **No Hallucinations** — Always verify class names, functions, and file paths using ripgrep or reading the actual source files before writing code.
4. **Clean Seams & Low Complexity** — Keep the callables registered in the LangGraph DAG thin and delegating; split large stages into method-object phase modules (each file <= 800 lines, `docs/dev_rules/CODEBASE_DESIGN_RULES.md` C3); avoid speculative abstractions.
5. **Pragmatic Comments** — Write clear, useful docstrings and comments. Avoid ceremonial boilerplate, fake ASCII art, or decorative diagrams that waste model output tokens.
6. **Behavior-Based Tests** — Organize and name test files, test cases, and fixtures by reusable behavior or contract, never by a specific trace/run/observation ID. Turn incident reproductions into deterministic, minimal synthetic scenarios that assert the general invariant; keep incident IDs and investigation provenance in reports/evidence documents, not test names, docstrings, comments, or fixture identities. Tests of tracing itself may use synthetic trace IDs to verify tracing behavior.

## Available Specialized Roles

| Agent Role | Purpose | When to Use |
|------------|---------|-------------|
| `python-reviewer` | Python code review & typing check | After writing or modifying Python modules |
| `fastapi-reviewer` | FastAPI endpoints & schemas | API routes, SSE streaming, request/response models |
| `database-reviewer` | SQLAlchemy & persistence review | Relational schemas, migrations, checkpointing |
| `tdd-guide` | Test-driven development | Writing new tests, debugging regressions |
| `build-error-resolver` | Fix mypy/ruff/syntax errors | When type checks or tests fail |
| `architect` | System architecture review | Major refactoring, LangGraph DAG design |

## Quality Checklist Before Declaring Done

1. **Syntax & Lint:** `uv run ruff check src tests main.py` passes cleanly.
2. **Type Checking:** Verify types match without assuming non-existent attributes. Run `uv run mypy src/brain_research main.py`.
3. **Unit Tests:** Fast unit tests pass: `uv run pytest tests/unit -m "not slow" -q`.
4. **Clean Git Status:** Remove any temporary/scratch scripts created during debugging.
