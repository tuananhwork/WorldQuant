# Kế Hoạch Triển Khai: Khắc Phục Triệt Để 5 Điểm Nghẽn Hệ Thống Sau Audit Trace 0d16259d (ADR-149)

**Ngày lập:** 2026-10-01  
**Trạng thái:** IN_PROGRESS  
**Tác giả:** Lead Quantitative Validation Engineer & System Architect  
**Quyết định kiến trúc tham chiếu:** [`docs/decisions/149-remediate-systemic-bottlenecks-from-trace-0d16259d.md`](../decisions/149-remediate-systemic-bottlenecks-from-trace-0d16259d.md)

---

## 1. Mục tiêu & Phạm vi

Khắc phục triệt để 5 điểm nghẽn phát hiện qua kiểm toán Trace `0d16259d`:
1. Chấm dứt hiện tượng kẹt 5-7 vòng lặp vô ích tại `expression_nodes.py` khi intent map ra `PARTIAL`.
2. Mở rộng cơ chế cứu Alpha Near-Pass Sharpe cao ($\ge 1.25$, Fitness $\ge 0.70$) qua `optimize_agent` trong `decision_nodes.py` và `decision_promotion.py`.
3. Nối thông mảng `experiments` tích lũy qua các iteration trong `AutonomousRunService.run_loop`.
4. Khai tử hoàn toàn fallback catalog cơ học trong `generation/generator.py` (Fail-Fast 100% Pure LLM).
5. Đồng bộ hóa hàng đợi nguyên tử tại `_static_validate` trong `expression_nodes.py`.

---

## 2. Kế Hoạch Triển Khai Chi Tiết (5 Tasks)

### Task 1: Sửa Cổng Intent tại `expression_nodes.py:315` (Chấm dứt Death Loop)
- Cho phép `PARTIAL` intent tiếp tục sinh biểu thức nếu có ít nhất 1 intent hợp lệ (`DIRECT` hoặc `APPROVED_PROXY`).

### Task 2: Cứu Alpha Near-Pass Sharpe Cao (`decision_nodes.py` & `decision_promotion.py`)
- Mở rộng Router điều hướng sang `optimize_agent` khi:
  `eval_sharpe >= 1.25 and eval_fitness >= 0.70 and cand_turnover <= 0.45`.
- Đồng bộ `is_candidate_viable` trong `_optimize_agent` để tiếp nhận và tối ưu hóa nhóm ứng viên này.

### Task 3: Nối Thông Ngữ Cảnh Liên-Iteration (`service.py:run_loop`)
- Tích lũy `experiments` qua từng vòng lặp trong `run_loop` và truyền 20 phần tử gần nhất vào `state["experiments"]` của iteration tiếp theo.

### Task 4: Khai Tử Fallback Catalog Cơ Học (`generation/generator.py`)
- Xóa bỏ việc gọi `_catalog_fallback_expressions` khi semantic admission rỗng hoặc trùng lặp. Trả về `candidates = []` để xoay trục giả thuyết.

### Task 5: Đồng Bộ Nguyên Tử Hàng Đợi Tại `_static_validate` (`expression_nodes.py`)
- Cập nhật `output["candidate_queue"] = [c.model_dump(mode="json") for c in valid_batch[1:]]` nếu có `valid_batch`, và `[]` nếu rỗng.

---

## 3. Kế Hoạch Kiểm Thử TDD & Nghiệm Thu

1. Tạo file test `tests/unit/test_remediation_trace_0d16259d.py` bao phủ cả 5 tác vụ trên.
2. Xác nhận Red state (các test mới fail kỳ vọng).
3. Triển khai code trong `src/` (Green state).
4. Chạy toàn bộ test suites hồi quy, `ruff check`, và `compileall`.
