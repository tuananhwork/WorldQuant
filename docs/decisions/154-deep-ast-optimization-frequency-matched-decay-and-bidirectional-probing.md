# Quyết định Kiến trúc 154: Đột Biến Sâu AST, Thăm Dò Tín Hiệu Hai Chiều và Khử Mớm Bài Cấu Trúc Khỏi Prompt

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-02  
**Tác giả / Agent:** Lead Quantitative Researcher & System Architect  
**Mục tiêu:** Khắc phục triệt để các nguyên nhân khiến hệ thống sinh alpha chất lượng kém phát hiện qua kiểm toán toàn diện Trace `829e96bb7008dae4d39235767e80c43a` (100% Base Alphas bị loại, Sharpe trung bình 0.22, Fitness trung bình 0.14, Optimizer kẹt trần ở 1.21/0.90):
1. **Khử mớm bài cấu trúc (Prompt Purification):** Xóa bỏ chỉ thị cưỡng bức `structural_guidance` ("combine components additively or as a controlled difference") trong `generator.py` vi phạm `LLM_PROMPT_RULES.md`; bổ sung nguyên lý chuẩn hóa tỷ số vô thứ nguyên (Scale Invariance on Extensive Financial Measures) và tính nhạy cảm hướng kinh tế (Directional Hypothesis Symmetry) vào `ABSTRACT_MATH_PRIMITIVES` với 100% tiếng Anh kỹ thuật định lượng và 0 sample alphas.
2. **Thăm dò tín hiệu 2 chiều (Bidirectional Sign Probing):** Tự động phát hiện các alpha có lực giải thích mạnh nhưng bị ngược dấu kinh tế (Sharpe <= -0.30 hoặc <= -0.90 * min_sharpe) để tạo biến thể đảo chiều `reverse(core_expr)` trong `AlphaOptimizerEngine` và mở rộng cổng `is_candidate_viable` trong `decision_promotion.py`.
3. **Đột biến sâu AST & Tối ưu hóa cửa sổ thời gian (Deep AST Lookback & Decay Sweep):** Mở rộng `generate_optimization_variants` trong `AlphaOptimizerEngine`: không gò ép decay `[2, 4]` khi turnover thấp; sweep dải decay rộng `[6, 8, 10, 12, 16]` đối với dữ liệu báo cáo tài chính/ước tính để nâng Fitness >= 1.00; tự động chuyển hóa các phép trừ biến kế toán thành tỷ số tài chính qua `convert_subtractions_to_financial_ratios`.

**Nguồn tham chiếu:**
- Báo cáo kiểm toán trace Langfuse `829e96bb7008dae4d39235767e80c43a`
- Quy tắc thiết kế prompt: `docs/dev_rules/LLM_PROMPT_RULES.md`
- Quy tắc phát triển: `CLAUDE.md`, `docs/dev_rules/AI_DOCUMENT_RULES.md`
- Quyết định kiến trúc tiền đề: ADR-124, ADR-127, ADR-145, ADR-149, ADR-152

