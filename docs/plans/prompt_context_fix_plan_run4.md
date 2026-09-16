# Kế hoạch Khắc phục Prompt System Ingestion & Concentrated Weight Remediation (Run 4)

**Trạng thái:** DRAFT  
**Ngày cập nhật:** 2026-09-16  
**Mục tiêu:** 
1. Tích hợp `Field Subset Selection Directive` trực tiếp vào `system_prompt` trong phương thức `generate()` của `generation.py` (khắc phục dead code `_build_system_prompt`).
2. Bổ sung chỉ dẫn `Multi-factor Rank Normalization Directive` cho `Weight Concentration Guard` trong `system_prompt` để LLM luôn bọc `group_rank` cho từng nhân tố trước khi nhân `multiply(group_rank(A), group_rank(B))`.
3. Nâng cấp `transform_high_pnl_expression` / `decision_nodes.py` để xử lý triệt me vi phạm `CONCENTRATED_WEIGHT` bằng cách bọc `group_rank` từng nhân tố con.

**Nguồn tham chiếu:**
- `docs/specs/prompt_context_audit_run4.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`

**Phạm vi thay đổi (Scope):**
1. `src/brain_research/application/generation.py`:
   - Đưa `Field Subset Selection Directive` và `Multi-factor Rank Normalization Directive` trực tiếp vào chuỗi `system_prompt` thực sự của `generate()`.
2. `src/brain_research/graph/nodes/decision_nodes.py` và `src/brain_research/domain/transformations.py`:
   - Nâng cấp `transform_high_pnl_expression` khi phát hiện `multiply(A, B)` thô: Tự động chuyển thành `multiply(group_rank(A, subindustry), group_rank(B, subindustry))` trước khi bọc `group_neutralize`.

**Giả định (Assumptions):**
- Việc bọc `group_rank` từng nhân tố trước khi nhân giúp triệt tiêu hoàn toàn rủi ro dồn trọng số (`CONCENTRATED_WEIGHT`), đồng thời nâng Sharpe ratio từ 0.93 lên trên 1.25.

**Tiêu chí Chấp nhận (Acceptance Criteria):**
1. Unit tests trôi qua 100%.
2. System prompt thực sự của `generate()` chứa `Field Subset Selection Directive`.
3. `transform_high_pnl_expression` xử lý tốt các tích nhân tố thô.

**Kế hoạch Kiểm chứng (Verification):**
- Run `uv run pytest tests/unit/`.
- Run `uv run python main.py run`.
