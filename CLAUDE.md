# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Repository status

- **Python & Packaging**: Python 3.14 project managed with `uv` (`pyproject.toml` and `.python-version`).
- **Core Application**: Autonomous alpha research platform under `src/brain_research/` orchestrated via LangGraph DAG (23 nodes), FastAPI control plane, and dual SQLite/PostgreSQL persistence.
- **Frontend Dashboard**: [DEPRECATED] Web UI under `ui/` is deprecated. Development is 100% focused on the core alpha research platform under `src/brain_research/`.
- **Command-Line Interface**: `main.py` provides complete local management (`doctor`, `run`, `research-lab`, `worker`, `probe`, `emergency-stop`, `clear-emergency-stop`, `pause`, `resume`, `approve-policy`, `approve-submit`, `check-submit`, `report`, `export-report`, `status`, `queue`, `harvested`, `sync-os-pnl`, `catalog`, `prune-checkpoints`, `prune-orphaned-experiments`).
- **Runtime knobs & operations**: defaults and monitoring (parallel lanes, simulation gate, hypothesis budget, LLM token budgets) are documented in `docs/ops/worldquant-brain-runtime.md`; keep it in sync when changing `config.py` defaults.
- **Safety Gates**: Real WorldQuant Submit is strictly policy-gated (`WQB_AUTONOMOUS_SUBMIT_ENABLED=false` by default, requiring explicit verification and quota).
- **ECC Tooling**: Cleaned and pruned. Only Python and core development tools are active in `.claude/`.

## Development commands

Run commands from the repository root using the project-managed interpreter through `uv run`.

### Core application & checks
```bash
# Fast unit tests
uv run pytest tests/unit -m "not slow" -q

# Strict type checking (MANDATORY before declaring fixes done)
uv run mypy src/brain_research main.py

# Linting
uv run ruff check src tests main.py

# Syntax check
uv run python -m compileall -q src tests main.py

# Mirror of the GitHub Actions checks; run before pushing (CI minutes are scarce)
scripts/ci_local.sh [--fast]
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
uv run python main.py harvested --refresh-self-correlation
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

### API & Docker
```bash
# FastAPI backend (the ui/ dashboard is deprecated and not built)
uv run uvicorn brain_research.api:app --reload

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
   - *Pragmatic execution*: Sửa lỗi & refactor tập trung dứt điểm bằng TDD và kiểm tra kiểu dữ liệu (`mypy`, `ruff`). Chỉ tạo tài liệu mới (`docs/plans/`, `docs/specs/`, ADR) cho các thay đổi kiến trúc lớn.
   - *Delegated authority*: Chủ dự án giao toàn quyền quyết định technical/architecture cho agent; chỉ hỏi về phạm vi, ưu tiên hoặc submit thật.
   - *Evidence-based conclusion*: Report concrete paths/lines, commands, exit codes, and test outputs.
   - *Scripts*: Reusable in `scripts/` (index in `scripts/index.md`); ad-hoc in `.local/` (clean up immediately).

2. **Strict Typing & Hallucination Prevention (`type-boundary-guard` skill - CRITICAL)**:
   - **Mandatory Skill**: Kích hoạt skill `type-boundary-guard` (`.claude/skills/type-boundary-guard/SKILL.md`) khi đọc/sửa mã nguồn.
   - **Type boundary discipline**: LangGraph `GraphState` là `TypedDict`. Domain entities (`AlphaCandidate`, `ResearchPacket`, `ResearchHypothesis`) là Pydantic `BaseModel`.
   - **No .get() on Pydantic**: Tuyệt đối không gọi `.get(...)` trên đối tượng Pydantic. Truy cập qua thuộc tính hoặc dùng `model_dump()`.
   - **Null safety**: Luôn kiểm tra `if candidate is not None:` trước khi truy cập `candidate.expression` hay `candidate.candidate_id`.
   - **Verify before import**: Trước khi sử dụng class, method hoặc field, kiểm tra định nghĩa gốc trong file nguồn bằng ripgrep hoặc read tool. Không suy đoán thuộc tính.
   - **Mandatory Mypy check**: Mọi thay đổi mã nguồn phải chạy `uv run mypy src/brain_research main.py`.

