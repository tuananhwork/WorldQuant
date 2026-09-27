# Đặc tả Kỹ thuật: Đồng Bộ Điểm Số Đánh Giá Biến Thể Optimizer Lên Langfuse (ADR-119)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-27  
**Tác giả / Agent:** Lead Quantitative Architect & Observability Specialist  
**Mục tiêu:** Đặc tả chi tiết việc bổ sung các lệnh gọi `LangfuseTracer.record_score` trong `AlphaOptimizerEngine.optimize` cho từng biến thể được đánh giá.  
**Nguồn tham chiếu:**
- `docs/decisions/119-optimizer-variant-evaluation-scores-synchronization-to-langfuse.md`
- `docs/dev_rules/CLAUDE.md`

---

## 1. Chi Tiết Triển Khai Trong `src/brain_research/application/optimizer.py`

Trong vòng lặp đánh giá từng biến thể của `AlphaOptimizerEngine.optimize()`:
- Sau khi có kết quả `eval_res = evaluate_simulation(...)`:
  - Trích xuất `obs_id = getattr(variant_obs, "id", None) or getattr(variant_obs, "observation_id", None)`
  - Xác định `target_trace_id = run_id or getattr(variant_obs, "trace_id", None)`
  - Ghi nhận Score `evaluation_passed`:
    ```python
    LangfuseTracer.record_score(
        name="evaluation_passed",
        value=bool(eval_res.passed),
        data_type="BOOLEAN",
        metadata={"candidate_id": var_cand_id, "optimizer_step": step, "stage": "optimizer"},
        trace_id=target_trace_id,
        observation_id=obs_id,
    )
    ```
  - Ghi nhận Score `evaluation_verdict`:
    ```python
    LangfuseTracer.record_score(
        name="evaluation_verdict",
        value="PASSED" if eval_res.passed else "REJECTED",
        data_type="CATEGORICAL",
        metadata={"candidate_id": var_cand_id, "optimizer_step": step, "stage": "optimizer"},
        trace_id=target_trace_id,
        observation_id=obs_id,
    )
    ```
  - Ghi nhận `sharpe_ratio`, `fitness`, `turnover` nếu có giá trị trong `var_metrics`.

---

## 2. Tiêu Chí Chấp Nhận (Acceptance Criteria)

- [x] Mỗi biến thể tối ưu sinh ra trong `AlphaOptimizerEngine` đều được ghi điểm `evaluation_passed` và `evaluation_verdict` vào Langfuse.
- [x] Bảng tổng quan Langfuse Dashboard đếm đầy đủ 100% tất cả các lượt thẩm định.
- [x] Unit test và linting pass 100%.
