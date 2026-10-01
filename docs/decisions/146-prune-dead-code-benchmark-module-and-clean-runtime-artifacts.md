# Quyết định Kiến trúc 146: Khai tử Module Dead Code Benchmark (9,400+ dòng), Xóa bỏ Shims và Dọn dẹp Rác Runtime Artifacts

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-01  
**Tác giả / Agent:** Principal Quantitative Architect & Refactoring Engineer  
**Mục tiêu:** Tinh gọn toàn diện codebase sau giai đoạn tích hợp Live WorldQuant Brain:
1. Loại bỏ 9,434 dòng code không còn sử dụng của module `src/brain_research/benchmark/` (synthetic benchmark offline cũ đã được thay thế hoàn toàn bởi Direct API và Browser Adapter thực tế).
2. Xóa bỏ re-export shim rỗng `src/brain_research/ast/`.
3. Di dời hàm kiểm tra mẫu số an toàn `detect_unconstrained_denominators` về `src/brain_research/application/ast_validator.py`.
4. Dọn dẹp hơn 40 MB rác runtime, trace dumps và ad-hoc debug scripts trong `.local/` theo đúng quy chuẩn `CLAUDE.md`.
5. Bảo trì SQLite checkpoints và dọn dẹp các bản ghi thử nghiệm mồ côi trong database.

**Nguồn tham chiếu:**
- `docs/plans/2026-10-01-prune-dead-code-benchmark-module-and-clean-runtime-artifacts.md`
- `docs/decisions/140-prune-legacy-artifacts-and-optimize-test-suite.md`
- `CLAUDE.md`

**Phạm vi tác động:**
- `src/brain_research/benchmark/` (xóa 12 files)
- `src/brain_research/ast/` (xóa 2 files)
- `src/brain_research/application/ast_validator.py`
- `tests/unit/test_prompt_rules_and_context_compiler.py`
- `tests/unit/test_ast_validator.py`
- `.local/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

1. **Module Synthetic Benchmark cũ bị bỏ rơi:**
   - Trong giai đoạn đầu của dự án, `src/brain_research/benchmark/` được xây dựng để giả lập môi trường backtest PnL, metric scoring và agent ablation offline.
   - Khi hệ thống đã tích hợp chính thức với Direct API và Headless Chrome Browser Adapter của WorldQuant Brain, toàn bộ các test synthetic benchmark đã bị xóa tại ADR-140.
   - Toàn bộ 12 file mã nguồn với **9,434 dòng code** trong `benchmark/` trở thành dead code 100%, không hề được runtime (`main.py`, `api.py`, `graph/`, `agents/`, `persistence/`) gọi tới, làm chậm IDE, gây lãng phí dung lượng và phát sinh cảnh báo mypy không đáng có.
2. **Re-export Shim rỗng trong `src/brain_research/ast/`:**
   - `src/brain_research/ast/validator.py` chỉ làm nhiệm vụ import rồi re-export lại các hàm từ `src/brain_research/application/ast_validator.py`.
   - Không có mã nguồn sản phẩm nào sử dụng đường dẫn này.
3. **Tích tụ rác runtime trong `.local/`:**
   - Hơn 40 MB file trace dump Langfuse cũ (`trace_dump.json`, `trace_*.json`, `obs_*.json`), các file commit draft cũ và hơn 25 script ad-hoc tạm thời chưa được thu dọn theo đúng quy chuẩn `CLAUDE.md`.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Di dời hàm duy nhất còn dùng ra khỏi `benchmark/`:**
   - Chuyển `detect_unconstrained_denominators` và `SAFE_LARGE_CAP_DENOMINATORS` sang `src/brain_research/application/ast_validator.py`.
   - Cập nhật import trong `tests/unit/test_prompt_rules_and_context_compiler.py`.
2. **Khai tử toàn bộ `src/brain_research/benchmark/` (12 files, 9,434 dòng code):**
   - Xóa bỏ hoàn toàn: `adapter.py`, `agents.py`, `diagnosis.py`, `__init__.py`, `landscape.py`, `memory_protocol.py`, `metrics.py`, `orchestrator.py`, `protocol.py`, `report.py`, `runner.py`, `scenarios.py`, `verdict.py`.
3. **Khai tử re-export shim `src/brain_research/ast/` (2 files):**
   - Xóa bỏ `validator.py`, `__init__.py`. Chuyển test import trực tiếp từ `ast_validator.py`.
4. **Dọn sạch rác runtime & ad-hoc scripts trong `.local/`:**
   - Xóa bỏ toàn bộ trace dumps, script ad-hoc một lần, commit drafts cũ.
   - Giữ lại các file cấu hình đang dùng (`wqb_cookie_cache.txt`, `policy_approved`).
5. **Bảo trì cơ sở dữ liệu và bytecode:**
   - Chạy CLI `prune-checkpoints` và `prune-orphaned-experiments`.
   - Dọn sạch các file bytecode `.pyc` mồ côi.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Cắt giảm ngay lập tức **~9,500 dòng mã chết**, giúp codebase tinh gọn, tăng tốc độ phân tích tĩnh và type checking.
  - Giải phóng **~45 MB dung lượng ổ đĩa** tại thư mục `.local/`.
  - Loại bỏ hoàn toàn sự nhầm lẫn giữa synthetic benchmark cũ và luồng nghiên cứu tự hành live hiện tại.
- **Rủi ro:** Zero risk đối với runtime chính của WorldQuant Brain vì không có bất kỳ component nào trong pipeline phụ thuộc vào `benchmark/`.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. 100% unit tests (1,654 tests) và acceptance/integration tests đều PASS.
2. `uv run ruff check src tests main.py` đạt chuẩn 100%.
3. `uv run python -m compileall -q src tests main.py` biên dịch thành công 100%.
4. Thư mục `src/brain_research/benchmark/` và `src/brain_research/ast/` được xóa sạch.
5. Thư mục `.local/` được dọn sạch các file rác.
