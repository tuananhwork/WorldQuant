# Kế hoạch Khắc phục Prompt/Context & Submission Flow (Run 1)

**Trạng thái:** DRAFT  
**Ngày cập nhật:** 2026-09-16  
**Mục tiêu:** Khắc phục các vi phạm `LLM_PROMPT_RULES.md` trong `evaluation_nodes.py` và sửa lỗi bypass tự động làm mới cookie / authentication khi gặp HTTP 403 ở Step 2 Submission trong `direct_api.py`.  
**Nguồn tham chiếu:**
- `docs/specs/prompt_context_audit_run1.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`

**Phạm vi thay đổi (Scope):**
1. `src/brain_research/graph/nodes/evaluation_nodes.py`:
   - Loại bỏ hoàn toàn các hướng dẫn hardcode cụ thể tên toán tử (`group_neutralize`, `ts_decay_linear`) trong `build_evaluation_reflection_feedback`.
   - Chuyển phản hồi thành thông điệp đánh đổi định lượng khách quan (objective quantitative trade-offs).
   - Đọc các ngưỡng Sharpe, Fitness, Turnover động từ `EvaluationPolicy` (hoặc tham số truyền vào), loại bỏ các hằng số chết `1.25`, `0.70`, `500000.0`.
2. `src/brain_research/adapters/direct_api.py`:
   - Sửa logic xử lý HTTP 401/403 trong `_api_post`.
   - Khi nhận HTTP 401/403, nếu không phải là phản hồi từ chối nghiệp vụ tự tương quan rõ ràng (`selfCorrelated`), bắt buộc phải ném `BrowserAuthenticationRequiredError` để kích hoạt cơ chế làm mới cookie/session tự động và retry.
   - Thêm làm mới cookie/session chủ động trước Step 2 submission nếu phiên nghỉ (30s) làm trễ cookie.

**Giả định (Assumptions):**
- WorldQuant BRAIN API trả về HTTP 403 khi cookie hết hạn hoặc phiên làm việc bị ngắt.
- Việc chuyển `build_evaluation_reflection_feedback` sang thông điệp định lượng khách quan giúp LLM tự do sáng tạo công thức mà không bị suy giảm hiệu quả.

**Tác động & Rủi ro (Risks & Mitigations):**
- *Rủi ro:* Sửa `_api_post` có thể ảnh hưởng đến việc phân tích phản hồi tự tương quan nếu API trả 403 kèm `selfCorrelated`.
- *Giảm thiểu:* Chỉ ném `BrowserAuthenticationRequiredError` khi không có `selfCorrelated` trong response body hoặc khi mã là 401/403 do session hết hạn. Bổ sung unit tests cho cả 2 trường hợp.

**Tiêu chí Chấp nhận (Acceptance Criteria):**
1. `pytest tests/unit/` trôi qua 100%.
2. Không còn tên toán tử cụ thể nào bị hardcode trong `build_evaluation_reflection_feedback`.
3. Khi `_api_post` nhận HTTP 403 mà cookie hết hạn, ngoại lệ `BrowserAuthenticationRequiredError` được ném ra đúng cách và Step 2 submission thực hiện làm mới cookie.

**Kế hoạch Kiểm chứng (Verification):**
- Chạy unit tests cho `evaluation_nodes` và `direct_api`.
- Chạy `uv run python main.py run` để kiểm chứng vòng lặp nghiên cứu thực tế.

**Kế hoạch Hoàn tác (Rollback):**
- Sử dụng `git checkout` hoặc `git revert` nếu có sự cố không mong muốn.
