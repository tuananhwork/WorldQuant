# Quyết định Kiến trúc 182: Khôi phục Chủ quyền Tuyệt đối cho DataCartographer và Tách rời Toàn diện các Bộ lọc Heuristic Chuỗi Di sản

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-07  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** (1) Giải quyết triệt để 4 điểm xung đột runtime và logic giữa vòng lặp 7 theme cũ và luồng chọn trường mới (đặc biệt lỗi runtime blocked `ALLOCATION_CONTRACT_ALLOCATION_FIELDS_MISSING`); (2) Khôi phục quyền tối cao (Sovereignty) của `DataCartographerContract` tại `AlphaGenerator`, chấm dứt việc tự động gọi lại Passive RAG cũ; (3) Hợp nhất không gian theme và loại bỏ từ khóa cấm kỵ (`13f`, `insider`); (4) Chuẩn hóa bộ lọc trường bằng Schema Metadata Contract (`data_type`, `is_event`, `coverage`, `delay`), loại bỏ dần các tiền tố cứng (`fnd2_`, `pv13_`, `fn_`) để sẵn sàng mở rộng không giới hạn từ 4.300 fields lên 100.000+ fields trong tương lai.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/173-decoupled-research-manager-dataset-sampler-and-planner-pass-through.md`
- `docs/decisions/175-eliminate-legacy-field-truncation-and-enforce-vfr-primacy.md`
- `docs/decisions/178-eliminate-keyword-priority-and-enforce-dataset-level-diversity-quota.md`
- `docs/decisions/179-stratified-atomic-vfr-allocation-and-concept-coverage-guarantee.md`
- `docs/decisions/181-data-cartographer-autonomous-tool-harness.md`
**Phạm vi tác động:**
- `src/brain_research/graph/nodes/cartography_nodes.py`
- `src/brain_research/graph/nodes/hypothesis_contract.py`
- `src/brain_research/graph/nodes/expression_nodes.py`
- `src/brain_research/application/generation/generator.py`
- `src/brain_research/application/theme_diversification.py`
- `src/brain_research/domain/catalog_data.py`
- `tests/unit/test_pure_llm_datafield_sovereignty_adr182.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

1. **Bug Runtime Blocked do Mismatch Contract Fields**:
   Tại `cartography_nodes.py`, khi `data_cartographer_agent` hoàn tất và trả về `contract.final_selected_fields`, hệ thống cập nhật `candidate_fields` nhưng bỏ quên `allocation_candidate_fields`. Tại `simulation_nodes.py`, hàm `_allocation_contract_mismatches()` so sánh danh sách mới với danh sách cũ và kết luận `ALLOCATION_CONTRACT_ALLOCATION_FIELDS_MISSING`, chặn đứng 100% các lượt simulation chạy dưới chế độ enforce.
2. **Bypass DataCartographer tại `generator.py`**:
   Dù DataCartographer đã chạy ReAct 4 công cụ để trích xuất trường tối ưu cho từng ý niệm kinh tế của giả thuyết, `AlphaGenerator.generate()` vẫn mặc định gọi lại `select_prompt_fields_fn()` (Passive RAG) từ đầu và ghi đè danh sách trường, tước đoạt quyền tự hành của Agent.
3. **Mâu thuẫn Từ khóa Chủ đề Cấm kỵ**:
   Theme `MACRO_CROSS_ASSET` được chuẩn hóa sang `INSTITUTIONAL_FLOW`, mang theo từ khóa cứng `["13f", "insider"]`. Điều này đối nghịch trực tiếp với System Prompt của `hypothesis_agent` (nghiêm cấm nghiên cứu 13F/Insider do sàn WQ Brain không hỗ trợ single-stock matrix), dẫn đến lỗi thiếu keyword trong hợp đồng.
4. **Gán đè Từ khóa Di sản đè bẹp Giả thuyết LLM**:
   Hàm `_align_hypothesis_to_allocation` cưỡng bức gán đè `target_field_keywords` của giả thuyết bằng danh sách từ khóa cố định của theme guidance cũ, xóa sạch các ý niệm tài chính nguyên tử mà LLM đã đề xuất.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Đồng bộ Hợp đồng Phân bổ trong DataCartographer
Trong `cartography_nodes.py`, cập nhật đồng thời cả `candidate_fields` và `allocation_candidate_fields` bằng `contract.final_selected_fields`.

### 2.2. Khôi phục Quyền Tối cao cho DataCartographer Contract (Sovereign Contract)
Trong `generator.py` và `expression_nodes.py`:
- Truyền `selected_prompt_fields` từ state vào `AlphaGenerator.generate()`.
- Nếu `selected_prompt_fields` có giá trị hợp lệ, sử dụng trực tiếp làm `prompt_fields`, bỏ qua việc gọi lại `select_prompt_fields_fn()`.
- Giữ `select_prompt_fields_fn()` làm cơ chế dự phòng khẩn cấp (fallback-only) khi không có DataCartographyContract.

### 2.3. Hợp nhất Ý niệm và Dọn sạch Từ khóa Bị cấm
- Trong `_align_hypothesis_to_allocation()`: Sử dụng phép hợp (`union`) thay vì gán đè để bảo toàn 100% các từ khóa và danh mục kinh tế do LLM sinh ra.
- Trong `THEME_GUIDANCE_CATALOG`: Loại bỏ hoàn toàn `"13f"`, `"insider"`, thay thế bằng các thuật ngữ luồng vốn tổ chức hợp lệ (`"fund_flow"`, `"shares_held"`, `"institutional_volume"`).

### 2.4. Khởi tạo Chuẩn Schema-Driven Field Validation
Định nghĩa hàm `is_valid_alpha_matrix_field()` trong `catalog_data.py` dựa 100% vào thuộc tính Catalog:
- `is_event is False`
- `data_type in ("matrix", "float", "number", "double")`
- `coverage >= 0.65`
- `delay <= target_delay`
Thay thế dần các phép so sánh chuỗi `startswith/endswith` để sẵn sàng mở rộng cho 100.000+ fields.

---

## 3. Tiêu chí Nghiệm thu & Kiểm chứng (Acceptance Criteria & Verification)

1. Kiểm thử đơn vị mới trong `tests/unit/test_pure_llm_datafield_sovereignty_adr182.py` vượt qua 100%.
2. Không còn lỗi `ALLOCATION_CONTRACT_ALLOCATION_FIELDS_MISSING` khi DataCartographer chọn trường mới.
3. `AlphaGenerator` tiêu thụ trực tiếp `selected_prompt_fields` từ DataCartographer.
4. Toàn bộ test suite liên quan đến hypothesis, manager, cartographer chạy pass, không hồi quy.
