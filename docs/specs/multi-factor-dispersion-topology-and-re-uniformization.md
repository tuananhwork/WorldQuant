# Đặc tả Kỹ thuật: Cấu Trúc Đa Nhân Tố Phân Tán và Tái Lập Phân Phối Đều (ADR-120)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-27  
**Tác giả / Agent:** Lead Quantitative Architect & Quantitative Modeling Specialist  
**Mục tiêu:** Đặc tả chi tiết việc chuẩn hóa 2 nguyên lý định lượng trừu tượng (Multi-Factor Dispersion Topology và Return Magnitude Amplification) trong System Prompt (`generation.py`) và bổ sung biến thể Re-Uniformizing Distribution trong `AlphaOptimizerEngine.generate_optimization_variants` (`optimizer.py`).  
**Nguồn tham chiếu:**
- `docs/decisions/120-multi-factor-dispersion-topology-return-amplification-and-re-uniformization.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`

---

## 1. Chi Tiết Triển Khai

### 1.1. `src/brain_research/application/generation.py`
Trong `ABSTRACT_MATH_PRIMITIVES`:
- Bổ sung nguyên lý:
  - *Multi-Factor Dispersion Topology*: Hướng dẫn ưu tiên phép trừ/cộng vi phân tương đối (`subtract` / `add`) hoặc xếp hạng lại tích hợp để tránh bẫy lệch đuôi nhọn $U_1 \cdot U_2 \cdot U_3$.
  - *Return Dispersion & Fitness Scaling*: Hướng dẫn ghép cặp dữ liệu kế toán tĩnh với độ phân kỳ giá/VWAP ngắn hạn để gia tăng biên độ lợi nhuận $|	ext{Returns}| \ge 8\% - 15\%$, đưa Fitness vượt mốc $1.00$.

### 1.2. `src/brain_research/application/optimizer.py`
Trong `generate_optimization_variants`:
- Khi phát hiện biểu thức có chứa phép nhân nhiều thành phần phân nhóm / xếp hạng (như `multiply(group_rank(...), group_rank(...))` hoặc `scale(...)` ở root):
  - Sinh thêm biến thể tái lập phân phối đều:
    ```python
    re_uniform = f"ts_decay_linear(group_neutralize(group_rank({core_expr}, {detected_group}), {detected_group}), {detected_decay})"
    ```
  - Biến thể này giúp làm phẳng lại toàn bộ phân phối điểm số $U(0, 1)$, triệt tiêu lỗi `CONCENTRATED_WEIGHT`.

---

## 2. Tiêu Chí Chấp Nhận (Acceptance Criteria)

- [x] `AlphaOptimizerEngine` sinh tự động biến thể `group_rank` khi biểu thức có cấu trúc nhân nhiều rank.
- [x] Prompt chứa đầy đủ 2 nguyên lý định lượng trừu tượng mà không chứa bất kỳ sample formula nào.
- [x] Unit test và linting pass 100%.
