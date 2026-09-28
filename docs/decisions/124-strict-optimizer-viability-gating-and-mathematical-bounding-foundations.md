# ADR 124: Siết Chặt Cổng Kích Hoạt Optimizer (Strict Viability Gate) và Cơ Sở Toán Học Cho Chuẩn Bounded Decay Grid

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-27  
**Mục tiêu:** Loại bỏ các ngưỡng kích hoạt lỏng lẻo (legacy $0.30, 0.65$ Sharpe) tại Cổng 1 (`is_candidate_viable`) để bảo toàn hạn ngạch mô phỏng (Simulation Quota) cho các Alpha thực sự có tiềm năng; đồng thời chuẩn hóa và ghi nhận cơ sở toán học xác suất cho hai trụ cột của Tầng 2: Giới hạn phân phối $[-2.5\sigma, +2.5\sigma]$ và Lưới suy giảm thời gian (Decay Grid).  
**Nguồn tham chiếu:**
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/decisions/122-pure-llm-diagnostic-guided-alpha-optimizer-and-anti-deadlock-promotion.md`
- `docs/decisions/123-worldquant-subuniverse-scaling-prompt-debiasing-and-dynamic-threshold-injection.md`
**Phạm vi tác động:**
- `src/brain_research/graph/nodes/decision_promotion.py`
- `src/brain_research/application/optimizer.py`
- `tests/unit/test_strict_optimizer_viability_gating.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua đánh giá kiểm toán kiến trúc hệ thống, phát hiện 2 điểm nghẽn cần chuẩn hóa:

1. **Cổng 1 Kích Hoạt Optimizer Quá Thoáng Tay (`is_candidate_viable`)**:
   - Ở các phiên bản trước, `is_candidate_viable` kích hoạt Optimizer khi `eval_sharpe >= 0.65` hoặc `cand_pnl > 200,000.0 and eval_sharpe >= 0.30`.
   - **Hậu quả**: Các Candidate thô có Sharpe thấp ($0.30 - 0.65$) phần lớn là nhiễu ngẫu nhiên của thị trường. Việc cho `AlphaOptimizerEngine` sinh $12 - 16$ biến thể mô phỏng cho các Alpha này gây lãng phí nghiêm trọng hạn ngạch mô phỏng sàn, làm cạn kiệt ngân sách vòng lặp và kích hoạt trần Rate Limit (HTTP 429).

2. **Cơ Sở Toán Học Của Tầng 2 Bounding & Decay Grid Cần Được Minh Bạch Hóa**:
   - Cần chuẩn hóa luận cứ toán học giải thích tại sao giới hạn tín hiệu là $[-2.5, 2.5]$ và tại sao lưới Decay là $[2, 4, 6, 8, 12, 16, 20]$.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Siết Chặt Cổng Viability Gate
- Thay thế các ngưỡng lỏng lẻo bằng **Quy tắc 3 Điều Kiện Siết Chặt (Strict 3-Way Viability Gate)**:
  Optimizer CHỈ được phép kích hoạt khi Candidate thỏa mãn một trong 3 điều kiện:
  1. **Đã Pass In-Sample**: `current.evaluation.passed == True` (để tối đa hóa PnL/Sharpe/Fitness).
  2. **Cận Đạt (Near-Pass Boundary)**: $\text{Sharpe} \ge 0.90 \times \text{Policy Min Sharpe}$ (ví dụ: $\ge 1.125$ trên sàn $1.25$) VÀ $\text{Fitness} \ge 0.70 \times \text{Policy Min Fitness}$ (ví dụ: $\ge 0.70$).
  3. **Tín hiệu Lợi nhuận Vượt Trội**: $\text{PnL} \ge \$1,000,000$ VÀ $\text{Sharpe} \ge 1.00$.
- Toàn bộ các trường hợp có Sharpe $< 1.00$ hoặc PnL nhỏ đều bị từ chối kích hoạt Optimizer để bảo toàn hạn ngạch mô phỏng.

### 2.2. Cơ Sở Toán Học Của Bounding $[-2.5, 2.5]$ (Standard Normal Truncation)
- **Luận cứ Xác suất Thống kê**:
  - Đối với một biến ngẫu nhiên chuẩn hóa $Z \sim \mathcal{N}(0, 1)$, khoảng $[-2.5\sigma, +2.5\sigma]$ chiếm **$98.76\%$** diện tích khối xác suất (tương ứng với phân vị $0.62\%$ đến $99.38\%$).
  - Điểm cắt $\pm 2.5\sigma$ là chuẩn mực kinh điển trong lý thuyết **Winsorization / Extreme Value Theory (EVT)**:
    - Loại bỏ $1.24\%$ phần đuôi ngoại lai (fat-tail outliers) do các sự kiện cá biệt (Black Swan, cổ phiếu bị thâu tóm, lỗi số liệu) gây ra hiện tượng trọng số danh mục dồn đột biến vào 1 mã cổ phiếu (`CONCENTRATED_WEIGHT > 10%`).
    - Đồng thời bảo toàn $98.76\%$ độ biến thiên thực sự của tín hiệu, không làm phẳng đuôi phân phối (distribution flattening) như khi cắt quá hẹp ở $\pm 1.5\sigma$ hay $\pm 2.0\sigma$.

### 2.3. Cơ Sở Toán Học Của Lưới Decay $[2, 4, 6, 8, 12, 16, 20]$
- **Luận cứ Chu kỳ Chu chuyển Vốn (Capital Turnover & Half-Life Calibration)**:
  - Công thức Fitness chính thức của WorldQuant BRAIN:
    $$\text{Fitness} = \text{Sharpe} \times \sqrt{\frac{|\text{Returns}|}{\max(\text{Turnover}, 0.125)}}$$
  - Mức chặn sàn $\text{Turnover} = 12.5\%$ chia không gian chu kỳ đầu tư thành các dải tần số:
    1. **Decay = 2, 4**: Dành cho tín hiệu giá/khối lượng tần số cao (High-Frequency Price-Volume Reversal, chu kỳ $2-4$ ngày), đưa Turnover từ $80\%$ về dải $30\%-45\%$.
    2. **Decay = 6, 8**: Dành cho tín hiệu đà giá và biến động trung hạn (Medium-Frequency Momentum, chu kỳ $1-2$ tuần), đưa Turnover rơi chuẩn vào **Dải Vàng 12.5% - 25.0%** để tối đa hóa hàm căn bậc hai của Fitness.
    3. **Decay = 12, 16, 20**: Dành cho tín hiệu báo cáo tài chính và đồng thuận phân tích (Low-Frequency Fundamental & Analyst Revisions, chu kỳ $1$ tháng), duy trì Trade Margin cao $\ge 20\text{ bps}$ và triệt tiêu phí giao dịch thực tế.

---

## 3. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria)

1. `tests/unit/test_strict_optimizer_viability_gating.py` bao phủ:
   - Candidate có Sharpe 0.35 hoặc 0.65 bị chặn không cho kích hoạt Optimizer.
   - Candidate có Sharpe 1.15 và Fitness 0.75 kích hoạt thành công Near-Pass Viability.
   - Candidate đã Pass In-Sample kích hoạt thành công để leo đồi Pareto.
2. Linter `uv run ruff check src tests main.py` vượt qua không lỗi.
3. Toàn bộ test suite pass 100%.
