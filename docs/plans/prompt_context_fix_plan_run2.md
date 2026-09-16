# Kế hoạch Khắc phục Prompt/Context & Anti-Self-Correlation (Run 2)

**Trạng thái:** DRAFT  
**Ngày cập nhật:** 2026-09-16  
**Mục tiêu:** Khắc phục triệt để công thức hardcode tĩnh tại Line 1396 trong `decision_nodes.py`, nâng cấp cơ chế Deduplication Gate để tránh lặp lại Alpha đã nộp (`SELF_CORRELATION`), và chuẩn hóa `dynamic_diagnostic.py` theo `LLM_PROMPT_RULES.md`.  
**Nguồn tham chiếu:**
- `docs/specs/prompt_context_audit_run2.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`

**Phạm vi thay đổi (Scope):**
1. `src/brain_research/graph/nodes/decision_nodes.py`:
   - Xóa bỏ hoàn toàn công thức hardcode tĩnh `"group_neutralize(ts_decay_linear(multiply(group_rank(divide(cashflow_op...)"` tại phần tử 0 của mảng `settings_mut_candidates`.
   - Tất cả các ứng viên trong `settings_mut_candidates` phải được sinh động từ biểu thức hiện tại (`expr`, `core_expr`, `ratio_expr`, `norm_ratio_expr`).
   - Bổ sung kiểm tra deduplication đối với danh sách các biểu thức đã nộp trong quá khứ (`submission_store` / `submitted_records` / `excluded_expressions`) để không bao giờ chọn biểu thức đã nộp.

2. `src/brain_research/application/dynamic_diagnostic.py`:
   - Thay thế việc hardcode mảng `suggested_operators` tĩnh bằng truy xuất động toán tử từ `catalog` theo họ toán tử (family) hoặc chỉ cung cấp tên họ định hướng tài chính (Financial & Statistical concepts), không nhồi công thức mẫu cho LLM.

3. Unit Tests:
   - Thêm unit tests kiểm chứng `settings_mut_candidates` không chứa công thức hardcode và không sinh ra biểu thức đã nộp.

**Giả định (Assumptions):**
- Việc loại bỏ công thức hardcode sẽ ép `DecisionNode` sinh ứng viên dựa trên biểu thức gốc của thí nghiệm hiện tại, tạo ra các alpha mới chưa từng xuất hiện trên WQ API.

**Tác động & Rủi ro (Risks & Mitigations):**
- *Rủi ro:* Khi xóa công thức hardcode, nếu biểu thức gốc không biến đổi được thì `SETTINGS_MUTATION_HIGH_PNL_FALLBACK` có thể bị rỗng.
- *Giảm thiểu:* Đã có các biến đổi động phong phú (`ratio_expr`, `norm_ratio_expr`, `wrap_high_sharpe_expression`, `transform_high_pnl_expression` với nhiều cửa sổ smooth `5, 10, 20` và `ts_decay_linear`, `ts_mean`) đảm bảo luôn sinh được biến thể động hợp lệ.

**Tiêu chí Chấp nhận (Acceptance Criteria):**
1. Unit tests trôi qua 100%.
2. Không còn công thức hardcode `cashflow_op` trong `decision_nodes.py`.
3. Trong lượt chạy tiếp theo, Candidate được nộp không bị lặp lại công thức cũ `1YXkRR7M` và thực hiện nộp mới thành công.

**Kế hoạch Kiểm chứng (Verification):**
- Run `uv run pytest tests/unit/`.
- Run `uv run python main.py run` và kiểm tra log submission.

**Kế hoạch Hoàn tác (Rollback):**
- `git checkout` hoặc `git revert` nếu gặp sự cố.
