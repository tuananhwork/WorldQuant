# Đặc Tả Kỹ Thuật: Lựa Chọn Ứng Viên Đa Mục Tiêu, Dọn Dẹp Hàng Đợi Batch và Cơ Chế Bảo Vệ Đỉnh Cao Dòng Họ (Spec 68)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-21  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Quy định công thức toán học tính điểm đa mục tiêu (Composite Score), thuật toán dọn dẹp hàng đợi batch, cấu trúc dữ liệu `prior_generation_batch_outcomes` trong prompt, và logic kiểm tra thoái hóa thế hệ (Lineage Degradation Guard).  
**Nguồn tham chiếu:**
- `docs/decisions/68-composite-pareto-batch-selection-and-lineage-peak-rollback.md`
- `src/brain_research/graph/nodes/evaluation_nodes.py`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/agents/alpha_agent.py`

---

## 1. Công Thức Tính Điểm Đa Mục Tiêu (Composite Selection Score)

```python
def compute_candidate_composite_score(
    metrics: dict[str, Any],
    checks: list[dict[str, Any]] | None = None,
    passed: bool = False,
) -> float:
    sharpe = float(metrics.get("sharpe", 0.0) or 0.0)
    fitness = float(metrics.get("fitness", 0.0) or 0.0)
    turnover = float(metrics.get("turnover", 0.5) or 0.5)
    margin = float(metrics.get("margin", 0.0) or 0.0)
    pnl = float(metrics.get("pnl", 0.0) or 0.0)

    # Base Sharpe & Fitness components (bounded)
    sharpe_score = max(-3.0, min(sharpe, 5.0)) * 0.40
    fitness_score = max(-2.0, min(fitness, 5.0)) * 0.30
    
    # Margin score (positive bonus up to 50 bps)
    margin_score = min(max(0.0, margin * 200.0), 1.0) * 0.15

    # Turnover penalty (severe penalty if turnover > 0.70)
    turnover_penalty = max(0.0, turnover - 0.50) * 0.50 if turnover > 0.50 else 0.0

    # Checks bonus / penalty
    failed_checks = [c for c in (checks or []) if str(c.get("result", "")).upper() == "FAIL"]
    check_penalty = len(failed_checks) * 0.20
    pass_bonus = 10.0 if passed else 0.0
    pnl_bonus = 0.5 if pnl > 1000000.0 else (0.2 if pnl > 0 else 0.0)

    return pass_bonus + sharpe_score + fitness_score + margin_score + pnl_bonus - turnover_penalty - check_penalty
```

---

## 2. Thuật Toán Dọn Dẹp Hàng Đợi Batch (`candidate_queue` Cleaning)

Trong `evaluation_nodes.py`:
```python
# Remove all candidate IDs present in the current simulation_batch from candidate_queue
batch_cand_ids = {item[0].candidate_id for item in batch_evals}
cleaned_queue = [
    q for q in current.candidate_queue
    if (q.candidate_id if hasattr(q, "candidate_id") else q.get("candidate_id")) not in batch_cand_ids
]
output["candidate_queue"] = cleaned_queue
```

---

## 3. Thuật Toán Bảo Vệ Đỉnh Cao & Quay Đầu (Peak Rollback Guard)

Trong `decision_nodes.py`:
```python
# Track peak candidate in state / lineage
peak_cand = current.parent_candidate or current.candidate
peak_score = compute_candidate_composite_score(target_sim.metrics if target_sim else {})

current_score = compute_candidate_composite_score(current.simulation.metrics if current.simulation else {})

# If current performance degraded severely (> 40% drop) compared to peak over 2 generations:
if current_score < peak_score * 0.60 and refinement_depth >= 2 and peak_cand:
    # Rollback to peak candidate and instruct LLM to explore an orthogonal mathematical direction
    target_cand = peak_cand
    rollback_mode = "orthogonal_branch"
```

---

## 4. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

1. **AC-1**: Unit test chứng minh `compute_candidate_composite_score` ưu tiên candidate có Fitness cao, Turnover thấp và checks PASS hơn candidate có Sharpe cao nhưng trượt Turnover.
2. **AC-2**: Unit test chứng minh `candidate_queue` được dọn sạch các candidates đã mô phỏng trong batch.
3. **AC-3**: Unit test chứng minh `_build_refinement_prompt` truyền danh sách `prior_generation_batch_outcomes` cho LLM.
4. **AC-4**: 100% unit test suite và linter đạt kết quả hoàn hảo.
