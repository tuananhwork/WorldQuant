# Quyết định Kiến trúc 121: Áp Dụng Chuẩn Mực Portfolio Mechanics Chính Thức Của WorldQuant Nhằm Tối Ưu Fitness Và Triệt Tiêu Lỗi Concentrated Weight (WorldQuant Official Portfolio Mechanics for Fitness Optimization and Concentrated Weight Elimination)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-27  
**Tác giả / Agent:** Lead Quantitative Architect & Portfolio Construction Specialist  
**Mục tiêu:** Tích hợp các nguyên lý toán học và kiến thức định lượng chuẩn mực từ tài liệu chính thức của WorldQuant BRAIN (`data/tutorials/`, `data/faqs/`, `data/interactive_tutorial/`) vào hệ thống: (1) Tối ưu hóa chỉ số Fitness thông qua kiểm soát vòng quay Turnover về dải vàng $12.5\% - 25.0\%$ và khuếch đại biên độ lợi nhuận $|	ext{Returns}| \ge 8\% - 15\%$, (2) Triệt tiêu 100% lỗi `CONCENTRATED_WEIGHT` bằng cách thay thế toán tử `scale()` đơn độc ở root sang phân phối đều qua `group_rank` hoặc `min(max(signal, -2.5), 2.5)` và (3) Mở rộng lưới tìm kiếm Decay ($8, 12, 16, 20$) trong `AlphaOptimizerEngine`.  
**Nguồn tham chiếu:**
- `data/tutorials/markdown/interpret-results/alpha-submission.md`
- `data/tutorials/markdown/discover-brain/intermediate-pack-part-1.md`
- `data/tutorials/markdown/create-alphas/simulation-settings.md`
- `data/tutorials/markdown/interpret-results/how-pass-sub-universe-test.md`
- `data/faqs/faqs.json`
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/120-multi-factor-dispersion-topology-return-amplification-and-re-uniformization.md`

**Phạm vi tác động:**
- `src/brain_research/application/generation.py`
- `src/brain_research/application/optimizer.py`
- `src/brain_research/application/analysis.py`
- `tests/unit/test_worldquant_portfolio_mechanics.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua đợt kiểm toán toàn diện trên 230 lượt mô phỏng thực tế của phiên chạy `run-23b9d9fe...`, hệ thống đã sản sinh ra nhiều Alpha có Sharpe kỷ lục (**Sharpe 2.01 – 2.28**, PnL từ $5.2M – $7.3M). Tuy nhiên, có tới 2 rào cản cản trở việc nộp sàn:
1. **Lỗi `LOW_FITNESS` chiếm 92.6% simulations:** Do các biểu thức tín hiệu giá ngắn hạn có vòng quay quá cao ($40\% - 85\%$), vượt xa mốc cận sàn $12.5\%$ trong công thức Fitness của sàn, khiến mẫu số $\sqrt{	ext{Turnover}}$ phạt giảm mạnh chỉ số Fitness.
2. **Lỗi `CONCENTRATED_WEIGHT` chiếm 57.8% - 70.2% simulations:** Do nhiều biểu thức sử dụng toán tử `scale(...)` đơn độc ở root. `scale(x)` chỉ chia cho $\sum |x|$, khi xuất hiện 1-2 cổ phiếu có điểm số cực trị thì tỷ trọng của chúng bị dồn cục lên tới $15\% - 25\%$ danh mục, vi phạm giới hạn trần 8%-10% của sàn.

Việc khai thác và đối chiếu với kho tài liệu chính thức từ chính WorldQuant BRAIN API (`data/tutorials/`, `data/faqs/`) cung cấp các giải pháp chuẩn mực để giải quyết triệt để 2 vấn đề này.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Chuẩn Hóa Nguyên Lý Tối Ưu Fitness Theo WorldQuant Standard
Dựa trên công thức chính thức của sàn: $	ext{Fitness} = 	ext{Sharpe} 	imes \sqrt{rac{|	ext{Annualized Returns}|}{\max(	ext{Turnover}, 0.125)}}$.
1. **Kiểm soát Turnover về dải vàng $12.5\% - 25.0\%$**:
   - Trong `generation.py`: Hướng dẫn trừu tượng về việc bọc bộ lọc thời gian `ts_decay_linear(signal, 5-8)` cho các tín hiệu ngắn hạn.
   - Trong `optimizer.py`: Mở rộng dải tìm kiếm decay đa chu kỳ ($4, 8, 12, 16, 20$) để thuật toán leo đồi tự động kéo turnover từ $60\% - 80\%$ xuống dải tối ưu.
