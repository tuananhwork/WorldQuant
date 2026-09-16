# Kế hoạch Khắc phục Remediation Synthesis, Double-Wrapping & Return Smoothing (Run 5)

**Trạng thái:** DRAFT  
**Ngày cập nhật:** 2026-09-16  
**Mục tiêu:** 
1. Khắc phục điểm nghẽn over-abstraction trong `synthesize_remediation_directives()` (`generation.py`), bảo lưu các chỉ dẫn kỹ thuật cụ thể từ `AnalyzeNode` và bổ sung định hướng làm mượt nhân tố suất sinh lời (`returns`) trong prompt để hạ Turnover < 0.70.
2. Sửa lỗi bọc trùng lặp dư thừa (Redundant Double-Wrapping Loop) trong `decision_nodes.py` và `transformations.py`: Kiểm tra nếu biểu thức đã có wrapper outer `group_neutralize` / `ts_decay_linear` thì biến đổi lõi nhân tố bên trong (smooth `returns` và bọc `group_rank` cho vế thô) thay vì bọc đè tầng thứ 2 hoặc 3.
3. Chuyển ứng viên Sharpe 1.56 (`candidate15-smut-c5cff9dd`) thành biểu thức đạt tiêu chuẩn submit (Sharpe >= 1.25, Turnover < 0.70, Fitness >= 1.0, Triệt tiêu Concentrated Weight).

**Nguồn tham chiếu:**
- `docs/specs/prompt_context_audit_run5.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`

**Phạm vi thay đổi (Scope):**
1. `src/brain_research/application/generation.py`:
   - Sửa `synthesize_remediation_directives`: Giữ nguyên các câu chỉ dẫn kỹ thuật cụ thể từ `reflection_directives` (như làm mượt suất sinh lời theo thời gian, bọc rank mặt cắt ngang).
   - Thêm chỉ dẫn `Return Factor Smoothing & Turnover Control`: Khi sử dụng suất sinh lời ngày (`returns`), luôn làm mượt bằng `ts_rank(returns, 5)` hoặc `ts_decay_linear(returns, 5)` để tránh vi phạm `HIGH_TURNOVER`.

2. `src/brain_research/graph/nodes/decision_nodes.py` & `src/brain_research/domain/transformations.py`:
   - Nâng cấp `transform_high_pnl_expression`: Kiểm tra nếu biểu thức đã có outer wrapper `group_neutralize`, biến đổi trực tiếp lõi bên trong:
     + Làm mượt các biến `returns` thô thành `ts_decay_linear(returns, 5)` hoặc `ts_rank(returns, 5)` nếu gặp lỗi `HIGH_TURNOVER`.
     + Bọc `group_rank` cho các nhân tố thô trong phép nhân `multiply(A, B)`.
   - Trong `SETTINGS_MUTATION_HIGH_PNL_FALLBACK`, không bọc đè nếu biểu thức đã có `group_neutralize` và `ts_decay_linear` ở tầng ngoài cùng.

**Giả định (Assumptions):**
- Việc làm mượt `returns` bằng `ts_decay_linear(returns, 5)` hoặc `ts_rank(returns, 5)` giúp giảm Turnover của candidate Sharpe 1.56 từ 0.90 xuống dưới 0.70, đồng thời nâng Fitness lên trên 1.0.

**Tiêu chí Chấp nhận (Acceptance Criteria):**
1. Unit tests trôi qua 100%.
2. `synthesize_remediation_directives` bảo lưu đúng các câu chỉ dẫn kỹ thuật cụ thể.
3. Không còn hiện tượng bọc đè neutralization 2-3 tầng trong `decision_nodes.py`.
4. Trong lượt chạy tiếp theo, Candidate có Sharpe 1.56 được làm mượt turnover < 0.70 và thực hiện nộp thành công trên WQ API.

**Kế hoạch Kiểm chứng (Verification):**
- Run `uv run pytest tests/unit/`.
- Run `uv run python main.py run`.
