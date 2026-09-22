# Quyết định Kiến trúc 69: Chiến Lược Prompting Khuếch Đại Lực Đẩy Alpha và Chống Thoái Hóa Tín Hiệu (Alpha Conviction Amplification & Anti-Dilution Prompting Strategy)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-21  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Xóa bỏ toàn bộ các chỉ thị mang tính nén phẳng tỷ trọng (Over-smoothing / Rank Stacking Directives) trong Prompt của LLM Refiner; thiết lập nguyên lý Khuếch đại Lực đẩy Tín hiệu (Conviction Amplification) và Rào chắn Chống Chồng lớp Toán tử Phòng thủ (Anti-Dilution Guard) nhằm thúc đẩy LLM tối đa hóa tỷ lệ Sharpe, Fitness và PnL In-Sample mà không vi phạm quy tắc không hardcode công thức mẫu (`LLM_PROMPT_RULES.md`).  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/decisions/68-composite-pareto-batch-selection-and-lineage-peak-rollback.md`
- `src/brain_research/agents/alpha_agent.py`
**Phạm vi tác động:**
- `src/brain_research/agents/alpha_agent.py`
- `tests/unit/test_alpha_refiner_llm.py`
- `docs/decisions/README.md`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

1. **Hiện Tượng Thoái Hóa Tín Hiệu Qua Các Thế Hệ (Signal Dilution)**:
   - Trong các lượt chạy tiến hóa đa tầng (Multi-turn Refinement), chỉ số Sharpe và PnL của Alpha thường đạt đỉnh ở Thế hệ 0–1 (Sharpe 1.1–1.4, PnL > $3M), sau đó có xu hướng giảm dần ở các thế hệ sau (Sharpe tụt xuống 0.5–0.6, PnL giảm về $1.0M–$1.2M).
2. **Nguyên Nhân Gốc Rễ Từ Prompt Phòng Thủ Quá Mức**:
   - Prompt Refiner hiện tại chứa các chỉ thị thuần phòng thủ: *"Apply cross-sectional rank compression, uniform group quantization, or distribution clipping (truncate, scale, group_rank) to smooth out extreme weights..."*.
   - Hậu quả: LLM liên tục bọc 5–6 lớp toán tử (`scale(min(max(group_neutralize(group_rank(...))))))`), làm phẳng các đuôi phân phối bất thường (Fat Tails) — nơi sinh ra lợi nhuận cốt lõi của Alpha.
3. **Yêu Cầu Nghiêm Ngặt Về Quy Tắc Prompt (`LLM_PROMPT_RULES.md`)**:
   - 100% Pure Standard English.
   - Tuyệt đối **KHÔNG hardcode công thức mẫu**, không đưa ra công thức gợi ý cụ thể làm mất tính sáng tạo và gây thiên lệch (Zero Formula Recipe Hardcoding).

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1 Gỡ Bỏ Hoàn Toàn Các Chỉ Thị Nén Phẳng Phân Phối
* Xóa bỏ mọi từ khóa chỉ đạo LLM nén tỷ trọng (`rank compression`, `flattening`, `distribution clipping`).
* Không định hướng LLM bọc thêm các hàm phòng thủ nếu không cần thiết.

### 2.2 Thiết Lập Rào Chắn "Chống Chồng Lớp Toán Tử" (Anti-Dilution Guard)
Đưa vào System Prompt quy tắc toán học:
> **"Anti-Dilution Principle: Do NOT stack redundant nested cross-sectional ranking or scaling wrappers (such as wrapping expressions in multiple layers of rank, group_rank, scale, or clipping). Excessive operator nesting squashes the non-linear tail spread and dilutes predictive alpha signal into noise."**

### 2.3 Thiết Lập Chế Độ "Khuếch Đại Lực Đẩy Alpha" (Alpha Conviction Amplification Mode)
Hướng dẫn LLM tập trung vào 3 nguyên lý kinh tế định lượng:
1. **Conviction Gradient Amplification**: Khuếch đại độ phân hóa giữa nhóm tài sản tốt nhất (Long) và kém nhất (Short) để tối đa hóa Sharpe và biên lợi nhuận (Margin).
2. **Conditional Activation & Capital Efficiency**: Ưu tiên sử dụng toán tử điều kiện và cơ chế kích hoạt theo biến cố (Conditional Trade Execution) để phân bổ vốn quyết liệt vào các cơ hội có độ tin cậy cao, giữ trạng thái trung lập trong giai đoạn thị trường nhiễu (vừa tăng Sharpe vừa giảm Turnover tự nhiên).
3. **Nonlinear Orthogonal Interaction**: Tận dụng tương tác nhân/phi tuyến giữa động lượng giá-khối lượng và các yếu tố chất lượng cơ bản để tạo lực đẩy tín hiệu mạnh mẽ.

---

## 3. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

1. **AC-1 (Zero Formula Hardcoding & 100% English)**: Toàn bộ prompt của `AlphaAgent` tuân thủ 100% tiếng Anh chuẩn, không chứa bất kỳ ví dụ công thức mẫu cụ thể nào.
2. **AC-2 (Anti-Dilution Guard Verification)**: Prompt chứa rõ ràng chỉ thị cấm lồng ghép toán tử phẳng dư thừa.
3. **AC-3 (Test Suite Pass Rate 100%)**: Toàn bộ unit tests và linter checks đạt 100% (`uv run pytest tests/unit -m "not slow" -q`, `uv run ruff check src tests main.py`).
4. **AC-4 (Empirical Execution)**: Chạy vòng lặp tự hành `main.py run --loop --max-iterations 10` và audit trace xác nhận các thế hệ sau giữ vững lực đẩy tín hiệu.