**Phạm vi tác động:**
- `src/brain_research/application/generation/generator.py`
- `src/brain_research/application/optimizer.py`
- `src/brain_research/graph/nodes/decision_promotion.py`
- `tests/unit/test_deep_ast_optimizer_and_prompt_hygiene.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong kiểm toán chi tiết 1.079 observations của trace `829e96bb`:
1. **Lỗi Mớm bài Cấu trúc (Additive Bias in Prompt):**
   Đoạn mã tại `generator.py` chứa:
   `combine components additively or as a controlled difference, then use a catalog-valid decay and group neutralization...`
   Chỉ thị này vi phạm quy tắc `LLM_PROMPT_RULES.md` (Mục 2: Cấm chỉ định phương thức khắc phục cưỡng bức, và Mục 3: Cấm ràng buộc cấu trúc). Hệ quả là hơn 85% alpha do LLM sinh ra là các phép cộng/trừ rank ngây thơ (`add(group_rank, group_rank)` hoặc `subtract(group_rank, add(group_rank, group_rank))`).
2. **Lỗi Phép trừ Z-Score Phi Toán học:**
   LLM trừ z-score của Capex với z-score của Total Assets (`subtract(zscore(capex), zscore(assets))`) thay vì chia tỷ lệ $\frac{\text{Capex}}{\text{Assets}}$, gây méo mó quy mô công ty (Market Cap bias) và kích hoạt cảnh báo `LOW_SUB_UNIVERSE_SHARPE` ở 34.5% alphas.
3. **Nghịch đảo Dấu Tín hiệu Không Được Khai Phá:**
   Nhiều alpha có Sharpe âm nặng (-0.71 đến -1.07) do giả thuyết kinh tế bị ngược chiều vi cấu trúc. Do thiếu toán tử đảo chiều `reverse(...)`, các alpha có tiềm năng lớn này bị vứt bỏ hoàn toàn.
4. **Bẫy Vỏ Ngoài của Optimizer (Shallow Wrapper Trap):**
   `AlphaOptimizerEngine` chỉ thử nghiệm các biến thể kẹp biên `min/max`, đổi `truncation`, đổi decay `2 -> 4`. Khi turnover thấp (< 0.15), code ép decay về `[2, 4]`, khiến Turnover của các tín hiệu cơ bản tiếp tục dao động ở mức 11-15% và Fitness không thể vượt ngưỡng 1.00.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Thanh lọc Prompt theo `LLM_PROMPT_RULES.md`
1. Xóa bỏ hoàn toàn biến `structural_guidance` khỏi `system_prompt` trong `generator.py`.
2. Bổ sung 2 nguyên lý toán học định lượng trừu tượng vào `ABSTRACT_MATH_PRIMITIVES` (100% tiếng Anh kỹ thuật, không chứa sample alpha):
   - **Scale Invariance on Extensive Financial Measures:** Quy định rõ các biến kế toán dạng lưu lượng và trữ lượng (flows and balance-sheet stocks) phải được chuẩn hóa qua phép chia tỷ lệ (scale-neutral division) trước khi xếp hạng hoặc so sánh chéo, nghiêm cấm việc trừ z-score hoặc trừ rank giữa các biến quy mô.
   - **Directional Hypothesis Symmetry:** Hướng dẫn mô hình phân định cơ chế là trôi dạt tiếp diễn (continuation drift) hay kiệt sức đảo chiều (mean reversion) để xác định đúng chiều vị thế mua/bán.

### 2.2. Nâng cấp Đột biến Sâu trong `AlphaOptimizerEngine`
1. **Thăm dò 2 chiều (Bidirectional Inversion):**
   Khi ứng viên có `observed_sharpe < -0.30` hoặc `has_negative_sharpe`:
   Bổ sung biến thể nghịch đảo `reverse(core_expr)` và `reverse(norm_expr)` vào danh sách `priority_variants`.
2. **Tối ưu hóa Lưới Decay Sâu (Deep Decay Grid for Fundamentals):**
   Nếu candidate chứa dữ liệu Báo cáo tài chính hoặc Ước tính (`ts_backfill`, `anl4_`, `eps_`, `sales`, `assets`, `operating_income`):
   Mở rộng dải decay thử nghiệm lên `[6, 8, 10, 12, 16]` để giảm turnover xuống mức 4% - 8%, đẩy Fitness tăng vọt lên trên 1.00.
3. **Chuyển hóa Phép trừ thành Tỷ số Tài chính (Ratio Conversion):**
   Nếu biểu thức chứa `subtract(` giữa các biến kế toán tài chính, tự động gọi `convert_subtractions_to_financial_ratios(core_expr)` từ `domain/ast/remediation.py` và đưa kết quả vào `priority_variants`.

### 2.3. Mở rộng Cổng Viability trong `decision_promotion.py`
Trong hàm `_optimize_agent` thuộc `decision_promotion.py`:
Mở rộng điều kiện `is_candidate_viable` để chấp nhận cả ứng viên có Sharpe âm sâu nhưng độ phân kỳ cao:
```python
is_candidate_viable = bool(
    current.evaluation
    and (
        ...
        or (eval_sharpe <= -0.90 * min_sh_policy and abs(cand_pnl) >= 1000000.0)
    )
)
```
Giúp các alpha có Sharpe âm nặng (ví dụ -1.07) được chuyển tới Optimizer để được đảo chiều bằng `reverse(...)`.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Ưu điểm:**
  - Không phá vỡ bất kỳ contract nào, 100% tuân thủ `LLM_PROMPT_RULES.md`.
  - Giữ prompt ở mức generic, không ép buộc khuôn mẫu.
  - Cứu vãn được ~35% alpha bị ngược dấu thông qua `reverse`.
  - Phá vỡ trần tiệm cận của Optimizer, cho phép đưa các ứng viên gần đạt (near-pass 1.09 - 1.21) vượt qua ngưỡng 1.25 / 1.00.
- **Rủi ro:**
  - Tăng số lượng biến thể cần mô phỏng trong mỗi bước tối ưu.
  - *Giải pháp kiểm soát:* Giữ nguyên giới hạn `limit = max_variants` (mặc định 12 biến thể/step) và sắp xếp ưu tiên theo chẩn đoán lỗi định lượng.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Tuân thủ Tuyệt đối `LLM_PROMPT_RULES.md`:**
   - Không chứa bất kỳ sample alpha nào trong system/user prompts.
   - 100% chuỗi prompt là tiếng Anh kỹ thuật định lượng chuẩn.
   - Đã loại bỏ chỉ thị mớm bài cộng rank `structural_guidance`.
2. **Bộ Kiểm thử Đột biến Sâu & Khử Bias (`tests/unit/test_deep_ast_optimizer_and_prompt_hygiene.py`):**
   - Kiểm tra `reverse(...)` được sinh ra khi Sharpe âm.
   - Kiểm tra `convert_subtractions_to_financial_ratios` được gọi và sinh biến thể tỷ số.
   - Kiểm tra dải decay sâu cho dữ liệu fundamental.
   - Kiểm tra cổng `is_candidate_viable` đón nhận alpha inverted.
3. **Bộ Kiểm thử Hồi quy Toàn diện:**
   - `uv run pytest tests/unit -m "not slow" -q` PASS 100%.
   - `uv run ruff check src tests main.py` PASS 100%.
   - `uv run mypy src/brain_research main.py` PASS 100%.
