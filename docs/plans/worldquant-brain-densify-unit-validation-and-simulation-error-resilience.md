# Kế hoạch Triển khai: Khắc phục Toán tử Densify, Phân loại Lỗi Simulation & Xử lý Graceful Orphaned Experiments

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-07  
**Mục tiêu:** Kế hoạch hành động chi tiết 4 pha để thực thi, kiểm thử (TDD) và nghiệm thu 3 hạng mục: (1) Chuẩn hóa toán tử 'densify', chỉ dẫn prompt và quy tắc kiểm tra AST Unit tĩnh; (2) Phân định chuẩn mã lỗi simulation (Server Error vs Network Timeout) giúp autonomous research loop vận hành thông suốt; (3) Khử warning spam khi nạp memory và cung cấp công cụ dọn dẹp cơ sở dữ liệu cho các bản ghi thực nghiệm mồ côi.  
**Nguồn tham chiếu:**
- `docs/specs/worldquant-brain-densify-unit-validation-and-simulation-error-resilience.md`
- `docs/decisions/worldquant-brain-densify-unit-validation-and-simulation-error-resilience.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
**Assumption:**
- Quá trình nâng cấp tuân thủ nghiêm ngặt quy trình TDD (Red -> Green -> Refactor) và duy trì test coverage >= 80%.
- Không làm suy yếu hoặc mock bỏ bất kỳ assertion an toàn nào của hệ thống.
**Câu hỏi mở:** Không có.  
**Người/agent tạo:** Lead Quantitative Architect (WorldQuant BRAIN Platform)  
**Change log:** 2026-09-07 — Lập kế hoạch triển khai chi tiết 4 pha thực thi.

---

## 1. Cấu trúc Các Pha Thực Hiện (Phases Roadmap)

1. **Pha 1: Chuẩn hóa Hợp đồng 'densify', Prompt Context & AST Unit Validation Rule**
   - `catalog_data.py`: Sửa signature `densify(group)`, example `densify(subindustry)`.
   - `context_compiler.py` / `generation.py`: Bổ sung chỉ dẫn `ts_backfill` / `group_backfill` cho fundamental data.
   - `alpha.py` / `unit_validation.py`: Thêm quy tắc AST Unit `SEMANTIC_DENSIFY_UNIT_MISMATCH`.

2. **Pha 2: Phân loại Lỗi Simulation & Nâng cao Tính Bền vững Vòng lặp (Resilience)**
   - `direct_api.py`: Xử lý `status in {'ERROR', 'FAILED'}` -> `FAILED` với chi tiết mã lỗi.
   - `autonomous.py`: `screening_simulate` / `browser_simulate` gán Candidate `REJECTED_EARLY`.
   - Giữ `RunStatus.RUNNING` để router chuyển tiếp mượt mà sang candidate tiếp theo.

3. **Pha 3: Graceful Memory Loading & Database Orphan Sanitizer Tool**
   - `runtime.py`: Khử warning spam trong `load_research_memory()`, gán `is_orphaned=True`.
   - `runtime.py`: Bổ sung phương thức `purge_orphaned_experiments()`.
   - `main.py`: Tích hợp lệnh CLI `main.py prune-orphaned-experiments`.

4. **Pha 4: Kiểm thử Toàn diện (TDD), Verification & Handoff Evidence**
   - Chạy Unit Test AST, Simulation Router và Orphan Cleanup.
   - Kiểm tra lint ruff, mypy type-check và toàn bộ test suite.

---

## 2. Chi tiết Từng Pha Thực Hiện

### Pha 1: Chuẩn hóa Hợp đồng 'densify', Prompt Context & AST Unit Rule
1. **Mục tiêu:** Đảm bảo toán tử `densify` chỉ chấp nhận biến phân nhóm (`Unit[Group:1]`) và từ chối biến ma trận liên tục ngay tại AST compiler.
2. **Các bước thực hiện:**
   - **Bước 1.1 (Red):** Viết unit test trong `tests/unit/test_unit_validation.py` hoặc `test_alpha_compiler.py`:
     - Test `validate("densify(pe)")` -> Bị từ chối với `SEMANTIC_DENSIFY_UNIT_MISMATCH`.
     - Test `validate("densify(fn_accrued_liab)")` -> Bị từ chối.
     - Test `validate("densify(subindustry)")` -> Thành công (`valid=True`).
     - Test `validate("ts_backfill(pe, 250)")` -> Thành công.
   - **Bước 1.2 (Green - Catalog):** Cập nhật metadata của `densify` trong `src/brain_research/domain/catalog_data.py`:
     - Đổi category thành `"Grouping"`.
     - Đổi signature thành `"densify(group)"`.
     - Đổi ví dụ thành `"densify(subindustry)"`.
     - Ghi chú rõ: Dùng `ts_backfill(x, d)` hoặc `group_backfill(x, group)` cho continuous matrices.
   - **Bước 1.3 (Green - AST Validator):** Trong `src/brain_research/domain/alpha.py` (hàm `_validate_cached`):
     - Thêm logic kiểm tra cho `densify`: Nếu đối số là field mà `data_type` không thuộc `{"group", "classification"}` và `unit` không chứa `"group"` và không nằm trong tập group allowlist (`subindustry`, `sector`, `exchange`, `industry`, `country`, `market`) -> Báo lỗi `SEMANTIC_DENSIFY_UNIT_MISMATCH`.
   - **Bước 1.4 (Prompting):** Cập nhật `src/brain_research/application/context_compiler.py` và `generation.py` với chỉ dẫn tường minh về hợp đồng `densify` vs `ts_backfill`.
   - **Bước 1.5 (Refactor & Check):** Chạy `uv run pytest tests/unit/ -k "densify or unit_validation" -q`.

---

### Pha 2: Phân loại Lỗi Simulation & Loop Resilience
1. **Mục tiêu:** Phân tách rõ ràng giữa lỗi biên dịch/từ chối từ sàn WorldQuant (`status='ERROR'`) và lỗi timeout mạng (`BrowserOperationTimeoutError`).
2. **Các bước thực hiện:**
   - **Bước 2.1 (Red):** Viết test mô phỏng phản hồi `{"status": "ERROR", "message": "Incompatible unit"}` từ Direct API:
     - Xác nhận `simulate()` trả về `status=ExternalOperationStatus.FAILED`.
     - Xác nhận node `_screening_evaluate` / `browser_simulate` trong `autonomous.py` gán candidate thành `CandidateStatus.REJECTED_EARLY` / `FAILED`.
     - Xác nhận Run status duy trì `RunStatus.RUNNING` và graph tiếp tục xử lý candidate sau.
   - **Bước 2.2 (Green - Adapter):** Tại `src/brain_research/adapters/direct_api.py` (vòng lặp polling):
     - Giữ nguyên việc chuyển `status in {"ERROR", "FAILED", "CANCELLED"}` thành `ExternalOperationStatus.FAILED` cùng chi tiết nguyên nhân (`error_code`).
   - **Bước 2.3 (Green - Autonomous Graph):** Tại `src/brain_research/graph/autonomous.py`:
     - Kiểm tra toàn bộ các điểm xử lý `SimulationResult`. Khi `result.status == ExternalOperationStatus.FAILED`, cập nhật candidate thành `REJECTED_EARLY`, ghi nhận thông điệp lỗi vào reflection feedback và duy trì luồng chạy tự trị cho các ứng viên còn lại trong hàng đợi.
   - **Bước 2.4 (Refactor & Check):** Chạy `uv run pytest tests/unit/test_direct_api.py tests/unit/test_autonomous_graph.py -q`.

---

### Pha 3: Graceful Memory Loading & Database Orphan Sanitizer
1. **Mục tiêu:** Xử lý dịu dàng các bản ghi thực nghiệm mồ côi trong `load_research_memory()` và cung cấp công cụ dọn dẹp cơ sở dữ liệu.
2. **Các bước thực hiện:**
   - **Bước 3.1 (Red):** Viết test trong `tests/unit/test_runtime_persistence.py`:
     - Chèn bản ghi `ExperimentRecord` với `candidate_id` không tồn tại trong `CandidateRecord`.
     - Gọi `load_research_memory()` và xác minh: không có warning spam, bản ghi trả về có `is_orphaned=True`, `status="ORPHANED"`, `expression="UNKNOWN"`.
     - Gọi `repo.purge_orphaned_experiments()` và xác minh: bản ghi mồ côi được xóa sạch, số lượng xóa trả về chính xác.
   - **Bước 3.2 (Green - Persistence):** Tại `src/brain_research/persistence/runtime.py`:
     - Trong `load_research_memory()`: Hạ cấp log warning xuống `logger.debug`, chuẩn hóa dict fallback với `is_orphaned=True`.
     - Thêm phương thức `purge_orphaned_experiments()` thực hiện xóa các `ExperimentRecord` có `candidate_id` không nằm trong bảng `CandidateRecord`.
   - **Bước 3.3 (Green - CLI):** Tại `main.py`:
     - Bổ sung lệnh `prune-orphaned-experiments` với tùy chọn `--dry-run` và `--confirm`.
   - **Bước 3.4 (Refactor & Check):** Chạy `uv run pytest tests/unit/test_round2_remediations.py -q`.

---

### Pha 4: Kiểm thử Toàn diện & Xác thực Hệ thống
1. **Kiểm tra cú pháp & Type checking:**
   - `uv run ruff check src tests main.py`
   - `uv run mypy src/brain_research main.py`
2. **Chạy toàn bộ Unit & Integration Test Suite:**
   - `uv run pytest tests/unit -m "not slow" -q`
   - `uv run pytest -q`
3. **Đo lường Code Coverage:**
   - `uv run pytest --cov=src --cov-report=term-missing` (đạt >= 80%).

---

## 3. Tiêu chí Nghiệm thu (Acceptance Gates)

| Mã tiêu chí | Hạng mục kiểm tra | Kết quả kỳ vọng |
|---|---|---|
| **GATE-1** | Static AST Check | Biểu thức `densify(pe)` bị chặn tại local với mã lỗi `SEMANTIC_DENSIFY_UNIT_MISMATCH`; `densify(subindustry)` hợp lệ. |
| **GATE-2** | Prompt Contract | Prompt hiển thị rõ chữ ký `densify(group)` và hướng dẫn dùng `ts_backfill` cho fundamental matrices. |
| **GATE-3** | Simulation Error Classification | Khi API trả `status='ERROR'`, Candidate được đánh dấu `REJECTED_EARLY`, Run status duy trì `RUNNING`, loop không bị kẹt ở `UNKNOWN_EXTERNAL_RESULT`. |
| **GATE-4** | Graceful Memory & DB Cleanup | `load_research_memory()` chạy êm ái không có warning spam; lệnh `prune-orphaned-experiments` dọn dẹp sạch bản ghi mồ côi. |
| **GATE-5** | Quality & Coverage | Ruff 0 lỗi, Mypy 0 lỗi, Test Suite 100% Pass, Coverage >= 80%. |

---

## 4. Kế hoạch Phục hồi & Rollback

- Mọi thay đổi trong AST Validator và Persistence đều được bao bọc bởi unit test độc lập.
- Quá trình dọn dẹp database qua lệnh CLI luôn hỗ trợ chế độ `--dry-run` để người vận hành kiểm tra số lượng bản ghi trước khi xác nhận thực thi với `--confirm`.
- Trong trường hợp cần rollback khẩn cấp, git commit có thể được revert từng phần do 3 module được thiết kế phân tách theo kiến trúc trực giao (Orthogonal Architecture).
