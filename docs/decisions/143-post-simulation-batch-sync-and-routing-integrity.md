# Quyết định Kiến trúc 143: Đồng Bộ Hóa Hàng Đợi Hậu Lọc Trùng, Thống Nhất Cổng Viability Optimizer và Chuẩn Hóa Định Tuyến Hậu Mô Phỏng

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-30  
**Tác giả / Agent:** Principal Quantitative Architect & Research Engineer  
**Mục tiêu:** Khắc phục triệt để 5 điểm gãy luồng và bất cập điều hướng phát hiện qua kiểm toán toàn diện nửa sau của pipeline (từ Dedupe $\rightarrow$ Simulation $\rightarrow$ Evaluation $\rightarrow$ Decision $\rightarrow$ Optimization $\rightarrow$ Robustness $\rightarrow$ Persistence):
1. **Đồng bộ hóa `candidate_queue` sau khi lọc trùng lặp Batch tại `_dedupe` (`expression_nodes.py`):** Xóa sạch các ứng viên bị trùng lặp khỏi `candidate_queue` khi xử lý batch, loại bỏ hoàn toàn các vòng lặp duplicate vô nghĩa và triệt tiêu nguy cơ kích hoạt oan Circuit Breaker.
2. **Đồng bộ hóa Cổng Viability giữa Router và Optimizer (`decision_promotion.py` vs `persistence_nodes.py`):** Mở rộng điều kiện kiểm tra `is_candidate_viable` trong `_optimize_agent` khớp hoàn toàn với 4 điều kiện định tuyến của `_route_after_research_decision`, chấm dứt tình trạng ứng viên đạt ngưỡng bị router đẩy vào rồi optimizer đẩy ngược ra tay trắng.
3. **Định tuyến chuẩn mực qua `robustness_agent` và bảo vệ quyền sở hữu `evaluation` (`persistence_nodes.py`):** Bổ sung kiểm tra `eval_belongs_to_candidate` ở nhánh `passed` trong `_route_after_research_decision` để tránh dùng nhầm đánh giá cũ; định tuyến ứng viên đã optimize hoặc pass IS sang `robustness_agent` thay vì nhảy cóc qua `submit_preflight`.
4. **Bảo toàn kết quả Batch khi có biểu thức gặp Timeout (`simulation_nodes.py`):** Cô lập sự cố `BrowserOperationTimeoutError` cho từng biểu thức riêng lẻ trong batch thông qua cơ chế fallback từng request, không để 1 biểu thức quá tải làm sập và xóa sổ toàn bộ kết quả của các biểu thức đã mô phỏng thành công trong cùng batch.
5. **Ngắt bẫy lặp lại khi ứng viên bị `CandidateStatus.BLOCKED` (`persistence_nodes.py`):** Khi ứng viên bị đánh dấu `BLOCKED` và hàng đợi cạn, chuyển tiếp sang `hypothesis_agent` hoặc `research_agent` để khai phá giả thuyết mới thay vì lặp lại `expression_agent` trên cùng một giả thuyết bế tắc.

**Nguồn tham chiếu:**
- `docs/plans/2026-09-30-post-simulation-and-routing-integrity.md`
- `docs/decisions/139-remediation-for-trace-f1402f52-quarantine-fallback-and-ast-hardening.md`
- `docs/decisions/141-pipeline-handoff-and-semantic-intent-alignment.md`
- `tests/unit/test_post_simulation_routing_adr142.py`

