# Quyết định Kiến trúc 145: Khắc Phục Concentrated Weight do Options Sparsity, Khử Cảnh Báo Units và Kích Hoạt Tức Thì Elite Optimizer Cho Alpha Đỉnh Cao

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-30  
**Tác giả / Agent:** Principal Quantitative Architect & Research Engineer  
**Mục tiêu:** Nâng cấp Alpha đã đạt đỉnh Sharpe 1.29 và PnL $2.81M trong Trace `6061cde9b53cb090193a75fba7af3600` vượt qua 2 rào cản cuối cùng (`CONCENTRATED_WEIGHT` và `LOW_FITNESS`) để chính thức đủ điều kiện nộp bài lên WorldQuant Brain:
1. **Khử rào cản `CONCENTRATED_WEIGHT` do dữ liệu Options thưa thớt (Options Sparsity):** Bổ sung hướng dẫn và ưu tiên các biến biến động nội nhật liên tục 100% trên TOP3000 (`parkinson_volatility_20`, `garman_klass_volatility`, `divide(subtract(high, low), vwap)`, `turnover`) thay vì nhân trực tiếp với biến options đơn lẻ thưa thớt (`option_breakeven`, `pcr_oi`).
2. **Khử triệt để cảnh báo `UNITS: WARNING` trên hàm `max`:** Cấm so sánh `max(Price_field, small_constant)` (ví dụ `max(ts_delay(close, 1), 0.001)`); chuẩn hóa sang phép biến đổi logarit bảo toàn thứ nguyên `subtract(log(open), log(ts_delay(close, 1)))` hoặc sử dụng trường tỷ suất sinh lời chuẩn hóa `returns`.
3. **Kích hoạt Tức thì `optimize_agent` khi Alpha đạt Sharpe $\ge 1.20$:** Trong `decision_nodes.py`, khi ứng viên đạt Sharpe $\ge 1.20$ và PnL $\ge \$500,000$, ưu tiên giữ nguyên ứng viên xuất sắc đó để định tuyến vào `optimize_agent` thực hiện leo đồi Pareto (dò tìm lưới decay 10-25 ngày để hạ Turnover từ 67% xuống 15-25% và nâng Fitness từ 0.37 lên $\ge 1.00$), chấm dứt việc tự động mutate làm biến dạng và suy thoái tín hiệu đỉnh cao.

**Nguồn tham chiếu:**
- `docs/plans/2026-09-30-anti-concentration-and-elite-optimization.md`
- `tests/unit/test_anti_concentration_adr145.py`

**Phạm vi tác động:**
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/application/generation.py`
- `src/brain_research/agents/alpha_agent.py`
- `src/brain_research/application/ast_validator.py`
- `src/brain_research/graph/nodes/persistence_nodes.py`
- `tests/unit/test_anti_concentration_adr145.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong Trace `6061cde9b53cb090193a75fba7af3600`, hệ thống đã đạt bước tiến lớn: mô phỏng 16 biểu thức Alpha thực tế và đạt đỉnh **Sharpe 1.29**, **PnL +$2,813,274 USD**, `LOW_SHARPE: PASS`, `LOW_SUB_UNIVERSE_SHARPE: PASS` (1.02). Tuy nhiên, ứng viên đỉnh cao này vẫn trượt nộp bài vì 2 rào cản định lượng:
1. **Dồn tỷ trọng do Options thưa thớt (`CONCENTRATED_WEIGHT`):** Dữ liệu quyền chọn cổ phiếu đơn lẻ (`option_breakeven`, `pcr_oi`) chỉ có sẵn ở một số ít mã vốn hóa lớn (Large-caps), nhưng rất thưa hoặc bằng 0 ở nhóm Mid/Small-caps trên TOP3000. Phép nhân trực tiếp làm 80% vũ trụ bị gạt bỏ, vốn bị dồn cục bộ vào vài mã lớn $\rightarrow$ vi phạm giới hạn rủi ro danh mục.
2. **Turnover cao làm giảm Fitness (`LOW_FITNESS` = 0.37 < 1.00):** Do dùng decay ngắn (6 ngày), turnover lên tới 67.95%, kéo Fitness xuống 0.37 theo công thức $\text{Fitness} = \text{Sharpe} \times \sqrt{|\text{Returns}| / \max(\text{Turnover}, 0.125)}$.
3. **Cảnh báo `UNITS: WARNING`:** Biểu thức dùng `max(ts_delay(close, 1), 0.001)` so sánh biến giá (`Unit[Price:1]`) với hằng số không thứ nguyên (`Unit[]`).
4. **Bỏ sót tối ưu hóa cho Alpha đỉnh cao:** Khi ứng viên đạt Sharpe 1.29 và PnL $2.81M, node `decision_nodes.py` tự động sinh ra các ứng viên mutate mới và xóa `evaluation = None`, khiến router phía sau không còn thấy `evaluation` để kích hoạt `optimize_agent`.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Khử Options Sparsity cho Đề tài Price & Volatility:**
   - Trong `generation.py` và `alpha_agent.py`: Khi khai phá đề tài `PRICE_MOMENTUM_REVERSAL` hoặc `VOLATILITY_RISK`, ưu tiên cung cấp và hướng dẫn LLM sử dụng các biến biến động nội nhật liên tục 100% trên TOP3000 (`parkinson_volatility_20`, `garman_klass_volatility`, `divide(subtract(high, low), vwap)`, `turnover`, `adv20`).
   - Bổ sung hướng dẫn: Khi kết hợp biến options thưa thớt, bắt buộc làm mượt cross-sectional (`group_rank`, `ts_backfill`) để bảo toàn phân bổ danh mục.
2. **Khử Cảnh Báo Units trên Mẫu Số Giá:**
   - Hướng dẫn LLM và AST Validator: Cấm so sánh `max(Price, constant)`. Khi tính biến động giá tương đối, dùng `returns` hoặc tỷ số logarit `subtract(log(open), log(ts_delay(close, 1)))`.
3. **Kích Hoạt Tức Thì `optimize_agent` Khi Alpha Đạt Sharpe $\ge 1.20$:**
   - Trong `decision_nodes.py`: Khi candidate hiện tại (hoặc best batch candidate) đạt `is_sharpe >= 1.20` và `is_pnl >= 500,000`, không mutate phân nhánh, mà gán `chosen_decision = StrategicDecisionType.PROMOTE` (hoặc giữ nguyên candidate) để chuyển tiếp thẳng vào `optimize_agent` thực hiện leo đồi Pareto hạ Turnover và nâng Fitness lên $\ge 1.00$.

---

## 3. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

- Bộ test suite `tests/unit/test_anti_concentration_adr145.py` đạt 100% PASS.
- `uv run ruff check src tests main.py` đạt chuẩn.
- `uv run python -m compileall -q src tests main.py` biên dịch thành công 100%.
