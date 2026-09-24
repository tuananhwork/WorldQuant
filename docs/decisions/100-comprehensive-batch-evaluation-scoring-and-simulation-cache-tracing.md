# Quyết định Kiến trúc 100: Chuẩn Hóa Điểm Số Đánh Giá Batch Toàn Diện & Viễn Trắc Mô Phỏng Cache-Hit Trên Langfuse (Comprehensive Batch Evaluation Scoring & Simulation Cache Tracing)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-24  
**Tác giả / Agent:** Principal AI & Distributed Tracing Architecture Team  
**Mục tiêu:** Khắc phục triệt để 2 khiếm khuyết viễn trắc khiến giao diện Langfuse không phản ánh đầy đủ số lượng và chất lượng các Alpha được nghiên cứu:
1. Ghi nhận toàn diện điểm số định lượng (`record_score`) cho 100% các ứng viên trong từng đợt đánh giá hàng loạt (`batch_evals`) thay vì chỉ ghi nhận cho 1 ứng viên đại diện mỗi iteration, đảm bảo bảng thống kê Traces Table trên Langfuse hiển thị chính xác toàn bộ số lượng Alpha đã đánh giá (`evaluation_passed`, `evaluation_verdict`, `sharpe_ratio`, `fitness`, `turnover`, `margin`, `max_drawdown`).
2. Tự động sinh sub-span `simulate_alpha:<candidate_id>` kèm cờ viễn trắc `cache_hit: true` cho mọi Alpha được tái sử dụng kết quả mô phỏng từ `SimulationCache`, chấm dứt hiện tượng Alpha trúng cache bị "biến mất" khỏi cây viễn trắc `browser_simulate`.

**Nguồn tham chiếu:**
- Audit Report Trace `b51798b2b3187b6c2e91762153888085` (`.local/trace_b51798b2.json`)
- Audit Report Trace `eb94339135966432f2cc2909c7a9bae6` (`.local/trace_eb943391.json`)
- `docs/decisions/88-pure-llm-batch-evaluation-parity-and-tracing-subspans.md`
- `docs/decisions/89-fix-evaluate-alpha-subspan-hierarchy-and-parent-nesting.md`
- `src/brain_research/adapters/direct_api.py`
- `src/brain_research/graph/nodes/evaluation_nodes.py`
- `src/brain_research/application/tracing.py`

