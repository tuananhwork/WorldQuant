# Kế hoạch Khắc phục Cross-Run Candidate Memory & High-Performing Signal Lineage (Run 7)

**Trạng thái:** DRAFT  
**Ngày cập nhật:** 2026-09-16  
**Mục tiêu:** Nạp đầy đủ bộ nhớ Alpha hiệu năng cao (`HIGH_PERFORMING_SIGNAL_LINEAGE_TOPOLOGY`) từ các lượt chạy trước trong `ResearchMemory` (`promising_alphas`, `experiments` có Sharpe >= 0.80 hoặc PnL >= $1.0M) vào system/user prompt của `ExpressionAgent` trong `generation.py`.  
**Nguồn tham chiếu:**
- `docs/specs/prompt_context_audit_run7.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`

**Phạm vi thay đổi (Scope):**
1. `src/brain_research/application/generation.py`:
   - Mở rộng logic `validated_topology_section`: Không chỉ kiểm tra `submitted_alpha_exprs`, mà còn trích xuất `promising_alphas` và các biểu thức thí nghiệm trong `memory.experiments` có `Sharpe >= 0.80` hoặc `PnL >= $1,000,000`.
   - Tiêm phần ngữ cảnh `HIGH_PERFORMING_SIGNAL_LINEAGE_TOPOLOGY` này vào user prompt để LLM kế thừa các cấu trúc topology và bộ 2-3 nhân tố đã được chứng minh hiệu quả từ quá khứ (như Run 4 PnL $10.6M hay Run 6 Sharpe 1.10).

2. Unit Tests:
   - Thêm unit test kiểm tra `generation.py` nạp chính xác `promising_alphas` và `high_perf_exprs` vào `validated_topology_section`.

**Giả định (Assumptions):**
- Cung cấp cho LLM thông tin về các cấu trúc nhân tố có Sharpe/PnL cao trong quá khứ sẽ giúp LLM định hướng đúng phân bổ trường và toán tử ngay từ lượt đầu tiên, đẩy Sharpe vượt mốc 1.25.

**Tiêu chí Chấp nhận (Acceptance Criteria):**
1. Unit tests trôi qua 100%.
2. Prompt sinh biểu thức nạp chính xác bộ nhớ `HIGH_PERFORMING_SIGNAL_LINEAGE_TOPOLOGY`.
3. Trong lượt chạy tiếp theo, Candidate vượt ngưỡng Sharpe 1.25 và thực hiện nộp thành công trên WQ API.

**Kế hoạch Kiểm chứng (Verification):**
- Run `uv run pytest tests/unit/`.
- Run `uv run python main.py run`.
