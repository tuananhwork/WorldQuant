# Đặc tả Kỹ thuật: Tự Động Xoay Chuyển Giả Thuyết Liên Tục và Mở Rộng Ý Định Hành Động Giá (ADR-117)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-26  
**Tác giả / Agent:** Lead Quantitative Architect & Pipeline Integrity Specialist  
**Mục tiêu:** Đặc tả chi tiết giải pháp kỹ thuật khắc phục lỗi dừng sớm vòng lặp, mở rộng nhận diện intent hành động giá (`vwap`, `close`, `returns`), và kích hoạt lưu PnL tự động sau khi submit.  
**Nguồn tham chiếu:**
- `docs/decisions/117-continuous-hypothesis-rotation-price-intent-expansion-and-instant-pnl-sync.md`
- `docs/dev_rules/CLAUDE.md`

---

## 1. Chi Tiết Thay Đổi Trong Các Modules

### 1.1. `src/brain_research/graph/nodes/expression_nodes.py`
- Khi `ExpressionFeasibilityGate.check` thất bại trên toàn bộ ứng viên và `hypothesis_queue` đã rỗng:
  - Gán `status = RunStatus.RUNNING.value` (thay vì `RunStatus.BLOCKED.value`).
  - Gán `research_decision = ExperimentDecision.NEW_HYPOTHESIS.value`.
  - Gán `research_decision_reason = "EXPRESSION_GATE_NO_VALID_CANDIDATE"`.
  - Đảm bảo State Machine chuyển tiếp sang `research_agent` thay vì kết thúc toàn bộ tiến trình.

### 1.2. `src/brain_research/application/pipeline_contracts.py`
- Trong `ExpressionFeasibilityGate._is_field_matching_intent`:
  - Thêm `returns`, `price`, `price_volume`, `momentum` vào tập intent kiểm tra.
  - Khi `intent_norm in ("returns", "price", "price_volume", "volume", "liquidity", "volatility", "cross_sectional_factor", "momentum")`, công nhận mọi trường hành động giá (`returns`, `vwap`, `close`, `open`, `high`, `low`, `volume`, `adv20`, `adv60`, `turnover` hoặc category `PRICE_VOLUME`, `TECHNICAL`, `MODEL`).

### 1.3. `src/brain_research/graph/nodes/decision_promotion.py`
- Trong `_browser_submit`:
  - Khi nộp bài thành công (`SubmissionStatus.SUCCEEDED`) và có `result.external_id`:
    - Nếu `browser` có phương thức `fetch_alpha_daily_pnl` hoặc `sync_os_daily_pnl`, thực hiện lưu ngay PnL của Alpha vừa nộp vào bảng `known_os_daily_pnl`.

---

## 2. Tiêu Chí Chấp Nhận (Acceptance Criteria)

- [x] Biểu thức dùng `vwap` thỏa mãn `intent = "returns"` trong `ExpressionFeasibilityGate`.
- [x] Khi feasibility gate bị chặn và queue rỗng, node trả về `status = RUNNING` và `decision = NEW_HYPOTHESIS`.
- [x] Toàn bộ test suite và linting pass 100%.