3. **Test-Driven Development & Python 3.14 Safety (`py314-safe-tdd` skill)**:
   - **Mandatory Skill**: Kích hoạt skill `py314-safe-tdd` (`.claude/skills/py314-safe-tdd/SKILL.md`) khi viết hoặc sửa tests.
   - **Zero-Segfault Mandate**: LangGraph checkpoint tests phải dùng `sqlite_saver` (với `PickleCheckpointSerializer`) hoặc in-memory state (`MemorySaver`). Tuyệt đối không khởi tạo raw `SqliteSaver` trên Python 3.14 vì gây crash Segmentation Fault.
   - **Black-box over White-box**: Test qua public interfaces và immutable DTOs (`GenerationRequest`, `StrategicDecisionService`). Không test/mock hàm private `_*`.
   - **Semantic Invariants**: Test cấu trúc AST, JSON schemas và bất biến toán học. Không assert độ dài chuỗi prompt dễ vỡ.
   - **Fast Test Loop**: chạy file test liên quan trong vòng TDD; trước khi push chạy `uv run pytest tests/unit -m "not slow" -q -p no:cacheprovider` ở nền (~5–6 phút). Target tối thiểu 80% coverage. Không làm suy yếu assertion.

4. **Live Submission Standard & Metrics Reporting**:
   - *Real WQ Brain submission only*: Local mock/simulation pass is NEVER a completed submission. Success requires external alpha ID and OS listing on platform.
   - *Full-spectrum metrics*: Report Sharpe, Fitness, Turnover, Margin, Drawdown, Returns, and failing checks objectively. Anti-hyperbole standard.

5. **Observability & Trace Auditing (`observe-trace` skill)**:
   - **Mandatory Skill & CLI**: Khi nhận Trace ID / Observation ID, run id, candidate id, hypothesis id hoặc được hỏi tiến độ/kết quả một run, kích hoạt skill `observe-trace`. Mặc định dùng `uv run python scripts/observe_run.py runs|summary|candidate|hypothesis|log` (DB + log, không cần Langfuse); chỉ dùng `scripts/observe_trace.py <ID> [--summary|--tree|--candidate|--errors|--obs|--ancestors]` hoặc `scripts/observe_trace.py <run_id> --session` (mỗi harvest cycle là một trace trong session của run, ADR-222) khi có Langfuse. Tuyệt đối không dump JSON thô hoặc quét log terminal gây tràn context token. Đọc hướng dẫn chi tiết tại `.claude/skills/observe-trace/SKILL.md`.

6. **LLM Prompt Architecture (`docs/dev_rules/LLM_PROMPT_RULES.md`)**:
   - 100% Pure Standard English across all prompts, feedback, and cues.
   - Zero sample alpha hardcoding and zero prompt priming.
   - Generic creative exploration; dynamic policy thresholds and catalog metadata injection.

7. **LLM Schema Architecture (`docs/dev_rules/LLM_SCHEMA_RULES.md`)**:
   - Dual typed contracts: Every task defines `InputT` and `OutputT` inheriting `StrictContractModel`.
   - Domain isolation: Keep `domain/models.py` clean; place LLM tasks in `src/brain_research/llm_contracts/`.
   - Pydantic-driven tools: Define tools via `BaseTool` with typed argument validation. No raw JSON schema dicts.

8. **Architecture Decisions (ADRs)**:
   - ADRs are strictly reserved for major architectural decisions (e.g. database change, state graph restructuring).
   - DO NOT create ADRs for everyday bug fixes or prompt tweaks.

9. **Codebase Design & Pragmatic Comments**:
   - *Deep Modules*: Small, typed interfaces hiding large implementations.
   - *Thin Graph Nodes*: The callable registered in `autonomous.py` only wires dependencies and delegates; large stages are method-objects split into phase modules, each file <= 800 lines (`CODEBASE_DESIGN_RULES.md` C3).
   - *Lane-safe shared state*: Research lanes run as threads in one process; process-wide caches, singletons and platform gates must be lock-protected (`CODEBASE_DESIGN_RULES.md` C6).
   - *No ceremonial boilerplate*: Không bắt buộc vẽ sơ đồ ASCII flow map cho các chỉnh sửa/fix bug cục bộ để tránh lãng phí output token. Dùng forensic tags (`[GUARD:...]`, `[POLICY:...]`) cho các logic chốt chặn phức tạp.

