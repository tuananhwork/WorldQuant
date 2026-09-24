# Quyết định Kiến trúc 95: Khắc phục Gãy luồng Tiến hóa Alpha (Alpha Evolution Pipeline Fix)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-23  
**Tác giả / Agent:** Quantitative Architecture & Alpha Research Team  
**Mục tiêu:** Xử lý triệt để 4 điểm gãy trọng yếu khiến chu trình tiến hóa alpha (evolutionary refinement loop) bị bế tắc và chấm dứt sớm trong trace `43895e4c1747bcc9a301e5c7f91b25c1`:
1. Mở làn ưu tiên tối ưu hóa thông số (Near-Pass Optimization Route) cho các candidate đạt Sharpe cao ($\ge 1.25$ hoặc $\ge 0.65$) nhưng chưa đủ Fitness sang `optimize_agent` thay vì ép biến dị công thức (`MUTATE_CANDIDATE`).
2. Sửa cơ chế ngắt mạch thoái lui đỉnh (`PEAK_ROLLBACK_CIRCUIT_BREAKER`): Ngăn chặn việc xóa sạch toàn bộ hàng đợi (`candidate_queue = []`) làm mất sạch các biến thể tiềm năng khi chuyển sang `NEW_HYPOTHESIS`.
3. Chuẩn hóa chữ ký toán tử `winsorize` trong Catalog và tự động chuẩn hóa arity trong AST Compiler tương tự `scale` để tránh crash Direct API simulation.
**Nguồn tham chiếu:**
- Audit Report Trace `43895e4c1747bcc9a301e5c7f91b25c1` (`.local/trace_43895e4c.json`)
- `docs/decisions/86-accurate-simulation-check-telemetry-and-eager-promotion-routing.md`
- `src/brain_research/graph/nodes/persistence_nodes.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/domain/alpha.py`
- `src/brain_research/domain/catalog_data.py`
**Phạm vi tác động:** `src/brain_research/graph/nodes/`, `src/brain_research/domain/`, `tests/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong trace `43895e4c1747bcc9a301e5c7f91b25c1` (10 iterations, 41 simulations, 23 refinement responses):
1. **Điểm gãy 1 - Bỏ lỡ Candidate Đạt Ngưỡng Sharpe (Missing Near-Pass Optimization Route):**  
   - Candidate `candidatepk-refine-3b1e4f24` đạt **Sharpe 1.26**, Fitness 0.90, DD 4.83%, Margin 13.46 bps.  
   - Candidate `candidatepk-refine-f00a9c7b` đạt **Sharpe 1.27**, Fitness 0.83, DD 4.85%.  
   Cả hai candidate đều đã vượt ngưỡng Sharpe khắt khe của WorldQuant (1.25), chỉ thiếu hụt một biên độ nhỏ Fitness (0.90 và 0.83 so với 1.00).  
   Tuy nhiên, tại `_route_after_research_decision` (`persistence_nodes.py`), router yêu cầu cứng nhắc `current.evaluation.passed == True` mới cho phép đi tiếp vào `optimize_agent` hoặc `submit_preflight`. Kết quả: Candidate bị đẩy sang vòng lặp phá hủy cấu trúc toán học (`MUTATE_CANDIDATE`), làm suy giảm Sharpe và dính lỗi tập trung tỷ trọng.

2. **Điểm gãy 2 - Rollback Circuit Breaker Xóa Sạch Hàng Đợi (Amnesia & Pipeline Purge):**  
   Khi `PEAK_ROLLBACK_CIRCUIT_BREAKER_TRIGGERED` kích hoạt sau 3 lần rollback liên tiếp, `decision_nodes.py` thực hiện:
   `output["candidate_queue"] = []`, `output["candidate_batch"] = []`, `output["next_candidate_queued"] = False`.  
   Hành động xóa sạch này tiêu hủy toàn bộ các candidate hợp lệ đang chờ trong hàng đợi (`candidate_queue`), ép hệ thống bắt đầu lại từ con số 0 với một hypothesis mới.

3. **Điểm gãy 3 - Lỗi Arity Toán tử `winsorize` Gây Crash Simulation API:**  
   Trong `catalog_data.py`, `winsorize` được định nghĩa nhận 2-3 tham số (`winsorize(x, std_dev_limit=3)`). Tuy nhiên, trên WorldQuant Brain Direct API thực tế, API báo lỗi:
   `SIMULATION_ERROR: Invalid number of inputs : 2, should be exactly 1 input(s).`  
   Do compiler AST nội bộ không chuẩn hóa `winsorize` về 1 tham số như đã làm với `scale(x)`, các alpha dùng `winsorize` bị crash mô phỏng hàng loạt.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Mở Làn Ưu Tiên Tinh Chỉnh (Near-Pass Optimization Route) trong `_route_after_research_decision`
Cập nhật `persistence_nodes.py`:  
Khi một candidate có hiệu năng In-Sample đầy hứa hẹn (`eval_sharpe >= 1.20` hoặc `(cand_pnl > 1_000_000 and eval_sharpe >= 0.65)`), dù chưa `passed` 100% tất cả các check (ví dụ Fitness 0.90/1.00), router sẽ điều hướng sang `optimize_agent` để tinh chỉnh tham số decay/neutralization thay vì ép mutate công thức mới.
```python
# Cho phép ứng viên Near-Pass (Sharpe >= 1.20 hoặc PnL lớn) được tối ưu hóa tham số
if current.evaluation is not None and not current.evaluation.passed:
    eval_sharpe = float(current.evaluation.scorecard.get("sharpe", 0.0) or 0.0)
    sim_m = current.simulation.metrics if current.simulation else {}
    cand_pnl = float(sim_m.get("pnl", 0.0) or 0.0)
    if eval_sharpe >= 1.20 or (cand_pnl > 1_000_000.0 and eval_sharpe >= 0.65):
        return "optimize_agent"
