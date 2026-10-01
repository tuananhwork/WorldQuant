# Kế hoạch Khắc phục Toàn diện Điểm Gãy Hậu Mô Phỏng và Đồng Bộ Điều Hướng Vòng Lặp

- **Trạng thái:** PROPOSED
- **Ngày cập nhật:** 2026-09-30
- **Tác giả / Agent:** Principal Quantitative Architect & Research Engineer
- **Mục tiêu:** Khắc phục triệt để 5 điểm gãy luồng và bất cập điều hướng phát hiện qua kiểm toán toàn diện nửa sau của pipeline (từ Dedupe $\rightarrow$ Simulation $\rightarrow$ Evaluation $\rightarrow$ Decision $\rightarrow$ Optimization $\rightarrow$ Robustness $\rightarrow$ Persistence):
  1. **Đồng bộ hóa `candidate_queue` sau khi lọc trùng lặp Batch tại `_dedupe` (`expression_nodes.py`):** Xóa sạch các ứng viên bị trùng lặp khỏi `candidate_queue` khi xử lý batch, loại bỏ hoàn toàn các vòng lặp duplicate vô nghĩa và triệt tiêu nguy cơ kích hoạt oan Circuit Breaker.
  2. **Đồng bộ hóa Cổng Viability giữa Router và Optimizer (`decision_promotion.py` vs `persistence_nodes.py`):** Mở rộng điều kiện kiểm tra `is_candidate_viable` trong `_optimize_agent` khớp hoàn toàn với 4 điều kiện định tuyến của `_route_after_research_decision`, chấm dứt tình trạng ứng viên đạt ngưỡng bị router đẩy vào rồi optimizer đẩy ngược ra tay trắng.
  3. **Định tuyến chuẩn mực qua `robustness_agent` và bảo vệ quyền sở hữu `evaluation` (`persistence_nodes.py`):** Bổ sung kiểm tra `eval_belongs_to_candidate` ở nhánh `passed` trong `_route_after_research_decision` để tránh dùng nhầm đánh giá cũ; định tuyến ứng viên đã optimize hoặc pass IS sang `robustness_agent` thay vì nhảy cóc qua `submit_preflight`.
  4. **Bảo toàn kết quả Batch khi có biểu thức gặp Timeout (`simulation_nodes.py`):** Cô lập sự cố `BrowserOperationTimeoutError` cho từng biểu thức riêng lẻ trong batch, không để 1 biểu thức quá tải làm sập và xóa sổ toàn bộ kết quả của các biểu thức đã mô phỏng thành công trong cùng batch.
  5. **Ngắt bẫy lặp lại khi ứng viên bị `CandidateStatus.BLOCKED` (`persistence_nodes.py`):** Khi ứng viên bị đánh dấu `BLOCKED` và hàng đợi cạn, chuyển tiếp sang `hypothesis_agent` hoặc `research_agent` để khai phá giả thuyết mới thay vì lặp lại `expression_agent` trên cùng một giả thuyết bế tắc.
- **Nguồn tham chiếu:**
  - `docs/dev_rules/CLAUDE.md`
  - `docs/plans/2026-09-30-pipeline-handoff-and-semantic-alignment.md`
  - `docs/decisions/139-remediation-for-trace-f1402f52-quarantine-fallback-and-ast-hardening.md`
  - `docs/decisions/141-pipeline-handoff-and-semantic-intent-alignment.md`
  - Mã nguồn liên quan:
    - `src/brain_research/graph/nodes/expression_nodes.py`
    - `src/brain_research/graph/nodes/simulation_nodes.py`
    - `src/brain_research/graph/nodes/decision_promotion.py`
    - `src/brain_research/graph/nodes/persistence_nodes.py`
- **Assumption:**
  - Quy trình TDD Red-Green-Refactor được áp dụng bắt buộc.
  - Các chính sách bảo vệ an toàn nộp bài (`WQB_AUTONOMOUS_SUBMIT_ENABLED=false`) được giữ nguyên.
- **Change log:**
  - 2026-09-30 — Khởi tạo kế hoạch khắc phục 5 điểm gãy luồng hậu mô phỏng.

---

## 1. Phân Tích Kỹ Thuật Chi Tiết & Giải Pháp