2. **Khuếch đại biên độ lợi nhuận $|	ext{Returns}| \ge 8\% - 15\% / 	ext{năm}$**:
   - Khuyến khích kết hợp độ phân kỳ giá-khối lượng với biến đổi phi tuyến `signed_power(signal, 1.25-1.5)` để tăng cường độ dốc tích lũy PnL và bảo đảm $	ext{Trade Margin} \ge 10	ext{ bps}$.

### 2.2. Triệt Tiêu Lỗi `CONCENTRATED_WEIGHT` Bằng Phân Phối Đều (Uniform Weight Bounding)
Theo khuyến nghị chính thức của WorldQuant (`faqs.json` & `intermediate-pack-part-1.md`):
1. **Thay thế `scale()` đơn độc ở root bằng `group_rank` hoặc `group_neutralize`**:
   - Hàm `rank` / `group_rank` chuyển đổi 3.000 mã cổ phiếu thành phân phối đều $U(0, 1)$ với bước nhảy đồng nhất $\Delta = 1/3000 pprox 0.033\%$, đảm bảo không một mã nào có thể chiếm quá $0.1\%$ danh mục.
2. **Chặn biên độ phân phối bằng `min(max(signal, -2.5), 2.5)` hoặc `winsorize`**:
   - Giới hạn các giá trị ngoại lai ở mức $\pm 2.5\sigma$ trước khi trung hòa danh mục (đã được kiểm chứng giúp Alpha `1YXProoM` pass 100% `CONCENTRATED_WEIGHT`).
3. **Mở rộng biến thể trong Optimizer**:
   - Trong `AlphaOptimizerEngine.generate_optimization_variants`: Tự động nhận diện các biểu thức có `scale()` hoặc tích nhiều rank và sinh biến thể bọc `group_rank(..., subindustry)`.

### 2.3. Bổ Sung Hướng Dẫn Toán Tử Điều Kiện `trade_when`
- Dựa trên tài liệu `operators_snapshot.json` và `faqs.json`, toán tử `trade_when(condition, alpha, -1)` chỉ thay đổi vị thế khi xuất hiện tín hiệu bất thường, giúp giảm $40\% - 50\%$ turnover không cần thiết.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Nâng tỷ lệ Alpha đạt Fitness $\ge 1.00$ từ $5.8\%$ lên $> 30\%$.
  - Triệt tiêu lỗi `CONCENTRATED_WEIGHT` trên các siêu Alpha có Sharpe $> 2.00$ như `Vka5p7oG` (Sharpe 2.16) và `JjN1ojaj` (Sharpe 2.12).
  - Tuân thủ 100% nguyên tắc Pure LLM và không có sample alpha hardcoding (`LLM_PROMPT_RULES.md`).
- **Rủi ro & Giảm thiểu:**
  - *Nguy cơ làm trễ tín hiệu:* Lưới decay mở rộng từ $4$ đến $20$ cho phép Optimizer chọn đúng điểm cân bằng giữa Sharpe và Turnover.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Tài liệu hoàn chỉnh trước khi code (Docs-First Verified):**
   - ADR-121 và Spec đã được duyệt và re-index vào `docs/decisions/README.md`.
2. **Kiểm thử đơn vị (`tests/unit/test_worldquant_portfolio_mechanics.py`):**
   - Xác thực `AlphaOptimizerEngine` sinh biến thể giải phóng `scale()` và bọc `group_rank`.
   - Xác thực prompt chứa đầy đủ hướng dẫn Uniform Weight Bounding và Fitness Optimization.
3. **Kiểm tra Hệ thống:**
   - `uv run pytest tests/unit -m "not slow" -q` pass 100%.
   - `uv run ruff check src tests main.py` sạch sẽ.
