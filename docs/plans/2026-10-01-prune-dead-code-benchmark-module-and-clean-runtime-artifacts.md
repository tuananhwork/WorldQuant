# Kế hoạch Tinh gọn Toàn diện: Khai tử Module Dead Code Benchmark (9,400+ dòng) và Dọn dẹp Rác Runtime Artifacts

- **Trạng thái:** APPROVED
- **Ngày cập nhật:** 2026-10-01
- **Tác giả / Agent:** Principal Quantitative Architect & Refactoring Engineer
- **Mục tiêu:**
  1. Loại bỏ triệt để hơn 9,400 dòng mã chết (dead code) của module `src/brain_research/benchmark/` (synthetic benchmark offline cũ đã được thay thế hoàn toàn bởi Direct API và Browser Adapter thực tế của WorldQuant Brain).
  2. Khai tử re-export shim rỗng `src/brain_research/ast/`.
  3. Dọn sạch hơn 40 MB rác runtime và ad-hoc scripts trong thư mục `.local/` theo đúng quy chuẩn `CLAUDE.md`.
  4. Thực hiện bảo trì định kỳ cơ sở dữ liệu (prune checkpoints và orphaned experiment records).
  5. Đảm bảo toàn bộ hệ thống đạt 100% GREEN (1,654 unit tests và toàn bộ acceptance/integration tests đều PASS).
- **Phạm vi tác động:**
  - `src/brain_research/benchmark/` (xóa 12 files)
  - `src/brain_research/ast/` (xóa 2 files)
  - `src/brain_research/application/ast_validator.py` (tiếp nhận hàm `detect_unconstrained_denominators`)
  - `tests/unit/test_prompt_rules_and_context_compiler.py` (cập nhật import)
  - `tests/unit/test_ast_validator.py` (tối ưu bỏ kiểm tra re-export shim)
  - `.local/` (xóa trace dumps, ad-hoc debug scripts, commit drafts)
- **Nguồn tham chiếu:**
  - `docs/decisions/140-prune-legacy-artifacts-and-optimize-test-suite.md`
  - `CLAUDE.md` (mục Maintenance CLI operations & Everything Claude Code guidelines)
  - Kỹ năng `/refactor-clean`
- **Assumptions & Safety Gates:**
  - Không xóa các file cấu hình quan trọng trong `.local/`: `wqb_cookie_cache.txt`, `policy_approved`.
  - Kiểm tra `git grep` toàn diện trước khi xóa bất kỳ file nào.
  - Chạy `uv run pytest` trước và sau mỗi bước xóa để đảm bảo zero regression.

---

## Các Bước Triển Khai Chi Tiết (Implementation Phases)

### Pha 1: Di dời hàm phụ thuộc duy nhất khỏi `benchmark/`
1. Chuyển hàm `detect_unconstrained_denominators` và tập `SAFE_LARGE_CAP_DENOMINATORS` từ `src/brain_research/benchmark/diagnosis.py` sang `src/brain_research/application/ast_validator.py`.
2. Cập nhật import trong `tests/unit/test_prompt_rules_and_context_compiler.py`.
3. Cập nhật `tests/unit/test_ast_validator.py` để import trực tiếp từ `brain_research.application.ast_validator`.
4. Chạy kiểm thử xác nhận PASS.

### Pha 2: Xóa bỏ 14 files Dead Code & Shim
1. Xóa toàn bộ 12 file trong `src/brain_research/benchmark/`:
   - `adapter.py`, `agents.py`, `diagnosis.py`, `__init__.py`, `landscape.py`, `memory_protocol.py`, `metrics.py`, `orchestrator.py`, `protocol.py`, `report.py`, `runner.py`, `scenarios.py`, `verdict.py`.
2. Xóa 2 file trong `src/brain_research/ast/`:
   - `validator.py`, `__init__.py`.
3. Chạy `uv run pytest` và `uv run ruff check` để nghiệm thu không có import gãy.

### Pha 3: Dọn dẹp rác runtime & ad-hoc scripts trong `.local/`
1. Xóa các file trace JSON nặng hàng chục MB:
   - `trace_dump.json`, `trace_c11ec7ff.json`, `trace_fa234ae6.json`, `trace_758cd666.json`, `trace_245fb2d9.json`, `trace_*.json`, `obs_*.json`, `all_obs_*.json`.
2. Xóa các ad-hoc single-use scripts cũ:
   - `check_*.py`, `inspect_*.py`, `print_*.py`, `fetch_*.py`, `parse_generations.py`, `test_route_dedupe.py`.
3. Xóa các file commit draft và text dump cũ:
   - `commit_msg_*.txt`, `steps_1_to_6_full.txt`, `pure_llm_audit_report.md`.
4. Xóa các file báo cáo thử nghiệm cũ:
   - `report_run_*.json`, `run-*-audit-evidence.json`, `submittable_report.json`, `new_run_submittable_report.json`.

### Pha 4: Bảo trì Database & Clean Bytecode
1. Chạy CLI prune SQLite checkpoints:
   `uv run python main.py prune-checkpoints --older-than-days 7`
2. Chạy CLI purge orphaned experiments:
   `uv run python main.py prune-orphaned-experiments --confirm`
3. Xóa sạch các file `.pyc` mồ côi trong `tests/**/__pycache__`.

### Pha 5: Kiểm chứng tổng thể & Lập ADR-146
1. Chạy toàn bộ unit test suite: `uv run pytest tests/unit -m "not slow" -q` (mục tiêu: 100% PASS).
2. Chạy acceptance & integration test suite: `uv run pytest tests/acceptance tests/integration -q` (mục tiêu: PASS).
3. Chạy linter & type checker: `uv run ruff check src tests main.py` và `uv run python -m compileall -q src tests main.py`.
4. Tạo `docs/decisions/146-prune-dead-code-benchmark-module-and-clean-runtime-artifacts.md` và ghi vào `docs/decisions/README.md`.
5. Đóng gói commit theo chuẩn Conventional Commits.
