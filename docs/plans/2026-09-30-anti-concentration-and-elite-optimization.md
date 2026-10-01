# Kế hoạch Giải quyết Triệt để Concentrated Weight do Options Sparsity, Khử Cảnh báo Units và Kích hoạt Elite Optimizer (Sau Trace 6061cde9)

- **Trạng thái:** PROPOSED
- **Ngày cập nhật:** 2026-09-30
- **Tác giả / Agent:** Principal Quantitative Architect & Research Engineer
- **Mục tiêu:** Nâng cấp Alpha đã đạt đỉnh Sharpe 1.29 và PnL $2.81M trong Trace `6061cde9b53cb090193a75fba7af3600` vượt qua 2 rào cản cuối cùng (`CONCENTRATED_WEIGHT` và `LOW_FITNESS`) để chính thức đủ điều kiện nộp bài lên WorldQuant Brain:
  1. **Khử rào cản `CONCENTRATED_WEIGHT` do dữ liệu Options thưa thớt (Options Sparsity):** Bổ sung hướng dẫn và ưu tiên các biến biến động nội nhật liên tục 100% trên TOP3000 (`parkinson_volatility_20`, `garman_klass_volatility`, `divide(subtract(high, low), vwap)`, `turnover`) thay vì nhân trực tiếp với biến options đơn lẻ thưa thớt (`option_breakeven`, `pcr_oi`).
  2. **Khử triệt để cảnh báo `UNITS: WARNING` trên hàm `max`:** Cấm so sánh `max(Price_field, small_constant)` (ví dụ `max(ts_delay(close, 1), 0.001)`); chuẩn hóa sang phép biến đổi logarit bảo toàn thứ nguyên `subtract(log(open), log(ts_delay(close, 1)))` hoặc sử dụng trường tỷ suất sinh lời chuẩn hóa `returns`.
  3. **Kích hoạt Tức thì `optimize_agent` khi Alpha đạt Sharpe $\ge 1.20$:** Trong `decision_nodes.py`, khi ứng viên đạt Sharpe $\ge 1.20$ và PnL $\ge \$500,000$, ưu tiên giữ nguyên ứng viên xuất sắc đó để định tuyến vào `optimize_agent` thực hiện leo đồi Pareto (dò tìm lưới decay 10-25 ngày để hạ Turnover từ 67% xuống 15-25% và nâng Fitness từ 0.37 lên $\ge 1.00$), chấm dứt việc tự động mutate làm biến dạng và suy thoái tín hiệu đỉnh cao.
- **Nguồn tham chiếu:**
  - Trace ID: `6061cde9b53cb090193a75fba7af3600`
  - `src/brain_research/graph/nodes/decision_nodes.py`
  - `src/brain_research/application/generation.py`
  - `src/brain_research/agents/alpha_agent.py`
  - `src/brain_research/application/ast_validator.py`
  - `src/brain_research/graph/nodes/persistence_nodes.py`
- **Assumption:**
  - Giữ nguyên cơ chế kiểm tra an toàn nộp bài (`WQB_AUTONOMOUS_SUBMIT_ENABLED=false`).
  - Áp dụng quy chuẩn TDD Red-Green-Refactor.
- **Change log:**
  - 2026-09-30 — Khởi tạo kế hoạch nâng cấp đưa Alpha Sharpe 1.29 đạt chuẩn nộp bài WorldQuant Brain.
