# Kế hoạch Khắc phục Prompt/Context & Field Subsetting (Run 3)

**Trạng thái:** DRAFT  
**Ngày cập nhật:** 2026-09-16  
**Mục tiêu:** Cải tiến prompt chỉ dẫn phân rã tập trường (`Field Subset Selection Directive`) cho `ExpressionAgent` và giới hạn motif generator trong `generation.py` không sinh các biểu thức nhân/cộng 7 zscore liên tiếp gây nhiễu tín hiệu và giảm Sharpe.  
**Nguồn tham chiếu:**
- `docs/specs/prompt_context_audit_run3.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`

**Phạm vi thay đổi (Scope):**
1. `src/brain_research/application/generation.py`:
   - Bổ sung `Field Subset Selection Directive` vào `system_prompt` và `user_prompt`: Khuyến khích LLM chọn các tập con 2-3 trường dữ liệu có tính bổ trợ cao cho mỗi biểu thức ứng viên, tránh nhồi toàn bộ 7 trường vào 1 biểu thức làm tăng rủi ro nhiễu phần đuôi.
   - Sửa motif generator (Line 3040): Giới hạn `motif_fields = required_intent_fields[:3]` nếu danh sách trường bắt buộc có nhiều hơn 3 trường, tránh sinh ra công thức `add(...)` 7 tầng cồng kềnh.

2. Unit Tests:
   - Thêm unit test kiểm tra prompt chứa `Field Subset Selection Directive` và motif generator không sinh công thức vượt quá 3 trường.

**Giả định (Assumptions):**
- Việc tập trung vào bộ 2-3 trường dữ liệu bổ trợ giúp tăng độ ổn định của tín hiệu (Signal-to-Noise ratio) và nâng Sharpe ratio lên vượt ngưỡng target `>= 1.25`.

**Tác động & Rủi ro (Risks & Mitigations):**
- *Rủi ro:* Cắt giảm số trường trong motif generator có thể làm giảm khả năng bao phủ intent.
- *Giảm thiểu:* LLM vẫn có thể tự do kết hợp các trường trong các candidates khác theo ý định kinh tế. Motif generator chỉ đóng vai trò baseline motif an toàn.

**Tiêu chí Chấp nhận (Acceptance Criteria):**
1. Unit tests trôi qua 100%.
2. Prompt sinh biểu thức chứa chỉ dẫn Field Subset Selection.
3. Motif generator giới hạn tối đa 3 trường khi tạo motif mặc định.

**Kế hoạch Kiểm chứng (Verification):**
- Run `uv run pytest tests/unit/`.
- Run `uv run python main.py run` và kiểm tra chất lượng candidate.

**Kế hoạch Hoàn tác (Rollback):**
- `git checkout` hoặc `git revert` nếu gặp sự cố.
