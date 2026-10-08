# Kế hoạch Triển khai: Khôi phục Chủ quyền cho DataCartographer và Tích hợp Trực tiếp vào AlphaGenerator

**Trạng thái**: IN_PROGRESS  
**Ngày tạo**: 2026-10-07  
**Tác giả**: AI Agent  
**Tham chiếu**: ADR-181 (`docs/decisions/181-data-cartographer-autonomous-tool-harness.md`), ADR-182 (`docs/decisions/182-pure-llm-datafield-sovereignty-and-heuristic-decoupling.md`)

---

## I. Mục tiêu & Phạm vi

1. **Khôi phục Chủ quyền Tuyệt đối cho DataCartographer (Sovereignty)**:
   - Khi `DataCartographerAgent` hoàn thành và tạo ra `DataCartographyContract` chứa `final_selected_fields`, danh sách này được lưu vào `state["selected_prompt_fields"]`.
   - Node `expression_agent` và `AlphaGenerator.generate()` tiêu thụ trực tiếp danh sách này, loại bỏ hoàn toàn việc gọi lại `select_prompt_fields_fn()` (Passive RAG) từ đầu.
2. **Khắc phục Bug Runtime Blocked (Conflict 1)**:
   - Trong `cartography_nodes.py`, cập nhật đồng thời cả `candidate_fields` và `allocation_candidate_fields` trong `allocation_contract` bằng `contract.final_selected_fields` để triệt tiêu lỗi `ALLOCATION_CONTRACT_ALLOCATION_FIELDS_MISSING`.
3. **Bảo toàn Từ khóa Giả thuyết của LLM (Conflict 3)**:
   - Trong `_align_hypothesis_to_allocation()`, bảo toàn các từ khóa và danh mục do LLM sinh ra thông qua phép hợp (`union`) thay vì gán đè.
4. **Loại bỏ Từ khóa Bị cấm khỏi Theme Guidance (Conflict 2)**:
   - Làm sạch `THEME_GUIDANCE_CATALOG` khỏi các token bị cấm như `13f` và `insider`.
5. **Đảm bảo Kiểm thử Chuẩn TDD**:
   - Hoàn thiện test suite `tests/unit/test_pure_llm_datafield_sovereignty_adr182.py` đạt 100% pass.

---

## II. Các Bước Triển khai

### Bước 1: Cập nhật `cartography_nodes.py`
- Đồng bộ cả `candidate_fields` và `allocation_candidate_fields` trong `output["allocation_contract"]`.

### Bước 2: Cập nhật `generator.py`
- Đảm bảo `AlphaGenerator.generate()` ưu tiên kiểm tra `kwargs.get("selected_prompt_fields")` hoặc `getattr(packet, "selected_prompt_fields", None)`.
- Nếu có, đóng gói thành `CompatibleFieldList` và bỏ qua việc gọi `select_prompt_fields_fn()`.

### Bước 3: Cập nhật `expression_nodes.py`
- Truyền `selected_prompt_fields=selected_prompt_fields` vào `generator.generate()` và `alpha_agent.generate()`.

### Bước 4: Sửa và Chạy Test `test_pure_llm_datafield_sovereignty_adr182.py`
- Sửa import mô hình test (`GeneratedAlphaBatch(expressions=[...])`).
- Chạy test và xác nhận 100% passed.

### Bước 5: Cập nhật Decision Timeline
- Cập nhật `docs/decisions/README.md` với ADR-182.
