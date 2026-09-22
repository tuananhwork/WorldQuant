# Quyết định Kiến trúc 68: Lựa Chọn Ứng Viên Đa Mục Tiêu (Composite Pareto Selection), Dọn Dẹp Hàng Đợi Batch và Cơ Chế Bảo Vệ Đỉnh Cao Dòng Họ (Lineage Peak Rollback Guard)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-21  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Khắc phục 4 điểm nghẽn logic trong vòng lặp khép kín: (1) Thay thế hàm so sánh Sharpe thô bằng Điểm Mục tiêu Tổng hợp (Composite Multi-Objective Score) khi chọn Best Candidate trong Batch; (2) Dọn dẹp triệt để `candidate_queue` sau khi batch đã hoàn thành mô phỏng để triệt tiêu việc chạy lại đơn lẻ lãng phí; (3) Truyền toàn cảnh kết quả của cả batch thế hệ trước vào Prompt LLM Refiner; (4) Thiết lập cơ chế Lưu giữ Đỉnh cao (Peak Snapshot) và Tự động Quay đầu (Rollback Guard) khi thế hệ sau bị thoái hóa.  
**Nguồn tham chiếu:**
- `docs/dev_rules/LLM_PROMPT_RULES.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/decisions/67-expand-elite-refinement-budget-and-dynamic-hypothesis-cap.md`
- `src/brain_research/graph/nodes/evaluation_nodes.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/agents/alpha_agent.py`
**Phạm vi tác động:**
- `src/brain_research/graph/nodes/evaluation_nodes.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/agents/alpha_agent.py`
- `tests/unit/test_alpha_refiner_llm.py`
- `tests/unit/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua audit mã nguồn và trace thực tế, phát hiện 4 điểm nghẽn logic làm suy giảm hiệu suất của vòng lặp khép kín:
1. **Lỗi chọn nhầm Candidate trong Batch**:
   - `evaluation_nodes.py` dùng `max(batch_evals, key=lambda x: float(x[1].metrics.get("sharpe", 0.0)))`.
   - Một alpha có Sharpe 0.85 nhưng Turnover 90%, PnL âm bị chọn đè lên một alpha có Sharpe 0.80 nhưng Turnover 10%, Fitness 0.65, PnL $3.5M.
2. **Rò rỉ Hàng Đợi Batch (`candidate_queue` Leak)**:
   - Khi 4 candidates được dispatch mô phỏng cùng lúc trong 1 batch, các candidates còn lại vẫn nằm trong `candidate_queue`. Sau khi batch hoàn thành, hệ thống lại lấy từng candidate ra mô phỏng đơn lẻ lần thứ 2 gây lãng phí 3–5 phút API.
3. **Thiếu Ngữ Cảnh Batch Trong Prompt LLM**:
   - LLM Refiner ở thế hệ $G=2$ chỉ nhìn thấy 1 candidate duy nhất mà không biết 3 candidate còn lại trong batch $G=1$ đã hoạt động ra sao để thực hiện lai ghép chéo.
4. **Thoái Hóa Dòng Họ Không Có Điểm Cắt Lỗ (Lineage Degradation)**:
   - Khi thế hệ sau bị suy giảm hiệu suất nặng so với thế hệ trước (VD: từ Sharpe 1.4 xuống 0.3), hệ thống tiếp tục trượt dài theo nhánh hỏng mà không có cơ chế quay lại (Rollback) phiên bản đỉnh cao.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1 Điểm Mục Tiêu Tổng Hợp (Composite Multi-Objective Score)
Thay thế việc so sánh Sharpe thô bằng hàm đánh giá đa mục tiêu:
$$	ext{CompositeScore} = 	ext{Sharpe} 	imes 0.40 + 	ext{Fitness} 	imes 0.30 + 	ext{MarginScore} 	imes 0.15 + 	ext{ChecksBonus} 	imes 0.15 - 	ext{TurnoverPenalty}$$
* **Quy tắc ưu tiên**: Candidate có `passed = True` luôn được xếp trên `passed = False`. Trong cùng nhóm, candidate có Score cao nhất được chọn làm `current.candidate`.

### 2.2 Dọn Dẹp Hàng Đợi Sau Khi Batch Hoàn Thành
* Ngay sau khi `evaluate` hoàn thành việc đánh giá toàn bộ batch, tất cả các `candidate_id` có trong `simulation_batch` lập tức được loại bỏ khỏi `current.candidate_queue`.

### 2.3 Cung Cấp Ngữ Cảnh Cả Batch Cho LLM Refiner
* Cung cấp danh sách `prior_generation_batch_outcomes` (gồm biểu thức, Sharpe, Fitness, Turnover, Passed Checks của cả 4 biến thể thế hệ trước) trong User Prompt để LLM học hỏi toàn diện.

### 2.4 Bảo Vệ Đỉnh Cao Dòng Họ & Cơ Chế Quay Đầu (Peak Snapshot & Rollback Guard)
* Lưu trữ `peak_candidate` và `peak_score` trong metadata của lượt chạy.
* Nếu sau 2 thế hệ liên tiếp hiệu suất suy giảm $> 40\%$ so với đỉnh cao, hệ thống tự động **Rollback về `peak_candidate`** và yêu cầu LLM đổi hướng tiếp cận toán học khác.

---

## 3. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

1. **AC-1 (Composite Selection)**: Unit test chứng minh candidate có Fitness cao và Turnover thấp được ưu tiên hơn candidate có Sharpe ảo nhưng vi phạm Turnover.
2. **AC-2 (Queue Cleanliness)**: Unit test chứng minh `candidate_queue` không còn chứa các candidate đã được mô phỏng trong batch.
3. **AC-3 (Batch Context Injection)**: Prompt LLM Refiner chứa đầy đủ bảng tóm tắt kết quả của cả batch thế hệ trước.
4. **AC-4 (Rollback Guard)**: Unit test chứng minh hệ thống tự động rollback về phiên bản đỉnh khi thế hệ sau thoái hóa nghiêm trọng.
5. **AC-5 (Full Regression Pass)**: 100% test suite vượt qua với 0 lỗi linter.