10. **Testing Architecture (`docs/dev_rules/TESTING_RULES.md`)**:
    - *Black-Box over White-Box*: Test through public interfaces and immutable DTOs (`GenerationRequest`, `StrategicDecisionService`, `ExpressionStabilizer.validate_and_diagnose`). Never test private `_*` functions.
    - *Semantic Invariants*: Test AST structure, JSON schemas, and mathematical invariants. Prohibit brittle prompt string matching.
    - *Zero-Segfault Mandate*: LangGraph checkpoint tests must use `sqlite_saver` (with `PickleCheckpointSerializer`) or in-memory state. Never instantiate raw `SqliteSaver` on Python 3.14.

## Architecture & Codebase Map

- **Supervisor & LangGraph DAG (`src/brain_research/graph/`)**: Autonomous 23-node pipeline compiled in `autonomous.py`; routing tables and routers in `autonomous_edges.py`; node implementations under `graph/nodes/`; strategic decision stage under `graph/decision/`; the minimal simulate→submit graph used by acceptance tests lives in `submission_workflow.py`. Large stages are method-objects split into an inheritance chain of phase modules (`*_base.py` declares the typed state, later modules add phase methods, the entry module holds `run`). The decision stage force-pivots a hypothesis after `research_hypothesis_max_experiments` failed experiments (ADR-221).
- **Run loop & parallel lanes (`application/service_run_loop.py`)**: `run_loop` fans out `research_parallel_lanes` independent loops (run ids `<run>-lane<N>`); every platform simulation passes the process-wide `shared_simulation_gate` (`adapters/direct_api/adapter_support.py`) sized by `wqb_platform_concurrent_simulations` (ADR-221).
- **Intent → field mapping is LLM-owned (ADR-220)**: `application/intent_grounding.py` + `llm_contracts/intent_grounding/` ground intents onto catalog fields (stored in `intent_field_hints`); `FieldIntentMapper` only validates; the cartographer declares `satisfies_intents`. Do not add static intent/field vocabularies.
- **Run state & events (`domain/run_state.py`, `domain/run_events.py`)**: `GraphState` (TypedDict) and `GraphStateModel` live in the domain layer so every layer can use them.
- **Specialized Agents (`src/brain_research/agents/`)**:
  - `research_agent.py`: Pure LLM quantitative ideation producing structured market anomalies and research packets (fail-closed on LLM failure).
  - `data_cartographer/`: Explores and maps catalog datafields to hypothesis concepts via autonomous tools.
  - `alpha/`: Modeler (FASTEXPR compilation, AST repair, LLM refinement; no rule-based mutation per ADR-219) and Strategist (reflection and disposition decisions).
  - `browser_agent.py`: Simulation polling, gated submission, post-action state verification.
  - `evaluation_agent.py`: Multi-metric evaluation against versioned policy.
- **Application Services (`src/brain_research/application/`)**: LLM client (`llm.py`), generator (`generation/`), optimizer (`optimizer*.py`), analysis (`analysis*.py`), robustness suite (`robustness.py`), tracing (`tracing*.py`), run service (`service*.py`, the only module that builds the graph).
- **Domain Models & FastExpr (`src/brain_research/domain/`)**: Core/research/execution models (`models_core.py`, `models_research.py`, `models_execution.py`), catalog tables (`catalog_*.py`), AST parser, stabilizers and transformations (`ast/`), evaluation policy.
- **Persistence & API (`src/brain_research/persistence/`, `api.py`)**: SQLite/PostgreSQL checkpointing, SQLAlchemy 2.0 models, FastAPI routes, SSE telemetry.
- **CLI (`src/brain_research/cli/`)**: One module per command group (`run_commands`, `control_commands`, `report_commands`, `catalog_commands`, `maintenance_commands`, `doctor_command`) composed by `cli/parser.py`; `main.py` is a thin entrypoint.
- **Layering (enforced by `tests/unit/test_architecture_layers.py`)**: `domain` and `llm_contracts` import no higher layer; `persistence` never imports `adapters`/`graph`/`agents`; `adapters` never import `graph`/`agents`; `application` does not import `graph` (except the composition root `service_run_once.py`).
