# Quyết định Kiến trúc 88: Chuẩn hóa Tracing Sub-Spans cho Bước Evaluate & Loại bỏ Bộ Chấm điểm Rule-based Cứng (Pure-LLM Batch Evaluation Parity)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-23  
**Tác giả / Agent:** Principal AI & Distributed Tracing Architecture Team  
**Mục tiêu:** Tạo sự đồng bộ cấu trúc cây viễn trắc (Trace Tree Parity) giữa `browser_simulate` và `evaluate` bằng cách sinh các sub-spans `evaluate_alpha:<candidate_id>` cho từng ứng viên trong batch; loại bỏ vĩnh viễn bộ trọng số cứng `compute_candidate_composite_score` ở bước đánh giá; xuất bản bảng tổng hợp viễn trắc `batch_summary` đầy đủ lên giao diện Langfuse để trao toàn quyền phán xét giữ/bỏ/nộp cho LLM Strategist.  
**Nguồn tham chiếu:**
- `docs/decisions/86-accurate-simulation-check-telemetry-and-eager-promotion-routing.md`
- `docs/decisions/87-llm-batch-evaluation-and-autonomous-candidate-disposition.md`
- `src/brain_research/graph/nodes/evaluation_nodes.py`
- `src/brain_research/application/tracing.py`
**Phạm vi tác động:** `src/brain_research/graph/nodes/evaluation_nodes.py`, `src/brain_research/application/tracing.py`, `tests/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong đợt kiểm toán Trace `750334d9679ce9d2edae05b0f379f8ae`:
1. **Lệch pha hiển thị giữa Simulate và Evaluate trên Langfuse:**  
   Ở bước `browser_simulate`, hệ thống hiển thị 4 sub-spans riêng biệt (`simulate_alpha:...`) tương ứng với 4 candidate trong batch. Nhưng ngay sau đó tại bước `evaluate`, cây Langfuse chỉ hiển thị đúng **1 node đơn độc**, tạo cảm giác hệ thống chỉ đánh giá 1 Alpha và "bỏ rơi" 3 Alpha còn lại.
2. **Tồn tại bộ trọng số quy tắc cứng (`compute_candidate_composite_score`):**  
   Mặc dù LLM Strategist đã nhận bảng tổng hợp batch ở bước sau, nhưng tại chính node `evaluate`, hàm `_score_item` vẫn âm thầm sử dụng công thức rule-based với các trọng số cơ học (`0.40 Sharpe + 0.30 Fitness + 0.15 Margin - 0.20/failed check`) để chọn ra 1 con duy nhất.
3. **Bảng Preview của Langfuse bị khóa vào 1 Alpha duy nhất:**  
   Hàm `_extract_node_output_summary("evaluate")` chỉ bóc tách chỉ số của con `best_cand` đại diện, khiến người dùng nhìn vào tưởng rằng hệ thống chỉ đánh giá và từ chối 1 Alpha mà không biết trạng thái của các Alpha khác trong batch.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Sinh Sub-Spans Đồng bộ (`evaluate_alpha:<candidate_id>`)**:
   - Trong `src/brain_research/graph/nodes/evaluation_nodes.py`:  
     Trong vòng lặp duyệt `current.simulation_batch`, bọc mỗi lượt đánh giá ứng viên bằng:
     ```python
     with LangfuseTracer.trace_span(
         name=f"evaluate_alpha:{cand.candidate_id}",
         input_data={"candidate_id": cand.candidate_id, "expression": cand.expression},
         metadata={"candidate_id": cand.candidate_id},
         trace_context=state.get("trace_context"),
     ) as eval_span:
         ...
     ```
   - Điều này tạo nên sự đối xứng 1-1 trên cây Langfuse: 4 sub-spans `simulate_alpha:...` đi kèm với 4 sub-spans `evaluate_alpha:...`.

2. **Loại bỏ Hoàn toàn Trọng số Cứng Chọn lọc Rule-based**:
   - Xóa bỏ việc dùng `compute_candidate_composite_score` để gán nhãn duy nhất 1 ứng viên thắng cuộc.
   - Toàn bộ các ứng viên trong batch đều được thẩm định công bằng theo `EvaluationPolicy`. Nếu có bất kỳ ứng viên nào đạt chuẩn, trạng thái batch được ghi nhận `passed = True`.
   - Quyền quyết định giữ con nào, nộp con nào (`PROMOTE`, `REFINE`, `DISCARD`) được chuyển giao 100% cho LLM Strategist ở node `research_decision`.

3. **Làm giàu Output Telemetry của `evaluate` trên Langfuse**:
   - `output["batch_summary"]` chứa danh sách chi tiết: `candidate_id`, `passed`, `sharpe`, `fitness`, `turnover`, `rejection_reasons`.
   - Bảng Preview và Tags của `evaluate` phản ánh đầy đủ `batch_count`, `passing_count`, và trạng thái tổng quát của cả batch.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Giao diện cây Langfuse trực quan, minh bạch 100% đối xứng giữa Mô phỏng và Đánh giá.
  - Loại bỏ hoàn toàn tàn dư của các công thức rule-based cứng.
  - Phù hợp với nguyên tắc **100% Pure LLM Decision-Making**.
- **Rủi ro & Biện pháp kiểm soát:**
  - Tránh tạo span quá sâu: Mỗi candidate chỉ có đúng 1 sub-span `evaluate_alpha` thực thi trong vài mili-giây, không gây chậm trễ hệ thống.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **AC-1:** Khi chạy batch 4 candidates, node `evaluate` sinh ra đúng 4 sub-spans `evaluate_alpha:<candidate_id>`.
2. **AC-2:** Node `evaluate` không sử dụng hàm rule-based composite score để loại bỏ ứng viên.
3. **AC-3:** Langfuse output summary chứa trường `batch_summary` liệt kê đầy đủ tất cả candidates trong batch.
4. **AC-4:** Toàn bộ test suite đạt 100% pass rate.
