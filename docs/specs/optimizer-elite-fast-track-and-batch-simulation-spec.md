# Đặc Tả Kỹ Thuật: Elite Fast-Track Early Exit, AST Sovereignty và Parallel Batch Simulation

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-27  
**Tham chiếu ADR:** `docs/decisions/126-optimizer-elite-fast-track-ast-sovereignty-and-batch-parallel-simulation.md`  
**Phạm vi:**
- `src/brain_research/config.py`
- `src/brain_research/application/optimizer.py`
- `tests/unit/test_optimizer_elite_fast_track_and_batch_sim.py`

---

## 1. Yêu Cầu Cấu Hình (Configuration Contracts)
Trong `Settings` (`src/brain_research/config.py`):
```python
optimizer_elite_fast_track_enabled: bool = Field(default=True)
optimizer_elite_sharpe_threshold: float = Field(default=2.50, ge=1.0)
optimizer_elite_fitness_threshold: float = Field(default=1.30, ge=0.5)
optimizer_elite_margin_bps_threshold: float = Field(default=10.0, ge=0.0)
optimizer_elite_max_drawdown_threshold: float = Field(default=0.08, ge=0.0, le=1.0)
optimizer_parallel_simulations: int = Field(default=4, ge=1, le=16)
```

---

## 2. Yêu Cầu Chức Năng (Functional Requirements)

### 2.1. Elite Fast-Track Logic
```python
is_elite_peak = bool(
    settings.optimizer_elite_fast_track_enabled
    and eval_res.passed
    and var_metrics.get("sharpe", 0.0) >= settings.optimizer_elite_sharpe_threshold
    and var_metrics.get("fitness", 0.0) >= settings.optimizer_elite_fitness_threshold
    and (var_metrics.get("margin", 0.0) * 10000) >= settings.optimizer_elite_margin_bps_threshold
)
if is_elite_peak:
    logger.info(
        f"[Optimizer] Elite peak reached by variant {var_cand_id}: "
        f"Sharpe={var_metrics.get('sharpe'):.2f}, Fitness={var_metrics.get('fitness'):.2f}, "
        f"Margin={var_metrics.get('margin', 0)*10000:.1f} bps. Triggering Fast-Track Early Exit."
    )
    break
```

### 2.2. AST Sovereignty for `trade_when`
```python
if norm_expr.startswith("trade_when(") and norm_expr.endswith(")"):
    # Preserve condition and exit parameters while optimizing inner alpha
    ...
```

---

## 3. Kế Hoạch Kiểm Thử TDD (TDD Test Plan)
- **Test Case 1**: Variant đạt Sharpe 2.60, Fitness 1.40, Margin 12 bps và Pass sàn $	o$ kích hoạt Fast-Track dừng sớm.
- **Test Case 2**: Biểu thức `trade_when(volume > adv20, -returns, -1)` sinh biến thể bảo toàn `trade_when` và bọc đúng vào `-returns`.
- **Test Case 3**: Parallel batch simulation chạy chính xác và trả về đầy đủ kết quả tối ưu.
