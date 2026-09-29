# Quyết định Kiến trúc 128: Tiêm Bối Cảnh Động Lực Học Chỉ Số Fitness và Cân Bằng Cửa Sổ Lookback trong Prompt LLM

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-28  
**Tác giả / Agent:** Principal Quantitative Architect & Research Engineer  
**Mục tiêu:** Bổ sung bối cảnh toán học động lực học của chỉ số Fitness ($	ext{Fitness} \propto 	ext{Sharpe} 	imes \sqrt{	ext{Returns}/	ext{Turnover}}$) và định hướng đồng bộ cửa sổ lookback/decay theo chu kỳ cập nhật dữ liệu vào System Prompt của AlphaGenerator và AlphaAgent nhằm hạ Turnover ($\le 10\%-15\%$) và nâng Fitness ($\ge 1.00$) đạt chuẩn Submittable Alpha trên WorldQuant Brain.  
**Nguồn tham chiếu:**
- `docs/plans/2026-09-28-fitness-dynamics-and-lookback-horizon-prompt-optimization.md`
- `docs/reports/2026-09-28-audit-datafields-theme-selection-and-refinement-bottlenecks.md`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
**Phạm vi tác động:**
- `src/brain_research/application/generation.py`
- `src/brain_research/agents/alpha_agent.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua thực nghiệm 106+ simulations trên sàn WorldQuant Brain:
- Nhiều Alpha đã đạt mức **Sharpe rất cao (1.30 – 1.48)** với PnL lên tới **+$4.96M** và Drawdown cực thấp (**3.67% – 8.57%**), vượt xa tiêu chuẩn `Sharpe >= 1.25`.
- Tuy nhiên, chỉ số **Fitness** bị kẹt ở mức **0.56 – 0.81** (chưa đạt ngưỡng $\ge 1.00$).
- **Nguyên nhân gốc rễ**: Modeler LLM sử dụng các cửa sổ lookback quá ngắn (3–5 ngày) cho các biến số dự báo tài chính vốn có chu kỳ cập nhật trung hạn (1–3 tháng), đẩy Turnover lên 25%–35% và làm suy giảm tỷ số căn bậc hai $\sqrt{	ext{Returns}/	ext{Turnover}}$.
- Prompt hiện tại chỉ nêu các ngưỡng mục tiêu tĩnh mà không giải thích cơ chế tương quan toán học của Fitness.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Tiêm khối trực giác toán học Fitness Dynamics vào System Prompt**:
   Giải thích rõ cho LLM: $	ext{Fitness} \propto 	ext{Sharpe} 	imes \sqrt{|	ext{Annualized\_Returns}| / 	ext{Turnover}}$.
2. **Hướng dẫn phân hóa Cửa sổ Lookback theo Chu kỳ Dữ liệu**:
   - Đối với dữ liệu kế toán (Fundamental) và dự báo phân tích (Analyst Consensus Revisions): Định hướng sử dụng lookback trung hạn (10–30 ngày) và decay (10–20 ngày).
   - Đối với dữ liệu vi cấu trúc giá/khối lượng (Price/Volume): Duy trì lookback ngắn đến trung hạn (1–10 ngày).
3. **Tuân thủ Tuyệt đối Quy chuẩn Prompt**:
   - 100% Standard Technical English.
   - Không chứa bất kỳ công thức mẫu hay đoạn code FASTEXPR cố định nào (Zero Sample Alpha Hardcoding).

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực**: Giúp Modeler và Generator chủ động thiết kế công thức có Turnover thấp (5%–15%), nâng cao tỷ suất Returns/Turnover, thúc đẩy Fitness bứt phá $\ge 1.00$ trên các công thức có Sharpe $\ge 1.25$.
- **Rủi ro & Biện pháp giảm thiểu**: Tránh can thiệp làm mất tính sáng tạo của LLM bằng cách giữ hướng dẫn ở mức toán học tổng quát (Generic Mathematical Intuition).

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Unit Test**: `tests/unit/test_fitness_dynamics_prompt_guidance.py` pass 100%.
2. **Không vi phạm Linter/Prompt Rules**: `uv run ruff check src tests main.py` pass 100%.
3. **Toàn bộ Test Suite**: `uv run pytest tests/unit -m "not slow" -q` pass 100%.
