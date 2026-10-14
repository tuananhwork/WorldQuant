# Quyết định Kiến trúc 217: Dọn Dẹp Toàn Diện Nợ Kỹ Thuật Kiểm Thử, Thanh Trừng Test Vô Lý và Hiện Đại Hóa Test Suite Sau ADR-210..216

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-14  
**Tác giả / Agent:** Claude Code (Core Architecture & Testing Quality)  
**Mục tiêu:** Khắc phục triệt để lỗi chí mạng Segmentation Fault (SIGSEGV) trong test runner, thanh trừng các bài test vô lý/tautological (assert chuỗi HTML UI tĩnh đã deprecated), hiện đại hóa các test di sản đang mâu thuẫn với các ADRs cốt lõi (ADR-212 Fail-Closed, ADR-213/215 Topic Liberation & Theme Purge, ADR-214 UI Deprecation), và chuẩn hóa toàn bộ test suite chạy xanh 100%.  
**Nguồn tham chiếu:** `CLAUDE.md`, ADR-210, ADR-211, ADR-212, ADR-213, ADR-214, ADR-215, ADR-216, `docs/dev_rules/GIT.md`.  
**Phạm vi tác động:** `tests/unit/test_multi_fidelity_early_stopping.py`, `tests/unit/test_hypothesis_overhaul.py`, `tests/unit/test_thematic_research_diversity.py`, `tests/unit/test_night_live_submission_root_cause_fixes.py`, `tests/unit/test_ui_api.py`, `tests/unit/test_ast_event_type_validation.py`, `tests/unit/test_alpha_pipeline.py`, `tests/unit/test_generation.py`.

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua đợt kiểm toán toàn diện 334 test files (~1,920 tests) bằng bộ quy tắc `ecc:python-testing`, hệ thống phát hiện 4 nhóm nợ kỹ thuật nghiêm trọng làm suy giảm độ tin cậy của pipeline kiểm thử:
1. **Lỗi Chí mạng Fatal SIGSEGV (Exit code 139):**
   - File `tests/unit/test_multi_fidelity_early_stopping.py` tự khởi tạo raw `SqliteSaver(sqlite3.connect(":memory:", check_same_thread=False))` mà không truyền serializer `serde=PickleCheckpointSerializer()`.
   - Trong môi trường Python 3.14, thư viện `ormsgpack` gặp lỗi memory corruption khi serialize GraphState trong thread pool của LangGraph, gây sập toàn bộ tiến trình pytest.
2. **Các Test Lỗi Sau Khi Giải Phóng Đề Tài & Khai Tử Theme (ADR-213 & ADR-215):**
   - `test_hypothesis_overhaul.py`, `test_thematic_research_diversity.py`, `test_night_live_submission_root_cause_fixes.py` vẫn assert trên cơ chế quay vòng `FactorTheme` cứng và kiểm tra `ThemeBanditEngine` đã bị bãi bỏ. Khi LLM sinh ra đề tài tự do, các test này lập tức ném `ValueError: Unknown investment theme` hoặc `AssertionError`.
3. **Các Test Vô Lý & Tautological:**
   - `test_ui_api.py` chứa 4 test cases kiểm tra chuỗi regex HTML/Javascript tĩnh trong file mockup cũ (`src/brain_research/ui/index.html`) thay vì kiểm thử backend API. Điều này hoàn toàn vô nghĩa khi UI đã được chính thức deprecated theo ADR-214.
   - `test_ast_event_type_validation.py` chứa hàm test `test_clear_cache_invalidates_validation_cache` hoàn toàn không có bất kỳ câu lệnh `assert` nào.
4. **Mâu Thuẫn Với Nguyên Lý Pure LLM Sovereignty & Fail-Closed (ADR-212):**
   - Các test trong `test_alpha_pipeline.py` và `test_generation.py` vẫn assert rằng hệ thống phải sinh biểu thức fallback khuôn mẫu (`_catalog_fallback_expressions`) và ưu tiên công thức trích dẫn (`cited_formula_pattern`), đi ngược lại yêu cầu dừng an toàn Fail-Closed của ADR-212.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Khắc Phục Lỗi SIGSEGV Checkpointing:**
   - Chuyển đổi checkpointer trong `test_multi_fidelity_early_stopping.py` sang `MemorySaver()` (hoặc sử dụng fixture `sqlite_saver` chuẩn từ `tests/conftest.py` vốn đã được bọc `PickleCheckpointSerializer`).
2. **Đồng Bộ Test Suite Theo Chuẩn Topic Liberation (ADR-213/215):**
   - Điều chỉnh `test_hypothesis_overhaul.py`, `test_thematic_research_diversity.py`, `test_night_live_submission_root_cause_fixes.py` để công nhận các chuỗi đề tài tự do và cơ chế khám phá dataset-driven; loại bỏ các assertion phụ thuộc vào `FactorTheme` enum cứng.
3. **Thanh Trừng Test HTML UI Tĩnh (ADR-214):**
   - Trong `test_ui_api.py`, loại bỏ các đoạn code kiểm tra chuỗi HTML tĩnh (`#tab-knowledge`, `onkeyup="filterFindings"`, `function fetchCatalogData()`). Giữ lại các bài test kiểm thử tính toàn vẹn của JSON API endpoints (`/api/stats`, `/api/telemetry`, `/api/runs`, `/api/events`).
   - Bổ sung assertion kiểm tra trạng thái cache thực tế trong `test_ast_event_type_validation.py`.
4. **Chuẩn Hóa Test Generation Theo Chuẩn Fail-Closed (ADR-212):**
   - Cập nhật các test trong `test_alpha_pipeline.py` và `test_generation.py` để xác nhận rằng khi LLM thất bại sau reprompt, hệ thống chuyển sang trạng thái dừng an toàn (Fail-Closed) thay vì sinh công thức mẫu.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Triệt tiêu 100% hiện tượng crash segfault trên Python 3.14; test suite chạy ổn định, nhanh chóng.
  - Phản ánh đúng 100% các nguyên tắc kiến trúc mới nhất từ ADR-210 đến ADR-216.
  - Dọn sạch nợ kỹ thuật, giảm thiểu false alarms trong CI/CD pipeline.
- **Rủi ro & Giảm thiểu:**
  - Không sửa đổi mã nguồn sản xuất (`src/`), chỉ chỉnh sửa và làm sạch các test files để phản ánh đúng hợp đồng hiện tại.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. Lệnh `uv run pytest tests/unit -m "not slow and not live"` chạy thông suốt toàn bộ test suite, không còn crash `Segmentation fault`.
2. Không còn test case nào bị fail do phụ thuộc vào enum theme cứng hoặc regex HTML tĩnh.
3. Toàn bộ thay đổi được kiểm tra linting (`ruff check .`), type check, và commit theo chuẩn Conventional Commits (`docs/dev_rules/GIT.md`).
