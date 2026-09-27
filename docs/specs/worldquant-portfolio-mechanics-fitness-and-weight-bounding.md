# Đặc tả Kỹ thuật: Chuẩn Mực Portfolio Mechanics WorldQuant Cho Fitness và Weight Bounding (ADR-121)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-27  
**Tác giả / Agent:** Lead Quantitative Architect & Portfolio Construction Specialist  
**Mục tiêu:** Đặc tả kỹ thuật cho việc áp dụng các nguyên lý định lượng từ tài liệu chính thống của WorldQuant BRAIN (`tutorials/`, `faqs/`) vào `generation.py`, `optimizer.py` và `analysis.py`.  
**Nguồn tham chiếu:**
- `docs/decisions/121-worldquant-official-portfolio-mechanics-fitness-turnover-and-weight-bounding.md`
- `data/tutorials/markdown/interpret-results/alpha-submission.md`
- `data/tutorials/markdown/discover-brain/intermediate-pack-part-1.md`
- `data/faqs/faqs.json`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`

---

## 1. Chi Tiết Thay Đổi Thiết Kế

### 1.1. `src/brain_research/application/generation.py`
Trong `ABSTRACT_MATH_PRIMITIVES`:
- **Nguyên lý Phân Bổ Tỷ Trọng Đều (Uniform Weight Bounding)**:
  - Hướng dẫn trừu tượng: Áp dụng các toán tử xếp hạng theo nhóm (`group_rank`, `group_neutralize`) hoặc giới hạn phân phối (`min(max(signal, -2.5), 2.5)`, `winsorize`) để đảm bảo $3.000$ mã cổ phiếu có tỷ trọng đồng đều $pprox 0.033\% - 0.1\%$, ngăn ngừa tuyệt đối lỗi `CONCENTRATED_WEIGHT` (vượt trần 8%-10% của sàn).
- **Nguyên lý Tối Ưu Hóa Fitness (Fitness Scaling & Turnover Floor)**:
  - Làm rõ cơ chế sàn: Fitness được tính theo $	ext{Sharpe} 	imes \sqrt{rac{|	ext{Returns}|}{\max(	ext{Turnover}, 0.125)}}$. Khi Turnover $> 12.5\%$, Fitness bị phạt giảm theo $1/\sqrt{	ext{Turnover}}$.
  - Hướng dẫn kết hợp biên độ lợi nhuận cao ($|	ext{Returns}| \ge 8\% - 15\%$) với chu kỳ làm mượt để duy trì Turnover trong vùng vàng $12.5\% - 20.0\%$.

### 1.2. `src/brain_research/application/optimizer.py`
Trong `generate_optimization_variants`:
1. **Khử Root `scale()` và Nhân Nhiều Rank**:
   - Khi phát hiện biểu thức có `scale()` ở root hoặc tích nhiều rank:
     Tự động sinh biến thể làm phẳng phân phối:
     ```python
     uniform_variant = f"group_neutralize(group_rank({unscaled_core}, {grp}), {grp})"
     decay_uniform_variant = f"ts_decay_linear(group_neutralize(group_rank({unscaled_core}, {grp}), {grp}), {decay})"
     ```
2. **Mở Rộng Lưới Tìm Kiếm Decay Đa Tầng**:
   - Thêm các nấc decay $4, 8, 12, 16, 20$ để tự động đưa turnover từ $60\% - 80\%$ về vùng $12.5\% - 25\%$.

### 1.3. `src/brain_research/application/analysis.py`
Trong `AlphaDiagnosticEngine`:
- Nâng cấp chẩn đoán định lượng khách quan cho lỗi `CONCENTRATED_WEIGHT` và `LOW_FITNESS` với phân tích đánh đổi toán học rõ ràng (Trade-off Analysis), không mớm công thức cụ thể.

---

## 2. Tiêu Chí Chấp Nhận (Acceptance Criteria)

- [x] Tài liệu đầy đủ theo chuẩn Docs-First trước khi triển khai code.
- [x] Toàn bộ hướng dẫn tuân thủ 100% tiếng Anh kỹ thuật và Zero Sample Bias (`LLM_PROMPT_RULES.md`).
- [x] Unit test và linting pass 100%.