**Phạm vi tác động:** `src/brain_research/adapters/direct_api.py`, `src/brain_research/graph/nodes/evaluation_nodes.py`, `src/brain_research/application/tracing.py`, `tests/unit/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong đợt kiểm toán hệ thống viễn trắc Langfuse trên 2 phiên chạy thực nghiệm lớn:
- Trace `b51798b2b3187b6c2e91762153888085` (Run ID: `run-bd736453-af07-495c-bab5-60914f7d0b15`): Hệ thống sinh ra 45 candidates, mô phỏng 45 lần, đạt 25 Alpha đạt chuẩn.
- Trace `eb94339135966432f2cc2909c7a9bae6` (Run ID: `run-5be1a0c3-aab6-48cc-bf1f-c3ee91b80bf5`): Hệ thống sinh ra 76 candidates, mô phỏng thành công 71 lần, có 16 Alpha đạt Sharpe $\ge 1.25$.

Tuy nhiên, người vận hành và chuyên viên định lượng khi quan sát trên dashboard Langfuse phát hiện 2 điểm bất thường nghiêm trọng:

### 1.1. Bảng Traces Table chỉ hiển thị số lượng điểm co cụm theo Iteration (15, 20) thay vì số lượng Alpha thực tế (45, 71)
- Trên bảng Traces view của Langfuse, các cột điểm số `evaluation_passed`, `evaluation_verdict`, `sharpe_ratio`, `fitness`, `turnover`,... chỉ hiển thị số lượt đánh giá bằng đúng số iteration đã hoàn thành node `evaluate` (ví dụ `run-5be1a0c3` chỉ hiện `False: 20`, `run-bd736453` chỉ hiện `True: 12, False: 3`).
- **Nguyên nhân kỹ thuật:** Trước đây, hàm `LangfuseTracer.record_score` chỉ được đặt tại bộ bọc đồ thị `traced_graph_node("evaluate")` trong `tracing.py`. Sau khi node `evaluate` kết thúc, nó chỉ bóc tách scorecard của duy nhất 1 ứng viên được chọn làm `state["candidate"]` đại diện vòng sau để ghi điểm. Toàn bộ các ứng viên còn lại trong `batch_evals` (chiếm 60% — 75% tổng số Alpha trong mỗi đợt) dù có kết quả mô phỏng và được đánh giá nhưng không hề được ghi nhận `record_score`.

### 1.2. Mất dấu vết các Alpha trúng Simulation Cache trên cây Viễn trắc
- Trong Trace `b51798b2`, ứng viên xuất sắc `candidatepk-refine-d9c6f70b` (Sharpe 1.69, Fitness 1.26, Turnover 6.30%) có 2 bản ghi thành công trong SQLite Database, nhưng trên cây viễn trắc Langfuse lại hoàn toàn không có sub-span `simulate_alpha:candidatepk-refine-d9c6f70b`.
- **Nguyên nhân kỹ thuật:** Trong `direct_api.py` (`simulate_batch`), cơ chế Idempotency kiểm tra `SimulationCache` trước khi cấp slot mạng. Khi một ứng viên có mã AST trùng lặp trong cache 30 ngày, hệ thống tái sử dụng kết quả, lưu vào database và đưa vào mảng `results`, nhưng bỏ qua không đưa vào `requests_to_execute`. Do hàm `_worker_simulate` (nơi mở `trace_span(name=f"simulate_alpha:{req.candidate_id}")`) chỉ lặp qua `requests_to_execute`, các Alpha trúng cache bị bỏ qua hoàn toàn khỏi cây quan trắc. Nếu toàn bộ batch trúng cache, node `browser_simulate` thậm chí không sinh ra bất kỳ sub-span nào.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Ghi nhận Điểm số Đánh giá Toàn diện cho Từng Ứng viên trong Batch (`evaluation_nodes.py`)
1. Trong vòng lặp `for sim_res in current.simulation_batch:` của node `_evaluate_impl`:
   - Bên trong sub-span `with LangfuseTracer.trace_span(name=f"evaluate_alpha:{cand_id_str}") as eval_span_obs:`, sau khi xác định quyết định đánh giá (`decision.passed`, `decision.rejection_reasons`), gọi trực tiếp cơ chế ghi điểm cho ứng viên đó:
     - `evaluation_passed`: `bool(decision.passed)` (data_type `BOOLEAN`)
     - `evaluation_verdict`: `"PASSED"` hoặc `"REJECTED"` (data_type `CATEGORICAL`)
     - `sharpe_ratio`, `fitness`, `turnover`: `float` (data_type `NUMERIC`) nếu tồn tại trong `sim_res.metrics`
     - `margin`, `max_drawdown`: `float` (data_type `NUMERIC`) nếu tồn tại
   - Tất cả các score này được đính kèm trực tiếp vào `observation_id=eval_span_obs.id`, `trace_id=target_trace_id`, và `metadata={"candidate_id": cand_id_str}`.
2. Trong `tracing.py` (`traced_graph_node`):
   - Thêm điều kiện kiểm tra: `if name == "evaluate" and not merged_result.get("batch_summary"):`. Khi `batch_summary` đã tồn tại, toàn bộ các ứng viên trong batch đã được ghi điểm chính xác ở cấp độ sub-span, do đó node-level wrapper sẽ không ghi điểm trùng lặp cho ứng viên đại diện nữa.

### 2.2. Khởi tạo Sub-Span `simulate_alpha` Cho Mọi Trường Hợp Cache-Hit (`direct_api.py`)
1. Trong `DirectAPIAdapter.simulate_batch`:
   - Di chuyển lời gọi `active_trace_ctx = get_active_trace_context()` lên trước vòng lặp kiểm tra `SimulationCache`.
   - Khi phát hiện `cached_res is not None and cached_res.status == ExternalOperationStatus.SUCCEEDED`:
     - Ngay sau khi ghi nhận kết quả vào store, mở một span viễn trắc rõ ràng:
       ```python
       with LangfuseTracer.trace_span(
           name=f"simulate_alpha:{req.candidate_id}",
           input_data={
               "candidate_id": req.candidate_id,
               "expression": req.expression,
               "settings": req.settings,
               "worker_idx": idx,
               "cached": True,
           },
           metadata={
               "operation_key": req.operation_key,
               "candidate_id": req.candidate_id,
               "cached": True,
               "ast_fingerprint": ast_fp,
           },
           trace_context=active_trace_ctx,
       ) as cache_span_obs:
           if cache_span_obs is not None and hasattr(cache_span_obs, "update"):
               cache_span_obs.update(
                   output={
                       "status": reused_res.status.value,
                       "alpha_id": reused_res.alpha_id,
                       "metrics": reused_res.metrics,
                       "error_code": reused_res.error_code,
                       "cache_hit": True,
                   }
               )
       ```
     - Điều này đảm bảo tính toàn vẹn 1-1: Số lượng `simulate_alpha` spans luôn khớp chính xác với số lượng `SimulationRequest` gửi vào adapter, với cờ `cache_hit: true` minh bạch trên dashboard.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động Tích cực:**
  - Bảng thống kê Traces Table trên Langfuse hiển thị trung thực 100% số lượng Alpha đã được đánh giá qua các vòng lặp, phản ánh chính xác quy mô tìm kiếm định lượng (ví dụ hiển thị đủ 70 Alpha thay vì 20).
  - Tỷ lệ `evaluation_passed` (True vs False) phản ánh đúng tỷ lệ ứng viên đạt chuẩn trong tổng số Alpha được sinh ra.
  - Cây viễn trắc của `browser_simulate` và `evaluate` luôn cân xứng 1-1, không bị thiếu hụt các Alpha chất lượng cao được tái sử dụng từ cache.
- **Rủi ro & Biện pháp Giảm thiểu:**
  - *Tăng số lượng Score calls:* Việc ghi score cho từng candidate trong batch làm tăng số lượng API calls đến Langfuse server. Tuy nhiên, `record_score` trong `tracing.py` đã sử dụng hàng đợi bất đồng bộ nhẹ và có cơ chế `try/except` an toàn không bao giờ làm gián đoạn luồng thực thi chính.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Kiểm thử Đơn vị Batch Evaluation Scoring (`test_pure_llm_batch_evaluation_subspans.py`):**
   - Giả lập một batch gồm 4 candidates được đánh giá trong `_evaluate(state)`.
   - Khẳng định `LangfuseTracer.record_score` được gọi cho toàn bộ 4 candidates với đầy đủ các metric (`sharpe_ratio`, `fitness`, `turnover`, `evaluation_verdict`, `evaluation_passed`).
   - Khẳng định mỗi score được gắn đúng `observation_id` của sub-span tương ứng.
2. **Kiểm thử Đơn vị Simulation Cache Tracing (`test_simulation_cache_and_polling.py`):**
   - Giả lập 2 simulation requests, trong đó request 2 có AST fingerprint trùng lặp với request 1 (trúng cache).
   - Gọi `adapter.simulate_batch([req1, req2])`.
   - Khẳng định span `simulate_alpha:{req2.candidate_id}` vẫn được tạo ra với metadata `cached: True` và output `cache_hit: True`.
3. **Chạy toàn bộ Unit Tests liên quan:**
   - Đảm bảo 100% test cases về batch evaluation, simulation cache và tracing đều pass không lỗi lầm.