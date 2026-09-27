# Quyết định Kiến trúc 119: Đồng Bộ Điểm Số Đánh Giá Biến Thể Optimizer Lên Bảng Tổng Hợp Langfuse (Synchronizing Optimizer Variant Evaluation Scores to Langfuse Trace Dashboard)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-27  
**Tác giả / Agent:** Lead Quantitative Architect & Observability Specialist  
**Mục tiêu:** Đồng bộ đầy đủ 100% điểm số đánh giá (`evaluation_passed`, `evaluation_verdict`, `sharpe_ratio`, `fitness`, `turnover`) của tất cả các biến thể tối ưu hóa sinh ra trong `AlphaOptimizerEngine` lên bảng thống kê tổng hợp của Langfuse (Root Trace Metrics), bảo đảm số lượng Alpha được thống kê minh bạch, chính xác và nhất quán giữa số lượt mô phỏng thực tế và số lượt thẩm định.  
**Nguồn tham chiếu:**
- `CLAUDE.md`
- `docs/dev_rules/CLAUDE.md`
- `docs/decisions/105-re-enable-mandatory-post-is-optimization-gate.md`
- `docs/decisions/118-startup-os-pnl-sync-and-pure-llm-fitness-distribution-guidance.md`

**Phạm vi tác động:**
- `src/brain_research/application/optimizer.py`
- `tests/unit/test_optimizer_langfuse_scores.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trên giao diện Dashboard của Langfuse, bảng theo dõi tổng quan các lượt chạy hiển thị cột `evaluation_passed` (ví dụ: `False: 8`) và `evaluation_verdict` (ví dụ: `REJECTED: 8`). Tuy nhiên, số lượng này chỉ đang đếm các candidate chính đi qua node `evaluate` (`evaluation_nodes.py`).

Trong khi đó, khi `optimize_agent` kích hoạt thuật toán leo đồi `AlphaOptimizerEngine.optimize()`, hệ thống đã thực thi thêm **13 biến thể tối ưu** (`...-opt-s1v0` đến `v12`) và đánh giá đầy đủ qua `evaluate_simulation`. Dù các biến thể này đã có sub-spans con trong Langfuse, nhưng chúng **chưa được gọi `LangfuseTracer.record_score`** để đẩy điểm số `evaluation_passed` và `evaluation_verdict` lên bảng tổng hợp của Trace. Điều này dẫn đến sự chênh lệch hiển thị giữa số lượt mô phỏng thực tế (21 simulations) và số lượt thẩm định được đếm trên bảng tổng quan (8 evaluations).

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Bổ Sung Ghi Điểm Đánh Giá Cho Biến Thể Trong `AlphaOptimizerEngine`
Trong `src/brain_research/application/optimizer.py`, sau khi mỗi biến thể tối ưu được đánh giá qua `evaluate_simulation()`:
1. Ghi nhận Score `evaluation_passed` (BOOLEAN): `True` nếu pass IS, `False` nếu trượt.
2. Ghi nhận Score `evaluation_verdict` (CATEGORICAL): `"PASSED"` hoặc `"REJECTED"`.
3. Ghi nhận các Metrics định lượng chi tiết: `sharpe_ratio`, `fitness`, `turnover` (NUMERIC) kèm metadata `{"candidate_id": var_cand_id, "stage": "optimizer", "step": step}`.
4. Gắn chính xác `trace_id` và `observation_id` của biến thể để bảng tổng hợp Langfuse tự động cộng dồn số lượng.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Bảng tổng quan Langfuse Dashboard hiển thị chính xác 100% toàn bộ các lượt đánh giá (cả thế hệ gốc và biến thể tối ưu).
  - Tăng cường khả năng quan sát (observability) và tính minh bạch theo đúng quy chuẩn Mục 8 của `CLAUDE.md`.
- **Rủi ro & Giảm thiểu:**
  - *Hiệu năng:* `LangfuseTracer.record_score` hoạt động bất đồng bộ trong background thread, không gây thêm bất kỳ độ trễ nào cho luồng nghiên cứu chính.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Unit Test Suite (`tests/unit/test_optimizer_langfuse_scores.py`):**
   - Xác thực `AlphaOptimizerEngine.optimize` gọi `LangfuseTracer.record_score` với đầy đủ `evaluation_passed`, `evaluation_verdict`, `sharpe_ratio` cho từng biến thể.
2. **Kiểm tra Hệ thống:**
   - `uv run pytest tests/unit -m "not slow" -q` pass 100%.
   - `uv run ruff check src tests main.py` sạch sẽ.
