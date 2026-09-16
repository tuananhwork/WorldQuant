# Kế hoạch Khắc phục Prompt Debiasing, AST Unwrapping & Sharpe Optimization (Run 6)

**Trạng thái:** DRAFT  
**Ngày cập nhật:** 2026-09-16  
**Mục tiêu:** 
1. Loại bỏ các chuỗi công thức cứng (`ts_rank(returns, 5)`, `zscore(returns)`) trong `generation.py`, chuẩn hóa thành mô tả kỹ thuật định lượng tổng quát tuân thủ 100% `LLM_PROMPT_RULES.md`.
2. Khắc phục hàm `normalize_financial_ratio_expression` trong `transformations.py`: Đảm bảo gọi `unwrap_outer_groups` trước khi bọc neutralization để triệt tiêu hoàn toàn lỗi bọc 2 tầng `ts_decay_linear(group_neutralize(...))`.
3. Nâng cấp `transform_high_pnl_expression` và `settings_mut_candidates` trong `decision_nodes.py`: Khi candidate đạt PnL tốt (+$1.45M) và Sharpe 1.10, tự động thử các tham số decay hợp lý hơn (`decay = 8, 10, 15`) và các biến thể tốc độ thay đổi (`ts_delta(field, 5)`), giúp đẩy Sharpe từ 1.10 vượt ngưỡng 1.25.

**Nguồn tham chiếu:**
- `docs/specs/prompt_context_audit_run6.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`

**Phạm vi thay đổi (Scope):**
1. `src/brain_research/application/generation.py`:
   - Sửa chỉ dẫn `Return Factor Smoothing`: Chuyển thành mô tả định lượng thuần túy không chứa công thức cứng.
2. `src/brain_research/domain/transformations.py`:
   - Sửa `normalize_financial_ratio_expression`: Thêm `unwrap_outer_groups` trước khi tái bọc wrapper.
3. `src/brain_research/graph/nodes/decision_nodes.py`:
   - Thêm các ứng viên biến đổi tham số decay (`decay = 8, 10, 15`) và biến đổi tốc độ thay đổi (`ts_delta`) cho candidate có PnL cao.

**Giả định (Assumptions):**
- Tăng decay lookback từ 4 lên 8-10 ngày đối với tín hiệu analyst consensus sẽ làm mượt nhiễu thêm và đẩy Sharpe từ 1.10 vượt mốc 1.25.

**Tiêu chí Chấp nhận (Acceptance Criteria):**
1. Unit tests trôi qua 100%.
2. Không còn tên công thức cứng trong `generation.py`.
3. `normalize_financial_ratio_expression` không tạo ra bọc đè 2 tầng.
4. Candidate Sharpe 1.10 được nâng lên >= 1.25 và thực hiện nộp thành công trên WQ API.

**Kế hoạch Kiểm chứng (Verification):**
- Run `uv run pytest tests/unit/`.
- Run `uv run python main.py run`.