```

### 2.2. Bảo Tồn Hàng Đợi Hợp Lệ khi Circuit Breaker Kích Hoạt
Trong `decision_nodes.py`:  
Khi `PEAK_ROLLBACK_CIRCUIT_BREAKER_TRIGGERED` kích hoạt, nếu `current.candidate_queue` vẫn còn các candidate hợp lệ chưa mô phỏng, hệ thống không xóa sạch queue mà chuyển sang khai thác ứng viên tiếp theo trong queue (`CONTINUE_HYPOTHESIS` / `EXPLORE_REMAINING_QUEUE_CANDIDATE`). Chỉ chuyển sang `NEW_HYPOTHESIS` khi queue thực sự cạn kiệt.

### 2.3. Chuẩn Hóa Toán Tử `winsorize` trong AST Compiler và Catalog
1. Cập nhật `src/brain_research/domain/alpha.py` (`ExpressionCompiler`):
   Bổ sung chuẩn hóa tự động cho `winsorize`: nếu `count > 1`, tự động chuẩn hóa `winsorize(x, std_dev) -> winsorize(x)`.
   ```python
   if token.value in {"scale", "winsorize"} and count > 1:
       arguments = [arguments[0]]
       count = 1
   ```
2. Cập nhật `src/brain_research/domain/catalog_data.py`:
   Điều chỉnh `min_args: 1, max_args: 1` cho `winsorize` để phản ánh đúng quy định của WorldQuant Brain API.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Tận dụng ngay lập tức các alpha có Sharpe cao (như `3b1e4f24` Sharpe 1.26) bằng cách đưa vào `optimize_agent` để tinh chỉnh decay (từ 10 lên 12-15) giảm turnover và kéo Fitness vượt ngưỡng 1.00.
  - Ngăn ngừa tình trạng xóa sạch queue đột ngột làm lãng phí các công thức tiềm năng đã sinh ra.
  - Triệt tiêu hoàn toàn lỗi crash mô phỏng API do arity của `winsorize`.
- **Rủi ro & Biện pháp kiểm soát:**
  - `optimize_agent` tiêu tốn simulation budget: Đã có cơ chế kiểm tra `remaining_budget = max(0, configured_budget - current.simulation_count)` tại đầu node `optimize_agent`.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **AC-1:** Candidate có Sharpe $\ge 1.20$ dù `evaluation.passed == False` được điều hướng chính xác vào `optimize_agent`.
2. **AC-2:** Circuit Breaker không xóa sạch queue nếu vẫn còn candidate hợp lệ chờ mô phỏng.
3. **AC-3:** Biểu thức `winsorize(x, 3)` được compiler AST tự động chuẩn hóa thành `winsorize(x)` hợp lệ 1 tham số.
4. **AC-4:** Toàn bộ test suite liên quan (`test_alpha_pipeline.py`, `test_round2_remediations.py`, test mới cho routing/circuit breaker) vượt qua kiểm thử thành công.
