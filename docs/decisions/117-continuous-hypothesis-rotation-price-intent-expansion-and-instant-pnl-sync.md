# Quyết định Kiến trúc 117: Tự Động Xoay Chuyển Giả Thuyết Liên Tục, Mở Rộng Ý Định Hành Động Giá và Đồng Bộ PnL Ngay Sau Khi Submit (Continuous Hypothesis Rotation, Price Action Intent Expansion, and Instant Post-Submit PnL Synchronization)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-26  
**Tác giả / Agent:** Lead Quantitative Architect & Pipeline Integrity Specialist  
**Mục tiêu:** Khắc phục triệt để lỗi dừng sớm toàn bộ phiên chạy khi một giả thuyết bị trượt (`RunStatus.BLOCKED`), mở rộng nhận diện tương thích ngữ nghĩa cho họ ý định hành động giá (`vwap`, `close`, `returns`), và kích hoạt tự động lưu trữ chuỗi PnL của Alpha vừa submit thành công vào cache cục bộ `known_os_daily_pnl`.  
**Nguồn tham chiếu:**
- `docs/dev_rules/CLAUDE.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/decisions/112-local-self-correlation-engine-and-os-portfolio-synchronization.md`
- `docs/decisions/114-dynamic-catalog-aware-intent-resolution-and-mutation-inheritance.md`
- `docs/decisions/116-priority-routing-for-near-pass-optimization.md`

**Phạm vi tác động:**
- `src/brain_research/graph/nodes/expression_nodes.py`
- `src/brain_research/application/pipeline_contracts.py`
- `src/brain_research/graph/nodes/decision_promotion.py`
- `tests/unit/test_continuous_rotation_and_price_intent.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua đợt kiểm toán độc lập trace `f6dd3d3247e0daf7ec526d7de231516e` (Run `run-a9460c51-ac02-4bf2-ac70-cd4a19d7afae`), hệ thống đã đạt được thành công lớn khi nộp sàn thành công Alpha **`LLNz5Gxn`** (Sharpe 1.74, Fitness 1.12, Drawdown 4.28%). Tuy nhiên, hệ thống vẫn còn 3 điểm nghẽn logic cần khắc phục:

1. **Lỗi dừng sớm toàn bộ phiên chạy khi 1 giả thuyết bị trượt Feasibility Gate (`expression_nodes.py`):**
   Khi một giả thuyết cụ thể sinh ra các ứng viên không thỏa mãn `ExpressionFeasibilityGate` và hàng đợi `hypothesis_queue` đã rỗng, `expression_nodes.py` gán cứng `status = RunStatus.BLOCKED.value`. Trạng thái này khiến toàn bộ tiến trình dừng đột ngột ở vòng lặp 15, mặc dù lệnh thực thi yêu cầu chạy `--max-iterations 100`.
2. **Lỗ hổng khớp ý định hành động giá trong `pipeline_contracts.py`:**
   Hàm `_is_field_matching_intent` chưa khai báo `returns`, `price`, `momentum` trong tập intent hỗ trợ hành động giá. Khi giả thuyết yêu cầu `required_intents = ["volume", "returns"]`, nếu LLM sử dụng `vwap` (như cấu trúc `(vwap - ts_mean(vwap, 10)) / parkinson_volatility`), Gate đánh trượt với lỗi `EXPRESSION_MISSING_INTENTS:returns` vì coi `vwap` không thuộc `returns`.
3. **Chưa tự động nạp chuỗi Daily PnL của Alpha vừa Submit vào cache cục bộ:**
   Khi `browser_submit` thành công, chuỗi Daily PnL của Alpha mới nộp cần được ghi nhận ngay lập tức vào bảng `known_os_daily_pnl` (SQLite) để các vòng lặp tiếp theo trong cùng phiên chạy có ngay dữ liệu bảo vệ tự tương quan (Self-Correlation Guard).

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Đảm Bảo Tính Liên Tục Của Vòng Lặp Nghiên Cứu (Continuous Hypothesis Rotation)
Trong `src/brain_research/graph/nodes/expression_nodes.py`:
- Khi candidate không pass qua `ExpressionFeasibilityGate` và `hypothesis_queue` rỗng:
  - Gán trạng thái ứng viên: `candidate.status = CandidateStatus.BLOCKED`.
  - Gán quyết định nghiên cứu: `research_decision = ExperimentDecision.NEW_HYPOTHESIS.value` kèm lý do `EXPRESSION_GATE_NO_VALID_CANDIDATE`.
  - **Giữ nguyên trạng thái vòng lặp: `status = RunStatus.RUNNING.value`** (Tuyệt đối không gán `RunStatus.BLOCKED`).
  - State Machine sẽ tự động điều phối về `research_agent` để sinh giả thuyết mới và chạy liên tục cho đến khi đạt đủ số vòng lặp cấu hình (`max_iterations = 100`).

### 2.2. Mở Rộng Nhận Diện Tương Thích Ngữ Nghĩa Cho Họ Hành Động Giá (Price Action Intent Expansion)
Trong `src/brain_research/application/pipeline_contracts.py` (`_is_field_matching_intent`):
- Bổ sung `returns`, `price`, `price_volume`, `momentum` vào nhóm nhận diện tương thích tự động.
- Mọi trường thuộc nhóm giá & khối lượng (`returns`, `vwap`, `close`, `open`, `high`, `low`, `volume`, `adv20`, `adv60`, `turnover` hoặc category `PRICE_VOLUME`, `TECHNICAL`, `MODEL`) đều được công nhận thỏa mãn các intent này.

### 2.3. Tự Động Đồng Bộ PnL Ngay Sau Khi Submit Thành Công (Instant Post-Submit PnL Sync)
Trong `src/brain_research/graph/nodes/decision_promotion.py` (`_browser_submit`):
- Ngay sau khi lệnh submit trả về `SubmissionStatus.SUCCEEDED` và có `alpha_id`:
  - Kiểm tra nếu `browser` có hỗ trợ `fetch_alpha_daily_pnl`: tải chuỗi Daily PnL và ghi bổ sung 1 bản ghi vào bảng `known_os_daily_pnl` trong database bền vững.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Vòng lặp tự động chạy bền bỉ 100 vòng lặp mà không bị dừng sớm giữa chừng.
  - Tối ưu hóa 100% tỷ lệ vượt cổng cho các biểu thức phân kỳ giá-khối lượng mạnh (Price-Volume & VWAP anomalies).
  - Tự động bảo vệ danh mục chống tự tương quan tức thì sau mỗi lần nộp bài thành công.
- **Rủi ro & Giảm thiểu:**
  - *Rủi ro lặp vô tận trên giả thuyết lỗi:* Đã có cơ chế `NEW_HYPOTHESIS` ép buộc xoay sang chủ đề nghiên cứu mới và bộ đếm `consecutive_failures` kiểm soát.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Unit Test Suite (`tests/unit/test_continuous_rotation_and_price_intent.py`):**
   - Xác thực biểu thức sử dụng `vwap` thỏa mãn intent `returns` trong `ExpressionFeasibilityGate`.
   - Xác thực khi gate blocked và queue rỗng, node trả về `status = RUNNING` và `decision = NEW_HYPOTHESIS`.
2. **Kiểm tra Toàn Diện Hệ Thống:**
   - `uv run pytest tests/unit -m "not slow" -q` pass 100%.
   - `uv run ruff check src tests main.py` sạch sẽ.
