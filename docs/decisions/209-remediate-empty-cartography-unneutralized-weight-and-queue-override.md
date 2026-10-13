# Quyết định Kiến trúc 209: Khắc Phục Lỗi Cartography Rỗng, Bảo Toàn Trung Hòa Trọng Số và Tôn Trọng Quyết Định Chiến Lược

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-12  
**Tác giả / Agent:** Claude  
**Mục tiêu:** Khắc phục triệt để 5 điểm gãy logic và sự cố tắc nghẽn chuỗi quan sát được từ trace `96874d07ab1eb33af1eec7d10d38910a` và `5d12758d92389912e6d87d632444fe19`:
1. **Chặn Bão Timeout 300s của WorldQuant Brain:** Hoàn tất chốt chặn AST trong `StrictAstPreflightValidator` cấm tuyệt đối cấu trúc `days_from_last_change(ts_backfill(...))`.
2. **Loại Bỏ Chuỗi Giả `"PENDING_GENERATION"` & Deterministic Cartography Fallback:** Xử lý trường hợp `DataCartographyContract:finalize` trả về mảng rỗng `final_selected_fields = []` bằng cơ chế tự động chọn trường có độ bao phủ cao từ catalog theo `target_categories`. Cấm `expression_agent` tạo candidate giả mang chuỗi `"PENDING_GENERATION"`.
3. **Bảo Toàn Trung Hòa Ngành Chống Lỗi `CONCENTRATED_WEIGHT`:** Bắt buộc bọc `group_neutralize(..., subindustry)` ở tầng ngoài cùng của mọi công thức có tương tác nhân/lũy thừa phân vị trong prompt và cơ chế ổn định AST, ngăn ngừa dồn trọng số vượt trần 0.10.
4. **Bảo Toàn Chủ Quyền Quyết Định Của Strategist (Queue Invalidation):** Khi Strategist ra quyết định đổi hướng lớn (`ORTHOGONAL_PIVOT`, `REMAP_FIELDS`, `NEW_HYPOTHESIS`), đồ thị bắt buộc xóa sạch `candidate_queue` cũ, không để các biến thể lỗi cũ tiếp tục ghi đè quyết định của Strategist.
5. **Xử Lý Trễ Phân Tán HTTP 404 Trong Simulation Polling:** Cho phép retry với backoff 1.5s trên endpoint `/simulations/{sim_id}` trong 3 lần thăm dò đầu tiên để vượt qua độ trễ đồng bộ phân tán của sàn WorldQuant Brain.  
**Nguồn tham chiếu:**
- `docs/plans/2026-10-12-fix-cartography-fallback-weight-neutralization-and-queue-override.md`
- `docs/decisions/208-purge-legacy-prompt-overrides-stale-queue-and-operator-timeout.md`
- `docs/dev_rules/LLM_SCHEMA_RULES.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`  
**Phạm vi tác động:**
- `src/brain_research/application/ast_validator.py`
- `src/brain_research/agents/data_cartographer/agent.py`
- `src/brain_research/graph/nodes/expression_nodes.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/adapters/direct_api/adapter.py`
- `src/brain_research/llm_contracts/refinement/prompts.py`
- `src/brain_research/llm_contracts/generation/prompts.py`

---

## 1. Bối Cảnh & Vấn Đề Thực Tế (Context & Problem Statement)

Kiểm toán trace `5d12758d92389912e6d87d632444fe19` trên Langfuse phát hiện 4 điểm gãy logic nghiêm trọng:
1. **Chuỗi giả `"PENDING_GENERATION"` làm ô nhiễm Database:** Khi `llm:DataCartographyContract:finalize` trả về mảng rỗng `final_selected_fields = []`, `expression_agent` bị nghẽn nhưng lại gán biểu thức giả `expression = "PENDING_GENERATION"`. `static_validate` kiểm tra AST chuỗi này và báo lỗi `"field is not in catalog: PENDING_GENERATION"`, sau đó lưu vào SQLite như một thí nghiệm thật.
2. **Mất Trung Hòa Ngành Dẫn Đến Lỗi `CONCENTRATED_WEIGHT`:** Khi Optimizer Step 1 tìm được công thức đạt Sharpe 0.74 nhờ `group_neutralize`, bước Refinement tiếp theo lại cắt bỏ lớp neutralize này, khiến candidate trượt ngay lập tức vì `CONCENTRATED_WEIGHT` (tỷ trọng 0.167 > 0.10).
3. **Quyết Định Chiến Lược Của Strategist Bị Hàng Đợi Cũ Nuốt Chửng:** Strategist chẩn đoán đúng lỗi tập trung trọng số và ra quyết định `chosen_decision = "ORTHOGONAL_PIVOT"`. Tuy nhiên, vì trong `candidate_queue` vẫn còn tồn dư các biến thể lỗi của batch trước, node `research_decision` tự ý ghi đè quyết định thành `CONTINUE_HYPOTHESIS` để bốc tiếp các biến thể hỏng.
4. **Bão Timeout 300s & Bẫy 404:** Trong trace `96874d07`, 8 candidates bị `BROWSER_TIMEOUT` do biểu thức chứa `days_from_last_change(ts_backfill(...))`, và 1 candidate bị khai tử do sàn Brain trả về 404 tạm thời ngay sau POST.