**Phạm vi tác động:**
- `src/brain_research/graph/nodes/expression_nodes.py`
- `src/brain_research/graph/nodes/simulation_nodes.py`
- `src/brain_research/graph/nodes/decision_promotion.py`
- `src/brain_research/graph/nodes/persistence_nodes.py`
- `tests/unit/test_post_simulation_routing_adr142.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Kiểm toán phần nửa sau của luồng thực thi từ `dedupe` đến `persist_memory` phát hiện 5 điểm gãy luồng:
1. **Rò rỉ ứng viên trùng lặp trong `candidate_queue`:** Khi `_dedupe` lọc một batch `[c0, c1, c2, c3]` và phát hiện `c1, c2` bị trùng lặp (hoặc cả batch trùng lặp), nó cập nhật `candidate_batch` nhưng quên xóa các phần tử trùng khỏi `candidate_queue`. Khi về đến `_route_after_persist`, hệ thống lại pop các ứng viên trùng lặp trong queue ra chạy lại qua `static_validate` $\rightarrow$ `dedupe`, làm biến đếm `consecutive_duplicates` tăng vọt và kích hoạt Circuit Breaker dừng oan toàn bộ run.
2. **Lệch pha điều kiện Viability giữa Router và Optimizer:** `_route_after_research_decision` đẩy ứng viên sang `optimize_agent` khi `eval_sharpe >= 1.20` hoặc `(cand_pnl > $1M, eval_sharpe >= 0.5 * target_sharpe, cand_turnover <= 0.35)`. Tuy nhiên, `_optimize_agent` lại từ chối nếu ứng viên không đạt đồng thời `eval_fitness >= 0.70 * min_fit`, dẫn tới ứng viên bị trả về tay trắng mà không có `optimization_report`.
3. **Thiếu kiểm tra `eval_belongs_to_candidate` ở nhánh Passed:** Trong `_route_after_research_decision`, nhánh `current.evaluation.passed` chưa kiểm tra `eval_belongs_to_candidate`, dễ định tuyến nhầm ứng viên mới khi trạng thái `evaluation` cũ chưa được xóa.
4. **Sập toàn bộ Batch khi 1 biểu thức bị Timeout:** Trong `_browser_simulate`, nếu `browser.simulate_batch(requests)` gặp `BrowserOperationTimeoutError` trên 1 biểu thức trong batch, khối `except` bắt toàn cục và xóa sổ kết quả của các biểu thức còn lại trong batch.
5. **Vòng lặp kẹt khi `CandidateStatus.BLOCKED`:** Tại `_route_after_persist`, khi `cand_status == BLOCKED` và queue đã cạn, hàm định tuyến trả về `"expression_agent"` trên cùng một giả thuyết bị lỗi thay vì chuyển sang giả thuyết mới.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Đồng bộ `candidate_queue` tại `_dedupe` (`expression_nodes.py`):**
   - Khi `not unique_batch`: bắt buộc gán `output["candidate_queue"] = []`.
   - Khi `unique_batch`: gán `output["candidate_queue"] = [c.model_dump(mode="json") for c in unique_batch[1:]]`.
2. **Thống nhất Cổng Viability trong `_optimize_agent` (`decision_promotion.py`):**
   - Bổ sung đầy đủ các điều kiện tương đương với `_route_after_research_decision` vào biến `is_candidate_viable` của `_optimize_agent`: bao gồm `eval_sharpe >= 1.20`, `eval_sharpe >= 0.95 * min_sh_policy`, và `(cand_pnl >= 1_000_000.0 and eval_sharpe >= 0.50 * min_sh_policy and cand_turnover <= 0.35)`.
3. **Bảo vệ Quyền Sở Hữu Evaluation ở Nhánh Passed (`persistence_nodes.py`):**
   - Tính `eval_belongs_to_candidate` trước cả nhánh `passed` và nhánh `near-pass`; chỉ cho phép nhánh `current.evaluation.passed` kích hoạt khi `eval_belongs_to_candidate` là `True` (hoặc `eval_cid is None`).
4. **Cô lập Sự cố Timeout trong Batch Simulation (`simulation_nodes.py`):**
   - Khi `browser.simulate_batch(requests)` văng `BrowserOperationTimeoutError` và `len(requests) > 1`, fallback sang vòng lặp từng `req` trong `requests`, bắt riêng `BrowserOperationTimeoutError` cho từng request để tạo `SimulationResult(status=UNKNOWN_EXTERNAL_RESULT, error_code="BROWSER_TIMEOUT")`, bảo toàn trọn vẹn các request hoàn thành thành công (`SUCCEEDED`). Chỉ khi toàn bộ các request trong batch đều bị timeout mới trả về trạng thái `UNKNOWN_EXTERNAL_RESULT` cấp độ run.
5. **Ngắt Vòng Lặp `BLOCKED` tại `_route_after_persist` (`persistence_nodes.py`):**
   - Khi `cand_status in {CandidateStatus.BLOCKED, CandidateStatus.BLOCKED.value}` và hàng đợi ứng viên đã cạn, chuyển sang `"hypothesis_agent"` (nếu còn `hypothesis_queue` hợp lệ) hoặc `"research_agent"` để khai phá giả thuyết mới.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Chấm dứt hoàn toàn việc đốt vòng lặp cho các ứng viên đã biết là trùng lặp.
  - Mọi ứng viên tiềm năng được Router chọn đều được Optimizer tối ưu hóa thực sự.
  - Một biểu thức nặng bị timeout không còn phá hủy thành quả của 3 biểu thức khác trong cùng batch.
  - Không còn hiện tượng kẹt vòng lặp vô ích khi một giả thuyết bị chặn hoàn toàn ở tầng sinh biểu thức.
- **Rủi ro & Giảm thiểu:**
  - Các bài test đơn vị cũ kiểm tra hành vi giả lập khi `evaluation.candidate_id` không khớp với `candidate.candidate_id` cần được tôn trọng thông qua điều kiện `eval_cid is None or eval_cid == curr_cid`.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

- Bộ test suite `tests/unit/test_post_simulation_routing_adr142.py` đạt 100% PASS.
- `uv run ruff check src tests main.py` đạt chuẩn, zero warnings/errors.
- `uv run python -m compileall -q src tests main.py` biên dịch thành công 100%.
- Cập nhật dòng thời gian Quyết định Kiến trúc trong `docs/decisions/README.md`.