### 1. Đồng bộ `candidate_queue` tại `_dedupe` (`expression_nodes.py:1968-2037`)
- **Vấn đề:** Khi `unique_batch` được lọc từ `candidate_batch`, các ứng viên trùng lặp (`duplicate_fps`) bị loại khỏi `candidate_batch` nhưng vẫn nằm nguyên trong `candidate_queue`. Khi cả batch trùng lặp (`if not unique_batch:`), `output["candidate_queue"]` không được làm rỗng. Khi về `_route_after_persist`, hệ thống thấy queue có phần tử nên lại pop các ứng viên trùng lặp ra chạy lại qua `static_validate` $\rightarrow$ `dedupe`.
- **Giải pháp:**
  - Khi `not unique_batch`: gán `output["candidate_queue"] = []`.
  - Khi `unique_batch`: gán `output["candidate_queue"] = [c.model_dump(mode="json") for c in unique_batch[1:]]`.

### 2. Đồng bộ Cổng Viability trong `_optimize_agent` (`decision_promotion.py:127-146`)
- **Vấn đề:** `_route_after_research_decision` định tuyến ứng viên vào optimizer khi `(cand_pnl > 1M and eval_sharpe >= 0.5 * target_sharpe and cand_turnover <= 0.35)` hoặc `eval_sharpe >= 1.20`. Nhưng trong `_optimize_agent`, `is_candidate_viable` chỉ chấp nhận nếu `(eval_sharpe >= 0.90 * min_sh and eval_fitness >= 0.70 * min_fit)` hoặc `(cand_pnl >= 1M and eval_sharpe >= 1.00)`. Khiến ứng viên bị từ chối tối ưu và đẩy ra tay trắng.
- **Giải pháp:** Mở rộng `is_candidate_viable` trong `_optimize_agent` để bao quát đầy đủ cả 4 điều kiện định tuyến của Router:
  ```python
  is_candidate_viable = bool(
      current.evaluation
      and (
          current.evaluation.passed
          or eval_sharpe >= 1.20
          or (eval_sharpe >= 0.90 * min_sh_policy and eval_fitness >= 0.70 * min_fit_policy)
          or (cand_pnl >= 1000000.0 and eval_sharpe >= 1.00)
          or (cand_pnl >= 1000000.0 and eval_sharpe >= 0.50 * min_sh_policy and cand_turnover <= 0.35)
      )
  )
  ```

### 3. Định tuyến Chuẩn Mực Hậu Đánh Giá & Bảo Vệ Quyền Sở Hữu Evaluation (`persistence_nodes.py:368-372`)
- **Vấn đề:**
  - Nhánh `current.evaluation.passed` chưa kiểm tra `eval_belongs_to_candidate`.
  - Khi ứng viên đã optimize xong (`has_candidate_optimized == True`), router nhảy cóc thẳng sang `"submit_preflight"` bỏ qua `robustness_agent`.
- **Giải pháp:**
  - Kiểm tra `eval_belongs_to_candidate` ở nhánh `passed`:
    ```python
    if current.evaluation is not None and current.evaluation.passed and eval_belongs_to_candidate:
        if getattr(settings, "enable_post_is_optimization", True) and not has_candidate_optimized:
            return "optimize_agent"
        return "robustness_agent"
    ```

### 4. Cách Ly Timeout trong `simulate_batch` (`simulation_nodes.py:477-518`)
- **Vấn đề:** Khi `browser.simulate_batch(requests)` gặp 1 biểu thức timeout văng `BrowserOperationTimeoutError`, cả batch bị coi là timeout và run bị dừng.
- **Giải pháp:** Nếu `simulate_batch` ném timeout, fallback sang mô phỏng đơn lẻ cho từng request chưa hoàn thành để các request không bị timeout được hoàn thành và trả về `SUCCEEDED`.

### 5. Ngắt Bẫy Lặp Vô Ích khi `CandidateStatus.BLOCKED` (`persistence_nodes.py:640-642`)
- **Vấn đề:** Khi ứng viên bị `BLOCKED` và queue cạn, dòng 640 quay lại `"expression_agent"` trên cùng một giả thuyết bị tắc.
- **Giải pháp:** Chuyển sang `hypothesis_agent` (hoặc `research_agent` nếu queue cạn) để khai phá giả thuyết mới:
  ```python
  if cand_status in {CandidateStatus.BLOCKED, CandidateStatus.BLOCKED.value}:
      if current.hypothesis_queue and not _should_refresh_packet_for_queue(current):
          return "hypothesis_agent"
      return "research_agent"
  ```

---

## 2. Kế Hoạch Triển Khai (3 Giai Đoạn)

1. **Docs-First:** Lập kế hoạch và tạo ADR-142 trong `docs/decisions/`.
2. **TDD Red Phase:** Tạo `tests/unit/test_post_simulation_routing_adr142.py` kiểm chứng 5 lỗi.
3. **Green & Refactor:** Triển khai mã nguồn trên 4 files, chạy test 100% pass, kiểm tra `ruff` và `compileall`.