---

## 2. Quyết Định Kiến Trúc (Architectural Decision)

### 2.1. Chặn Đứng `days_from_last_change(ts_backfill)` Trong AST Preflight
Cài đặt hàm `check_days_from_last_change_composition` trong `StrictAstPreflightValidator` (`ast_validator.py`), từ chối mọi biểu thức bọc `days_from_last_change` lên `ts_backfill` trước khi gửi lên sàn WorldQuant Brain.

### 2.2. Deterministic Cartography Fallback & Fail-Closed Cho Expression Agent
1. Trong `DataCartographerAgent`: Nếu LLM finalize trả về mảng trường rỗng `[]`, tự động kích hoạt `fallback_synthesis()` chọn top 5 trường có độ bao phủ cao nhất từ catalog khớp với `target_categories` của hypothesis.
2. Trong `expression_nodes.py`: Nếu không có trường hợp lệ hoặc phát sinh lỗi sinh công thức, đánh dấu `status = REJECTED_EARLY` và trả về danh sách rỗng, tuyệt đối **không** tạo candidate mang chuỗi placeholder `"PENDING_GENERATION"`.

### 2.3. Bắt Buộc Bảo Toàn `group_neutralize` Trong Mọi Biến Thể Tương Tác Rank
1. Bổ sung chỉ thị kỹ thuật thuần tiếng Anh vào `REFINEMENT_SYSTEM_PROMPT` và `GENERATION_SYSTEM_PROMPT`: Mọi phép nhân tương tác (`multiply`, `signed_power`) bắt buộc phải bọc `group_neutralize(..., subindustry/industry)` ngoài cùng để triệt tiêu rủi ro tập trung ngành và vượt trần tỷ trọng 0.10.

### 2.4. Thanh Lý Hàng Đợi (Queue Flush) Khi Strategist Đổi Hướng
Trong `decision_nodes.py`: Khi Strategist quyết định `ORTHOGONAL_PIVOT`, `REMAP_FIELDS`, hoặc `NEW_HYPOTHESIS`, đồ thị bắt buộc xóa sạch `current.candidate_queue = []`, trao quyền tối thượng cho quyết định chuyển hướng của Strategist.

### 2.5. Retry HTTP 404 Eventual Consistency Trong Simulation Polling
Trong `DirectApiAdapter._api_get()`: Nếu `resp.status_code == 404` và đường dẫn là `/simulations/{sim_id}` trong 3 lần thử đầu tiên (`attempt < 3`), coi đây là trạng thái trễ phân tán tạm thời của sàn Brain, chờ 1.5s và retry thay vì ném lỗi fatal `BrowserContractError`.

---

## 3. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

- [ ] `StrictAstPreflightValidator` từ chối `days_from_last_change(ts_backfill(...))`; test `test_days_from_last_change_backfill_ast_guard.py` pass 100%.
- [ ] Không bao giờ có candidate nào mang biểu thức `"PENDING_GENERATION"` được lưu vào database hoặc đưa vào `static_validate`.
- [ ] Khi Strategist ra quyết định `ORTHOGONAL_PIVOT`, `candidate_queue` bị xóa rỗng và quyết định không bị ghi đè thành `CONTINUE_HYPOTHESIS`.
- [ ] Endpoint `/simulations/{id}` tự động retry khi gặp HTTP 404 trong 3 lượt đầu.
- [ ] Toàn bộ unit tests liên quan pass sạch sẽ, `ruff check` và `compileall` không có cảnh báo.
