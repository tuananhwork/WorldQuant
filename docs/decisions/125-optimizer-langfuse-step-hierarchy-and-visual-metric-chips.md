# ADR 125: Tái Cấu Trúc Cây Phân Cấp Langfuse Cho Optimizer (Step-Level Parent Hierarchy) và Hiển Thị Trực Quan Huy Hiệu Chỉ Số (Metric Score Chips)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-27  
**Mục tiêu:** Tái cấu trúc cây Trace Langfuse của `AlphaOptimizerEngine` thành cấu trúc phân cấp Cha - Con theo từng Step (`optimizer:step:X` là Span Cha bao bọc toàn bộ các biến thể con `optimizer:variant:...`), đồng thời gắn trực tiếp các chỉ số đánh giá (`sharpe`, `fitness`, `turnover`, `verdict`, `[WINNER]`) vào từng observation span để hiển thị trực quan các huy hiệu màu sắc ngay trên giao diện Langfuse UI.  
**Nguồn tham chiếu:**
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/decisions/122-pure-llm-diagnostic-guided-alpha-optimizer-and-anti-deadlock-promotion.md`
- `docs/decisions/124-strict-optimizer-viability-gating-and-mathematical-bounding-foundations.md`
**Phạm vi tác động:**
- `src/brain_research/application/optimizer.py`
- `tests/unit/test_optimizer_langfuse_step_hierarchy.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua quan sát thực tế trên giao diện Langfuse Trace UI, hệ thống hiển thị của Optimizer gặp 3 vấn đề lớn:

1. **Cấu Trúc Cây Trace Bị Phẳng Hóa (Flat Un-nested Hierarchy)**:
   - Span `optimizer:step:1` đóng lại gần như tức thì ($0.01\text{s}$), khiến toàn bộ 16 biến thể con `optimizer:variant:...` bị đẩy ra ngoài làm sibling phẳng ở cấp gốc.
   - Khi chạy qua 3 Steps ($16 \times 3 = 48$ spans), cây Trace bị loãng, trải dài và không thể bấm thu gọn (Collapse) theo từng Step.

2. **Thiếu Huy Hiệu Chỉ Số Trực Quan Trên Từng Biến Thể**:
   - Trong khi node `evaluate` hiển thị các badge rất đẹp (`fitness: 0.58`, `REJECTED`), các dòng `optimizer:variant:...` hoàn toàn trắng trơn, buộc người dùng phải bấm thủ công vào từng biến thể để xem kết quả.

3. **Không Đánh Dấu Nổi Bật Biến Thể Thắng Cuộc**:
   - Không có cách nào nhận biết biến thể nào trong 16 biến thể đã cải thiện điểm hoặc Pass sàn để được chọn làm Best Candidate.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Cấu Trúc Span Cha - Con Chuẩn Mực Cho Từng Step
- Bọc toàn bộ vòng lặp mô phỏng các biến thể của từng Step bên trong context manager `with LangfuseTracer.trace_span(name=f"optimizer:step:{step}", ...):`.
- `optimizer:step:X` sẽ tồn tại xuyên suốt toàn bộ thời gian thực thi của Step đó ($10 - 15$ phút), tự động nhận tất cả các `optimizer:variant:...` làm con (Children Observations).
- Cung cấp khả năng **Collapse / Expand** linh hoạt trên Langfuse UI.

### 2.2. Gắn Trực Tiếp Metric Score Chips Lên Observation Span
- Sau khi mỗi biến thể hoàn thành đánh giá, hệ thống tự động gọi `LangfuseTracer.record_score` gắn với `observation_id = variant_obs.id`:
  - `sharpe`: Giá trị Sharpe của biến thể.
  - `fitness`: Giá trị Fitness của biến thể.
  - `turnover`: Vòng quay vốn.
  - `evaluation_verdict`: `PASSED` (nếu vượt qua 100% checks sàn) hoặc `REJECTED`.
  - `optimizer_score`: Điểm Composite Fitness Score.

### 2.3. Đánh Dấu Nổi Bật Biến Thể Thắng Cuộc ([WINNER] Badge)
- Khi một biến thể cải thiện điểm số (`variant_improved == True`):
  - Cập nhật output của `variant_obs`: `is_winner: True`, `status: "PROMOTED_AS_STEP_BEST"`.
  - Ghi score `optimizer_winner = 1.0` để span đó sáng đèn xanh nổi bật trong cây danh sách.

---

## 3. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria)

1. `tests/unit/test_optimizer_langfuse_step_hierarchy.py` bao phủ:
   - Span `optimizer:step:X` bao bọc toàn bộ các variants con.
   - Các scores `sharpe`, `fitness`, `evaluation_verdict` được ghi nhận chính xác với `observation_id` của từng variant.
   - Biến thể thắng cuộc được đánh dấu `is_winner: True` và ghi score `optimizer_winner`.
2. Linter `uv run ruff check src tests main.py` vượt qua không lỗi.
3. Test suite unit tests pass 100%.
