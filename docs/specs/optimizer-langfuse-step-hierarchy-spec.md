# Đặc Tả Kỹ Thuật: Tái Cấu Trúc Cây Phân Cấp Langfuse Cho Optimizer và Hiển Thị Huy Hiệu Chỉ Số

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-27  
**Tham chiếu ADR:** `docs/decisions/125-optimizer-langfuse-step-hierarchy-and-visual-metric-chips.md`  
**Phạm vi:**
- `src/brain_research/application/optimizer.py`
- `tests/unit/test_optimizer_langfuse_step_hierarchy.py`

---

## 1. Yêu Cầu Kỹ Thuật (Technical Requirements)

### 1.1. Step-Level Parent Nesting
Trong `AlphaOptimizerEngine.optimize()` (`src/brain_research/application/optimizer.py`):
```python
for step in range(1, self.max_steps + 1):
    with LangfuseTracer.trace_span(
        name=f"optimizer:step:{step}",
        input_data={...},
        metadata={...},
    ) as step_obs:
        for var_idx, var_expr in enumerate(variants):
            with LangfuseTracer.trace_span(
                name=f"optimizer:variant:{var_cand_id}",
                ...
            ) as variant_obs:
                ...
```

### 1.2. Metric Score Chips & Winner Highlighting
Sau khi tính toán `var_score` và `eval_res`:
```python
if variant_obs is not None:
    obs_id = getattr(variant_obs, "id", None) or getattr(variant_obs, "observation_id", None)
    target_trace_id = run_id or getattr(variant_obs, "trace_id", None)
    
    # Record individual observation scores
    LangfuseTracer.record_score("sharpe", float(var_metrics.get("sharpe", 0.0)), trace_id=target_trace_id, observation_id=obs_id)
    LangfuseTracer.record_score("fitness", float(var_metrics.get("fitness", 0.0)), trace_id=target_trace_id, observation_id=obs_id)
    LangfuseTracer.record_score("evaluation_verdict", "PASSED" if eval_res.passed else "REJECTED", data_type="CATEGORICAL", trace_id=target_trace_id, observation_id=obs_id)
    
    if variant_improved:
        LangfuseTracer.record_score("optimizer_winner", 1.0, trace_id=target_trace_id, observation_id=obs_id)
```

---

## 2. Kế Hoạch Kiểm Thử TDD (TDD Test Plan)
- **Test Case 1**: Kiểm tra `optimizer:step:X` chứa các `optimizer:variant:...` spans bên trong context.
- **Test Case 2**: Kiểm tra `record_score` được gọi với `observation_id` tương ứng cho từng variant.
- **Test Case 3**: Kiểm tra variant thắng cuộc được ghi score `optimizer_winner = 1.0`.
