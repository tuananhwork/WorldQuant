# Đặc Tả Kỹ Thuật: Mở Rộng Ngân Sách Tinh Chỉnh Alpha Ngôi Sao Lên 6 Thế Hệ và Hạn Mức Giả Thuyết Động (Spec 67)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-21  
**Tác giả / Agent:** Prime Quant Architect  
**Mục tiêu:** Đặc tả chi tiết các hằng số ngân sách mới, thuật toán tính hạn mức giả thuyết động, và cập nhật prompt context cho LLM Refiner thế hệ $G \le 6$.  
**Nguồn tham chiếu:**
- `docs/decisions/67-expand-elite-refinement-budget-and-dynamic-hypothesis-cap.md`
- `src/brain_research/graph/nodes/decision_nodes.py`
- `src/brain_research/agents/alpha_agent.py`

---

## 1. Chi Tiết Các Hằng Số Ngân Sách Mới

### 1.1 Ma Trận Cấp Bậc Độ Sâu Tinh Chỉnh (`max_refinement_depth`)
```python
def get_max_refinement_depth(cand_pnl: float, cand_sharpe: float, cand_fitness: float) -> int:
    if cand_pnl >= 1000000.0 or cand_sharpe >= 1.25:
        return 6  # ELITE tier: 6 generations
    if cand_pnl >= 500000.0 or (cand_sharpe >= 0.80 and cand_fitness >= 0.40) or cand_sharpe >= 0.80:
        return 4  # PROMISING tier: 4 generations
    return 2      # STANDARD tier: 2 generations
```

### 1.2 Thuật Toán Hạn Mức Giả Thuyết Động (`Dynamic Hypothesis Experiment Cap`)
```python
def get_dynamic_hypothesis_max_experiments(
    current_hypothesis: ResearchHypothesis | None,
    experiments: list[CandidateExperiment],
    default_max: int = 5,
) -> int:
    # Check if this hypothesis contains any Elite Alpha (PnL >= $1M or Sharpe >= 1.25)
    has_elite_candidate = any(
        (float((exp.metrics or {}).get("pnl", 0.0) or 0.0) >= 1000000.0)
        or (float((exp.metrics or {}).get("sharpe", 0.0) or 0.0) >= 1.25)
        for exp in experiments
        if exp.hypothesis_id == getattr(current_hypothesis, "hypothesis_id", None)
    )
    if has_elite_candidate:
        return max(default_max, 12)
    return default_max
```

---

## 2. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

1. **AC-1**: Unit test chứng minh Alpha Elite có thể tinh chỉnh đến thế hệ thứ 6 ($G=6$) và dừng an toàn ở $G=7$.
2. **AC-2**: Unit test chứng minh Giả thuyết chứa Alpha Elite được nâng trần thử nghiệm lên 12 experiments.
3. **AC-3**: `refine_candidate_with_llm` sinh ra 4 ứng viên chất lượng cao cho mỗi lượt gọi.
4. **AC-4**: Toàn bộ unit test suite đạt 100% pass rate.
