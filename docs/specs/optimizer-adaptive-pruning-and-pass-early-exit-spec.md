# Đặc Tả Kỹ Thuật: Tinh Gọn Không Gian Tối Ưu Hóa (Adaptive Pruning & Pass Early Exit)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-28  
**Tham chiếu ADR:** `docs/decisions/127-optimizer-adaptive-pruning-subindustry-priority-and-pass-early-exit.md`  
**Phạm vi:**
- `src/brain_research/config.py`
- `src/brain_research/application/optimizer.py`
- `tests/unit/test_optimizer_adaptive_pruning.py`

---

## 1. Yêu Cầu Cấu Hình (Configuration Contracts)
Trong `Settings` (`src/brain_research/config.py`):
```python
optimizer_max_variants_per_step: int = Field(default=12, ge=4, le=48)
optimizer_pass_early_exit_enabled: bool = Field(default=True)
optimizer_pass_early_exit_sharpe: float = Field(default=1.70, ge=1.25)
optimizer_pass_early_exit_fitness: float = Field(default=1.00, ge=0.5)
optimizer_pass_early_exit_margin_bps: float = Field(default=5.0, ge=0.0)
```

---

## 2. Yêu Cầu Chức Năng (Functional Requirements)

### 2.1. Subindustry Priority & Sector Removal
Trong `generate_optimization_variants(expression, failing_checks=None, rejection_reasons=None, observed_turnover=None, max_variants=None)`:
```python
# target_groups prioritized by subindustry without broad sector
target_groups = list(dict.fromkeys([detected_group, "subindustry", "industry"]))
target_groups = [g for g in target_groups if g != "sector"]
```

### 2.2. Adaptive Monotonic Decay Grid
```python
if observed_turnover is not None:
    if observed_turnover > 0.45:
        target_decays = [8, 12, 16]
    elif observed_turnover >= 0.25:
        target_decays = [5, 8, 10]
    elif observed_turnover < 0.15:
        target_decays = [2, 4]
    else:
        target_decays = [4, 6, 8, 12]
else:
    target_decays = [4, 6, 8, 12]
```

### 2.3. Max Variants Capping
```python
combined = priority_variants + [v for v in secondary_variants if v not in priority_variants]
limit = max_variants or getattr(settings, "optimizer_max_variants_per_step", 12)
return combined[:limit]
```

### 2.4. Pass-First Step Early Exit
Trong `AlphaOptimizerEngine.optimize()`:
```python
is_pass_step_exit = bool(
    getattr(app_settings, "optimizer_pass_early_exit_enabled", True)
    and eval_res.passed
    and float(var_metrics.get("sharpe", 0.0) or 0.0) >= getattr(app_settings, "optimizer_pass_early_exit_sharpe", 1.70)
    and float(var_metrics.get("fitness", 0.0) or 0.0) >= getattr(app_settings, "optimizer_pass_early_exit_fitness", 1.00)
    and (float(var_metrics.get("margin", 0.0) or 0.0) * 10000) >= getattr(app_settings, "optimizer_pass_early_exit_margin_bps", 5.0)
)
if is_pass_step_exit:
    logger.info(
        f"[Optimizer] Step {step} reached pass early exit hurdle with variant {var_cand_id}: "
        f"Sharpe={var_metrics.get('sharpe'):.2f}, Fitness={var_metrics.get('fitness'):.2f}. "
        "Terminating remaining batches for this step."
    )
    early_exit_triggered = True
    break
```

---

## 3. Kế Hoạch Kiểm Thử TDD (TDD Test Plan)
- **Test Case 1**: `generate_optimization_variants()` không chứa toán tử bọc `sector` và trả về $\le 12$ biến thể.
- **Test Case 2**: `generate_optimization_variants()` khi `observed_turnover > 0.45` chỉ sinh các mốc decay $\ge 8$.
- **Test Case 3**: `optimize()` dừng sớm ngay tại batch 1 khi biến thể đạt Sharpe 1.75, Fitness 1.05, Passed=True.
