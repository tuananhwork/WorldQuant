# Đặc Tả Kỹ Thuật: Siết Chặt Cổng Kích Hoạt Optimizer (Strict Viability Gate)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-27  
**Tham chiếu ADR:** `docs/decisions/124-strict-optimizer-viability-gating-and-mathematical-bounding-foundations.md`  
**Phạm vi:**
- `src/brain_research/graph/nodes/decision_promotion.py`
- `tests/unit/test_strict_optimizer_viability_gating.py`

---

## 1. Yêu Cầu Chức Năng (Functional Requirements)

### 1.1. Siết Chặt Logic `is_candidate_viable` trong `_optimize_agent`
Trong hàm `_optimize_agent` (`decision_promotion.py`):
```python
eval_sharpe = float(current.evaluation.scorecard.get("sharpe", 0.0) or 0.0) if current.evaluation else 0.0
eval_fitness = float(current.evaluation.scorecard.get("fitness", 0.0) or 0.0) if current.evaluation else 0.0
min_sh_policy = float(getattr(current.evaluation_policy, "min_sharpe", settings.evaluation_min_sharpe) or 1.25)
min_fit_policy = float(getattr(current.evaluation_policy, "min_fitness", settings.evaluation_min_fitness) or 1.0)

is_candidate_viable = bool(
    current.evaluation
    and (
        current.evaluation.passed
        or (eval_sharpe >= 0.90 * min_sh_policy and eval_fitness >= 0.70 * min_fit_policy)
        or (cand_pnl >= 1000000.0 and eval_sharpe >= 1.00)
    )
)
```

---

## 2. Kế Hoạch Kiểm Thử TDD (TDD Test Plan)

- **Test Case 1**: Candidate có `passed=False`, `sharpe=0.60`, `fitness=0.40` $	o$ `is_candidate_viable` trả về `False`, node trả về `state` gốc mà không gọi `engine.optimize`.
- **Test Case 2**: Candidate có `passed=False`, `sharpe=1.18`, `fitness=0.75` (trên chuẩn 1.25/1.0) $	o$ `is_candidate_viable` trả về `True`.
- **Test Case 3**: Candidate có `passed=True` $	o$ `is_candidate_viable` trả về `True`.
